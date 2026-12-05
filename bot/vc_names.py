"""Channel-name helpers — pure functions, no Discord calls.

Used by the ``/vc rename`` / ``/vc name`` commands, the rename modal, and
the preset system so every path sanitises names the same way.
"""

from __future__ import annotations

import re

from bot.constants import MAX_NAME_LENGTH, TEMP_CHANNEL_PREFIX

# Discord channel names may not contain these characters; control
# characters are stripped entirely.
_FORBIDDEN = re.compile(r"[@#:\n\r\t]")


def sanitize_channel_name(
    raw: str,
    *,
    max_length: int = MAX_NAME_LENGTH,
) -> str:
    """Clean a user-supplied channel name.

    - Strips surrounding whitespace.
    - Collapses runs of whitespace to a single space.
    - Removes ``@``, ``#``, ``:`` and control characters.
    - Truncates to ``max_length`` characters.

    Returns ``""`` when nothing usable remains.
    """
    if not raw:
        return ""
    name = _FORBIDDEN.sub("", raw)
    name = re.sub(r"\s+", " ", name).strip()
    if len(name) > max_length:
        name = name[:max_length].rstrip()
    return name


def apply_temp_prefix(name: str) -> str:
    """Add the temp-channel prefix (``🎤 ``) for Heaven-owned VCs."""
    if name.startswith(TEMP_CHANNEL_PREFIX):
        return name
    return f"{TEMP_CHANNEL_PREFIX}{name}"


def build_channel_name(
    raw: str,
    *,
    is_temp_channel: bool,
    max_length: int = MAX_NAME_LENGTH,
) -> str:
    """Sanitise ``raw`` and add the temp prefix when appropriate.

    Returns ``""`` when the name is empty after sanitising.
    """
    name = sanitize_channel_name(raw, max_length=max_length)
    if not name:
        return ""
    if is_temp_channel:
        prefixed = apply_temp_prefix(name)
        if len(prefixed) > max_length:
            # Re-trim the base name so prefix + name fits.
            room = max_length - len(TEMP_CHANNEL_PREFIX)
            name = sanitize_channel_name(raw, max_length=room)
            prefixed = apply_temp_prefix(name)
        return prefixed
    return name
