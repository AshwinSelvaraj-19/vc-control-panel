"""Listens for voice state updates to create and delete temporary channels.

v2 additions:
- **Auto-create on lobby join** — joining the Join to Create lobby now
  creates the member's temp VC automatically (the v1 ``create_temp_channel``
  helper existed but was never called from the listener; the README
  already described this behaviour). ``/create vc`` is still available
  for a custom name.
- **Voice stats** — every voice session (join → leave) is recorded in
  SQLite for ``/vc stats`` and ``/vc leaderboard``.
- **Idle handling** — members who are muted+deafened and alone in a
  channel for the configured idle timeout are moved to the AFK channel
  (or disconnected when the server has no AFK channel).
- **VC logging** — joins, leaves and moves are posted to the configured
  log channel as embeds.
"""

from __future__ import annotations

import asyncio
import logging
import time

import discord
from discord.ext import commands

from bot.constants import IDLE_SWEEP_INTERVAL_SECONDS, USER_CREATE_COOLDOWN
from bot.idle import decide_idle_action, is_idle_state
from bot.settings_store import get_db_path, get_settings
from bot.utils.logging_utils import log_action
from bot.utils.ownership import (
    get_channel_for_user,
    is_on_cooldown,
    mark_cooldown,
)
from bot.utils.permanent_voice import on_bot_voice_state_update
from bot.utils.temp_channels import (
    cancel_deletion,
    check_temp_creation_allowed,
    create_temp_channel,
    maybe_schedule_deletion,
    reuse_existing_channel,
)
from bot.utils.voice_status import update_voice_status
from bot.vc_data import end_session, start_session
from bot.vc_logging import build_vc_event_embed, send_vc_log

logger = logging.getLogger("bot.vc")


