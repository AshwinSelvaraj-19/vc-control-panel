"""Local SQLite store for VC presets and voice activity sessions.

This is the bot's local database (``data/vc_control.db`` by default, see
:mod:`bot.config`). It holds data that has no Supabase table:

- ``vc_presets`` — per-guild named presets (name pattern, user limit,
  bitrate).
- ``voice_sessions`` — one row per voice session (join → leave), used by
  ``/vc stats`` and ``/vc leaderboard``.

All functions take an explicit ``db_path`` so tests can use a temp file.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from bot.constants import MAX_PRESETS_PER_GUILD


def _connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str | Path) -> None:
    """Create the presets, sessions, lobbies and channel-meta tables if absent."""
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS vc_presets (
                guild_id    INTEGER NOT NULL,
                name        TEXT    NOT NULL,
                pattern     TEXT    NOT NULL,
                user_limit  INTEGER NOT NULL,
                bitrate     INTEGER NOT NULL,
                PRIMARY KEY (guild_id, name)
            );
            CREATE TABLE IF NOT EXISTS voice_sessions (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id         INTEGER NOT NULL,
                user_id          INTEGER NOT NULL,
                channel_id       INTEGER NOT NULL,
                started_at       REAL    NOT NULL,
                ended_at         REAL,
                duration_seconds REAL
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_guild_user
                ON voice_sessions (guild_id, user_id, started_at);
            CREATE INDEX IF NOT EXISTS idx_sessions_guild_started
                ON voice_sessions (guild_id, started_at);
            CREATE TABLE IF NOT EXISTS vc_lobbies (
                guild_id    INTEGER NOT NULL,
                lobby_id    INTEGER NOT NULL,
                category_id INTEGER NOT NULL,
                preset_name TEXT,
                PRIMARY KEY (guild_id, lobby_id)
            );
            CREATE TABLE IF NOT EXISTS vc_channel_meta (
                channel_id           INTEGER PRIMARY KEY,
                welcome_text         TEXT,
                delete_delay_seconds INTEGER
            );
            """
        )


# ------------------------------------------------------------------ #
# Presets
# ------------------------------------------------------------------ #


def save_preset(
    db_path: str | Path,
    guild_id: int,
    name: str,
    pattern: str,
    user_limit: int,
    bitrate: int,
) -> tuple[bool, str]:
    """Insert or replace a preset. Returns ``(ok, error)``.

    Enforces the per-guild preset cap (updating an existing preset with
    the same name does not count against the cap).
    """
    init_db(db_path)
    with _connect(db_path) as conn:
        existing = conn.execute(
            "SELECT 1 FROM vc_presets WHERE guild_id = ? AND name = ?",
            (guild_id, name),
        ).fetchone()
        if existing is None:
            count = conn.execute(
                "SELECT COUNT(*) FROM vc_presets WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()[0]
            if count >= MAX_PRESETS_PER_GUILD:
                return (
                    False,
                    f"This server already has {MAX_PRESETS_PER_GUILD} presets "
                    "(the maximum). Delete one first.",
                )
        conn.execute(
            """
            INSERT INTO vc_presets (guild_id, name, pattern, user_limit, bitrate)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, name) DO UPDATE SET
                pattern = excluded.pattern,
                user_limit = excluded.user_limit,
                bitrate = excluded.bitrate
            """,
            (guild_id, name, pattern, user_limit, bitrate),
        )
    return True, ""


def list_presets(db_path: str | Path, guild_id: int) -> list[dict[str, Any]]:
    """Return all presets for a guild, ordered by name."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT name, pattern, user_limit, bitrate FROM vc_presets
            WHERE guild_id = ? ORDER BY name
            """,
            (guild_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_preset(
    db_path: str | Path, guild_id: int, name: str
) -> dict[str, Any] | None:
    """Return one preset by name, or None."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT name, pattern, user_limit, bitrate FROM vc_presets
            WHERE guild_id = ? AND name = ?
            """,
            (guild_id, name),
        ).fetchone()
    return dict(row) if row is not None else None


def delete_preset(db_path: str | Path, guild_id: int, name: str) -> bool:
    """Delete a preset. Returns True when a row was removed."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM vc_presets WHERE guild_id = ? AND name = ?",
            (guild_id, name),
        )
    return cur.rowcount > 0


# ------------------------------------------------------------------ #
# Voice sessions
# ------------------------------------------------------------------ #


def start_session(
    db_path: str | Path,
    guild_id: int,
    user_id: int,
    channel_id: int,
    *,
    now: float | None = None,
) -> int:
    """Open a session row when a user joins voice. Returns the row id."""
    init_db(db_path)
    started = time.time() if now is None else now
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO voice_sessions
                (guild_id, user_id, channel_id, started_at)
            VALUES (?, ?, ?, ?)
            """,
            (guild_id, user_id, channel_id, started),
        )
        return int(cur.lastrowid)


