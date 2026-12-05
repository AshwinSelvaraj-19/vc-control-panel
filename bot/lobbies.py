"""Multi-lobby resolution — pure helpers (v3).

A guild can have one legacy lobby (``lobby_id``/``category_id`` in guild
settings, v1/v2 behaviour) plus up to ``MAX_LOBBIES_PER_GUILD`` extra
lobbies, each with its own category and optional default preset
(``vc_lobbies`` table). When a member joins a voice channel, these
helpers decide whether that channel is a lobby and, if so, which
category/preset the new temp VC should use.

Legacy lobby wins on a direct id clash (it was configured first).
"""

from __future__ import annotations

from typing import Any


def resolve_lobby(
    channel_id: int,
    *,
    legacy_lobby_id: int | None,
    legacy_category_id: int | None,
    lobbies: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve ``channel_id`` to a lobby config, or None when not a lobby.

    Returns ``{"lobby_id", "category_id", "preset_name"}``. The legacy
    lobby has no preset, so ``preset_name`` is None for it.
    """
    if legacy_lobby_id is not None and channel_id == legacy_lobby_id:
        return {
            "lobby_id": legacy_lobby_id,
            "category_id": legacy_category_id,
            "preset_name": None,
        }
    for lobby in lobbies:
        if int(lobby["lobby_id"]) == channel_id:
            return {
                "lobby_id": int(lobby["lobby_id"]),
                "category_id": int(lobby["category_id"]),
                "preset_name": lobby.get("preset_name"),
            }
    return None


def is_lobby_channel(
    channel_id: int,
    *,
    legacy_lobby_id: int | None,
    lobbies: list[dict[str, Any]],
) -> bool:
    """True when ``channel_id`` is any configured lobby (legacy or extra)."""
    if legacy_lobby_id is not None and channel_id == legacy_lobby_id:
        return True
    return any(int(lobby["lobby_id"]) == channel_id for lobby in lobbies)


def render_welcome(text: str, *, member_name: str) -> str:
    """Render a per-channel welcome message for a joining member.

    ``{user}`` (and ``{member}`` as an alias) are replaced with the
    member's display name. Empty/whitespace-only text renders to ``""``.
    """
    rendered = (text or "").replace("{user}", member_name).replace(
        "{member}", member_name
    )
    return rendered.strip()
