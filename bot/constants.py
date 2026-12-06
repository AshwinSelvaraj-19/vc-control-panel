"""Centralized constants for the VC control module.

All magic numbers live here so they can be referenced from a single source of
truth and tuned without touching business logic.
"""

from __future__ import annotations

# ------------------------------------------------------------------ #
# Bitrate (kbps input → stored as bps)
# ------------------------------------------------------------------ #
MIN_BITRATE: int = 8
MAX_BITRATE: int = 384
DEFAULT_BITRATE: int = 64_000  # bps

# ------------------------------------------------------------------ #
# User limit
# ------------------------------------------------------------------ #
MIN_LIMIT: int = 0  # 0 = unlimited
MAX_LIMIT: int = 99
DEFAULT_LIMIT: int = 5

# ------------------------------------------------------------------ #
# Autodelete delay (seconds)
# ------------------------------------------------------------------ #
MIN_DELETE_DELAY: int = 0
MAX_DELETE_DELAY: int = 3600
DEFAULT_AUTODELETE_SECONDS: int = 60  # 60 seconds

# ------------------------------------------------------------------ #
# Rate limiting
# ------------------------------------------------------------------ #
USER_CREATE_COOLDOWN: int = 5  # seconds between temp channel creations per user
COMMAND_COOLDOWN: int = 3  # seconds between VC commands (rename, muteall, movall)

# ------------------------------------------------------------------ #
# Temp channel naming
# ------------------------------------------------------------------ #
TEMP_CHANNEL_PREFIX: str = "\N{STUDIO MICROPHONE} "  # "🎤 "
MAX_NAME_LENGTH: int = 100

# ------------------------------------------------------------------ #
# Required bot permissions for temp channel creation
# ------------------------------------------------------------------ #
REQUIRED_PERMISSIONS: tuple[str, ...] = (
    "manage_channels",
    "move_members",
    "view_channel",
    "connect",
)

# ------------------------------------------------------------------ #
# Anti-spam for temp channel creation (v2)
# ------------------------------------------------------------------ #
# Default per-user cooldown between temp channel creations.
DEFAULT_CREATE_COOLDOWN_SECONDS: int = 60
MIN_CREATE_COOLDOWN_SECONDS: int = 0
MAX_CREATE_COOLDOWN_SECONDS: int = 3600

# Default maximum number of temp channels one user may own at once.
DEFAULT_MAX_CHANNELS_PER_USER: int = 1
MIN_MAX_CHANNELS_PER_USER: int = 1
MAX_MAX_CHANNELS_PER_USER: int = 5

# ------------------------------------------------------------------ #
# Idle handling (v2)
# ------------------------------------------------------------------ #
# Minutes a muted+deafened member may sit idle before being moved to the
# AFK channel (or disconnected when no AFK channel exists). 0 = off.
DEFAULT_IDLE_MINUTES: int = 0
MIN_IDLE_MINUTES: int = 0
MAX_IDLE_MINUTES: int = 1440  # 24 hours

# How often the idle sweep runs (seconds).
IDLE_SWEEP_INTERVAL_SECONDS: int = 60

# ------------------------------------------------------------------ #
# VC presets (v2)
# ------------------------------------------------------------------ #
MAX_PRESETS_PER_GUILD: int = 10
MAX_PRESET_NAME_LENGTH: int = 32

# ------------------------------------------------------------------ #
# Voice stats (v2)
# ------------------------------------------------------------------ #
LEADERBOARD_SIZE: int = 10
LEADERBOARD_WINDOW_DAYS: int = 7

# ------------------------------------------------------------------ #
# Multi-lobby support (v3)
# ------------------------------------------------------------------ #
# Maximum number of Join to Create lobbies per guild (in addition to the
# legacy single lobby in guild settings).
MAX_LOBBIES_PER_GUILD: int = 10

# ------------------------------------------------------------------ #
# Knock to join (v3)
# ------------------------------------------------------------------ #
# Seconds a knock request stays valid before it expires.
KNOCK_TTL_SECONDS: int = 60

# ------------------------------------------------------------------ #
# Channel expiry countdown + extend (v3)
# ------------------------------------------------------------------ #
MIN_EXTEND_MINUTES: int = 1
MAX_EXTEND_MINUTES: int = 60

# ------------------------------------------------------------------ #
# Per-channel welcome message (v3)
# ------------------------------------------------------------------ #
MAX_WELCOME_LENGTH: int = 200

# ------------------------------------------------------------------ #
# Optimisation (v3)
# ------------------------------------------------------------------ #
# Settings cache: a cached guild settings record is trusted for this
# long before it is re-read from the backend (write-through updates
# refresh it immediately — see bot.settings_store).
SETTINGS_CACHE_TTL_SECONDS: int = 60

# Voice-state bursts (joins/leaves/mutes) coalesce into one panel /
# status refresh per channel per this many seconds.
PANEL_REFRESH_DEBOUNCE_SECONDS: float = 5.0

# Voice session time is accumulated in memory and flushed to SQLite at
# most this often per guild.
SESSION_FLUSH_INTERVAL_SECONDS: int = 60

# In-memory session accumulator cap (LRU eviction past this size).
SESSION_CACHE_MAX_ENTRIES: int = 10_000

# Open sessions older than this with no activity are swept hourly.
SESSION_STALE_SECONDS: int = 3600

# Pagination: rows per page for paginated embeds (leaderboard, presets).
PAGE_SIZE: int = 10