def end_session(
    db_path: str | Path,
    guild_id: int,
    user_id: int,
    *,
    now: float | None = None,
) -> float | None:
    """Close the user's open session, returning its duration in seconds.

    Returns None when the user had no open session. A session that ends
    in a different channel than it started is still closed — the channel
    recorded is the one the user joined first.
    """
    init_db(db_path)
    ended = time.time() if now is None else now
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, started_at FROM voice_sessions
            WHERE guild_id = ? AND user_id = ? AND ended_at IS NULL
            ORDER BY started_at DESC LIMIT 1
            """,
            (guild_id, user_id),
        ).fetchone()
        if row is None:
            return None
        duration = max(0.0, ended - float(row["started_at"]))
        conn.execute(
            """
            UPDATE voice_sessions
            SET ended_at = ?, duration_seconds = ?
            WHERE id = ?
            """,
            (ended, duration, int(row["id"])),
        )
        return duration


def get_user_sessions(
    db_path: str | Path,
    guild_id: int,
    user_id: int,
    *,
    since: float | None = None,
) -> list[dict[str, Any]]:
    """Closed sessions for one user (optionally only those started after ``since``)."""
    init_db(db_path)
    with _connect(db_path) as conn:
        if since is None:
            rows = conn.execute(
                """
                SELECT user_id, channel_id, duration_seconds
                FROM voice_sessions
                WHERE guild_id = ? AND user_id = ?
                  AND ended_at IS NOT NULL
                ORDER BY started_at
                """,
                (guild_id, user_id),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT user_id, channel_id, duration_seconds
                FROM voice_sessions
                WHERE guild_id = ? AND user_id = ?
                  AND ended_at IS NOT NULL AND started_at >= ?
                ORDER BY started_at
                """,
                (guild_id, user_id, since),
            ).fetchall()
    return [dict(row) for row in rows]


def get_guild_sessions_since(
    db_path: str | Path,
    guild_id: int,
    since: float,
) -> list[dict[str, Any]]:
    """All closed sessions in a guild started after ``since`` (leaderboard window)."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT user_id, channel_id, duration_seconds
            FROM voice_sessions
            WHERE guild_id = ? AND ended_at IS NOT NULL AND started_at >= ?
            ORDER BY started_at
            """,
            (guild_id, since),
        ).fetchall()
    return [dict(row) for row in rows]


def bulk_insert_sessions(
    db_path: str | Path,
    sessions: list[dict[str, Any]],
) -> int:
    """Insert many *closed* sessions in one transaction (v3 batch flush).

    Each session needs ``guild_id``, ``user_id``, ``channel_id``,
    ``started_at``, ``ended_at`` and ``duration_seconds``. Returns the
    number of rows written (0 for an empty list, without touching disk
    beyond ensuring the tables exist).
    """
    init_db(db_path)
    if not sessions:
        return 0
    with _connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO voice_sessions
                (guild_id, user_id, channel_id, started_at, ended_at, duration_seconds)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    int(s["guild_id"]),
                    int(s["user_id"]),
                    int(s["channel_id"]),
                    float(s["started_at"]),
                    float(s["ended_at"]),
                    float(s["duration_seconds"]),
                )
                for s in sessions
            ],
        )
    return len(sessions)


def get_open_sessions(
    db_path: str | Path,
    guild_id: int,
) -> list[dict[str, Any]]:
    """Sessions with no ``ended_at`` yet (users currently in voice)."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT user_id, channel_id, started_at FROM voice_sessions
            WHERE guild_id = ? AND ended_at IS NULL
            ORDER BY started_at
            """,
            (guild_id,),
        ).fetchall()
    return [dict(row) for row in rows]


# ------------------------------------------------------------------ #
# Multi-lobby support (v3)
# ------------------------------------------------------------------ #


