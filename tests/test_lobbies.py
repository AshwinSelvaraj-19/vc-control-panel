"""Tests for multi-lobby support (v3): resolution + SQLite store + meta."""

from bot.lobbies import is_lobby_channel, render_welcome, resolve_lobby
from bot.vc_data import (
    add_lobby,
    delete_channel_meta,
    get_channel_delete_delay,
    get_channel_welcome,
    get_lobby,
    list_lobbies,
    remove_lobby,
    set_channel_delete_delay,
    set_channel_welcome,
)


def test_resolve_legacy_lobby():
    resolved = resolve_lobby(
        100,
        legacy_lobby_id=100,
        legacy_category_id=200,
        lobbies=[],
    )
    assert resolved == {
        "lobby_id": 100,
        "category_id": 200,
        "preset_name": None,
    }


def test_resolve_extra_lobby_with_preset():
    resolved = resolve_lobby(
        101,
        legacy_lobby_id=100,
        legacy_category_id=200,
        lobbies=[{"lobby_id": 101, "category_id": 201, "preset_name": "chill"}],
    )
    assert resolved == {
        "lobby_id": 101,
        "category_id": 201,
        "preset_name": "chill",
    }


def test_resolve_non_lobby_returns_none():
    assert (
        resolve_lobby(
            999,
            legacy_lobby_id=100,
            legacy_category_id=200,
            lobbies=[{"lobby_id": 101, "category_id": 201, "preset_name": None}],
        )
        is None
    )


def test_legacy_wins_on_id_clash():
    resolved = resolve_lobby(
        100,
        legacy_lobby_id=100,
        legacy_category_id=200,
        lobbies=[{"lobby_id": 100, "category_id": 201, "preset_name": "x"}],
    )
    assert resolved["category_id"] == 200
    assert resolved["preset_name"] is None


def test_is_lobby_channel():
    assert is_lobby_channel(100, legacy_lobby_id=100, lobbies=[]) is True
    assert (
        is_lobby_channel(
            101,
            legacy_lobby_id=100,
            lobbies=[{"lobby_id": 101, "category_id": 201}],
        )
        is True
    )
    assert is_lobby_channel(999, legacy_lobby_id=100, lobbies=[]) is False


def test_render_welcome():
    assert (
        render_welcome("Hey {user}, welcome in!", member_name="Ash")
        == "Hey Ash, welcome in!"
    )
    assert render_welcome("Hi {member}!", member_name="Ash") == "Hi Ash!"
    assert render_welcome("   ", member_name="Ash") == ""


def test_lobby_store_crud(tmp_db):
    ok, error = add_lobby(tmp_db, 1, 100, 200, "chill")
    assert ok is True and error == ""
    assert get_lobby(tmp_db, 1, 100) == {
        "lobby_id": 100,
        "category_id": 200,
        "preset_name": "chill",
    }
    assert len(list_lobbies(tmp_db, 1)) == 1
    # Updating the same lobby replaces it.
    ok, _ = add_lobby(tmp_db, 1, 100, 201, None)
    assert ok is True
    assert get_lobby(tmp_db, 1, 100)["category_id"] == 201
    assert remove_lobby(tmp_db, 1, 100) is True
    assert remove_lobby(tmp_db, 1, 100) is False
    assert list_lobbies(tmp_db, 1) == []
    assert get_lobby(tmp_db, 1, 100) is None


def test_lobby_cap(tmp_db):
    for i in range(10):
        ok, _ = add_lobby(tmp_db, 1, 100 + i, 200)
        assert ok is True
    ok, error = add_lobby(tmp_db, 1, 200, 200)
    assert ok is False
    assert "maximum" in error
    # Updating an existing lobby does not count against the cap.
    ok, _ = add_lobby(tmp_db, 1, 100, 201, None)
    assert ok is True


def test_channel_welcome_crud(tmp_db):
    assert get_channel_welcome(tmp_db, 500) is None
    set_channel_welcome(tmp_db, 500, "  Hey {user}!  ")
    assert get_channel_welcome(tmp_db, 500) == "Hey {user}!"
    set_channel_welcome(tmp_db, 500, None)
    assert get_channel_welcome(tmp_db, 500) is None


def test_channel_delete_delay_crud(tmp_db):
    assert get_channel_delete_delay(tmp_db, 500) is None
    set_channel_delete_delay(tmp_db, 500, 900)
    assert get_channel_delete_delay(tmp_db, 500) == 900
    set_channel_delete_delay(tmp_db, 500, None)
    assert get_channel_delete_delay(tmp_db, 500) is None


def test_delete_channel_meta_clears_both(tmp_db):
    set_channel_welcome(tmp_db, 500, "hi")
    set_channel_delete_delay(tmp_db, 500, 900)
    delete_channel_meta(tmp_db, 500)
    assert get_channel_welcome(tmp_db, 500) is None
    assert get_channel_delete_delay(tmp_db, 500) is None
