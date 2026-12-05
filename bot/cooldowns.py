"""Anti-spam guard for temp channel creation — pure, clock-injectable.

Enforces two limits before a temp channel is created:

1. A per-user creation cooldown (seconds since the user's last creation).
2. A maximum number of temp channels one user may own at once.

The store is in-memory and keyed by user id. The clock is injectable so
tests can advance time deterministically.
"""

from __future__ import annotations

import time
from typing import Callable


class CooldownStore:
    """Tracks last-creation timestamps per user."""

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._last_created: dict[int, float] = {}

    def seconds_since_last(self, user_id: int) -> float | None:
        """Seconds since ``user_id`` last created a channel, or None."""
        last = self._last_created.get(user_id)
        if last is None:
            return None
        return self._clock() - last

    def is_on_cooldown(self, user_id: int, cooldown_seconds: int) -> bool:
        """True when ``user_id`` created a channel within the cooldown."""
        if cooldown_seconds <= 0:
            return False
        elapsed = self.seconds_since_last(user_id)
        if elapsed is None:
            return False
        return elapsed < cooldown_seconds

    def wait_seconds(self, user_id: int, cooldown_seconds: int) -> int:
        """Whole seconds remaining on the cooldown (0 when not cooling down)."""
        elapsed = self.seconds_since_last(user_id)
        if elapsed is None or cooldown_seconds <= 0:
            return 0
        remaining = cooldown_seconds - elapsed
        return max(0, int(remaining) + (1 if remaining % 1 else 0))

    def mark_created(self, user_id: int) -> None:
        """Record that ``user_id`` just created a temp channel."""
        self._last_created[user_id] = self._clock()

    def reset(self, user_id: int | None = None) -> None:
        """Clear cooldown state (all users, or one user)."""
        if user_id is None:
            self._last_created.clear()
        else:
            self._last_created.pop(user_id, None)


def check_creation_allowed(
    *,
    user_id: int,
    owned_channel_count: int,
    max_channels_per_user: int,
    cooldown_seconds: int,
    store: CooldownStore,
) -> tuple[bool, str]:
    """Decide whether ``user_id`` may create another temp channel.

    Returns ``(True, "")`` when allowed, otherwise ``(False, reason)``
    with a human-readable reason for the user.
    """
    if owned_channel_count >= max_channels_per_user:
        if max_channels_per_user == 1:
            return (
                False,
                "You already own a temporary VC. "
                "Use it, or delete it before creating another one.",
            )
        return (
            False,
            f"You already own {owned_channel_count} temporary VCs "
            f"(maximum {max_channels_per_user}).",
        )
    if store.is_on_cooldown(user_id, cooldown_seconds):
        wait = store.wait_seconds(user_id, cooldown_seconds)
        return (
            False,
            f"Please wait {wait} second{'s' if wait != 1 else ''} "
            "before creating another temporary VC.",
        )
    return True, ""
