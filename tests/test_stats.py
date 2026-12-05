"""Tests for bot.stats — voice activity aggregation."""

from bot.stats import aggregate_user_stats, format_duration, weekly_leaderboard


def test_format_duration_seconds():
    assert format_duration(45) == "45s"


def test_format_duration_minutes():
    assert format_duration(750) == "12m 30s"


def test_format_duration_hours():
    assert format_duration(3 * 3600 + 5 * 60) == "3h 5m"


def test_format_duration_days():
    assert format_duration(2 * 86400 + 4 * 3600) == "2d 4h"


def test_format_duration_zero():
    assert format_duration(0) == "0s"


def test_aggregate_empty():
    summary = aggregate_user_stats([])
    assert summary == {
        "total_seconds": 0,
        "session_count": 0,
        "favourite_channel_id": None,
    }


def test_aggregate_totals_and_favourite():
    sessions = [
        {"user_id": 1, "channel_id": 10, "duration_seconds": 600},
        {"user_id": 1, "channel_id": 10, "duration_seconds": 300},
        {"user_id": 1, "channel_id": 20, "duration_seconds": 1200},
    ]
    summary = aggregate_user_stats(sessions)
    assert summary["total_seconds"] == 2100
    assert summary["session_count"] == 3
    # Channel 10 has more sessions, so it wins over channel 20's longer time.
    assert summary["favourite_channel_id"] == 10


def test_aggregate_favourite_tie_broken_by_time():
    sessions = [
        {"user_id": 1, "channel_id": 10, "duration_seconds": 100},
        {"user_id": 1, "channel_id": 20, "duration_seconds": 500},
    ]
    summary = aggregate_user_stats(sessions)
    assert summary["favourite_channel_id"] == 20


def test_leaderboard_ordering():
    sessions = [
        {"user_id": 2, "channel_id": 10, "duration_seconds": 100},
        {"user_id": 1, "channel_id": 10, "duration_seconds": 900},
        {"user_id": 3, "channel_id": 10, "duration_seconds": 900},
        {"user_id": 3, "channel_id": 10, "duration_seconds": 100},
    ]
    ranked = weekly_leaderboard(sessions)
    assert [r["user_id"] for r in ranked] == [3, 1, 2]
    assert ranked[0]["total_seconds"] == 1000
    assert ranked[0]["session_count"] == 2


def test_leaderboard_limit():
    sessions = [
        {"user_id": i, "channel_id": 10, "duration_seconds": i}
        for i in range(1, 21)
    ]
    ranked = weekly_leaderboard(sessions, limit=10)
    assert len(ranked) == 10
    assert ranked[0]["user_id"] == 20


def test_leaderboard_empty():
    assert weekly_leaderboard([]) == []
