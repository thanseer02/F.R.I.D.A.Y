"""Offscreen Qt smoke test for DesktopController, widgets, and one fake chat turn."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from friday.core.config import AssistantConfig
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


def test_desktop_offscreen_smoke_chat_turn_and_close(tmp_path) -> None:
    qt_app = QApplication.instance() or QApplication([])
    backend = SmokeFakeBackend()
    controller = DesktopController(
        qt_app=qt_app,
        backend=backend,
        config=AssistantConfig(),
        position_file=tmp_path / "positions.json",
    )

    finished_turns: list[dict] = []
    controller.worker.turn_finished.connect(finished_turns.append)

    controller.worker.start()
    try:
        controller.character.show()
        controller.toggle_panel()
        assert controller.panel.isVisible()

        controller.panel.add_user_message("hi")
        controller.panel.set_streaming(True)
        controller._on_message_submitted("hi")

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

        controller.hide_all()
        assert controller.animator.paused is True
    finally:
        controller.shutdown()

    assert backend.unloaded is True
