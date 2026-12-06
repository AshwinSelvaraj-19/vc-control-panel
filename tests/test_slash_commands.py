"""Tests for slash command registration — all cogs, full command list.

Instantiates the real bot and adds the cogs without syncing to Discord
(no network), then walks the command tree.
"""

import pytest

from bot.main import VCBot


def _leaf_commands(commands):
    """Yield every invokable leaf command under a list of commands/groups."""
    for cmd in commands:
        children = getattr(cmd, "commands", None)
        if children:
            yield from _leaf_commands(list(children))
        else:
            yield cmd


def _qualified_name(cmd) -> str:
    parts = []
    node = cmd
    while node is not None:
        parts.append(node.name)
        node = getattr(node, "parent", None)
    return " ".join(reversed(parts))


@pytest.mark.asyncio
async def test_all_cogs_register_expected_commands():
    bot = VCBot()
    from bot.cogs import (
        CreateCommandsCog,
        HelpCog,
        SettingsCog,
        VoiceListenerCog,
        VcCommandsCog,
    )

    listener = VoiceListenerCog(bot)
    await bot.add_cog(SettingsCog(bot))
    await bot.add_cog(listener)
    await bot.add_cog(VcCommandsCog(bot))
    await bot.add_cog(CreateCommandsCog(bot))
    await bot.add_cog(HelpCog(bot))

    try:
        leaves = list(_leaf_commands(bot.tree.get_commands()))
        names = {_qualified_name(c) for c in leaves}
        assert len(leaves) == 45, sorted(names)

        expected = {
            # /vc group
            "vc panel", "vc lock", "vc unlock", "vc hide", "vc unhide",
            "vc muteall", "vc unmuteall", "vc movall", "vc rename",
            "vc name", "vc limit", "vc bitrate", "vc kick", "vc allow",
            "vc deny", "vc transfer", "vc claim", "vc stats",
            "vc leaderboard",
            # /vc group — v3
            "vc knock", "vc extend", "vc welcome", "vc invite-link",
            "vc activity",
            # /vc preset subgroup
            "vc preset save", "vc preset list", "vc preset apply",
            "vc preset remove",
            # /settings vc subgroup + reset
            "settings vc category", "settings vc lobby",
            "settings vc limit", "settings vc bitrate",
            "settings vc autodelete", "settings vc idle",
            "settings vc logchannel", "settings vc maxchannels",
            "settings vc cooldown", "settings vc show",
            # /settings vc — v3 multi-lobby (flat: groups nest 1 level only)
            "settings vc lobby-add", "settings vc lobby-list",
            "settings vc lobby-remove",
            "settings reset",
            # top-level
            "create vc", "help", "vcpanel",
        }
        assert names == expected, names ^ expected
    finally:
        # Stop the idle sweep task started by the listener cog.
        if listener._idle_task is not None:
            listener._idle_task.cancel()
        await bot.close()


@pytest.mark.asyncio
async def test_check_config_reports_missing_token(monkeypatch):
    from bot import main as bot_main

    monkeypatch.setattr(bot_main.config, "DISCORD_TOKEN", "")
    assert await bot_main.main(["--check-config"]) == 1


@pytest.mark.asyncio
async def test_check_config_ok_with_token(monkeypatch):
    from bot import main as bot_main

    monkeypatch.setattr(bot_main.config, "DISCORD_TOKEN", "fake-token")
    assert await bot_main.main(["--check-config"]) == 0
