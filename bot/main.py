"""Bot entry point — loads cogs and starts the bot.

v2 uses real slash commands (``/vc lock``, ``/settings vc limit 5`` …).
The v1 mention-prefix commands (``@Bot ?vc lock``) are removed — the
README always described slash commands, and v2 makes that true.

Usage::

    python main.py                 # start the bot
    python main.py --check-config  # validate configuration, exit 0/1
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

import discord
from discord.ext import commands

from bot.config import config
from bot.settings_store import get_db_path, preload_all_settings
from bot.utils.permanent_voice import (
    connect_to_permanent_voice,
    get_permanent_channel_id,
)
from bot.utils.temp_channels import cleanup_orphans
from bot.utils.voice_status import (
    get_voice_user_count,
    update_voice_status,
)


# ------------------------------------------------------------------
# Logging
# ------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

logger = logging.getLogger("bot")


# ------------------------------------------------------------------
# Discord intents
# ------------------------------------------------------------------

intents = discord.Intents.default()

intents.voice_states = True
intents.guilds = True
intents.members = True
intents.message_content = True


# ------------------------------------------------------------------
# Bot
# ------------------------------------------------------------------

class VCBot(commands.Bot):
    """Bot subclass with cogs auto-loaded on startup."""

    def __init__(self) -> None:
        super().__init__(
            # No text commands in v2 — slash commands only. The prefix is
            # kept only because commands.Bot requires one.
            command_prefix="!",
            intents=intents,
            help_command=None,
            strip_after_prefix=True,
        )

        # Single background task for activity rotation.
        self._activity_task: asyncio.Task[None] | None = None

        # Current activity position.
        self._activity_index = 0

    # ------------------------------------------------------------------
    # Cog loading + slash sync
    # ------------------------------------------------------------------

    async def setup_hook(self) -> None:
        """Load production cogs and sync slash commands."""

        from bot.cogs import (
            CreateCommandsCog,
            HelpCog,
            SettingsCog,
            VoiceListenerCog,
            VcCommandsCog,
        )

        # v3: load cogs concurrently instead of one by one — startup is
        # bound by the slowest cog, not the sum of all five.
        started = asyncio.get_running_loop().time()
        await asyncio.gather(
            self.add_cog(SettingsCog(self)),
            self.add_cog(VoiceListenerCog(self)),
            self.add_cog(VcCommandsCog(self)),
            self.add_cog(CreateCommandsCog(self)),
            self.add_cog(HelpCog(self)),
        )
        elapsed_ms = (asyncio.get_running_loop().time() - started) * 1000
        logger.info(
            "Production cogs loaded successfully in %.0f ms.", elapsed_ms
        )

        # Sync slash commands: to one guild instantly when GUILD_ID is
        # set, otherwise globally (can take up to an hour to propagate).
        if config.GUILD_ID:
            try:
                guild_id = int(config.GUILD_ID)
            except ValueError:
                logger.error("GUILD_ID is not a valid integer: %r", config.GUILD_ID)
                guild_id = 0
            if guild_id:
                guild = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                logger.info("Slash commands synced to guild %s.", guild_id)
                return
        await self.tree.sync()
        logger.info("Slash commands synced globally.")

    # ------------------------------------------------------------------
    # Discord ready event
    # ------------------------------------------------------------------

    async def on_ready(self) -> None:
        """Initialize Heaven after connecting to Discord."""

        if self.user is None:
            return

        logger.info(
            "Logged in as %s (ID: %s)",
            self.user,
            self.user.id,
        )

        # Load saved settings.
        await asyncio.to_thread(
            preload_all_settings
        )

        # Clean up orphaned temporary channels.
        await cleanup_orphans(self)

        logger.info(
            "Orphan cleanup complete."
        )

        # Connect to Heaven's permanent VC.
        await connect_to_permanent_voice(self)

        # --------------------------------------------------------------
        # Initialize VC status
        # --------------------------------------------------------------

        for guild in self.guilds:
            try:
                await update_voice_status(guild)

            except Exception:
                logger.exception(
                    "Failed to initialize voice status "
                    "for guild %s.",
                    guild.id,
                )

        # --------------------------------------------------------------
        # Start activity rotation once
        # --------------------------------------------------------------

        if (
            self._activity_task is None
            or self._activity_task.done()
        ):
            self._activity_task = asyncio.create_task(
                self._rotate_activity(),
                name="heaven-activity-rotation",
            )

            logger.info(
                "Heaven activity rotation started."
            )

    # ------------------------------------------------------------------
    # Activity rotation
    # ------------------------------------------------------------------

    async def _rotate_activity(self) -> None:
        """Rotate Heaven's Discord activity every 60 seconds."""

        try:
            while not self.is_closed():

                # ------------------------------------------------------
                # Find guild containing permanent Heaven VC
                # ------------------------------------------------------

                target_guild: discord.Guild | None = None

                permanent_channel_id = (
                    get_permanent_channel_id()
                )

                if permanent_channel_id is not None:

                    for guild in self.guilds:

                        channel = guild.get_channel(
                            permanent_channel_id
                        )

                        if isinstance(
                            channel,
                            discord.VoiceChannel,
                        ):
                            target_guild = guild
                            break

                # ------------------------------------------------------
                # Fallback to first guild
                # ------------------------------------------------------

                if (
                    target_guild is None
                    and self.guilds
                ):
                    target_guild = self.guilds[0]

                # ------------------------------------------------------
                # No guild available
                # ------------------------------------------------------

                if target_guild is None:

                    await self.change_presence(
                        activity=discord.Activity(
                            type=discord.ActivityType.watching,
                            name="over Heaven",
                        )
                    )

                    await asyncio.sleep(60)
                    continue

                # ------------------------------------------------------
                # Get current statistics
                # ------------------------------------------------------

                voice_count = get_voice_user_count(
                    target_guild
                )

                member_count = (
                    target_guild.member_count
                    or len(target_guild.members)
                )

                # ------------------------------------------------------
                # Nobody in VC
                # ------------------------------------------------------

                if voice_count == 0:

                    activity_text = (
                        "☾ Heaven is quiet"
                    )

                # ------------------------------------------------------
                # Users are in VC
                # ------------------------------------------------------

                else:

                    activities = [
                        "𖤐 Watching over Heaven",
                        (
                            f"𖦹 {member_count} "
                            "souls in Heaven"
                        ),
                        (
                            f"◈ {voice_count} "
                            "souls in voice"
                        ),
                        "⛧ Protecting the Society",
                    ]

                    activity_text = activities[
                        self._activity_index
                        % len(activities)
                    ]

                    self._activity_index += 1

                # ------------------------------------------------------
                # Update Discord presence
                # ------------------------------------------------------

                await self.change_presence(
                    activity=discord.Activity(
                        type=discord.ActivityType.watching,
                        name=activity_text,
                    )
                )

                logger.debug(
                    "Discord activity updated: %s",
                    activity_text,
                )

                # Rotate every 60 seconds.
                await asyncio.sleep(60)

        except asyncio.CancelledError:

            logger.debug(
                "Heaven activity rotation stopped."
            )

            raise

        except Exception:

            logger.exception(
                "Unexpected error in Heaven activity rotation."
            )

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    async def close(self) -> None:
        """Cleanly stop background tasks before shutdown."""

        if (
            self._activity_task is not None
            and not self._activity_task.done()
        ):

            self._activity_task.cancel()

            try:
                await self._activity_task

            except asyncio.CancelledError:
                pass

        # v3: flush batched voice sessions so no time is lost on shutdown.
        listener = self.get_cog("VoiceListenerCog")
        accumulator = getattr(listener, "sessions", None)
        if accumulator is not None:
            try:
                await asyncio.to_thread(accumulator.flush, get_db_path())
            except Exception:
                logger.exception("Session flush failed on shutdown.")

        await super().close()


