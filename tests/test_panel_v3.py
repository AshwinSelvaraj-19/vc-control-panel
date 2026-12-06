"""Tests for v3 panel behaviour: knock flow + live refresh diff (v3)."""

from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot.knock import knock_store
from bot.utils.ownership import register_channel
from bot.utils.vc_control_panel import (
    KnockDecisionView,
    embed_dict_changed,
    refresh_panel_for_channel,
    register_panel_message,
    start_knock_flow,
)


def _fake_guild():
    guild = MagicMock(spec=discord.Guild)
    guild.id = 777
    guild.owner_id = 999
    guild.default_role = MagicMock(spec=discord.Role)
    guild.get_member = MagicMock(return_value=None)
    return guild


def _fake_member(member_id, guild, *, admin=False):
    member = MagicMock(spec=discord.Member)
    member.id = member_id
    member.guild = guild
    member.display_name = f"User{member_id}"
    member.mention = f"<@{member_id}>"
    member.send = AsyncMock()
    perms = MagicMock(spec=discord.Permissions)
    perms.administrator = admin
    perms.manage_channels = True
    perms.move_members = True
    perms.mute_members = True
    member.guild_permissions = perms
    member.voice = MagicMock(spec=discord.VoiceState)
    member.move_to = AsyncMock()
    member.edit = AsyncMock()
    return member


def _fake_channel(channel_id, guild, members, *, locked=False, limit=0):
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = channel_id
    channel.guild = guild
    channel.name = "🎤 Test"
    channel.user_limit = limit
    channel.bitrate = 64000
    channel.members = members
    channel.overwrites_for = MagicMock(
        return_value=discord.PermissionOverwrite(connect=False if locked else None)
    )
    channel.set_permissions = AsyncMock()
    channel.edit = AsyncMock()
    channel.create_invite = AsyncMock()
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


def test_embed_dict_changed_detects_identical_embeds():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    from bot.utils.vc_control_panel import create_control_embed

    embed1 = create_control_embed(channel)
    assert embed_dict_changed(100, embed1) is True
    embed2 = create_control_embed(channel)
    assert embed_dict_changed(100, embed2) is False
    # A visible change (member joined) reports changed again.
    member2 = _fake_member(2, guild)
    channel.members = [owner, member2]
    embed3 = create_control_embed(channel)
    assert embed_dict_changed(100, embed3) is True


@pytest.mark.asyncio
async def test_refresh_panel_skips_unchanged_embed():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    message = MagicMock()
    message.edit = AsyncMock()
    register_panel_message(100, message)

    assert await refresh_panel_for_channel(channel, bot=None) is True
    assert message.edit.await_count == 1
    # Nothing changed — the second refresh sends no edit at all.
    assert await refresh_panel_for_channel(channel, bot=None) is False
    assert message.edit.await_count == 1


@pytest.mark.asyncio
async def test_refresh_panel_edits_when_members_change():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    message = MagicMock()
    message.edit = AsyncMock()
    register_panel_message(100, message)

    assert await refresh_panel_for_channel(channel, bot=None) is True
    member2 = _fake_member(2, guild)
    channel.members = [owner, member2]
    assert await refresh_panel_for_channel(channel, bot=None) is True
    assert message.edit.await_count == 2


@pytest.mark.asyncio
async def test_refresh_panel_missing_message_returns_false():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    register_channel(100, 1, 777)
    assert await refresh_panel_for_channel(channel, bot=None) is False


@pytest.mark.asyncio
async def test_knock_flow_sends_dm_to_owner():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    other = _fake_member(2, guild)
    requester = _fake_member(3, guild)
    guild.get_member = MagicMock(
        side_effect=lambda uid: {1: owner, 2: other, 3: requester}.get(uid)
    )
    channel = _fake_channel(100, guild, [owner, other], locked=True)
    register_channel(100, 1, 777)
    interaction = _fake_interaction(requester, None, guild)
    requester.voice.channel = None

    await start_knock_flow(MagicMock(), interaction, channel)

    assert owner.send.await_count == 1
    assert interaction.response.send_message.await_count == 1
    message = interaction.response.send_message.await_args.args[0]
    assert "Knock sent" in message
    assert len(knock_store.pending_for_channel(100)) == 1


