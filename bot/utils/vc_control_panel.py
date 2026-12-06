"""Interactive Heaven VC control panel.

v3 redesign: colour-coded state embed (green open / amber locked / red
full), live member list with join durations, occupancy progress bar,
auto-delete countdown, preset selector, knock button, and confirm
dialogs for destructive actions (kick / claim). The panel message is
rebuilt on voice-state changes (debounced, diffed — see
:func:`refresh_panel_for_channel`) instead of only when a button is
pressed.
"""

from __future__ import annotations

import time

import discord
from discord.ui import (
    Button,
    ChannelSelect,
    Modal,
    Select,
    TextInput,
    UserSelect,
    View,
)

from bot import __version__ as BOT_VERSION
from bot.expiry import channel_state, countdown_text, progress_bar
from bot.knock import is_knockable, knock_store
from bot.settings_store import get_db_path, get_settings
from bot.stats import format_duration
from bot.utils.logging_utils import log_action
from bot.utils.ownership import (
    can_claim,
    get_ownership,
    transfer_channel,
)
from bot.utils.permissions import can_control_voice_channel
from bot.vc_data import get_channel_welcome, get_preset, list_presets
from bot.vc_logging import build_vc_event_embed, send_vc_log
from bot.vc_names import build_channel_name


MAX_NAME_LENGTH = 100

# Panel messages the bot can live-refresh: channel_id -> message.
_panel_messages: dict[int, discord.Message] = {}
# channel_id -> last embed dict sent (skip the edit when nothing changed).
_last_panel_embed_dicts: dict[int, dict] = {}


# =====================================================================
# Helpers
# =====================================================================


def _get_control_channel(
    interaction: discord.Interaction,
) -> discord.VoiceChannel | None:
    """Return the voice channel the interacting member is currently in."""

    if not isinstance(interaction.user, discord.Member):
        return None

    voice_state = interaction.user.voice

    if voice_state is None:
        return None

    channel = voice_state.channel

    if not isinstance(channel, discord.VoiceChannel):
        return None

    return channel


async def _require_control(
    interaction: discord.Interaction,
    required_permission: str = "manage_channels",
) -> discord.VoiceChannel | None:
    """Validate channel and user authorization."""

    channel = _get_control_channel(interaction)

    if channel is None:
        await interaction.response.send_message(
            "❌ You must be connected to a voice channel.",
            ephemeral=True,
        )
        return None

    if not isinstance(interaction.user, discord.Member):
        return None

    allowed, _ = can_control_voice_channel(
        interaction.user,
        channel,
        required_permission,
    )

    if not allowed:
        await interaction.response.send_message(
            "❌ You don't have permission to control this voice channel.",
            ephemeral=True,
        )
        return None

    me = channel.guild.me

    if me is None:
        await interaction.response.send_message(
            "❌ I am not available in this server.",
            ephemeral=True,
        )
        return None

    return channel


def _bot_can(
    channel: discord.VoiceChannel,
    permission: str,
) -> bool:
    """Check whether the bot has a channel permission."""

    me = channel.guild.me

    if me is None:
        return False

    return bool(
        getattr(
            channel.permissions_for(me),
            permission,
            False,
        )
    )


# =====================================================================
# Rename modal
# =====================================================================


class RenameModal(Modal, title="Rename Voice Channel"):

    name = TextInput(
        label="New channel name",
        placeholder="Enter the new channel name",
        min_length=1,
        max_length=MAX_NAME_LENGTH,
        required=True,
    )

    def __init__(self, view: "VCControlPanelView") -> None:
        super().__init__()
        self.panel = view

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        new_name = str(self.name.value).strip()

        if not new_name:
            await interaction.response.send_message(
                "❌ Channel name cannot be empty.",
                ephemeral=True,
            )
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        ownership = get_ownership(channel.id)

        if ownership is not None:
            new_name = f"︱{new_name}"

        try:
            old_name = channel.name

            await channel.edit(
                name=new_name,
                reason="Heaven VC Control Panel — rename",
            )

            await interaction.response.send_message(
                f"✏️ Renamed **{old_name}** → **{new_name}**.",
                ephemeral=True,
            )

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to rename this channel.",
                ephemeral=True,
            )

        except discord.HTTPException:
            await interaction.response.send_message(
                "❌ Discord rejected the channel rename.",
                ephemeral=True,
            )


# =====================================================================
# Limit modal
# =====================================================================


class LimitModal(Modal, title="Voice Channel Limit"):

    limit = TextInput(
        label="Member limit",
        placeholder="0 = unlimited, maximum 99",
        min_length=1,
        max_length=2,
        required=True,
    )

    def __init__(self, view: "VCControlPanelView") -> None:
        super().__init__()
        self.panel = view

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        try:
            value = int(str(self.limit.value).strip())
        except ValueError:
            await interaction.response.send_message(
                "❌ Enter a valid number between **0 and 99**.",
                ephemeral=True,
            )
            return

        if value < 0 or value > 99:
            await interaction.response.send_message(
                "❌ Limit must be between **0 and 99**.",
                ephemeral=True,
            )
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        try:
            await channel.edit(
                user_limit=value,
                reason="Heaven VC Control Panel — user limit",
            )

            display = "Unlimited" if value == 0 else str(value)

            await interaction.response.send_message(
                f"👥 Voice limit set to **{display}**.",
                ephemeral=True,
            )

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to change the limit.",
                ephemeral=True,
            )


# =====================================================================
# Bitrate modal (v3)
# =====================================================================


