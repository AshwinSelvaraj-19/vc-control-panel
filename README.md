# 🎙️ Heaven VC Control

> **Free open-source Discord voice channel control bot — temporary VCs, multi-lobby support, knock-to-join, a live control panel, voice stats, presets, idle handling, and live VC status. Self-hosted, no data collection, no paywall.**

[![GitHub stars](https://img.shields.io/github/stars/AshwinSelvaraj-19/vc-control-panel?style=social)](https://github.com/AshwinSelvaraj-19/vc-control-panel/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/AshwinSelvaraj-19/vc-control-panel?style=social)](https://github.com/AshwinSelvaraj-19/vc-control-panel/network/members)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/AshwinSelvaraj-19/vc-control-panel/blob/main/LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![discord.py](https://img.shields.io/badge/discord.py-2.7-blueviolet.svg)](https://discordpy.readthedocs.io/)
[![Last commit](https://img.shields.io/github/last-commit/AshwinSelvaraj-19/vc-control-panel)](https://github.com/AshwinSelvaraj-19/vc-control-panel/commits/main)

## ⭐ Star this repo

**If this bot helps your server, please star this repo — it helps more people find it.** Starring is free, takes one second, and is the best way to support Heaven VC Control. If you use it, consider sharing it with another server owner too.

## Table of contents

- [Features](#features)
- [Why Heaven VC Control](#why-heaven-vc-control)
- [Architecture](#architecture)
- [Quick start — up and running in 5 minutes](#quick-start--up-and-running-in-5-minutes)
- [Slash commands](#slash-commands)
- [Control panel](#control-panel)
- [Temporary VCs — how they work](#temporary-vcs--how-they-work)
- [Owner controls](#owner-controls)
- [Multi-lobby support](#multi-lobby-support)
- [Knock to join](#knock-to-join)
- [Channel expiry countdown & welcome](#channel-expiry-countdown--welcome)
- [VC presets](#vc-presets)
- [Voice stats & leaderboard](#voice-stats--leaderboard)
- [Idle handling](#idle-handling)
- [Anti-spam](#anti-spam)
- [VC logging](#vc-logging)
- [Live status](#live-status)
- [Performance & optimisation](#performance--optimisation)
- [Per-guild settings](#per-guild-settings)
- [Configuration](#configuration)
- [Deploy](#deploy)
- [Project structure](#project-structure)
- [FAQ](#faq)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License](#license)
- [Support / Contact](#support--contact)

## Features

| Feature | What it does |
| ------- | ------------ |
| **Temporary VCs** | Join the lobby → your own private VC is created and you're moved in; deleted automatically when empty |
| **Slash commands** | 45 real slash commands — no prefix to remember, no mention needed |
| **Control panel** | Colour-coded live panel (green open / amber locked / red full) with member durations, occupancy bar, auto-delete countdown, preset dropdown, knock button, confirm dialogs |
| **Owner controls** | Lock, unlock, hide, rename, limit, bitrate, kick, allow, deny, transfer, claim, extend, welcome, invite-link, activity |
| **Multi-lobby** | Up to 10 extra Join to Create lobbies, each with its own category and default preset |
| **Knock to join** | Outsiders knock on a locked/full VC; the owner answers Allow / Deny by DM (60 s) |
| **VC presets** | Save a channel setup (name pattern, limit, bitrate) and re-apply it in one command or from a dropdown |
| **Voice stats** | Per-user voice time, sessions, favourite channel + paginated weekly leaderboard |
| **Idle handling** | Muted+deafened members alone in a VC are moved to AFK (or disconnected) after a timeout; idle owners auto-transfer to the longest-present member |
| **Optimised** | Settings cached (60 s TTL), debounced + diffed panel refreshes, batched session writes, one-call channel creation — measured in tests (see below) |
| **Anti-spam** | Per-user creation cooldown + max temp VCs per user |
| **VC logging** | Joins, leaves, moves, creates, deletes, transfers, kicks — as embeds in a log channel |
| **Live status** | Public VC status line shows live VC count, members in voice, and the 3 busiest channels |
| **Permanent VC** | Bot stays connected to a permanent voice channel with automatic reconnection |
| **Settings storage** | Supabase when configured, local SQLite fallback when not — zero config needed |
| **Activity rotation** | Bot presence rotates through live server stats |

## Why Heaven VC Control

| | Heaven VC Control | Typical hosted VC bot |
| --- | --- | --- |
| **Price** | Free, forever, self-hosted | Free tier often limited, premium paywalled |
| **Your data** | Stays on your server / your Supabase project | Stored on someone else's servers |
| **Source code** | Open (MIT) — read it, change it, host it | Closed source |
| **Setup** | One token, one lobby, one category — 5 minutes | Account + dashboard + invite flow |
| **Limits** | No artificial caps on servers or channels | Often capped on the free tier |

No fake claims here: hosted bots differ, and this table compares against what
hosted bots commonly do, not any specific product. What is certain is what
this bot does — everything in the feature table above, in your control.

## Architecture

```mermaid
flowchart TB
    U[Discord user] -->|joins lobby| L[VoiceListenerCog]
    U -->|/vc ... /create vc| C[Slash command cogs]
    U -->|buttons & modals| P[VCControlPanelView]
    L --> T[temp_channels.py]
    C --> T
    P --> T
    T --> O[ownership.py\ntemp VC registry]
    T --> S[settings_store.py\n60 s TTL cache]
    S -->|Supabase set| SB[(Supabase\nguild_settings)]
    S -->|Supabase absent| DB[(SQLite\ndata/vc_control.db)]
    L --> ST[vc_data.py\nsessions + presets\n+ lobbies + channel meta]
    C --> ST
    L --> ACC[session_accumulator.py\nbatched session writes]
    ACC --> ST
    L --> DEB[debounce.py\n5 s panel refresh]
    DEB --> P
    U -->|knock| K[knock.py\n60 s Allow/Deny]
    K --> O
    L --> LOG[vc_logging.py\nlog channel embeds]
    L --> VS[voice_status.py\nlive status line]
    T --> LOG
```

## Quick start — up and running in 5 minutes

### 1. Create the bot

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) and create a new application.
2. Under **Bot**, create a bot user and copy the **token**.
3. Enable **Server Members Intent** and **Voice States Intent** under Privileged Gateway Intents.
4. Invite the bot to your server with the `applications.commands` and `bot` scopes plus permissions: `Manage Channels`, `Move Members`, `Mute Members`, `View Channels`, `Connect`.

### 2. Install dependencies

```bash
git clone https://github.com/AshwinSelvaraj-19/vc-control-panel.git
cd vc-control-panel
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Configure

```bash
cp .env.example .env
```

Edit `.env` and set at least:

```env
DISCORD_TOKEN=your_discord_bot_token_here
```

Supabase is **optional** — without it, settings are stored in a local SQLite
file (`data/vc_control.db`) and everything works. With Supabase set, settings
sync to your `guild_settings` table instead (run the migrations in
`supabase/migrations/`).

Check your config without starting the bot:

```bash
python main.py --check-config
```

### 4. Run

```bash
python main.py
```

### 5. Set up your server (admin, in Discord)

```
/settings vc category #Your VC Category
/settings vc lobby #Join to Create
```

Optional:

```
/settings vc limit 5
/settings vc bitrate 96
/settings vc autodelete 60
```

Done. Users join the lobby and get their own VC.

## Slash commands

All commands are real slash commands — type `/` in Discord to see them.
Owner commands work on the VC you are currently in.

### Create & control

| Command | What it does |
| ------- | ------------ |
| `/create vc <name>` | Create your own temp VC (from the lobby) |
| `/vc panel` | Open the interactive control panel |
| `/vcpanel` | Same panel, top-level command |
| `/vc lock` | Lock the VC — nobody new can join |
| `/vc unlock` | Unlock the VC |
| `/vc hide` | Hide the VC from non-members |
| `/vc unhide` | Show the VC again |
| `/vc rename <name>` | Rename the VC |
| `/vc name <name>` | Same as `/vc rename` |
| `/vc limit <n>` | Member limit, 0–99 (0 = unlimited) |
| `/vc bitrate <kbps>` | Bitrate, 8–384 kbps |
| `/vc kick <member>` | Disconnect a member from the VC |
| `/vc allow <member>` | Let a member join a locked VC |
| `/vc deny <member>` | Block a member from the VC |
| `/vc muteall` | Server-mute everyone in the VC |
| `/vc unmuteall` | Server-unmute everyone in the VC |
| `/vc movall <target>` | Move everyone to another VC |

### Ownership

| Command | What it does |
| ------- | ------------ |
| `/vc transfer <member>` | Give your temp VC to someone inside it |
| `/vc claim` | Claim a temp VC whose owner has left |

### Presets

| Command | What it does |
| ------- | ------------ |
| `/vc preset save <name> <pattern>` | Save the current VC setup as a preset |
| `/vc preset list` | List this server's presets (paginated, 10 per page) |
| `/vc preset apply <name>` | Apply a preset to your VC |
| `/vc preset remove <name>` | Delete a preset (admin only) |

### Stats

| Command | What it does |
| ------- | ------------ |
| `/vc stats [member]` | Voice time, sessions, favourite channel |
| `/vc leaderboard` | Top members by voice time this week (paginated, 10 per page) |

### Knock & channel extras (v3)

| Command | What it does |
| ------- | ------------ |
| `/vc knock <channel>` | Knock on a locked/full VC — the owner answers by DM |
| `/vc extend <minutes>` | Extend your temp VC's auto-delete delay (1–60 min) |
| `/vc welcome [text]` | Set (or view) a welcome message for joiners (`{user}` = name) |
| `/vc invite-link` | 1-use invite to your VC (expires in 10 min) |
| `/vc activity` | Who is in your VC and how long each has been there |

### Admin settings

| Command | What it does |
| ------- | ------------ |
| `/settings vc category <category>` | Category temp VCs are created in |
| `/settings vc lobby <channel>` | Join to Create lobby channel |
| `/settings vc limit <n>` | Default user limit for new temp VCs |
| `/settings vc bitrate <kbps>` | Default bitrate for new temp VCs |
| `/settings vc autodelete <seconds>` | How long an empty temp VC lives |
| `/settings vc idle <minutes>` | Idle timeout (0 = off) |
| `/settings vc logchannel <channel>` | Text channel for VC log embeds |
| `/settings vc maxchannels <n>` | Max temp VCs per user (1–5) |
| `/settings vc cooldown <seconds>` | Cooldown between creations per user |
| `/settings vc lobby-add <channel> <category> [preset]` | Add an extra Join to Create lobby (v3) |
| `/settings vc lobby-list` | List all configured lobbies (v3) |
| `/settings vc lobby-remove <channel>` | Remove an extra lobby (v3) |
| `/settings vc show` | View the current settings |
| `/settings reset` | Clear all settings for the server |

### Help

| Command | What it does |
| ------- | ------------ |
| `/help` | Show every command, grouped |

## Control panel

Run `/vc panel` (or `/vcpanel`) while connected to a voice channel. The
panel embed is colour-coded and live:

- 🟢 **Green** — open · 🟠 **Amber** — locked · 🔴 **Red** — full.
- **Members** — who is inside, with how long each has been there, and an
  occupancy progress bar (`██████░░░░ 6/10`).
- **Settings** — limit, bitrate, preset, and the auto-delete countdown
  (`in 42s` while a deletion is scheduled).
- **Welcome message** — shown when the owner set one.

The embed **rebuilds itself on voice-state changes** (debounced to one
refresh per channel per 5 s, and skipped entirely when nothing visible
changed), so the panel stays accurate without spamming the API.

Buttons:

- **Access:** `LOCK` `UNLOCK` `HIDE` `SHOW`
- **Members:** `ALLOW` `REJECT` `KICK` `MOVE` `PULL` `MUTE` `KICK ALL` `MUTE ALL`
- **Channel:** `RENAME` (modal) `LIMIT` (modal) `BITRATE` (modal) `PRESET`
  (dropdown) `TRANSFER` `CLAIM`
- **Knock:** `🚪 KNOCK` — anyone can press it to knock (see below).

Rename, limit, and bitrate open modals instead of free-text commands;
presets are picked from a dropdown; kick and claim ask for confirmation
first. Every panel action also exists as a slash command. Only the temp
VC owner, a server admin, or a member with the matching moderation
permission can use the panel (knock excepted — that is the point).
It times out after 15 minutes.

A standalone panel-only build lives in `panel-only/` — the same designed
panel as a minimal bot with `/vcpanel` and extra Moderation / Voice pages
(VC ban, Clear Chats, deafen, VDrag). See `panel-only/README.md`.

## Temporary VCs — how they work

1. An admin sets a **category** and a **lobby** (`/settings vc category`, `/settings vc lobby`) — or several lobbies, each with its own category and preset (see [Multi-lobby](#multi-lobby-support)).
2. A user joins a lobby. The bot creates a private VC under that lobby's
   category (named `🎙 <display name>` by default, or the lobby preset's
   pattern), gives the user owner overwrites, and moves them in.
   `/create vc <name>` does the same with a custom name.
3. The owner controls the VC with `/vc …` commands or the panel.
4. When the VC is empty for the configured autodelete delay (default 60 s),
   it is deleted automatically — the panel shows a live countdown while a
   deletion is scheduled, and the owner can extend it with `/vc extend`.
   Joining the lobby again reuses the owner's existing VC if it still exists.
5. On startup, the bot deletes empty leftover temp VCs from a previous
   session (orphan cleanup).

## Owner controls

The temp VC owner (or a server admin, or a member with the required
moderation permission) can:

- **Lock / unlock** — stop new joins without kicking anyone out.
- **Hide / unhide** — hide the VC from everyone except members inside.
- **Rename** — names are sanitised (no `@`, `#`, `:`, or control characters)
  and temp VCs keep their `🎤` prefix.
- **Limit / bitrate** — change the member cap and audio quality live.
- **Kick / allow / deny** — disconnect someone, let someone into a locked
  VC, or block someone entirely (deny also disconnects them if inside).
- **Mute all / move all** — server-mute everyone, or move everyone to
  another VC.
- **Transfer** — hand ownership to someone inside the VC. The new owner
  gets full control overwrites; the old owner's control overwrites are
  cleared.
- **Claim** — if the owner leaves the VC, anyone still inside can claim
  ownership. You cannot claim a VC while its owner is still in it.
- **Extend** — `/vc extend <minutes>` pushes the auto-delete delay out
  (1–60 min) for when the channel next empties.
- **Welcome** — `/vc welcome <text>` sets a message DM'd to joiners
  (`{user}` is replaced with their name).
- **Invite-link** — `/vc invite-link` makes a 1-use invite (10 min).
- **Activity** — `/vc activity` shows who is in the VC and for how long.

## Multi-lobby support

One lobby is rarely enough — a gaming server wants a lobby per game, a
study server one per subject. Extra lobbies each get their own category
and an optional default preset:

```
/settings vc lobby-add #gaming-lobby "Gaming VCs" gaming
/settings vc lobby-list
/settings vc lobby-remove #gaming-lobby
```

Joining any lobby creates a temp VC under *that* lobby's category, with
its preset applied (name pattern, limit, bitrate). The original
`/settings vc lobby` + `/settings vc category` still work as the default
lobby. Up to 10 extra lobbies per server, stored locally in SQLite (like
presets) — they work with or without Supabase.

## Knock to join

A locked or full temp VC is not a dead end. Anyone can knock:

```
/vc knock #squad-vc
```

or press the `🚪 KNOCK` button on a public panel message. The owner gets
a **DM with Allow / Deny buttons**, valid for 60 seconds. Allowing grants
the requester access and tells them to join; denying notifies them too.
If the owner's DMs are closed, the requester is told to ask in chat
instead. Knocks are logged to the VC log channel. You cannot knock on a
channel that is open — the bot just tells you to join.

## Channel expiry countdown & welcome

Empty temp VCs are deleted after the autodelete delay — now with a live
countdown in the panel (`Auto-delete in 42s`) instead of a silent timer.
The owner can push the deadline out:

```
/vc extend 15
```

That sets a per-channel override (15 minutes after empty, in this case)
and re-schedules a pending deletion immediately. And a welcome message
greets joiners without spamming a channel:

```
/vc welcome Hey {user}, welcome to my VC — mics on!
/vc welcome            # view the current message
```

Run `/vc welcome` with the `clear` option on to remove it.

Joiners receive it by DM (best effort — closed DMs never block a join).

## VC presets

Presets save a channel setup — name pattern, user limit, bitrate — so an
owner can re-apply a favourite setup with one command.

```
/vc preset save gaming 🎮 {user}'s Squad
/vc preset apply gaming
```

`{user}` (or `{name}`) is replaced with the member's display name when the
preset is applied. Presets are per-server, stored locally in SQLite, capped
at 10 per server. `/vc preset list` shows them with autocomplete on apply
and remove.

## Voice stats & leaderboard

Every voice session (join → leave) is recorded locally in SQLite — no
message content, just who was in which channel and for how long.

- `/vc stats` — your total voice time, session count, and favourite channel.
- `/vc stats @someone` — the same for another member.
- `/vc leaderboard` — top members by voice time in the last 7 days,
  paginated with Prev/Next buttons (10 per page).

Stats are per-server and stored only on your machine.

## Idle handling

Set an idle timeout and the bot watches for members who are muted **and**
deafened and **alone** in a VC:

```
/settings vc idle 30
```

After 30 minutes idle, the member is moved to the server's AFK channel —
or disconnected if the server has no AFK channel. The move is logged to
the VC log channel. Set it back to `0` to turn idle handling off.
Members in a busy channel are never moved, even if they are muted and
deafened.

**Owner auto-transfer (v3):** if the idle member is a temp VC *owner*
and other members are still in the channel, ownership moves to the
longest-present member instead of the channel dying with its owner. The
transfer is logged the same way.

## Anti-spam

Two guards stop temp VC spam (both configurable per server):

- **Creation cooldown** — seconds a user must wait between temp VC
  creations (default 60 s, `/settings vc cooldown`).
- **Max channels per user** — how many temp VCs one user may own at once
  (default 1, `/settings vc maxchannels`, max 5).

When a creation is blocked, the user is told exactly why and how long to
wait. The lobby auto-create path and `/create vc` share the same guard.

## VC logging

Set a log channel and the bot posts embeds for voice activity:

```
/settings vc logchannel #vc-logs
```

Logged events: joins, leaves, moves, temp VC creates/deletes, ownership
transfers, kicks, claims, and idle moves. No message content is ever
logged. If no log channel is set, nothing is posted.

## Live status

The bot keeps a public voice channel's status line up to date with live
numbers — member count, how many people are in voice, how many VCs are
active, and the 3 busiest channels. It refreshes on voice state changes
(debounced to 1 second). Configure the channel with `STATUS_CHANNEL_ID`
in `.env` (defaults to the Heaven Society status channel).

The bot can also stay connected to a **permanent voice channel**
(`PERMANENT_VOICE_CHANNEL_ID`) with automatic reconnection, and its
presence rotates through live server stats (members in voice, total
members, and more).

## Performance & optimisation

v3 optimises the hot paths instead of just adding features — and every
optimisation has a regression test in `tests/test_perf.py`:

| Optimisation | Before (v2) | After (v3) | Measured |
| ------------ | ----------- | ---------- | -------- |
| Settings reads | Backend hit on first access per guild, then cached forever (external changes never visible) | In-memory cache, 60 s TTL, write-through invalidation | 1,000 reads: **0.001 s, 0 backend calls** |
| Voice-state bursts | Status refresh debounced 1 s; panel only refreshed on button press | Panel refresh debounced 5 s per channel, skipped when nothing visible changed | 1,000 schedules → **1 refresh, 0.003 s** |
| Voice session writes | 1 SQLite write per join + 1 per leave | Accumulated in memory, flushed ≤ once/min (plus on shutdown) | 1,000 events: **0.007 s**, 1,000 rows in one flush |
| Temp VC creation | Overwrites built inline, then move | Full overwrite dict computed once, exactly **1** `create_voice_channel` call | Asserted by `test_temp_create_once.py` |
| Startup | Cogs loaded one by one | Cogs loaded concurrently (`asyncio.gather`) | Logged in ms at startup |
| Memory bounds | Unbounded in-memory maps | Session cache capped at 10,000 entries (LRU), stale sessions swept hourly | Asserted by `test_session_accumulator.py` |

Measured on the build machine (Linux VM, pytest `tests/test_perf.py` —
run with `pytest -s` to see the numbers). Your hardware will differ, but
the shape holds: voice events are pure in-memory work, and Discord API
calls are the only thing that costs time.

> **Note:** sessions flush at most once per minute, so `/vc stats` and
> `/vc leaderboard` can lag real time by up to ~60 s. The panel's live
> member durations read the in-memory sessions directly, so they are
> always current. `--check-config` prints how long the check took.

## Per-guild settings

Every setting is per-server and stored in Supabase (`guild_settings`
table) when `SUPABASE_URL` + `SUPABASE_KEY` are set — otherwise in the
local SQLite file. The settings API is identical either way, so switching
is just a matter of setting or removing the two variables. Run the
migrations in `supabase/migrations/` on your Supabase project; the v2
migration adds `idle_minutes`, `log_channel_id`, `max_channels_per_user`,
and `create_cooldown_seconds`. Multi-lobby rows and presets live in the
local SQLite file either way (same as presets in v2).

## Configuration

| Variable | Required | What it is |
| -------- | -------- | ---------- |
| `DISCORD_TOKEN` | **Yes** | Bot token from the Developer Portal |
| `SUPABASE_URL` | No | Supabase project URL (settings storage) |
| `SUPABASE_KEY` | No | Supabase service_role key (settings storage) |
| `PERMANENT_VOICE_CHANNEL_ID` | No | VC the bot stays connected to |
| `STATUS_CHANNEL_ID` | No | VC whose status line shows live stats |
| `GUILD_ID` | No | Sync slash commands to one guild instantly |
| `DATA_DIR` | No | Local SQLite data directory (default `data`) |

Validate without starting the bot:

```bash
python main.py --check-config
```

## Deploy

### Docker

```bash
docker build -t heaven-vc-control .
docker run -d --name heaven-vc-control --env-file .env -v ./data:/app/data heaven-vc-control
```

Or with Compose (persists `data/` automatically):

```bash
docker compose up -d
```

### Render / Railway

- Create a new **Background Worker** (not a web service — the bot serves no HTTP).
- Build command: `pip install -r requirements.txt`
- Start command: `python main.py`
- Set `DISCORD_TOKEN` (and Supabase variables if used) in the service's
  environment variables. Add a persistent disk mounted at `data/` if you
  use the SQLite fallback, presets, or stats.

### Plain VPS

```bash
git clone https://github.com/AshwinSelvaraj-19/vc-control-panel.git
cd vc-control-panel
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in DISCORD_TOKEN
python main.py
```

Run it under `systemd` or `tmux` so it survives logout.

## Project structure

```
.
├── main.py                     # Entry point (delegates to bot.main)
├── bot/
│   ├── __init__.py
│   ├── main.py                 # VCBot, slash sync, --check-config, activity rotation
│   ├── config.py               # Environment configuration
│   ├── constants.py            # All magic numbers in one place
│   ├── settings_store.py       # Guild settings (Supabase primary, SQLite fallback)
│   ├── sqlite_settings.py      # SQLite settings backend
│   ├── supabase_client.py      # Singleton Supabase client
│   ├── vc_data.py              # SQLite store: presets + voice sessions + lobbies + channel meta
│   ├── vc_names.py             # Channel-name sanitising
│   ├── cooldowns.py            # Temp VC creation anti-spam guard
│   ├── presets.py              # Preset validation + name patterns
│   ├── stats.py                # Voice stats aggregation (pure)
│   ├── idle.py                 # Idle decision logic + next-owner pick (pure)
│   ├── vc_logging.py           # VC log channel embed builders
│   ├── debounce.py             # Keyed async debouncer (pure, v3)
│   ├── session_accumulator.py  # Batched voice sessions, LRU-capped (v3)
│   ├── knock.py                # Knock-to-join requests (v3)
│   ├── expiry.py               # Countdown / progress bar / state (pure, v3)
│   ├── lobbies.py              # Multi-lobby resolution + welcome render (pure, v3)
│   ├── pagination.py           # Paginated embeds, Prev/Next view (v3)
│   ├── cogs/
│   │   ├── vc_commands_cog.py  # /vc group: lock, rename, kick, transfer, claim, presets, stats, knock…
│   │   ├── settings_cog.py     # /settings vc group (+ multi-lobby commands)
│   │   ├── create_commands_cog.py  # /create vc
│   │   ├── voice_listener_cog.py   # Lobby lifecycle, batched stats, idle sweep, live panels
│   │   └── help_cog.py         # /help
│   └── utils/
│       ├── ownership.py        # Temp VC ownership registry (+ transfer/claim, delete countdown)
│       ├── permissions.py      # Owner / admin / mod permission model
│       ├── temp_channels.py    # Temp VC create (one call) / move / delete lifecycle
│       ├── vc_control_panel.py # Interactive control panel (buttons + modals + live refresh)
│       ├── voice_status.py     # Live status line (VC count, busiest channels)
│       ├── permanent_voice.py  # Permanent VC connection + reconnect
│       ├── channel_utils.py    # Channel/category resolution
│       └── logging_utils.py    # Structured log helper
├── panel-only/                 # Standalone designed-panel bot (/vcpanel)
├── supabase/migrations/        # guild_settings table + v2 columns
├── tests/                      # pytest suite (pure logic + command registration)
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── README.md
```

## FAQ

**Do I need Supabase?**
No. Without it, settings, presets, and stats live in a local SQLite file
(`data/vc_control.db`). Supabase only matters if you want settings shared
across multiple bot instances or inspected in a dashboard.

**How do users get a temp VC?**
They join the lobby channel. The bot creates their VC and moves them in.
Or they run `/create vc <name>` while sitting in the lobby.

**Why does `/vc lock` say I don't have permission?**
Only the temp VC owner, a server admin, or someone with Manage Channels
(or the specific permission for that action) can control a VC. The bot
also needs the matching permission in the channel.

**The lobby creates a VC, but nobody can join it — why?**
Check the category permissions: `@everyone` needs View Channel in the
category, and the bot needs Manage Channels + Move Members + Connect.

**Can I change the `🎤` prefix on temp channels?**
It is `TEMP_CHANNEL_PREFIX` in `bot/constants.py`. Change it there and
restart. Renaming a temp VC through the bot keeps the prefix.

**Does the bot read message content?**
No. It only reacts to slash commands, button clicks, and voice state
changes. The `message_content` intent is enabled but unused by commands.

**Can the bot log in with my user account?**
No — and it never will. Bot token only. User-token / selfbot login is
not supported and will not be added.

## Troubleshooting

| Problem | Fix |
| ------- | --- |
| `DISCORD_TOKEN is not set` | Copy `.env.example` to `.env` and set the token, or export it. Run `python main.py --check-config`. |
| Slash commands don't appear | Global sync can take up to an hour. Set `GUILD_ID` in `.env` for instant per-guild sync, then restart. |
| `I don't have Manage Channels permission` | Check the bot's role position — it must be above the roles it manages — and the channel overwrites. |
| Temp VCs are not created on lobby join | Run `/settings vc show` — category and lobby must both be set, and the bot needs Manage Channels + Move Members in the server. |
| Settings reset after restart | Supabase variables are missing or wrong, so settings fall back to SQLite — check `data/vc_control.db` exists and `DATA_DIR` is writable. If Supabase is set, check the key and the migration ran. |
| `You already own a temporary VC` | One user owns one temp VC by default — raise it with `/settings vc maxchannels`. |
| `Please wait … before creating another` | The creation cooldown (`/settings vc cooldown`, default 60 s) is active. |
| Idle moves not happening | `/settings vc idle` must be above 0, and the member must be muted+deafened **and alone** in the channel. |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). One focused change per pull
request, tests for logic changes, and never commit secrets or `data/`.

## License

MIT — see [LICENSE](LICENSE).

## Support / Contact

**Need help? Join Heaven Society — https://discord.com/invite/vpEEbcHrHQ — ask in the server and the team will help.**

💬 **Questions or help? Join Heaven Society: https://discord.com/invite/vpEEbcHrHQ**

⭐ **If this bot helps your server, please star the repo — it helps more people find it.**
