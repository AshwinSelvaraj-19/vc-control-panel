"""Manages creation, validation, and deletion of temporary voice channels.

v3 optimisation: :func:`create_temp_channel` builds the full permission
overwrite dict once (pure :func:`build_temp_channel_overwrites`) and makes
exactly ONE ``create_voice_channel`` call — no sequential channel edits
after creation. Multi-lobby aware: the caller passes the resolved lobby
(category + optional preset) instead of the single global category.
"""

from __future__ import annotations

import asyncio
import logging
import time

import discord

from bot.constants import (
    DEFAULT_AUTODELETE_SECONDS,
    DEFAULT_BITRATE,
    DEFAULT_LIMIT,
    REQUIRED_PERMISSIONS,
    TEMP_CHANNEL_PREFIX,
)
from bot.cooldowns import CooldownStore, check_creation_allowed
from bot.presets import apply_pattern
from bot.settings_store import all_settings, get_db_path, get_settings
from bot.utils.logging_utils import log_action
from bot.utils.ownership import (
    clear_delete_task,
    count_channels_for_user,
    register_channel,
    set_delete_at,
    set_delete_task,
    unregister_channel,
)
from bot.utils.permanent_voice import get_permanent_channel_id
from bot.vc_data import (
    delete_channel_meta,
    get_channel_delete_delay,
    get_preset,
    list_lobbies,
)
from bot.vc_logging import build_vc_event_embed, send_vc_log
from bot.vc_names import build_channel_name

logger = logging.getLogger("bot.vc")

# Shared anti-spam guard for temp channel creation (v2).
creation_guard = CooldownStore()


def check_temp_creation_allowed(
    guild: discord.Guild,
    member: discord.Member,
) -> tuple[bool, str]:
    """Apply the anti-spam guard (cooldown + max channels) for ``member``.

    Returns ``(True, "")`` when creation may proceed, otherwise
    ``(False, reason)`` with a user-facing reason.
    """
    settings = get_settings(guild.id)
    return check_creation_allowed(
        user_id=member.id,
        owned_channel_count=count_channels_for_user(member.id),
        max_channels_per_user=int(
            settings.get("max_channels_per_user") or 1
        ),
        cooldown_seconds=int(
            settings.get("create_cooldown_seconds") or 0
        ),
        store=creation_guard,
    )


# ------------------------------------------------------------------ #
# Validation
# ------------------------------------------------------------------ #


def _check_permissions(guild: discord.Guild) -> list[str]:
    """Return a list of missing required permission names for the bot."""
    me = guild.me
    if me is None:
        return list(REQUIRED_PERMISSIONS)

    missing: list[str] = []
    for perm in REQUIRED_PERMISSIONS:
        if not getattr(me.guild_permissions, perm, False):
            missing.append(perm)
    return missing


def validate_config(
    guild: discord.Guild,
    *,
    category_id: int | None = None,
) -> tuple[bool, str]:
    """Validate that the guild is ready for temp channel creation.

    Returns ``(ok, message)``. When ``ok`` is False, ``message`` describes the
    exact problem. ``category_id`` overrides the configured category (used
    by multi-lobby creation, where each lobby has its own category). A
    lobby counts as configured when either the legacy ``lobby_id`` is set
    or at least one multi-lobby row exists (v3).
    """
    settings = get_settings(guild.id)

    lobby_id = settings.get("lobby_id")
    if lobby_id:
        lobby = guild.get_channel(lobby_id)
        if lobby is None:
            msg = f"Lobby channel {lobby_id} not found."
            log_action("CONFIG_ERROR", guild=guild, detail=msg)
            return False, msg
    elif not list_lobbies(get_db_path(), guild.id):
        msg = "Lobby channel is not configured."
        log_action("CONFIG_ERROR", guild=guild, detail=msg)
        return False, msg

    effective_category_id = category_id or settings.get("category_id")
    if not effective_category_id:
        msg = "Category is not configured."
        log_action("CONFIG_ERROR", guild=guild, detail=msg)
        return False, msg

    category = guild.get_channel(effective_category_id)
    if not isinstance(category, discord.CategoryChannel):
        msg = f"Category {effective_category_id} not found or is not a category."
        log_action("CONFIG_ERROR", guild=guild, detail=msg)
        return False, msg

    missing = _check_permissions(guild)
    if missing:
        human = ", ".join(missing).replace("_", " ").title()
        msg = f"Bot is missing permissions: {human}."
        log_action("PERMISSION_ERROR", guild=guild, detail=msg)
        return False, msg

    return True, ""


def build_temp_channel_overwrites(
    guild: discord.Guild,
    member: discord.Member,
) -> dict[discord.abc.Snowflake, discord.PermissionOverwrite]:
    """Build the complete overwrite dict for a new temp channel (v3).

    Computed once, passed to the single ``create_voice_channel`` call —
    no follow-up permission edits. ``@everyone`` can see the channel
    (lock/hide change this later); the owner gets full control.
    """
    return {
        guild.default_role: discord.PermissionOverwrite(view_channel=True),
        member: discord.PermissionOverwrite(
            view_channel=True,
            manage_channels=True,
            move_members=True,
            mute_members=True,
            deafen_members=True,
        ),
    }


