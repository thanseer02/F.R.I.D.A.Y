"""SQLite persistence for reminders, water log, and reminder events."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
from typing import Any

from friday.core.config import WellnessSection
from friday.core.reminders.models import (
    FixedTimesSchedule,
    IntervalSchedule,
    OneOffSchedule,
    Reminder,
    Schedule,
    WaterProgress,
    default_reminders,
)


def _encode_schedule(schedule: Schedule) -> tuple[str, str]:
    if isinstance(schedule, IntervalSchedule):
        return "interval", json.dumps(
            {
                "every_minutes": schedule.every_minutes,
                "start_time": schedule.start_time,
                "end_time": schedule.end_time,
                "weekdays": list(schedule.weekdays),
            }
        )
    if isinstance(schedule, FixedTimesSchedule):
        return "fixed", json.dumps(
            {
                "times": list(schedule.times),
                "weekdays": list(schedule.weekdays),
            }
        )
    return "one_off", json.dumps({"at": schedule.at.isoformat()})


def _decode_schedule(schedule_type: str, schedule_json: str) -> Schedule:
    data = json.loads(schedule_json)
    if schedule_type == "interval":
        return IntervalSchedule(
            every_minutes=int(data["every_minutes"]),
            start_time=str(data.get("start_time", "09:00")),
            end_time=str(data.get("end_time", "22:00")),
            weekdays=tuple(int(d) for d in data.get("weekdays", ())),
        )
    if schedule_type == "fixed":
        return FixedTimesSchedule(
            times=tuple(str(t) for t in data["times"]),
            weekdays=tuple(int(d) for d in data.get("weekdays", ())),
        )
    return OneOffSchedule(at=datetime.fromisoformat(str(data["at"])))


def _dt_to_str(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _str_to_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


class ReminderStore:
    """Thread-safe SQLite store for reminders, daily water intake, and events."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self, config: WellnessSection | None = None) -> None:
        """Create schema and seed default reminders if table is empty."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    schedule_type TEXT NOT NULL,
                    schedule_json TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    category TEXT NOT NULL DEFAULT 'water',
                    snooze_until TEXT,
                    backoff_until TEXT,
                    consecutive_skips INTEGER NOT NULL DEFAULT 0,
                    last_skip_date TEXT,
                    last_fired_at TEXT,
                    created_at TEXT
                );

                CREATE TABLE IF NOT EXISTS water_log (
                    date TEXT PRIMARY KEY,
                    glasses INTEGER NOT NULL DEFAULT 0,
                    goal INTEGER NOT NULL DEFAULT 8
                );

                CREATE TABLE IF NOT EXISTS reminder_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    reminder_id INTEGER,
                    action TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS wellness_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                """
            )
            count = conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0]
            if count == 0:
                cfg = config or WellnessSection()
                for rem in default_reminders(cfg):
                    self._insert_reminder(conn, rem)

    def _insert_reminder(self, conn: sqlite3.Connection, reminder: Reminder) -> Reminder:
        stype, sjson = _encode_schedule(reminder.schedule)
        created = reminder.created_at or datetime.now()
        cur = conn.execute(
            """
            INSERT INTO reminders (
                kind, title, schedule_type, schedule_json, enabled, category,
                snooze_until, backoff_until, consecutive_skips, last_skip_date,
                last_fired_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                reminder.kind,
                reminder.title,
                stype,
                sjson,
                1 if reminder.enabled else 0,
                reminder.category,
                _dt_to_str(reminder.snooze_until),
                _dt_to_str(reminder.backoff_until),
                reminder.consecutive_skips,
                reminder.last_skip_date,
                _dt_to_str(reminder.last_fired_at),
                created.isoformat(),
            ),
        )
        reminder.id = int(cur.lastrowid)
        reminder.created_at = created
        return reminder

    @staticmethod
    def _row_to_reminder(row: sqlite3.Row) -> Reminder:
        return Reminder(
            id=int(row["id"]),
            kind=str(row["kind"]),
            title=str(row["title"]),
            schedule=_decode_schedule(str(row["schedule_type"]), str(row["schedule_json"])),
            enabled=bool(row["enabled"]),
            category=str(row["category"]),
            snooze_until=_str_to_dt(row["snooze_until"]),
            backoff_until=_str_to_dt(row["backoff_until"]),
            consecutive_skips=int(row["consecutive_skips"]),
            last_skip_date=row["last_skip_date"],
            last_fired_at=_str_to_dt(row["last_fired_at"]),
            created_at=_str_to_dt(row["created_at"]),
        )

    def list_reminders(self) -> list[Reminder]:
        """Return all configured reminders ordered by ID."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM reminders ORDER BY id ASC").fetchall()
            return [self._row_to_reminder(r) for r in rows]

    def add_reminder(self, reminder: Reminder) -> Reminder:
        """Persist a new reminder and populate its ID."""
        with self._connect() as conn:
            return self._insert_reminder(conn, reminder)

    def update_reminder(self, reminder: Reminder) -> None:
        """Persist changes to an existing reminder."""
        if reminder.id is None:
            raise ValueError("Cannot update reminder without id.")
        stype, sjson = _encode_schedule(reminder.schedule)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE reminders SET
                    kind = ?, title = ?, schedule_type = ?, schedule_json = ?,
                    enabled = ?, category = ?, snooze_until = ?, backoff_until = ?,
                    consecutive_skips = ?, last_skip_date = ?, last_fired_at = ?
                WHERE id = ?
                """,
                (
                    reminder.kind,
                    reminder.title,
                    stype,
                    sjson,
                    1 if reminder.enabled else 0,
                    reminder.category,
                    _dt_to_str(reminder.snooze_until),
                    _dt_to_str(reminder.backoff_until),
                    reminder.consecutive_skips,
                    reminder.last_skip_date,
                    _dt_to_str(reminder.last_fired_at),
                    reminder.id,
                ),
            )

    def toggle_reminder(self, reminder_id: int, enabled: bool) -> bool:
        """Enable or disable a reminder by ID."""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE reminders SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, reminder_id),
            )
            return cur.rowcount > 0

    def delete_reminder(self, reminder_id: int) -> bool:
        """Delete a reminder by ID; return True if deleted."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
            return cur.rowcount > 0

    def log_water(
        self,
        day: date | str | None = None,
        *,
        delta: int = 1,
        goal: int = 8,
    ) -> WaterProgress:
        """Increment today's water count and return updated progress."""
        day_str = (
            day.isoformat()
            if isinstance(day, date)
            else (day or date.today().isoformat())
        )
        with self._connect() as conn:
            row = conn.execute(
                "SELECT glasses, goal FROM water_log WHERE date = ?",
                (day_str,),
            ).fetchone()
            cur_glasses = int(row["glasses"]) if row else 0
            new_glasses = max(0, cur_glasses + delta)
            conn.execute(
                """
                INSERT INTO water_log (date, glasses, goal) VALUES (?, ?, ?)
                ON CONFLICT(date) DO UPDATE SET glasses = excluded.glasses, goal = excluded.goal
                """,
                (day_str, new_glasses, goal),
            )
            return WaterProgress(date=day_str, glasses=new_glasses, goal=goal)

    def set_water_goal(self, goal: int, day: date | None = None) -> None:
        """Update today's water goal row if present (or insert 0/goal)."""
        day_str = (day or date.today()).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO water_log (date, glasses, goal) VALUES (?, 0, ?)
                ON CONFLICT(date) DO UPDATE SET goal = excluded.goal
                """,
                (day_str, max(1, goal)),
            )

    def get_water_today(
        self,
        day: date | str | None = None,
        *,
        default_goal: int = 8,
    ) -> WaterProgress:
        """Return today's water progress."""
        day_str = (
            day.isoformat()
            if isinstance(day, date)
            else (day or date.today().isoformat())
        )
        with self._connect() as conn:
            row = conn.execute(
                "SELECT glasses, goal FROM water_log WHERE date = ?",
                (day_str,),
            ).fetchone()
            if row is None:
                return WaterProgress(date=day_str, glasses=0, goal=default_goal)
            return WaterProgress(
                date=day_str,
                glasses=int(row["glasses"]),
                goal=int(row["goal"]),
            )

    def get_water_history(
        self,
        end_day: date | None = None,
        *,
        days: int = 7,
        default_goal: int = 8,
    ) -> list[WaterProgress]:
        """Return ``days`` consecutive daily totals ending at ``end_day``."""
        end = end_day or date.today()
        start = end - timedelta(days=days - 1)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT date, glasses, goal FROM water_log WHERE date >= ? AND date <= ?",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        by_date = {
            str(r["date"]): WaterProgress(
                date=str(r["date"]),
                glasses=int(r["glasses"]),
                goal=int(r["goal"]),
            )
            for r in rows
        }
        result: list[WaterProgress] = []
        for offset in range(days):
            d_str = (start + timedelta(days=offset)).isoformat()
            result.append(
                by_date.get(
                    d_str,
                    WaterProgress(date=d_str, glasses=0, goal=default_goal),
                )
            )
        return result

    def log_event(
        self,
        reminder_id: int | None,
        action: str,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        """Record a reminder interaction event (drank, done, snoozed, skipped, fired)."""
        ts = (timestamp or datetime.now()).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO reminder_events (timestamp, reminder_id, action) VALUES (?, ?, ?)",
                (ts, reminder_id, action),
            )

    def list_events(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return recent reminder events."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, timestamp, reminder_id, action FROM reminder_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_meta(self, key: str) -> str | None:
        """Read a string metadata key from wellness_meta."""
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM wellness_meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row and row["value"] is not None else None

    def set_meta(self, key: str, value: str | None) -> None:
        """Store or clear a metadata key in wellness_meta."""
        with self._connect() as conn:
            if value is None:
                conn.execute("DELETE FROM wellness_meta WHERE key = ?", (key,))
            else:
                conn.execute(
                    """
                    INSERT INTO wellness_meta (key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, value),
                )

    async def run_off_thread(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        """Execute any store method off the Qt UI / asyncio event loop thread."""
        fn = getattr(self, fn_name)
        return await asyncio.to_thread(fn, *args, **kwargs)
