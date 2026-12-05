"""Convenience entry point that delegates to bot.main."""

import asyncio
import sys

from bot.main import main

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
