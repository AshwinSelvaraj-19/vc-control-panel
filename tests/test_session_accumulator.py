"""Tests for bot.session_accumulator — batched voice sessions (v3)."""

from bot.session_accumulator import SessionAccumulator
from bot.vc_data import get_guild_sessions_since, get_user_sessions


class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_join_leave_round_trip(tmp_db):
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    clock.now += 120
    completed = acc.leave(1, 10)
    assert completed is not None
    assert completed["duration_seconds"] == 120
    assert completed["channel_id"] == 100
    assert acc.pending_count() == 1
    assert acc.open_count() == 0
    assert acc.flush(tmp_db) == 1
    assert acc.pending_count() == 0
    rows = get_user_sessions(tmp_db, 1, 10)
    assert len(rows) == 1
    assert rows[0]["duration_seconds"] == 120


def test_leave_without_join_returns_none():
    acc = SessionAccumulator(clock=_Clock())
    assert acc.leave(1, 10) is None
    assert acc.pending_count() == 0


def test_join_twice_closes_previous_session():
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    clock.now += 30
    acc.join(1, 10, 200)  # re-join: previous session closes
    assert acc.pending_count() == 1
    assert acc.active_start(1, 10) == 1030.0
    clock.now += 10
    acc.leave(1, 10)
    assert acc.pending_count() == 2


def test_move_closes_and_reopens():
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    clock.now += 60
    acc.move(1, 10, 200)
    assert acc.pending_count() == 1
    assert acc.active_start(1, 10) == 1060.0


def test_flush_due_respects_interval(tmp_db):
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    clock.now += 10
    acc.leave(1, 10)
    # Last flush was at clock 0 (never) — first flush_due at t=1010 fires.
    assert acc.flush_due(tmp_db, interval_seconds=60) == 1
    acc.join(1, 11, 100)
    clock.now += 10
    acc.leave(1, 11)
    # Only 10 s since the last flush — nothing written yet.
    assert acc.flush_due(tmp_db, interval_seconds=60) == 0
    assert acc.pending_count() == 1
    clock.now += 60
    assert acc.flush_due(tmp_db, interval_seconds=60) == 1
    assert len(get_guild_sessions_since(tmp_db, 1, 0)) == 2


def test_flush_empty_is_noop(tmp_db):
    acc = SessionAccumulator(clock=_Clock())
    assert acc.flush(tmp_db) == 0


def test_active_starts_scoped_per_guild():
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    acc.join(2, 10, 200)
    assert acc.active_starts(1) == {10: 1000.0}
    assert acc.active_starts(2) == {10: 1000.0}
    assert acc.active_start(1, 99) is None


def test_cap_evicts_oldest_completed_first():
    clock = _Clock()
    acc = SessionAccumulator(max_entries=3, clock=clock)
    for user in (1, 2, 3):
        acc.join(1, user, 100)
        clock.now += 1
        acc.leave(1, user)
    assert acc.pending_count() == 3
    # One more completed session pushes the oldest out.
    acc.join(1, 4, 100)
    clock.now += 1
    acc.leave(1, 4)
    assert acc.pending_count() == 3
    remaining = sorted(s["user_id"] for s in acc._completed.values())
    assert remaining == [2, 3, 4]


def test_sweep_stale_drops_old_open_sessions():
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    acc.join(1, 11, 100)
    clock.now += 4000  # > 3600 s stale threshold
    dropped = acc.sweep_stale(max_age_seconds=3600)
    assert dropped == 2
    assert acc.open_count() == 0
    assert acc.pending_count() == 0  # stale sessions are NOT flushed


def test_sweep_stale_keeps_fresh_sessions():
    clock = _Clock()
    acc = SessionAccumulator(clock=clock)
    acc.join(1, 10, 100)
    clock.now += 60
    assert acc.sweep_stale(max_age_seconds=3600) == 0
    assert acc.open_count() == 1
