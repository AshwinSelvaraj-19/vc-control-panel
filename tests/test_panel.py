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
    interaction.response.edit_message = AsyncMock()
    interaction.response.is_done = MagicMock(return_value=False)
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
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
    # v3 buttons.
    assert labels["PRESET"] == 3
    assert labels["BITRATE"] == 3
    assert labels["🚪 KNOCK"] == 4


def test_embed_lists_transfer_and_claim():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    embed = create_control_embed(channel)
    fields = {f.name: f.value for f in embed.fields}
    assert "TRANSFER" in fields["🎛️ Controls"]
    assert "CLAIM" in fields["🎛️ Controls"]
    assert "KNOCK" in fields["🎛️ Controls"]
    assert "<@1>" in fields["👑 Owner"]
    assert "v3.0.0" in (embed.footer.text or "")


def test_embed_colour_coded_state():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    # Open channel: green.
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    assert create_control_embed(channel).colour == discord.Colour.green()
    # Locked channel (default-role connect denied): amber.
    channel.overwrites_for = MagicMock(
        return_value=discord.PermissionOverwrite(connect=False)
    )
    assert create_control_embed(channel).colour == discord.Colour.orange()
    # Full channel (limit reached): red.
    channel.overwrites_for = MagicMock(
        return_value=discord.PermissionOverwrite()
    )
    channel.user_limit = 1
    assert create_control_embed(channel).colour == discord.Colour.red()


def test_embed_progress_bar_and_member_durations():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    member2 = _fake_member(2, guild)
    channel = _fake_channel(100, guild, [owner, member2])
    channel.user_limit = 4
    register_channel(100, 1, 777)
    embed = create_control_embed(
        channel,
        now=1000.0,
        session_starts={1: 1000.0 - 750, 2: 1000.0 - 45},
    )
    fields = {f.name: f.value for f in embed.fields}
    assert "██" in embed.description  # progress bar
    assert "2/4" in embed.description
    assert "12m 30s" in fields["👥 Members (2/4)"]
    assert "45s" in fields["👥 Members (2/4)"]


def test_embed_shows_countdown_when_deletion_scheduled():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    # Deterministic clocks: deadline 1000, now 958 → 42s left.
    embed = create_control_embed(
        channel,
        delete_at_mono=1000.0,
        mono_now=958.0,
    )
    fields = {f.name: f.value for f in embed.fields}
    assert "in 42s" in fields["⏳ Auto-delete"]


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

    # v3: claim now asks for confirmation first — owner unchanged yet.
    assert get_ownership(100).owner == 1
    interaction.response.send_message.assert_awaited_once()
    confirm_view = interaction.response.send_message.await_args.kwargs["view"]

    # Drive the confirm button (second, button-click interaction).
    confirm_interaction = _fake_interaction(claimer, channel, guild)
    confirm_interaction.followup = MagicMock()
    confirm_interaction.followup.send = AsyncMock()
    await confirm_view.confirm_button.callback(confirm_interaction)

    assert get_ownership(100).owner == 2
    message = confirm_interaction.followup.send.await_args.args[0]
    assert "now the owner" in message


@pytest.mark.asyncio
async def test_claim_button_cancel_keeps_owner():
    guild = _fake_guild()
    guild.me = _fake_member(0, guild, admin=True)
    claimer = _fake_member(2, guild)
    channel = _fake_channel(100, guild, [claimer])
    register_channel(100, 1, 777)  # owner 1 has left
    interaction = _fake_interaction(claimer, channel, guild)
    view = VCControlPanelView(bot=MagicMock())

    await view.claim.callback(interaction)
    confirm_view = interaction.response.send_message.await_args.kwargs["view"]

    cancel_interaction = _fake_interaction(claimer, channel, guild)
    await confirm_view.cancel_button.callback(cancel_interaction)

    from bot.utils.ownership import get_ownership

    assert get_ownership(100).owner == 1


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
