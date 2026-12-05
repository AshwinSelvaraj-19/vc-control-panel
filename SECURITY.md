# Security Policy

## Supported versions

| Version | Supported |
| ------- | --------- |
| 2.x     | ✅ |
| 1.x     | ❌ (please upgrade to 2.x) |

## Reporting a vulnerability

If you find a security issue, **do not open a public issue**. Instead,
contact the maintainer through the Heaven Society Discord server:

**https://discord.com/invite/vpEEbcHrHQ**

Describe the issue, how to reproduce it, and the impact you believe it
has. Please allow reasonable time for a fix before disclosing it publicly.

## What counts as a vulnerability here

- Anything that lets a non-admin change another server's settings.
- Anything that lets a non-owner control someone else's temp VC.
- Token or credential exposure through the bot's logs, embeds, or files.
- Anything that lets the bot be used to spam, raid, or evade Discord's
  rate limits.

## What this bot never does

- It never logs in with a user account or user token (bot token only).
- It never stores Discord user tokens, passwords, or message content.
- It never sends your bot token anywhere except to Discord's gateway
  during login.

## Hardening notes for operators

- Keep your bot token in `.env` (never in code, screenshots, or chat).
- Use the **service_role** Supabase key only on the server running the
  bot — never in a client-side app.
- Give the bot only the permissions it needs (Manage Channels, Move
  Members, Mute Members, View Channels, Connect).
