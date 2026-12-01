"""Tiny JSON session-state persistence (< 1 KB) in the platformdirs data folder."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path


@dataclass
class SessionState:
    """Tracks first run, last seen timestamp, and last greeting variant ID."""

    first_run: bool = True
    last_seen: str | None = None
    last_greeting_variant: str | None = None


def load_session_state(path: Path) -> SessionState:
    """Read session state from disk; returns defaults if missing or invalid."""
    if not path.is_file():
        return SessionState()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return SessionState()
        return SessionState(
            first_run=bool(raw.get("first_run", True)),
            last_seen=raw.get("last_seen") if isinstance(raw.get("last_seen"), str) else None,
            last_greeting_variant=(
                raw.get("last_greeting_variant")
                if isinstance(raw.get("last_greeting_variant"), str)
                else None
            ),
        )
    except Exception:
        return SessionState()


def save_session_state(path: Path, state: SessionState) -> Path:
    """Persist compact session state JSON (< 1 KB) to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(asdict(state), separators=(",", ":"), ensure_ascii=False)
    path.write_text(payload, encoding="utf-8")
    return path
