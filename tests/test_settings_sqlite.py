"""Tests for bot.settings_store — SQLite fallback and Supabase paths.

The SQLite path is exercised by monkeypatching ``get_client`` to return
None (no Supabase configured) and pointing DATA_DIR at a temp dir.
The Supabase path is exercised with a small fake client implementing the
fluent postgrest API used by the store.
"""

import pytest

import bot.settings_store as store
from bot.config import config


class _FakeResponse:
    def __init__(self, data):
        self.data = data


class _FakeTable:
    def __init__(self, backend):
        self.backend = backend  # dict guild_id -> row
        self._op = None
        self._eq = None
        self._payload = None

    def select(self, *_args):
        self._op = "select"
        return self

    def eq(self, column, value):
        self._eq = (column, value)
        return self

    def limit(self, _n):
        return self

    def upsert(self, payload, on_conflict=None):
        self._op = "upsert"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def execute(self):
        if self._op == "select":
            if self._eq is not None:
                row = self.backend.get(self._eq[1])
                return _FakeResponse([row] if row else [])
            return _FakeResponse(list(self.backend.values()))
        if self._op == "upsert":
            self.backend[self._payload["guild_id"]] = dict(self._payload)
            return _FakeResponse([])
        if self._op == "delete":
            self.backend.pop(self._eq[1], None)
            return _FakeResponse([])
        return _FakeResponse([])


class _FakeClient:
    def __init__(self):
        self.backend = {}

    def table(self, _name):
        return _FakeTable(self.backend)


@pytest.fixture()
def sqlite_env(monkeypatch, tmp_path):
    """Force the SQLite fallback backend with a temp DATA_DIR."""
    monkeypatch.setattr(store, "get_client", lambda: None)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    yield tmp_path


@pytest.fixture()
def supabase_env(monkeypatch):
    """Force the Supabase backend with a fake client."""
    client = _FakeClient()
    monkeypatch.setattr(store, "get_client", lambda: client)
    yield client


def test_sqlite_round_trip(sqlite_env):
    updated = store.update_settings(10, {"user_limit": 7, "idle_minutes": 30})
    assert updated["user_limit"] == 7
    assert updated["idle_minutes"] == 30
    # Defaults for untouched keys survive.
    assert updated["bitrate"] == 64000
    # Fresh read (cache cleared) comes back from SQLite.
    store.reset_store_state()
    reloaded = store.get_settings(10)
    assert reloaded["user_limit"] == 7
    assert reloaded["idle_minutes"] == 30


def test_sqlite_defaults_for_new_guild(sqlite_env):
    settings = store.get_settings(99)
    assert settings["user_limit"] == 5
    assert settings["idle_minutes"] == 0
    assert settings["log_channel_id"] is None
    assert settings["max_channels_per_user"] == 1
    assert settings["create_cooldown_seconds"] == 60


def test_sqlite_clear(sqlite_env):
    store.update_settings(10, {"user_limit": 7})
    store.clear_settings(10)
    assert store.get_settings(10)["user_limit"] == 5


def test_sqlite_preload(sqlite_env):
    store.update_settings(10, {"user_limit": 7})
    store.update_settings(20, {"user_limit": 9})
    store.reset_store_state()
    assert store.preload_all_settings() == 2
    assert store.all_settings()[10]["user_limit"] == 7
    assert store.all_settings()[20]["user_limit"] == 9


def test_sqlite_partial_update_keeps_other_fields(sqlite_env):
    store.update_settings(10, {"category_id": 111, "lobby_id": 222})
    store.update_settings(10, {"user_limit": 3})
    settings = store.get_settings(10)
    assert settings["category_id"] == 111
    assert settings["lobby_id"] == 222
    assert settings["user_limit"] == 3


def test_supabase_round_trip(supabase_env):
    updated = store.update_settings(10, {"user_limit": 8, "log_channel_id": 555})
    assert updated["user_limit"] == 8
    assert updated["log_channel_id"] == 555
    store.reset_store_state()
    reloaded = store.get_settings(10)
    assert reloaded["user_limit"] == 8
    assert reloaded["log_channel_id"] == 555
    # The fake backend received the full row incl. v2 columns.
    assert supabase_env.backend[10]["idle_minutes"] == 0


def test_supabase_clear(supabase_env):
    store.update_settings(10, {"user_limit": 8})
    store.clear_settings(10)
    assert 10 not in supabase_env.backend
    assert store.get_settings(10)["user_limit"] == 5


def test_row_to_settings_old_row_missing_v2_columns():
    old_row = {
        "category_id": 1,
        "lobby_id": 2,
        "user_limit": 5,
        "bitrate": 64000,
        "autodelete_seconds": 60,
    }
    settings = store._row_to_settings(old_row)
    assert settings["idle_minutes"] == 0
    assert settings["log_channel_id"] is None
    assert settings["max_channels_per_user"] == 1
    assert settings["create_cooldown_seconds"] == 60
