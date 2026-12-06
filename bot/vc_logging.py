"""Discord embed builders for the VC log channel.

When a guild configures a log channel (``/settings vc logchannel``),
voice events are posted there as embeds: joins, leaves, moves, temp
channel creates/deletes, owner transfers, kicks and claims. Embeds are
built by pure functions so they can be unit-tested without Discord.
"""

from __future__ import annotations

import discord

# event -> (title, colour)
_EVENT_STYLE: dict[str, tuple[str, discord.Colour]] = {
    "VC_JOIN": ("🎙️ Joined voice", discord.Colour.green()),
    "VC_LEAVE": ("👋 Left voice", discord.Colour.light_grey()),
    "VC_MOVE": ("🔀 Moved channels", discord.Colour.blue()),
    "VC_CREATED": ("➕ Temp VC created", discord.Colour.green()),
    "VC_DELETED": ("🗑️ Temp VC deleted", discord.Colour.red()),
    "VC_TRANSFER": ("👑 Ownership transferred", discord.Colour.gold()),
    "VC_KICK": ("🚪 Kicked from VC", discord.Colour.orange()),
    "VC_CLAIM": ("🙋 VC claimed", discord.Colour.purple()),
    "VC_IDLE_MOVE": ("💤 Idle member moved", discord.Colour.blue()),
    "VC_KNOCK": ("🚪 Knock request", discord.Colour.blue()),
    "VC_KNOCK_ALLOWED": ("✅ Knock allowed", discord.Colour.green()),
    "VC_KNOCK_DENIED": ("🚫 Knock denied", discord.Colour.red()),
    "VC_OWNER_AUTO_TRANSFER": ("👑 Ownership auto-transferred", discord.Colour.gold()),
    "VC_EXTEND": ("⏳ Auto-delete extended", discord.Colour.blue()),
}

VC_LOG_EVENTS = tuple(_EVENT_STYLE)


def build_vc_event_embed(
    event: str,
    *,
    user_name: str | None = None,
    user_id: int | None = None,
    channel_name: str | None = None,
    channel_id: int | None = None,
    detail: str = "",
) -> discord.Embed:
    """Build the embed for one VC log event.

    Unknown events fall back to a neutral style instead of raising, so a
    future event type never breaks logging.
    """
    title, colour = _EVENT_STYLE.get(
        event, ("Voice event", discord.Colour.blurple())
    )
    embed = discord.Embed(title=title, colour=colour)
    if user_name is not None:
        value = user_name
        if user_id is not None:
            value = f"{user_name} (<@{user_id}>)"
        embed.add_field(name="Member", value=value, inline=True)
    if channel_name is not None:
        value = channel_name
        if channel_id is not None:
            value = f"{channel_name} (<#{channel_id}>)"
        embed.add_field(name="Channel", value=value, inline=True)
    if detail:
        embed.add_field(name="Details", value=detail, inline=False)
    embed.set_footer(text=f"Heaven VC Log • {event}")
    return embed


async def send_vc_log(
    guild: discord.Guild,
    log_channel_id: int | None,
    embed: discord.Embed,
) -> bool:
    """Send an embed to a guild's VC log channel.

    Returns True when the message was sent. Returns False (and logs
    nothing to Discord) when no log channel is configured, the channel
    cannot be found, or sending fails.
    """
    if not log_channel_id:
        return False
    channel = guild.get_channel(log_channel_id)
    if not isinstance(channel, discord.TextChannel):
        return False
    try:
        await channel.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        return False
    return True