class VoiceListenerCog(commands.Cog):
    """Handles ``on_voice_state_update`` events for temp channel lifecycle."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._status_tasks: dict[int, asyncio.Task[None]] = {}
        # (guild_id, user_id) -> monotonic timestamp when the member
        # became muted+deafened. Cleared when they unmute/undeafen.
        self._idle_since: dict[tuple[int, int], float] = {}
        self._idle_task: asyncio.Task[None] | None = None

    async def cog_load(self) -> None:
        """Start the periodic idle sweep."""
        self._idle_task = asyncio.create_task(
            self._idle_sweep_loop(), name="heaven-idle-sweep"
        )

    async def cog_unload(self) -> None:
        """Stop the periodic idle sweep."""
        if self._idle_task is not None and not self._idle_task.done():
            self._idle_task.cancel()
            try:
                await self._idle_task
            except asyncio.CancelledError:
                pass

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        # --- Session tracking (v2) ------------------------------------------ #
        await self._track_session(member, before, after)

        # --- Idle state tracking (v2) --------------------------------------- #
        self._track_idle_state(member, before, after)

        # --- Joining a channel ------------------------------------------------ #
        if after.channel is not None and after.channel != before.channel:
            await self._handle_join(member, after.channel)

        # --- Leaving a channel ------------------------------------------------ #
        if before.channel is not None and before.channel != after.channel:
            await self._handle_leave(member, before.channel)

        # --- Permanent voice reconnection ------------------------------------- #
        # Check if the bot itself was disconnected and trigger reconnection if needed.
        on_bot_voice_state_update(self.bot, member, before, after)

        # --- Dynamic permanent VC status -------------------------------------- #
        await self._schedule_voice_status_update(member.guild)

    async def _schedule_voice_status_update(
        self,
        guild: discord.Guild,
    ) -> None:
        """Schedule a debounced permanent VC status update."""

        existing_task = self._status_tasks.get(guild.id)

        if existing_task is not None and not existing_task.done():
            existing_task.cancel()

        async def delayed_update() -> None:
            try:
                await asyncio.sleep(1.0)
                await update_voice_status(guild)

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception(
                    "Failed to update voice status for guild %s.",
                    guild.id,
                )

            finally:
                current_task = self._status_tasks.get(guild.id)

                if current_task is asyncio.current_task():
                    self._status_tasks.pop(guild.id, None)

        self._status_tasks[guild.id] = asyncio.create_task(
            delayed_update()
        )

    # ------------------------------------------------------------------ #
    # Session tracking (v2)
    # ------------------------------------------------------------------ #

    async def _track_session(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Open/close a voice session row in SQLite.

        Join (or move into a channel) opens a session; leave (or move out)
        closes it. A move closes the old session and opens a new one so
        per-channel time stays accurate.
        """
        if member.bot:
            return
        db_path = get_db_path()
        joined = after.channel is not None and after.channel != before.channel
        left = before.channel is not None and before.channel != after.channel
        try:
            if left:
                end_session(db_path, member.guild.id, member.id)
            if joined and isinstance(after.channel, discord.VoiceChannel):
                start_session(
                    db_path, member.guild.id, member.id, after.channel.id
                )
        except Exception:
            logger.exception(
                "Failed to track voice session for user %s.", member.id
            )

    # ------------------------------------------------------------------ #
    # Idle state tracking (v2)
    # ------------------------------------------------------------------ #

    def _track_idle_state(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Record when a member becomes muted+deafened (and clear on change)."""
        if member.bot or after.channel is None:
            self._idle_since.pop((member.guild.id, member.id), None)
            return
        idle = is_idle_state(
            self_mute=after.self_mute,
            self_deaf=after.self_deaf,
            mute=after.mute,
            deaf=after.deaf,
        )
        key = (member.guild.id, member.id)
        if idle:
            self._idle_since.setdefault(key, time.monotonic())
        else:
            self._idle_since.pop(key, None)

    async def _idle_sweep_loop(self) -> None:
        """Every minute, move idle members to AFK (or disconnect them)."""
        try:
            while not self.bot.is_closed():
                await asyncio.sleep(IDLE_SWEEP_INTERVAL_SECONDS)
                try:
                    await self._idle_sweep_once()
                except Exception:
                    logger.exception("Idle sweep failed.")
        except asyncio.CancelledError:
            raise

    async def _idle_sweep_once(self) -> None:
        """One pass over all guilds: act on members past the idle timeout."""
        now = time.monotonic()
        for guild in list(self.bot.guilds):
            settings = get_settings(guild.id)
            threshold = int(settings.get("idle_minutes") or 0)
            if threshold <= 0:
                continue
            afk_channel = guild.afk_channel
            for channel in guild.voice_channels:
                members = list(channel.members)
                alone = len(members) == 1
                for member in members:
                    if member.bot:
                        continue
                    key = (guild.id, member.id)
                    since = self._idle_since.get(key)
                    if since is None:
                        continue
                    idle_seconds = now - since
                    action = decide_idle_action(
                        idle=True,
                        alone=alone,
                        idle_seconds=idle_seconds,
                        threshold_minutes=threshold,
                        afk_channel_id=afk_channel.id if afk_channel else None,
                    )
                    if action is None:
                        continue
                    self._idle_since.pop(key, None)
                    try:
                        if action == "move_afk" and afk_channel is not None:
                            await member.move_to(
                                afk_channel, reason="Idle in voice channel"
                            )
                            detail = f"Idle for {int(idle_seconds // 60)} min — moved to AFK."
                        else:
                            await member.move_to(
                                None, reason="Idle in voice channel"
                            )
                            detail = f"Idle for {int(idle_seconds // 60)} min — disconnected (no AFK channel)."
                    except (discord.Forbidden, discord.HTTPException) as exc:
                        logger.warning(
                            "Idle action failed for user %s: %s", member.id, exc
                        )
                        continue
                    log_action(
                        "VC_IDLE_MOVE",
                        guild=guild,
                        user=member,
                        channel=channel,
                        detail=detail,
                    )
                    await send_vc_log(
                        guild,
                        settings.get("log_channel_id"),
                        build_vc_event_embed(
                            "VC_IDLE_MOVE",
                            user_name=str(member),
                            user_id=member.id,
                            channel_name=channel.name,
                            channel_id=channel.id,
                            detail=detail,
                        ),
                    )

    # ------------------------------------------------------------------ #
    # Handlers
    # ------------------------------------------------------------------ #

    async def _handle_join(
        self,
        member: discord.Member,
        channel: discord.abc.VoiceChannel,
    ) -> None:
        """If the member joined the lobby, reuse or auto-create their temp VC."""

        settings = get_settings(member.guild.id)
        lobby_id = settings.get("lobby_id")

        if not lobby_id or channel.id != lobby_id:
            await self._log_voice_event(member, channel, "VC_JOIN")
            return

        # The lobby itself should never be auto-deleted.
        cancel_deletion(channel.id)

        # --- Reuse existing channel if user has one ------------------------- #
        existing_id = get_channel_for_user(member.id)

        if existing_id is not None:
            reused = await reuse_existing_channel(
                member.guild,
                member,
                existing_id,
            )

            if reused is not None:
                return

            # If reuse returned None the channel was deleted externally —
            # fall through and create a fresh one below.

        # --- Auto-create a temp channel on lobby join (v2) ------------------ #
        # v1 only reused an existing channel here; creation required the
        # explicit /create vc command. The README always described
        # auto-creation on lobby join, so v2 wires it up (guarded by the
        # same anti-spam cooldown / max-channel checks as /create vc).
        allowed, reason = check_temp_creation_allowed(member.guild, member)
        if not allowed:
            logger.info(
                "Lobby auto-create blocked for user %s: %s", member.id, reason
            )
            try:
                await member.send(
                    f"Heaven couldn't create your temp VC: {reason}"
                )
            except (discord.Forbidden, discord.HTTPException):
                pass
            return

        # Short per-join cooldown (v1 constant) so a reconnect storm
        # cannot create channels in a loop.
        if is_on_cooldown(member.id, USER_CREATE_COOLDOWN):
            return
        mark_cooldown(member.id)

        await create_temp_channel(member.guild, member)

    async def _handle_leave(
        self,
        member: discord.Member,
        channel: discord.abc.VoiceChannel,
    ) -> None:
        """If a temp channel is now empty, schedule its deletion."""

        await self._log_voice_event(member, channel, "VC_LEAVE")

        if not isinstance(channel, discord.VoiceChannel):
            return

        if channel.members:
            return

        # Skip the lobby channel — it should never be auto-deleted.
        settings = get_settings(channel.guild.id)

        if channel.id == settings.get("lobby_id"):
            return

        maybe_schedule_deletion(channel)

    async def _log_voice_event(
        self,
        member: discord.Member,
        channel: discord.abc.VoiceChannel,
        event: str,
    ) -> None:
        """Post a join/leave embed to the guild's VC log channel."""
        if member.bot:
            return
        settings = get_settings(member.guild.id)
        log_channel_id = settings.get("log_channel_id")
        if not log_channel_id:
            return
        channel_name = getattr(channel, "name", "Unknown channel")
        channel_id = getattr(channel, "id", None)
        await send_vc_log(
            member.guild,
            log_channel_id,
            build_vc_event_embed(
                event,
                user_name=str(member),
                user_id=member.id,
                channel_name=channel_name,
                channel_id=channel_id,
            ),
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(VoiceListenerCog(bot))
