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
    """Create the presets and sessions tables if they do not exist."""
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
