"""Paginated embeds — pure paging math + a Prev/Next view (v3).

Used by ``/vc leaderboard`` and ``/vc preset list`` (10 rows per page).
The paging math is pure and unit-tested; the view only re-renders an
embed through a caller-supplied builder, so no Discord calls happen in
the pure part.
"""

from __future__ import annotations

from typing import Any, Callable

import discord

from bot.constants import PAGE_SIZE


def paginate(
    items: list[Any],
    page: int,
    *,
    per_page: int = PAGE_SIZE,
) -> tuple[list[Any], int, int]:
    """Slice ``items`` for ``page`` (0-based).

    Returns ``(page_items, total_pages, clamped_page)``. ``page`` is
    clamped into range; an empty list yields ``([], 0, 0)``.
    """
    if per_page <= 0:
        raise ValueError("per_page must be positive")
    total_pages = (len(items) + per_page - 1) // per_page if items else 0
    if total_pages == 0:
        return [], 0, 0
    clamped = max(0, min(page, total_pages - 1))
    start = clamped * per_page
    return items[start : start + per_page], total_pages, clamped


def page_footer(page: int, total_pages: int) -> str:
    """Footer label for a paginated embed, e.g. ``"Page 2/5"``."""
    if total_pages <= 1:
        return ""
    return f"Page {page + 1}/{total_pages}"


class PaginatedView(discord.ui.View):
    """Prev/Next buttons that re-render an embed via ``build_embed``.

    ``build_embed(page)`` must return a fresh embed for that page.
    Buttons disable themselves at the ends; the view times out after
    5 minutes, after which the message stays readable but static.
    """

    def __init__(
        self,
        *,
        build_embed: Callable[[int], discord.Embed],
        total_pages: int,
        start_page: int = 0,
    ) -> None:
        super().__init__(timeout=300)
        self._build_embed = build_embed
        self.total_pages = max(1, total_pages)
        self.page = max(0, min(start_page, self.total_pages - 1))
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        """Enable/disable Prev/Next based on the current page."""
        self.prev_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= self.total_pages - 1

    @discord.ui.button(label="◀ Prev", style=discord.ButtonStyle.secondary)
    async def prev_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = max(0, self.page - 1)
        self._sync_buttons()
        await interaction.response.edit_message(
            embed=self._build_embed(self.page), view=self
        )

    @discord.ui.button(label="Next ▶", style=discord.ButtonStyle.secondary)
    async def next_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        self.page = min(self.total_pages - 1, self.page + 1)
        self._sync_buttons()
        await interaction.response.edit_message(
            embed=self._build_embed(self.page), view=self
        )
