"""Desktop greeting controller: startup wave/bubble/panel greeting & quit goodbye."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from friday.core.address import AddressBook
from friday.core.config import AssistantConfig
from friday.core.greetings import (
    Greeting,
    goodbye_message,
    startup_greeting,
)
from friday.core.session_state import SessionState, load_session_state, save_session_state
from friday.desktop.animator import CharacterState
from friday.desktop.bubble import SpeechBubble
from friday.desktop.character import CharacterWidget
from friday.desktop.chat_panel import ChatPanel


class GreetingController(QObject):
    """Coordinates startup greeting, goodbye bubble, and tiny session_state persistence."""

    briefing_auto_requested = Signal()

    def __init__(
        self,
        *,
        config: AssistantConfig,
        character: CharacterWidget,
        panel: ChatPanel,
        bubble: SpeechBubble,
        session_state_path: Path,
        address_book: AddressBook | None = None,
        task_summary_fn: Callable[[datetime], int] | None = None,
        briefing_skipped_fn: Callable[[], bool] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._character = character
        self._panel = panel
        self._bubble = bubble
        self._state_path = session_state_path
        self._task_summary_fn = task_summary_fn
        self._briefing_skipped_fn = briefing_skipped_fn
        self._state: SessionState = load_session_state(session_state_path)
        self._address_book = address_book or AddressBook(
            names=config.persona.resolved_address_names(),
            mode=config.persona.address_mode,
            last_index=self._state.address_last_index,
            last_name=self._state.address_last_name,
            frequency=config.persona.address_frequency,
        )
        self._last_variant_id: str | None = self._state.last_greeting_variant
        self._goodbye_started = False

        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.setInterval(500)
        self._startup_timer.timeout.connect(self.trigger_startup_greeting)

        self._quit_timer = QTimer(self)
        self._quit_timer.setSingleShot(True)
        self._quit_timer.setInterval(1200)

    def schedule_startup_greeting(self) -> None:
        """Schedule the startup greeting 500 ms after the character window is visible."""
        if (
            self._config.greetings.enabled
            and self._config.greetings.on_start
            and self._config.desktop.greet_on_start
        ):
            self._startup_timer.start()

    def trigger_startup_greeting(self, now: datetime | None = None) -> Greeting | None:
        """Show startup greeting in bubble & panel (UI-only) and play wave animation."""
        if not (
            self._config.greetings.enabled
            and self._config.greetings.on_start
            and self._config.desktop.greet_on_start
        ):
            return None

        now_dt = now or datetime.now()
        greeting = startup_greeting(
            now=now_dt,
            last_seen=self._state.last_seen,
            first_run=self._state.first_run,
            last_variant=self._state.last_greeting_variant,
            suggestions=self._config.greetings.suggestions,
            returning_after_days=self._config.greetings.returning_after_days,
            persona_name=self._config.persona.name,
            address_book=self._address_book,
        )
        self._last_variant_id = greeting.variant_id

        display_text = greeting.text
        suggestions = list(greeting.suggestions)
        task_chip_label: str | None = None
        briefing_chip_label: str | None = None
        special_chips: list[str] = []
        if self._config.tasks.enabled and self._task_summary_fn is not None:
            try:
                due_count = int(self._task_summary_fn(now_dt))
            except Exception:
                due_count = 0
            if due_count > 0:
                noun = "task" if due_count == 1 else "tasks"
                task_line = self._address_book.format(f"You have {due_count} {noun} today, {{name}}.")
                display_text = f"{display_text} {task_line}".strip()
                task_chip_label = f"Tasks ({due_count})"
                special_chips.append(task_chip_label)

        skipped_today = False
        if self._briefing_skipped_fn is not None:
            try:
                skipped_today = bool(self._briefing_skipped_fn())
            except Exception:
                skipped_today = False

        if self._config.briefing.enabled and not skipped_today:
            briefing_chip_label = "Daily briefing"
            special_chips.append(briefing_chip_label)

        suggestions = [*special_chips, *suggestions]

        self.persist_address_state()

        pose_name = (
            "greeting_return"
            if str(greeting.variant_id).startswith("returning")
            else "greeting"
        )
        self._character.set_state(CharacterState.WAVE, pose_name=pose_name)
        self._bubble.show_message(
            display_text,
            self._character.frameGeometry(),
            duration_ms=self._config.greetings.bubble_seconds * 1000,
        )
        self._panel.show_greeting(
            display_text,
            suggestions,
            task_chip_label=task_chip_label,
            briefing_chip_label=briefing_chip_label,
        )
        if self._config.briefing.enabled and self._config.briefing.auto_show and not skipped_today:
            self.briefing_auto_requested.emit()
        return greeting

    def persist_address_state(self) -> None:
        """Persist current AddressBook index/last_name immediately without touching last_seen."""
        updated = SessionState(
            first_run=self._state.first_run,
            last_seen=self._state.last_seen,
            last_greeting_variant=self._last_variant_id,
            address_last_index=self._address_book.last_index,
            address_last_name=self._address_book.last_name,
        )
        save_session_state(self._state_path, updated)
        self._state = updated

    def persist_state(self, now: datetime | None = None) -> None:
        """Persist session state (< 1 KB) to disk on quit."""
        current = now or datetime.now()
        updated = SessionState(
            first_run=False,
            last_seen=current.isoformat(),
            last_greeting_variant=self._last_variant_id,
            address_last_index=self._address_book.last_index,
            address_last_name=self._address_book.last_name,
        )
        save_session_state(self._state_path, updated)
        self._state = updated

    def trigger_goodbye(
        self,
        on_complete: Callable[[], None],
        *,
        now: datetime | None = None,
    ) -> None:
        """Save session state, show brief goodbye wave/bubble, then invoke ``on_complete``."""
        if self._goodbye_started:
            return
        self._goodbye_started = True
        self._startup_timer.stop()

        if (
            self._config.greetings.enabled
            and self._config.greetings.on_quit
            and self._character.isVisible()
        ):
            bye_text = goodbye_message(
                now=now or datetime.now(),
                persona_name=self._config.persona.name,
                address_book=self._address_book,
            )
            self.persist_state(now=now)
            self._character.set_state(CharacterState.WAVE, pose_name="goodbye")
            self._bubble.show_message(
                bye_text,
                self._character.frameGeometry(),
                duration_ms=1200,
            )
            self._quit_timer.timeout.connect(on_complete)
            self._quit_timer.start()
            return

        self.persist_state(now=now)
        on_complete()

    def stop_timers(self) -> None:
        """Cancel any pending single-shot timers."""
        self._startup_timer.stop()
        self._quit_timer.stop()
