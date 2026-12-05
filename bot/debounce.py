"""Keyed async debouncer — coalesce bursts into one call (v3).

Voice-state events arrive in bursts (a user joining fires join + mute +
deafen updates; a server-wide move fires one event per member). Without
debouncing, every event would rebuild the control panel embed and hit
the Discord API. :class:`Debouncer` collapses all calls for the same
``key`` inside the delay window into a single execution of the latest
callback.

The class is deliberately small and loop-aware so tests can drive it
with real ``asyncio`` and tiny delays.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

logger = logging.getLogger("bot.debounce")


class Debouncer:
    """Coalesce rapid calls per key into one delayed execution.

    ``schedule(key, coro_fn)`` cancels any pending execution for ``key``
    and starts a fresh ``delay``-second timer; when the timer fires, the
    *latest* ``coro_fn`` is awaited exactly once. ``coro_fn`` is a
    zero-argument callable returning an awaitable.
    """

    def __init__(self, *, delay: float = 5.0) -> None:
        self._delay = delay
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._pending: dict[str, Callable[[], Awaitable[None]]] = {}

    def schedule(
        self,
        key: str,
        coro_fn: Callable[[], Awaitable[None]],
    ) -> None:
        """(Re)schedule ``coro_fn`` for ``key`` after the delay."""
        self._pending[key] = coro_fn
        existing = self._tasks.get(key)
        if existing is not None and not existing.done():
            existing.cancel()
        self._tasks[key] = asyncio.create_task(self._run(key))

    async def _run(self, key: str) -> None:
        try:
            await asyncio.sleep(self._delay)
        except asyncio.CancelledError:
            return
        coro_fn = self._pending.pop(key, None)
        self._tasks.pop(key, None)
        if coro_fn is None:
            return
        try:
            await coro_fn()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Debounced callback failed for key %s.", key)

    async def flush(self, key: str) -> None:
        """Run the pending callback for ``key`` immediately, if any."""
        existing = self._tasks.get(key)
        if existing is not None and not existing.done():
            existing.cancel()
        coro_fn = self._pending.pop(key, None)
        self._tasks.pop(key, None)
        if coro_fn is not None:
            await coro_fn()

    def cancel(self, key: str) -> None:
        """Drop any pending callback for ``key`` without running it."""
        existing = self._tasks.pop(key, None)
        if existing is not None and not existing.done():
            existing.cancel()
        self._pending.pop(key, None)

    def cancel_all(self) -> None:
        """Drop every pending callback (used on shutdown / in tests)."""
        for key in list(self._tasks):
            self.cancel(key)

    @property
    def pending_keys(self) -> set[str]:
        """Keys with a callback still waiting to run."""
        return set(self._pending)
