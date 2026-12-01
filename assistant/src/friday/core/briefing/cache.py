"""Per-day and per-section (30-minute TTL) briefing cache with offline stale fallback."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
import json
from pathlib import Path
import time
from typing import Any


@dataclass(frozen=True, slots=True)
class CachedEntry:
    """Single cached section payload returned with freshness metadata."""

    value: Any
    cached_at_iso: str
    is_stale: bool = False


class BriefingCache:
    """Stores geocode coords, per-day section payloads (30 min TTL), and skipped date."""

    def __init__(
        self,
        cache_path: Path | None = None,
        *,
        section_ttl_seconds: float = 1800.0,
        epoch_fn: Callable[[], float] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.cache_path = cache_path
        self.section_ttl_seconds = max(1.0, float(section_ttl_seconds))
        self._epoch = epoch_fn or time.time
        self._now = now_fn or datetime.now
        self._data: dict[str, Any] = {"coords": {}, "sections": {}, "skipped_date": ""}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self.cache_path is None or not self.cache_path.is_file():
            return
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data["coords"] = dict(raw.get("coords") or {})
                self._data["sections"] = dict(raw.get("sections") or {})
                self._data["skipped_date"] = str(raw.get("skipped_date") or "")
        except Exception:
            self._data = {"coords": {}, "sections": {}, "skipped_date": ""}

    def _flush(self) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def get_coords(self, city: str) -> dict[str, Any] | None:
        """Return permanently cached geocode dict ``{name, lat, lon, country}`` or None."""
        self._ensure_loaded()
        key = city.strip().lower()
        val = self._data["coords"].get(key)
        return dict(val) if isinstance(val, dict) else None

    def set_coords(self, city: str, payload: dict[str, Any]) -> None:
        """Persist geocoded coordinates for ``city`` so geocoding only runs once."""
        self._ensure_loaded()
        key = city.strip().lower()
        if not key:
            return
        self._data["coords"][key] = dict(payload)
        self._flush()

    def get_section(
        self,
        section_key: str,
        *,
        day: date | None = None,
        allow_stale: bool = False,
    ) -> CachedEntry | None:
        """Return cached section for today (within 30m TTL, or stale if ``allow_stale``)."""
        self._ensure_loaded()
        target_day = (day or self._now().date()).isoformat()
        bucket = self._data["sections"].get(target_day)
        if not isinstance(bucket, dict):
            # When offline allow_stale=True, also check previous entries as last resort
            if not allow_stale:
                return None
            return self._find_latest_section_any_day(section_key)

        entry = bucket.get(section_key)
        if not isinstance(entry, dict):
            return self._find_latest_section_any_day(section_key) if allow_stale else None

        ts = float(entry.get("ts") or 0.0)
        age = max(0.0, self._epoch() - ts)
        is_stale = age > self.section_ttl_seconds
        if is_stale and not allow_stale:
            return None
        return CachedEntry(
            value=entry.get("value"),
            cached_at_iso=str(entry.get("cached_at") or ""),
            is_stale=is_stale,
        )

    def _find_latest_section_any_day(self, section_key: str) -> CachedEntry | None:
        best_ts = -1.0
        best_entry: dict[str, Any] | None = None
        for bucket in self._data["sections"].values():
            if isinstance(bucket, dict):
                entry = bucket.get(section_key)
                if isinstance(entry, dict) and float(entry.get("ts") or 0.0) > best_ts:
                    best_ts = float(entry.get("ts") or 0.0)
                    best_entry = entry
        if best_entry is None:
            return None
        return CachedEntry(
            value=best_entry.get("value"),
            cached_at_iso=str(best_entry.get("cached_at") or ""),
            is_stale=True,
        )

    def set_section(
        self,
        section_key: str,
        value: Any,
        *,
        day: date | None = None,
    ) -> str:
        """Cache a section payload under today's date and current timestamp."""
        self._ensure_loaded()
        now_dt = self._now()
        target_day = (day or now_dt.date()).isoformat()
        cached_at = now_dt.strftime("%Y-%m-%d %H:%M")

        # Keep at most last 3 days in JSON so cache file stays tiny
        sections: dict[str, Any] = self._data["sections"]
        if target_day not in sections and len(sections) >= 3:
            oldest_key = sorted(sections.keys())[0]
            sections.pop(oldest_key, None)

        bucket = sections.setdefault(target_day, {})
        bucket[section_key] = {
            "ts": self._epoch(),
            "cached_at": cached_at,
            "value": value,
        }
        self._flush()
        return cached_at

    def invalidate_day(self, *, day: date | None = None) -> None:
        """Clear cached sections for today (keeps geocode coordinates)."""
        self._ensure_loaded()
        target_day = (day or self._now().date()).isoformat()
        if target_day in self._data["sections"]:
            del self._data["sections"][target_day]
            self._flush()

    def is_skipped_today(self, *, day: date | None = None) -> bool:
        self._ensure_loaded()
        target_day = (day or self._now().date()).isoformat()
        return self._data.get("skipped_date") == target_day

    def skip_today(self, *, day: date | None = None) -> None:
        self._ensure_loaded()
        self._data["skipped_date"] = (day or self._now().date()).isoformat()
        self._flush()
