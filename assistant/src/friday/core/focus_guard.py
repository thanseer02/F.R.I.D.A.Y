"""FocusGuard: on-demand meeting/DND deferral with priority queue and stale-item expiry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum
from typing import Any

from friday.platform.process_info import foreground_app, is_os_dnd_enabled, list_running_apps

MEETING_APP_TOKENS: tuple[str, ...] = (
    "zoom",
    "microsoft teams",
    "teams",
    "webex",
    "facetime",
    "google meet",
)


class FocusPriority(IntEnum):
    """Notification priority: URGENT > BRIEFING > REMINDER > NORMAL."""

    NORMAL = 1
    REMINDER = 2
    BRIEFING = 3
    URGENT = 4


@dataclass(frozen=True, slots=True)
class DeferredItem:
    """Single deferred notification waiting for a meeting/DND to end."""

    priority: FocusPriority
    kind: str
    payload: Any
    created_at: datetime
    expires_at: datetime


class FocusGuard:
    """Checks meeting/DND state on demand (zero polling) and defers non-urgent items."""

    def __init__(
        self,
        *,
        running_apps_fn: Callable[[], list[str]] | None = None,
        foreground_app_fn: Callable[[], str] | None = None,
        dnd_fn: Callable[[], bool] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._running_apps = running_apps_fn or list_running_apps
        self._foreground_app = foreground_app_fn or foreground_app
        self._dnd = dnd_fn or is_os_dnd_enabled
        self._clock = clock or datetime.now
        self._deferred: list[DeferredItem] = []

    def is_in_meeting_or_dnd(self) -> bool:
        """Return True if a meeting app is running/foreground or macOS DND is active."""
        if self._dnd():
            return True
        fg = self._foreground_app().lower()
        if any(tok in fg for tok in MEETING_APP_TOKENS):
            return True
        for proc in self._running_apps():
            low = proc.lower()
            if any(tok in low for tok in MEETING_APP_TOKENS):
                return True
        return False

    def should_defer(self, priority: FocusPriority) -> bool:
        if priority >= FocusPriority.URGENT:
            return False
        return self.is_in_meeting_or_dnd()

    def defer(
        self,
        priority: FocusPriority,
        kind: str,
        payload: Any,
        *,
        ttl_seconds: float | None = None,
    ) -> None:
        now = self._clock()
        if ttl_seconds is None:
            ttl_seconds = 7200.0 if kind in {"water", "stretch"} else 60.0
        self._deferred.append(
            DeferredItem(
                priority=priority,
                kind=kind,
                payload=payload,
                created_at=now,
                expires_at=now + timedelta(seconds=ttl_seconds),
            )
        )

    def drain_ready(self) -> list[DeferredItem]:
        """Drop expired items and return remaining deferred items sorted by priority."""
        now = self._clock()
        valid = [item for item in self._deferred if item.expires_at > now]
        self._deferred.clear()
        valid.sort(key=lambda item: int(item.priority), reverse=True)
        return valid
