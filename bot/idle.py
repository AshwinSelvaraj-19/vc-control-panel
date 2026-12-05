"""Idle handling — pure decision logic for idle voice members.

A member counts as *idle* when they are muted AND deafened (self-mute /
self-deafen, or server mute / server deafen) and have been in that state
continuously. When the idle time reaches the guild's configured threshold
(``idle_minutes``, 0 = feature off), the member is moved to the guild's
AFK channel — or disconnected when the guild has no AFK channel.

"Alone" matters: the sweep only acts on members who are alone in their
channel, so an idle member sitting in a busy channel with friends is
never moved.
"""

from __future__ import annotations


def is_idle_state(
    *,
    self_mute: bool,
    self_deaf: bool,
    mute: bool = False,
    deaf: bool = False,
) -> bool:
    """True when a voice state counts as muted+deafened (self or server)."""
    return (self_mute or mute) and (self_deaf or deaf)


def decide_idle_action(
    *,
    idle: bool,
    alone: bool,
    idle_seconds: float,
    threshold_minutes: int,
    afk_channel_id: int | None,
) -> str | None:
    """Decide what to do with an idle member.

    Returns ``"move_afk"`` (move to the AFK channel), ``"disconnect"``
    (no AFK channel configured), or ``None`` (leave them alone).
    """
    if threshold_minutes <= 0:
        return None
    if not idle or not alone:
        return None
    if idle_seconds < threshold_minutes * 60:
        return None
    if afk_channel_id is not None:
        return "move_afk"
    return "disconnect"
