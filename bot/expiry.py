"""Channel expiry countdown + occupancy progress bar — pure helpers (v3).

Used by the redesigned control panel embed: a temp channel that is empty
shows a live countdown until auto-delete, and the member list shows a
text progress bar for occupancy.
"""

from __future__ import annotations


def format_countdown(seconds: float) -> str:
    """Human-readable countdown: ``42s``, ``1m 30s``, ``12m 5s``, ``2h 3m``.

    Negative or zero values mean the deadline already passed.
    """
    total = int(seconds)
    if total <= 0:
        return "0s"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def countdown_text(delete_at: float | None, *, now: float) -> str | None:
    """Live countdown label for a scheduled deletion, or None.

    Returns e.g. ``"in 42s"`` while the deadline is in the future,
    ``"deleting…"`` once it has passed, and None when no deletion is
    scheduled (channel occupied, or autodelete disabled).
    """
    if delete_at is None:
        return None
    remaining = delete_at - now
    if remaining <= 0:
        return "deleting…"
    return f"in {format_countdown(remaining)}"


def progress_bar(used: int, total: int, *, width: int = 10) -> str:
    """Text occupancy bar: ``██████░░░░ 6/10`` (or ``██████░░░░ 6/∞``).

    ``total == 0`` means unlimited — the bar is shown empty with ``∞``.
    """
    if total <= 0:
        return f"{'░' * width} {used}/∞"
    filled = min(width, max(0, round(used / total * width)))
    return f"{'█' * filled}{'░' * (width - filled)} {used}/{total}"


def channel_state(*, locked: bool, hidden: bool, full: bool) -> tuple[str, str]:
    """Panel state label + emoji for a channel.

    Priority: full beats locked (a full channel is the most urgent state).
    Returns ``(label, emoji)`` — e.g. ``("FULL", "🔴")``.
    """
    if full:
        return "FULL", "🔴"
    if locked:
        return "LOCKED", "🟠"
    if hidden:
        return "HIDDEN", "🟡"
    return "OPEN", "🟢"