class BitrateModal(Modal, title="Voice Channel Bitrate"):

    kbps = TextInput(
        label="Bitrate (kbps)",
        placeholder="8–384",
        min_length=1,
        max_length=3,
        required=True,
    )

    def __init__(self, view: "VCControlPanelView") -> None:
        super().__init__()
        self.panel = view

    async def on_submit(
        self,
        interaction: discord.Interaction,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        try:
            value = int(str(self.kbps.value).strip())
        except ValueError:
            await interaction.response.send_message(
                "❌ Enter a valid number between **8 and 384**.",
                ephemeral=True,
            )
            return

        if value < 8 or value > 384:
            await interaction.response.send_message(
                "❌ Bitrate must be between **8 and 384** kbps.",
                ephemeral=True,
            )
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        try:
            await channel.edit(
                bitrate=value * 1000,
                reason="Heaven VC Control Panel — bitrate",
            )

            await interaction.response.send_message(
                f"🎧 Voice bitrate set to **{value} kbps**.",
                ephemeral=True,
            )

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to change the bitrate.",
                ephemeral=True,
            )


# =====================================================================
# Confirm dialog (v3) — destructive actions ask first
# =====================================================================


class ConfirmView(View):
    """Two-button confirm/cancel dialog.

    ``on_confirm`` is awaited after the user presses Confirm; it must
    reply via ``interaction.followup`` (the response is already used to
    disable the buttons). ``on_cancel`` is optional.
    """

    def __init__(
        self,
        *,
        on_confirm,
        confirm_label: str = "Confirm",
    ) -> None:
        super().__init__(timeout=30)
        self._on_confirm = on_confirm
        self.confirmed = False
        # Rename the confirm button (decorator default label is "Confirm").
        self.confirm_button.label = confirm_label

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm_button(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:
        self.confirmed = True
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        await self._on_confirm(interaction)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(
            content="Cancelled.", view=self
        )
        self.stop()


# =====================================================================
# Preset selector (v3) — apply a saved preset from a dropdown
# =====================================================================


async def apply_preset_to_channel(
    channel: discord.VoiceChannel,
    preset: dict,
    member: discord.Member,
) -> str:
    """Apply a preset dict to ``channel``; returns the new channel name.

    Shared by ``/vc preset apply`` and the panel PRESET dropdown so both
    paths behave identically.
    """
    from bot.presets import apply_pattern

    ownership = get_ownership(channel.id)
    new_name = build_channel_name(
        apply_pattern(str(preset["pattern"]), member.display_name),
        is_temp_channel=ownership is not None,
    )
    await channel.edit(
        name=new_name,
        user_limit=int(preset["user_limit"]),
        bitrate=int(preset["bitrate"]),
        reason=f"Applied VC preset {preset['name']}",
    )
    return new_name


class PresetSelectView(View):
    """Dropdown of the guild's saved presets (v3)."""

    def __init__(
        self,
        panel: "VCControlPanelView",
        presets: list[dict],
    ) -> None:
        super().__init__(timeout=60)
        self.panel = panel
        self.selector = Select(
            placeholder="Choose a preset to apply...",
            options=[
                discord.SelectOption(
                    label=str(p["name"]),
                    description=(
                        f"limit {p['user_limit'] or '∞'} · "
                        f"{int(p['bitrate']) // 1000} kbps"
                    ),
                    value=str(p["name"]),
                )
                for p in presets[:25]
            ],
            min_values=1,
            max_values=1,
        )
        self.selector.callback = self._selected
        self.add_item(self.selector)

    async def _selected(
        self,
        interaction: discord.Interaction,
    ) -> None:
        channel = await _require_control(interaction)
        if channel is None:
            return
        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return
        guild = interaction.guild
        assert guild is not None
        preset = get_preset(get_db_path(), guild.id, self.selector.values[0])
        if preset is None:
            await interaction.response.send_message(
                "❌ That preset no longer exists.", ephemeral=True
            )
            return
        member = interaction.user
        assert isinstance(member, discord.Member)
        try:
            new_name = await apply_preset_to_channel(channel, preset, member)
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to manage this channel.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.response.send_message(
                "❌ Discord rejected the preset.", ephemeral=True
            )
            return
        log_action(
            "VC_PRESET",
            guild=guild,
            user=member,
            channel=channel,
            detail=f"preset_applied={preset['name']!r} via panel",
        )
        await interaction.response.send_message(
            f"✨ Preset **{preset['name']}** applied — channel is now **{new_name}**.",
            ephemeral=True,
        )


# =====================================================================
# Knock decision view (v3) — DM buttons for the channel owner
# =====================================================================


class KnockDecisionView(View):
    """Allow / Deny buttons sent to a temp VC owner by DM (v3)."""

    def __init__(self, bot: discord.Client, knock_id: str) -> None:
        super().__init__(timeout=60)
        self.bot = bot
        self.knock_id = knock_id

    async def _resolve(
        self,
        interaction: discord.Interaction,
        *,
        allowed: bool,
    ) -> None:
        from bot.knock import (
            KNOCK_STATUS_ALLOWED,
            KNOCK_STATUS_DENIED,
            KNOCK_STATUS_EXPIRED,
        )

        request = knock_store.get(self.knock_id)
        if request is None or request.status != "pending":
            await interaction.response.send_message(
                "This knock request is no longer active.", ephemeral=True
            )
            return
        if request.is_expired(now=time.time()):
            knock_store.resolve(self.knock_id, KNOCK_STATUS_EXPIRED)
            await interaction.response.edit_message(
                content="⏰ This knock request expired.", embed=None, view=None
            )
            return
        if interaction.user.id != request.owner_id:
            await interaction.response.send_message(
                "Only the channel owner can answer this knock.", ephemeral=True
            )
            return

        guild = self.bot.get_guild(request.guild_id)
        channel = (
            guild.get_channel(request.channel_id)
            if guild is not None
            else None
        )
        requester = (
            guild.get_member(request.requester_id)
            if guild is not None
            else None
        )
        if allowed:
            knock_store.resolve(self.knock_id, KNOCK_STATUS_ALLOWED)
            granted = False
            if (
                isinstance(channel, discord.VoiceChannel)
                and requester is not None
            ):
                try:
                    overwrite = channel.overwrites_for(requester)
                    overwrite.view_channel = True
                    overwrite.connect = True
                    await channel.set_permissions(
                        requester,
                        overwrite=overwrite,
                        reason="Knock to join — allowed by owner",
                    )
                    granted = True
                except (discord.Forbidden, discord.HTTPException):
                    granted = False
                if granted:
                    try:
                        await requester.send(
                            f"✅ **{interaction.user}** let you into "
                            f"**{channel.name}** — join now, the invite "
                            "is yours."
                        )
                    except (discord.Forbidden, discord.HTTPException):
                        pass
            await interaction.response.edit_message(
                content=(
                    f"✅ Allowed <@{request.requester_id}> into "
                    f"<#{request.channel_id}>."
                    if granted
                    else "⚠️ Allowed, but I could not update the channel "
                    "permissions — check my role."
                ),
                embed=None,
                view=None,
            )
            if guild is not None and isinstance(
                channel, discord.VoiceChannel
            ):
                await send_vc_log(
                    guild,
                    get_settings(guild.id).get("log_channel_id"),
                    build_vc_event_embed(
                        "VC_KNOCK_ALLOWED",
                        user_name=str(requester) if requester else None,
                        user_id=request.requester_id,
                        channel_name=channel.name,
                        channel_id=channel.id,
                        detail=f"Allowed by {interaction.user}.",
                    ),
                )
        else:
            knock_store.resolve(self.knock_id, KNOCK_STATUS_DENIED)
            if requester is not None:
                try:
                    await requester.send(
                        "🚫 The owner declined your knock — you cannot "
                        "join that voice channel right now."
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
            await interaction.response.edit_message(
                content=(
                    f"🚫 Declined the knock from "
                    f"<@{request.requester_id}>."
                ),
                embed=None,
                view=None,
            )
            if guild is not None and isinstance(
                channel, discord.VoiceChannel
            ):
                await send_vc_log(
                    guild,
                    get_settings(guild.id).get("log_channel_id"),
                    build_vc_event_embed(
                        "VC_KNOCK_DENIED",
                        user_name=str(requester) if requester else None,
                        user_id=request.requester_id,
                        channel_name=channel.name,
                        channel_id=channel.id,
                        detail=f"Declined by {interaction.user}.",
                    ),
                )

    @discord.ui.button(label="Allow", style=discord.ButtonStyle.success)
    async def allow(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:
        await self._resolve(interaction, allowed=True)

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger)
    async def deny(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:
        await self._resolve(interaction, allowed=False)

    async def on_timeout(self) -> None:
        knock_store.prune()


async def start_knock_flow(
    bot: discord.Client,
    interaction: discord.Interaction,
    channel: discord.VoiceChannel,
) -> None:
    """Start a knock request for ``channel`` from ``interaction.user`` (v3).

    Shared by ``/vc knock`` and the panel KNOCK button. Sends the owner
    a DM with Allow / Deny buttons; replies ephemerally to the requester.
    """
    requester = interaction.user
    if not isinstance(requester, discord.Member):
        await interaction.response.send_message(
            "This only works in a server.", ephemeral=True
        )
        return
    if requester in channel.members:
        await interaction.response.send_message(
            "You are already in this voice channel.", ephemeral=True
        )
        return
    default_role = channel.guild.default_role
    overwrite = channel.overwrites_for(default_role)
    locked = overwrite.connect is False
    knockable, reason = is_knockable(
        locked=locked,
        user_limit=channel.user_limit,
        member_count=len(channel.members),
    )
    if not knockable:
        await interaction.response.send_message(f"🚪 {reason}", ephemeral=True)
        return
    ownership = get_ownership(channel.id)
    if ownership is None:
        await interaction.response.send_message(
            "🚪 Only temporary voice channels support knocking.",
            ephemeral=True,
        )
        return
    owner = channel.guild.get_member(ownership.owner)
    if owner is None:
        await interaction.response.send_message(
            "🚪 The channel owner is not in this server right now.",
            ephemeral=True,
        )
        return
    if knock_store.already_knocked(requester.id, channel.id):
        await interaction.response.send_message(
            "🚪 You already knocked — please wait for the owner to answer.",
            ephemeral=True,
        )
        return
    request = knock_store.create(
        requester_id=requester.id,
        channel_id=channel.id,
        owner_id=owner.id,
        guild_id=channel.guild.id,
    )
    embed = discord.Embed(
        title="🚪 Someone knocked on your voice channel",
        description=(
            f"**{requester}** wants to join **{channel.name}**.\n"
            f"They have **{request.ttl_seconds} seconds** before this "
            "request expires."
        ),
        colour=discord.Colour.blue(),
    )
    try:
        await owner.send(embed=embed, view=KnockDecisionView(bot, request.knock_id))
    except (discord.Forbidden, discord.HTTPException):
        await interaction.response.send_message(
            "🚪 I could not DM the owner (their DMs are closed) — "
            "ask them in chat instead.",
            ephemeral=True,
        )
        return
    await send_vc_log(
        channel.guild,
        get_settings(channel.guild.id).get("log_channel_id"),
        build_vc_event_embed(
            "VC_KNOCK",
            user_name=str(requester),
            user_id=requester.id,
            channel_name=channel.name,
            channel_id=channel.id,
            detail=f"Knock sent to {owner}.",
        ),
    )
    await interaction.response.send_message(
        f"🚪 Knock sent to **{owner.display_name}** — they have "
        f"{request.ttl_seconds} seconds to let you in.",
        ephemeral=True,
    )


# =====================================================================
# Member selector
# =====================================================================


class MemberActionView(View):

    def __init__(
        self,
        panel: "VCControlPanelView",
        action: str,
    ) -> None:
        super().__init__(timeout=60)

        self.panel = panel
        self.action = action

        self.selector = UserSelect(
            placeholder="Select a member...",
            min_values=1,
            max_values=1,
        )

        self.selector.callback = self._selected
        self.add_item(self.selector)

    async def _selected(
        self,
        interaction: discord.Interaction,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        member = self.selector.values[0]

        if not isinstance(member, discord.Member):
            await interaction.response.send_message(
                "❌ Invalid member.",
                ephemeral=True,
            )
            return

        if self.action == "allow":

            try:
                overwrite = channel.overwrites_for(member)
                overwrite.view_channel = True
                overwrite.connect = True

                await channel.set_permissions(
                    member,
                    overwrite=overwrite,
                    reason="Heaven VC Control Panel — allow member",
                )

                await interaction.response.send_message(
                    f"👤 Allowed {member.mention} to access **{channel.name}**.",
                    ephemeral=True,
                )

            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ I don't have permission to change member access.",
                    ephemeral=True,
                )

            return

        if self.action == "reject":

            try:
                overwrite = channel.overwrites_for(member)
                overwrite.connect = False

                await channel.set_permissions(
                    member,
                    overwrite=overwrite,
                    reason="Heaven VC Control Panel — reject member",
                )

                await interaction.response.send_message(
                    f"🚫 Rejected {member.mention} from **{channel.name}**.",
                    ephemeral=True,
                )

            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ I don't have permission to change member access.",
                    ephemeral=True,
                )

            return

        if self.action == "transfer":
            # Only a tracked temp channel can change owners.
            ownership = get_ownership(channel.id)

            if ownership is None:
                await interaction.response.send_message(
                    "❌ Only temporary voice channels can change owners.",
                    ephemeral=True,
                )
                return

            if member.id == ownership.owner:
                await interaction.response.send_message(
                    "❌ That member already owns this channel.",
                    ephemeral=True,
                )
                return

            if member not in channel.members:
                await interaction.response.send_message(
                    "❌ The new owner must be inside the voice channel.",
                    ephemeral=True,
                )
                return

            old_owner_id = ownership.owner

            try:
                transfer_channel(channel.id, member.id)

                # Grant the new owner full control overwrites.
                new_overwrite = channel.overwrites_for(member)
                new_overwrite.view_channel = True
                new_overwrite.connect = True
                new_overwrite.manage_channels = True
                new_overwrite.move_members = True
                new_overwrite.mute_members = True
                new_overwrite.deafen_members = True
                await channel.set_permissions(
                    member,
                    overwrite=new_overwrite,
                    reason="Heaven VC Control Panel — transfer ownership",
                )

                # Clear the old owner's explicit control overwrites.
                old_owner = channel.guild.get_member(old_owner_id)
                if old_owner is not None:
                    old_overwrite = channel.overwrites_for(old_owner)
                    old_overwrite.manage_channels = None
                    old_overwrite.move_members = None
                    old_overwrite.mute_members = None
                    old_overwrite.deafen_members = None
                    await channel.set_permissions(
                        old_owner,
                        overwrite=old_overwrite,
                        reason="Heaven VC Control Panel — transfer ownership",
                    )

            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ I don't have permission to change member access.",
                    ephemeral=True,
                )
                return

            log_action(
                "VC_TRANSFER",
                guild=channel.guild,
                user=interaction.user,
                channel=channel,
                detail=f"new_owner_id={member.id}",
            )
            settings = get_settings(channel.guild.id)
            await send_vc_log(
                channel.guild,
                settings.get("log_channel_id"),
                build_vc_event_embed(
                    "VC_TRANSFER",
                    user_name=str(member),
                    user_id=member.id,
                    channel_name=channel.name,
                    channel_id=channel.id,
                    detail=f"Transferred by {interaction.user}.",
                ),
            )

            await interaction.response.send_message(
                f"👑 Ownership of **{channel.name}** transferred to {member.mention}.",
                ephemeral=True,
            )

            return

        if self.action == "kick":
            # v3: destructive action — ask for confirmation first.
            if not _bot_can(channel, "move_members"):
                await interaction.response.send_message(
                    "❌ I don't have **Move Members** permission.",
                    ephemeral=True,
                )
                return

            if member not in channel.members:
                await interaction.response.send_message(
                    "❌ That member is not in your voice channel.",
                    ephemeral=True,
                )
                return

            async def _do_kick(confirm_interaction: discord.Interaction) -> None:
                try:
                    await member.move_to(
                        None,
                        reason="Heaven VC Control Panel — kick",
                    )
                    await confirm_interaction.followup.send(
                        f"🎙️ Kicked {member.mention} from **{channel.name}**.",
                        ephemeral=True,
                    )
                except discord.Forbidden:
                    await confirm_interaction.followup.send(
                        "❌ I cannot move that member.", ephemeral=True
                    )

            await interaction.response.send_message(
                f"⚠️ Kick {member.mention} from **{channel.name}**?",
                view=ConfirmView(
                    on_confirm=_do_kick, confirm_label="Kick"
                ),
                ephemeral=True,
            )

            return

        if self.action == "pull":

            if not _bot_can(channel, "move_members"):
                await interaction.response.send_message(
                    "❌ I don't have **Move Members** permission.",
                    ephemeral=True,
                )
                return

            if member.voice is None:
                await interaction.response.send_message(
                    "❌ That member is not connected to voice.",
                    ephemeral=True,
                )
                return

            try:
                await member.move_to(
                    channel,
                    reason="Heaven VC Control Panel — pull",
                )

                await interaction.response.send_message(
                    f"⬇️ Pulled {member.mention} into **{channel.name}**.",
                    ephemeral=True,
                )

            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ I cannot move that member.",
                    ephemeral=True,
                )

            return

        if self.action == "mute":

            if not _bot_can(channel, "mute_members"):
                await interaction.response.send_message(
                    "❌ I don't have **Mute Members** permission.",
                    ephemeral=True,
                )
                return

            if member not in channel.members:
                await interaction.response.send_message(
                    "❌ That member is not in your voice channel.",
                    ephemeral=True,
                )
                return

            try:
                # Toggle the Discord server-mute state.
                new_mute_state = not member.voice.mute

                await member.edit(
                    mute=new_mute_state,
                    reason="Heaven VC Control Panel — mute toggle",
                )

                status = "muted" if new_mute_state else "unmuted"

                await interaction.response.send_message(
                    f"🔇 {member.mention} has been **{status}**.",
                    ephemeral=True,
                )

            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ I cannot mute/unmute that member. Check my role hierarchy and **Mute Members** permission.",
                    ephemeral=True,
                )

            except discord.HTTPException:
                await interaction.response.send_message(
                    "❌ Discord rejected the mute operation.",
                    ephemeral=True,
                )


