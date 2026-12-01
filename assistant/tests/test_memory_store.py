"""Tests for SQLiteMemoryStore: WAL mode, schema_version, CRUD, FTS5 sanitization, and 10k scale."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from friday.core.memory_manager import MemoryManager
from friday.plugins.memory.sqlite_store import SQLiteMemoryStore, sanitize_fts_tokens


def test_lazy_connection_wal_schema_and_close(tmp_path: Path) -> None:
    db_path = tmp_path / "memory.db"
    store = SQLiteMemoryStore(db_path)
    assert not db_path.exists()

    rec = store.add("User lives in Bengaluru", category="fact", source="explicit")
    assert rec is not None
    assert db_path.exists()
    assert store.schema_version() == 1

    conn = sqlite3.connect(str(db_path))
    mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    conn.close()
    assert str(mode).lower() == "wal"

    store.close()
    assert store._conn is None


def test_crud_dedup_export_clear_and_conversations(tmp_path: Path) -> None:
    store = SQLiteMemoryStore(tmp_path / "memory.db")
    try:
        r1 = store.add("Favorite language is Python", category="preference", source="explicit")
        assert r1 is not None

        # Exact duplicate rejected cleanly at DB level via UNIQUE constraint
        r1_dup = store.add("Favorite language is Python", category="preference", source="extracted")
        assert r1_dup is not None
        assert r1_dup.id == r1.id
        assert len(store.list()) == 1

        # Update & verify FTS index updates cleanly
        assert store.update(r1.id, "Favorite languages are Python and Rust")
        hits = store.search("Rust", limit=3, min_score=0.0)
        assert len(hits) == 1
        assert hits[0].id == r1.id
        assert store.list()[0].last_used_at is not None

        store.record_conversation("2026-12-01T10:00:00+00:00", "Discussed Python tooling")
        conv_rows = store._ensure_conn().execute(
            "SELECT started_at, summary FROM conversations;"
        ).fetchall()
        assert len(conv_rows) == 1
        assert conv_rows[0]["summary"] == "Discussed Python tooling"

        exported = store.export()
        assert len(exported) == 1
        assert exported[0]["text"] == "Favorite languages are Python and Rust"

        assert store.delete(r1.id)
        assert store.list() == []

        store.add("Prefers concise answers", category="preference", source="manual")
        assert store.clear() == 1
        assert store.list() == []
    finally:
        store.close()


def test_fts5_sanitization_and_sql_injection_safety(tmp_path: Path) -> None:
    assert sanitize_fts_tokens('C++ "(unclosed" foo:bar OR NOT *') == [
        "unclosed",
        "foo",
        "bar",
        "not",
    ]

    store = SQLiteMemoryStore(tmp_path / "memory.db")
    try:
        store.add("Codes in C++ and Python daily", category="work", source="explicit")
        store.add("SQL note: '; DROP TABLE memories; --", category="general", source="explicit")

        # Adversarial FTS punctuation must not raise OperationalError
        for raw_query in ['C++', '(unclosed', 'foo:bar*', 'OR AND NOT ""', "'; DROP TABLE memories; --"]:
            results = store.search(raw_query, limit=5, min_score=0.0)
            assert isinstance(results, list)

        c_hits = store.search("C++ Python", limit=3, min_score=0.0)
        assert any("Python" in rec.text for rec in c_hits)
        assert len(store.list()) == 2
    finally:
        store.close()


def test_10000_memories_benchmark_and_file_size(tmp_path: Path) -> None:
    db_path = tmp_path / "scale.db"
    store = SQLiteMemoryStore(db_path)
    try:
        conn = store._ensure_conn()
        rows = [
            (
                f"Project memory note {i}: component alpha_{i % 200} uses profile p_{i % 50}",
                "fact",
                "extracted",
                "2026-12-01T00:00:00+00:00",
            )
            for i in range(9999)
        ]
        rows.append(
            (
                "User prefers Neovim dark colorscheme gruvbox for coding",
                "preference",
                "explicit",
                "2026-12-01T00:00:00+00:00",
            )
        )
        with conn:
            conn.executemany(
                "INSERT INTO memories (text, category, source, created_at) VALUES (?, ?, ?, ?);",
                rows,
            )

        assert len(store.list(limit=20000)) == 10000

        t0 = time.perf_counter()
        hits = store.search("Neovim gruvbox colorscheme", limit=3, min_score=0.1)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert any("Neovim" in rec.text for rec in hits)
        assert elapsed_ms < 100.0, f"FTS5 query took {elapsed_ms:.2f} ms"
        # Ensure manager dedup also stays fast and accurate
        mgr = MemoryManager(store)
        assert mgr.retrieve("Which Neovim colorscheme do I like?")
    finally:
        store.close()
    assert db_path.stat().st_size < 10 * 1024 * 1024
