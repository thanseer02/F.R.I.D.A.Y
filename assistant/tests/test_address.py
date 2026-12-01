"""Unit and integration tests for AddressBook rotation, formatting, persistence, and LLM turns."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime
import os
from pathlib import Path
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from friday.core.address import AddressBook
from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig
from friday.core.greetings import smalltalk_reply, startup_greeting
from friday.core.reminders.tips import friendly_message_for_reminder
from friday.core.session_state import SessionState, load_session_state, save_session_state
from friday.interfaces.llm import ChatMessage, LLMBackend


def test_round_robin_across_restarts(tmp_path: Path) -> None:
    state_path = tmp_path / "session_state.json"

    ab1 = AddressBook(["boss", "sir", "tans"], mode="round_robin", frequency="always")
    assert ab1.next_name() == "boss"
    assert ab1.next_name() == "sir"

    save_session_state(
        state_path,
        SessionState(
            first_run=False,
            address_last_index=ab1.last_index,
            address_last_name=ab1.last_name,
        ),
    )

    loaded = load_session_state(state_path)
    assert loaded.address_last_index == 1
    assert loaded.address_last_name == "sir"

    ab2 = AddressBook(
        ["boss", "sir", "tans"],
        mode="round_robin",
        last_index=loaded.address_last_index,
        last_name=loaded.address_last_name,
        frequency="always",
    )
    assert ab2.next_name() == "tans"
    assert ab2.next_name() == "boss"


def test_random_no_repeat_never_repeats_1000_draws() -> None:
    ab = AddressBook(["boss", "sir", "tans"], mode="random_no_repeat", rng=random.Random(42))
    prev = ab.next_name()
    for _ in range(1000):
        cur = ab.next_name()
        assert cur != prev
        assert cur in {"boss", "sir", "tans"}
        prev = cur


def test_capitalization_start_vs_middle_and_empty_fallback() -> None:
    ab = AddressBook(["boss"], mode="round_robin", frequency="always")
    assert ab.format("{name}, good morning!") == "Boss, good morning!"
    assert ab.format("Right away, of course, {name}.") == "Right away, of course, boss."
    assert ab.format("Static message with no placeholder.") == "Static message with no placeholder."
    assert ab.format("{name}, one {name} max.") == "Boss, one max."

    empty = AddressBook([], frequency="always")
    assert empty.next_name() == ""
    assert empty.format("{name}, good morning!") == "Good morning!"
    assert empty.format("Good morning, {name}!") == "Good morning!"
    assert empty.format("Sorry {name}, Ollama isn't running.") == "Sorry, Ollama isn't running."


def test_frequency_modes_seeded() -> None:
    always = AddressBook(["boss", "sir"], frequency="always", rng=random.Random(1))
    assert sum(1 for _ in range(200) if always.should_use_name()) == 200

    never = AddressBook(["boss", "sir"], frequency="never", rng=random.Random(1))
    assert sum(1 for _ in range(200) if never.should_use_name()) == 0
    assert never.build_llm_address_instruction() == ""

    often = AddressBook(["boss", "sir"], frequency="often", rng=random.Random(11))
    often_rate = sum(1 for _ in range(1000) if often.should_use_name()) / 1000.0
    assert 0.60 <= often_rate <= 0.74  # ~2/3

    rarely = AddressBook(["boss", "sir"], frequency="rarely", rng=random.Random(11))
    rarely_rate = sum(1 for _ in range(1000) if rarely.should_use_name()) / 1000.0
    assert 0.19 <= rarely_rate <= 0.31  # ~1/4


def test_system_prompt_instruction_token_budget_and_allowed_name() -> None:
    ab = AddressBook(["boss", "sir", "tans"], mode="round_robin", frequency="often")
    instr = ab.build_llm_address_instruction()
    assert len(instr.split()) < 60
    assert "boss, sir, or tans" in instr
    assert "use: boss." in instr


class _CaptureBackend(LLMBackend):
    def __init__(self) -> None:
        self.captured_system_prompts: list[str] = []

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        self.captured_system_prompts.append(messages[0].content)
        yield "Here is the answer."

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_shared_rotation_across_greeting_smalltalk_reminder_and_llm() -> None:
    ab = AddressBook(["boss", "sir", "tans"], mode="round_robin", frequency="always")
    now = datetime(2026, 6, 10, 10, 0)

    # 1. Greeting -> boss
    greet = startup_greeting(now=now, first_run=False, last_seen=now, address_book=ab)
    assert "boss" in greet.text.lower()

    # 2. Small talk -> sir (only pick a template containing {name}; ensure test works across variants)
    st = smalltalk_reply("how are you?", now=now, address_book=ab, rng=random.Random(0))
    assert st is not None
    seen_after_st = ab.last_name
    assert seen_after_st in {"sir", "boss"}

    # Reset deterministic sequence check across reminder & LLM turn
    ab2 = AddressBook(["boss", "sir", "tans"], mode="round_robin", frequency="always")
    greet2 = startup_greeting(now=now, first_run=True, address_book=ab2)
    assert "boss" in greet2.text.lower()

    st2 = smalltalk_reply("thanks", now=now, address_book=ab2, rng=random.Random(1))
    assert st2 is not None and "sir" in st2.lower()

    rem_msg = friendly_message_for_reminder("water", "Water", address_book=ab2, rng=random.Random(0))
    assert "tans" in rem_msg.lower()

    backend = _CaptureBackend()
    cfg = AssistantConfig()
    cfg.persona.address_names = ["boss", "sir", "tans"]
    cfg.persona.address_mode = "round_robin"
    cfg.persona.address_frequency = "always"
    engine = ChatEngine(backend=backend, config=cfg, address_book=ab2)
    _ = [ev async for ev in engine.send_message("Explain TCP handshakes", web_search=False)]
    assert len(backend.captured_system_prompts) == 1
    # Loops cleanly back to "boss" on the LLM turn
    assert "use: boss." in backend.captured_system_prompts[0]
    # Base stored conversation system prompt stays clean (no turn name appended permanently)
    assert "This turn, if you use a name" not in engine.get_history()[0].content


def test_settings_view_updates_address_book_immediately() -> None:
    from PySide6.QtWidgets import QApplication
    from friday.desktop.settings_view import SettingsView
    from friday.desktop.theme import DARK_PALETTE

    QApplication.instance() or QApplication([])
    ab = AddressBook(["boss", "sir", "tans"], mode="random_no_repeat", frequency="often")
    view = SettingsView(DARK_PALETTE)
    view.address_settings_changed.connect(
        lambda names, mode, freq: ab.configure(names=names, mode=mode, frequency=freq)
    )
    view._names_edit.setText("chief, captain")
    view._names_edit.textEdited.emit("chief, captain")
    view._mode_combo.setCurrentIndex(0)  # round_robin
    view._freq_combo.setCurrentIndex(3)  # never

    assert ab.names == ["chief", "captain"]
    assert ab.mode == "round_robin"
    assert ab.frequency == "never"


class _MissingModelBackend(LLMBackend):
    async def chat(self, messages: Sequence[ChatMessage], stream: bool = True, **kwargs):
        raise RuntimeError("model 'llama3.2:3b' not found (status code: 404)")
        yield ""  # pragma: no cover

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_chat_engine_reports_missing_model_instead_of_offline() -> None:
    cfg = AssistantConfig()
    ab = AddressBook(["boss"], frequency="always")
    engine = ChatEngine(backend=_MissingModelBackend(), config=cfg, address_book=ab)
    events = [ev async for ev in engine.send_message("Explain gravity", web_search=False)]
    err_ev = [ev for ev in events if ev.type == "error"][0]
    assert "ollama pull" in err_ev.data["message"].lower()
    assert "isn't running" not in err_ev.data["message"].lower()
