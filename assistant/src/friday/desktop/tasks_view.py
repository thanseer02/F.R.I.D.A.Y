"""Compact Tasks & Notes view embedded inside ChatPanel."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from friday.core.tasks.models import Note, Task
from friday.desktop.theme import PanelMetrics, ThemePalette


class TasksView(QWidget):
    """Compact two-tab (Tasks / Notes) manager inside the 300x380 panel."""

    back_requested = Signal()
    visibility_changed = Signal(bool)
    show_completed_toggled = Signal(bool)
    task_quick_added = Signal(str)
    task_toggled = Signal(int, bool)
    task_snoozed = Signal(int)
    task_deleted = Signal(int)
    note_quick_added = Signal(str)
    note_search_changed = Signal(str)
    note_edited = Signal(int, str, str)
    note_deleted = Signal(int)
    export_requested = Signal(str, str)  # fmt ("md" | "json"), path

    def __init__(
        self,
        palette: ThemePalette,
        *,
        metrics: PanelMetrics | None = None,
        parent: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._metrics = metrics or PanelMetrics.from_config()
        self._tasks: list[Task] = []
        self._notes: list[Note] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(max(4, self._metrics.layout_spacing))

        header = QHBoxLayout()
        header.setSpacing(4)
        self._title_lbl = QLabel("Tasks & Notes", self)
        self._title_lbl.setObjectName("PanelTitle")
        self._back_btn = QPushButton("Back", self)
        self._back_btn.setMinimumHeight(max(22, self._metrics.icon_btn_size))
        self._back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(self._title_lbl)
        header.addStretch(1)
        header.addWidget(self._back_btn)
        root.addLayout(header)

        self._tabs = QTabWidget(self)
        root.addWidget(self._tabs, stretch=1)

        # ── Tasks tab ───────────────────────────────────────────────────────────
        tasks_tab = QWidget(self._tabs)
        tl = QVBoxLayout(tasks_tab)
        tl.setContentsMargins(4, 6, 4, 4)
        tl.setSpacing(5)

        t_add_row = QHBoxLayout()
        t_add_row.setSpacing(4)
        self._task_input = QLineEdit(tasks_tab)
        self._task_input.setPlaceholderText("Add task (e.g. Call bank tomorrow 5 pm)")
        self._task_input.returnPressed.connect(self._submit_task)
        self._task_add_btn = QPushButton("Add", tasks_tab)
        self._task_add_btn.clicked.connect(self._submit_task)
        t_add_row.addWidget(self._task_input, stretch=1)
        t_add_row.addWidget(self._task_add_btn)
        tl.addLayout(t_add_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(4)
        self._show_done_chk = QCheckBox("Show completed", tasks_tab)
        self._show_done_chk.setChecked(True)
        self._show_done_chk.toggled.connect(self.show_completed_toggled.emit)
        self._summary_lbl = QLabel("0 due today", tasks_tab)
        filter_row.addWidget(self._show_done_chk)
        filter_row.addStretch(1)
        filter_row.addWidget(self._summary_lbl)
        tl.addLayout(filter_row)

        self._tasks_scroll = QScrollArea(tasks_tab)
        self._tasks_scroll.setWidgetResizable(True)
        self._tasks_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._tasks_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._tasks_body = QWidget(self._tasks_scroll)
        self._tasks_layout = QVBoxLayout(self._tasks_body)
        self._tasks_layout.setContentsMargins(0, 0, 2, 0)
        self._tasks_layout.setSpacing(4)
        self._tasks_scroll.setWidget(self._tasks_body)
        tl.addWidget(self._tasks_scroll, stretch=1)

        # ── Notes tab ───────────────────────────────────────────────────────────
        notes_tab = QWidget(self._tabs)
        nl = QVBoxLayout(notes_tab)
        nl.setContentsMargins(4, 6, 4, 4)
        nl.setSpacing(5)

        n_add_row = QHBoxLayout()
        n_add_row.setSpacing(4)
        self._note_input = QLineEdit(notes_tab)
        self._note_input.setPlaceholderText("Add note (Title - details #tag)")
        self._note_input.returnPressed.connect(self._submit_note)
        self._note_add_btn = QPushButton("Add", notes_tab)
        self._note_add_btn.clicked.connect(self._submit_note)
        n_add_row.addWidget(self._note_input, stretch=1)
        n_add_row.addWidget(self._note_add_btn)
        nl.addLayout(n_add_row)

        self._note_search = QLineEdit(notes_tab)
        self._note_search.setPlaceholderText("Search notes...")
        self._note_search.setClearButtonEnabled(True)
        self._note_search.textChanged.connect(self.note_search_changed.emit)
        nl.addWidget(self._note_search)

        self._notes_scroll = QScrollArea(notes_tab)
        self._notes_scroll.setWidgetResizable(True)
        self._notes_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._notes_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._notes_body = QWidget(self._notes_scroll)
        self._notes_layout = QVBoxLayout(self._notes_body)
        self._notes_layout.setContentsMargins(0, 0, 2, 0)
        self._notes_layout.setSpacing(4)
        self._notes_scroll.setWidget(self._notes_body)
        nl.addWidget(self._notes_scroll, stretch=1)

        self._tabs.addTab(tasks_tab, "Tasks")
        self._tabs.addTab(notes_tab, "Notes")

        self._status_lbl = QLabel("", self)
        self._status_lbl.setWordWrap(True)
        self._status_lbl.hide()
        root.addWidget(self._status_lbl)

        export_row = QHBoxLayout()
        export_row.setSpacing(4)
        self._export_md_btn = QPushButton("Export MD", self)
        self._export_md_btn.clicked.connect(lambda: self._prompt_export("md"))
        self._export_json_btn = QPushButton("Export JSON", self)
        self._export_json_btn.clicked.connect(lambda: self._prompt_export("json"))
        export_row.addWidget(self._export_md_btn)
        export_row.addWidget(self._export_json_btn)
        export_row.addStretch(1)
        root.addLayout(export_row)

        self.apply_theme(palette)
        self._rebuild_task_rows()
        self._rebuild_note_rows()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def show_completed(self) -> bool:
        return self._show_done_chk.isChecked()

    def current_note_query(self) -> str:
        return self._note_search.text().strip()

    def set_status_message(self, message: str) -> None:
        clean = message.strip()
        if not clean:
            self._status_lbl.clear()
            self._status_lbl.hide()
            return
        self._status_lbl.setText(clean)
        self._status_lbl.show()

    def set_data(
        self,
        tasks: list[Task],
        notes: list[Note],
        *,
        due_today_count: int = 0,
        overdue_count: int = 0,
    ) -> None:
        self._tasks = list(tasks)
        self._notes = list(notes)
        parts = [f"{due_today_count} today"]
        if overdue_count > 0:
            parts.append(f"{overdue_count} overdue")
        self._summary_lbl.setText(" · ".join(parts))
        self._rebuild_task_rows()
        self._rebuild_note_rows()

    def _submit_task(self) -> None:
        text = self._task_input.text().strip()
        if not text:
            return
        self._task_input.clear()
        self.task_quick_added.emit(text)

    def _submit_note(self) -> None:
        text = self._note_input.text().strip()
        if not text:
            return
        self._note_input.clear()
        self.note_quick_added.emit(text)

    def _prompt_edit_note(self, note: Note) -> None:
        if note.id is None:
            return
        combined = f"{note.title} - {note.body}" if note.body else note.title
        updated, ok = QInputDialog.getText(
            self,
            "Edit note",
            "Note (title - body):",
            text=combined,
        )
        if not ok or not updated.strip():
            return
        raw = updated.strip()
        if " - " in raw:
            t, b = raw.split(" - ", 1)
        else:
            t, b = raw, ""
        self.note_edited.emit(note.id, t.strip(), b.strip())

    def _prompt_export(self, fmt: str) -> None:
        default_name = "friday_tasks_notes.md" if fmt == "md" else "friday_tasks_notes.json"
        flt = "Markdown (*.md)" if fmt == "md" else "JSON (*.json)"
        path, _ = QFileDialog.getSaveFileName(self, f"Export {fmt.upper()}", default_name, flt)
        if path:
            self.export_requested.emit(fmt, path)

    def _due_badge_for_task(self, task: Task, now: datetime) -> tuple[str, str] | None:
        if task.due_at is None or task.done:
            return None
        due = task.due_at
        if due.tzinfo is not None and now.tzinfo is None:
            now_cmp = now.replace(tzinfo=due.tzinfo)
        elif due.tzinfo is None and now.tzinfo is not None:
            now_cmp = now.replace(tzinfo=None)
        else:
            now_cmp = now
        if due.date() < now_cmp.date() or due < now_cmp:
            return f"Overdue {due.strftime('%b %d %H:%M')}", "overdue"
        if due.date() == now_cmp.date():
            return f"Today {due.strftime('%H:%M')}", "today"
        return due.strftime("%b %d %H:%M"), "future"

    def _rebuild_task_rows(self) -> None:
        while self._tasks_layout.count():
            item = self._tasks_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        p = self._palette
        font_px = max(10, self._metrics.chip_font_size)
        if not self._tasks:
            empty = QLabel("No tasks yet.", self._tasks_body)
            empty.setStyleSheet(f"color: {p.text_muted}; font-size: {font_px}px; padding: 6px;")
            self._tasks_layout.addWidget(empty)
            self._tasks_layout.addStretch(1)
            return

        now = datetime.now()
        for task in self._tasks:
            row = QFrame(self._tasks_body)
            row.setObjectName("TaskRow")
            row.setStyleSheet(
                f"QFrame#TaskRow {{ background: {p.surface_alt}; border: 1px solid {p.border}; "
                "border-radius: 6px; }}"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(6, 5, 6, 5)
            rl.setSpacing(5)

            chk = QCheckBox(row)
            chk.setChecked(task.done)
            if task.id is not None:
                tid = task.id
                chk.toggled.connect(lambda checked, i=tid: self.task_toggled.emit(i, bool(checked)))
            rl.addWidget(chk, alignment=Qt.AlignmentFlag.AlignTop)

            mid = QVBoxLayout()
            mid.setContentsMargins(0, 0, 0, 0)
            mid.setSpacing(2)

            title_lbl = QLabel(task.title, row)
            title_lbl.setWordWrap(True)
            title_style = f"color: {p.text_muted if task.done else p.text}; font-size: {font_px}px; border: none;"
            if task.done:
                title_style += " text-decoration: line-through;"
            title_lbl.setStyleSheet(title_style)
            mid.addWidget(title_lbl)

            meta_row = QHBoxLayout()
            meta_row.setContentsMargins(0, 0, 0, 0)
            meta_row.setSpacing(4)
            badge = self._due_badge_for_task(task, now)
            if badge is not None:
                badge_text, kind = badge
                badge_lbl = QLabel(badge_text, row)
                if kind == "overdue":
                    badge_lbl.setStyleSheet(
                        "background: #f59e0b; color: #111827; border-radius: 4px; "
                        f"padding: 1px 5px; font-size: {max(9, font_px - 1)}px; font-weight: 600; border: none;"
                    )
                elif kind == "today":
                    badge_lbl.setStyleSheet(
                        f"background: {p.accent}; color: {p.accent_text}; border-radius: 4px; "
                        f"padding: 1px 5px; font-size: {max(9, font_px - 1)}px; font-weight: 600; border: none;"
                    )
                else:
                    badge_lbl.setStyleSheet(
                        f"background: {p.surface}; color: {p.text_muted}; border: 1px solid {p.border}; "
                        f"border-radius: 4px; padding: 1px 5px; font-size: {max(9, font_px - 1)}px;"
                    )
                meta_row.addWidget(badge_lbl)

            sub_parts: list[str] = []
            if task.list_name and task.list_name != "Inbox":
                sub_parts.append(task.list_name)
            if task.recurrence:
                sub_parts.append(task.recurrence)
            if sub_parts:
                sub_lbl = QLabel(" · ".join(sub_parts), row)
                sub_lbl.setStyleSheet(
                    f"color: {p.text_muted}; font-size: {max(9, font_px - 1)}px; border: none;"
                )
                meta_row.addWidget(sub_lbl)
            meta_row.addStretch(1)
            mid.addLayout(meta_row)
            rl.addLayout(mid, stretch=1)

            if task.due_at is not None and not task.done and task.id is not None:
                snz_btn = QPushButton("+10m", row)
                snz_btn.setFixedHeight(22)
                snz_btn.setToolTip("Snooze task 10 minutes")
                snz_btn.setStyleSheet(
                    f"QPushButton {{ background: {p.surface}; color: {p.text_muted}; "
                    f"border: 1px solid {p.border}; border-radius: 5px; padding: 1px 4px; "
                    f"font-size: {max(9, font_px - 1)}px; }}"
                )
                tid = task.id
                snz_btn.clicked.connect(lambda _c=False, i=tid: self.task_snoozed.emit(i))
                rl.addWidget(snz_btn, alignment=Qt.AlignmentFlag.AlignTop)

            del_btn = QPushButton("✕", row)
            del_btn.setFixedSize(22, 22)
            del_btn.setToolTip("Delete task")
            del_btn.setStyleSheet(
                f"QPushButton {{ background: {p.surface}; color: {p.text_muted}; "
                f"border: 1px solid {p.border}; border-radius: 5px; font-size: {max(9, font_px - 1)}px; }}"
                f"QPushButton:hover {{ color: {p.danger}; border-color: {p.danger}; }}"
            )
            if task.id is not None:
                tid = task.id
                del_btn.clicked.connect(lambda _c=False, i=tid: self.task_deleted.emit(i))
            rl.addWidget(del_btn, alignment=Qt.AlignmentFlag.AlignTop)
            self._tasks_layout.addWidget(row)

        self._tasks_layout.addStretch(1)

    def _rebuild_note_rows(self) -> None:
        while self._notes_layout.count():
            item = self._notes_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        p = self._palette
        font_px = max(10, self._metrics.chip_font_size)
        if not self._notes:
            empty = QLabel(
                "No matching notes." if self.current_note_query() else "No notes saved yet.",
                self._notes_body,
            )
            empty.setStyleSheet(f"color: {p.text_muted}; font-size: {font_px}px; padding: 6px;")
            self._notes_layout.addWidget(empty)
            self._notes_layout.addStretch(1)
            return

        for note in self._notes:
            row = QFrame(self._notes_body)
            row.setObjectName("NoteRow")
            row.setStyleSheet(
                f"QFrame#NoteRow {{ background: {p.surface_alt}; border: 1px solid {p.border}; "
                "border-radius: 6px; }}"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(6, 5, 6, 5)
            rl.setSpacing(4)

            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            t_lbl = QLabel(note.title, row)
            t_lbl.setWordWrap(True)
            t_lbl.setStyleSheet(
                f"color: {p.text}; font-size: {font_px}px; font-weight: 600; border: none;"
            )
            col.addWidget(t_lbl)
            if note.body and note.body != note.title:
                b_lbl = QLabel(note.body[:160], row)
                b_lbl.setWordWrap(True)
                b_lbl.setStyleSheet(
                    f"color: {p.text_muted}; font-size: {max(9, font_px - 1)}px; border: none;"
                )
                col.addWidget(b_lbl)
            if note.tags:
                tag_lbl = QLabel(" ".join(f"#{t}" for t in note.tags), row)
                tag_lbl.setStyleSheet(
                    f"color: {p.accent}; font-size: {max(9, font_px - 1)}px; border: none;"
                )
                col.addWidget(tag_lbl)
            rl.addLayout(col, stretch=1)

            edit_btn = QPushButton("Edit", row)
            edit_btn.setFixedHeight(22)
            edit_btn.setStyleSheet(
                f"QPushButton {{ background: {p.surface}; color: {p.text}; "
                f"border: 1px solid {p.border}; border-radius: 5px; padding: 1px 6px; "
                f"font-size: {max(9, font_px - 1)}px; }}"
            )
            edit_btn.clicked.connect(lambda _c=False, n=note: self._prompt_edit_note(n))

            del_btn = QPushButton("✕", row)
            del_btn.setFixedSize(22, 22)
            del_btn.setStyleSheet(
                f"QPushButton {{ background: {p.surface}; color: {p.text_muted}; "
                f"border: 1px solid {p.border}; border-radius: 5px; font-size: {max(9, font_px - 1)}px; }}"
                f"QPushButton:hover {{ color: {p.danger}; border-color: {p.danger}; }}"
            )
            if note.id is not None:
                nid = note.id
                del_btn.clicked.connect(lambda _c=False, i=nid: self.note_deleted.emit(i))

            rl.addWidget(edit_btn, alignment=Qt.AlignmentFlag.AlignTop)
            rl.addWidget(del_btn, alignment=Qt.AlignmentFlag.AlignTop)
            self._notes_layout.addWidget(row)

        self._notes_layout.addStretch(1)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        m = self._metrics
        btn_css = (
            f"QPushButton {{ background: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 8px; "
            f"font-size: {m.chip_font_size}px; }}"
            f"QPushButton:hover {{ border-color: {palette.accent}; color: {palette.accent}; }}"
        )
        edit_css = (
            f"QLineEdit {{ background: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 7px; "
            f"font-size: {m.chip_font_size}px; }}"
        )
        self._back_btn.setStyleSheet(btn_css)
        self._task_add_btn.setStyleSheet(btn_css)
        self._note_add_btn.setStyleSheet(btn_css)
        self._export_md_btn.setStyleSheet(btn_css)
        self._export_json_btn.setStyleSheet(btn_css)
        self._task_input.setStyleSheet(edit_css)
        self._note_input.setStyleSheet(edit_css)
        self._note_search.setStyleSheet(edit_css)
        self._show_done_chk.setStyleSheet(
            f"QCheckBox {{ color: {palette.text}; font-size: {m.chip_font_size}px; }}"
        )
        self._summary_lbl.setStyleSheet(
            f"color: {palette.text_muted}; font-size: {max(9, m.chip_font_size - 1)}px;"
        )
        self._title_lbl.setStyleSheet(
            f"color: {palette.text}; font-size: {max(12, m.font_size + 1)}px; font-weight: 600;"
        )
        self._status_lbl.setStyleSheet(
            f"color: {palette.accent}; font-size: {max(10, m.chip_font_size)}px;"
        )
        self._tabs.setStyleSheet(
            f"QTabWidget::pane {{ border: 1px solid {palette.border}; border-radius: 6px; }}"
            f"QTabBar::tab {{ background: {palette.surface_alt}; color: {palette.text_muted}; "
            f"padding: 4px 10px; border-top-left-radius: 6px; border-top-right-radius: 6px; "
            f"font-size: {m.chip_font_size}px; }}"
            f"QTabBar::tab:selected {{ background: {palette.surface}; color: {palette.text}; font-weight: 600; }}"
        )
        self._rebuild_task_rows()
        self._rebuild_note_rows()
