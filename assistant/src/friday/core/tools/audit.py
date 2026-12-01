"""SQLite audit log for tool invocations (timestamp, tool, arguments, result, approved_by)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """Single logged tool execution or denial."""

    id: int
    timestamp: str
    tool: str
    arguments: str
    result: str
    approved_by: str


class ToolAuditLog:
    """Lazy WAL SQLite audit log for all tool calls."""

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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                tool TEXT NOT NULL,
                arguments TEXT NOT NULL,
                result TEXT NOT NULL,
                approved_by TEXT NOT NULL
            );
            """
        )
        conn.commit()
        self._conn = conn
        return conn

    def record(
        self,
        *,
        tool: str,
        arguments: dict[str, Any],
        result: str,
        approved_by: str,
    ) -> int:
        ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        args_json = json.dumps(arguments, ensure_ascii=False)
        conn = self._ensure_conn()
        cur = conn.execute(
            """
            INSERT INTO tool_audit (timestamp, tool, arguments, result, approved_by)
            VALUES (?, ?, ?, ?, ?);
            """,
            (ts, tool, args_json, result[:500], approved_by),
        )
        conn.commit()
        return int(cur.lastrowid)

    def list_recent(self, *, limit: int = 50) -> list[AuditEntry]:
        conn = self._ensure_conn()
        rows = conn.execute(
            "SELECT * FROM tool_audit ORDER BY id DESC LIMIT ?;",
            (max(1, int(limit)),),
        ).fetchall()
        return [
            AuditEntry(
                id=int(r["id"]),
                timestamp=str(r["timestamp"]),
                tool=str(r["tool"]),
                arguments=str(r["arguments"]),
                result=str(r["result"]),
                approved_by=str(r["approved_by"]),
            )
            for r in rows
        ]

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
