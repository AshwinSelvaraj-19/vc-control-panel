"""Tests for bot.cooldowns — temp VC creation anti-spam guard."""

from bot.cooldowns import CooldownStore, check_creation_allowed


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_not_on_cooldown_when_never_created():
    store = CooldownStore()
    assert store.is_on_cooldown(1, 60) is False
    assert store.wait_seconds(1, 60) == 0


def test_cooldown_after_creation():
    clock = FakeClock()
    store = CooldownStore(clock=clock)
    store.mark_created(1)
    assert store.is_on_cooldown(1, 60) is True
    assert store.wait_seconds(1, 60) == 60


def test_cooldown_expires():
    clock = FakeClock()
    store = CooldownStore(clock=clock)
    store.mark_created(1)
    clock.now += 61
    assert store.is_on_cooldown(1, 60) is False
    assert store.wait_seconds(1, 60) == 0


def test_wait_seconds_counts_down():
    clock = FakeClock()
    store = CooldownStore(clock=clock)
    store.mark_created(1)
    clock.now += 25
    assert store.wait_seconds(1, 60) == 35


def test_zero_cooldown_never_blocks():
    clock = FakeClock()
    store = CooldownStore(clock=clock)
    store.mark_created(1)
    assert store.is_on_cooldown(1, 0) is False


def test_check_allowed_when_free():
    store = CooldownStore()
    allowed, reason = check_creation_allowed(
        user_id=1,
        owned_channel_count=0,
        max_channels_per_user=1,
        cooldown_seconds=60,
        store=store,
    )
    assert allowed is True
    assert reason == ""


def test_check_blocked_by_max_channels_single():
    store = CooldownStore()
    allowed, reason = check_creation_allowed(
        user_id=1,
        owned_channel_count=1,
        max_channels_per_user=1,
        cooldown_seconds=60,
        store=store,
    )
    assert allowed is False
    assert "already own" in reason


def test_check_blocked_by_max_channels_multiple():
    store = CooldownStore()
    allowed, reason = check_creation_allowed(
        user_id=1,
        owned_channel_count=3,
        max_channels_per_user=3,
        cooldown_seconds=60,
        store=store,
    )
    assert allowed is False
    assert "3 temporary VCs" in reason


def test_check_blocked_by_cooldown():
    clock = FakeClock()
    store = CooldownStore(clock=clock)
    store.mark_created(1)
    allowed, reason = check_creation_allowed(
        user_id=1,
        owned_channel_count=0,
        max_channels_per_user=1,
        cooldown_seconds=60,
        store=store,
    )
    assert allowed is False
    assert "wait 60 seconds" in reason


def test_max_channels_checked_before_cooldown():
    clock = FakeClock()
    store = CooldownStore(clock=clock)
    store.mark_created(1)
    allowed, reason = check_creation_allowed(
        user_id=1,
        owned_channel_count=1,
        max_channels_per_user=1,
        cooldown_seconds=60,
        store=store,
    )
    assert allowed is False
    assert "already own" in reason
