"""Tests for bot.utils.ownership v2 additions — transfer and claim."""

from bot.utils.ownership import (
    can_claim,
    count_channels_for_user,
    get_channel_for_user,
    get_ownership,
    register_channel,
    transfer_channel,
)


def test_transfer_moves_ownership():
    register_channel(100, 1, 10)
    result = transfer_channel(100, 2)
    assert result is not None
    assert result.owner == 2
    assert get_ownership(100).owner == 2
    assert get_channel_for_user(1) is None
    assert get_channel_for_user(2) == 100


def test_transfer_unknown_channel():
    assert transfer_channel(999, 2) is None


def test_claim_allowed_when_owner_left():
    register_channel(100, 1, 10)
    allowed, reason = can_claim(100, 2, [2, 3])
    assert allowed is True
    assert reason == ""


def test_claim_denied_when_owner_present():
    register_channel(100, 1, 10)
    allowed, reason = can_claim(100, 2, [1, 2])
    assert allowed is False
    assert "owner is still here" in reason


def test_claim_denied_when_claimer_not_inside():
    register_channel(100, 1, 10)
    allowed, reason = can_claim(100, 2, [3, 4])
    assert allowed is False
    assert "inside the channel" in reason


def test_claim_denied_when_already_owner():
    register_channel(100, 1, 10)
    allowed, reason = can_claim(100, 1, [1, 2])
    assert allowed is False
    assert "already own" in reason


def test_claim_denied_for_non_temp_channel():
    allowed, reason = can_claim(999, 2, [2])
    assert allowed is False
    assert "not a temporary" in reason


def test_count_channels_for_user():
    assert count_channels_for_user(1) == 0
    register_channel(100, 1, 10)
    assert count_channels_for_user(1) == 1
    assert count_channels_for_user(2) == 0
