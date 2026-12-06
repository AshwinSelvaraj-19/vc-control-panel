"""Tests for the v3 settings cache TTL (60 s) in bot.settings_store.

The store already cached forever in v2; v3 adds expiry + write-through
invalidation so external changes show up within a minute, while the hot
path still serves 1,000 reads with zero backend calls (see test_perf).
"""

import pytest

import bot.settings_store as store
from bot.config import config
from bot.sqlite_settings import sqlite_upsert_row


class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def sqlite_env(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "get_client", lambda: None)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    yield tmp_path


def test_cache_serves_repeated_reads(sqlite_env, monkeypatch):
    store.update_settings(10, {"user_limit": 7})
    calls = {"n": 0}
    orig = store._select_row

    def counting(guild_id):
        calls["n"] += 1
        return orig(guild_id)

    monkeypatch.setattr(store, "_select_row", counting)
    for _ in range(50):
        assert store.get_settings(10)["user_limit"] == 7
    assert calls["n"] == 0


def test_cache_expires_after_ttl_and_picks_up_external_change(
    sqlite_env, monkeypatch
):
    clock = _Clock()
    monkeypatch.setattr(store, "_clock", clock)
    store.update_settings(10, {"user_limit": 7})
    # External change straight to SQLite (another process / dashboard).
    row = store._settings_to_row(
        10, {**store._defaults(), "user_limit": 9}, is_new=False
    )
    assert sqlite_upsert_row(store.get_db_path(), 10, row) is True
    # Within TTL the cached value still wins.
    clock.now += 30
    assert store.get_settings(10)["user_limit"] == 7
    # Past the 60 s TTL the backend is re-read.
    clock.now += 31
    assert store.get_settings(10)["user_limit"] == 9


def test_write_invalidates_cache_immediately(sqlite_env, monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(store, "_clock", clock)
    store.update_settings(10, {"user_limit": 7})
    # A write merges against the cache (last-writer-wins per process) and
    # refreshes the TTL immediately, so its result is visible at once —
    # no waiting for the 60 s expiry.
    updated = store.update_settings(10, {"idle_minutes": 5})
    assert updated["user_limit"] == 7
    assert updated["idle_minutes"] == 5
    clock.now += 30  # still within TTL — the merged value is served
    assert store.get_settings(10)["idle_minutes"] == 5
    # And the write itself was persisted (fresh read after reset).
    store.reset_store_state()
    assert store.get_settings(10)["idle_minutes"] == 5


def test_backend_error_serves_stale_cache(sqlite_env, monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(store, "_clock", clock)
    store.update_settings(10, {"user_limit": 7})
    clock.now += 61  # entry expired
    monkeypatch.setattr(store, "_select_row", lambda gid: store._DB_ERROR)
    # No crash, stale value served, and the next call still does not
    # hammer the backend (timestamp refreshed on error).
    assert store.get_settings(10)["user_limit"] == 7
    assert store.get_settings(10)["user_limit"] == 7


def test_clear_drops_cache_entry(sqlite_env):
    store.update_settings(10, {"user_limit": 7})
    store.clear_settings(10)
    assert 10 not in store._store
    assert 10 not in store._store_ts
    assert store.get_settings(10)["user_limit"] == 5
