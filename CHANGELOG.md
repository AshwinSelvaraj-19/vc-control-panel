# Changelog

All notable changes to Heaven VC Control are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [2.1.0] — 2026-12-06

### Added

- **Multi-lobby support** — `/settings vc lobby-add/list/remove`: up to 10
  extra Join to Create lobbies per server, each with its own category and
  optional default preset. (Flat command names — discord.py nests groups
  only one level deep, so there is no `/settings vc lobbies …` group.)
- **Knock to join** — `/vc knock <channel>` and the panel `🚪 KNOCK`
  button: outsiders knock on a locked/full temp VC, the owner answers
  Allow / Deny by DM within 60 s.
- **Owner AFK auto-transfer** — an idle temp-VC owner hands ownership to
  the longest-present member instead of the channel dying with them.
- **Channel expiry countdown** — the panel shows a live auto-delete
  countdown (`in 42s`); `/vc extend <minutes>` (1–60) pushes the delay out.
- **Per-channel welcome** — `/vc welcome [text]` sets a message DM'd to
  joiners (`{user}` = name); view with no text, remove with `clear`.
- **`/vc invite-link`** — 1-use invite to your VC (10 min).
- **`/vc activity`** — who is in your VC and how long each has been there.
- **Panel redesign** — colour-coded state (green open / amber locked /
  red full), member list with join durations, occupancy progress bar,
  auto-delete countdown, preset dropdown, bitrate modal, confirm dialogs
  for kick/claim.
- **Paginated lists** — `/vc leaderboard` and `/vc preset list` page
  through results (10 per page, Prev/Next buttons).

### Changed

- **Optimised (measured, see `tests/test_perf.py`)** — settings cache
  with 60 s TTL + write-through invalidation; voice-state bursts coalesce
  into one panel refresh per channel per 5 s (skipped when nothing
  changed); voice sessions accumulate in memory and flush to SQLite at
  most once per minute (plus on shutdown); temp VC creation is exactly
  one `create_voice_channel` call; cogs load concurrently at startup;
  session cache capped at 10,000 entries (LRU) with an hourly stale sweep;
  `--check-config` prints its timing.
- Panel embed rebuilt from scratch (new fields, footer shows the version).

### Notes

- Sessions flush at most once per minute, so `/vc stats` and
  `/vc leaderboard` can lag real time by up to ~60 s; panel member
  durations stay live (in-memory sessions).
- Multi-lobby rows and presets are stored in local SQLite (same as
  presets in v2) — they work with or without Supabase.

## [2.0.0] — 2026-12-06

### Added

- **Real slash commands** — the whole command surface is now slash commands
  (`/vc`, `/settings vc`, `/create vc`, `/help`, `/vcpanel`). The v1
  mention-prefix commands (`@Bot ?vc lock`) are removed.
- **Owner controls** — `/vc name`, `/vc limit`, `/vc bitrate`, `/vc kick`,
  `/vc allow`, `/vc deny`, `/vc transfer`, `/vc claim`, `/vc unmuteall`.
- **Control panel upgrade** — `TRANSFER` and `CLAIM` buttons added to the
  Heaven VC Console panel (Lock/Unlock, Limit, Rename, Kick, Allow already
  existed).
- **VC presets** — `/vc preset save/list/apply/remove` (name pattern with
  `{user}`, limit, bitrate; per-server, max 10).
- **Voice stats** — per-user voice time, sessions, favourite channel
  (`/vc stats`) and a weekly top-10 leaderboard (`/vc leaderboard`),
  stored locally in SQLite.
- **Idle handling** — `/settings vc idle <minutes>` moves muted+deafened
  members who are alone in a VC to the AFK channel (or disconnects them
  when the server has no AFK channel). 0 = off.
- **Anti-spam** — per-user creation cooldown (`/settings vc cooldown`,
  default 60 s) and max temp VCs per user (`/settings vc maxchannels`,
  default 1, max 5).
- **VC logging** — `/settings vc logchannel` posts join/leave/move/create/
  delete/transfer/kick/claim/idle embeds to a text channel.
- **Live status upgrade** — the public status line now shows live VC count,
  total members in voice, and the 3 busiest channels (configurable via
  `STATUS_CHANNEL_ID`).
- **SQLite settings fallback** — when Supabase env vars are absent, guild
  settings persist in a local SQLite file with the same interface;
  Supabase stays the primary when configured.
- **Lobby auto-create** — joining the Join to Create lobby now creates the
  member's temp VC automatically (the v1 helper existed but was never
  called; the README already described this behaviour).
- **Housekeeping** — `readme.md` → professional `README.md`, stray
  `package-lock.json` deleted, proper `.gitignore`, MIT `LICENSE`,
  `CONTRIBUTING.md`, `SECURITY.md`, `Dockerfile` + `docker-compose.yml`,
  pinned `requirements.txt`, documented `.env.example`, CI workflow
  (`.github/workflows/ci.yml`), `python main.py --check-config` smoke
  test, and a pytest suite (see `tests/`).
- **Supabase migration** — `20261206000000_add_v2_settings_columns.sql`
  adds `idle_minutes`, `log_channel_id`, `max_channels_per_user`, and
  `create_cooldown_seconds` to `guild_settings`.

### Changed

- **BREAKING:** mention-prefix commands removed. `@Bot ?vc lock` →
  `/vc lock`, `@Bot ?settings vc limit 5` → `/settings vc limit 5`,
  `@Bot ?create vc <name>` → `/create vc <name>`, `@Bot ?help` → `/help`.
- Channel names are now sanitised in one place (`bot/vc_names.py`).
- `GUILD_ID` env var added for instant per-guild slash sync.
- Version bumped to 2.0.0.

### Fixed

- v1's README claimed "Slash commands only" while the bot only accepted
  mention-prefix commands. v2 makes the claim true.

## [1.0.0] — 2026-11-23

- Temporary voice channels via Join to Create lobby, auto-delete when empty.
- Mention-prefix commands (`?vc`, `?settings vc`, `?create vc`, `?help`).
- Interactive VC control panel (Lock, Unlock, Hide, Show, Allow, Reject,
  Rename, Limit, Kick, Move, Pull, Mute, Kick All, Mute All).
- Live channel status, permanent VC connection with auto-reconnect.
- Supabase guild settings persistence; standalone `panel-only` build.
