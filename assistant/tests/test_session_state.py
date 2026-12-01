"""Unit tests for compact session_state persistence and login autostart managers."""

from __future__ import annotations

from pathlib import Path
import plistlib

from friday.core.session_state import SessionState, load_session_state, save_session_state
from friday.platform.autostart import MacOSAutostartManager


def test_session_state_roundtrip_and_size_under_1kb(tmp_path: Path) -> None:
    state_path = tmp_path / "session_state.json"

    initial = load_session_state(state_path)
    assert initial.first_run is True
    assert initial.last_seen is None

    saved = SessionState(
        first_run=False,
        last_seen="2026-12-01T10:00:00",
        last_greeting_variant="morning_2",
    )
    save_session_state(state_path, saved)
    assert state_path.stat().st_size < 1024

    reloaded = load_session_state(state_path)
    assert reloaded == saved

    # Corrupt file falls back cleanly without crashing
    state_path.write_text("{not valid json", encoding="utf-8")
    assert load_session_state(state_path).first_run is True


def test_macos_autostart_plist_install_and_remove(tmp_path: Path) -> None:
    mgr = MacOSAutostartManager(launch_agents_dir=tmp_path)
    assert mgr.is_enabled() is False

    plist_path = mgr.enable()
    assert plist_path.is_file()
    assert mgr.is_enabled() is True

    with plist_path.open("rb") as f:
        data = plistlib.load(f)
    assert data["Label"] == "com.friday.desktop"
    assert data["RunAtLoad"] is True
    assert data["KeepAlive"] is False
    assert "desktop" in data["ProgramArguments"]

    removed = mgr.disable()
    assert removed == plist_path
    assert not plist_path.exists()
    assert mgr.disable() is None
