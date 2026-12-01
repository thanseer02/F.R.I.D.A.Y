"""SQLite + FTS5 local memory store with lazy WAL connection and schema migrations."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any

from friday.interfaces.memory import MemoryRecord, MemoryStore

CURRENT_SCHEMA_VERSION = 1

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "friday",
        "from",
        "have",
        "hello",
        "hey",
        "hi",
        "how",
        "i",
        "in",
        "is",
        "it",
        "know",
        "me",
        "my",
        "of",
        "on",
        "or",
        "please",
        "remember",
        "should",
        "so",
        "tell",
        "that",
        "the",
        "this",
        "to",
        "use",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
        "would",
        "you",
        "your",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sanitize_fts_tokens(query: str) -> list[str]:
    """Extract safe alphanumeric FTS5 query tokens ignoring punctuation and stopwords."""
    raw = [t.lower() for t in _TOKEN_RE.findall(query)]
    filtered = [t for t in raw if len(t) >= 2 and t not in _STOPWORDS]
    if not filtered:
        filtered = [t for t in raw if len(t) >= 2]
    # Deduplicate preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for tok in filtered:
        if tok not in seen:
            seen.add(tok)
            unique.append(tok)
    return unique[:12]


def build_fts_match_expression(tokens: list[str]) -> str:
    """Build a strictly escaped FTS5 OR expression from sanitized tokens."""
    return " OR ".join(f'"{tok}"' for tok in tokens)


class SQLiteMemoryStore(MemoryStore):
    """Persistent SQLite FTS5 memory backend with lazy connection and WAL mode."""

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
        self._migrate(conn)
        self._conn = conn
        return conn

    def _migrate(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        current_ver = int(row["v"]) if row and row["v"] is not None else 0
        if current_ver >= CURRENT_SCHEMA_VERSION:
            return

        if current_ver < 1:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL UNIQUE,
                    category TEXT NOT NULL DEFAULT 'general',
                    source TEXT NOT NULL DEFAULT 'extracted',
                    created_at TEXT NOT NULL,
                    last_used_at TEXT
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    text,
                    category,
                    content='memories',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, text, category)
                    VALUES (new.id, new.text, new.category);
                END;

                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, text, category)
                    VALUES ('delete', old.id, old.text, old.category);
                END;

                CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, text, category)
                    VALUES ('delete', old.id, old.text, old.category);
                    INSERT INTO memories_fts(rowid, text, category)
                    VALUES (new.id, new.text, new.category);
                END;

                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    summary TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR REPLACE INTO schema_version(version, applied_at) VALUES (?, ?)",
                (1, _utc_now_iso()),
            )
            conn.commit()

    @staticmethod
    def _row_to_record(row: sqlite3.Row, *, score: float = 1.0) -> MemoryRecord:
        return MemoryRecord(
            id=int(row["id"]),
            text=str(row["text"]),
            category=str(row["category"]),
            source=str(row["source"]),
            created_at=str(row["created_at"]),
            last_used_at=str(row["last_used_at"]) if row["last_used_at"] is not None else None,
            score=score,
        )

    def add(
        self,
        text: str,
        *,
        category: str = "general",
        source: str = "extracted",
    ) -> MemoryRecord:
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            raise ValueError("Memory text must not be empty.")
        cat = category.strip().lower() or "general"
        src = source.strip().lower() or "extracted"
        now = _utc_now_iso()

        conn = self._ensure_conn()
        try:
            cur = conn.execute(
                """
                INSERT INTO memories (text, category, source, created_at, last_used_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cleaned, cat, src, now, None),
            )
            conn.commit()
            return MemoryRecord(
                id=int(cur.lastrowid),
                text=cleaned,
                category=cat,
                source=src,
                created_at=now,
                last_used_at=None,
                score=1.0,
            )
        except sqlite3.IntegrityError:
            row = conn.execute(
                "SELECT id, text, category, source, created_at, last_used_at FROM memories WHERE text = ?",
                (cleaned,),
            ).fetchone()
            if row is not None:
                return self._row_to_record(row)
            raise

    def search(
        self,
        query: str,
        *,
        limit: int = 3,
        min_score: float = 0.3,
    ) -> list[MemoryRecord]:
        if limit <= 0:
            return []
        tokens = sanitize_fts_tokens(query)
        if not tokens:
            return []

        match_expr = build_fts_match_expression(tokens)
        conn = self._ensure_conn()
        # Fetch slightly more candidates than limit for accurate overlap+BM25 filtering
        cand_limit = max(limit * 4, 12)
        rows = conn.execute(
            """
            SELECT
                m.id,
                m.text,
                m.category,
                m.source,
                m.created_at,
                m.last_used_at,
                bm25(memories_fts) AS rank
            FROM memories_fts
            JOIN memories m ON m.id = memories_fts.rowid
            WHERE memories_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
            """,
            (match_expr, cand_limit),
        ).fetchall()

        results: list[MemoryRecord] = []
        token_set = set(tokens)
        matched_ids: list[int] = []
        for row in rows:
            raw_rank = float(row["rank"]) if row["rank"] is not None else 0.0
            bm25_mag = max(0.0, -raw_rank)
            bm25_score = bm25_mag / (1.0 + bm25_mag)

            doc_tokens = set(_TOKEN_RE.findall(str(row["text"]).lower()))
            overlap = len(token_set & doc_tokens) / max(1, len(token_set))
            score = round(0.55 * overlap + 0.45 * bm25_score, 4)

            if score >= min_score:
                rec = self._row_to_record(row, score=score)
                results.append(rec)
                matched_ids.append(rec.id)

        results.sort(key=lambda r: r.score, reverse=True)
        top = results[:limit]

        if top:
            now = _utc_now_iso()
            for rec in top:
                conn.execute(
                    "UPDATE memories SET last_used_at = ? WHERE id = ?",
                    (now, rec.id),
                )
            conn.commit()
        return top

    def list(
        self,
        limit: int = 100,
        *,
        query: str = "",
    ) -> list[MemoryRecord]:
        conn = self._ensure_conn()
        cleaned_q = query.strip()
        if cleaned_q:
            like = f"%{cleaned_q}%"
            rows = conn.execute(
                """
                SELECT id, text, category, source, created_at, last_used_at
                FROM memories
                WHERE text LIKE ? OR category LIKE ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (like, like, max(1, limit)),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, text, category, source, created_at, last_used_at
                FROM memories
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, limit),),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    def update(
        self,
        memory_id: int,
        text: str,
        *,
        category: str | None = None,
    ) -> bool:
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return False
        conn = self._ensure_conn()
        try:
            if category is not None:
                cur = conn.execute(
                    "UPDATE memories SET text = ?, category = ? WHERE id = ?",
                    (cleaned, category.strip().lower() or "general", memory_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE memories SET text = ? WHERE id = ?",
                    (cleaned, memory_id),
                )
            conn.commit()
            return cur.rowcount > 0
        except sqlite3.IntegrityError:
            return False

    def delete(self, memory_id: int) -> bool:
        conn = self._ensure_conn()
        cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        conn.commit()
        return cur.rowcount > 0

    def clear(self) -> int:
        conn = self._ensure_conn()
        cur = conn.execute("DELETE FROM memories")
        conn.commit()
        return int(cur.rowcount or 0)

    def export(self) -> list[dict[str, Any]]:
        conn = self._ensure_conn()
        rows = conn.execute(
            "SELECT id, text, category, source, created_at, last_used_at FROM memories ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]

    def record_conversation(self, started_at: str, summary: str) -> None:
        conn = self._ensure_conn()
        conn.execute(
            "INSERT INTO conversations (started_at, summary) VALUES (?, ?)",
            (started_at, summary),
        )
        conn.commit()

    def schema_version(self) -> int:
        """Return applied SQLite schema version."""
        conn = self._ensure_conn()
        row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        return int(row["v"]) if row and row["v"] is not None else 0

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None


def create_sqlite_memory_store(**kwargs: Any) -> SQLiteMemoryStore:
    """Factory entry point for lazy plugin instantiation."""
    db_path = kwargs.get("db_path")
    if db_path is None:
        from friday.platform.paths import get_app_paths

        db_path = get_app_paths("friday").data_dir / "friday_memory.db"
    return SQLiteMemoryStore(db_path=db_path)
