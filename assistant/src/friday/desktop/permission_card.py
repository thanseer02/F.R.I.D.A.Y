"""Compact inline permission confirmation card for safe system tools."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from friday.desktop.theme import PanelMetrics, ThemePalette


class PermissionCard(QFrame):
    """Inline confirmation card showing tool name, exact arguments, and Allow/Deny buttons."""

    decision_made = Signal(str)  # "allow_once" | "always_allow" | "deny"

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
        self.setObjectName("PermissionCard")

        vl = QVBoxLayout(self)
        vl.setContentsMargins(8, 6, 8, 6)
        vl.setSpacing(4)

        self._title_lbl = QLabel("Permission required", self)
        self._title_lbl.setWordWrap(True)
        vl.addWidget(self._title_lbl)

        self._args_lbl = QLabel("", self)
        self._args_lbl.setWordWrap(True)
        vl.addWidget(self._args_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self._allow_once_btn = QPushButton("Allow once", self)
        self._allow_once_btn.clicked.connect(lambda: self._emit("allow_once"))
        self._always_btn = QPushButton("Always allow", self)
        self._always_btn.clicked.connect(lambda: self._emit("always_allow"))
        self._deny_btn = QPushButton("Deny", self)
        self._deny_btn.clicked.connect(lambda: self._emit("deny"))

        btn_row.addWidget(self._allow_once_btn)
        btn_row.addWidget(self._always_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._deny_btn)
        vl.addLayout(btn_row)

        self.apply_theme(palette)
        self.hide()

    def prompt(self, tool_name: str, args_text: str, can_always_allow: bool) -> None:
        self._title_lbl.setText(f"Friday wants to run: {tool_name}")
        self._args_lbl.setText(args_text or "(no arguments)")
        self._always_btn.setVisible(bool(can_always_allow))
        self.show()

    def _emit(self, decision: str) -> None:
        self.hide()
        self.decision_made.emit(decision)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        fs = max(10, self._metrics.chip_font_size)
        self.setStyleSheet(
            f"QFrame#PermissionCard {{ background-color: {palette.surface_alt}; "
            f"border: 1px solid {palette.accent}; border-radius: 8px; }}"
        )
        self._title_lbl.setStyleSheet(
            f"color: {palette.text}; font-size: {fs}px; font-weight: 700; border: none;"
        )
        self._args_lbl.setStyleSheet(
            f"color: {palette.text_muted}; font-size: {max(9, fs - 1)}px; border: none;"
        )
        btn_css = (
            f"QPushButton {{ background-color: {palette.surface}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 5px; padding: 2px 7px; font-size: {fs}px; }}"
            f"QPushButton:hover {{ border-color: {palette.accent}; color: {palette.accent}; }}"
        )
        self._allow_once_btn.setStyleSheet(btn_css)
        self._always_btn.setStyleSheet(btn_css)
        self._deny_btn.setStyleSheet(
            f"QPushButton {{ background-color: {palette.surface}; color: {palette.danger}; "
            f"border: 1px solid {palette.border}; border-radius: 5px; padding: 2px 7px; font-size: {fs}px; }}"
        )
