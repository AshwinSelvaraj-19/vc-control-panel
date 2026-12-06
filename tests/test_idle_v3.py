"""Tests for v3 idle additions: longest-present next-owner picking."""

from bot.idle import pick_next_owner


def test_picks_longest_present_member():
    # (user_id, joined_at): 2 joined first, 3 second, owner 1 excluded.
    assert pick_next_owner([(1, 100.0), (2, 90.0), (3, 95.0)], 1) == 2


def test_tie_breaks_by_lowest_user_id():
    assert pick_next_owner([(1, 100.0), (3, 90.0), (2, 90.0)], 1) == 2


def test_none_when_nobody_else_present():
    assert pick_next_owner([(1, 100.0)], 1) is None
    assert pick_next_owner([], 1) is None


def test_owner_excluded_even_if_earliest():
    assert pick_next_owner([(1, 50.0), (2, 90.0)], 1) == 2
