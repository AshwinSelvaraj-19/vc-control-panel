"""``/vc`` slash command group — voice channel controls.

v2 replaces the v1 mention-prefix commands (``@Bot ?vc lock``) with real
slash commands, so the bot finally matches what the README always claimed.
Every v1 subcommand is kept (lock, unlock, hide, unhide, muteall, movall,
rename) and the v2 owner controls are added (name, limit, bitrate, kick,
allow, deny, transfer, claim, presets, stats, leaderboard).

Works on both temporary Heaven VCs and normal server VCs, with the same
permission model as v1: server owner / Administrator / temp-VC owner /
member with the required moderation permission.
"""

from __future__ import annotations

import logging
import time

import discord
from discord import app_commands
from discord.ext import commands

from bot.constants import (
    COMMAND_COOLDOWN,
    LEADERBOARD_SIZE,
    LEADERBOARD_WINDOW_DAYS,
    MAX_BITRATE,
    MAX_EXTEND_MINUTES,
    MAX_LIMIT,
    MAX_WELCOME_LENGTH,
    MIN_BITRATE,
    MIN_EXTEND_MINUTES,
    MIN_LIMIT,
)
from bot.presets import validate_preset, validate_preset_name
from bot.settings_store import get_db_path, get_settings
from bot.stats import aggregate_user_stats, format_duration, weekly_leaderboard
from bot.utils.logging_utils import log_action
from bot.pagination import PaginatedView, paginate
from bot.utils.ownership import (
    can_claim,
    clear_owner_overwrites,
    get_ownership,
    grant_owner_overwrites,
    transfer_channel,
)
from bot.utils.permissions import can_control_voice_channel
from bot.utils.vc_control_panel import (
    VCControlPanelView,
    create_control_embed_for_channel,
    register_panel_message,
    start_knock_flow,
)
from bot.lobbies import render_welcome
from bot.utils.temp_channels import extend_deletion
from bot.vc_data import (
    delete_preset,
    get_channel_welcome,
    get_guild_sessions_since,
    get_open_sessions,
    get_preset,
    get_user_sessions,
    list_presets,
    save_preset,
    set_channel_delete_delay,
    set_channel_welcome,
)
from bot.vc_logging import build_vc_event_embed, send_vc_log
from bot.vc_names import build_channel_name, sanitize_channel_name

logger = logging.getLogger("bot.vc")

# ------------------------------------------------------------------ #
# Track Heaven-managed permission overwrites
# ------------------------------------------------------------------ #
#
# channel_id ->
# {
#     "connect": original_value,
#     "view_channel": original_value,
# }
#
# This allows unlock/unhide to restore the permission that existed
# before Heaven modified it.
#
_heaven_overwrites: dict[int, dict[str, bool | None]] = {}

# user_id -> monotonic timestamp (command cooldowns)
_command_cooldowns: dict[int, float] = {}


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #


def _existing_overwrite(
    channel: discord.VoiceChannel,
    target: discord.Role | discord.Member,
) -> discord.PermissionOverwrite:
    """Return the current overwrite for ``target``."""

    ow = channel.overwrites_for(target)

    if ow is None:
        return discord.PermissionOverwrite()

    return ow


def _check_command_cooldown(user_id: int) -> bool:
    """Check if a user is currently on command cooldown."""
    last = _command_cooldowns.get(user_id)
    if last is None:
        return False
    return (time.monotonic() - last) < COMMAND_COOLDOWN


def _mark_command_cooldown(user_id: int) -> None:
    """Mark a user as having used a command."""
    _command_cooldowns[user_id] = time.monotonic()


def _save_heaven_overwrite(
    channel_id: int,
    perm: str,
    value: bool | None,
) -> None:
    """Save the original permission value."""
    if channel_id not in _heaven_overwrites:
        _heaven_overwrites[channel_id] = {}
    _heaven_overwrites[channel_id][perm] = value


def _get_heaven_overwrite(
    channel_id: int,
    perm: str,
) -> bool | None:
    """Get the original permission value."""
    return _heaven_overwrites.get(channel_id, {}).get(perm)


async def _send_error(
    interaction: discord.Interaction,
    content: str,
) -> None:
    """Send an ephemeral error reply (or followup if already responded)."""
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=True)
    else:
        await interaction.response.send_message(content, ephemeral=True)


async def _send(
    interaction: discord.Interaction,
    content: str,
    *,
    ephemeral: bool = True,
) -> None:
    """Send a reply (or followup if already responded)."""
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(content, ephemeral=ephemeral)


async def _get_voice_channel(
    interaction: discord.Interaction,
) -> discord.VoiceChannel | None:
    """Return the voice channel the user is connected to (or error)."""
    member = interaction.user
    if not isinstance(member, discord.Member):
        await _send_error(interaction, "This command can only be used in a server.")
        return None
    state = member.voice
    if state is None or state.channel is None:
        await _send_error(interaction, "You are not connected to a voice channel.")
        return None
    channel = state.channel
    if not isinstance(channel, discord.VoiceChannel):
        await _send_error(interaction, "You must be in a voice channel to use this command.")
        return None
    return channel


