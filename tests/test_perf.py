"""Performance regression tests (v3) — measured, not claimed.

These assert the optimisation targets on this machine:

- 1,000 voice-state events through the debouncer + session accumulator
  complete in under 2 seconds (in-memory work only, no disk I/O).
- The settings cache serves 1,000 reads with 0 backend calls after warm-up.
- The debouncer turns 1,000 rapid schedules for one channel into a
  single refresh.

Run with ``pytest -s`` to see the measured times in the output.
"""

import asyncio
import time

import pytest

import bot.settings_store as store
from bot.config import config
from bot.debounce import Debouncer
from bot.session_accumulator import SessionAccumulator


@pytest.mark.asyncio
async def test_1000_voice_events_under_2_seconds(tmp_db):
    accumulator = SessionAccumulator()
    debouncer = Debouncer(delay=0.05)
    refreshes: list[str] = []

    async def refresh() -> None:
        refreshes.append("panel:10")

    start = time.perf_counter()
    for i in range(1000):
        user_id = i % 50
        accumulator.join(1, user_id, 10)
        accumulator.leave(1, user_id)
        debouncer.schedule("panel:10", refresh)
    elapsed = time.perf_counter() - start
    print(f"\nPERF: 1,000 voice events (accumulator + debouncer): {elapsed:.3f}s")
    assert elapsed < 2.0, f"1,000 events took {elapsed:.3f}s (budget 2.0s)"

    # The burst collapses to exactly one refresh.
    await asyncio.sleep(0.12)
    assert refreshes == ["panel:10"]
    debouncer.cancel_all()

    # And the batched flush writes all 1,000 sessions in one go.
    written = accumulator.flush(tmp_db)
    assert written == 1000


def test_settings_cache_1000_reads_zero_db_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "get_client", lambda: None)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    store.update_settings(10, {"user_limit": 7})

    calls = {"n": 0}
    orig = store._select_row

    def counting(guild_id):
        calls["n"] += 1
        return orig(guild_id)

    monkeypatch.setattr(store, "_select_row", counting)
    start = time.perf_counter()
    for _ in range(1000):
        assert store.get_settings(10)["user_limit"] == 7
    elapsed = time.perf_counter() - start
    print(f"\nPERF: 1,000 cached settings reads: {elapsed:.3f}s, backend calls: {calls['n']}")
    assert calls["n"] == 0
    assert elapsed < 2.0


@pytest.mark.asyncio
async def test_debouncer_1000_schedules_one_refresh():
    debouncer = Debouncer(delay=0.05)
    calls: list[int] = []

    async def callback() -> None:
        calls.append(1)

    start = time.perf_counter()
    for _ in range(1000):
        debouncer.schedule("panel:10", callback)
    elapsed = time.perf_counter() - start
    assert elapsed < 2.0
    await asyncio.sleep(0.12)
    assert calls == [1]
    print(f"\nPERF: 1,000 debouncer schedules: {elapsed:.3f}s -> 1 refresh")
    debouncer.cancel_all()