@pytest.mark.asyncio
async def test_knock_flow_rejects_when_channel_open():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    requester = _fake_member(3, guild)
    channel = _fake_channel(100, guild, [owner], locked=False, limit=0)
    register_channel(100, 1, 777)
    interaction = _fake_interaction(requester, None, guild)
    requester.voice.channel = None

    await start_knock_flow(MagicMock(), interaction, channel)

    assert owner.send.await_count == 0
    message = interaction.response.send_message.await_args.args[0]
    assert "just join" in message


@pytest.mark.asyncio
async def test_knock_decision_allow_grants_access():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    requester = _fake_member(3, guild)
    channel = _fake_channel(100, guild, [owner])
    bot = MagicMock()
    bot.get_guild = MagicMock(return_value=guild)
    guild.get_channel = MagicMock(return_value=channel)
    guild.get_member = MagicMock(
        side_effect=lambda uid: {1: owner, 3: requester}.get(uid)
    )
    request = knock_store.create(
        requester_id=3, channel_id=100, owner_id=1, guild_id=777
    )
    view = KnockDecisionView(bot, request.knock_id)
    interaction = _fake_interaction(owner, channel, guild)

    await view.allow.callback(interaction)

    assert request.status == "allowed"
    assert channel.set_permissions.await_count == 1
    assert requester.send.await_count == 1
    assert "Allowed" in interaction.response.edit_message.await_args.kwargs["content"]


@pytest.mark.asyncio
async def test_knock_decision_deny_notifies_requester():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    requester = _fake_member(3, guild)
    channel = _fake_channel(100, guild, [owner])
    bot = MagicMock()
    bot.get_guild = MagicMock(return_value=guild)
    guild.get_channel = MagicMock(return_value=channel)
    guild.get_member = MagicMock(
        side_effect=lambda uid: {1: owner, 3: requester}.get(uid)
    )
    request = knock_store.create(
        requester_id=3, channel_id=100, owner_id=1, guild_id=777
    )
    view = KnockDecisionView(bot, request.knock_id)
    interaction = _fake_interaction(owner, channel, guild)

    await view.deny.callback(interaction)

    assert request.status == "denied"
    assert channel.set_permissions.await_count == 0
    assert requester.send.await_count == 1
    assert "Declined" in interaction.response.edit_message.await_args.kwargs["content"]


@pytest.mark.asyncio
async def test_knock_decision_rejects_non_owner():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    stranger = _fake_member(9, guild)
    channel = _fake_channel(100, guild, [owner])
    bot = MagicMock()
    request = knock_store.create(
        requester_id=3, channel_id=100, owner_id=1, guild_id=777
    )
    view = KnockDecisionView(bot, request.knock_id)
    interaction = _fake_interaction(stranger, channel, guild)

    await view.allow.callback(interaction)

    assert request.status == "pending"
    message = interaction.response.send_message.await_args.args[0]
    assert "Only the channel owner" in message


@pytest.mark.asyncio
async def test_knock_decision_expired_request():
    guild = _fake_guild()
    owner = _fake_member(1, guild)
    channel = _fake_channel(100, guild, [owner])
    bot = MagicMock()
    request = knock_store.create(
        requester_id=3,
        channel_id=100,
        owner_id=1,
        guild_id=777,
        ttl_seconds=0,  # already expired
    )
    view = KnockDecisionView(bot, request.knock_id)
    interaction = _fake_interaction(owner, channel, guild)

    await view.allow.callback(interaction)

    assert request.status == "expired"
    assert "expired" in (
        interaction.response.edit_message.await_args.kwargs["content"]
    ).lower()
