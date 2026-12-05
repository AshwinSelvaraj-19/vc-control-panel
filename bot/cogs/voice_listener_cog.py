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

v3 additions:
- **Batched stats** — sessions accumulate in memory
  (:class:`bot.session_accumulator.SessionAccumulator`) and flush to
  SQLite at most once per minute, instead of a disk write per join/leave.
- **Debounced live panels** — voice-state bursts coalesce into one
  panel refresh per channel per 5 s, and the edit is skipped entirely
  when nothing visible changed.
- **Multi-lobby** — any configured lobby (legacy or extra) triggers
  creation, each with its own category and default preset.
- **Owner AFK auto-transfer** — an idle temp-VC owner hands ownership to
  the longest-present member instead of the channel dying with them.
- **Per-channel welcome** — joiners of a temp VC with a welcome message
  get it by DM (best effort, never blocks the join).
"""

from __future__ import annotations

import asyncio
import logging
import time

import discord
from discord.ext import commands

from bot.constants import (
    IDLE_SWEEP_INTERVAL_SECONDS,
    PANEL_REFRESH_DEBOUNCE_SECONDS,
    SESSION_FLUSH_INTERVAL_SECONDS,
    SESSION_STALE_SECONDS,
    USER_CREATE_COOLDOWN,
)
from bot.debounce import Debouncer
from bot.idle import decide_idle_action, is_idle_state, pick_next_owner
from bot.knock import knock_store
from bot.lobbies import render_welcome, resolve_lobby
from bot.session_accumulator import SessionAccumulator
from bot.settings_store import get_db_path, get_settings
from bot.utils.logging_utils import log_action
from bot.utils.ownership import (
    clear_owner_overwrites,
    get_channel_for_user,
    get_ownership,
    grant_owner_overwrites,
    is_on_cooldown,
    mark_cooldown,
    transfer_channel,
)
from bot.utils.permanent_voice import on_bot_voice_state_update
from bot.utils.temp_channels import (
    cancel_deletion,
    check_temp_creation_allowed,
    create_temp_channel,
    maybe_schedule_deletion,
    reuse_existing_channel,
)
from bot.utils.vc_control_panel import refresh_panel_for_channel
from bot.utils.voice_status import update_voice_status
from bot.vc_data import (
    get_channel_welcome,
    get_lobby,
    get_open_sessions,
    list_lobbies,
)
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
        # v3: batched voice sessions (flush ≤ once per minute).
        self.sessions = SessionAccumulator()
        # v3: coalesce voice-state bursts into one panel refresh per
        # channel per 5 s.
        self._panel_debouncer = Debouncer(
            delay=PANEL_REFRESH_DEBOUNCE_SECONDS
        )
        self._last_stale_sweep: float = 0.0

    async def cog_load(self) -> None:
        """Start the periodic idle sweep."""
        self._idle_task = asyncio.create_task(
            self._idle_sweep_loop(), name="heaven-idle-sweep"
        )

    async def cog_unload(self) -> None:
        """Stop the periodic idle sweep and flush pending sessions."""
        if self._idle_task is not None and not self._idle_task.done():
            self._idle_task.cancel()
            try:
                await self._idle_task
            except asyncio.CancelledError:
                pass
        self._panel_debouncer.cancel_all()
        # Final flush so no session time is lost on shutdown (v3).
        try:
            await asyncio.to_thread(self.sessions.flush, get_db_path())
        except Exception:
            logger.exception("Final session flush failed on unload.")

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        # --- Session tracking (v3: in-memory accumulator) ------------------ #
        self._track_session(member, before, after)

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

        # --- Live panel refresh (v3: debounced, diffed) ---------------------- #
        for channel in {before.channel, after.channel}:
            if isinstance(channel, discord.VoiceChannel):
                self._schedule_panel_refresh(channel)

    def _schedule_panel_refresh(self, channel: discord.VoiceChannel) -> None:
        """Schedule a debounced live refresh of a channel's panel (v3)."""
        key = f"panel:{channel.id}"

        async def _refresh() -> None:
            await refresh_panel_for_channel(channel, bot=self.bot)

        self._panel_debouncer.schedule(key, _refresh)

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
    # Session tracking (v3: accumulator, no disk I/O per event)
    # ------------------------------------------------------------------ #

    def _track_session(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        """Open/close a voice session in the in-memory accumulator.

        Join (or move into a channel) opens a session; leave (or move out)
        closes it. A move closes the old session and opens a new one so
        per-channel time stays accurate. Nothing is written to disk here —
        the sweep flushes at most once per minute.
        """
        if member.bot:
            return
        joined = after.channel is not None and after.channel != before.channel
        left = before.channel is not None and before.channel != after.channel
        if left and joined:
            # A move: close the old session, open a new one.
            if isinstance(after.channel, discord.VoiceChannel):
                self.sessions.move(
                    member.guild.id, member.id, after.channel.id
                )
        elif left:
            self.sessions.leave(member.guild.id, member.id)
        elif joined and isinstance(after.channel, discord.VoiceChannel):
            self.sessions.join(
                member.guild.id, member.id, after.channel.id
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
        """Every minute: idle sweep + session flush + stale sweep (v3)."""
        try:
            while not self.bot.is_closed():
                await asyncio.sleep(IDLE_SWEEP_INTERVAL_SECONDS)
                try:
                    await self._idle_sweep_once()
                except Exception:
                    logger.exception("Idle sweep failed.")
                try:
                    # Batched stats flush (v3): at most once per minute.
                    await asyncio.to_thread(
                        self.sessions.flush_due,
                        get_db_path(),
                        interval_seconds=SESSION_FLUSH_INTERVAL_SECONDS,
                    )
                except Exception:
                    logger.exception("Session flush failed.")
                try:
                    knock_store.prune()
                except Exception:
                    logger.exception("Knock prune failed.")
                # Hourly stale-session sweep (v3).
                now = time.time()
                if now - self._last_stale_sweep >= 3600:
                    self._last_stale_sweep = now
                    dropped = self.sessions.sweep_stale(
                        max_age_seconds=SESSION_STALE_SECONDS, now=now
                    )
                    if dropped:
                        logger.info(
                            "Swept %d stale open voice sessions.", dropped
                        )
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
                # --- v3: idle owner auto-transfer ------------------------ #
                await self._maybe_transfer_idle_owner(
                    guild, channel, members, threshold, now
                )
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

    async def _maybe_transfer_idle_owner(
        self,
        guild: discord.Guild,
        channel: discord.VoiceChannel,
        members: list[discord.Member],
        threshold_minutes: int,
        now_mono: float,
    ) -> None:
        """Auto-transfer ownership when the temp-VC owner is idle (v3).

        The owner must be muted+deafened past the idle threshold, and at
        least one other member must be present to take over. The new owner
        is the longest-present member. The old owner's idle marker is
        cleared so the transfer happens once.
        """
        ownership = get_ownership(channel.id)
        if ownership is None or len(members) < 2:
            return
        owner_id = ownership.owner
        since = self._idle_since.get((guild.id, owner_id))
        if since is None:
            return
        if now_mono - since < threshold_minutes * 60:
            return
        # Longest-present member: accumulator first, SQLite open sessions
        # as fallback (a member whose session already flushed has no
        # in-memory start time).
        starts = self.sessions.active_starts(guild.id)
        if not starts:
            for row in get_open_sessions(get_db_path(), guild.id):
                starts[int(row["user_id"])] = float(row["started_at"])
        candidates = [
            (m.id, starts.get(m.id, time.time()))
            for m in members
        ]
        new_owner_id = pick_next_owner(candidates, owner_id)
        if new_owner_id is None:
            return
        new_owner = guild.get_member(new_owner_id)
        old_owner = guild.get_member(owner_id)
        if new_owner is None:
            return
        try:
            transfer_channel(channel.id, new_owner_id)
            await grant_owner_overwrites(
                channel, new_owner, "Idle owner auto-transfer"
            )
            if old_owner is not None:
                await clear_owner_overwrites(
                    channel, old_owner, "Idle owner auto-transfer"
                )
        except (discord.Forbidden, discord.HTTPException) as exc:
            logger.warning(
                "Idle owner auto-transfer failed for channel %s: %s",
                channel.id,
                exc,
            )
            return
        self._idle_since.pop((guild.id, owner_id), None)
        detail = (
            f"Owner idle for {int((now_mono - since) // 60)} min — "
            f"ownership moved to {new_owner}."
        )
        log_action(
            "VC_OWNER_AUTO_TRANSFER",
            guild=guild,
            user=new_owner,
            channel=channel,
            detail=detail,
        )
        settings = get_settings(guild.id)
        await send_vc_log(
            guild,
            settings.get("log_channel_id"),
            build_vc_event_embed(
                "VC_OWNER_AUTO_TRANSFER",
                user_name=str(new_owner),
                user_id=new_owner_id,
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
        """If the member joined a lobby, reuse or auto-create their temp VC."""

        settings = get_settings(member.guild.id)
        # v3: resolve against the legacy lobby AND the multi-lobby list.
        lobby = resolve_lobby(
            channel.id,
            legacy_lobby_id=settings.get("lobby_id"),
            legacy_category_id=settings.get("category_id"),
            lobbies=list_lobbies(get_db_path(), member.guild.id),
        )

        if lobby is None:
            await self._log_voice_event(member, channel, "VC_JOIN")
            # v3: per-channel welcome for temp VCs.
            await self._maybe_send_welcome(member, channel)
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

        category = member.guild.get_channel(lobby["category_id"])
        preset_name = lobby.get("preset_name")
        await create_temp_channel(
            member.guild,
            member,
            category=category
            if isinstance(category, discord.CategoryChannel)
            else None,
            preset_name=preset_name,
        )

    async def _maybe_send_welcome(
        self,
        member: discord.Member,
        channel: discord.abc.VoiceChannel,
    ) -> None:
        """DM a temp VC's welcome message to a joiner (v3, best effort)."""
        if member.bot or not isinstance(channel, discord.VoiceChannel):
            return
        if get_ownership(channel.id) is None:
            return
        if channel.id == get_settings(member.guild.id).get("lobby_id"):
            return
        welcome = get_channel_welcome(get_db_path(), channel.id)
        if not welcome:
            return
        text = render_welcome(welcome, member_name=member.display_name)
        if not text:
            return
        try:
            await member.send(
                f"💬 **{channel.name}**\n{text}"
            )
        except (discord.Forbidden, discord.HTTPException):
            pass  # DMs closed — the join is not blocked by this.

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
        if get_lobby(get_db_path(), channel.guild.id, channel.id) is not None:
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
