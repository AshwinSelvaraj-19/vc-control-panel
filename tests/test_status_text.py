"""Tests for bot.utils.voice_status — status text builder."""

from bot.utils.voice_status import build_status_text


def test_status_text_basic():
    text = build_status_text(
        member_count=777, voice_count=12, voice_channel_count=4
    )
    assert "777" in text
    assert "12 in 4 VCs" in text


def test_status_text_with_busiest():
    text = build_status_text(
        member_count=100,
        voice_count=9,
        voice_channel_count=3,
        busiest=[("Gaming", 5), ("Chill", 3), ("Study", 1)],
    )
    assert "Gaming (5)" in text
    assert "Chill (3)" in text
    assert "Study (1)" in text


def test_status_text_no_busiest():
    text = build_status_text(
        member_count=10, voice_count=0, voice_channel_count=0, busiest=[]
    )
    assert "🔥" not in text
    assert "0 in 0 VCs" in text


def test_status_text_length_capped():
    long_names = [(f"Channel-{i}-" + "x" * 100, 5) for i in range(3)]
    text = build_status_text(
        member_count=10, voice_count=15, voice_channel_count=3, busiest=long_names
    )
    assert len(text) <= 500
