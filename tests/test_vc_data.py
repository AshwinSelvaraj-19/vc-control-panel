"""Tests for bot.vc_data — SQLite presets and voice sessions."""

from bot.vc_data import (
    delete_preset,
    end_session,
    get_guild_sessions_since,
    get_preset,
    get_user_sessions,
    list_presets,
    save_preset,
    start_session,
)


def test_preset_save_and_get(tmp_db):
    ok, error = save_preset(tmp_db, 10, "gaming", "🎮 {user}'s Room", 5, 96000)
    assert ok is True
    assert error == ""
    preset = get_preset(tmp_db, 10, "gaming")
    assert preset is not None
    assert preset["pattern"] == "🎮 {user}'s Room"
    assert preset["user_limit"] == 5
    assert preset["bitrate"] == 96000


def test_preset_get_missing(tmp_db):
    assert get_preset(tmp_db, 10, "nope") is None


def test_preset_list_ordered(tmp_db):
    save_preset(tmp_db, 10, "zeta", "Z", 5, 64000)
    save_preset(tmp_db, 10, "alpha", "A", 0, 96000)
    names = [p["name"] for p in list_presets(tmp_db, 10)]
    assert names == ["alpha", "zeta"]


def test_preset_list_isolated_per_guild(tmp_db):
    save_preset(tmp_db, 10, "gaming", "G", 5, 64000)
    save_preset(tmp_db, 20, "gaming", "G", 5, 64000)
    assert len(list_presets(tmp_db, 10)) == 1
    assert len(list_presets(tmp_db, 20)) == 1


def test_preset_update_same_name(tmp_db):
    save_preset(tmp_db, 10, "gaming", "Old", 5, 64000)
    ok, _ = save_preset(tmp_db, 10, "gaming", "New", 0, 96000)
    assert ok is True
    preset = get_preset(tmp_db, 10, "gaming")
    assert preset["pattern"] == "New"
    assert preset["user_limit"] == 0


def test_preset_cap(tmp_db, monkeypatch):
    import bot.vc_data as vc_data

    monkeypatch.setattr(vc_data, "MAX_PRESETS_PER_GUILD", 2)
    save_preset(tmp_db, 10, "a", "A", 5, 64000)
    save_preset(tmp_db, 10, "b", "B", 5, 64000)
    ok, error = save_preset(tmp_db, 10, "c", "C", 5, 64000)
    assert ok is False
    assert "maximum" in error
    # Updating an existing preset still works at the cap.
    ok, _ = save_preset(tmp_db, 10, "a", "A2", 5, 64000)
    assert ok is True


def test_preset_delete(tmp_db):
    save_preset(tmp_db, 10, "gaming", "G", 5, 64000)
    assert delete_preset(tmp_db, 10, "gaming") is True
    assert delete_preset(tmp_db, 10, "gaming") is False
    assert get_preset(tmp_db, 10, "gaming") is None


def test_session_start_end_duration(tmp_db):
    start_session(tmp_db, 10, 1, 100, now=1000.0)
    duration = end_session(tmp_db, 10, 1, now=1600.0)
    assert duration == 600.0
    sessions = get_user_sessions(tmp_db, 10, 1)
    assert len(sessions) == 1
    assert sessions[0]["duration_seconds"] == 600.0
    assert sessions[0]["channel_id"] == 100


def test_session_end_without_open_session(tmp_db):
    assert end_session(tmp_db, 10, 1, now=1000.0) is None


def test_session_second_end_is_none(tmp_db):
    start_session(tmp_db, 10, 1, 100, now=1000.0)
    end_session(tmp_db, 10, 1, now=1100.0)
    assert end_session(tmp_db, 10, 1, now=1200.0) is None


def test_sessions_since_window(tmp_db):
    start_session(tmp_db, 10, 1, 100, now=1000.0)
    end_session(tmp_db, 10, 1, now=1100.0)
    start_session(tmp_db, 10, 2, 100, now=5000.0)
    end_session(tmp_db, 10, 2, now=5100.0)
    recent = get_guild_sessions_since(tmp_db, 10, since=4000.0)
    assert len(recent) == 1
    assert recent[0]["user_id"] == 2


def test_open_session_not_returned(tmp_db):
    start_session(tmp_db, 10, 1, 100, now=1000.0)
    assert get_user_sessions(tmp_db, 10, 1) == []
