"""Offscreen Qt smoke test for DesktopController, greetings, chat turn, and goodbye."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import datetime
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from friday.core.config import AssistantConfig
from friday.core.reminders.models import FixedTimesSchedule, Reminder
from friday.core.session_state import load_session_state
from friday.desktop.animator import CharacterState
from friday.desktop.app import DesktopController
from friday.interfaces.llm import ChatMessage, LLMBackend


class SmokeFakeBackend(LLMBackend):
    def __init__(self) -> None:
        self.unloaded = False

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        stream: bool = True,
        *,
        temperature: float | None = None,
        num_predict: int | None = None,
        num_ctx: int | None = None,
    ) -> AsyncIterator[str]:
        for chunk in ("Hi ", "from ", "Friday!"):
            yield chunk

    async def unload(self) -> None:
        self.unloaded = True


def test_desktop_offscreen_smoke_greeting_chat_turn_and_goodbye(tmp_path) -> None:
    qt_app = QApplication.instance() or QApplication([])
    backend = SmokeFakeBackend()
    state_path = tmp_path / "session_state.json"

    controller = DesktopController(
        qt_app=qt_app,
        backend=backend,
        config=AssistantConfig(),
        position_file=tmp_path / "positions.json",
        session_state_path=state_path,
        reminder_db_path=tmp_path / "reminders.db",
    )

    finished_turns: list[dict] = []
    controller.worker.turn_finished.connect(finished_turns.append)

    controller.worker.start()
    try:
        controller.character.show()
        greeting = controller.greeting_controller.trigger_startup_greeting()
        assert greeting is not None
        assert controller.animator.state == CharacterState.WAVE
        assert controller.bubble.isVisible()
        assert controller.panel._chips_wrap.isHidden() is False
        # UI greeting is NOT added to LLM conversation history
        assert len(controller.worker.engine.get_history()) == 1

        controller.toggle_panel()
        assert controller.panel.isVisible()

        controller.panel.add_user_message("explain gravity")
        controller.panel.set_streaming(True)
        controller._on_message_submitted("explain gravity")

        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(10)
        poll.timeout.connect(lambda: loop.quit() if finished_turns else None)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        poll.start()
        timeout.start(3000)
        if not finished_turns:
            loop.exec()
        poll.stop()
        timeout.stop()
        QCoreApplication.processEvents()

        assert len(finished_turns) == 1
        assert controller.animator.state in {CharacterState.HAPPY, CharacterState.IDLE}
        assert "Hi from Friday!" in controller.panel._chat_view.toPlainText()

        # Trigger goodbye wave & bubble and persist session_state
        completed = []
        controller.character.show()
        controller.greeting_controller.trigger_goodbye(lambda: completed.append(True))
        assert controller.animator.state == CharacterState.WAVE
        assert controller.bubble.isVisible()
        assert load_session_state(state_path).first_run is False

        controller.hide_all()
        assert controller.animator.paused is True
    finally:
        controller.shutdown()

    assert backend.unloaded is True


def test_desktop_offscreen_smoke_wellness_reminder_flow(tmp_path) -> None:
    qt_app = QApplication.instance() or QApplication([])
    backend = SmokeFakeBackend()
    cfg = AssistantConfig()
    cfg.wellness.jitter_minutes = 0
    cfg.wellness.os_notifications = False

    controller = DesktopController(
        qt_app=qt_app,
        backend=backend,
        config=cfg,
        position_file=tmp_path / "positions.json",
        session_state_path=tmp_path / "session_state.json",
        reminder_db_path=tmp_path / "reminders.db",
    )

    clock_box = [datetime(2026, 6, 10, 9, 25)]
    controller.reminder_controller._clock = lambda: clock_box[0]

    try:
        controller.character.show()
        controller.reminder_store.initialize(cfg.wellness)
        # Ensure an explicit water reminder at 09:30 is due next
        controller.reminder_store.add_reminder(
            Reminder(
                id=None,
                kind="water",
                title="Drink a fresh glass of water",
                schedule=FixedTimesSchedule(times=("09:30",)),
                category="water",
            )
        )
        controller.reminder_controller.start()
        assert controller.reminder_controller.is_timer_active() is True
        due_at = controller.reminder_controller._armed_due_at
        assert due_at is not None

        # Advance fake clock to due_at and trigger wake/due check
        clock_box[0] = due_at
        controller.reminder_controller.on_system_resume_or_active()
        QCoreApplication.processEvents()

        assert controller.reminder_card.isVisible() is True
        assert controller.reminder_card._primary_btn.text() == "I drank"

        # Click "I drank" -> increments water count and rearms next single-shot timer
        controller.reminder_card._primary_btn.click()
        QCoreApplication.processEvents()

        progress = controller.reminder_store.get_water_today(clock_box[0].date(), default_goal=cfg.wellness.water_goal)
        assert progress.glasses == 1
        assert controller.reminder_card.isVisible() is False
        assert controller.reminder_controller.is_timer_active() is True
        assert controller.reminder_controller._armed_due_at is not None
        assert controller.reminder_controller._armed_due_at > clock_box[0]
    finally:
        controller.shutdown()