async def _require_control(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel,
    required_permission: str = "manage_channels",
) -> bool:
    """Check the user may control ``channel``; error reply when not."""
    member = interaction.user
    if not isinstance(member, discord.Member):
        await _send_error(interaction, "This command can only be used in a server.")
        return False
    allowed, _level = can_control_voice_channel(member, channel, required_permission)
    if not allowed:
        await _send_error(interaction, "You don't have permission to control this channel.")
        return False
    return True


def _bot_can(channel: discord.VoiceChannel, permission: str) -> bool:
    """Check whether the bot has a channel permission."""
    me = channel.guild.me
    if me is None:
        return False
    return bool(getattr(channel.permissions_for(me), permission, False))


async def _check_bot_permission(
    interaction: discord.Interaction,
    channel: discord.VoiceChannel,
    permission: str,
) -> bool:
    """Check the bot has a channel permission; error reply when not."""
    if not _bot_can(channel, permission):
        perm_name = permission.replace("_", " ").title()
        await _send_error(
            interaction,
            f"I don't have **{perm_name}** permission in this channel.",
        )
        return False
    return True


async def _ensure_bot_access(
    channel: discord.VoiceChannel,
    reason: str,
) -> None:
    """Make sure the bot keeps access to a channel it just locked/hid."""
    me = channel.guild.me
    if me is None:
        return
    bot_overwrite = _existing_overwrite(channel, me)
    bot_overwrite.update(
        view_channel=True,
        connect=True,
        manage_channels=True,
        move_members=True,
    )
    await channel.set_permissions(me, overwrite=bot_overwrite, reason=reason)


# v3: owner-overwrite helpers live in bot.utils.ownership now (the voice
# listener needs them too, and importing them from here would be circular).
async def _grant_owner_overwrites(
    channel: discord.VoiceChannel,
    member: discord.Member,
    reason: str,
) -> None:
    """Give a temp-VC owner full control overwrites on their channel."""
    await grant_owner_overwrites(channel, member, reason)


async def _clear_owner_overwrites(
    channel: discord.VoiceChannel,
    member: discord.Member,
    reason: str,
) -> None:
    """Clear a former owner's explicit control overwrites."""
    await clear_owner_overwrites(channel, member, reason)


