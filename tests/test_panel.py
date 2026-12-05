"""Tests for the control panel — Transfer/Claim buttons and embed.

Uses spec'd mocks so ``isinstance`` checks against discord.py classes
pass, with async mocks for the Discord calls.
"""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot.utils.ownership import register_channel
from bot.utils.vc_control_panel import (
    MemberActionView,
    VCControlPanelView,
    create_control_embed,
)


def _fake_guild():
    guild = MagicMock(spec=discord.Guild)
    guild.id = 777
    guild.owner_id = 999
    guild.default_role = MagicMock(spec=discord.Role)
    guild.get_member = MagicMock(return_value=None)
    return guild


def _fake_member(member_id, guild, *, admin=False, manage_channels=True):
    member = MagicMock(spec=discord.Member)
    member.id = member_id
    member.guild = guild
    member.display_name = f"User{member_id}"
    member.mention = f"<@{member_id}>"
    perms = MagicMock(spec=discord.Permissions)
    perms.administrator = admin
    perms.manage_channels = manage_channels
    perms.move_members = True
    perms.mute_members = True
    member.guild_permissions = perms
    member.voice = MagicMock(spec=discord.VoiceState)
    member.move_to = AsyncMock()
    member.edit = AsyncMock()
    return member


def _fake_channel(channel_id, guild, members):
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = channel_id
    channel.guild = guild
    channel.name = "🎤 Test"
    channel.user_limit = 5
    channel.members = members
    channel.overwrites_for = MagicMock(
        return_value=discord.PermissionOverwrite()
    )
    channel.set_permissions = AsyncMock()
    channel.edit = AsyncMock()
    channel.permissions_for = MagicMock(
        return_value=MagicMock(
            manage_channels=True, move_members=True, mute_members=True,
            view_channel=True, connect=True,
        )
    )
    return channel


def _fake_interaction(user, channel, guild):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user = user
    interaction.guild = guild
    interaction.response = MagicMock()
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.message = MagicMock()
    interaction.message.edit = AsyncMock()
    user.voice.channel = channel
    return interaction


def test_panel_has_transfer_and_claim_buttons():
    view = VCControlPanelView(bot=MagicMock())
    labels = {item.label: item.row for item in view.children}
    assert labels["TRANSFER"] == 3
    assert labels["CLAIM"] == 3
    assert labels["LOCK"] == 0
    assert labels["RENAME"] == 2


def test_embed_lists_transfer_and_claim():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    embed = create_control_embed(channel)
    fields = {f.name: f.value for f in embed.fields}
    assert "TRANSFER" in fields["CHANNEL OPERATIONS"]
    assert "CLAIM" in fields["CHANNEL OPERATIONS"]
    assert "<@1>" in fields["CHANNEL"]


@pytest.mark.asyncio
async def test_claim_button_success():
    guild = _fake_guild()
    guild.me = _fake_member(0, guild, admin=True)
    claimer = _fake_member(2, guild)
    channel = _fake_channel(100, guild, [claimer])
    register_channel(100, 1, 777)  # owner 1 has left
    interaction = _fake_interaction(claimer, channel, guild)
    view = VCControlPanelView(bot=MagicMock())

    await view.claim.callback(interaction)

    from bot.utils.ownership import get_ownership

    assert get_ownership(100).owner == 2
    interaction.response.send_message.assert_awaited_once()
    message = interaction.response.send_message.await_args.args[0]
    assert "now the owner" in message


@pytest.mark.asyncio
async def test_claim_button_denied_when_owner_present():
    guild = _fake_guild()
    guild.me = _fake_member(0, guild, admin=True)
    owner = _fake_member(1, guild)
    claimer = _fake_member(2, guild)
    channel = _fake_channel(100, guild, [owner, claimer])
    register_channel(100, 1, 777)
    interaction = _fake_interaction(claimer, channel, guild)
    view = VCControlPanelView(bot=MagicMock())

    await view.claim.callback(interaction)

    from bot.utils.ownership import get_ownership

    assert get_ownership(100).owner == 1
    message = interaction.response.send_message.await_args.args[0]
    assert "owner is still here" in message


@pytest.mark.asyncio
async def test_transfer_via_member_action_view():
    guild = _fake_guild()
    guild.me = _fake_member(0, guild, admin=True)
    owner = _fake_member(1, guild)
    new_owner = _fake_member(2, guild)
    channel = _fake_channel(100, guild, [owner, new_owner])
    register_channel(100, 1, 777)
    interaction = _fake_interaction(owner, channel, guild)

    panel = VCControlPanelView(bot=MagicMock())
    action_view = MemberActionView(panel, "transfer")
    action_view.selector._values = [new_owner]

    await action_view._selected(interaction)

    from bot.utils.ownership import get_ownership

    assert get_ownership(100).owner == 2
    message = interaction.response.send_message.await_args.args[0]
    assert "transferred to" in message