# =====================================================================
# Target channel selector
# =====================================================================


class MoveChannelView(View):

    def __init__(
        self,
        panel: "VCControlPanelView",
    ) -> None:
        super().__init__(timeout=60)

        self.panel = panel

        self.selector = ChannelSelect(
            placeholder="Select destination voice channel...",
            channel_types=[discord.ChannelType.voice],
            min_values=1,
            max_values=1,
        )

        self.selector.callback = self._selected

        self.add_item(self.selector)

    async def _selected(
        self,
        interaction: discord.Interaction,
    ) -> None:

        source = await _require_control(
            interaction,
            "move_members",
        )

        if source is None:
            return

        target = self.selector.values[0]

        if not isinstance(target, discord.VoiceChannel):
            await interaction.response.send_message(
                "❌ Invalid target channel.",
                ephemeral=True,
            )
            return

        if target.id == source.id:
            await interaction.response.send_message(
                "❌ The target is already your current channel.",
                ephemeral=True,
            )
            return

        me = source.guild.me

        if me is None:
            await interaction.response.send_message(
                "❌ I am not available in this server.",
                ephemeral=True,
            )
            return

        if not me.guild_permissions.move_members:
            await interaction.response.send_message(
                "❌ I don't have **Move Members** permission.",
                ephemeral=True,
            )
            return

        moved = 0
        skipped = 0

        for member in list(source.members):

            if member.id == me.id:
                continue

            try:
                await member.move_to(
                    target,
                    reason="Heaven VC Control Panel — move all",
                )
                moved += 1

            except (discord.Forbidden, discord.HTTPException):
                skipped += 1

        message = (
            f"🔀 Moved **{moved}** member"
            f"{'' if moved == 1 else 's'} to {target.mention}."
        )

        if skipped:
            message += (
                f"\n⚠️ Skipped **{skipped}** member"
                f"{'' if skipped == 1 else 's'}."
            )

        await interaction.response.send_message(
            message,
            ephemeral=True,
        )


