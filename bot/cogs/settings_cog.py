"""``/settings vc`` slash command group — admin-only VC configuration.

v2 replaces the v1 mention-prefix commands (``@Bot ?settings vc ...``)
with real slash commands. The v1 settings are kept (category, lobby,
limit, bitrate, autodelete) and the v2 settings are added (idle,
logchannel, maxchannels, cooldown), plus ``/settings vc show`` to view
the current configuration.
"""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from bot.constants import (
    MAX_BITRATE,
    MAX_CREATE_COOLDOWN_SECONDS,
    MAX_DELETE_DELAY,
    MAX_IDLE_MINUTES,
    MAX_LIMIT,
    MAX_MAX_CHANNELS_PER_USER,
    MIN_BITRATE,
    MIN_CREATE_COOLDOWN_SECONDS,
    MIN_DELETE_DELAY,
    MIN_IDLE_MINUTES,
    MIN_LIMIT,
    MIN_MAX_CHANNELS_PER_USER,
)
from bot.settings_store import (
    clear_settings,
    get_db_path,
    get_settings,
    update_settings,
)
from bot.utils.permissions import is_admin
from bot.vc_data import add_lobby, list_lobbies, remove_lobby


async def _admin_check(interaction: discord.Interaction) -> bool:
    """Return True if the user is a server admin; send a denial if not."""
    member = interaction.user
    if not isinstance(member, discord.Member):
        await interaction.response.send_message(
            "This command can only be used in a server.", ephemeral=True
        )
        return False
    if not is_admin(member):
        await interaction.response.send_message(
            "You need **Administrator** permissions to use this command.",
            ephemeral=True,
        )
        return False
    return True


async def _reply(interaction: discord.Interaction, content: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=True)
    else:
        await interaction.response.send_message(content, ephemeral=True)


