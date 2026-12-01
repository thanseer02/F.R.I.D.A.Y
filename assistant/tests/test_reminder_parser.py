"""Unit tests for rule-based reminder parser and zero-LLM ChatEngine integration."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import pytest

from friday.interfaces.llm import ChatMessage, LLMBackend
from friday.core.chat_engine import ChatEngine
from friday.core.config import AssistantConfig, WellnessSection
from friday.core.reminders.parser import execute_reminder_command, parse_reminder_command
from friday.core.reminders.store import ReminderStore


@pytest.mark.parametrize(
    ("phrase", "expected_action"),
    [
        ("Remind me to drink water every 2 hours", "create_interval"),
        ("Please remind me to stretch every 45 minutes", "create_interval"),
        ("Set a reminder to rest my eyes every 30 mins", "create_interval"),
        ("Remind me to check posture every 1 hour on weekdays", "create_interval"),
        ("Remind me to stretch at 4pm", "create_fixed"),
        ("Remind me to take a walk at 16:30", "create_fixed"),
        ("Set a reminder to drink water at 9:15 am", "create_fixed"),
        ("Remind me to wrap up at 8pm", "create_fixed"),
        ("Remind me to stand up every 20m", "create_interval"),
        ("Remind me in 15 minutes to grab water", "create_one_off"),
        ("Please remind me to stand up in 2 hours", "create_one_off"),
        ("Remind me tomorrow at 10am to refill my bottle", "create_one_off"),
        ("List reminders", "list"),
        ("Show my reminders", "list"),
        ("What are my reminders?", "list"),
        ("Pause reminders for 2 hours", "pause"),
        ("Mute reminders for 30 minutes", "pause"),
        ("Pause reminders until tomorrow", "pause"),
        ("Resume reminders", "resume"),
        ("Unpause reminders", "resume"),
        ("Delete reminder #3", "delete"),
        ("Cancel reminder 12", "delete"),
    ],
)
def test_parser_matches_20_plus_phrases(phrase: str, expected_action: str) -> None:
    now = datetime(2026, 6, 10, 14, 0)
    cmd = parse_reminder_command(phrase, now=now)
    assert cmd is not None
    assert cmd.action == expected_action


def test_parser_details_and_execution(tmp_path: Path) -> None:
    now = datetime(2026, 6, 10, 14, 0)
    cmd = parse_reminder_command("Remind me to stretch at 4:30 pm", now=now)
    assert cmd is not None
    assert cmd.time_hhmm == "16:30"
    assert cmd.category == "stretch"

    store = ReminderStore(tmp_path / "reminders.db")
    cfg = WellnessSection()
    store.initialize(cfg)
    before_count = len(store.list_reminders())

    reply = execute_reminder_command(cmd, store, cfg, now=now)
    assert "stretch" in reply.lower()
    assert len(store.list_reminders()) == before_count + 1

    # Pause / resume / delete execution
    pause_cmd = parse_reminder_command("Pause reminders for 2 hours", now=now)
    assert pause_cmd is not None
    pause_reply = execute_reminder_command(pause_cmd, store, cfg, now=now)
    assert "paused" in pause_reply.lower()
    assert store.get_meta("dnd_until") is not None

    resume_cmd = parse_reminder_command("Resume reminders", now=now)
    assert resume_cmd is not None
    execute_reminder_command(resume_cmd, store, cfg, now=now)
    assert store.get_meta("dnd_until") is None


@pytest.mark.parametrize(
    "non_command",
    [
        "Remind me why the sky is blue",
        "Remind me how async generators work in Python",
        "What is the weather in Tokyo?",
        "Should I drink water before sleeping?",
        "Tell me a joke about stretching",
        "Hello Friday",
    ],
)
def test_ambiguous_or_normal_questions_fall_through(non_command: str) -> None:
    assert parse_reminder_command(non_command) is None


class _ExplodingBackend(LLMBackend):
    async def chat(self, messages: list[ChatMessage], stream: bool = True):  # type: ignore[override]
        raise AssertionError("LLM backend must never be called for reminder commands")
        yield ""  # pragma: no cover

    async def unload(self) -> None:
        return None


@pytest.mark.asyncio
async def test_chat_engine_handles_reminder_without_llm_or_history(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.db")
    cfg = AssistantConfig()
    store.initialize(cfg.wellness)

    engine = ChatEngine(
        backend=_ExplodingBackend(),
        config=cfg,
        reminder_store=store,
    )
    events = [ev async for ev in engine.send_message("Remind me to drink water every 45 minutes")]
    types = [ev.type for ev in events]
    assert any(ev.type == "status" and ev.data.get("phase") == "reminder_command" for ev in events)
    assert "token" in types
    assert "done" in types
    assert "error" not in types

    # Only the system prompt should exist; reminders must never enter LLM conversation history.
    history = engine.get_history()
    assert [m for m in history if m.role != "system"] == []
