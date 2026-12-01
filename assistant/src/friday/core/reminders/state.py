"""Atomic exactly-once reminder state store with monotonic clock-jump detection."""

from __future__ import annotations

from datetime import date, datetime
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any


class ReminderStateStore:
    """Persists per-reminder last-fired timestamps atomically (temp file + os.replace)."""

    def __init__(self, state_path: Path | str) -> None:
        self.state_path = Path(state_path)
        self._data: dict[str, Any] = {
            "last_fired": {},
            "last_check_wall": "",
            "last_check_mono": None,
        }
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self.state_path.is_file():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data["last_fired"] = dict(raw.get("last_fired") or {})
                self._data["last_check_wall"] = str(raw.get("last_check_wall") or "")
                mono = raw.get("last_check_mono")
                self._data["last_check_mono"] = float(mono) if mono is not None else None
        except Exception:
            self._data = {"last_fired": {}, "last_check_wall": "", "last_check_mono": None}

    def save(self) -> None:
        """Atomically persist state JSON via temp file + os.replace."""
        self._ensure_loaded()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.state_path.parent),
            prefix=".rem_state_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.state_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def mark_fired(self, reminder_id: int, when: datetime) -> None:
        """Record that ``reminder_id`` fired at ``when``."""
        self._ensure_loaded()
        self._data["last_fired"][str(reminder_id)] = when.replace(microsecond=0).isoformat()
        self.save()

    def last_fired_at(self, reminder_id: int) -> datetime | None:
        self._ensure_loaded()
        raw = self._data["last_fired"].get(str(reminder_id))
        if not raw:
            return None
        try:
            return datetime.fromisoformat(str(raw))
        except ValueError:
            return None

    def fired_today(self, reminder_id: int, day: date) -> bool:
        """Return True if ``reminder_id`` already fired on ``day``."""
        dt = self.last_fired_at(reminder_id)
        return dt is not None and dt.date() == day

    def record_check(
        self,
        now_wall: datetime,
        now_mono: float | None = None,
    ) -> bool:
        """Record scheduler check and return True if a wall-clock jump (>60s) was detected."""
        self._ensure_loaded()
        mono = time.monotonic() if now_mono is None else float(now_mono)
        prev_wall_raw = self._data.get("last_check_wall") or ""
        prev_mono = self._data.get("last_check_mono")

        clock_jumped = False
        if prev_wall_raw and prev_mono is not None:
            try:
                prev_wall = datetime.fromisoformat(str(prev_wall_raw))
                wall_delta = (now_wall - prev_wall).total_seconds()
                mono_delta = mono - float(prev_mono)
                if mono_delta >= 0 and abs(wall_delta - mono_delta) > 60.0:
                    clock_jumped = True
            except Exception:
                pass

        self._data["last_check_wall"] = now_wall.replace(microsecond=0).isoformat()
        self._data["last_check_mono"] = mono
        self.save()
        return clock_jumped
