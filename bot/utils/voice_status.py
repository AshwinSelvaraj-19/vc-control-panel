"""Dynamic status manager for the public Heaven voice channel.

v2: the status line now shows live VC count, total members in voice, and
the 3 busiest channels, built by the pure :func:`build_status_text` so it
can be unit-tested. The channel id is configurable via ``STATUS_CHANNEL_ID``
in the environment (see :mod:`bot.config`).
"""

from __future__ import annotations

import logging

import aiohttp
import discord

from bot.config import config

logger = logging.getLogger("bot.voice_status")

DISCORD_API_BASE = "https://discord.com/api/v10"

# ------------------------------------------------------------------ #
# Public VC where the dynamic channel status is displayed.
# Overridable with the STATUS_CHANNEL_ID environment variable.
# ------------------------------------------------------------------ #
STATUS_CHANNEL_ID = 1522597888528617625


def get_status_channel_id() -> int:
    """Return the configured status channel id (env override wins)."""
    try:
        return int(config.STATUS_CHANNEL_ID)
    except (TypeError, ValueError):
        return STATUS_CHANNEL_ID


def get_voice_user_count(guild: discord.Guild) -> int:
    """Return the number of members currently connected to voice/stage channels.

    Bots are included in the count.
    """

    members: set[int] = set()

    for channel in guild.voice_channels:
        for member in channel.members:
            members.add(member.id)

    for channel in guild.stage_channels:
        for member in channel.members:
            members.add(member.id)

    return len(members)


def get_busiest_channels(
    guild: discord.Guild,
    *,
    limit: int = 3,
) -> list[tuple[str, int]]:
    """Return the ``limit`` busiest voice channels as ``(name, members)``.

    Channels with no members are skipped. Ties are broken by name so the
    result is deterministic.
    """
    ranked = [
        (channel.name, len(channel.members))
        for channel in guild.voice_channels
        if channel.members
    ]
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return ranked[:limit]


def build_status_text(
    *,
    member_count: int,
    voice_count: int,
    voice_channel_count: int,
    busiest: list[tuple[str, int]] | None = None,
) -> str:
    """Build the voice-status line shown on the public status VC.

    Discord voice statuses are short (max 500 chars), so the busiest
    channels are trimmed to three short entries. The animated-emoji
    prefixes are the Heaven Society custom emojis; the text still reads
    fine in servers that do not have them.
    """
    status = (
        f"<a:members:1484600884926349402> "
        f"Members: {member_count} • "
        f"<a:voice:1502983156687437884> "
        f"Voice: {voice_count} in {voice_channel_count} VCs"
    )
    if busiest:
        top = " • ".join(
            f"{name} ({count})" for name, count in busiest[:3]
        )
        candidate = f"{status} • 🔥 {top}"
        if len(candidate) <= 500:
            status = candidate
    return status


async def update_voice_status(guild: discord.Guild) -> None:
    """Update the public VC with current server statistics."""

    # -------------------------------------------------------------- #
    # Get the dedicated public status VC.
    # -------------------------------------------------------------- #
    status_channel_id = get_status_channel_id()
    channel = guild.get_channel(status_channel_id)

    if channel is None:
        logger.warning(
            "Status VC %s was not found in guild %s.",
            status_channel_id,
            guild.id,
        )
        return

    if not isinstance(channel, discord.VoiceChannel):
        logger.warning(
            "Status channel %s is not a voice channel.",
            status_channel_id,
        )
        return

    # -------------------------------------------------------------- #
    # Server member count.
    # -------------------------------------------------------------- #
    member_count = (
        guild.member_count
        or len(guild.members)
    )

    # -------------------------------------------------------------- #
    # Current voice count.
    # Bots are intentionally included.
    # -------------------------------------------------------------- #
    voice_count = get_voice_user_count(guild)

    # -------------------------------------------------------------- #
    # Live VC count + busiest channels (v2).
    # -------------------------------------------------------------- #
    voice_channel_count = sum(
        1 for ch in guild.voice_channels if ch.members
    )
    busiest = get_busiest_channels(guild)

    # -------------------------------------------------------------- #
    # Dynamic status text.
    # -------------------------------------------------------------- #
    status = build_status_text(
        member_count=member_count,
        voice_count=voice_count,
        voice_channel_count=voice_channel_count,
        busiest=busiest,
    )

    # -------------------------------------------------------------- #
    # Discord Voice Status API endpoint.
    # -------------------------------------------------------------- #
    url = (
        f"{DISCORD_API_BASE}"
        f"/channels/{status_channel_id}/voice-status"
    )

    headers = {
        "Authorization": f"Bot {config.DISCORD_TOKEN}",
        "Content-Type": "application/json",
    }

    try:
        timeout = aiohttp.ClientTimeout(total=10)

        async with aiohttp.ClientSession(
            timeout=timeout
        ) as session:

            async with session.put(
                url,
                headers=headers,
                json={"status": status},
            ) as response:

                body = await response.text()

                # -------------------------------------------------- #
                # Success
                # -------------------------------------------------- #
                if response.status in (200, 204):
                    logger.info(
                        "Public VC status updated successfully: %s",
                        status,
                    )
                    return

                # -------------------------------------------------- #
                # Discord API failure
                # -------------------------------------------------- #
                logger.error(
                    "Public VC status update failed. "
                    "HTTP %s: %s",
                    response.status,
                    body[:500],
                )

    except aiohttp.ClientError as exc:
        logger.error(
            "Network error while updating public VC status: %s",
            exc,
        )

    except Exception:
        logger.exception(
            "Unexpected error while updating public VC status."
        )