"""SQLite persistence for tasks, notes, and FTS5 note search."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from friday.core.tasks.models import Note, Task

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}")


def _now_iso(now: datetime | None = None) -> str:
    dt = now or datetime.now(timezone.utc).replace(microsecond=0)
    return dt.replace(microsecond=0).isoformat()


def _dt_to_str(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _str_to_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _sanitize_fts_query(query: str) -> str:
    tokens: list[str] = []
    seen: set[str] = set()
    for tok in _TOKEN_RE.findall(query.lower()):
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:10])


def _normalize_tags(tags: list[str] | tuple[str, ...] | str | None) -> list[str]:
    if tags is None:
        return []
    if isinstance(tags, str):
        raw = [part.strip().lstrip("#").lower() for part in re.split(r"[,\s]+", tags)]
    else:
        raw = [str(part).strip().lstrip("#").lower() for part in tags]
    seen: set[str] = set()
    out: list[str] = []
    for t in raw:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


class TaskStore:
    """Thread-safe lazy SQLite store for tasks and FTS5-indexed notes."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    def _ensure_conn(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=5.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        self._ensure_schema(conn)
        self._conn = conn
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                done INTEGER NOT NULL DEFAULT 0,
                due_at TEXT,
                priority INTEGER NOT NULL DEFAULT 2,
                list_name TEXT NOT NULL DEFAULT 'Inbox',
                created_at TEXT NOT NULL,
                completed_at TEXT,
                recurrence TEXT NOT NULL DEFAULT '',
                reminder_id INTEGER
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_done_due ON tasks(done, due_at);
            CREATE INDEX IF NOT EXISTS idx_tasks_reminder ON tasks(reminder_id);

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                title,
                body,
                tags,
                content='notes',
                content_rowid='id',
                tokenize='porter unicode61'
            );

            CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
                INSERT INTO notes_fts(rowid, title, body, tags)
                VALUES (new.id, new.title, new.body, new.tags);
            END;

            CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
                INSERT INTO notes_fts(notes_fts, rowid, title, body, tags)
                VALUES ('delete', old.id, old.title, old.body, old.tags);
            END;

            CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON notes BEGIN
                INSERT INTO notes_fts(notes_fts, rowid, title, body, tags)
                VALUES ('delete', old.id, old.title, old.body, old.tags);
                INSERT INTO notes_fts(rowid, title, body, tags)
                VALUES (new.id, new.title, new.body, new.tags);
            END;
            """
        )
        conn.execute(
            "INSERT OR REPLACE INTO schema_version(version, applied_at) VALUES (?, ?);",
            (1, _now_iso()),
        )
        conn.commit()

    def schema_version(self) -> int:
        conn = self._ensure_conn()
        row = conn.execute("SELECT MAX(version) AS v FROM schema_version;").fetchone()
        return int(row["v"]) if row and row["v"] is not None else 0

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @staticmethod
    def _row_to_task(row: sqlite3.Row) -> Task:
        return Task(
            id=int(row["id"]),
            title=str(row["title"]),
            done=bool(row["done"]),
            due_at=_str_to_dt(row["due_at"]),
            priority=int(row["priority"]),
            list_name=str(row["list_name"]),
            created_at=_str_to_dt(row["created_at"]),
            completed_at=_str_to_dt(row["completed_at"]),
            recurrence=str(row["recurrence"] or ""),
            reminder_id=int(row["reminder_id"]) if row["reminder_id"] is not None else None,
        )

    @staticmethod
    def _row_to_note(row: sqlite3.Row) -> Note:
        raw_tags = str(row["tags"] or "")
        return Note(
            id=int(row["id"]),
            title=str(row["title"]),
            body=str(row["body"]),
            tags=_normalize_tags(raw_tags),
            created_at=_str_to_dt(row["created_at"]),
            updated_at=_str_to_dt(row["updated_at"]),
        )

    # ── Tasks ───────────────────────────────────────────────────────────────────

    def add_task(
        self,
        title: str,
        *,
        due_at: datetime | None = None,
        priority: int = 2,
        list_name: str = "Inbox",
        recurrence: str = "",
        reminder_id: int | None = None,
        now: datetime | None = None,
    ) -> Task:
        cleaned = " ".join(title.strip().split())
        if not cleaned:
            raise ValueError("Task title must not be empty.")
        prio = max(1, min(3, int(priority)))
        lst = list_name.strip() or "Inbox"
        created = (now or datetime.now(timezone.utc)).replace(microsecond=0)
        due_clean = due_at.replace(microsecond=0) if due_at is not None else None

        conn = self._ensure_conn()
        cur = conn.execute(
            """
            INSERT INTO tasks (title, done, due_at, priority, list_name, created_at, completed_at, recurrence, reminder_id)
            VALUES (?, 0, ?, ?, ?, ?, NULL, ?, ?);
            """,
            (cleaned, _dt_to_str(due_clean), prio, lst, created.isoformat(), recurrence.strip(), reminder_id),
        )
        conn.commit()
        return Task(
            id=int(cur.lastrowid),
            title=cleaned,
            done=False,
            due_at=due_clean,
            priority=prio,
            list_name=lst,
            created_at=created,
            completed_at=None,
            recurrence=recurrence.strip(),
            reminder_id=reminder_id,
        )

    def get_task(self, task_id: int) -> Task | None:
        conn = self._ensure_conn()
        row = conn.execute("SELECT * FROM tasks WHERE id = ?;", (int(task_id),)).fetchone()
        return self._row_to_task(row) if row is not None else None

    def get_task_by_reminder_id(self, reminder_id: int) -> Task | None:
        conn = self._ensure_conn()
        row = conn.execute(
            "SELECT * FROM tasks WHERE reminder_id = ? LIMIT 1;",
            (int(reminder_id),),
        ).fetchone()
        return self._row_to_task(row) if row is not None else None

    def list_tasks(
        self,
        *,
        include_done: bool = True,
        list_name: str = "",
        limit: int = 500,
    ) -> list[Task]:
        conn = self._ensure_conn()
        clauses: list[str] = []
        params: list[Any] = []
        if not include_done:
            clauses.append("done = 0")
        if list_name.strip():
            clauses.append("LOWER(list_name) = ?")
            params.append(list_name.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM tasks
            {where}
            ORDER BY done ASC,
                     CASE WHEN due_at IS NULL THEN 1 ELSE 0 END ASC,
                     due_at ASC,
                     priority ASC,
                     id ASC
            LIMIT ?;
        """
        params.append(max(1, int(limit)))
        rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_task(r) for r in rows]

    def list_due_today_and_overdue(
        self,
        now: datetime | None = None,
    ) -> tuple[list[Task], list[Task]]:
        """Return ``(due_today, overdue)`` lists of incomplete tasks relative to ``now``."""
        ref = now or datetime.now()
        today = ref.date()
        due_today: list[Task] = []
        overdue: list[Task] = []
        for task in self.list_tasks(include_done=False):
            if task.due_at is None:
                continue
            due_cmp = task.due_at
            if due_cmp.tzinfo is None and ref.tzinfo is not None:
                due_cmp = due_cmp.replace(tzinfo=ref.tzinfo)
            elif due_cmp.tzinfo is not None and ref.tzinfo is None:
                due_cmp = due_cmp.replace(tzinfo=None)
            due_day = due_cmp.date()
            if due_day < today or due_cmp < ref:
                overdue.append(task)
            elif due_day == today:
                due_today.append(task)
        return due_today, overdue

    def count_due_today_and_overdue(self, now: datetime | None = None) -> tuple[int, int]:
        """Return ``(due_today_count, overdue_count)`` without including duplicates."""
        due_today, overdue = self.list_due_today_and_overdue(now)
        return len(due_today), len(overdue)

    def count_tasks_for_today_badge(self, now: datetime | None = None) -> int:
        """Return total incomplete tasks due today or overdue for header/greeting counters."""
        due_today, overdue = self.list_due_today_and_overdue(now)
        return len(due_today) + len(overdue)

    def has_open_tasks_for_day(self, day: date) -> bool:
        """Return True if any open task is due on ``day``."""
        for task in self.list_tasks(include_done=False):
            if task.due_at is not None and task.due_at.date() <= day:
                return True
        return False

    def update_task(self, task: Task) -> bool:
        if task.id is None:
            return False
        conn = self._ensure_conn()
        cur = conn.execute(
            """
            UPDATE tasks
            SET title = ?, done = ?, due_at = ?, priority = ?, list_name = ?,
                completed_at = ?, recurrence = ?, reminder_id = ?
            WHERE id = ?;
            """,
            (
                " ".join(task.title.strip().split()),
                1 if task.done else 0,
                _dt_to_str(task.due_at.replace(microsecond=0) if task.due_at else None),
                max(1, min(3, int(task.priority))),
                task.list_name.strip() or "Inbox",
                _dt_to_str(task.completed_at.replace(microsecond=0) if task.completed_at else None),
                task.recurrence.strip(),
                task.reminder_id,
                int(task.id),
            ),
        )
        conn.commit()
        return cur.rowcount > 0

    def delete_task(self, task_id: int) -> bool:
        conn = self._ensure_conn()
        cur = conn.execute("DELETE FROM tasks WHERE id = ?;", (int(task_id),))
        conn.commit()
        return cur.rowcount > 0

    # ── Notes ───────────────────────────────────────────────────────────────────

    def add_note(
        self,
        title: str,
        *,
        body: str = "",
        tags: list[str] | tuple[str, ...] | None = None,
        now: datetime | None = None,
    ) -> Note:
        clean_title = " ".join(title.strip().split())
        if not clean_title:
            raise ValueError("Note title must not be empty.")
        clean_body = body.strip()
        norm_tags = _normalize_tags(tags)
        tags_str = ", ".join(norm_tags)
        ts = (now or datetime.now(timezone.utc)).replace(microsecond=0)
        ts_iso = ts.isoformat()

        conn = self._ensure_conn()
        cur = conn.execute(
            """
            INSERT INTO notes (title, body, tags, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (clean_title, clean_body, tags_str, ts_iso, ts_iso),
        )
        conn.commit()
        return Note(
            id=int(cur.lastrowid),
            title=clean_title,
            body=clean_body,
            tags=norm_tags,
            created_at=ts,
            updated_at=ts,
        )

    def get_note(self, note_id: int) -> Note | None:
        conn = self._ensure_conn()
        row = conn.execute("SELECT * FROM notes WHERE id = ?;", (int(note_id),)).fetchone()
        return self._row_to_note(row) if row is not None else None

    def list_notes(self, *, query: str = "", limit: int = 500) -> list[Note]:
        if query.strip():
            return self.search_notes(query, limit=limit)
        conn = self._ensure_conn()
        rows = conn.execute(
            "SELECT * FROM notes ORDER BY updated_at DESC, id DESC LIMIT ?;",
            (max(1, int(limit)),),
        ).fetchall()
        return [self._row_to_note(r) for r in rows]

    def search_notes(self, query: str, *, limit: int = 20) -> list[Note]:
        conn = self._ensure_conn()
        fts_expr = _sanitize_fts_query(query)
        if not fts_expr:
            cleaned = query.strip()
            if not cleaned:
                return self.list_notes(limit=limit)
            like = f"%{cleaned}%"
            rows = conn.execute(
                """
                SELECT * FROM notes
                WHERE title LIKE ? OR body LIKE ? OR tags LIKE ?
                ORDER BY updated_at DESC, id DESC
                LIMIT ?;
                """,
                (like, like, like, max(1, int(limit))),
            ).fetchall()
            return [self._row_to_note(r) for r in rows]

        rows = conn.execute(
            """
            SELECT n.*, bm25(notes_fts) AS rank
            FROM notes_fts
            JOIN notes n ON n.id = notes_fts.rowid
            WHERE notes_fts MATCH ?
            ORDER BY rank ASC, n.updated_at DESC
            LIMIT ?;
            """,
            (fts_expr, max(1, int(limit))),
        ).fetchall()
        return [self._row_to_note(r) for r in rows]

    def update_note(
        self,
        note_id: int,
        *,
        title: str | None = None,
        body: str | None = None,
        tags: list[str] | tuple[str, ...] | None = None,
        now: datetime | None = None,
    ) -> bool:
        existing = self.get_note(note_id)
        if existing is None:
            return False
        new_title = " ".join(title.strip().split()) if title is not None else existing.title
        new_body = body.strip() if body is not None else existing.body
        new_tags = _normalize_tags(tags) if tags is not None else existing.tags
        ts = (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
        conn = self._ensure_conn()
        cur = conn.execute(
            """
            UPDATE notes
            SET title = ?, body = ?, tags = ?, updated_at = ?
            WHERE id = ?;
            """,
            (new_title, new_body, ", ".join(new_tags), ts, int(note_id)),
        )
        conn.commit()
        return cur.rowcount > 0

    def delete_note(self, note_id: int) -> bool:
        conn = self._ensure_conn()
        cur = conn.execute("DELETE FROM notes WHERE id = ?;", (int(note_id),))
        conn.commit()
        return cur.rowcount > 0

    # ── Export ──────────────────────────────────────────────────────────────────

    def export_json(self) -> dict[str, Any]:
        tasks = self.list_tasks(include_done=True, limit=10_000)
        notes = self.list_notes(limit=10_000)
        return {
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "done": t.done,
                    "due_at": _dt_to_str(t.due_at),
                    "priority": t.priority,
                    "list_name": t.list_name,
                    "recurrence": t.recurrence,
                    "created_at": _dt_to_str(t.created_at),
                    "completed_at": _dt_to_str(t.completed_at),
                }
                for t in tasks
            ],
            "notes": [
                {
                    "id": n.id,
                    "title": n.title,
                    "body": n.body,
                    "tags": list(n.tags),
                    "created_at": _dt_to_str(n.created_at),
                    "updated_at": _dt_to_str(n.updated_at),
                }
                for n in notes
            ],
        }

    def export_markdown(self) -> str:
        tasks = self.list_tasks(include_done=True, limit=10_000)
        notes = self.list_notes(limit=10_000)
        lines: list[str] = ["# Friday Tasks & Notes", "", "## Tasks"]
        if not tasks:
            lines.append("_No tasks._")
        else:
            for t in tasks:
                box = "x" if t.done else " "
                meta: list[str] = []
                if t.list_name and t.list_name != "Inbox":
                    meta.append(f"list: {t.list_name}")
                if t.due_at is not None:
                    meta.append(f"due: {t.due_at.strftime('%Y-%m-%d %H:%M')}")
                if t.recurrence:
                    meta.append(f"repeat: {t.recurrence}")
                suffix = f" ({', '.join(meta)})" if meta else ""
                lines.append(f"- [{box}] #{t.id} {t.title}{suffix}")
        lines.extend(["", "## Notes"])
        if not notes:
            lines.append("_No notes._")
        else:
            for n in notes:
                tag_str = f" _[{', '.join(n.tags)}]_" if n.tags else ""
                lines.append(f"### #{n.id} {n.title}{tag_str}")
                if n.body:
                    lines.append(n.body)
                lines.append("")
        return "\n".join(lines).rstrip() + "\n"
