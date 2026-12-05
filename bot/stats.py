"""Voice activity stats — pure aggregation over session rows.

A session row is a dict with at least::

    {"user_id": int, "channel_id": int, "duration_seconds": float}

Session rows come from :mod:`bot.vc_data` (SQLite). These functions do no
I/O, so they are trivially unit-testable.
"""

from __future__ import annotations

from collections import Counter
from typing import Any


def format_duration(total_seconds: float) -> str:
    """Human-readable duration: ``45s``, ``12m 30s``, ``3h 5m``, ``2d 4h``."""
    total = max(0, int(total_seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def aggregate_user_stats(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarise one user's sessions.

    Returns ``{"total_seconds", "session_count", "favourite_channel_id"}``.
    ``favourite_channel_id`` is the channel with the most sessions (ties
    broken by total time, then lowest channel id); ``None`` when no sessions.
    """
    total = 0.0
    counts: Counter[int] = Counter()
    time_by_channel: Counter[int] = Counter()
    for row in sessions:
        duration = float(row.get("duration_seconds") or 0)
        total += duration
        channel_id = row.get("channel_id")
        if channel_id is not None:
            counts[int(channel_id)] += 1
            time_by_channel[int(channel_id)] += duration
    favourite: int | None = None
    if counts:
        favourite = sorted(
            counts,
            key=lambda cid: (-counts[cid], -time_by_channel[cid], cid),
        )[0]
    return {
        "total_seconds": total,
        "session_count": len(sessions),
        "favourite_channel_id": favourite,
    }


def weekly_leaderboard(
    sessions: list[dict[str, Any]],
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Rank users by total voice time in ``sessions`` (already windowed).

    Returns a list of ``{"user_id", "total_seconds", "session_count"}``
    sorted by total time descending, then session count descending, then
    user id ascending. Capped at ``limit`` entries.
    """
    by_user: dict[int, dict[str, Any]] = {}
    for row in sessions:
        user_id = int(row["user_id"])
        entry = by_user.setdefault(
            user_id,
            {"user_id": user_id, "total_seconds": 0.0, "session_count": 0},
        )
        entry["total_seconds"] += float(row.get("duration_seconds") or 0)
        entry["session_count"] += 1
    ranked = sorted(
        by_user.values(),
        key=lambda e: (-e["total_seconds"], -e["session_count"], e["user_id"]),
    )
    return ranked[:limit]