# =====================================================================
# Main control panel
# =====================================================================


class VCControlPanelView(View):
    """Interactive Heaven VC management panel."""

    def __init__(
        self,
        bot: discord.Client,
        *,
        channel_id: int | None = None,
    ) -> None:
        super().__init__(timeout=900)
        self.bot = bot
        # The channel this panel controls (v3: needed for the KNOCK
        # button, which outsiders press while *not* in the channel).
        self.channel_id = channel_id

    async def _refresh(
        self,
        interaction: discord.Interaction,
    ) -> None:
        """Refresh the panel message (live embed, diffed — v3)."""

        try:
            channel = _get_control_channel(interaction)

            if channel is None:
                return

            embed = create_control_embed_for_channel(channel, bot=self.bot)

            await interaction.message.edit(
                embed=embed,
                view=self,
            )

        except Exception:
            pass

    # -----------------------------------------------------------------
    # Lock
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="LOCK",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def lock(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        try:
            overwrite = channel.overwrites_for(
                channel.guild.default_role
            )

            overwrite.connect = False

            await channel.set_permissions(
                channel.guild.default_role,
                overwrite=overwrite,
                reason="Heaven VC Control Panel — lock",
            )

            await interaction.response.send_message(
                "🔒 Channel locked.",
                ephemeral=True,
            )

            await self._refresh(interaction)

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I cannot lock this channel.",
                ephemeral=True,
            )

    # -----------------------------------------------------------------
    # Unlock
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="UNLOCK",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def unlock(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        try:
            overwrite = channel.overwrites_for(
                channel.guild.default_role
            )

            overwrite.connect = None

            await channel.set_permissions(
                channel.guild.default_role,
                overwrite=overwrite,
                reason="Heaven VC Control Panel — unlock",
            )

            await interaction.response.send_message(
                "🔓 Channel unlocked.",
                ephemeral=True,
            )

            await self._refresh(interaction)

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I cannot unlock this channel.",
                ephemeral=True,
            )

    # -----------------------------------------------------------------
    # Hide
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="HIDE",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def hide(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        try:
            overwrite = channel.overwrites_for(
                channel.guild.default_role
            )

            overwrite.view_channel = False

            await channel.set_permissions(
                channel.guild.default_role,
                overwrite=overwrite,
                reason="Heaven VC Control Panel — hide",
            )

            owner = interaction.user

            if isinstance(owner, discord.Member):
                owner_overwrite = channel.overwrites_for(owner)
                owner_overwrite.view_channel = True
                owner_overwrite.connect = True

                await channel.set_permissions(
                    owner,
                    overwrite=owner_overwrite,
                    reason="Heaven VC Control Panel — owner access",
                )

            await interaction.response.send_message(
                "👁️ Channel hidden.",
                ephemeral=True,
            )

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I cannot hide this channel.",
                ephemeral=True,
            )

    # -----------------------------------------------------------------
    # Show
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="SHOW",
        style=discord.ButtonStyle.secondary,
        row=0,
    )
    async def show(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        try:
            overwrite = channel.overwrites_for(
                channel.guild.default_role
            )

            overwrite.view_channel = None

            await channel.set_permissions(
                channel.guild.default_role,
                overwrite=overwrite,
                reason="Heaven VC Control Panel — show",
            )

            await interaction.response.send_message(
                "👁️ Channel visible.",
                ephemeral=True,
            )

        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I cannot show this channel.",
                ephemeral=True,
            )

    # -----------------------------------------------------------------
    # Allow
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="ALLOW",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def allow(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "👤 Select the member you want to allow:",
            view=MemberActionView(self, "allow"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Reject
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="REJECT",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def reject(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "🚫 Select the member you want to reject:",
            view=MemberActionView(self, "reject"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Rename
    # -----------------------------------------------------------------

    @discord.ui.button(
    label="RENAME",
    style=discord.ButtonStyle.secondary,
    row=2,
)
    async def rename(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        await interaction.response.send_modal(
            RenameModal(self)
        )

    # -----------------------------------------------------------------
    # Limit
    # -----------------------------------------------------------------

    @discord.ui.button(
    label="LIMIT",
    style=discord.ButtonStyle.secondary,
    row=2,
)
    async def limit(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        await interaction.response.send_modal(
            LimitModal(self)
        )

    # -----------------------------------------------------------------
    # Kick
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="KICK",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def kick(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "🎙️ Select the member to kick:",
            view=MemberActionView(self, "kick"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Move
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="MOVE",
        style=discord.ButtonStyle.secondary,
        row=1,
    )
    async def move(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "🔀 Select the destination voice channel:",
            view=MoveChannelView(self),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Pull
    # -----------------------------------------------------------------

    @discord.ui.button(
    label="PULL",
    style=discord.ButtonStyle.secondary,
    row=1,
)
    async def pull(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "⬇️ Select the member to pull:",
            view=MemberActionView(self, "pull"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Mute
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="MUTE",
        style=discord.ButtonStyle.secondary,
        row=2,
    )
    async def mute(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "🔇 Select the member to mute/unmute:",
            view=MemberActionView(self, "mute"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Kick all
    # -----------------------------------------------------------------

    @discord.ui.button(
    label="KICK ALL",
    style=discord.ButtonStyle.secondary,
    row=2,
)
    async def kick_all(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(
            interaction,
            "move_members",
        )

        if channel is None:
            return

        if not _bot_can(channel, "move_members"):
            await interaction.response.send_message(
                "❌ I don't have **Move Members** permission.",
                ephemeral=True,
            )
            return

        me = channel.guild.me

        if me is None:
            await interaction.response.send_message(
                "❌ I am not available in this server.",
                ephemeral=True,
            )
            return

        kicked = 0
        skipped = 0

        for member in list(channel.members):

            if member.id == me.id:
                continue

            try:
                await member.move_to(
                    None,
                    reason="Heaven VC Control Panel — kick all",
                )
                kicked += 1

            except (discord.Forbidden, discord.HTTPException):
                skipped += 1

        message = (
            f"👥 Kicked **{kicked}** member"
            f"{'' if kicked == 1 else 's'}."
        )

        if skipped:
            message += (
                f"\n⚠️ Skipped **{skipped}** member"
                f"{'' if skipped == 1 else 's'}."
            )

        await interaction.response.send_message(
            message,
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Mute all
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="MUTE ALL",
        style=discord.ButtonStyle.secondary,
        row=2,
    )
    async def mute_all(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(
            interaction,
            "mute_members",
        )

        if channel is None:
            return

        if not _bot_can(channel, "mute_members"):
            await interaction.response.send_message(
                "❌ I don't have **Mute Members** permission.",
                ephemeral=True,
            )
            return

        me = channel.guild.me

        if me is None:
            await interaction.response.send_message(
                "❌ I am not available in this server.",
                ephemeral=True,
            )
            return

        muted = 0
        skipped = 0

        for member in list(channel.members):

            if member.id == me.id:
                continue

            if member.voice is None or member.voice.mute:
                continue

            try:
                await member.edit(
                    mute=True,
                    reason="Heaven VC Control Panel — mute all",
                )
                muted += 1

            except (discord.Forbidden, discord.HTTPException):
                skipped += 1

        message = (
            f"🔇 Muted **{muted}** member"
            f"{'' if muted == 1 else 's'}."
        )

        if skipped:
            message += (
                f"\n⚠️ Skipped **{skipped}** member"
                f"{'' if skipped == 1 else 's'}."
            )

        await interaction.response.send_message(
            message,
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Transfer (v2)
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="TRANSFER",
        style=discord.ButtonStyle.secondary,
        row=3,
    )
    async def transfer(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        await interaction.response.send_message(
            "👑 Select the member to transfer ownership to:",
            view=MemberActionView(self, "transfer"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Claim (v2, v3: confirm dialog first)
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="CLAIM",
        style=discord.ButtonStyle.secondary,
        row=3,
    )
    async def claim(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        member = interaction.user

        if not isinstance(member, discord.Member):
            return

        member_ids = [m.id for m in channel.members]
        allowed, reason = can_claim(channel.id, member.id, member_ids)

        if not allowed:
            await interaction.response.send_message(
                f"❌ {reason}",
                ephemeral=True,
            )
            return

        if not _bot_can(channel, "manage_channels"):
            await interaction.response.send_message(
                "❌ I don't have **Manage Channels** permission.",
                ephemeral=True,
            )
            return

        async def _do_claim(
            confirm_interaction: discord.Interaction,
        ) -> None:
            try:
                transfer_channel(channel.id, member.id)

                overwrite = channel.overwrites_for(member)
                overwrite.view_channel = True
                overwrite.connect = True
                overwrite.manage_channels = True
                overwrite.move_members = True
                overwrite.mute_members = True
                overwrite.deafen_members = True

                await channel.set_permissions(
                    member,
                    overwrite=overwrite,
                    reason="Heaven VC Control Panel — claim ownership",
                )

            except discord.Forbidden:
                await confirm_interaction.followup.send(
                    "❌ I don't have permission to change member access.",
                    ephemeral=True,
                )
                return

            log_action(
                "VC_CLAIM",
                guild=channel.guild,
                user=member,
                channel=channel,
            )
            settings = get_settings(channel.guild.id)
            await send_vc_log(
                channel.guild,
                settings.get("log_channel_id"),
                build_vc_event_embed(
                    "VC_CLAIM",
                    user_name=str(member),
                    user_id=member.id,
                    channel_name=channel.name,
                    channel_id=channel.id,
                    detail="Previous owner had left the channel.",
                ),
            )

            await confirm_interaction.followup.send(
                f"🙋 You are now the owner of **{channel.name}**.",
                ephemeral=True,
            )

            await self._refresh(confirm_interaction)

        await interaction.response.send_message(
            f"⚠️ Claim ownership of **{channel.name}**? "
            "The current owner has left the channel.",
            view=ConfirmView(on_confirm=_do_claim, confirm_label="Claim"),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Bitrate (v3 — modal, row 3)
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="BITRATE",
        style=discord.ButtonStyle.secondary,
        row=3,
    )
    async def bitrate(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        await interaction.response.send_modal(
            BitrateModal(self)
        )

    # -----------------------------------------------------------------
    # Preset (v3 — dropdown, row 3)
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="PRESET",
        style=discord.ButtonStyle.secondary,
        row=3,
    )
    async def preset(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:

        channel = await _require_control(interaction)

        if channel is None:
            return

        guild = interaction.guild
        assert guild is not None
        presets = list_presets(get_db_path(), guild.id)
        if not presets:
            await interaction.response.send_message(
                "💾 No presets saved in this server yet. "
                "Use `/vc preset save` to create one.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "💾 Choose a preset to apply:",
            view=PresetSelectView(self, presets),
            ephemeral=True,
        )

    # -----------------------------------------------------------------
    # Knock (v3 — outsiders press this, row 4)
    # -----------------------------------------------------------------

    @discord.ui.button(
        label="🚪 KNOCK",
        style=discord.ButtonStyle.primary,
        row=4,
    )
    async def knock(
        self,
        interaction: discord.Interaction,
        button: Button,
    ) -> None:
        """Knock on a locked/full channel — the owner gets a DM to answer.

        Anyone can press this (the panel message is public); members
        already inside the channel get an error instead.
        """
        guild = interaction.guild
        if guild is None or self.channel_id is None:
            await interaction.response.send_message(
                "🚪 Use `/vc knock <channel>` instead.", ephemeral=True
            )
            return
        channel = guild.get_channel(self.channel_id)
        if not isinstance(channel, discord.VoiceChannel):
            await interaction.response.send_message(
                "🚪 That voice channel no longer exists.", ephemeral=True
            )
            return
        await start_knock_flow(self.bot, interaction, channel)


# =====================================================================
# Embed (v3 redesign)
# =====================================================================


def create_control_embed(
    channel: discord.VoiceChannel,
    *,
    now: float | None = None,
    session_starts: dict[int, float] | None = None,
    delete_at_mono: float | None = None,
    mono_now: float | None = None,
    welcome: str | None = None,
    preset_name: str | None = None,
    autodelete_seconds: int | None = None,
) -> discord.Embed:
    """Create the Heaven voice control panel embed (v3 redesign).

    Colour-coded state: 🟢 green = open, 🟠 amber = locked, 🔴 red = full.
    Live fields: owner, members with join durations, occupancy progress
    bar, limit/bitrate/preset, auto-delete countdown (when a deletion is
    scheduled), and the welcome message when set.

    ``now`` is epoch seconds (member durations); ``delete_at_mono`` /
    ``mono_now`` are monotonic-clock values (countdown). All context
    parameters are optional — when omitted the embed falls back to the
    ownership record and static settings text, so old one-argument calls
    keep working.
    """
    epoch_now = time.time() if now is None else now
    monotonic_now = time.monotonic() if mono_now is None else mono_now
    starts = session_starts or {}

    ownership = get_ownership(channel.id)
    owner_text = (
        f"<@{ownership.owner}>"
        if ownership is not None
        else "Server controlled"
    )
    preset = preset_name or (
        ownership.preset_name if ownership is not None else None
    )
    if delete_at_mono is None and ownership is not None:
        delete_at_mono = ownership.delete_at

    default_role = channel.guild.default_role
    overwrite = channel.overwrites_for(default_role)
    locked = overwrite.connect is False
    hidden = overwrite.view_channel is False
    full = channel.user_limit > 0 and len(channel.members) >= channel.user_limit
    label, emoji = channel_state(locked=locked, hidden=hidden, full=full)
    colour = {
        "OPEN": discord.Colour.green(),
        "HIDDEN": discord.Colour.gold(),
        "LOCKED": discord.Colour.orange(),
        "FULL": discord.Colour.red(),
    }[label]

    limit_text = "∞" if channel.user_limit == 0 else str(channel.user_limit)
    bar = progress_bar(len(channel.members), channel.user_limit)

    countdown = countdown_text(delete_at_mono, now=monotonic_now)
    if countdown is not None:
        autodelete_text = f"⏳ Auto-delete {countdown}"
    elif autodelete_seconds is not None:
        autodelete_text = f"🗑️ Auto-delete {autodelete_seconds}s after empty"
    else:
        autodelete_text = "🗑️ Auto-delete when empty"

    embed = discord.Embed(
        title=f"🎙️ {channel.name}",
        description=(
            f"{emoji} **{label}**"
            + (" · 👁️ Hidden" if hidden and label != "HIDDEN" else "")
            + f"  •  {bar}"
        ),
        colour=colour,
    )

    embed.add_field(name="👑 Owner", value=owner_text, inline=True)
    embed.add_field(
        name="🎧 Bitrate",
        value=f"{channel.bitrate // 1000} kbps",
        inline=True,
    )
    embed.add_field(
        name="💾 Preset",
        value=preset or "—",
        inline=True,
    )

    member_lines = []
    shown = list(channel.members)[:10]
    for member in shown:
        started = starts.get(member.id)
        if started is not None:
            duration = format_duration(max(0.0, epoch_now - started))
            member_lines.append(f"• {member.mention} — {duration}")
        else:
            member_lines.append(f"• {member.mention}")
    if len(channel.members) > len(shown):
        member_lines.append(f"…and {len(channel.members) - len(shown)} more")
    embed.add_field(
        name=f"👥 Members ({len(channel.members)}/{limit_text})",
        value="\n".join(member_lines) if member_lines else "Nobody here yet.",
        inline=False,
    )

    embed.add_field(
        name="⏳ Auto-delete",
        value=autodelete_text,
        inline=False,
    )

    if welcome:
        embed.add_field(
            name="💬 Welcome message",
            value=welcome[:200],
            inline=False,
        )

    embed.add_field(
        name="🎛️ Controls",
        value=(
            "`LOCK` `UNLOCK` `HIDE` `SHOW` · "
            "`ALLOW` `REJECT` `KICK` `MOVE` `PULL` `MUTE`\n"
            "`KICK ALL` `MUTE ALL` · "
            "`RENAME` `LIMIT` `BITRATE` `PRESET` `TRANSFER` `CLAIM`\n"
            "`🚪 KNOCK` — outsiders knock; the owner answers by DM"
        ),
        inline=False,
    )

    embed.set_footer(text=f"Heaven VC Control v{BOT_VERSION}")

    return embed


def create_control_embed_for_channel(
    channel: discord.VoiceChannel,
    *,
    bot: discord.Client | None = None,
) -> discord.Embed:
    """Build the panel embed with live context gathered for ``channel``.

    Pulls member join times from the voice listener's session
    accumulator (when ``bot`` is given), the welcome text from local
    storage, and the autodelete delay from guild settings.
    """
    session_starts: dict[int, float] = {}
    if bot is not None:
        listener = bot.get_cog("VoiceListenerCog")
        accumulator = getattr(listener, "sessions", None)
        if accumulator is not None:
            session_starts = accumulator.active_starts(channel.guild.id)
    welcome = None
    try:
        welcome = get_channel_welcome(get_db_path(), channel.id)
    except Exception:
        welcome = None
    autodelete_seconds = None
    try:
        autodelete_seconds = int(
            get_settings(channel.guild.id).get("autodelete_seconds") or 0
        ) or None
    except Exception:
        autodelete_seconds = None
    return create_control_embed(
        channel,
        session_starts=session_starts,
        welcome=welcome,
        autodelete_seconds=autodelete_seconds,
    )


# =====================================================================
# Live panel refresh (v3) — debounced + diffed
# =====================================================================


def register_panel_message(
    channel_id: int, message: discord.Message
) -> None:
    """Remember a panel message so voice-state changes can refresh it."""
    _panel_messages[channel_id] = message


def unregister_panel_message(channel_id: int) -> None:
    """Forget a panel message (deleted, or channel gone)."""
    _panel_messages.pop(channel_id, None)
    _last_panel_embed_dicts.pop(channel_id, None)


def reset_panel_registry() -> None:
    """Clear the panel registry (used by tests to isolate cases)."""
    _panel_messages.clear()
    _last_panel_embed_dicts.clear()


def embed_dict_changed(channel_id: int, embed: discord.Embed) -> bool:
    """True when ``embed`` differs from the last one sent for the channel.

    The embed dict is stored on change, so a second identical embed
    reports no change and the bot skips the Discord edit entirely.
    """
    new = embed.to_dict()
    old = _last_panel_embed_dicts.get(channel_id)
    if old == new:
        return False
    _last_panel_embed_dicts[channel_id] = new
    return True


async def refresh_panel_for_channel(
    channel: discord.VoiceChannel,
    *,
    bot: discord.Client | None = None,
) -> bool:
    """Rebuild a registered panel embed and edit its message if changed.

    Returns True when an edit was sent, False when there is no registered
    panel, nothing visible changed, or the message is gone.
    """
    message = _panel_messages.get(channel.id)
    if message is None:
        return False
    embed = create_control_embed_for_channel(channel, bot=bot)
    if not embed_dict_changed(channel.id, embed):
        return False
    try:
        await message.edit(embed=embed)
    except (discord.NotFound, discord.HTTPException):
        unregister_panel_message(channel.id)
        return False
    return True