async def _log_vc_event(
    guild: discord.Guild,
    event: str,
    **kwargs: object,
) -> None:
    """Post a VC event embed to the guild's log channel (when configured)."""
    settings = get_settings(guild.id)
    await send_vc_log(
        guild,
        settings.get("log_channel_id"),
        build_vc_event_embed(event, **kwargs),  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------ #
# Command group
# ------------------------------------------------------------------ #


class VcCommandsCog(commands.Cog):
    """``/vc`` slash command group."""

    vc = app_commands.Group(
        name="vc",
        description="Control your voice channel",
    )

    preset = app_commands.Group(
        name="preset",
        description="Save and apply VC presets",
        parent=vc,
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ---------------------------------------------------------------- #
    # /vcpanel — open the control panel (top-level alias for /vc panel)
    # ---------------------------------------------------------------- #

    @app_commands.command(
        name="vcpanel",
        description="Open the Heaven VC control panel for your voice channel.",
    )
    async def vcpanel(self, interaction: discord.Interaction) -> None:
        await self._open_panel(interaction)

    async def _open_panel(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        embed = create_control_embed_for_channel(channel, bot=self.bot)
        view = VCControlPanelView(self.bot, channel_id=channel.id)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, view=view)
        else:
            await interaction.response.send_message(embed=embed, view=view)
        # v3: remember the panel message so voice-state changes can
        # live-refresh it (debounced + diffed).
        try:
            message = await interaction.original_response()
            register_panel_message(channel.id, message)
        except (discord.HTTPException, discord.NotFound):
            pass

    # ---------------------------------------------------------------- #
    # /vc panel
    # ---------------------------------------------------------------- #

    @vc.command(name="panel", description="Open the interactive VC control panel.")
    async def panel(self, interaction: discord.Interaction) -> None:
        await self._open_panel(interaction)

    # ---------------------------------------------------------------- #
    # /vc lock
    # ---------------------------------------------------------------- #

    @vc.command(name="lock", description="Lock the voice channel so new members cannot join.")
    async def lock(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            ow = _existing_overwrite(channel, channel.guild.default_role)
            _save_heaven_overwrite(channel.id, "connect", ow.connect)
            ow.connect = False
            await _ensure_bot_access(channel, "Ensure bot permissions for locked channel")
            await channel.set_permissions(
                channel.guild.default_role, overwrite=ow, reason="Voice channel locked"
            )
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        log_action("VC_LOCKED", guild=interaction.guild, user=interaction.user, channel=channel)
        await _send(interaction, "Channel is now **locked**. New members cannot join, but everyone already inside stays.")

    # ---------------------------------------------------------------- #
    # /vc unlock
    # ---------------------------------------------------------------- #

    @vc.command(name="unlock", description="Unlock the voice channel so members can join again.")
    async def unlock(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            ow = _existing_overwrite(channel, channel.guild.default_role)
            original = _get_heaven_overwrite(channel.id, "connect")
            ow.connect = original if original is not None else True
            await channel.set_permissions(
                channel.guild.default_role, overwrite=ow, reason="Voice channel unlocked"
            )
            _save_heaven_overwrite(channel.id, "connect", None)
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        log_action("VC_UNLOCKED", guild=interaction.guild, user=interaction.user, channel=channel)
        await _send(interaction, "Channel is now **unlocked**. Members can join again.")

    # ---------------------------------------------------------------- #
    # /vc hide
    # ---------------------------------------------------------------- #

    @vc.command(name="hide", description="Hide the voice channel so non-members cannot see it.")
    async def hide(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        guild = interaction.guild
        member = interaction.user
        assert guild is not None and isinstance(member, discord.Member)
        try:
            ow = _existing_overwrite(channel, guild.default_role)
            _save_heaven_overwrite(channel.id, "view_channel", ow.view_channel)
            ow.view_channel = False
            await _ensure_bot_access(channel, "Ensure bot permissions for hidden channel")
            await channel.set_permissions(
                guild.default_role, overwrite=ow, reason="Voice channel hidden"
            )
            owner_ow = _existing_overwrite(channel, member)
            owner_ow.view_channel = True
            owner_ow.connect = True
            await channel.set_permissions(
                member, overwrite=owner_ow, reason="Guarantee executor access to hidden channel"
            )
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        log_action("VC_HIDDEN", guild=guild, user=member, channel=channel)
        await _send(interaction, "Voice channel is now hidden.")

    # ---------------------------------------------------------------- #
    # /vc unhide
    # ---------------------------------------------------------------- #

    @vc.command(name="unhide", description="Unhide the voice channel so non-members can see it again.")
    async def unhide(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            ow = _existing_overwrite(channel, channel.guild.default_role)
            original = _get_heaven_overwrite(channel.id, "view_channel")
            ow.view_channel = original if original is not None else True
            await channel.set_permissions(
                channel.guild.default_role, overwrite=ow, reason="Voice channel unhidden"
            )
            _save_heaven_overwrite(channel.id, "view_channel", None)
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        log_action("VC_UNHIDDEN", guild=interaction.guild, user=interaction.user, channel=channel)
        await _send(interaction, "Voice channel is now visible again.")

    # ---------------------------------------------------------------- #
    # /vc muteall / /vc unmuteall
    # ---------------------------------------------------------------- #

    @vc.command(name="muteall", description="Server-mute everyone in the voice channel.")
    async def muteall(self, interaction: discord.Interaction) -> None:
        await self._mute_all(interaction, mute=True)

    @vc.command(name="unmuteall", description="Server-unmute everyone in the voice channel.")
    async def unmuteall(self, interaction: discord.Interaction) -> None:
        await self._mute_all(interaction, mute=False)

    async def _mute_all(self, interaction: discord.Interaction, *, mute: bool) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel, "mute_members"):
            return
        if _check_command_cooldown(interaction.user.id):
            await _send_error(interaction, f"Please wait {COMMAND_COOLDOWN} seconds before using this command again.")
            return
        if not await _check_bot_permission(interaction, channel, "mute_members"):
            return
        guild = interaction.guild
        assert guild is not None
        me = guild.me
        me_id = me.id if me is not None else 0
        changed = 0
        skipped = 0
        for member in channel.members:
            if member.id == me_id:
                continue
            try:
                await member.edit(mute=mute, reason="Voice channel muteall")
                changed += 1
            except (discord.Forbidden, discord.HTTPException):
                skipped += 1
        _mark_command_cooldown(interaction.user.id)
        verb = "Muted" if mute else "Unmuted"
        log_action(
            "VC_MUTEALL",
            guild=guild,
            user=interaction.user,
            channel=channel,
            detail=f"mute={mute} changed={changed} skipped={skipped}",
        )
        msg = f"{verb} {changed} member{'s' if changed != 1 else ''}."
        if skipped:
            msg += f"\nSkipped {skipped} member{'s' if skipped != 1 else ''} due to permissions."
        await _send(interaction, msg)

    # ---------------------------------------------------------------- #
    # /vc movall <target>
    # ---------------------------------------------------------------- #

    @vc.command(name="movall", description="Move all members from the voice channel to another one.")
    @app_commands.describe(target="The voice channel to move everyone to.")
    async def movall(
        self,
        interaction: discord.Interaction,
        target: discord.VoiceChannel,
    ) -> None:
        source = await _get_voice_channel(interaction)
        if source is None:
            return
        if not await _require_control(interaction, source, "move_members"):
            return
        if _check_command_cooldown(interaction.user.id):
            await _send_error(interaction, f"Please wait {COMMAND_COOLDOWN} seconds before using this command again.")
            return
        if target.id == source.id:
            await _send_error(interaction, "The target channel is the same as the current channel.")
            return
        guild = interaction.guild
        assert guild is not None
        me = guild.me
        if me is None:
            await _send_error(interaction, "I am not in this server.")
            return
        if not me.guild_permissions.move_members:
            await _send_error(interaction, "I don't have Move Members permission in this server.")
            return
        target_perms = target.permissions_for(me)
        if not target_perms.view_channel or not target_perms.connect:
            await _send_error(interaction, "I don't have permission to access the target channel.")
            return
        source_perms = source.permissions_for(me)
        if not source_perms.view_channel:
            await _send_error(interaction, "I don't have permission to access the source channel.")
            return
        moved = 0
        skipped = 0
        for member in source.members:
            if member.id == me.id:
                continue
            try:
                await member.move_to(target, reason="Voice channel movall")
                moved += 1
            except (discord.Forbidden, discord.HTTPException):
                skipped += 1
        _mark_command_cooldown(interaction.user.id)
        log_action(
            "VC_MOVALL",
            guild=guild,
            user=interaction.user,
            channel=source,
            detail=f"target_id={target.id} moved={moved} skipped={skipped}",
        )
        msg = f"Moved {moved} member{'s' if moved != 1 else ''} to {target.name}."
        if skipped:
            msg += f"\nSkipped {skipped} member{'s' if skipped != 1 else ''}."
        await _send(interaction, msg)

    # ---------------------------------------------------------------- #
    # /vc rename <name>  /  /vc name <name>
    # ---------------------------------------------------------------- #

    @vc.command(name="rename", description="Rename the voice channel.")
    @app_commands.describe(name="The new channel name.")
    async def rename(self, interaction: discord.Interaction, name: str) -> None:
        await self._rename(interaction, name)

    @vc.command(name="name", description="Rename the voice channel (same as /vc rename).")
    @app_commands.describe(name="The new channel name.")
    async def name(self, interaction: discord.Interaction, name: str) -> None:
        await self._rename(interaction, name)

    async def _rename(self, interaction: discord.Interaction, name: str) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if _check_command_cooldown(interaction.user.id):
            await _send_error(interaction, f"Please wait {COMMAND_COOLDOWN} seconds before using this command again.")
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        ownership = get_ownership(channel.id)
        new_name = build_channel_name(name, is_temp_channel=ownership is not None)
        if not new_name:
            await _send_error(interaction, "The new name cannot be empty.")
            return
        old_name = channel.name
        try:
            await channel.edit(name=new_name, reason="Voice channel renamed")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        _mark_command_cooldown(interaction.user.id)
        log_action(
            "VC_RENAMED",
            guild=interaction.guild,
            user=interaction.user,
            channel=channel,
            detail=f"old_name={old_name!r} new_name={new_name!r}",
        )
        await _send(interaction, f"Channel renamed from **{old_name}** to **{new_name}**.")

    # ---------------------------------------------------------------- #
    # /vc limit <n>  /  /vc bitrate <kbps>
    # ---------------------------------------------------------------- #

    @vc.command(name="limit", description="Set the member limit of your voice channel (0 = unlimited).")
    @app_commands.describe(limit="Member limit, 0–99 (0 = unlimited).")
    async def limit(
        self,
        interaction: discord.Interaction,
        limit: app_commands.Range[int, MIN_LIMIT, MAX_LIMIT],
    ) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            await channel.edit(user_limit=limit, reason="Voice channel limit changed")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        display = "Unlimited" if limit == 0 else str(limit)
        await _send(interaction, f"👥 Voice limit set to **{display}**.")

    @vc.command(name="bitrate", description="Set the bitrate of your voice channel.")
    @app_commands.describe(kbps="Bitrate in kbps, 8–384.")
    async def bitrate(
        self,
        interaction: discord.Interaction,
        kbps: app_commands.Range[int, MIN_BITRATE, MAX_BITRATE],
    ) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            await channel.edit(bitrate=kbps * 1000, reason="Voice channel bitrate changed")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        await _send(interaction, f"🎧 Voice bitrate set to **{kbps} kbps**.")

    # ---------------------------------------------------------------- #
    # /vc kick <member>  /  /vc allow <member>  /  /vc deny <member>
    # ---------------------------------------------------------------- #

    @vc.command(name="kick", description="Disconnect a member from your voice channel.")
    @app_commands.describe(member="The member to kick from the channel.")
    async def kick(self, interaction: discord.Interaction, member: discord.Member) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel, "move_members"):
            return
        if not _bot_can(channel, "move_members"):
            await _send_error(interaction, "I don't have **Move Members** permission.")
            return
        if member not in channel.members:
            await _send_error(interaction, "That member is not in your voice channel.")
            return
        if member.id == interaction.user.id:
            await _send_error(interaction, "You cannot kick yourself.")
            return
        try:
            await member.move_to(None, reason="Kicked from voice channel")
        except discord.Forbidden:
            await _send_error(interaction, "I cannot move that member.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while kicking that member.")
            return
        log_action("VC_KICK", guild=interaction.guild, user=interaction.user, channel=channel, detail=f"kicked_id={member.id}")
        assert interaction.guild is not None
        await _log_vc_event(
            interaction.guild,
            "VC_KICK",
            user_name=str(member),
            user_id=member.id,
            channel_name=channel.name,
            channel_id=channel.id,
            detail=f"Kicked by {interaction.user}.",
        )
        await _send(interaction, f"🎙️ Kicked {member.mention} from **{channel.name}**.")

    @vc.command(name="allow", description="Allow a member to join your (locked) voice channel.")
    @app_commands.describe(member="The member to allow in.")
    async def allow(self, interaction: discord.Interaction, member: discord.Member) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            overwrite = _existing_overwrite(channel, member)
            overwrite.view_channel = True
            overwrite.connect = True
            await channel.set_permissions(member, overwrite=overwrite, reason="Member allowed in VC")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to change member access.")
            return
        await _send(interaction, f"👤 Allowed {member.mention} to access **{channel.name}**.")

    @vc.command(name="deny", description="Block a member from joining your voice channel.")
    @app_commands.describe(member="The member to block from the channel.")
    async def deny(self, interaction: discord.Interaction, member: discord.Member) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        if member.id == interaction.user.id:
            await _send_error(interaction, "You cannot deny yourself.")
            return
        try:
            overwrite = _existing_overwrite(channel, member)
            overwrite.connect = False
            await channel.set_permissions(member, overwrite=overwrite, reason="Member denied from VC")
            if member in channel.members:
                await member.move_to(None, reason="Denied from voice channel")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to change member access.")
            return
        await _send(interaction, f"🚫 Denied {member.mention} access to **{channel.name}**.")

    # ---------------------------------------------------------------- #
    # /vc transfer <member>  /  /vc claim
    # ---------------------------------------------------------------- #

    @vc.command(name="transfer", description="Transfer ownership of your temp VC to another member.")
    @app_commands.describe(member="The member who will own the channel (must be inside it).")
    async def transfer(self, interaction: discord.Interaction, member: discord.Member) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        ownership = get_ownership(channel.id)
        if ownership is None:
            await _send_error(interaction, "Only temporary voice channels can change owners.")
            return
        if member.id == ownership.owner:
            await _send_error(interaction, "That member already owns this channel.")
            return
        if member not in channel.members:
            await _send_error(interaction, "The new owner must be inside the voice channel.")
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        old_owner_id = ownership.owner
        try:
            transfer_channel(channel.id, member.id)
            await _grant_owner_overwrites(channel, member, "Transfer VC ownership")
            old_owner = channel.guild.get_member(old_owner_id)
            if old_owner is not None:
                await _clear_owner_overwrites(channel, old_owner, "Transfer VC ownership")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to change member access.")
            return
        log_action("VC_TRANSFER", guild=interaction.guild, user=interaction.user, channel=channel, detail=f"new_owner_id={member.id}")
        assert interaction.guild is not None
        await _log_vc_event(
            interaction.guild,
            "VC_TRANSFER",
            user_name=str(member),
            user_id=member.id,
            channel_name=channel.name,
            channel_id=channel.id,
            detail=f"Transferred by {interaction.user}.",
        )
        await _send(interaction, f"👑 Ownership of **{channel.name}** transferred to {member.mention}.")

    @vc.command(name="claim", description="Claim a temp VC whose owner has left the channel.")
    async def claim(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        member = interaction.user
        assert isinstance(member, discord.Member)
        member_ids = [m.id for m in channel.members]
        allowed, reason = can_claim(channel.id, member.id, member_ids)
        if not allowed:
            await _send_error(interaction, f"❌ {reason}")
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        try:
            transfer_channel(channel.id, member.id)
            await _grant_owner_overwrites(channel, member, "Claim VC ownership")
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to change member access.")
            return
        log_action("VC_CLAIM", guild=interaction.guild, user=member, channel=channel)
        assert interaction.guild is not None
        await _log_vc_event(
            interaction.guild,
            "VC_CLAIM",
            user_name=str(member),
            user_id=member.id,
            channel_name=channel.name,
            channel_id=channel.id,
            detail="Previous owner had left the channel.",
        )
        await _send(interaction, f"🙋 You are now the owner of **{channel.name}**.")

    # ---------------------------------------------------------------- #
    # /vc knock <channel>  (v3)
    # ---------------------------------------------------------------- #

    @vc.command(name="knock", description="Knock on a locked/full voice channel — the owner gets a DM to answer.")
    @app_commands.describe(channel="The voice channel you want to join.")
    async def knock(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel,
    ) -> None:
        await start_knock_flow(self.bot, interaction, channel)

    # ---------------------------------------------------------------- #
    # /vc extend <minutes>  (v3)
    # ---------------------------------------------------------------- #

    @vc.command(name="extend", description="Extend your temp VC's auto-delete delay (applies when it empties).")
    @app_commands.describe(minutes="Minutes the empty channel lives before auto-delete, 1–60.")
    async def extend(
        self,
        interaction: discord.Interaction,
        minutes: app_commands.Range[int, MIN_EXTEND_MINUTES, MAX_EXTEND_MINUTES],
    ) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if get_ownership(channel.id) is None:
            await _send_error(interaction, "Only temporary voice channels can be extended.")
            return
        delay_seconds = minutes * 60
        set_channel_delete_delay(get_db_path(), channel.id, delay_seconds)
        extend_deletion(channel, delay_seconds)
        log_action(
            "VC_EXTEND",
            guild=interaction.guild,
            user=interaction.user,
            channel=channel,
            detail=f"delete_delay={delay_seconds}s",
        )
        assert interaction.guild is not None
        await _log_vc_event(
            interaction.guild,
            "VC_EXTEND",
            user_name=str(interaction.user),
            user_id=interaction.user.id,
            channel_name=channel.name,
            channel_id=channel.id,
            detail=f"Auto-delete extended to {minutes} min after empty.",
        )
        await _send(
            interaction,
            f"⏳ Auto-delete extended — **{channel.name}** now lives "
            f"**{minutes} minute{'s' if minutes != 1 else ''}** after it empties.",
        )

    # ---------------------------------------------------------------- #
    # /vc welcome [text] [clear]  (v3)
    # ---------------------------------------------------------------- #

    @vc.command(name="welcome", description="Set a welcome message for members joining your temp VC.")
    @app_commands.describe(
        text="Message shown to joiners — {user} is replaced with their name.",
        clear="Remove the welcome message.",
    )
    async def welcome(
        self,
        interaction: discord.Interaction,
        text: str | None = None,
        clear: bool = False,
    ) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        if get_ownership(channel.id) is None:
            await _send_error(interaction, "Only temporary voice channels can have a welcome message.")
            return
        if clear:
            set_channel_welcome(get_db_path(), channel.id, None)
            await _send(interaction, "💬 Welcome message removed.")
            return
        if text is None:
            current = get_channel_welcome(get_db_path(), channel.id)
            if current:
                await _send(interaction, f"💬 Current welcome message:\n> {current}")
            else:
                await _send(
                    interaction,
                    "No welcome message set. Use `/vc welcome <text>` — "
                    "`{user}` is replaced with the joiner's name.",
                )
            return
        if len(text) > MAX_WELCOME_LENGTH:
            await _send_error(
                interaction,
                f"Welcome message is too long (max {MAX_WELCOME_LENGTH} characters).",
            )
            return
        set_channel_welcome(get_db_path(), channel.id, text)
        member = interaction.user
        preview = render_welcome(
            text,
            member_name=member.display_name
            if isinstance(member, discord.Member)
            else "you",
        )
        await _send(interaction, f"💬 Welcome message set — joiners will see:\n> {preview}")

    # ---------------------------------------------------------------- #
    # /vc invite-link  (v3)
    # ---------------------------------------------------------------- #

    @vc.command(name="invite-link", description="Create a 1-use invite (10 min) to your voice channel.")
    async def invite_link(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        try:
            invite = await channel.create_invite(
                max_uses=1,
                max_age=600,
                reason="Heaven VC Control — owner invite link",
            )
        except discord.Forbidden:
            await _send_error(interaction, "I don't have **Create Invite** permission in this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while creating the invite.")
            return
        await _send(
            interaction,
            f"🔗 One-use invite to **{channel.name}** (expires in 10 minutes):\n{invite.url}",
        )

    # ---------------------------------------------------------------- #
    # /vc activity  (v3)
    # ---------------------------------------------------------------- #

    @vc.command(name="activity", description="Show who is in your voice channel and how long each has been there.")
    async def activity(self, interaction: discord.Interaction) -> None:
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        guild = interaction.guild
        assert guild is not None
        import time as _time

        now = _time.time()
        starts: dict[int, float] = {}
        listener = self.bot.get_cog("VoiceListenerCog")
        accumulator = getattr(listener, "sessions", None)
        if accumulator is not None:
            starts = accumulator.active_starts(guild.id)
        else:  # Fallback: open sessions flushed to SQLite.
            for row in get_open_sessions(get_db_path(), guild.id):
                starts[int(row["user_id"])] = float(row["started_at"])
        if not channel.members:
            await _send(interaction, f"**{channel.name}** is empty right now.")
            return
        lines = []
        for member in channel.members:
            started = starts.get(member.id)
            duration = (
                f" — {format_duration(max(0.0, now - started))}"
                if started is not None
                else ""
            )
            lines.append(f"• {member.mention}{duration}")
        embed = discord.Embed(
            title=f"🎙️ Activity — {channel.name}",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    # ---------------------------------------------------------------- #
    # /vc stats [member]  /  /vc leaderboard
    # ---------------------------------------------------------------- #

    @vc.command(name="stats", description="Show voice activity stats for you or another member.")
    @app_commands.describe(member="The member to check (defaults to you).")
    async def stats(
        self,
        interaction: discord.Interaction,
        member: discord.Member | None = None,
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await _send_error(interaction, "This command can only be used in a server.")
            return
        target = member or interaction.user
        assert isinstance(target, discord.Member)
        sessions = get_user_sessions(get_db_path(), guild.id, target.id)
        summary = aggregate_user_stats(sessions)
        favourite = "—"
        if summary["favourite_channel_id"] is not None:
            fav_channel = guild.get_channel(int(summary["favourite_channel_id"]))
            favourite = fav_channel.name if fav_channel is not None else "Deleted channel"
        embed = discord.Embed(
            title=f"🎙️ Voice stats — {target.display_name}",
            colour=discord.Colour.blurple(),
        )
        embed.add_field(name="Total time", value=format_duration(summary["total_seconds"]), inline=True)
        embed.add_field(name="Sessions", value=str(summary["session_count"]), inline=True)
        embed.add_field(name="Favourite channel", value=favourite, inline=True)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @vc.command(name="leaderboard", description="Top members by voice time this week (paginated).")
    async def leaderboard(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            await _send_error(interaction, "This command can only be used in a server.")
            return
        import time as _time

        since = _time.time() - LEADERBOARD_WINDOW_DAYS * 86400
        sessions = get_guild_sessions_since(get_db_path(), guild.id, since)
        ranked = weekly_leaderboard(sessions, limit=LEADERBOARD_SIZE)
        if not ranked:
            await _send(interaction, "No voice activity recorded in the last 7 days yet.")
            return

        def build_embed(page: int) -> discord.Embed:
            # v3: paginated (10 rows per page) instead of one long embed.
            page_items, total_pages, clamped = paginate(ranked, page)
            lines = []
            medals = ["🥇", "🥈", "🥉"]
            for offset, entry in enumerate(page_items):
                index = clamped * 10 + offset
                prefix = medals[index] if index < 3 else f"`{index + 1}.`"
                member = guild.get_member(int(entry["user_id"]))
                name = member.display_name if member is not None else f"<@{entry['user_id']}>"
                lines.append(
                    f"{prefix} **{name}** — {format_duration(entry['total_seconds'])} "
                    f"({entry['session_count']} sessions)"
                )
            embed = discord.Embed(
                title=f"🏆 Voice leaderboard — last {LEADERBOARD_WINDOW_DAYS} days",
                description="\n".join(lines),
                colour=discord.Colour.gold(),
            )
            if total_pages > 1:
                embed.set_footer(text=f"Page {clamped + 1}/{total_pages}")
            return embed

        _items, total_pages, _page = paginate(ranked, 0)
        view = PaginatedView(build_embed=build_embed, total_pages=total_pages)
        if interaction.response.is_done():
            await interaction.followup.send(embed=build_embed(0), view=view, ephemeral=True)
        else:
            await interaction.response.send_message(embed=build_embed(0), view=view, ephemeral=True)

    # ---------------------------------------------------------------- #
    # /vc preset save / list / apply / remove
    # ---------------------------------------------------------------- #

    @preset.command(name="save", description="Save your current VC setup as a preset.")
    @app_commands.describe(
        name="Preset name (max 32 characters).",
        pattern="Channel name pattern — {user} is replaced with your name.",
    )
    async def preset_save(
        self,
        interaction: discord.Interaction,
        name: str,
        pattern: str,
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await _send_error(interaction, "This command can only be used in a server.")
            return
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        ok, error = validate_preset_name(name)
        if not ok:
            await _send_error(interaction, error)
            return
        limit = channel.user_limit
        bitrate_kbps = max(MIN_BITRATE, min(MAX_BITRATE, channel.bitrate // 1000))
        ok, error = validate_preset(pattern, limit, bitrate_kbps)
        if not ok:
            await _send_error(interaction, error)
            return
        cleaned_pattern = sanitize_channel_name(pattern)
        saved, error = save_preset(
            get_db_path(), guild.id, name.strip(), cleaned_pattern, limit, channel.bitrate
        )
        if not saved:
            await _send_error(interaction, error)
            return
        log_action(
            "VC_PRESET",
            guild=guild,
            user=interaction.user,
            channel=channel,
            detail=f"preset_saved={name.strip()!r}",
        )
        await _send(
            interaction,
            f"💾 Preset **{name.strip()}** saved — pattern `{cleaned_pattern}`, "
            f"limit {limit if limit else '∞'}, bitrate {bitrate_kbps} kbps.",
        )

    @preset.command(name="list", description="List this server's saved VC presets (paginated).")
    async def preset_list(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            await _send_error(interaction, "This command can only be used in a server.")
            return
        presets = list_presets(get_db_path(), guild.id)
        if not presets:
            await _send(interaction, "No VC presets saved in this server yet. Use `/vc preset save` to create one.")
            return

        def build_embed(page: int) -> discord.Embed:
            # v3: paginated (10 rows per page) instead of one long embed.
            page_items, total_pages, clamped = paginate(presets, page)
            lines = [
                f"**{p['name']}** — `{p['pattern']}` · limit {p['user_limit'] if p['user_limit'] else '∞'} · {p['bitrate'] // 1000} kbps"
                for p in page_items
            ]
            embed = discord.Embed(
                title="💾 VC presets",
                description="\n".join(lines),
                colour=discord.Colour.blurple(),
            )
            if total_pages > 1:
                embed.set_footer(text=f"Page {clamped + 1}/{total_pages}")
            return embed

        _items, total_pages, _page = paginate(presets, 0)
        view = PaginatedView(build_embed=build_embed, total_pages=total_pages)
        if interaction.response.is_done():
            await interaction.followup.send(embed=build_embed(0), view=view, ephemeral=True)
        else:
            await interaction.response.send_message(embed=build_embed(0), view=view, ephemeral=True)

    @preset.command(name="apply", description="Apply a saved preset to your voice channel.")
    @app_commands.describe(name="The preset to apply.")
    async def preset_apply(self, interaction: discord.Interaction, name: str) -> None:
        guild = interaction.guild
        if guild is None:
            await _send_error(interaction, "This command can only be used in a server.")
            return
        channel = await _get_voice_channel(interaction)
        if channel is None:
            return
        if not await _require_control(interaction, channel):
            return
        preset = get_preset(get_db_path(), guild.id, name.strip())
        if preset is None:
            await _send_error(interaction, f"No preset named **{name}** in this server. See `/vc preset list`.")
            return
        if not await _check_bot_permission(interaction, channel, "manage_channels"):
            return
        member = interaction.user
        assert isinstance(member, discord.Member)
        # v3: shared with the panel PRESET dropdown (one code path).
        from bot.utils.vc_control_panel import apply_preset_to_channel

        try:
            new_name = await apply_preset_to_channel(channel, preset, member)
        except discord.Forbidden:
            await _send_error(interaction, "I don't have permission to manage this channel.")
            return
        except discord.HTTPException:
            await _send_error(interaction, "Something went wrong while updating the channel.")
            return
        log_action(
            "VC_PRESET",
            guild=guild,
            user=member,
            channel=channel,
            detail=f"preset_applied={preset['name']!r}",
        )
        await _send(
            interaction,
            f"✨ Preset **{preset['name']}** applied — channel is now **{new_name}**.",
        )

    @preset.command(name="remove", description="Delete a saved VC preset.")
    @app_commands.describe(name="The preset to delete.")
    async def preset_remove(self, interaction: discord.Interaction, name: str) -> None:
        guild = interaction.guild
        if guild is None:
            await _send_error(interaction, "This command can only be used in a server.")
            return
        member = interaction.user
        if not isinstance(member, discord.Member):
            await _send_error(interaction, "This command can only be used in a server.")
            return
        from bot.utils.permissions import is_admin

        if not is_admin(member):
            await _send_error(interaction, "You need **Administrator** permissions to delete presets.")
            return
        removed = delete_preset(get_db_path(), guild.id, name.strip())
        if not removed:
            await _send_error(interaction, f"No preset named **{name}** in this server.")
            return
        await _send(interaction, f"🗑️ Preset **{name.strip()}** deleted.")

    @preset_apply.autocomplete("name")
    @preset_remove.autocomplete("name")
    async def _preset_name_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        guild = interaction.guild
        if guild is None:
            return []
        presets = list_presets(get_db_path(), guild.id)
        return [
            app_commands.Choice(name=p["name"], value=p["name"])
            for p in presets
            if current.lower() in str(p["name"]).lower()
        ][:25]


# ------------------------------------------------------------------ #
# Setup
# ------------------------------------------------------------------ #


async def setup(bot: commands.Bot) -> None:
    """Register the VC commands cog."""

    await bot.add_cog(VcCommandsCog(bot))
