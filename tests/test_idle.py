"""Tests for bot.idle — idle member decision logic."""

from bot.idle import decide_idle_action, is_idle_state


def test_is_idle_state_self_mute_and_deaf():
    assert is_idle_state(self_mute=True, self_deaf=True) is True


def test_is_idle_state_server_mute_and_deaf():
    assert is_idle_state(self_mute=False, self_deaf=False, mute=True, deaf=True) is True


def test_is_idle_state_muted_only():
    assert is_idle_state(self_mute=True, self_deaf=False) is False


def test_is_idle_state_deaf_only():
    assert is_idle_state(self_mute=False, self_deaf=True) is False


def test_decide_no_action_when_feature_off():
    assert (
        decide_idle_action(
            idle=True,
            alone=True,
            idle_seconds=9999,
            threshold_minutes=0,
            afk_channel_id=123,
        )
        is None
    )


def test_decide_no_action_when_not_idle():
    assert (
        decide_idle_action(
            idle=False,
            alone=True,
            idle_seconds=9999,
            threshold_minutes=30,
            afk_channel_id=123,
        )
        is None
    )


def test_decide_no_action_when_not_alone():
    assert (
        decide_idle_action(
            idle=True,
            alone=False,
            idle_seconds=9999,
            threshold_minutes=30,
            afk_channel_id=123,
        )
        is None
    )


def test_decide_no_action_before_threshold():
    assert (
        decide_idle_action(
            idle=True,
            alone=True,
            idle_seconds=29 * 60,
            threshold_minutes=30,
            afk_channel_id=123,
        )
        is None
    )


def test_decide_move_afk_at_threshold():
    assert (
        decide_idle_action(
            idle=True,
            alone=True,
            idle_seconds=30 * 60,
            threshold_minutes=30,
            afk_channel_id=123,
        )
        == "move_afk"
    )


def test_decide_disconnect_without_afk():
    assert (
        decide_idle_action(
            idle=True,
            alone=True,
            idle_seconds=3600,
            threshold_minutes=30,
            afk_channel_id=None,
        )
        == "disconnect"
    )
