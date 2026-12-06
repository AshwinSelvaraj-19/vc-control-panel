"""Tests for v3 create-once optimisation + extend (temp_channels)."""

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

from bot.settings_store import update_settings
from bot.utils import temp_channels
from bot.utils.ownership import get_delete_at, register_channel, clear_delete_task
from bot.utils.temp_channels import create_temp_channel, extend_deletion
from bot.vc_data import save_preset


def _fake_guild():
    guild = MagicMock(spec=discord.Guild)
    guild.id = 777
    guild.default_role = MagicMock(spec=discord.Role)
    me = MagicMock(spec=discord.Member)
    me.id = 0
    me.guild_permissions = MagicMock(
        manage_channels=True,
        move_members=True,
        view_channel=True,
        connect=True,
    )
    guild.me = me
    lobby = MagicMock(spec=discord.VoiceChannel)
    lobby.id = 111
    lobby.name = "Join to Create"
    category = MagicMock(spec=discord.CategoryChannel)
    category.id = 222
    category.name = "Temp VCs"
    guild.get_channel = MagicMock(
        side_effect=lambda cid: {111: lobby, 222: category}.get(cid)
    )
    guild.create_voice_channel = AsyncMock()
    return guild


def _fake_member(guild, member_id=10):
    member = MagicMock(spec=discord.Member)
    member.id = member_id
    member.guild = guild
    member.display_name = "Ash"
    member.mention = f"<@{member_id}>"
    member.move_to = AsyncMock()
    member.send = AsyncMock()
    return member


def _fake_created_channel(channel_id=500):
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = channel_id
    channel.name = "🎤 Ash"
    channel.members = []
    channel.edit = AsyncMock()
    channel.set_permissions = AsyncMock()
    return channel


@pytest.mark.asyncio
async def test_create_temp_channel_calls_create_exactly_once():
    guild = _fake_guild()
    member = _fake_member(guild)
    created = _fake_created_channel()
    guild.create_voice_channel.return_value = created
    update_settings(777, {"lobby_id": 111, "category_id": 222})
    temp_channels.creation_guard.reset()

    channel = await create_temp_channel(guild, member)

    assert channel is created
    # v3: exactly ONE channel-create API call per temp channel.
    assert guild.create_voice_channel.await_count == 1
    # ... and exactly one move (the member into their new channel).
    assert member.move_to.await_count == 1
    # Overwrites were computed once, up front, in the single call.
    kwargs = guild.create_voice_channel.await_args.kwargs
    overwrites = kwargs["overwrites"]
    assert member in overwrites
    assert guild.default_role in overwrites
    assert overwrites[member].manage_channels is True
    # No follow-up channel.edit calls in the creation path.
    assert created.edit.await_count == 0
    assert created.set_permissions.await_count == 0


@pytest.mark.asyncio
async def test_create_temp_channel_applies_lobby_preset():
    from bot.settings_store import get_db_path

    guild = _fake_guild()
    member = _fake_member(guild)
    created = _fake_created_channel()
    guild.create_voice_channel.return_value = created
    update_settings(777, {"lobby_id": 111, "category_id": 222})
    temp_channels.creation_guard.reset()
    save_preset(get_db_path(), 777, "chill", "{user}'s lounge", 3, 96000)

    channel = await create_temp_channel(
        guild, member, preset_name="chill"
    )

    assert channel is created
    kwargs = guild.create_voice_channel.await_args.kwargs
    assert kwargs["user_limit"] == 3
    assert kwargs["bitrate"] == 96000
    # Temp prefix is 🎙 U+1F399 STUDIO MICROPHONE (see constants).
    from bot.constants import TEMP_CHANNEL_PREFIX

    assert kwargs["name"] == f"{TEMP_CHANNEL_PREFIX}Ash's lounge"


@pytest.mark.asyncio
async def test_extend_deletion_reschedules_and_records_deadline():
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = 500
    channel.members = []
    register_channel(500, 1, 777)

    before = time.monotonic()
    assert extend_deletion(channel, 3600) is True
    delete_at = get_delete_at(500)
    assert delete_at is not None
    assert before + 3595 <= delete_at <= before + 3605

    # Clean up the scheduled deletion task.
    task = clear_delete_task(500)
    assert task is not None
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def test_extend_deletion_rejects_non_temp_channel():
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id = 999
    channel.members = []
    assert extend_deletion(channel, 600) is False