# ------------------------------------------------------------------
# Config check
# ------------------------------------------------------------------

def check_config() -> int:
    """Validate configuration without connecting to Discord.

    Prints a summary and returns 0 when the bot can start, 1 otherwise.
    Never prints secret values.
    """
    import time as _time

    started = _time.monotonic()
    ok = True
    print("Heaven VC Control — configuration check")
    print("----------------------------------------")
    if config.DISCORD_TOKEN:
        print("DISCORD_TOKEN: set")
    else:
        print("DISCORD_TOKEN: MISSING — set it in .env or the environment")
        ok = False
    if config.supabase_configured:
        print("Supabase: configured (settings stored in Supabase)")
    else:
        print(
            "Supabase: not configured — settings will use local SQLite "
            f"({get_db_path()})"
        )
    if config.PERMANENT_VOICE_CHANNEL_ID:
        print("PERMANENT_VOICE_CHANNEL_ID: set")
    else:
        print("PERMANENT_VOICE_CHANNEL_ID: not set (permanent VC disabled)")
    if config.GUILD_ID:
        print(f"GUILD_ID: {config.GUILD_ID} (slash commands sync to this guild)")
    else:
        print("GUILD_ID: not set (slash commands sync globally)")
    print(f"DATA_DIR: {config.DATA_DIR}")
    print("----------------------------------------")
    print("OK" if ok else "FAILED")
    # v3: timing line so a slow config check is visible, not mysterious.
    elapsed_ms = (_time.monotonic() - started) * 1000
    print(f"Checked in {elapsed_ms:.0f} ms.")
    return 0 if ok else 1


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        prog="heaven-vc-control",
        description=(
            "Heaven VC Control — free open-source Discord voice channel "
            "control bot (slash commands, temp VCs, control panel)."
        ),
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration and exit without connecting to Discord.",
    )
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    """Start the Discord bot. Returns a process exit code."""
    args = parse_args(argv)

    if args.check_config:
        return check_config()

    if not config.DISCORD_TOKEN:

        logger.error(
            "DISCORD_TOKEN is not set. "
            "Add it to your environment variables."
        )

        return 1

    bot = VCBot()

    async with bot:
        await bot.start(
            config.DISCORD_TOKEN
        )

    return 0


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
