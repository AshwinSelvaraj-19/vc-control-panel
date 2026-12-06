"""Tests for bot.expiry — countdowns, progress bar, channel state (v3)."""

from bot.expiry import (
    channel_state,
    countdown_text,
    format_countdown,
    progress_bar,
)


def test_format_countdown():
    assert format_countdown(0) == "0s"
    assert format_countdown(-5) == "0s"
    assert format_countdown(42) == "42s"
    assert format_countdown(90) == "1m 30s"
    assert format_countdown(725) == "12m 5s"
    assert format_countdown(3661) == "1h 1m"
    assert format_countdown(90061) == "1d 1h"


def test_countdown_text():
    assert countdown_text(None, now=1000.0) is None
    assert countdown_text(1042.0, now=1000.0) == "in 42s"
    assert countdown_text(1000.0, now=1000.0) == "deleting…"
    assert countdown_text(999.0, now=1000.0) == "deleting…"


def test_progress_bar():
    assert progress_bar(0, 6) == "░░░░░░░░░░ 0/6"
    assert progress_bar(3, 6) == "█████░░░░░ 3/6"
    assert progress_bar(6, 6) == "██████████ 6/6"
    assert progress_bar(4, 0) == "░░░░░░░░░░ 4/∞"
    # Over-full clamps to a full bar.
    assert progress_bar(9, 6) == "██████████ 9/6"


def test_channel_state_priority():
    assert channel_state(locked=False, hidden=False, full=False) == ("OPEN", "🟢")
    assert channel_state(locked=True, hidden=False, full=False) == ("LOCKED", "🟠")
    assert channel_state(locked=False, hidden=True, full=False) == ("HIDDEN", "🟡")
    # Full beats locked.
    assert channel_state(locked=True, hidden=False, full=True) == ("FULL", "🔴")