# ------------------------------------------------------------------ #
# Creation
# ------------------------------------------------------------------ #


def _channel_name(member: discord.Member) -> str:
    """Return the display-name-based temp channel name."""
    return f"{TEMP_CHANNEL_PREFIX}{member.display_name}"


async def create_temp_channel(
    guild: discord.Guild,
    member: discord.Member,
    *,
    name: str | None = None,
    category: discord.CategoryChannel | None = None,
    preset_name: str | None = None,
) -> discord.VoiceChannel | None:
    """Create a temp voice channel and move the member into it.

    ``name`` overrides the default ``🎤 <display name>`` channel name
    (used by ``/create vc``); it is sanitised and prefixed the same way.
    ``category`` / ``preset_name`` come from the resolved lobby (v3
    multi-lobby); when omitted, the guild's configured category and
    defaults are used.

    v3: exactly ONE ``create_voice_channel`` call with the full overwrite
    dict computed up front — no sequential channel edits afterwards.
    Returns the created channel, or None if validation fails, the
    anti-spam guard blocks creation, or creation errors.
    """
    settings = get_settings(guild.id)
    effective_category_id = (
        category.id if category is not None else settings.get("category_id")
    )
    ok, msg = validate_config(guild, category_id=effective_category_id)
    if not ok:
        return None

    allowed, reason = check_temp_creation_allowed(guild, member)
    if not allowed:
        log_action(
            "CONFIG_ERROR",
            guild=guild,
            user=member,
            detail=f"temp creation blocked: {reason}",
        )
        return None

    category_channel = guild.get_channel(effective_category_id)
    assert isinstance(category_channel, discord.CategoryChannel)  # validated above

    # Preset (from the lobby, or explicit) overrides limit/bitrate/name.
    user_limit = settings.get("user_limit") or DEFAULT_LIMIT
    bitrate = settings.get("bitrate") or DEFAULT_BITRATE
    channel_name = (
        build_channel_name(name, is_temp_channel=True)
        if name
        else _channel_name(member)
    )
    if preset_name:
        preset = get_preset(get_db_path(), guild.id, preset_name)
        if preset is not None:
            user_limit = int(preset["user_limit"])
            bitrate = int(preset["bitrate"])
            channel_name = build_channel_name(
                apply_pattern(str(preset["pattern"]), member.display_name),
                is_temp_channel=True,
            )

    # One create call, all overwrites computed once (v3).
    overwrites = build_temp_channel_overwrites(guild, member)

    try:
        channel = await guild.create_voice_channel(
            name=channel_name,
            category=category_channel,
            user_limit=user_limit,
            bitrate=bitrate,
            overwrites=overwrites,
            reason=f"Temp channel created for {member} via lobby join",
        )
    except discord.Forbidden:
        log_action("PERMISSION_ERROR", guild=guild, user=member, detail="create_voice_channel forbidden")
        return None
    except discord.HTTPException as exc:
        log_action("CONFIG_ERROR", guild=guild, user=member, detail=f"create failed: {exc}")
        return None

    register_channel(channel.id, member.id, guild.id, preset_name=preset_name)
    creation_guard.mark_created(member.id)
    log_action("VC_CREATED", guild=guild, user=member, channel=channel)
    await send_vc_log(
        guild,
        settings.get("log_channel_id"),
        build_vc_event_embed(
            "VC_CREATED",
            user_name=str(member),
            user_id=member.id,
            channel_name=channel.name,
            channel_id=channel.id,
        ),
    )

    try:
        await member.move_to(channel, reason="Moved to temp channel")
        log_action("USER_MOVED", guild=guild, user=member, channel=channel)
    except discord.HTTPException as exc:
        log_action("CONFIG_ERROR", guild=guild, user=member, channel=channel, detail=f"move failed: {exc}")

    return channel


async def reuse_existing_channel(
    guild: discord.Guild, member: discord.Member, channel_id: int
) -> discord.VoiceChannel | None:
    """Move a member back into their existing temp channel and cancel its deletion."""
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.VoiceChannel):
        # Channel was deleted externally — caller should create a new one.
        unregister_channel(channel_id)
        return None

    cancel_deletion(channel_id)

    try:
        await member.move_to(channel, reason="Rejoined lobby — moved to existing temp channel")
        log_action("USER_MOVED", guild=guild, user=member, channel=channel, detail="reused existing")
    except discord.HTTPException as exc:
        log_action("CONFIG_ERROR", guild=guild, user=member, channel=channel, detail=f"move failed: {exc}")

    return channel


# ------------------------------------------------------------------ #
# Deletion
# ------------------------------------------------------------------ #


