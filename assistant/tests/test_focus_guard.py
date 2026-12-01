from __future__ import annotations

from datetime import datetime, timedelta

from friday.core.focus_guard import FocusGuard, FocusPriority


def test_focus_guard_defers_during_meeting_app() -> None:
    guard = FocusGuard(
        running_apps_fn=lambda: ["Finder", "zoom.us"],
        foreground_app_fn=lambda: "zoom.us",
        dnd_fn=lambda: False,
    )
    assert guard.is_in_meeting_or_dnd() is True
    assert guard.should_defer(FocusPriority.NORMAL) is True
    assert guard.should_defer(FocusPriority.REMINDER) is True
    assert guard.should_defer(FocusPriority.BRIEFING) is True
    assert guard.should_defer(FocusPriority.URGENT) is False


def test_focus_guard_drains_by_priority_and_drops_expired() -> None:
    base = datetime(2026, 12, 1, 14, 0, 0)
    current = base
    guard = FocusGuard(
        running_apps_fn=lambda: ["Finder"],
        foreground_app_fn=lambda: "Finder",
        dnd_fn=lambda: False,
        clock=lambda: current,
    )

    current = base - timedelta(seconds=90)
    guard.defer(kind="normal_expired", priority=FocusPriority.NORMAL, payload={"text": "old normal"})

    current = base - timedelta(minutes=30)
    guard.defer(kind="water", priority=FocusPriority.REMINDER, payload={"text": "drink water"})

    current = base - timedelta(seconds=10)
    guard.defer(kind="briefing_fresh", priority=FocusPriority.BRIEFING, payload={"text": "daily briefing"})

    current = base - timedelta(seconds=5)
    guard.defer(kind="urgent_item", priority=FocusPriority.URGENT, payload={"text": "urgent"})

    current = base
    ready = guard.drain_ready()
    kinds = [item.kind for item in ready]
    assert "normal_expired" not in kinds
    assert kinds == ["urgent_item", "briefing_fresh", "water"]


def test_focus_guard_respects_macos_dnd() -> None:
    guard = FocusGuard(
        running_apps_fn=lambda: ["Finder"],
        foreground_app_fn=lambda: "Finder",
        dnd_fn=lambda: True,
    )
    assert guard.is_in_meeting_or_dnd() is True
    assert guard.should_defer(FocusPriority.REMINDER) is True
