/*
# Add v2 settings columns to guild_settings

Run this migration in the Supabase SQL editor (or `supabase db push`)
after upgrading to v2. It adds the four settings introduced in v2:

- `idle_minutes` (integer, default 0) — idle timeout for muted+deafened
  members alone in a VC; 0 = feature off.
- `log_channel_id` (bigint, nullable) — text channel for VC log embeds.
- `max_channels_per_user` (integer, default 1) — max temp VCs per user.
- `create_cooldown_seconds` (integer, default 60) — cooldown between
  temp VC creations per user.

The bot's `_row_to_settings` falls back to defaults for missing columns,
so the bot keeps working on a pre-migration table — the new settings
simply cannot be persisted until the migration runs. The local SQLite
fallback already includes these columns.

Idempotent: safe to re-run.
*/

ALTER TABLE IF EXISTS guild_settings
    ADD COLUMN IF NOT EXISTS idle_minutes integer NOT NULL DEFAULT 0;

ALTER TABLE IF EXISTS guild_settings
    ADD COLUMN IF NOT EXISTS log_channel_id bigint;

ALTER TABLE IF EXISTS guild_settings
    ADD COLUMN IF NOT EXISTS max_channels_per_user integer NOT NULL DEFAULT 1;

ALTER TABLE IF EXISTS guild_settings
    ADD COLUMN IF NOT EXISTS create_cooldown_seconds integer NOT NULL DEFAULT 60;
