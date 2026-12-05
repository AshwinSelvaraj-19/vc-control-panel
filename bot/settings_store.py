"""Guild VC settings store backed by Supabase — with a local SQLite fallback.

The public surface (:func:`get_settings`, :func:`update_settings`,
:func:`clear_settings`, :func:`all_settings`) keeps the exact synchronous
signatures and semantics of the v1 implementation. Callers do **not**
need modification.

Persistence details
-------------------
* **Supabase configured** (``SUPABASE_URL`` + ``SUPABASE_KEY`` set):
  settings are written to ``public.guild_settings`` (Supabase / Postgres),
  exactly as in v1.
* **Supabase absent**: settings are written to a local SQLite file
  (``data/vc_control.db`` by default, see :mod:`bot.config` ``DATA_DIR``)
  via :mod:`bot.sqlite_settings`, using the same table shape. The bot
  works fully offline with zero configuration beyond the Discord token.

An in-memory dict is used as a write-through cache so that the hot path
(:func:`get_settings` inside ``on_voice_state_update``) never hits the
network or disk.

v3: cached entries expire after ``SETTINGS_CACHE_TTL_SECONDS`` (60 s) and
are then re-read from the backend — an external settings change (another
process, the Supabase dashboard) shows up within a minute instead of
never. Writes refresh the timestamp immediately, so a write is always
visible right away. On a backend *error* the stale entry is kept and its
timestamp refreshed, so an outage degrades to one retry per minute
instead of one backend hit per voice event.

On first access for a guild the cache is lazy-loaded from the backend. To
ensure :func:`all_settings` reflects persisted data after process restart,
call :func:`preload_all_settings` once early during startup from an async
context (e.g. ``on_ready``) via ``asyncio.to_thread``.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Union

from postgrest import APIError as PostgrestAPIError

from bot.config import config
from bot.constants import (
    DEFAULT_AUTODELETE_SECONDS,
    DEFAULT_BITRATE,
    DEFAULT_CREATE_COOLDOWN_SECONDS,
    DEFAULT_IDLE_MINUTES,
    DEFAULT_LIMIT,
    DEFAULT_MAX_CHANNELS_PER_USER,
    SETTINGS_CACHE_TTL_SECONDS,
)
from bot.sqlite_settings import (
    sqlite_delete_row,
    sqlite_select_all_rows,
    sqlite_select_row,
    sqlite_upsert_row,
)
from bot.supabase_client import get_client

logger = logging.getLogger("bot.settings")

_TABLE: str = "guild_settings"

# guild_id -> settings dict (see _defaults for the full key list)
_store: dict[int, dict[str, Any]] = {}

# guild_id -> monotonic timestamp when the cache entry was last refreshed
# (v3 TTL). An entry older than SETTINGS_CACHE_TTL_SECONDS is re-read.
_store_ts: dict[int, float] = {}

# Clock indirection so tests can advance time deterministically.
_clock: Callable[[], float] = time.monotonic

# Tracks which guilds have been lazy-loaded from the backend (even if the
# row did not exist). This prevents us from re-querying the DB on every
# voice state event for an unconfigured guild.
_checked_guilds: set[int] = set()


# Sentinel returned by ``_select_row`` to signal a database-request failure
# (network, auth, postgrest error …). Distinct from ``None`` which means
# "row confirmed absent".
_DB_ERROR: Any = object()


def get_db_path() -> Path:
    """Path of the local SQLite file used by the fallback backend."""
    return Path(config.DATA_DIR) / "vc_control.db"


def reset_store_state() -> None:
    """Clear the in-memory cache (used by tests to isolate cases)."""
    _store.clear()
    _store_ts.clear()
    _checked_guilds.clear()


def _cache_fresh(guild_id: int) -> bool:
    """True when the cached entry for ``guild_id`` is still within TTL."""
    stamp = _store_ts.get(guild_id)
    if stamp is None:
        return False
    return (_clock() - stamp) < SETTINGS_CACHE_TTL_SECONDS


# ------------------------------------------------------------------ #
# Defaults and row translation helpers
# ------------------------------------------------------------------ #


def _defaults() -> dict[str, Any]:
    """Return the default settings record for a new guild.

    These defaults are the *application* defaults. They are not written
    to the backend unless :func:`update_settings` is subsequently called
    with at least one change — matching the original behaviour of never
    writing a "default-only" row.
    """
    return {
        "category_id": None,
        "lobby_id": None,
        "user_limit": DEFAULT_LIMIT,
        "bitrate": DEFAULT_BITRATE,
        "autodelete_seconds": DEFAULT_AUTODELETE_SECONDS,
        "idle_minutes": DEFAULT_IDLE_MINUTES,
        "log_channel_id": None,
        "max_channels_per_user": DEFAULT_MAX_CHANNELS_PER_USER,
        "create_cooldown_seconds": DEFAULT_CREATE_COOLDOWN_SECONDS,
    }


def _row_to_settings(row: dict[str, Any]) -> dict[str, Any]:
    """Translate a backend row into the settings dict expected by callers.

    Fields in the database that are not part of the VC-settings contract
    (``created_at``, ``updated_at``) are preserved during writes but never
    returned through the public API. Missing columns (e.g. a Supabase
    table created before the v2 migration) fall back to defaults.
    """
    return {
        "category_id": row.get("category_id"),
        "lobby_id": row.get("lobby_id"),
        "user_limit": _int_or_default(row.get("user_limit"), DEFAULT_LIMIT),
        "bitrate": _int_or_default(row.get("bitrate"), DEFAULT_BITRATE),
        "autodelete_seconds": _int_or_default(
            row.get("autodelete_seconds"), DEFAULT_AUTODELETE_SECONDS
        ),
        "idle_minutes": _int_or_default(
            row.get("idle_minutes"), DEFAULT_IDLE_MINUTES
        ),
        "log_channel_id": row.get("log_channel_id"),
        "max_channels_per_user": _int_or_default(
            row.get("max_channels_per_user"), DEFAULT_MAX_CHANNELS_PER_USER
        ),
        "create_cooldown_seconds": _int_or_default(
            row.get("create_cooldown_seconds"), DEFAULT_CREATE_COOLDOWN_SECONDS
        ),
    }


def _settings_to_row(guild_id: int, settings: dict[str, Any], *, is_new: bool) -> dict[str, Any]:
    """Translate a settings dict into a row payload for the backend.

    ``is_new`` controls whether ``created_at`` is included alongside
    ``updated_at``.
    """
    now = datetime.now(timezone.utc).isoformat()
    row: dict[str, Any] = {
        "guild_id": guild_id,
        "category_id": settings.get("category_id"),
        "lobby_id": settings.get("lobby_id"),
        "user_limit": settings.get("user_limit"),
        "bitrate": settings.get("bitrate"),
        "autodelete_seconds": settings.get("autodelete_seconds"),
        "idle_minutes": settings.get("idle_minutes"),
        "log_channel_id": settings.get("log_channel_id"),
        "max_channels_per_user": settings.get("max_channels_per_user"),
        "create_cooldown_seconds": settings.get("create_cooldown_seconds"),
        "updated_at": now,
    }
    if is_new:
        row["created_at"] = now
    return row


def _int_or_default(value: Any, default: int) -> int:
    """Return ``value`` as ``int`` if numeric, else ``default``."""
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ------------------------------------------------------------------ #
# Internal backend helpers (Supabase primary, SQLite fallback)
# ------------------------------------------------------------------ #


def _backend_is_supabase() -> bool:
    """True when a Supabase client is available; False → SQLite fallback."""
    return get_client() is not None


def _select_row(guild_id: int) -> Union[dict[str, Any], None, Any]:
    """Fetch a single row from the active backend.

    Returns a dict, None ("row confirmed absent"), or ``_DB_ERROR``
    (the request itself failed — callers must not mark the guild checked).
    """
    if _backend_is_supabase():
        return _supabase_select_row(guild_id)
    row = sqlite_select_row(get_db_path(), guild_id)
    return row  # None when absent; SQLite errors are already swallowed


def _supabase_select_row(guild_id: int) -> Union[dict[str, Any], None, Any]:
    client = get_client()
    if client is None:
        return _DB_ERROR
    try:
        response = (
            client.table(_TABLE)
            .select("*")
            .eq("guild_id", guild_id)
            .limit(1)
            .execute()
        )
    except PostgrestAPIError as exc:
        logger.error(
            "Supabase settings read failed for guild %s: %s", guild_id, exc.message
        )
        return _DB_ERROR
    except Exception as exc:  # pragma: no cover - defensive
        logger.error(
            "Supabase settings read failed for guild %s: %s", guild_id, exc
        )
        return _DB_ERROR

    data = getattr(response, "data", None) or []
    if not data:
        return None
    return data[0]


def _select_all_rows() -> list[dict[str, Any]]:
    """Fetch every row from the active backend. Returns ``[]`` on error."""
    if _backend_is_supabase():
        return _supabase_select_all_rows()
    return sqlite_select_all_rows(get_db_path())


def _supabase_select_all_rows() -> list[dict[str, Any]]:
    client = get_client()
    if client is None:
        return []
    try:
        response = client.table(_TABLE).select("*").execute()
    except PostgrestAPIError as exc:
        logger.error("Supabase settings bulk read failed: %s", exc.message)
        return []
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Supabase settings bulk read failed: %s", exc)
        return []
    return list(getattr(response, "data", None) or [])


def _upsert_row(guild_id: int, merged: dict[str, Any], *, row_existed: bool) -> bool:
    """Upsert a full settings record on the active backend."""
    if _backend_is_supabase():
        return _supabase_upsert_row(guild_id, merged, row_existed=row_existed)
    row = _settings_to_row(guild_id, merged, is_new=not row_existed)
    return sqlite_upsert_row(get_db_path(), guild_id, row)


def _supabase_upsert_row(guild_id: int, merged: dict[str, Any], *, row_existed: bool) -> bool:
    client = get_client()
    if client is None:
        logger.error(
            "Cannot persist settings for guild %s: Supabase client unavailable.",
            guild_id,
        )
        return False

    payload = _settings_to_row(guild_id, merged, is_new=not row_existed)

    try:
        client.table(_TABLE).upsert(payload, on_conflict="guild_id").execute()
    except PostgrestAPIError as exc:
        logger.error(
            "Supabase settings write failed for guild %s: %s", guild_id, exc.message
        )
        return False
    except Exception as exc:  # pragma: no cover - defensive
        logger.error(
            "Supabase settings write failed for guild %s: %s", guild_id, exc
        )
        return False
    return True


def _delete_row(guild_id: int) -> bool:
    """Delete a row by PK. Returns ``True`` on success or row absent."""
    if _backend_is_supabase():
        return _supabase_delete_row(guild_id)
    return sqlite_delete_row(get_db_path(), guild_id)


def _supabase_delete_row(guild_id: int) -> bool:
    client = get_client()
    if client is None:
        logger.error(
            "Cannot clear settings for guild %s: Supabase client unavailable.",
            guild_id,
        )
        return False
    try:
        client.table(_TABLE).delete().eq("guild_id", guild_id).execute()
    except PostgrestAPIError as exc:
        logger.error(
            "Supabase settings delete failed for guild %s: %s",
            guild_id,
            exc.message,
        )
        return False
    except Exception as exc:  # pragma: no cover - defensive
        logger.error(
            "Supabase settings delete failed for guild %s: %s", guild_id, exc
        )
        return False
    return True


# ------------------------------------------------------------------ #
# Public API — identical signatures to the original in-memory store
# ------------------------------------------------------------------ #


def get_settings(guild_id: int) -> dict[str, Any]:
    """Return the VC settings for ``guild_id``, creating defaults if absent.

    Cache-happy: served from the in-memory dict on the hot path while the
    entry is within its 60 s TTL (v3). On cache miss / expiry the backend
    is consulted. If the backend reports "no row", mark the guild checked
    so we don't re-query every voice event. If the *request itself fails,
    keep serving the stale entry (or defaults) and refresh its timestamp
    so the next retry happens at most once per TTL, not once per event.
    """
    if guild_id in _store and _cache_fresh(guild_id):
        return _store[guild_id]

    # Lazy-load from the backend on first access for this guild.
    if guild_id in _checked_guilds and guild_id not in _store:
        settings = _defaults()
        _store[guild_id] = settings
        _store_ts[guild_id] = _clock()
        return _store[guild_id]

    result = _select_row(guild_id)

    if result is _DB_ERROR:
        # Serve stale cache (or defaults) and back off until the TTL ends.
        if guild_id not in _store:
            _store[guild_id] = _defaults()
        _store_ts[guild_id] = _clock()
        return _store[guild_id]

    # Backend reached successfully (row found or confirmed absent — mark checked.
    _checked_guilds.add(guild_id)

    if isinstance(result, dict):
        settings = _row_to_settings(result)
    else:
        # result is None — row confirmed absent, not error.
        settings = _defaults()

    _store[guild_id] = settings
    _store_ts[guild_id] = _clock()
    return _store[guild_id]


def update_settings(guild_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    """Merge ``updates`` into a guild's settings and return the full record.

    Only keys present in ``updates`` are overwritten; all other fields
    retain their previous value. The merge is performed against the
    cache first, falling back to a backend read and then defaults so that
    unspecified fields are never clobbered with ``None`` or default
    values.

    The merged record is persisted via a safe upsert on conflict of
    ``guild_id``. If the persistence step fails, the cache is still
    updated so the running process observes the change; the failure is
    clearly logged so an operator can investigate.

    ``_checked_guilds`` is only updated when the backend is actually
    reached (either a successful read OR a successful write) so that a
    transient outage does not permanently disable retries.
    """
    # --- Merge on top of existing state ------------------------------ #
    if guild_id in _store:
        current = dict(_store[guild_id])
        row_existed = True
        db_read_reached = True  # cached, so we've previously synced
    elif guild_id in _checked_guilds:
        current = _defaults()
        row_existed = False
        db_read_reached = True
    else:
        result = _select_row(guild_id)
        if result is _DB_ERROR:
            # Read failed: merge against defaults. Don't mark checked — allow retry.
            current = _defaults()
            row_existed = False  # safest: upsert without created_at write
            db_read_reached = False
        else:
            db_read_reached = True
            row_existed = isinstance(result, dict)
            current = _row_to_settings(result) if row_existed else _defaults()

    merged = {**current, **updates}

    # --- Persist (safe upsert, never clobbers unspecified cols) ------ #
    write_ok = _upsert_row(guild_id, merged, row_existed=row_existed)
    if not write_ok:
        logger.warning(
            "Guild %s settings update not persisted — will be lost on restart.",
            guild_id,
        )

    # --- Update cache (write-through even on failure for session) ---- #
    # A write refreshes the TTL immediately (v3 invalidation-on-write).
    _store[guild_id] = merged
    _store_ts[guild_id] = _clock()

    # Only mark the guild checked if we successfully talked to the backend
    # via read OR write — prevents transient outage from poisoning retries.
    if db_read_reached or write_ok:
        _checked_guilds.add(guild_id)

    return _store[guild_id]


def clear_settings(guild_id: int) -> None:
    """Remove a guild's settings entry entirely (cache + backend)."""
    ok = _delete_row(guild_id)
    if not ok:
        logger.warning(
            "Guild %s settings clear not persisted — will reappear on restart.",
            guild_id,
        )
    _store.pop(guild_id, None)
    _store_ts.pop(guild_id, None)
    _checked_guilds.discard(guild_id)


def all_settings() -> dict[int, dict[str, Any]]:
    """Return a shallow copy of all cached guild settings.

    Used by the orphan-cleanup routine on startup. Callers MUST ensure
    :func:`preload_all_settings` runs before this function so that the
    cache represents persisted state and not a "whatever has been
    accessed so far" subset.
    """
    return dict(_store)


# ------------------------------------------------------------------ #
# Startup preload
# ------------------------------------------------------------------ #


def preload_all_settings() -> int:
    """Populate the in-memory cache from all rows in the backend.

    Returns the number of guilds loaded. Safe to call multiple times
    (subsequent calls re-sync the cache from the backend).

    This is a synchronous function; invoke it from the async bot
    startup hook via ``asyncio.to_thread(preload_all_settings)``.
    """
    rows = _select_all_rows()
    loaded = 0
    for row in rows:
        try:
            gid = int(row["guild_id"])
        except (KeyError, TypeError, ValueError):
            logger.warning("Skipping guild_settings row with invalid guild_id: %r", row)
            continue
        _store[gid] = _row_to_settings(row)
        _store_ts[gid] = _clock()
        _checked_guilds.add(gid)
        loaded += 1
    logger.info("Preloaded %d guild settings from the backend.", loaded)
    return loaded
