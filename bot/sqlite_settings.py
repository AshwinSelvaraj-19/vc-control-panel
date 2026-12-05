"""SQLite backend for guild settings — used when Supabase is not configured.

Mirrors the Supabase ``guild_settings`` table (same columns, same
semantics) in the local database file (``data/vc_control.db`` by default).
:mod:`bot.settings_store` dispatches to these functions whenever no
Supabase client is available, so the bot works fully offline with zero
configuration beyond the Discord token.

All functions take an explicit ``db_path`` so tests can use a temp file.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


def _connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_settings_db(db_path: str | Path) -> None:
    """Create the guild_settings table if it does not exist."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id              INTEGER PRIMARY KEY,
                category_id           INTEGER,
                lobby_id              INTEGER,
                user_limit            INTEGER NOT NULL DEFAULT 5,
                bitrate               INTEGER NOT NULL DEFAULT 64000,
                autodelete_seconds    INTEGER NOT NULL DEFAULT 60,
                idle_minutes          INTEGER NOT NULL DEFAULT 0,
                log_channel_id        INTEGER,
                max_channels_per_user INTEGER NOT NULL DEFAULT 1,
                create_cooldown_seconds INTEGER NOT NULL DEFAULT 60,
                created_at            TEXT,
                updated_at            TEXT
            )
            """
        )


def sqlite_select_row(db_path: str | Path, guild_id: int) -> dict[str, Any] | None:
    """Return the settings row for a guild, or None when absent."""
    init_settings_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM guild_settings WHERE guild_id = ?",
            (guild_id,),
        ).fetchone()
    return dict(row) if row is not None else None


def sqlite_select_all_rows(db_path: str | Path) -> list[dict[str, Any]]:
    """Return every settings row."""
    init_settings_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM guild_settings").fetchall()
    return [dict(row) for row in rows]


def sqlite_upsert_row(
    db_path: str | Path, guild_id: int, settings: dict[str, Any]
) -> bool:
    """Insert or replace a full settings row. Returns True on success."""
    init_settings_db(db_path)
    try:
        with _connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO guild_settings (
                    guild_id, category_id, lobby_id, user_limit, bitrate,
                    autodelete_seconds, idle_minutes, log_channel_id,
                    max_channels_per_user, create_cooldown_seconds,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id) DO UPDATE SET
                    category_id = excluded.category_id,
                    lobby_id = excluded.lobby_id,
                    user_limit = excluded.user_limit,
                    bitrate = excluded.bitrate,
                    autodelete_seconds = excluded.autodelete_seconds,
                    idle_minutes = excluded.idle_minutes,
                    log_channel_id = excluded.log_channel_id,
                    max_channels_per_user = excluded.max_channels_per_user,
                    create_cooldown_seconds = excluded.create_cooldown_seconds,
                    updated_at = excluded.updated_at
                """,
                (
                    guild_id,
                    settings.get("category_id"),
                    settings.get("lobby_id"),
                    settings.get("user_limit"),
                    settings.get("bitrate"),
                    settings.get("autodelete_seconds"),
                    settings.get("idle_minutes"),
                    settings.get("log_channel_id"),
                    settings.get("max_channels_per_user"),
                    settings.get("create_cooldown_seconds"),
                    settings.get("created_at"),
                    settings.get("updated_at"),
                ),
            )
    except sqlite3.Error:
        return False
    return True


def sqlite_delete_row(db_path: str | Path, guild_id: int) -> bool:
    """Delete a guild's settings row. Returns True on success."""
    init_settings_db(db_path)
    try:
        with _connect(db_path) as conn:
            conn.execute(
                "DELETE FROM guild_settings WHERE guild_id = ?",
                (guild_id,),
            )
    except sqlite3.Error:
        return False
    return True
