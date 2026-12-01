"""Compact long-term Memory view embedded inside ChatPanel."""

from __future__ import annotations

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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from friday.desktop.theme import PanelMetrics, ThemePalette
from friday.interfaces.memory import MemoryRecord


class MemoryView(QWidget):
    """Compact searchable list for inspecting, editing, exporting, and toggling memories."""

    back_requested = Signal()
    visibility_changed = Signal(bool)
    enabled_toggled = Signal(bool)
    search_changed = Signal(str)
    add_requested = Signal(str)
    edit_requested = Signal(int, str)
    delete_requested = Signal(int)
    clear_requested = Signal()
    export_requested = Signal(str)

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
        self._updating_ui = False
        self._records: list[MemoryRecord] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(max(4, self._metrics.layout_spacing))

        header = QHBoxLayout()
        header.setSpacing(4)
        self._title_lbl = QLabel("Memory", self)
        self._title_lbl.setObjectName("PanelTitle")
        self._back_btn = QPushButton("Back", self)
        self._back_btn.setMinimumHeight(max(22, self._metrics.icon_btn_size))
        self._back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(self._title_lbl)
        header.addStretch(1)
        header.addWidget(self._back_btn)
        root.addLayout(header)

        toggle_row = QHBoxLayout()
        toggle_row.setContentsMargins(0, 0, 0, 0)
        toggle_row.setSpacing(4)
        self._enabled_chk = QCheckBox("Memory enabled", self)
        self._enabled_chk.setChecked(True)
        self._enabled_chk.toggled.connect(self._on_enabled_toggled)
        self._count_lbl = QLabel("0 items", self)
        self._count_lbl.setObjectName("PanelStatus")
        toggle_row.addWidget(self._enabled_chk)
        toggle_row.addStretch(1)
        toggle_row.addWidget(self._count_lbl)
        root.addLayout(toggle_row)

        self._search_edit = QLineEdit(self)
        self._search_edit.setPlaceholderText("Search memories...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.textChanged.connect(self.search_changed.emit)
        root.addWidget(self._search_edit)

        self._status_lbl = QLabel("", self)
        self._status_lbl.setObjectName("PanelStatus")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.hide()
        root.addWidget(self._status_lbl)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._list_body = QWidget(self._scroll)
        self._list_layout = QVBoxLayout(self._list_body)
        self._list_layout.setContentsMargins(0, 0, 2, 0)
        self._list_layout.setSpacing(4)
        self._scroll.setWidget(self._list_body)
        root.addWidget(self._scroll, stretch=1)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(4)
        self._add_btn = QPushButton("Add", self)
        self._add_btn.clicked.connect(self._prompt_add)
        self._export_btn = QPushButton("Export JSON", self)
        self._export_btn.clicked.connect(self._prompt_export)
        self._clear_btn = QPushButton("Delete all", self)
        self._clear_btn.clicked.connect(self._prompt_clear)
        actions.addWidget(self._add_btn)
        actions.addWidget(self._export_btn)
        actions.addStretch(1)
        actions.addWidget(self._clear_btn)
        root.addLayout(actions)

        self.apply_theme(palette)
        self._rebuild_rows()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def current_search_query(self) -> str:
        """Return the current filter box text."""
        return self._search_edit.text().strip()

    def set_memory_enabled(self, enabled: bool) -> None:
        """Update the Memory enabled checkbox without triggering a save signal."""
        self._updating_ui = True
        try:
            self._enabled_chk.setChecked(bool(enabled))
        finally:
            self._updating_ui = False

    def set_status_message(self, message: str) -> None:
        """Show a short status or validation hint inside the Memory view."""
        clean = message.strip()
        if not clean:
            self._status_lbl.clear()
            self._status_lbl.hide()
            return
        self._status_lbl.setText(clean)
        self._status_lbl.show()

    def set_memories(self, records: list[MemoryRecord]) -> None:
        """Populate the scrollable list with MemoryRecord entries."""
        self._records = list(records)
        count = len(self._records)
        self._count_lbl.setText(f"{count} item" if count == 1 else f"{count} items")
        self._clear_btn.setEnabled(count > 0 or bool(self.current_search_query()))
        self._rebuild_rows()

    def _on_enabled_toggled(self, checked: bool) -> None:
        if self._updating_ui:
            return
        self.enabled_toggled.emit(bool(checked))

    def _prompt_add(self) -> None:
        text, ok = QInputDialog.getText(
            self,
            "Add memory",
            "Fact or preference for Friday to remember:",
        )
        if ok and text.strip():
            self.add_requested.emit(text.strip())

    def _prompt_edit(self, record: MemoryRecord) -> None:
        updated, ok = QInputDialog.getText(
            self,
            "Edit memory",
            "Update remembered text:",
            text=record.text,
        )
        if ok and updated.strip() and updated.strip() != record.text:
            self.edit_requested.emit(record.id, updated.strip())

    def _prompt_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export memories as JSON",
            "friday_memories.json",
            "JSON Files (*.json)",
        )
        if path:
            self.export_requested.emit(path)

    def _prompt_clear(self) -> None:
        reply = QMessageBox.question(
            self,
            "Delete all memories",
            "Delete all saved memories? This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.clear_requested.emit()

    def _rebuild_rows(self) -> None:
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        p = self._palette
        m = self._metrics
        font_px = max(10, m.chip_font_size)
        if not self._records:
            empty = QLabel(
                "No matching memories." if self.current_search_query() else "No memories saved yet.",
                self._list_body,
            )
            empty.setObjectName("PanelStatus")
            empty.setWordWrap(True)
            empty.setStyleSheet(f"color: {p.text_muted}; font-size: {font_px}px; padding: 6px;")
            self._list_layout.addWidget(empty)
            self._list_layout.addStretch(1)
            return

        for rec in self._records:
            row = QFrame(self._list_body)
            row.setObjectName("MemoryRow")
            row.setStyleSheet(
                f"QFrame#MemoryRow {{ background: {p.surface_alt}; border: 1px solid {p.border}; "
                "border-radius: 6px; }}"
            )
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(6, 5, 6, 5)
            row_layout.setSpacing(4)

            text_col = QVBoxLayout()
            text_col.setContentsMargins(0, 0, 0, 0)
            text_col.setSpacing(2)
            text_lbl = QLabel(rec.text, row)
            text_lbl.setWordWrap(True)
            text_lbl.setStyleSheet(f"color: {p.text}; font-size: {font_px}px; border: none;")
            meta_lbl = QLabel(f"{rec.category} · {rec.source}", row)
            meta_lbl.setStyleSheet(
                f"color: {p.text_muted}; font-size: {max(9, font_px - 1)}px; border: none;"
            )
            text_col.addWidget(text_lbl)
            text_col.addWidget(meta_lbl)
            row_layout.addLayout(text_col, stretch=1)

            edit_btn = QPushButton("Edit", row)
            edit_btn.setFixedHeight(22)
            edit_btn.setToolTip("Edit memory")
            edit_btn.setStyleSheet(
                f"QPushButton {{ background: {p.surface}; color: {p.text}; "
                f"border: 1px solid {p.border}; border-radius: 5px; padding: 1px 6px; "
                f"font-size: {max(9, font_px - 1)}px; }}"
            )
            edit_btn.clicked.connect(lambda _checked=False, r=rec: self._prompt_edit(r))

            del_btn = QPushButton("✕", row)
            del_btn.setFixedSize(22, 22)
            del_btn.setToolTip("Delete memory")
            del_btn.setStyleSheet(
                f"QPushButton {{ background: {p.surface}; color: {p.text_muted}; "
                f"border: 1px solid {p.border}; border-radius: 5px; font-size: {max(9, font_px - 1)}px; }}"
                f"QPushButton:hover {{ color: {p.danger}; border-color: {p.danger}; }}"
            )
            del_btn.clicked.connect(lambda _checked=False, mid=rec.id: self.delete_requested.emit(mid))

            row_layout.addWidget(edit_btn, alignment=Qt.AlignmentFlag.AlignTop)
            row_layout.addWidget(del_btn, alignment=Qt.AlignmentFlag.AlignTop)
            self._list_layout.addWidget(row)

        self._list_layout.addStretch(1)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply compact surface and button styling to match ChatPanel."""
        self._palette = palette
        m = self._metrics
        btn_css = (
            f"QPushButton {{ background: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 8px; "
            f"font-size: {m.chip_font_size}px; }}"
            f"QPushButton:hover {{ border-color: {palette.accent}; color: {palette.accent}; }}"
        )
        danger_css = (
            f"QPushButton {{ background: {palette.surface_alt}; color: {palette.danger}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 8px; "
            f"font-size: {m.chip_font_size}px; }}"
            f"QPushButton:hover {{ border-color: {palette.danger}; }}"
            f"QPushButton:disabled {{ color: {palette.text_muted}; }}"
        )
        edit_css = (
            f"QLineEdit {{ background: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 7px; "
            f"font-size: {m.chip_font_size}px; }}"
        )
        self._back_btn.setStyleSheet(btn_css)
        self._add_btn.setStyleSheet(btn_css)
        self._export_btn.setStyleSheet(btn_css)
        self._clear_btn.setStyleSheet(danger_css)
        self._search_edit.setStyleSheet(edit_css)
        self._enabled_chk.setStyleSheet(
            f"QCheckBox {{ color: {palette.text}; font-size: {m.chip_font_size}px; }}"
        )
        self._title_lbl.setStyleSheet(
            f"color: {palette.text}; font-size: {max(12, m.font_size + 1)}px; font-weight: 600;"
        )
        self._count_lbl.setStyleSheet(f"color: {palette.text_muted}; font-size: {max(10, m.chip_font_size)}px;")
        self._status_lbl.setStyleSheet(f"color: {palette.accent}; font-size: {max(10, m.chip_font_size)}px;")
        self._rebuild_rows()
