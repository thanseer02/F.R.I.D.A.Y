"""Desktop application assembly, single-instance lock, and clean lifecycle shutdown."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QLockFile, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMessageBox

from friday import __version__

from friday.core.address import AddressBook
from friday.core.briefing.builder import BriefingService
from friday.core.briefing.cache import BriefingCache
from friday.core.focus_guard import FocusGuard
from friday.core.reminders.state import ReminderStateStore
from friday.core.skills.registry import SkillRegistry
from friday.core.config import (
    AssistantConfig,
    ConfigReloader,
    save_briefing_config,
    save_memory_config,
    save_panel_config,
    save_persona_config,
    save_tools_config,
)
from friday.core.greetings import format_error_message
from friday.core.lifecycle import AppLifecycle
from friday.core.memory_manager import MemoryManager, contains_secret
from friday.core.reminders.store import ReminderStore
from friday.core.reminders.tips import TipLibrary
from friday.core.session_state import load_session_state
from friday.core.tasks.service import TaskService
from friday.core.tasks.store import TaskStore
from friday.core.tools.audit import ToolAuditLog
from friday.core.tools.registry import ToolRegistry
from friday.core.tools.runner import ToolRunner
from friday.plugins.tools.system_tools import register_default_tools
from friday.desktop.animator import CharacterAnimator, CharacterState
from friday.desktop.bubble import SpeechBubble
from friday.desktop.character import CharacterWidget, detect_emotion_cue, is_thanks_message
from friday.desktop.chat_panel import ChatPanel
from friday.desktop.greeting_controller import GreetingController
from friday.desktop.reminder_card import ReminderCard
from friday.desktop.reminder_controller import ReminderController
from friday.desktop.stats_sampler import StatsSampler
from friday.desktop.theme import resolve_theme
from friday.desktop.tray import TrayManager
from friday.desktop.worker import ChatWorker
from friday.interfaces.llm import LLMBackend
from friday.interfaces.memory import MemoryStore
from friday.interfaces.search import SearchProvider
from friday.platform.desktop import (
    configure_os_app_behavior,
    install_qt_signal_wakeup,
    is_os_reduce_motion_enabled,
    stop_process_by_pid,
)


class DesktopController:
    """Wires CharacterWidget, ChatPanel, SpeechBubble, TrayManager, and ChatWorker."""

    def __init__(
        self,
        *,
        qt_app: QApplication,
        backend: LLMBackend,
        search_provider: SearchProvider | None = None,
        config: AssistantConfig | None = None,
        position_file: Path | None = None,
        session_state_path: Path | None = None,
        reminder_db_path: Path | None = None,
        user_tips_path: Path | None = None,
        user_config_path: Path | None = None,
        memory_store: MemoryStore | None = None,
        tasks_db_path: Path | None = None,
        briefing_cache_path: Path | None = None,
    ) -> None:
        self.qt_app = qt_app
        self.config = config or AssistantConfig()
        self._user_config_path = user_config_path
        self.memory_store = memory_store
        self.memory_manager = MemoryManager(memory_store, self.config.memory)
        self.palette = resolve_theme(self.config.desktop.theme, qt_app)
        self._last_smalltalk_anim: CharacterState | None = None
        self._last_user_text: str = ""
        resolved_rem_path = reminder_db_path or Path("friday_wellness.db")
        self.reminder_store = ReminderStore(resolved_rem_path)
        resolved_tasks_path = tasks_db_path or (
            resolved_rem_path.parent / "friday_tasks.db"
            if reminder_db_path is not None
            else Path("friday_tasks.db")
        )
        self.task_store = TaskStore(resolved_tasks_path)
        self.task_service = TaskService(
            self.task_store,
            reminder_store=self.reminder_store,
            config=self.config.tasks,
        )
        self.tip_library = TipLibrary(user_tips_path=user_tips_path)
        resolved_briefing_cache = briefing_cache_path or (
            resolved_rem_path.parent / "briefing_cache.json"
            if reminder_db_path is not None
            else Path("briefing_cache.json")
        )
        self.briefing_cache = BriefingCache(resolved_briefing_cache)
        self.briefing_service = BriefingService(
            config=self.config,
            cache=self.briefing_cache,
            search_provider=search_provider,
            task_store=self.task_store,
            reminder_store=self.reminder_store,
            tip_library=self.tip_library,
            address_book=self.address_book if hasattr(self, "address_book") else None,
            backend=backend,
        )
        self.tool_audit_log = ToolAuditLog(
            resolved_rem_path.parent / "friday_tool_audit.db"
            if reminder_db_path is not None
            else Path("friday_tool_audit.db")
        )
        self.tool_registry = ToolRegistry()
        register_default_tools(
            self.tool_registry,
            config=self.config.tools,
            reminder_store=self.reminder_store,
        )
        self.tool_runner = ToolRunner(
            self.tool_registry,
            self.config.tools,
            self.tool_audit_log,
            on_always_allow=self._on_tool_always_allowed,
        )
        self.config_reloader = ConfigReloader(self._user_config_path)
        self.focus_guard = FocusGuard()
        self.reminder_state_store = ReminderStateStore(
            resolved_rem_path.parent / "reminder_state.json"
            if reminder_db_path is not None
            else Path("reminder_state.json")
        )
        self.skill_registry = SkillRegistry()
        self.skill_registry.discover(
            context={
                "memory_manager": self.memory_manager,
                "workspace_config": self.config.workspace,
                "git_config": self.config.git,
            }
        )

        rm_cfg = self.config.desktop.reduce_motion
        char_cfg = self.config.desktop.character
        reduce_motion = bool(char_cfg.reduce_motion) or (
            is_os_reduce_motion_enabled()
            if isinstance(rm_cfg, str) and rm_cfg.lower() == "auto"
            else bool(rm_cfg)
        )

        state_path = session_state_path or Path("session_state.json")
        init_state = load_session_state(state_path)
        self.address_book = AddressBook(
            names=self.config.persona.resolved_address_names(),
            mode=self.config.persona.address_mode,
            last_index=init_state.address_last_index,
            last_name=init_state.address_last_name,
            frequency=self.config.persona.address_frequency,
        )

        self.animator = CharacterAnimator(
            sleep_after_seconds=float(self.config.desktop.sleep_after_seconds),
            reduce_motion=reduce_motion,
            expressions_enabled=char_cfg.expressions,
            hands_enabled=char_cfg.hands,
            cursor_follow=char_cfg.cursor_follow,
            gesture_while_talking=char_cfg.gesture_while_talking,
            mouth_sync=char_cfg.mouth_sync,
        )
        self.briefing_service.address_book = self.address_book
        self.worker = ChatWorker(
            backend,
            search_provider=search_provider,
            config=self.config,
            reminder_store=self.reminder_store,
            address_book=self.address_book,
            memory_manager=self.memory_manager,
            task_service=self.task_service,
            briefing_service=self.briefing_service,
            tool_runner=self.tool_runner,
            skill_registry=self.skill_registry,
            user_config_path=self._user_config_path,
        )
        self.character = CharacterWidget(
            animator=self.animator,
            palette=self.palette,
            character_size=self.config.desktop.character_size,
            always_on_top=self.config.desktop.always_on_top,
            web_search_enabled=True,
            position_file=position_file,
            start_position=self.config.desktop.start_position,
        )
        p_cfg = self.config.desktop.panel
        self.panel = ChatPanel(
            self.palette,
            persona_name=self.config.persona.name,
            always_on_top=self.config.desktop.always_on_top,
            history_samples=self.config.stats.history_samples,
            high_memory_percent=self.config.stats.high_memory_percent,
            panel_width=p_cfg.width,
            panel_height=p_cfg.height,
            font_size=p_cfg.font_size,
            scale=p_cfg.scale,
            mini_mode=p_cfg.mini_mode,
            opacity=p_cfg.opacity,
        )
        self.bubble = SpeechBubble(
            self.palette,
            always_on_top=self.config.desktop.always_on_top,
        )
        self.tray = TrayManager(self.palette)
        self.stats_sampler = StatsSampler(
            interval_seconds=self.config.stats.interval_seconds,
        )
        self.reminder_card = ReminderCard(
            self.palette,
            snooze_minutes=self.config.wellness.snooze_minutes,
            always_on_top=self.config.desktop.always_on_top,
        )
        self.reminder_controller = ReminderController(
            store=self.reminder_store,
            config=self.config,
            tips=self.tip_library,
            character=self.character,
            bubble=self.bubble,
            card=self.reminder_card,
            reminders_view=self.panel.reminders_view,
            tray=self.tray,
            address_book=self.address_book,
            on_address_changed=self._on_address_state_changed,
            state_store=self.reminder_state_store,
            focus_guard=self.focus_guard,
        )
        self.greeting_controller = GreetingController(
            config=self.config,
            character=self.character,
            panel=self.panel,
            bubble=self.bubble,
            session_state_path=state_path,
            address_book=self.address_book,
            task_summary_fn=self.task_store.count_tasks_for_today_badge,
            briefing_skipped_fn=self.briefing_cache.is_skipped_today,
        )
        self.panel.settings_view.set_values(
            self.address_book.names,
            self.address_book.mode,
            self.address_book.frequency,
        )
        self.panel.settings_view.set_tool_values(
            self.config.tools.enabled_tools,
            self.config.tools.allowed_folders,
            self.config.tools.allowed_apps,
        )
        self.panel.memory_view.set_memory_enabled(self.config.memory.enabled)

        self._quit_shortcut_char = QShortcut(QKeySequence.StandardKey.Quit, self.character)
        self._quit_shortcut_char.activated.connect(self.request_quit)
        self._quit_shortcut_panel = QShortcut(QKeySequence.StandardKey.Quit, self.panel)
        self._quit_shortcut_panel.activated.connect(self.request_quit)

        self._typing_idle_timer = QTimer()
        self._typing_idle_timer.setSingleShot(True)
        self._typing_idle_timer.setInterval(1200)
        self._typing_idle_timer.timeout.connect(self._on_typing_paused)

        self._pending_panel_size: tuple[int, int] | None = None
        self._save_panel_timer = QTimer()
        self._save_panel_timer.setSingleShot(True)
        self._save_panel_timer.setInterval(350)
        self._save_panel_timer.timeout.connect(self._flush_panel_config)

        self._wire_signals()

    def _wire_signals(self) -> None:
        # Character interactions
        self.character.clicked.connect(self.toggle_panel)
        self.character.double_clicked.connect(self.new_chat)
        self.character.hover_started.connect(self.worker.request_tooltip_sample)
        self.character.new_chat_requested.connect(self.new_chat)
        self.character.show_stats_requested.connect(self.open_stats)
        self.character.show_reminders_requested.connect(self.open_reminders)
        self.character.water_log_requested.connect(self.reminder_controller.log_water_glass)
        self.character.pause_reminders_requested.connect(self._on_pause_reminders)
        self.character.search_toggled.connect(self.worker.set_web_search_enabled)
        self.character.always_on_top_toggled.connect(self._on_always_on_top_changed)
        self.character.hide_requested.connect(self.hide_all)
        self.character.quit_requested.connect(self.request_quit)
        self.character.position_changed.connect(self._reanchor_popups)

        # Panel & stats card interactions
        self.panel.message_submitted.connect(self._on_message_submitted)
        self.panel.stop_requested.connect(self.worker.stop_generation)
        self.panel.new_chat_requested.connect(self.new_chat)
        self.panel.typing_activity.connect(self._on_typing_activity)
        self.panel.size_changed.connect(self._on_panel_size_changed)
        self.panel.mini_mode_changed.connect(self._on_mini_mode_changed)
        self.panel.closed.connect(self._on_panel_closed)
        self.bubble.expand_requested.connect(self._expand_from_mini_bubble)
        self.panel.stats_view.visibility_changed.connect(self._on_stats_visibility_changed)
        self.panel.stats_view.free_memory_requested.connect(self.worker.free_ollama_memory)
        self.panel.stats_view.high_memory_warning.connect(self._on_high_memory_warning)
        self.panel.settings_view.address_settings_changed.connect(self._on_address_settings_changed)
        self.panel.settings_view.tools_settings_changed.connect(self._on_tools_settings_changed)
        self.panel.settings_view.activity_requested.connect(self._on_activity_requested)
        self.panel.permission_card.decision_made.connect(self.worker.resolve_tool_permission)
        self.worker.tool_permission_requested.connect(self._on_tool_permission_requested)
        self.panel.memory_view.visibility_changed.connect(self._on_memory_visibility_changed)
        self.panel.memory_view.enabled_toggled.connect(self._on_memory_enabled_toggled)
        self.panel.memory_view.search_changed.connect(self._refresh_memory_view)
        self.panel.memory_view.add_requested.connect(self._on_memory_add_requested)
        self.panel.memory_view.edit_requested.connect(self._on_memory_edit_requested)
        self.panel.memory_view.delete_requested.connect(self._on_memory_delete_requested)
        self.panel.memory_view.clear_requested.connect(self._on_memory_clear_requested)
        self.panel.memory_view.export_requested.connect(self._on_memory_export_requested)
        self.panel.tasks_view.visibility_changed.connect(self._on_tasks_visibility_changed)
        self.panel.tasks_view.show_completed_toggled.connect(lambda _c: self._request_tasks_refresh())
        self.panel.tasks_view.task_quick_added.connect(self._on_task_quick_added)
        self.panel.tasks_view.task_toggled.connect(self._on_task_toggled)
        self.panel.tasks_view.task_snoozed.connect(self._on_task_snoozed)
        self.panel.tasks_view.task_deleted.connect(self._on_task_deleted)
        self.panel.tasks_view.note_quick_added.connect(self._on_note_quick_added)
        self.panel.tasks_view.note_search_changed.connect(lambda _q: self._request_tasks_refresh())
        self.panel.tasks_view.note_edited.connect(self._on_note_edited)
        self.panel.tasks_view.note_deleted.connect(self._on_note_deleted)
        self.panel.tasks_view.export_requested.connect(self.worker.export_tasks_notes)
        self.panel.briefing_chip_clicked.connect(self._on_briefing_requested)
        self.panel.briefing_card.visibility_changed.connect(self._on_briefing_visibility_changed)
        self.panel.briefing_card.refresh_requested.connect(lambda: self.worker.request_briefing(True))
        self.panel.briefing_card.skip_today_requested.connect(self._on_briefing_skipped)
        self.panel.briefing_card.city_saved.connect(self._on_briefing_city_saved)
        self.panel.briefing_card.open_tasks_requested.connect(self.panel.show_tasks)
        self.greeting_controller.briefing_auto_requested.connect(self.open_briefing)

        # Stats sampler & worker signals
        self.stats_sampler.sample_requested.connect(self.worker.request_stats_sample)
        self.stats_sampler.history_clear_requested.connect(self.worker.clear_stats_history)
        self.worker.status_changed.connect(self._on_worker_status)
        self.worker.token_received.connect(self._on_worker_token)
        self.worker.sources_received.connect(self._on_worker_sources)
        self.worker.turn_finished.connect(self._on_worker_finished)
        self.worker.error_occurred.connect(self._on_worker_error)
        self.worker.status_snapshot.connect(self._on_status_snapshot)
        self.worker.stats_sampled.connect(self.panel.stats_view.update_snapshot)
        self.worker.tooltip_sampled.connect(self.character.setToolTip)
        self.worker.reminders_updated.connect(self.reminder_controller.check_and_arm)
        self.worker.address_changed.connect(self._on_address_state_changed)
        self.worker.memories_updated.connect(self._refresh_memory_view_if_open)
        self.worker.tasks_updated.connect(self._request_tasks_refresh)
        self.worker.tasks_snapshot_ready.connect(self._on_tasks_snapshot_ready)
        self.worker.task_action_completed.connect(self._on_task_action_completed)
        self.worker.tasks_status_message.connect(self.panel.tasks_view.set_status_message)
        self.worker.briefing_ready.connect(self._on_briefing_ready)
        self.reminder_controller.task_reminder_done.connect(self._on_task_reminder_done)
        self.reminder_controller.task_reminder_snoozed.connect(self._on_task_reminder_snoozed)

        # App wake/active check for missed reminders after sleep
        self.qt_app.applicationStateChanged.connect(self._on_app_state_changed)

        # Tray
        self.tray.toggle_requested.connect(self.toggle_visibility)
        self.tray.new_chat_requested.connect(self.new_chat)
        self.tray.check_updates_requested.connect(self._open_releases_page)
        self.tray.about_requested.connect(self._show_about_dialog)
        self.tray.quit_requested.connect(self.request_quit)

    def start(self) -> None:
        """Start worker thread, show character & tray, and run initial status check."""
        self.worker.start()
        self.character.show()
        self.tray.show()
        self.reminder_controller.start()
        self.greeting_controller.schedule_startup_greeting()
        self.worker.check_status()
        self._request_tasks_refresh()

    def toggle_panel(self) -> None:
        """Open or close the anchored chat panel."""
        if self.panel.isVisible():
            self.panel.hide()
        else:
            reloaded = self.config_reloader.reload_if_changed()
            if reloaded is not None:
                self.config = reloaded
            self.bubble.hide()
            self.panel.show_chat()
            self.panel.anchor_near(self.character.frameGeometry())
            self.panel.show()
            self.panel.raise_()
            self.worker.check_status()

    def open_stats(self) -> None:
        """Open the chat panel directly on the live resource stats card."""
        self.bubble.hide()
        self.panel.anchor_near(self.character.frameGeometry())
        self.panel.show()
        self.panel.show_stats()
        self.panel.raise_()

    def open_reminders(self) -> None:
        """Open the chat panel directly on the wellness & reminders view."""
        self.bubble.hide()
        self.reminder_controller.refresh_view()
        self.panel.anchor_near(self.character.frameGeometry())
        self.panel.show()
        self.panel.show_reminders()
        self.panel.raise_()

    def _on_pause_reminders(self, minutes: int) -> None:
        if minutes == 0:
            self.reminder_controller.resume_reminders()
        elif minutes < 0:
            self.reminder_controller.pause_until_tomorrow()
        else:
            self.reminder_controller.pause_for_hours(max(1, minutes // 60))

    def _on_app_state_changed(self, state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.reminder_controller.on_system_resume_or_active()

    def _on_stats_visibility_changed(self, visible: bool) -> None:
        if self.config.stats.enabled:
            self.stats_sampler.set_visible(visible)

    def _on_high_memory_warning(self) -> None:
        self.bubble.show_message(
            "Memory is tight, you could close some apps",
            self.character.frameGeometry(),
            duration_ms=6000,
        )

    def toggle_visibility(self) -> None:
        """Show or hide the character and panel from the system tray."""
        if self.character.isVisible():
            self.hide_all()
        else:
            self.character.show()
            self.character.raise_()

    def hide_all(self) -> None:
        """Hide character, panel, bubble, and reminder card (pauses all animations)."""
        self.panel.hide()
        self.bubble.hide()
        self.reminder_card.hide()
        self.character.hide()

    def new_chat(self) -> None:
        """Clear conversation history and open/refresh panel."""
        self.worker.new_chat()
        self.panel.clear_chat()
        self.character.set_state(CharacterState.IDLE)

    def _on_always_on_top_changed(self, on_top: bool) -> None:
        self.panel.set_always_on_top(on_top)
        self.bubble.set_always_on_top(on_top)
        self.reminder_card.set_always_on_top(on_top)

    def _reanchor_popups(self) -> None:
        if self.panel.isVisible():
            self.panel.anchor_near(self.character.frameGeometry())

    def _on_typing_activity(self) -> None:
        if self.animator.state in {CharacterState.IDLE, CharacterState.HOVER, CharacterState.SLEEPING}:
            self.character.set_state(CharacterState.LISTENING)
        self._typing_idle_timer.start()

    def _on_typing_paused(self) -> None:
        if self.animator.state == CharacterState.LISTENING:
            self.character.set_state(CharacterState.IDLE)

    def _on_message_submitted(self, text: str) -> None:
        self._typing_idle_timer.stop()
        self._last_smalltalk_anim = None
        self._last_user_text = text
        self.bubble.hide()
        self.character.set_state(CharacterState.THINKING)
        self.worker.send_message(text)

    def _on_worker_status(self, data: dict[str, Any]) -> None:
        phase = data.get("phase")
        msg = str(data.get("message") or "")
        if phase == "searching":
            self.character.set_state(CharacterState.SEARCHING)
            pill = f"Searching the web for: {data.get('query', '')}"
            self.panel.set_search_status(pill)
            if not self.panel.isVisible():
                self.bubble.show_message(pill, self.character.frameGeometry(), duration_ms=4000)
        elif phase == "fallback":
            self.panel.set_search_status(msg)
        elif phase == "smalltalk":
            anim_name = str(data.get("animation") or "happy").lower()
            target = (
                CharacterState.WAVE
                if anim_name == "wave"
                else CharacterState.HAPPY
                if anim_name == "happy"
                else CharacterState.IDLE
            )
            self._last_smalltalk_anim = target
        elif phase in {"reminder_command", "address_command", "memory_command", "task_command", "briefing_command", "tool_command"}:
            self._last_smalltalk_anim = (
                CharacterState.VERY_HAPPY
                if data.get("all_today_done")
                else CharacterState.HAPPY
            )

    def _on_worker_token(self, token: str) -> None:
        if self._last_smalltalk_anim is not None:
            self.character.set_state(self._last_smalltalk_anim)
            return
        self.character.notify_token(token)
        self.panel.append_token(token)

    def _on_worker_sources(self, sources: list[dict[str, str]]) -> None:
        self.panel.set_sources(sources)

    def _on_worker_finished(self, data: dict[str, Any]) -> None:
        cancelled = bool(data.get("cancelled", False))
        if (
            data.get("smalltalk")
            or data.get("reminder_command")
            or data.get("address_command")
            or data.get("memory_command")
            or data.get("task_command")
            or data.get("briefing_command")
            or data.get("tool_command")
            or data.get("skill_command")
        ):
            # Panel wasn't fed tokens directly if we returned early in _on_worker_token
            self.panel.append_token(str(data.get("reply") or ""))
            reply = self.panel.finish_turn(cancelled=False)
            pose_override: str | None = None
            w_kind = str(data.get("weather_kind") or "")
            if is_thanks_message(self._last_user_text):
                target = CharacterState.THANKS
            elif data.get("all_today_done"):
                target = CharacterState.VERY_HAPPY
            elif data.get("task_completed"):
                target = CharacterState.HAPPY
                pose_override = "task_done"
            elif w_kind == "sunny":
                target = CharacterState.HAPPY
                pose_override = "sunny"
            elif w_kind in {"rain", "storm"}:
                target = CharacterState.HAPPY
                pose_override = "rain"
            else:
                target = self._last_smalltalk_anim or CharacterState.HAPPY
            self._last_smalltalk_anim = None
            self.character.set_state(target, pose_name=pose_override)
            if (not self.panel.isVisible() or self.panel.is_mini_mode) and reply:
                self.bubble.show_message(
                    reply,
                    self.character.frameGeometry(),
                    duration_ms=6500,
                    allow_expand=True,
                )
            return

        reply = self.panel.finish_turn(cancelled=cancelled)
        if cancelled:
            self.character.set_state(CharacterState.IDLE)
            return

        if is_thanks_message(self._last_user_text):
            target = CharacterState.THANKS
        else:
            cue = detect_emotion_cue(reply)
            target = (
                CharacterState.APOLOGETIC
                if cue == "apologetic"
                else CharacterState.VERY_HAPPY
                if cue == "very_happy"
                else CharacterState.CURIOUS
                if cue == "curious"
                else CharacterState.HAPPY
            )
        self.character.set_state(target)
        if (not self.panel.isVisible() or self.panel.is_mini_mode) and reply:
            self.bubble.show_message(
                reply,
                self.character.frameGeometry(),
                duration_ms=6500,
                allow_expand=True,
            )

    def _on_worker_error(self, message: str) -> None:
        self.panel.show_error(message)
        self.character.set_state(CharacterState.ERROR, error_message=message)
        if not self.panel.isVisible():
            self.bubble.show_message(
                message,
                self.character.frameGeometry(),
                duration_ms=6000,
                is_error=True,
            )

    def _on_status_snapshot(self, info: dict[str, Any]) -> None:
        online = bool(info.get("ollama_reachable", False))
        model = str(info.get("model") or "")
        ram = info.get("ram_mb", "--")
        if online:
            self.panel.set_status_text(f"{model} (online) | {ram} MB")
            if self.animator.state == CharacterState.ERROR:
                self.character.set_state(CharacterState.IDLE)
                self.bubble.hide()
        else:
            self.panel.set_status_text(f"{model} (offline) | {ram} MB")
            if self.animator.state == CharacterState.IDLE:
                err_text = format_error_message(
                    "Ollama isn't running",
                    address_book=self.address_book,
                    ollama_offline=True,
                )
                self.greeting_controller.persist_address_state()
                self.character.set_state(
                    CharacterState.ERROR,
                    error_message=err_text,
                )
                self.bubble.show_message(
                    err_text,
                    self.character.frameGeometry(),
                    duration_ms=6000,
                    is_error=True,
                )

    def _on_address_settings_changed(
        self,
        names: list[str],
        mode: str,
        frequency: str,
    ) -> None:
        self.address_book.configure(names=names, mode=mode, frequency=frequency)
        self.config.persona.address_names = list(self.address_book.names)
        self.config.persona.address_mode = self.address_book.mode
        self.config.persona.address_frequency = self.address_book.frequency
        self.greeting_controller.persist_address_state()
        if self._user_config_path is not None:
            save_persona_config(
                self._user_config_path,
                address_names=self.address_book.names,
                address_mode=self.address_book.mode,
                address_frequency=self.address_book.frequency,
            )

    def _on_address_state_changed(self) -> None:
        self.greeting_controller.persist_address_state()
        self.panel.settings_view.set_values(
            self.address_book.names,
            self.address_book.mode,
            self.address_book.frequency,
        )
        self.panel.settings_view.set_tool_values(
            self.config.tools.enabled_tools,
            self.config.tools.allowed_folders,
            self.config.tools.allowed_apps,
        )

    def _refresh_memory_view(self, query: str = "") -> None:
        if self.memory_store is None:
            self.panel.memory_view.set_memories([])
            return
        q = query or self.panel.memory_view.current_search_query()
        self.panel.memory_view.set_memories(self.memory_store.list(limit=200, query=q))

    def _refresh_memory_view_if_open(self) -> None:
        if self.panel.isVisible() and self.panel.memory_view.isVisible():
            self._refresh_memory_view()

    def _on_memory_visibility_changed(self, visible: bool) -> None:
        if visible:
            self.panel.memory_view.set_memory_enabled(self.config.memory.enabled)
            self.panel.memory_view.set_status_message("")
            self._refresh_memory_view()

    def _on_memory_enabled_toggled(self, enabled: bool) -> None:
        self.config.memory.enabled = bool(enabled)
        self.memory_manager.config.enabled = bool(enabled)
        if self._user_config_path is not None:
            save_memory_config(self._user_config_path, enabled=bool(enabled))
        self.panel.memory_view.set_status_message("Memory enabled." if enabled else "Memory paused.")

    def _on_memory_add_requested(self, text: str) -> None:
        if self.memory_store is None:
            return
        if contains_secret(text):
            self.panel.memory_view.set_status_message("Secrets cannot be stored in memory.")
            return
        self.memory_store.add(text, category="preference", source="manual")
        self.panel.memory_view.set_status_message("Saved.")
        self._refresh_memory_view()

    def _on_memory_edit_requested(self, memory_id: int, text: str) -> None:
        if self.memory_store is None:
            return
        if contains_secret(text):
            self.panel.memory_view.set_status_message("Secrets cannot be stored in memory.")
            return
        self.memory_store.update(memory_id, text)
        self.panel.memory_view.set_status_message("Updated.")
        self._refresh_memory_view()

    def _on_memory_delete_requested(self, memory_id: int) -> None:
        if self.memory_store is None:
            return
        self.memory_store.delete(memory_id)
        self._refresh_memory_view()

    def _on_memory_clear_requested(self) -> None:
        if self.memory_store is None:
            return
        self.memory_store.clear()
        self.panel.memory_view.set_status_message("All memories deleted.")
        self._refresh_memory_view()

    def _on_memory_export_requested(self, path_str: str) -> None:
        if self.memory_store is None:
            return
        data = self.memory_store.export()
        Path(path_str).write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        self.panel.memory_view.set_status_message(f"Exported {len(data)} memories.")

    def _request_tasks_refresh(self) -> None:
        self.worker.request_tasks_snapshot(
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_tasks_visibility_changed(self, visible: bool) -> None:
        if visible:
            self.panel.tasks_view.set_status_message("")
            self._request_tasks_refresh()

    def _on_tasks_snapshot_ready(
        self,
        tasks: list[Any],
        notes: list[Any],
        due_today: int,
        overdue: int,
        badge_count: int,
    ) -> None:
        self.panel.set_tasks_badge(badge_count)
        self.panel.tasks_view.set_data(
            tasks,
            notes,
            due_today_count=due_today,
            overdue_count=overdue,
        )

    def _on_task_quick_added(self, text: str) -> None:
        self.worker.add_task_quick(
            text,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_task_toggled(self, task_id: int, done: bool) -> None:
        self.worker.toggle_task(
            task_id,
            done,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_task_snoozed(self, task_id: int) -> None:
        self.worker.snooze_task(
            task_id,
            minutes=self.config.wellness.snooze_minutes,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_task_deleted(self, task_id: int) -> None:
        self.worker.delete_task(
            task_id,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_note_quick_added(self, text: str) -> None:
        self.worker.add_note_quick(
            text,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_note_edited(self, note_id: int, title: str, body: str) -> None:
        self.worker.edit_note(
            note_id,
            title,
            body,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_note_deleted(self, note_id: int) -> None:
        self.worker.delete_note(
            note_id,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_task_reminder_done(self, reminder_id: int) -> None:
        self.worker.complete_task_by_reminder(
            reminder_id,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_task_reminder_snoozed(self, reminder_id: int, minutes: int) -> None:
        self.worker.snooze_task_by_reminder(
            reminder_id,
            minutes=minutes,
            include_done=self.panel.tasks_view.show_completed(),
            note_query=self.panel.tasks_view.current_note_query(),
        )

    def _on_task_action_completed(self, info: dict[str, Any]) -> None:
        if info.get("all_today_done"):
            self.character.set_state(CharacterState.VERY_HAPPY)
        elif info.get("completed"):
            self.character.set_state(CharacterState.HAPPY, pose_name="task_done")

    def open_briefing(self) -> None:
        """Open the panel on the Daily Briefing card and fetch on demand."""
        self.bubble.hide()
        self.panel.show_briefing()
        self.panel.anchor_near(self.character.frameGeometry())
        self.panel.show()
        self.panel.raise_()
        self._on_briefing_requested()

    def _on_briefing_requested(self) -> None:
        if not self.panel.briefing_card.has_data():
            self.panel.briefing_card.set_loading(True)
        self.worker.request_briefing(False)

    def _on_briefing_visibility_changed(self, visible: bool) -> None:
        if visible and not self.panel.briefing_card.has_data():
            self._on_briefing_requested()

    def _on_briefing_city_saved(self, city: str) -> None:
        self.config.briefing.city = city
        if self._user_config_path is not None:
            save_briefing_config(self._user_config_path, city=city)
        self.worker.request_briefing(True)

    def _on_tool_permission_requested(
        self,
        tool_name: str,
        args_json: str,
        can_always_allow: bool,
    ) -> None:
        self.character.set_state(CharacterState.CURIOUS)
        self.panel.permission_card.prompt(tool_name, args_json, can_always_allow)

    def _on_tool_always_allowed(self, tool_name: str) -> None:
        if self._user_config_path is not None:
            save_tools_config(
                self._user_config_path,
                always_allowed_tools=self.config.tools.always_allowed_tools,
            )

    def _on_tools_settings_changed(
        self,
        enabled_tools: list[str],
        allowed_folders: list[str],
        allowed_apps: list[str],
    ) -> None:
        self.config.tools.enabled_tools = list(enabled_tools)
        self.config.tools.allowed_folders = list(allowed_folders)
        self.config.tools.allowed_apps = list(allowed_apps)
        if self._user_config_path is not None:
            save_tools_config(
                self._user_config_path,
                enabled_tools=enabled_tools,
                allowed_folders=allowed_folders,
                allowed_apps=allowed_apps,
            )

    def _on_activity_requested(self) -> None:
        entries = self.tool_audit_log.list_recent(limit=15)
        lines = [
            f"{e.timestamp} · {e.tool} ({e.approved_by}): {e.result[:60]}"
            for e in entries
        ]
        self.panel.settings_view.set_activity_lines(lines)

    def _on_briefing_skipped(self) -> None:
        self.briefing_cache.skip_today()
        self.panel.show_chat()

    def _on_briefing_ready(self, data: Any) -> None:
        self.panel.briefing_card.set_briefing(data)
        w = getattr(data, "weather", None)
        if w is not None:
            if w.condition_kind == "sunny":
                self.character.set_state(CharacterState.HAPPY, pose_name="sunny")
            elif w.condition_kind in {"rain", "storm"}:
                self.character.set_state(CharacterState.HAPPY, pose_name="rain")

    def _on_panel_size_changed(self, width: int, height: int) -> None:
        self._pending_panel_size = (width, height)
        self._save_panel_timer.start()

    def _on_mini_mode_changed(self, enabled: bool) -> None:
        if self._user_config_path is None:
            return
        w, h = self.panel._full_size
        save_panel_config(self._user_config_path, width=w, height=h, mini_mode=enabled)

    def _on_panel_closed(self) -> None:
        if self.config.desktop.panel.auto_mini and not self.panel.is_mini_mode:
            self.panel.set_mini_mode(True)

    def _expand_from_mini_bubble(self) -> None:
        self.panel.set_mini_mode(False)
        self.panel.anchor_near(self.character.frameGeometry())
        self.panel.show()
        self.panel.raise_()

    def _flush_panel_config(self) -> None:
        if self._user_config_path is None or self._pending_panel_size is None:
            return
        w, h = self._pending_panel_size
        self._pending_panel_size = None
        save_panel_config(
            self._user_config_path,
            width=w,
            height=h,
            mini_mode=self.panel.is_mini_mode,
        )

    def _open_releases_page(self) -> None:
        QDesktopServices.openUrl(QUrl("https://github.com/tanseer/friday/releases"))

    def _show_about_dialog(self) -> None:
        from friday.platform.paths import get_app_paths

        paths = get_app_paths(self.config.app.name)
        QMessageBox.about(
            self.character,
            "About Friday",
            (
                f"<b>Friday</b> v{__version__}<br>"
                "License: MIT<br><br>"
                f"Config: {paths.config_dir}<br>"
                f"Data: {paths.data_dir}<br>"
                f"Logs: {paths.logs_dir}"
            ),
        )

    def request_quit(self) -> None:
        """Trigger goodbye wave/bubble and persist state, then exit."""
        self.greeting_controller.trigger_goodbye(self.quit)

    def shutdown(self) -> None:
        """Stop timers, persist session state, shut down worker, and hide tray cleanly."""
        self._typing_idle_timer.stop()
        if self._save_panel_timer.isActive():
            self._save_panel_timer.stop()
        self._flush_panel_config()
        self.stats_sampler.stop()
        self.reminder_controller.stop()
        self.greeting_controller.stop_timers()
        self.greeting_controller.persist_state()
        self.character.set_paused(True)
        self.tray.hide()
        self.worker.shutdown()
        if self.memory_store is not None:
            self.memory_store.close()
        self.task_store.close()
        self.tool_audit_log.close()

    def quit(self) -> None:
        """Quit the desktop application cleanly."""
        self.shutdown()
        self.qt_app.quit()


def _acquire_or_restart_lock(cache_dir: Path, *, restart: bool = False) -> QLockFile | None:
    """Acquire the single-instance lock, optionally stopping any active instance first."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    lock_file = QLockFile(str(cache_dir / "friday-desktop.lock"))
    lock_file.setStaleLockTime(0)
    if lock_file.tryLock(100):
        return lock_file

    if not restart:
        return None

    info = lock_file.getLockInfo()
    pid = 0
    if isinstance(info, tuple) and len(info) >= 3:
        raw_pid = info[1] if len(info) == 4 else info[0]
        if isinstance(raw_pid, int):
            pid = raw_pid

    if pid > 0 and stop_process_by_pid(pid, timeout_seconds=3.0):
        lock_file.removeStaleLockFile()
        if lock_file.tryLock(500):
            return lock_file

    return None


