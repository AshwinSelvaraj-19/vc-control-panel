"""``/create`` slash command group — explicit temporary VC creation.

v2 replaces the v1 mention-prefix command (``@Bot ?create vc <name>``)
with ``/create vc <name>``. Creation itself is shared with the lobby
auto-create path through :func:`bot.utils.temp_channels.create_temp_channel`,
so the anti-spam guard (cooldown + max channels) applies to both.
"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from bot.settings_store import get_settings
from bot.utils.logging_utils import log_action
from bot.utils.ownership import get_channel_for_user
from bot.utils.temp_channels import check_temp_creation_allowed, create_temp_channel
from bot.vc_names import sanitize_channel_name


class CreateCommandsCog(commands.Cog):
    """``/create`` slash command group — explicit temporary VC creation."""

    create = app_commands.Group(
        name="create",
        description="Create temporary voice channels",
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @create.command(name="vc", description="Create your own temporary voice channel.")
    @app_commands.describe(name="The name for your temporary voice channel.")
    async def vc(self, interaction: discord.Interaction, name: str) -> None:
        """Create a temporary voice channel with the specified name.

        The user must be connected to the configured Join to Create lobby.
        """
        member = interaction.user
        if not isinstance(member, discord.Member):
            await interaction.response.send_message(
                "This command can only be used in a server.", ephemeral=True
            )
            return

        guild = interaction.guild
        assert guild is not None

        # Check if user is in a voice channel
        if member.voice is None or member.voice.channel is None:
            await interaction.response.send_message(
                "You must be connected to the Join to Create lobby first.",
                ephemeral=True,
            )
            return

        # Check if user is in a configured lobby (legacy or multi-lobby, v3)
        from bot.lobbies import resolve_lobby
        from bot.settings_store import get_db_path
        from bot.vc_data import list_lobbies

        settings = get_settings(guild.id)
        lobby = resolve_lobby(
            member.voice.channel.id,
            legacy_lobby_id=settings.get("lobby_id"),
            legacy_category_id=settings.get("category_id"),
            lobbies=list_lobbies(get_db_path(), guild.id),
        )
        if lobby is None:
            await interaction.response.send_message(
                "You must be connected to a Join to Create lobby first.",
                ephemeral=True,
            )
            return

        # Check if user already owns a temporary VC
        existing_channel_id = get_channel_for_user(member.id)
        if existing_channel_id:
            existing_channel = guild.get_channel(existing_channel_id)
            if existing_channel:
                await interaction.response.send_message(
                    f"You already own an active temporary VC: **{existing_channel.name}**.",
                    ephemeral=True,
                )
                return

        # Validate name
        cleaned = sanitize_channel_name(name)
        if not cleaned:
            await interaction.response.send_message(
                "Please provide a valid VC name.", ephemeral=True
            )
            return

        # Anti-spam guard (cooldown + max channels per user).
        allowed, reason = check_temp_creation_allowed(guild, member)
        if not allowed:
            await interaction.response.send_message(reason, ephemeral=True)
            return

        # v3: create under the lobby's own category, with its preset.
        lobby_category = guild.get_channel(lobby["category_id"])
        channel = await create_temp_channel(
            guild,
            member,
            name=cleaned,
            category=lobby_category
            if isinstance(lobby_category, discord.CategoryChannel)
            else None,
            preset_name=lobby.get("preset_name"),
        )
        if channel is None:
            await interaction.response.send_message(
                "Failed to create the temporary voice channel. "
                "Check that the lobby and category are configured.",
                ephemeral=True,
            )
            return

        log_action(
            "VC_CREATED",
            guild=guild,
            user=member,
            channel=channel,
            detail="explicit creation",
        )
        await interaction.response.send_message(
            f"Created **{channel.name}** and moved you into it.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CreateCommandsCog(bot))
