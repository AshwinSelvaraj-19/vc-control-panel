"""Centralized configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("bot.config")


class Config:
    """Immutable config sourced from environment variables."""

    DISCORD_TOKEN: str = os.getenv("DISCORD_TOKEN", "")
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_KEY: str = os.getenv("SUPABASE_KEY", "")
    PERMANENT_VOICE_CHANNEL_ID: str = os.getenv("PERMANENT_VOICE_CHANNEL_ID", "")

    # Optional: sync slash commands to one guild instantly instead of
    # globally (global sync can take up to an hour to propagate).
    GUILD_ID: str = os.getenv("GUILD_ID", "")

    # Directory for local SQLite data (settings fallback, presets, stats).
    DATA_DIR: str = os.getenv("DATA_DIR", "data")

    # Optional: voice channel whose voice-status line shows live VC stats.
    # Defaults to the Heaven Society public status channel.
    STATUS_CHANNEL_ID: str = os.getenv("STATUS_CHANNEL_ID", "1522597888528617625")

    def validate_supabase(self) -> bool:
        """Return True if both Supabase variables are present.

        Logs a clear error if either variable is missing. Never logs the
        actual value of SUPABASE_KEY.
        """
        if not self.SUPABASE_URL:
            logger.error("SUPABASE_URL is not set. Add it to your .env file or environment variables.")
            return False
        if not self.SUPABASE_KEY:
            logger.error("SUPABASE_KEY is not set. Add it to your .env file or environment variables.")
            return False
        return True

    @property
    def supabase_configured(self) -> bool:
        """True when both Supabase variables are present (no logging)."""
        return bool(self.SUPABASE_URL and self.SUPABASE_KEY)


config = Config()
