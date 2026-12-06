"""Tracks temporary channel ownership and rate-limit state.

Two parallel mappings are maintained:

- ``temp_channels``: channel_id → ownership metadata
- ``user_channels``: user_id → channel_id (fast lookup)

This module is deliberately self-contained so that future per-channel commands
(`/vc lock`, `/vc rename`, `/vc transfer`, `/vc kick`, …) can query and mutate
ownership without touching the voice listener or settings store.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

# ------------------------------------------------------------------ #
# Data structures
# ------------------------------------------------------------------ #


@dataclass
class ChannelOwnership:
    """Metadata for a single temporary voice channel."""

    owner: int
    guild: int
    created_at: float = field(default_factory=time.time)
    delete_task: asyncio.Task[None] | None = None
    # Monotonic timestamp when a scheduled auto-delete will fire (v3).
    # None while the channel is occupied / no deletion is scheduled.
    delete_at: float | None = None
    # Preset applied when the channel was created, if any (v3 panel field).
    preset_name: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a serialisable view (useful for debugging / future APIs)."""
        return {
            "owner": self.owner,
            "guild": self.guild,
            "created_at": self.created_at,
            "delete_task": self.delete_task,
            "delete_at": self.delete_at,
            "preset_name": self.preset_name,
        }


# channel_id -> ChannelOwnership
temp_channels: dict[int, ChannelOwnership] = {}

# user_id -> channel_id (fast reverse lookup)
user_channels: dict[int, int] = {}

# user_id -> monotonic timestamp of last temp channel creation
_cooldowns: dict[int, float] = {}


# ------------------------------------------------------------------ #
# Ownership
# ------------------------------------------------------------------ #


def register_channel(
    channel_id: int,
    owner_id: int,
    guild_id: int,
    *,
    preset_name: str | None = None,
) -> ChannelOwnership:
    """Record a new temp channel and its owner."""
    ownership = ChannelOwnership(
        owner=owner_id, guild=guild_id, preset_name=preset_name
    )
    temp_channels[channel_id] = ownership
    user_channels[owner_id] = channel_id
    return ownership


def unregister_channel(channel_id: int) -> ChannelOwnership | None:
    """Remove a temp channel from tracking. Returns the removed record, if any."""
    ownership = temp_channels.pop(channel_id, None)
    if ownership is not None:
        user_channels.pop(ownership.owner, None)
    return ownership


def get_ownership(channel_id: int) -> ChannelOwnership | None:
    """Return the ownership record for a channel, or None."""
    return temp_channels.get(channel_id)


def get_channel_for_user(user_id: int) -> int | None:
    """Return the channel id owned by ``user_id``, or None."""
    return user_channels.get(user_id)


def transfer_channel(
    channel_id: int, new_owner_id: int
) -> ChannelOwnership | None:
    """Move ownership of a temp channel to ``new_owner_id``.

    Updates both mappings (channel → owner and owner → channel). The old
    owner loses their reverse mapping. Returns the updated record, or
    None when the channel is not a tracked temp channel.
    """
    ownership = temp_channels.get(channel_id)
    if ownership is None:
        return None
    user_channels.pop(ownership.owner, None)
    ownership.owner = new_owner_id
    user_channels[new_owner_id] = channel_id
    return ownership


def can_claim(
    channel_id: int,
    claimer_id: int,
    channel_member_ids: list[int] | set[int],
) -> tuple[bool, str]:
    """Decide whether ``claimer_id`` may claim a temp channel.

    Claim rules (``/vc claim``):
    - The channel must be a tracked temp channel.
    - The current owner must have left the channel (owner id not in
      ``channel_member_ids``) — you cannot claim a channel whose owner
      is still inside.
    - The claimer must be inside the channel.
    - The claimer must not already own the channel.

    Returns ``(True, "")`` when the claim is allowed, otherwise
    ``(False, reason)``.
    """
    ownership = temp_channels.get(channel_id)
    if ownership is None:
        return False, "This is not a temporary voice channel."
    if ownership.owner == claimer_id:
        return False, "You already own this channel."
    if claimer_id not in channel_member_ids:
        return False, "You must be inside the channel to claim it."
    if ownership.owner in channel_member_ids:
        return False, "The channel owner is still here — you cannot claim it yet."
    return True, ""


def count_channels_for_user(user_id: int) -> int:
    """Number of temp channels owned by ``user_id`` (0 or 1 in practice)."""
    return 1 if user_id in user_channels else 0


def set_delete_task(channel_id: int, task: asyncio.Task[None]) -> None:
    """Attach (or replace) the pending deletion task for a channel."""
    ownership = temp_channels.get(channel_id)
    if ownership is not None:
        ownership.delete_task = task


def clear_delete_task(channel_id: int) -> asyncio.Task[None] | None:
    """Remove and return the pending deletion task for a channel, if any."""
    ownership = temp_channels.get(channel_id)
    if ownership is None:
        return None
    task = ownership.delete_task
    ownership.delete_task = None
    ownership.delete_at = None
    return task


def set_delete_at(channel_id: int, delete_at: float | None) -> None:
    """Record (or clear) when a scheduled auto-delete will fire (v3)."""
    ownership = temp_channels.get(channel_id)
    if ownership is not None:
        ownership.delete_at = delete_at


def get_delete_at(channel_id: int) -> float | None:
    """Monotonic timestamp of a scheduled auto-delete, or None."""
    ownership = temp_channels.get(channel_id)
    return ownership.delete_at if ownership is not None else None


# ------------------------------------------------------------------ #
# Owner permission overwrites (v3: moved here from vc_commands_cog so
# the voice listener can reuse them without a circular import)
# ------------------------------------------------------------------ #


async def grant_owner_overwrites(
    channel: Any,
    member: Any,
    reason: str,
) -> None:
    """Give a temp-VC owner full control overwrites on their channel."""
    overwrite = channel.overwrites_for(member)
    overwrite.view_channel = True
    overwrite.connect = True
    overwrite.manage_channels = True
    overwrite.move_members = True
    overwrite.mute_members = True
    overwrite.deafen_members = True
    await channel.set_permissions(member, overwrite=overwrite, reason=reason)


async def clear_owner_overwrites(
    channel: Any,
    member: Any,
    reason: str,
) -> None:
    """Clear a former owner's explicit control overwrites."""
    overwrite = channel.overwrites_for(member)
    overwrite.manage_channels = None
    overwrite.move_members = None
    overwrite.mute_members = None
    overwrite.deafen_members = None
    await channel.set_permissions(member, overwrite=overwrite, reason=reason)


# ------------------------------------------------------------------ #
# Rate limiting
# ------------------------------------------------------------------ #


def is_on_cooldown(user_id: int, cooldown: int) -> bool:
    """Return True if ``user_id`` created a channel within the last ``cooldown`` seconds."""
    last = _cooldowns.get(user_id)
    if last is None:
        return False
    return (time.monotonic() - last) < cooldown


def mark_cooldown(user_id: int) -> None:
    """Record that ``user_id`` just created a temp channel."""
    _cooldowns[user_id] = time.monotonic()