def add_lobby(
    db_path: str | Path,
    guild_id: int,
    lobby_id: int,
    category_id: int,
    preset_name: str | None = None,
) -> tuple[bool, str]:
    """Register a Join to Create lobby with its own category/preset.

    Returns ``(ok, error)``. Enforces the per-guild lobby cap (updating
    an existing lobby with the same id does not count against it).
    """
    from bot.constants import MAX_LOBBIES_PER_GUILD

    init_db(db_path)
    with _connect(db_path) as conn:
        existing = conn.execute(
            "SELECT 1 FROM vc_lobbies WHERE guild_id = ? AND lobby_id = ?",
            (guild_id, lobby_id),
        ).fetchone()
        if existing is None:
            count = conn.execute(
                "SELECT COUNT(*) FROM vc_lobbies WHERE guild_id = ?",
                (guild_id,),
            ).fetchone()[0]
            if count >= MAX_LOBBIES_PER_GUILD:
                return (
                    False,
                    f"This server already has {MAX_LOBBIES_PER_GUILD} lobbies "
                    "(the maximum). Remove one first.",
                )
        conn.execute(
            """
            INSERT INTO vc_lobbies (guild_id, lobby_id, category_id, preset_name)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id, lobby_id) DO UPDATE SET
                category_id = excluded.category_id,
                preset_name = excluded.preset_name
            """,
            (guild_id, lobby_id, category_id, preset_name),
        )
    return True, ""


def list_lobbies(db_path: str | Path, guild_id: int) -> list[dict[str, Any]]:
    """All registered lobbies for a guild, ordered by lobby id."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT lobby_id, category_id, preset_name FROM vc_lobbies
            WHERE guild_id = ? ORDER BY lobby_id
            """,
            (guild_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_lobby(
    db_path: str | Path, guild_id: int, lobby_id: int
) -> dict[str, Any] | None:
    """One lobby by id, or None."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT lobby_id, category_id, preset_name FROM vc_lobbies
            WHERE guild_id = ? AND lobby_id = ?
            """,
            (guild_id, lobby_id),
        ).fetchone()
    return dict(row) if row is not None else None


def remove_lobby(db_path: str | Path, guild_id: int, lobby_id: int) -> bool:
    """Delete a lobby. Returns True when a row was removed."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM vc_lobbies WHERE guild_id = ? AND lobby_id = ?",
            (guild_id, lobby_id),
        )
    return cur.rowcount > 0


# ------------------------------------------------------------------ #
# Per-channel metadata (v3): welcome text + autodelete override
# ------------------------------------------------------------------ #


def set_channel_welcome(
    db_path: str | Path, channel_id: int, text: str | None
) -> None:
    """Set (or clear, when ``text`` is None/empty) a channel's welcome text."""
    init_db(db_path)
    cleaned = (text or "").strip()
    with _connect(db_path) as conn:
        if not cleaned:
            conn.execute(
                "UPDATE vc_channel_meta SET welcome_text = NULL WHERE channel_id = ?",
                (channel_id,),
            )
            return
        conn.execute(
            """
            INSERT INTO vc_channel_meta (channel_id, welcome_text)
            VALUES (?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET welcome_text = excluded.welcome_text
            """,
            (channel_id, cleaned),
        )


def get_channel_welcome(db_path: str | Path, channel_id: int) -> str | None:
    """A channel's welcome text, or None when unset."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT welcome_text FROM vc_channel_meta WHERE channel_id = ?",
            (channel_id,),
        ).fetchone()
    return (row["welcome_text"] if row is not None else None) or None


def set_channel_delete_delay(
    db_path: str | Path, channel_id: int, delay_seconds: int | None
) -> None:
    """Set (or clear, when None) a channel's autodelete-delay override."""
    init_db(db_path)
    with _connect(db_path) as conn:
        if delay_seconds is None:
            conn.execute(
                "UPDATE vc_channel_meta SET delete_delay_seconds = NULL WHERE channel_id = ?",
                (channel_id,),
            )
            return
        conn.execute(
            """
            INSERT INTO vc_channel_meta (channel_id, delete_delay_seconds)
            VALUES (?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                delete_delay_seconds = excluded.delete_delay_seconds
            """,
            (channel_id, delay_seconds),
        )


def get_channel_delete_delay(db_path: str | Path, channel_id: int) -> int | None:
    """A channel's autodelete-delay override in seconds, or None."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT delete_delay_seconds FROM vc_channel_meta WHERE channel_id = ?",
            (channel_id,),
        ).fetchone()
    if row is None or row["delete_delay_seconds"] is None:
        return None
    return int(row["delete_delay_seconds"])


def delete_channel_meta(db_path: str | Path, channel_id: int) -> None:
    """Drop all stored metadata for a channel (called on channel delete)."""
    init_db(db_path)
    with _connect(db_path) as conn:
        conn.execute(
            "DELETE FROM vc_channel_meta WHERE channel_id = ?", (channel_id,)
        )
