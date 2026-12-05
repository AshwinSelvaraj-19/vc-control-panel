"""Batched voice-session tracking — accumulate in memory, flush rarely (v3).

v2 wrote one SQLite row per join and one UPDATE per leave, i.e. two
disk writes per voice session. On a busy server (joins/leaves every few
seconds) that is constant disk I/O on the hot path.

v3 accumulates sessions in memory instead: :meth:`SessionAccumulator.join`
/:meth:`leave` only touch dicts, and :meth:`flush` writes every completed
session with a single ``executemany`` — at most once per minute per guild
(the voice listener calls :meth:`flush_due` from its 60 s sweep) plus once
on shutdown. ``/vc stats`` and ``/vc leaderboard`` therefore lag real time
by at most ~60 s; the panel's live member durations read the in-memory
open sessions directly, so they stay live.

Memory is bounded: open + completed entries are capped at
``SESSION_CACHE_MAX_ENTRIES`` (LRU eviction — the oldest completed
sessions are dropped first, then the oldest open ones) and
:meth:`sweep_stale` drops open sessions older than ``SESSION_STALE_SECONDS``
(hourly; e.g. leftovers from a crash where the leave event never arrived).
"""

from __future__ import annotations

import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from bot.constants import SESSION_CACHE_MAX_ENTRIES, SESSION_STALE_SECONDS
from bot.vc_data import bulk_insert_sessions


class SessionAccumulator:
    """In-memory voice sessions with batched SQLite flush.

    A session is ``(guild_id, user_id, channel_id, started_at_epoch)``
    while open; on ``leave`` it becomes a completed dict with
    ``ended_at`` / ``duration_seconds`` waiting for the next flush.
    """

    def __init__(
        self,
        *,
        max_entries: int = SESSION_CACHE_MAX_ENTRIES,
        clock: Any = None,
    ) -> None:
        self._max_entries = max(1, max_entries)
        self._clock = clock or time.time
        # (guild_id, user_id) -> {"channel_id", "started_at"} (insertion-ordered)
        self._open: OrderedDict[tuple[int, int], dict[str, Any]] = OrderedDict()
        # Completed sessions waiting to be flushed (insertion-ordered).
        self._completed: OrderedDict[int, dict[str, Any]] = OrderedDict()
        self._next_id = 0
        self._last_flush: float = 0.0

    # ------------------------------------------------------------------ #
    # Tracking
    # ------------------------------------------------------------------ #

    def join(
        self,
        guild_id: int,
        user_id: int,
        channel_id: int,
        *,
        now: float | None = None,
    ) -> None:
        """Record a user joining voice (closes any previous open session)."""
        started = self._clock() if now is None else now
        key = (guild_id, user_id)
        if key in self._open:
            self.leave(guild_id, user_id, now=started)
        self._open[key] = {"channel_id": channel_id, "started_at": started}
        self._open.move_to_end(key)
        self._enforce_cap()

    def leave(
        self,
        guild_id: int,
        user_id: int,
        *,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        """Close a user's open session; returns the completed session or None."""
        ended = self._clock() if now is None else now
        key = (guild_id, user_id)
        session = self._open.pop(key, None)
        if session is None:
            return None
        duration = max(0.0, ended - float(session["started_at"]))
        completed = {
            "guild_id": guild_id,
            "user_id": user_id,
            "channel_id": int(session["channel_id"]),
            "started_at": float(session["started_at"]),
            "ended_at": ended,
            "duration_seconds": duration,
        }
        self._completed[self._next_id] = completed
        self._next_id += 1
        self._enforce_cap()
        return completed

    def move(
        self,
        guild_id: int,
        user_id: int,
        channel_id: int,
        *,
        now: float | None = None,
    ) -> None:
        """A move closes the old session and opens a new one (like v2)."""
        self.leave(guild_id, user_id, now=now)
        self.join(guild_id, user_id, channel_id, now=now)

    # ------------------------------------------------------------------ #
    # Live reads (panel member durations)
    # ------------------------------------------------------------------ #

    def active_start(self, guild_id: int, user_id: int) -> float | None:
        """Epoch seconds when ``user_id`` joined their current channel, or None."""
        session = self._open.get((guild_id, user_id))
        return float(session["started_at"]) if session is not None else None

    def active_starts(self, guild_id: int) -> dict[int, float]:
        """``{user_id: started_at}`` for every open session in a guild."""
        return {
            user_id: float(s["started_at"])
            for (gid, user_id), s in self._open.items()
            if gid == guild_id
        }

    def open_count(self) -> int:
        """Number of open sessions currently tracked."""
        return len(self._open)

    def pending_count(self) -> int:
        """Completed sessions waiting for the next flush."""
        return len(self._completed)

    # ------------------------------------------------------------------ #
    # Flushing
    # ------------------------------------------------------------------ #

    def flush(self, db_path: str | Path) -> int:
        """Write every completed session to SQLite. Returns rows written."""
        if not self._completed:
            self._last_flush = self._clock()
            return 0
        sessions = list(self._completed.values())
        written = bulk_insert_sessions(db_path, sessions)
        self._completed.clear()
        self._last_flush = self._clock()
        return written

    def flush_due(
        self,
        db_path: str | Path,
        *,
        interval_seconds: int = 60,
        now: float | None = None,
    ) -> int:
        """Flush only when at least ``interval_seconds`` passed since the last flush."""
        current = self._clock() if now is None else now
        if current - self._last_flush < interval_seconds:
            return 0
        return self.flush(db_path)

    # ------------------------------------------------------------------ #
    # Memory bounds
    # ------------------------------------------------------------------ #

    def sweep_stale(
        self,
        *,
        max_age_seconds: int = SESSION_STALE_SECONDS,
        now: float | None = None,
    ) -> int:
        """Drop open sessions older than ``max_age_seconds``.

        These are leftovers from a crash/restart where the leave event
        never arrived. Dropped sessions are *not* flushed — their data is
        unreliable. Returns the number dropped.
        """
        current = self._clock() if now is None else now
        stale = [
            key
            for key, session in self._open.items()
            if current - float(session["started_at"]) > max_age_seconds
        ]
        for key in stale:
            del self._open[key]
        return len(stale)

    def _enforce_cap(self) -> None:
        """LRU eviction: drop oldest completed sessions first, then oldest open."""
        while len(self._open) + len(self._completed) > self._max_entries:
            if self._completed:
                self._completed.popitem(last=False)
            elif self._open:
                self._open.popitem(last=False)
            else:  # pragma: no cover - cannot happen (loop guard)
                break
