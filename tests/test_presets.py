"""Tests for bot.presets — preset validation and name patterns."""

from bot.presets import apply_pattern, validate_preset, validate_preset_name


def test_validate_preset_name_ok():
    assert validate_preset_name("gaming") == (True, "")


def test_validate_preset_name_empty():
    ok, error = validate_preset_name("   ")
    assert ok is False
    assert "empty" in error


def test_validate_preset_name_too_long():
    ok, error = validate_preset_name("x" * 33)
    assert ok is False
    assert "too long" in error


def test_validate_preset_ok():
    assert validate_preset("🎮 {user}'s Room", 5, 96) == (True, "")


def test_validate_preset_empty_pattern():
    ok, error = validate_preset("   ", 5, 96)
    assert ok is False
    assert "empty" in error


def test_validate_preset_bad_limit():
    ok, error = validate_preset("Room", 100, 96)
    assert ok is False
    assert "limit" in error.lower()


def test_validate_preset_zero_limit_ok():
    assert validate_preset("Room", 0, 96) == (True, "")


def test_validate_preset_bad_bitrate():
    ok, error = validate_preset("Room", 5, 999)
    assert ok is False
    assert "Bitrate" in error


def test_apply_pattern_user_placeholder():
    assert apply_pattern("🎮 {user}'s Room", "Ashwin") == "🎮 Ashwin's Room"


def test_apply_pattern_name_alias():
    assert apply_pattern("{name} — Chill", "Ashwin") == "Ashwin — Chill"


def test_apply_pattern_no_placeholder():
    assert apply_pattern("General Gaming", "Ashwin") == "General Gaming"


def test_apply_pattern_sanitised():
    assert apply_pattern("{user}@Room", "Ashwin") == "AshwinRoom"
