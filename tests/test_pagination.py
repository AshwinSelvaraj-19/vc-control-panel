"""Tests for bot.pagination — paging math + Prev/Next view (v3)."""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot.pagination import PaginatedView, page_footer, paginate


def test_paginate_basic():
    items = list(range(25))
    page, total, clamped = paginate(items, 0)
    assert page == list(range(10))
    assert total == 3
    assert clamped == 0
    page, total, clamped = paginate(items, 2)
    assert page == list(range(20, 25))
    assert clamped == 2


def test_paginate_clamps_out_of_range():
    items = list(range(15))
    _page, total, clamped = paginate(items, 99)
    assert clamped == 1
    assert total == 2
    _page, _total, clamped = paginate(items, -5)
    assert clamped == 0


def test_paginate_empty():
    assert paginate([], 0) == ([], 0, 0)


def test_paginate_custom_page_size():
    page, total, _ = paginate(list(range(7)), 1, per_page=3)
    assert page == [3, 4, 5]
    assert total == 3


def test_paginate_rejects_bad_page_size():
    with pytest.raises(ValueError):
        paginate([1, 2, 3], 0, per_page=0)


def test_page_footer():
    assert page_footer(0, 1) == ""
    assert page_footer(1, 5) == "Page 2/5"


def _fake_interaction():
    interaction = MagicMock(spec=discord.Interaction)
    interaction.response = MagicMock()
    interaction.response.edit_message = AsyncMock()
    return interaction


@pytest.mark.asyncio
async def test_paginated_view_next_and_prev():
    def build_embed(page: int) -> discord.Embed:
        return discord.Embed(title=f"Page {page}")

    view = PaginatedView(build_embed=build_embed, total_pages=3)
    assert view.page == 0
    assert view.prev_button.disabled is True
    assert view.next_button.disabled is False

    interaction = _fake_interaction()
    await view.next_button.callback(interaction)
    assert view.page == 1
    assert view.prev_button.disabled is False
    embed = interaction.response.edit_message.await_args.kwargs["embed"]
    assert embed.title == "Page 1"

    await view.next_button.callback(interaction)
    assert view.page == 2
    assert view.next_button.disabled is True

    # Next at the end stays put.
    await view.next_button.callback(interaction)
    assert view.page == 2

    await view.prev_button.callback(interaction)
    assert view.page == 1
    embed = interaction.response.edit_message.await_args.kwargs["embed"]
    assert embed.title == "Page 1"


@pytest.mark.asyncio
async def test_paginated_view_single_page_has_no_navigation():
    view = PaginatedView(
        build_embed=lambda p: discord.Embed(title="only"),
        total_pages=1,
    )
    assert view.prev_button.disabled is True
    assert view.next_button.disabled is True
