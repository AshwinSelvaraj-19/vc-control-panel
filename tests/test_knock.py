"""Tests for bot.knock — knock to join (v3)."""

from bot.knock import (
    KNOCK_STATUS_ALLOWED,
    KNOCK_STATUS_DENIED,
    KnockStore,
    is_knockable,
)


class _Clock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_knockable_when_locked():
    assert is_knockable(locked=True, user_limit=0, member_count=0)[0] is True


def test_knockable_when_full():
    assert is_knockable(locked=False, user_limit=5, member_count=5)[0] is True
    assert is_knockable(locked=False, user_limit=5, member_count=4)[0] is False


def test_not_knockable_when_open():
    ok, reason = is_knockable(locked=False, user_limit=0, member_count=3)
    assert ok is False
    assert "just join" in reason


def test_create_and_get():
    store = KnockStore(clock=_Clock())
    req = store.create(requester_id=10, channel_id=100, owner_id=1, guild_id=777)
    assert req.knock_id
    assert store.get(req.knock_id) is req
    assert req.status == "pending"
    assert req.seconds_left(now=1000.0) == 60
    assert len(store) == 1


def test_already_knocked_blocks_duplicates():
    store = KnockStore(clock=_Clock())
    store.create(requester_id=10, channel_id=100, owner_id=1, guild_id=777)
    assert store.already_knocked(10, 100) is True
    assert store.already_knocked(11, 100) is False
    assert store.already_knocked(10, 101) is False


def test_resolve_allowed_and_denied():
    store = KnockStore(clock=_Clock())
    req = store.create(requester_id=10, channel_id=100, owner_id=1, guild_id=777)
    assert store.resolve(req.knock_id, KNOCK_STATUS_ALLOWED).status == "allowed"
    assert store.already_knocked(10, 100) is False  # no longer pending
    req2 = store.create(requester_id=11, channel_id=100, owner_id=1, guild_id=777)
    assert store.resolve(req2.knock_id, KNOCK_STATUS_DENIED).status == "denied"
    assert store.resolve("nope", KNOCK_STATUS_ALLOWED) is None


def test_expiry_and_prune():
    clock = _Clock()
    store = KnockStore(clock=clock)
    req = store.create(requester_id=10, channel_id=100, owner_id=1, guild_id=777)
    assert req.is_expired(now=1059.0) is False
    assert req.is_expired(now=1060.0) is True
    assert req.seconds_left(now=1059.0) == 1
    clock.now = 1061.0
    assert store.pending_for_channel(100) == []
    assert store.prune() == 1
    assert len(store) == 0


def test_prune_drops_resolved_requests():
    store = KnockStore(clock=_Clock())
    req = store.create(requester_id=10, channel_id=100, owner_id=1, guild_id=777)
    store.resolve(req.knock_id, KNOCK_STATUS_ALLOWED)
    assert store.prune() == 1
    assert store.get(req.knock_id) is None
