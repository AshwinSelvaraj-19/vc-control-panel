"""``/help`` slash command — lists all available commands."""

from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands


class HelpCog(commands.Cog):
    """Registers the ``/help`` command."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="help", description="Show available commands.")
    async def help(self, interaction: discord.Interaction) -> None:
        """Display a clean help panel with all available commands."""
        bot_name = self.bot.user.display_name if self.bot.user else "Heaven"

        embed = discord.Embed(
            title="🎤 Heaven Voice Commands",
            description="Slash commands — just type `/` and pick one.",
            color=discord.Color.blue(),
        )

        embed.add_field(
            name="🎤 Create & control",
            value=(
                "`/create vc <name>` — Create your own temporary VC.\n"
                "`/vc panel` — Open the interactive control panel.\n"
                "`/vcpanel` — Same panel, top-level command.\n"
                "`/vc lock` / `/vc unlock` — Lock / unlock the current VC.\n"
                "`/vc hide` / `/vc unhide` — Hide / show the current VC.\n"
                "`/vc rename <name>` — Rename the current VC.\n"
                "`/vc limit <n>` — Set the member limit (0 = unlimited).\n"
                "`/vc bitrate <kbps>` — Set the bitrate (8–384).\n"
                "`/vc kick <member>` — Disconnect a member.\n"
                "`/vc allow <member>` / `/vc deny <member>` — Allow / block a member.\n"
                "`/vc muteall` / `/vc unmuteall` — Mute / unmute everyone.\n"
                "`/vc movall <target>` — Move everyone to another VC."
            ),
            inline=False,
        )

        embed.add_field(
            name="👑 Ownership",
            value=(
                "`/vc transfer <member>` — Give your temp VC to someone inside it.\n"
                "`/vc claim` — Claim a temp VC whose owner has left."
            ),
            inline=False,
        )

        embed.add_field(
            name="🚪 Knock & channel extras (v3)",
            value=(
                "`/vc knock <channel>` — Knock on a locked/full VC; the owner answers by DM.\n"
                "`/vc extend <minutes>` — Extend your temp VC's auto-delete delay (1–60).\n"
                "`/vc welcome [text]` — Set a welcome message for joiners ({user} = name).\n"
                "`/vc invite-link` — 1-use invite to your VC (10 min).\n"
                "`/vc activity` — Who is in your VC and for how long."
            ),
            inline=False,
        )

        embed.add_field(
            name="💾 Presets",
            value=(
                "`/vc preset save <name> <pattern>` — Save the current setup.\n"
                "`/vc preset list` — List saved presets.\n"
                "`/vc preset apply <name>` — Apply a preset (pattern supports {user}).\n"
                "`/vc preset remove <name>` — Delete a preset (admin only)."
            ),
            inline=False,
        )

        embed.add_field(
            name="📊 Voice stats",
            value=(
                "`/vc stats [member]` — Total voice time, sessions, favourite channel.\n"
                "`/vc leaderboard` — Top 10 by voice time this week."
            ),
            inline=False,
        )

        embed.add_field(
            name="⚙️ Admin settings (🔒 Administrator only)",
            value=(
                "`/settings vc category <category>` — Set where temp VCs are created.\n"
                "`/settings vc lobby <voice_channel>` — Set the Join to Create lobby.\n"
                "`/settings vc limit <number>` — Temp VC user limit.\n"
                "`/settings vc bitrate <kbps>` — Temp VC bitrate.\n"
                "`/settings vc autodelete <seconds>` — Empty temp VC lifetime.\n"
                "`/settings vc idle <minutes>` — Idle timeout (0 = off).\n"
                "`/settings vc logchannel <channel>` — VC log channel.\n"
                "`/settings vc maxchannels <number>` — Max temp VCs per user.\n"
                "`/settings vc cooldown <seconds>` — Creation cooldown.\n"
                "`/settings vc lobby-add / lobby-list / lobby-remove` — Extra Join to Create lobbies (v3).\n"
                "`/settings vc show` — View current settings.\n"
                "`/settings reset` — Clear all settings."
            ),
            inline=False,
        )

        embed.add_field(
            name="📌 How it works",
            value=(
                "1. Join the Join to Create voice channel.\n"
                "2. Heaven creates your VC and moves you into it —\n"
                "   or run `/create vc <name>` for a custom name.\n"
                "3. You control that VC only (`/vc panel`).\n"
                "4. When everyone leaves, it is deleted after the configured delay.\n\n"
                "**Example:** `/create vc 🎮・Phoenix Gaming`"
            ),
            inline=False,
        )

        embed.set_footer(text=f"{bot_name} • Heaven VC Control")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(HelpCog(bot))
