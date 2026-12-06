"""Tests for bot.debounce — keyed async debouncer (v3)."""

import asyncio

import pytest

from bot.debounce import Debouncer


@pytest.mark.asyncio
async def test_burst_coalesces_into_one_call():
    debouncer = Debouncer(delay=0.05)
    calls: list[int] = []

    async def callback() -> None:
        calls.append(1)

    for _ in range(100):
        debouncer.schedule("panel:10", callback)
    await asyncio.sleep(0.12)
    assert calls == [1]
    debouncer.cancel_all()


@pytest.mark.asyncio
async def test_latest_callback_wins():
    debouncer = Debouncer(delay=0.05)
    seen: list[str] = []

    async def first() -> None:
        seen.append("first")

    async def second() -> None:
        seen.append("second")

    debouncer.schedule("k", first)
    debouncer.schedule("k", second)
    await asyncio.sleep(0.12)
    assert seen == ["second"]
    debouncer.cancel_all()


@pytest.mark.asyncio
async def test_independent_keys_run_independently():
    debouncer = Debouncer(delay=0.05)
    seen: list[str] = []

    async def make(name: str):
        async def callback() -> None:
            seen.append(name)

        return callback

    debouncer.schedule("a", await make("a"))
    debouncer.schedule("b", await make("b"))
    await asyncio.sleep(0.12)
    assert sorted(seen) == ["a", "b"]
    debouncer.cancel_all()


@pytest.mark.asyncio
async def test_flush_runs_immediately():
    debouncer = Debouncer(delay=60)
    seen: list[str] = []

    async def callback() -> None:
        seen.append("x")

    debouncer.schedule("k", callback)
    assert seen == []
    await debouncer.flush("k")
    assert seen == ["x"]
    debouncer.cancel_all()


@pytest.mark.asyncio
async def test_cancel_drops_pending_callback():
    debouncer = Debouncer(delay=0.02)
    seen: list[str] = []

    async def callback() -> None:
        seen.append("x")

    debouncer.schedule("k", callback)
    debouncer.cancel("k")
    await asyncio.sleep(0.06)
    assert seen == []
    assert debouncer.pending_keys == set()
    debouncer.cancel_all()


@pytest.mark.asyncio
async def test_callback_failure_does_not_break_debouncer():
    debouncer = Debouncer(delay=0.02)

    async def failing() -> None:
        raise RuntimeError("boom")

    debouncer.schedule("k", failing)
    await asyncio.sleep(0.06)
    # Scheduling again after a failure still works.
    seen: list[str] = []

    async def ok() -> None:
        seen.append("ok")

    debouncer.schedule("k", ok)
    await asyncio.sleep(0.06)
    assert seen == ["ok"]
    debouncer.cancel_all()
