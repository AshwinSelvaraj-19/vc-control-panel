"""Tests for the VC log embed builders (bot.vc_logging)."""

import discord

from bot.vc_logging import VC_LOG_EVENTS, build_vc_event_embed


def test_all_events_have_embeds():
    for event in VC_LOG_EVENTS:
        embed = build_vc_event_embed(event, user_name="Ashwin", user_id=1)
        assert isinstance(embed, discord.Embed)
        assert embed.title


def test_join_embed_fields():
    embed = build_vc_event_embed(
        "VC_JOIN",
        user_name="Ashwin",
        user_id=111,
        channel_name="Lobby",
        channel_id=222,
    )
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Member"] == "Ashwin (<@111>)"
    assert fields["Channel"] == "Lobby (<#222>)"
    assert "VC_JOIN" in (embed.footer.text or "")


def test_embed_without_optional_fields():
    embed = build_vc_event_embed("VC_DELETED", channel_name="🎤 Ashwin")
    fields = {f.name: f.value for f in embed.fields}
    assert "Member" not in fields
    assert fields["Channel"] == "🎤 Ashwin"


def test_embed_detail_field():
    embed = build_vc_event_embed("VC_TRANSFER", detail="Transferred by Mod.")
    fields = {f.name: f.value for f in embed.fields}
    assert fields["Details"] == "Transferred by Mod."


def test_unknown_event_falls_back():
    embed = build_vc_event_embed("SOMETHING_NEW")
    assert embed.title == "Voice event"
