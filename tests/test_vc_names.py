"""Tests for bot.vc_names — channel name sanitising."""

from bot.constants import TEMP_CHANNEL_PREFIX
from bot.vc_names import apply_temp_prefix, build_channel_name, sanitize_channel_name


def test_sanitize_strips_whitespace():
    assert sanitize_channel_name("  Gaming Room  ") == "Gaming Room"


def test_sanitize_collapses_whitespace():
    assert sanitize_channel_name("a   b  c") == "a b c"


def test_sanitize_removes_forbidden_chars():
    assert sanitize_channel_name("a@b#c:d") == "abcd"


def test_sanitize_removes_control_chars():
    assert sanitize_channel_name("a\nb\rc") == "abc"


def test_sanitize_empty_after_cleaning():
    assert sanitize_channel_name("  @#:  ") == ""


def test_sanitize_truncates():
    assert sanitize_channel_name("x" * 150) == "x" * 100
    assert sanitize_channel_name("x" * 150, max_length=10) == "x" * 10


def test_apply_temp_prefix():
    assert apply_temp_prefix("Gaming") == f"{TEMP_CHANNEL_PREFIX}Gaming"
    assert apply_temp_prefix(f"{TEMP_CHANNEL_PREFIX}Gaming") == f"{TEMP_CHANNEL_PREFIX}Gaming"


def test_build_channel_name_temp():
    assert build_channel_name("Gaming", is_temp_channel=True) == f"{TEMP_CHANNEL_PREFIX}Gaming"


def test_build_channel_name_normal():
    assert build_channel_name("Gaming", is_temp_channel=False) == "Gaming"


def test_build_channel_name_empty():
    assert build_channel_name("   ", is_temp_channel=True) == ""


def test_build_channel_name_long_temp_fits_limit():
    name = build_channel_name("x" * 150, is_temp_channel=True)
    assert len(name) == 100
    assert name.startswith(TEMP_CHANNEL_PREFIX)