def cancel_deletion(channel_id: int) -> None:
    """Cancel a pending deletion task for a channel (e.g. someone rejoined)."""
    task = clear_delete_task(channel_id)
    if task and not task.done():
        task.cancel()
        log_action("DELETE_CANCELLED", channel=None, detail=f"channel_id={channel_id}")


async def schedule_deletion(channel: discord.VoiceChannel, delay: int) -> None:
    """Delete a voice channel after ``delay`` seconds if it is still empty."""
    if delay <= 0:
        # Immediate deletion path.
        await _delete_channel(channel)
        return

    await asyncio.sleep(delay)

    # Re-check emptiness after the wait.
    if channel.members:
        return

    await _delete_channel(channel)


async def _delete_channel(channel: discord.VoiceChannel) -> None:
    """Delete a temp channel and clean up ownership tracking."""
    try:
        await channel.delete(reason="Temp channel empty — autodelete")
        log_action("VC_DELETED", guild=channel.guild, channel=channel)
        settings = get_settings(channel.guild.id)
        await send_vc_log(
            channel.guild,
            settings.get("log_channel_id"),
            build_vc_event_embed(
                "VC_DELETED",
                channel_name=channel.name,
                channel_id=channel.id,
                detail="Empty temp channel auto-deleted.",
            ),
        )
    except discord.NotFound:
        pass  # Already deleted.
    except discord.Forbidden:
        log_action("PERMISSION_ERROR", guild=channel.guild, channel=channel, detail="delete forbidden")
    except discord.HTTPException as exc:
        log_action("CONFIG_ERROR", guild=channel.guild, channel=channel, detail=f"delete failed: {exc}")
    finally:
        unregister_channel(channel.id)
        # Drop per-channel metadata (welcome text, delay override) — v3.
        try:
            delete_channel_meta(get_db_path(), channel.id)
        except Exception:
            pass


def _delete_delay_for(channel: discord.VoiceChannel) -> int:
    """Autodelete delay for a channel: its /vc extend override, else guild default."""
    override = get_channel_delete_delay(get_db_path(), channel.id)
    if override is not None:
        return max(0, override)
    settings = get_settings(channel.guild.id)
    return settings.get("autodelete_seconds") or DEFAULT_AUTODELETE_SECONDS


def maybe_schedule_deletion(channel: discord.VoiceChannel) -> None:
    """If the channel is an empty temp channel, schedule its deletion."""
    if channel.members:
        return

    # Only manage channels we own.
    from bot.utils.ownership import get_ownership

    if get_ownership(channel.id) is None:
        return

    delay = _delete_delay_for(channel)

    cancel_deletion(channel.id)
    # v3: record the live deadline so the panel can show a countdown.
    set_delete_at(channel.id, time.monotonic() + delay)
    task = asyncio.create_task(schedule_deletion(channel, delay))
    set_delete_task(channel.id, task)


def extend_deletion(channel: discord.VoiceChannel, delay_seconds: int) -> bool:
    """Extend an empty temp channel's auto-delete delay (v3, ``/vc extend``).

    Persists the override and, when a deletion is currently scheduled,
    re-schedules it with the new delay. Returns False when the channel
    is not a tracked temp channel.
    """
    from bot.utils.ownership import get_ownership

    if get_ownership(channel.id) is None:
        return False
    cancel_deletion(channel.id)
    if channel.members:
        # Occupied: the override applies when the channel next empties.
        return True
    set_delete_at(channel.id, time.monotonic() + delay_seconds)
    task = asyncio.create_task(schedule_deletion(channel, delay_seconds))
    set_delete_task(channel.id, task)
    return True


# ------------------------------------------------------------------ #
# Orphan cleanup (called on startup)
# ------------------------------------------------------------------ #


async def cleanup_orphans(bot: discord.Client) -> None:
    """Delete empty temp channels left over from a previous bot session.

    Scans every configured category and removes empty voice channels that
    were created by this module. Normal voice channels are never touched.
    """
    for guild in bot.guilds:
        settings = all_settings().get(guild.id)
        if not settings:
            continue

        category_id = settings.get("category_id")
        if not category_id:
            continue

        category = guild.get_channel(category_id)
        if not isinstance(category, discord.CategoryChannel):
            continue

        for channel in category.voice_channels:
            # Skip non-empty channels
            if channel.members:
                continue
            # Skip the permanent voice channel
            permanent_id = get_permanent_channel_id()
            if permanent_id is not None and channel.id == permanent_id:
                continue
            # Only delete channels whose name matches our naming pattern
            if not channel.name.startswith(TEMP_CHANNEL_PREFIX):
                continue

            try:
                await channel.delete(reason="Orphan temp channel cleanup on startup")
                log_action("VC_DELETED", guild=guild, channel=channel, detail="orphan cleanup")
            except discord.NotFound:
                pass
            except discord.HTTPException as exc:
                log_action("CONFIG_ERROR", guild=guild, channel=channel, detail=f"orphan delete failed: {exc}")