class SettingsCog(commands.Cog):
    """``/settings`` slash command group — server configuration."""

    settings = app_commands.Group(
        name="settings",
        description="Server settings",
    )

    vc = app_commands.Group(
        name="vc",
        description="Configure temporary voice channels",
        parent=settings,
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ------------------------------------------------------------------ #
    # /settings vc lobby-add <channel> <category> [preset]  (v3)
    #
    # NOTE: discord.py allows groups nested at most ONE level deep, so
    # multi-lobby commands live flat under /settings vc (lobby-add /
    # lobby-list / lobby-remove) instead of a nested "lobbies" group.
    # ------------------------------------------------------------------ #

    @vc.command(name="lobby-add", description="Add a Join to Create lobby with its own category and optional preset.")
    @app_commands.describe(
        channel="The lobby voice channel that triggers temp VC creation.",
        category="The category temp VCs from this lobby are created in.",
        preset="Optional preset applied to VCs created from this lobby.",
    )
    async def lobbies_add(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel,
        category: discord.CategoryChannel,
        preset: str | None = None,
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        from bot.vc_data import get_preset

        preset_name = None
        if preset:
            if get_preset(get_db_path(), interaction.guild.id, preset.strip()) is None:
                await _reply(
                    interaction,
                    f"No preset named **{preset.strip()}** in this server. "
                    "See `/vc preset list`.",
                )
                return
            preset_name = preset.strip()
        ok, error = add_lobby(
            get_db_path(),
            interaction.guild.id,
            channel.id,
            category.id,
            preset_name,
        )
        if not ok:
            await _reply(interaction, error)
            return
        detail = f"Lobby **{channel.name}** added → category **{category.name}**"
        if preset_name:
            detail += f" · preset **{preset_name}**"
        detail += "."
        await _reply(interaction, detail)

    # ------------------------------------------------------------------ #
    # /settings vc lobby-list  (v3)
    # ------------------------------------------------------------------ #

    @vc.command(name="lobby-list", description="List all configured Join to Create lobbies.")
    async def lobbies_list(self, interaction: discord.Interaction) -> None:
        if not await _admin_check(interaction):
            return
        guild = interaction.guild
        assert guild is not None
        settings = get_settings(guild.id)
        lines: list[str] = []
        if settings.get("lobby_id"):
            lobby = guild.get_channel(int(settings["lobby_id"]))
            category = guild.get_channel(int(settings["category_id"] or 0))
            lines.append(
                f"**{lobby.name if lobby else 'Deleted lobby'}** → "
                f"{category.name if category else 'no category'} "
                "(default lobby)"
            )
        for lobby_row in list_lobbies(get_db_path(), guild.id):
            lobby = guild.get_channel(int(lobby_row["lobby_id"]))
            category = guild.get_channel(int(lobby_row["category_id"]))
            preset = lobby_row.get("preset_name")
            lines.append(
                f"**{lobby.name if lobby else 'Deleted lobby'}** → "
                f"{category.name if category else 'no category'}"
                + (f" · preset **{preset}**" if preset else "")
            )
        if not lines:
            await _reply(
                interaction,
                "No lobbies configured yet. Set the default with "
                "`/settings vc lobby`, or add extras with "
                "`/settings vc lobby-add`.",
            )
            return
        embed = discord.Embed(
            title="🚪 Join to Create lobbies",
            description="\n".join(lines),
            colour=discord.Colour.blurple(),
        )
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    # ------------------------------------------------------------------ #
    # /settings vc lobby-remove <channel>  (v3)
    # ------------------------------------------------------------------ #

    @vc.command(name="lobby-remove", description="Remove a Join to Create lobby.")
    @app_commands.describe(channel="The lobby channel to remove.")
    async def lobbies_remove(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel,
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        removed = remove_lobby(
            get_db_path(), interaction.guild.id, channel.id
        )
        if not removed:
            await _reply(
                interaction,
                f"**{channel.name}** is not a registered extra lobby. "
                "(The default lobby is set with `/settings vc lobby`.)",
            )
            return
        await _reply(interaction, f"Lobby **{channel.name}** removed.")

    # ------------------------------------------------------------------ #
    # /settings vc category <category>
    # ------------------------------------------------------------------ #

    @vc.command(name="category", description="Set the category temp VCs are created in.")
    @app_commands.describe(category="The category for temp voice channels.")
    async def category(
        self,
        interaction: discord.Interaction,
        category: discord.CategoryChannel,
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"category_id": category.id})
        await _reply(interaction, f"Temp channels will be created in **{category.name}**.")

    # ------------------------------------------------------------------ #
    # /settings vc lobby <voice_channel>
    # ------------------------------------------------------------------ #

    @vc.command(name="lobby", description="Set the lobby channel that triggers temp VC creation.")
    @app_commands.describe(channel="The Join to Create lobby voice channel.")
    async def lobby(
        self,
        interaction: discord.Interaction,
        channel: discord.VoiceChannel,
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"lobby_id": channel.id})
        await _reply(interaction, f"Lobby channel set to **{channel.name}**.")

    # ------------------------------------------------------------------ #
    # /settings vc limit <number>
    # ------------------------------------------------------------------ #

    @vc.command(name="limit", description="Set the user limit for temp VCs (0 = unlimited).")
    @app_commands.describe(limit="Max users per temp VC, 0–99 (0 = unlimited).")
    async def limit(
        self,
        interaction: discord.Interaction,
        limit: app_commands.Range[int, MIN_LIMIT, MAX_LIMIT],
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"user_limit": limit})
        label = "unlimited" if limit == 0 else str(limit)
        await _reply(interaction, f"Temp channel user limit set to **{label}**.")

    # ------------------------------------------------------------------ #
    # /settings vc bitrate <kbps>
    # ------------------------------------------------------------------ #

    @vc.command(name="bitrate", description="Set the bitrate (kbps) for temp VCs.")
    @app_commands.describe(kbps="Bitrate in kbps, 8–384.")
    async def bitrate(
        self,
        interaction: discord.Interaction,
        kbps: app_commands.Range[int, MIN_BITRATE, MAX_BITRATE],
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"bitrate": kbps * 1000})
        await _reply(interaction, f"Temp channel bitrate set to **{kbps} kbps**.")

    # ------------------------------------------------------------------ #
    # /settings vc autodelete <seconds>
    # ------------------------------------------------------------------ #

    @vc.command(name="autodelete", description="Set the autodelete delay (seconds) for temp VCs.")
    @app_commands.describe(seconds="Seconds before an empty temp VC is deleted, 0–3600.")
    async def autodelete(
        self,
        interaction: discord.Interaction,
        seconds: app_commands.Range[int, MIN_DELETE_DELAY, MAX_DELETE_DELAY],
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"autodelete_seconds": seconds})
        await _reply(interaction, f"Autodelete delay set to **{seconds} seconds**.")

    # ------------------------------------------------------------------ #
    # /settings vc idle <minutes>  (v2)
    # ------------------------------------------------------------------ #

    @vc.command(
        name="idle",
        description="Idle timeout in minutes for muted+deafened members alone in a VC (0 = off).",
    )
    @app_commands.describe(minutes="Minutes before an idle member is moved to AFK, 0–1440 (0 = off).")
    async def idle(
        self,
        interaction: discord.Interaction,
        minutes: app_commands.Range[int, MIN_IDLE_MINUTES, MAX_IDLE_MINUTES],
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"idle_minutes": minutes})
        if minutes == 0:
            await _reply(interaction, "Idle handling is now **off**.")
        else:
            await _reply(
                interaction,
                f"Idle timeout set to **{minutes} minute{'s' if minutes != 1 else ''}** — "
                "muted+deafened members alone in a VC will be moved to the AFK channel "
                "(or disconnected when the server has no AFK channel).",
            )

    # ------------------------------------------------------------------ #
    # /settings vc logchannel <channel>  (v2)
    # ------------------------------------------------------------------ #

    @vc.command(name="logchannel", description="Set the text channel for VC join/leave/create/delete logs.")
    @app_commands.describe(channel="The text channel for VC logs.")
    async def logchannel(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"log_channel_id": channel.id})
        await _reply(interaction, f"VC log channel set to {channel.mention}.")

    # ------------------------------------------------------------------ #
    # /settings vc maxchannels <number>  (v2)
    # ------------------------------------------------------------------ #

    @vc.command(name="maxchannels", description="Max temp VCs one user may own at once (1–5).")
    @app_commands.describe(number="Max temp channels per user, 1–5.")
    async def maxchannels(
        self,
        interaction: discord.Interaction,
        number: app_commands.Range[int, MIN_MAX_CHANNELS_PER_USER, MAX_MAX_CHANNELS_PER_USER],
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"max_channels_per_user": number})
        await _reply(interaction, f"Max temp channels per user set to **{number}**.")

    # ------------------------------------------------------------------ #
    # /settings vc cooldown <seconds>  (v2)
    # ------------------------------------------------------------------ #

    @vc.command(name="cooldown", description="Cooldown in seconds between temp VC creations per user.")
    @app_commands.describe(seconds="Cooldown in seconds, 0–3600 (0 = no cooldown).")
    async def cooldown(
        self,
        interaction: discord.Interaction,
        seconds: app_commands.Range[int, MIN_CREATE_COOLDOWN_SECONDS, MAX_CREATE_COOLDOWN_SECONDS],
    ) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        update_settings(interaction.guild.id, {"create_cooldown_seconds": seconds})
        await _reply(interaction, f"Temp VC creation cooldown set to **{seconds} seconds**.")

    # ------------------------------------------------------------------ #
    # /settings vc show  (v2)
    # ------------------------------------------------------------------ #

    @vc.command(name="show", description="Show the current VC settings for this server.")
    async def show(self, interaction: discord.Interaction) -> None:
        if not await _admin_check(interaction):
            return
        guild = interaction.guild
        assert guild is not None
        settings = get_settings(guild.id)

        def _channel_name(channel_id: int | None, kind: str) -> str:
            if not channel_id:
                return "Not set"
            channel = guild.get_channel(int(channel_id))
            return channel.name if channel is not None else f"Deleted {kind} ({channel_id})"

        bitrate_kbps = int(settings.get("bitrate") or 0) // 1000
        limit = int(settings.get("user_limit") or 0)
        embed = discord.Embed(
            title="⚙️ VC settings",
            colour=discord.Colour.blurple(),
        )
        embed.add_field(name="Category", value=_channel_name(settings.get("category_id"), "category"), inline=True)
        embed.add_field(name="Lobby", value=_channel_name(settings.get("lobby_id"), "channel"), inline=True)
        extra_lobbies = list_lobbies(get_db_path(), guild.id)
        embed.add_field(
            name="Extra lobbies",
            value=str(len(extra_lobbies)) if extra_lobbies else "None",
            inline=True,
        )
        embed.add_field(name="Log channel", value=_channel_name(settings.get("log_channel_id"), "channel"), inline=True)
        embed.add_field(name="User limit", value="Unlimited" if limit == 0 else str(limit), inline=True)
        embed.add_field(name="Bitrate", value=f"{bitrate_kbps} kbps", inline=True)
        embed.add_field(name="Autodelete", value=f"{settings.get('autodelete_seconds')}s", inline=True)
        embed.add_field(name="Idle timeout", value="Off" if not settings.get("idle_minutes") else f"{settings.get('idle_minutes')} min", inline=True)
        embed.add_field(name="Max channels / user", value=str(settings.get("max_channels_per_user")), inline=True)
        embed.add_field(name="Create cooldown", value=f"{settings.get('create_cooldown_seconds')}s", inline=True)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    # ------------------------------------------------------------------ #
    # /settings reset
    # ------------------------------------------------------------------ #

    @settings.command(name="reset", description="Clear all VC settings for this server (admin only).")
    async def reset(self, interaction: discord.Interaction) -> None:
        if not await _admin_check(interaction):
            return
        assert interaction.guild is not None
        clear_settings(interaction.guild.id)
        await _reply(interaction, "All VC settings for this server have been cleared.")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SettingsCog(bot))