def launch_desktop(config_path: Path | None = None, *, restart: bool = False) -> int:
    """Entry point for `friday desktop` (and `friday restart`)."""
    configure_os_app_behavior()
    lifecycle = AppLifecycle.from_config_files(user_config_path=config_path)

    lock_file = _acquire_or_restart_lock(lifecycle.paths.cache_dir, restart=restart)
    if lock_file is None:
        if restart:
            print("Could not restart: unable to stop the running Friday desktop instance.")
        else:
            print("Friday desktop is already running.")
        return 1

    qt_app = QApplication.instance() or QApplication([])
    qt_app.setQuitOnLastWindowClosed(False)
    cleanup_signals = install_qt_signal_wakeup(qt_app)

    try:
        asyncio.run(lifecycle.startup())
        backend = lifecycle.get_active_llm()
        search_provider = lifecycle.get_active_search()
        memory_store = lifecycle.get_memory_store()

        position_file = lifecycle.paths.data_dir / "desktop_positions.json"
        session_state_path = lifecycle.paths.data_dir / "session_state.json"
        reminder_db_path = lifecycle.paths.data_dir / "friday_wellness.db"
        tasks_db_path = lifecycle.paths.data_dir / "friday_tasks.db"
        briefing_cache_path = lifecycle.paths.data_dir / "briefing_cache.json"
        user_tips_path = lifecycle.paths.data_dir / "user_tips.json"
        controller = DesktopController(
            qt_app=qt_app,
            backend=backend,
            search_provider=search_provider,
            config=lifecycle.config,
            position_file=position_file,
            session_state_path=session_state_path,
            reminder_db_path=reminder_db_path,
            user_tips_path=user_tips_path,
            user_config_path=config_path or lifecycle.paths.user_config_file,
            memory_store=memory_store,
            tasks_db_path=tasks_db_path,
            briefing_cache_path=briefing_cache_path,
        )
        qt_app.aboutToQuit.connect(controller.shutdown)
        from friday.firstrun import maybe_run_first_run_check

        maybe_run_first_run_check(
            controller.worker.engine.model_name,
            host=controller.worker.engine.ollama_host,
        )
        controller.start()
        return int(qt_app.exec())
    finally:
        cleanup_signals()
        lock_file.unlock()
