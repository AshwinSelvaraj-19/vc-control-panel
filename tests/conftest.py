"""Shared pytest fixtures for the Heaven VC Control test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Make the repo root importable (``bot`` package) regardless of CWD.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def _reset_global_state(monkeypatch, tmp_path):
    """Reset in-memory registries between tests so cases stay isolated."""
    from bot.config import config
    from bot.knock import knock_store
    from bot.settings_store import reset_store_state
    from bot.utils import ownership, vc_control_panel

    # Point local SQLite data at a temp dir so tests never touch ./data.
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    reset_store_state()
    ownership.temp_channels.clear()
    ownership.user_channels.clear()
    ownership._cooldowns.clear()
    vc_control_panel.reset_panel_registry()
    knock_store._requests.clear()
    yield
    reset_store_state()
    ownership.temp_channels.clear()
    ownership.user_channels.clear()
    ownership._cooldowns.clear()
    vc_control_panel.reset_panel_registry()
    knock_store._requests.clear()


@pytest.fixture()
def tmp_db(tmp_path):
    """Path to a fresh temp SQLite file."""
    return tmp_path / "vc_control.db"
