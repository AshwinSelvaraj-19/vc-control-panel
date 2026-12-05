# 🎙️ Heaven VC Control

> **Free open-source Discord voice channel control bot — temporary VCs, an interactive control panel, voice stats, presets, idle handling, and live VC status. Self-hosted, no data collection, no paywall.**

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
- [VC presets](#vc-presets)
- [Voice stats & leaderboard](#voice-stats--leaderboard)
- [Idle handling](#idle-handling)
- [Anti-spam](#anti-spam)
- [VC logging](#vc-logging)
- [Live status](#live-status)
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
| **Slash commands** | 37 real slash commands — no prefix to remember, no mention needed |
| **Control panel** | Interactive button panel (Lock, Hide, Rename, Limit, Kick, Allow, Transfer, Claim…) |
| **Owner controls** | Lock, unlock, hide, rename, limit, bitrate, kick, allow, deny, transfer, claim |
| **VC presets** | Save a channel setup (name pattern, limit, bitrate) and re-apply it in one command |
| **Voice stats** | Per-user voice time, sessions, favourite channel + weekly leaderboard |
| **Idle handling** | Muted+deafened members alone in a VC are moved to AFK (or disconnected) after a timeout |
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
    T --> S[settings_store.py]
    S -->|Supabase set| SB[(Supabase\nguild_settings)]
    S -->|Supabase absent| DB[(SQLite\ndata/vc_control.db)]
    L --> ST[vc_data.py\nsessions + presets]
    C --> ST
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
| `/vc preset list` | List this server's presets |
| `/vc preset apply <name>` | Apply a preset to your VC |
| `/vc preset remove <name>` | Delete a preset (admin only) |

### Stats

| Command | What it does |
| ------- | ------------ |
| `/vc stats [member]` | Voice time, sessions, favourite channel |
| `/vc leaderboard` | Top 10 by voice time this week |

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
| `/settings vc show` | View the current settings |
| `/settings reset` | Clear all settings for the server |

### Help

| Command | What it does |
| ------- | ------------ |
| `/help` | Show every command, grouped |

## Control panel

Run `/vc panel` (or `/vcpanel`) while connected to a voice channel. The
**𝐇𝐄𝐀𝐕𝐄𝐍 ・𝐕𝐎𝐈𝐂𝐄 𝐂𝐎𝐍𝐒𝐎𝐋𝐄** embed shows the channel, member count,
owner, and lock/hide state, with buttons for:

- **Access:** `LOCK` `UNLOCK` `HIDE` `SHOW`
- **Members:** `ALLOW` `REJECT` `KICK` `MOVE` `PULL` `MUTE` `KICK ALL` `MUTE ALL`
- **Channel:** `RENAME` (modal) `LIMIT` (modal) `TRANSFER` `CLAIM`

Only the temp VC owner, a server admin, or a member with the matching
moderation permission can use the panel. It times out after 15 minutes.

A standalone panel-only build lives in `panel-only/` — the same designed
panel as a minimal bot with `/vcpanel` and extra Moderation / Voice pages
(VC ban, Clear Chats, deafen, VDrag). See `panel-only/README.md`.

## Temporary VCs — how they work

1. An admin sets a **category** and a **lobby** (`/settings vc category`, `/settings vc lobby`).
2. A user joins the lobby. The bot creates a private VC under the category
   (named `🎤 <display name>` by default), gives the user owner overwrites,
   and moves them in. `/create vc <name>` does the same with a custom name.
3. The owner controls the VC with `/vc …` commands or the panel.
4. When the VC is empty for the configured autodelete delay (default 60 s),
   it is deleted automatically. Joining the lobby again reuses the owner's
   existing VC if it still exists.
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
- `/vc leaderboard` — top 10 members by voice time in the last 7 days.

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

## Per-guild settings

Every setting is per-server and stored in Supabase (`guild_settings`
table) when `SUPABASE_URL` + `SUPABASE_KEY` are set — otherwise in the
local SQLite file. The settings API is identical either way, so switching
is just a matter of setting or removing the two variables. Run the
migrations in `supabase/migrations/` on your Supabase project; the v2
migration adds `idle_minutes`, `log_channel_id`, `max_channels_per_user`,
and `create_cooldown_seconds`.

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
│   ├── vc_data.py              # SQLite store: presets + voice sessions
│   ├── vc_names.py             # Channel-name sanitising
│   ├── cooldowns.py            # Temp VC creation anti-spam guard
│   ├── presets.py              # Preset validation + name patterns
│   ├── stats.py                # Voice stats aggregation (pure)
│   ├── idle.py                 # Idle decision logic (pure)
│   ├── vc_logging.py           # VC log channel embed builders
│   ├── cogs/
│   │   ├── vc_commands_cog.py  # /vc group: lock, rename, kick, transfer, claim, presets, stats
│   │   ├── settings_cog.py     # /settings vc group
│   │   ├── create_commands_cog.py  # /create vc
│   │   ├── voice_listener_cog.py   # Lobby lifecycle, stats, idle sweep, VC logging
│   │   └── help_cog.py         # /help
│   └── utils/
│       ├── ownership.py        # Temp VC ownership registry (+ transfer/claim)
│       ├── permissions.py      # Owner / admin / mod permission model
│       ├── temp_channels.py    # Temp VC create / move / delete lifecycle
│       ├── vc_control_panel.py # Interactive control panel (buttons + modals)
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
