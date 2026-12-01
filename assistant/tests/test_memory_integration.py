"""End-to-end multi-session memory integration and compact MemoryView UI tests."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence

import pytest
from PySide6.QtWidgets import QApplication

from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig, MemorySection
from friday.core.memory_manager import MemoryManager
from friday.desktop.memory_view import MemoryView
from friday.desktop.theme import DARK_PALETTE, PanelMetrics
from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.interfaces.memory import MemoryRecord
from friday.plugins.memory.sqlite_store import SQLiteMemoryStore


class _RecordingBackend(LLMBackend):
    def __init__(self, reply_text: str = "Here you go.", extraction_json: str = "[]") -> None:
        self.reply_text = reply_text
        self.extraction_json = extraction_json
        self.recorded_prompts: list[list[ChatMessage]] = []

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        copied = list(messages)
        self.recorded_prompts.append(copied)
        joined = "\n".join(m.content for m in copied)
        if "Extract up to 5 durable user facts" in joined:
            yield self.extraction_json
        else:
            yield self.reply_text

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_multi_session_memory_across_chat_engines(tmp_path) -> None:
    db_path = tmp_path / "friday_memory.db"
    cfg = AssistantConfig(
        memory=MemorySection(
            enabled=True,
            max_retrieved=3,
            token_budget=250,
            extract_on_exit=True,
            min_score=0.0,
        )
    )

    # Session 1: user chats, then app quits -> single extraction call writes durable preference
    store1 = SQLiteMemoryStore(db_path)
    backend1 = _RecordingBackend(
        reply_text="Sounds great!",
        extraction_json='[{"text": "User favorite editor is Neovim", "category": "preference"}]',
    )
    mgr1 = MemoryManager(store1, cfg.memory)
    engine1 = ChatEngine(backend1, config=cfg, memory_manager=mgr1)

    events1 = [ev async for ev in engine1.send_message("My favorite editor is Neovim and I code in Python.")]
    assert events1[-1].type == "done"
    extracted = await engine1.extract_session_memories()
    assert extracted == 1
    store1.close()

    # Session 2: fresh store + fresh ChatEngine retrieves persisted memory for related query
    store2 = SQLiteMemoryStore(db_path)
    backend2 = _RecordingBackend(reply_text="You prefer Neovim!")
    mgr2 = MemoryManager(store2, cfg.memory)
    engine2 = ChatEngine(backend2, config=cfg, memory_manager=mgr2)

    try:
        # Small talk does NOT inject memories or trigger LLM
        sm_events = [ev async for ev in engine2.send_message("hi")]
        assert sm_events[-1].data.get("smalltalk") is True
        assert backend2.recorded_prompts == []

        # Related query injects Neovim preference into system context
        q_events = [ev async for ev in engine2.send_message("Which editor do I prefer?")]
        assert q_events[-1].type == "done"
        assert len(backend2.recorded_prompts) == 1
        system_msgs = [m.content for m in backend2.recorded_prompts[0] if m.role == "system"]
        assert any("User favorite editor is Neovim" in msg for msg in system_msgs)

        # Explicit command works rule-based without hitting backend2 again
        cmd_events = [ev async for ev in engine2.send_message("what do you remember about me?")]
        assert cmd_events[-1].data.get("memory_command") is True
        assert "Neovim" in cmd_events[-1].data.get("reply", "")
        assert len(backend2.recorded_prompts) == 1
    finally:
        store2.close()


def test_memory_view_compact_ui_actions(tmp_path) -> None:
    qt_app = QApplication.instance() or QApplication([])
    palette = DARK_PALETTE
    metrics = PanelMetrics.from_config(font_size=12, scale=1.0)
    view = MemoryView(palette, metrics=metrics)
    view.resize(284, 340)

    seen_visible: list[bool] = []
    toggled: list[bool] = []
    deleted_ids: list[int] = []
    searches: list[str] = []

    view.visibility_changed.connect(seen_visible.append)
    view.enabled_toggled.connect(toggled.append)
    view.delete_requested.connect(deleted_ids.append)
    view.search_changed.connect(searches.append)

    view.show()
    qt_app.processEvents()
    assert seen_visible == [True]

    records = [
        MemoryRecord(id=1, text="Prefers espresso", category="preference", source="explicit"),
        MemoryRecord(id=2, text="Lives in Bengaluru", category="fact", source="extracted"),
    ]
    view.set_memories(records)
    assert "2 items" in view._count_lbl.text()

    view._search_edit.setText("espresso")
    assert searches[-1] == "espresso"

    view._enabled_chk.setChecked(False)
    assert toggled == [False]

    # Verify DB export payload structure matches UI action expectation
    store = SQLiteMemoryStore(tmp_path / "ui.db")
    try:
        store.add("Prefers espresso", category="preference", source="manual")
        export_path = tmp_path / "export.json"
        export_path.write_text(json.dumps(store.export(), indent=2), encoding="utf-8")
        loaded = json.loads(export_path.read_text(encoding="utf-8"))
        assert len(loaded) == 1
        assert loaded[0]["text"] == "Prefers espresso"
    finally:
        store.close()

    view.hide()
    qt_app.processEvents()
    assert seen_visible == [True, False]
