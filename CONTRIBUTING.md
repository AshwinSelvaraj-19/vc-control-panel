# Contributing to Heaven VC Control

Thanks for helping make this bot better. This is a small, focused project —
please keep contributions in the same spirit.

## How to contribute

1. Fork the repo and create a branch from `main`.
2. Set up a local environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate   # Windows: .venv\Scripts\activate
   pip install -r requirements.txt -r requirements-dev.txt
   cp .env.example .env        # fill in DISCORD_TOKEN for live testing
   ```
3. Make your change. Keep it focused — one feature or fix per pull request.
4. Add or update tests in `tests/` for any logic change. Pure logic
   (name sanitising, cooldowns, presets, stats, idle decisions) must be
   unit-tested; Discord behaviour is verified by hand on a test server.
5. Run the checks:
   ```bash
   python -m py_compile $(find bot -name "*.py")
   python -m pytest -q
   python main.py --check-config
   ```
6. Open a pull request against `main` with a short description of what
   changed and how you tested it.

## Style

- Python 3.12+, type hints on new code, `from __future__ import annotations`.
- Keep modules small and single-purpose; pure logic goes in `bot/` modules
  (not in cogs) so it stays testable without Discord.
- No secrets in code, tests, or pull requests. Test fixtures must use
  placeholder values only (e.g. `"fake-token"`).

## What not to do

- Do not add user-token / selfbot login. This bot uses a normal bot token
  only — that is a hard rule.
- Do not add features that require storing Discord user tokens, passwords,
  or message content beyond what the bot already logs.
- Do not commit `.env`, `data/`, or any `*.db` file.

## Reporting bugs

Open an issue with the steps to reproduce, what you expected, and what
happened (plus relevant log lines, with tokens redacted).
