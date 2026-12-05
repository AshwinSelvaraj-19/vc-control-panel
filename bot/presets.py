"""VC presets — pure validation and name-pattern logic.

A preset stores a channel name pattern plus a user limit and bitrate so an
owner can re-apply a favourite setup with one command (``/vc preset apply``).

Name patterns may contain ``{user}``, replaced with the member's display
name when the preset is applied. A pattern without a placeholder is used
as-is.
"""

from __future__ import annotations

from bot.constants import (
    MAX_BITRATE,
    MAX_LIMIT,
    MAX_PRESET_NAME_LENGTH,
    MIN_BITRATE,
    MIN_LIMIT,
)
from bot.vc_names import sanitize_channel_name

MAX_PRESETS_PER_GUILD_NOTE = "presets are capped per guild (see constants)"


def validate_preset_name(name: str) -> tuple[bool, str]:
    """Validate a preset name. Returns ``(ok, error)``."""
    cleaned = (name or "").strip()
    if not cleaned:
        return False, "Preset name cannot be empty."
    if len(cleaned) > MAX_PRESET_NAME_LENGTH:
        return False, f"Preset name is too long (max {MAX_PRESET_NAME_LENGTH} characters)."
    return True, ""


def validate_preset(
    pattern: str,
    user_limit: int,
    bitrate_kbps: int,
) -> tuple[bool, str]:
    """Validate a preset's pattern, limit and bitrate. Returns ``(ok, error)``."""
    cleaned = sanitize_channel_name(pattern or "")
    if not cleaned:
        return False, "Preset name pattern cannot be empty."
    if not (MIN_LIMIT <= user_limit <= MAX_LIMIT):
        return False, f"User limit must be between {MIN_LIMIT} and {MAX_LIMIT} (0 = unlimited)."
    if not (MIN_BITRATE <= bitrate_kbps <= MAX_BITRATE):
        return False, f"Bitrate must be between {MIN_BITRATE} and {MAX_BITRATE} kbps."
    return True, ""


def apply_pattern(pattern: str, display_name: str) -> str:
    """Render a preset name pattern for a member.

    ``{user}`` (and ``{name}`` as an alias) are replaced with the member's
    display name. The result is sanitised the same way as any channel name.
    """
    rendered = (pattern or "").replace("{user}", display_name).replace("{name}", display_name)
    return sanitize_channel_name(rendered)
