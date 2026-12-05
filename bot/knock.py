"""Knock to join — request access to a full/locked temp VC (v3).

Flow: a member who cannot join a temp VC (locked, or at its member
limit) runs ``/vc knock`` (or presses KNOCK on a public panel message).
The owner receives a DM with Allow / Deny buttons. The request is valid
for 60 s; allowing grants the requester a connect overwrite, denying
notifies them. The store is in-memory and clock-injectable so it is
unit-testable; knocks do not survive a restart (a 60 s lifetime makes
that acceptable).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from bot.constants import KNOCK_TTL_SECONDS

KNOCK_STATUS_PENDING = "pending"
KNOCK_STATUS_ALLOWED = "allowed"
KNOCK_STATUS_DENIED = "denied"
KNOCK_STATUS_EXPIRED = "expired"


@dataclass
class KnockRequest:
    """One knock request."""

    knock_id: str
    requester_id: int
    channel_id: int
    owner_id: int
    guild_id: int
    created_at: float = field(default_factory=time.time)
    ttl_seconds: int = KNOCK_TTL_SECONDS
    status: str = KNOCK_STATUS_PENDING

    def is_expired(self, *, now: float) -> bool:
        """True when the request is past its lifetime."""
        return (now - self.created_at) >= self.ttl_seconds

    def seconds_left(self, *, now: float) -> int:
        """Whole seconds remaining before expiry (0 when expired)."""
        return max(0, int(self.ttl_seconds - (now - self.created_at)))


def is_knockable(
    *,
    locked: bool,
    user_limit: int,
    member_count: int,
) -> tuple[bool, str]:
    """Decide whether knocking makes sense for a channel.

    Knocking is only useful when the requester *cannot* just join:
    the channel is locked, or it is at its member limit. Returns
    ``(True, "")`` when a knock is appropriate, otherwise
    ``(False, reason)`` telling the user to simply join.
    """
    if locked:
        return True, ""
    if user_limit > 0 and member_count >= user_limit:
        return True, ""
    return False, "That channel is open — you can just join it."


class KnockStore:
    """In-memory knock requests, keyed by knock id."""

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.time
        self._requests: dict[str, KnockRequest] = {}

    def create(
        self,
        *,
        requester_id: int,
        channel_id: int,
        owner_id: int,
        guild_id: int,
        ttl_seconds: int = KNOCK_TTL_SECONDS,
    ) -> KnockRequest:
        """Create a knock request. Returns the request (with its id)."""
        request = KnockRequest(
            knock_id=uuid.uuid4().hex[:12],
            requester_id=requester_id,
            channel_id=channel_id,
            owner_id=owner_id,
            guild_id=guild_id,
            created_at=self._clock(),
            ttl_seconds=ttl_seconds,
        )
        self._requests[request.knock_id] = request
        return request

    def get(self, knock_id: str) -> KnockRequest | None:
        """Return a request by id, or None."""
        return self._requests.get(knock_id)

    def pending_for_channel(self, channel_id: int) -> list[KnockRequest]:
        """Pending (unexpired) knocks for one channel."""
        now = self._clock()
        return [
            req
            for req in self._requests.values()
            if req.channel_id == channel_id
            and req.status == KNOCK_STATUS_PENDING
            and not req.is_expired(now=now)
        ]

    def already_knocked(self, requester_id: int, channel_id: int) -> bool:
        """True when ``requester_id`` already has a pending knock here."""
        return any(
            req.requester_id == requester_id for req in self.pending_for_channel(channel_id)
        )

    def resolve(self, knock_id: str, status: str) -> KnockRequest | None:
        """Mark a request allowed/denied. Returns it, or None when unknown."""
        request = self._requests.get(knock_id)
        if request is None:
            return None
        request.status = status
        return request

    def prune(self, *, now: float | None = None) -> int:
        """Expire pending requests past their TTL; drop resolved ones.

        Returns the number of requests removed.
        """
        current = self._clock() if now is None else now
        removed = 0
        for knock_id, request in list(self._requests.items()):
            if request.status != KNOCK_STATUS_PENDING:
                del self._requests[knock_id]
                removed += 1
            elif request.is_expired(now=current):
                request.status = KNOCK_STATUS_EXPIRED
                del self._requests[knock_id]
                removed += 1
        return removed

    def __len__(self) -> int:
        return len(self._requests)


# Module-level store used by the commands and the decision view.
knock_store = KnockStore()
