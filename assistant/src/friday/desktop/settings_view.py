"""Compact Settings view embedded inside ChatPanel for address-name preferences."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from friday.core.address import normalize_names
from friday.desktop.theme import PanelMetrics, ThemePalette

_MODE_ITEMS: list[tuple[str, str]] = [
    ("Rotate in order", "round_robin"),
    ("Random", "random_no_repeat"),
]

_FREQ_ITEMS: list[tuple[str, str]] = [
    ("Always", "always"),
    ("Often", "often"),
    ("Rarely", "rarely"),
    ("Never", "never"),
]


class SettingsView(QWidget):
    """Compact user-addressing & tools settings panel whose edits apply immediately."""

    back_requested = Signal()
    address_settings_changed = Signal(list, str, str)  # names, mode, frequency
    tools_settings_changed = Signal(list, list, list)  # enabled_tools, allowed_folders, allowed_apps
    activity_requested = Signal()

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

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(max(4, self._metrics.layout_spacing))

        header = QHBoxLayout()
        header.setSpacing(4)
        title = QLabel("Settings", self)
        title.setObjectName("PanelTitle")
        self._back_btn = QPushButton("Back", self)
        self._back_btn.setMinimumHeight(max(24, self._metrics.icon_btn_size))
        self._back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._back_btn)
        root.addLayout(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        body = QWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(6)

        self._section_lbl = QLabel("How Friday addresses you", body)
        self._section_lbl.setObjectName("PanelStatus")
        layout.addWidget(self._section_lbl)

        self._names_lbl = QLabel("Names (comma-separated)", body)
        self._names_edit = QLineEdit("boss, sir, tans", body)
        self._names_edit.setPlaceholderText("boss, sir, tans")
        self._names_edit.setToolTip("Comma-separated names rotated by Friday")
        self._names_edit.textEdited.connect(self._emit_changed)
        layout.addWidget(self._names_lbl)
        layout.addWidget(self._names_edit)

        self._mode_lbl = QLabel("Mode", body)
        self._mode_combo = QComboBox(body)
        for label, value in _MODE_ITEMS:
            self._mode_combo.addItem(label, value)
        self._mode_combo.setCurrentIndex(1)
        self._mode_combo.currentIndexChanged.connect(self._emit_changed)
        layout.addWidget(self._mode_lbl)
        layout.addWidget(self._mode_combo)

        self._freq_lbl = QLabel("Frequency", body)
        self._freq_combo = QComboBox(body)
        for label, value in _FREQ_ITEMS:
            self._freq_combo.addItem(label, value)
        self._freq_combo.setCurrentIndex(1)
        self._freq_combo.currentIndexChanged.connect(self._emit_changed)
        layout.addWidget(self._freq_lbl)
        layout.addWidget(self._freq_combo)

        self._hint_lbl = QLabel(
            "Changes apply right away. You can also say 'call me X' or 'stop calling me boss' in chat.",
            body,
        )
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setObjectName("PanelStatus")
        layout.addWidget(self._hint_lbl)

        self._tools_hdr = QLabel("Safe system tools", body)
        self._tools_hdr.setObjectName("PanelStatus")
        layout.addWidget(self._tools_hdr)

        self._tool_checks: dict[str, QCheckBox] = {}
        for tname in (
            "system_info",
            "set_timer",
            "open_app",
            "open_folder",
            "open_file",
            "volume",
            "mute",
            "clipboard_get",
            "clipboard_set",
            "screenshot_to_file",
            "create_note_file",
        ):
            chk = QCheckBox(tname, body)
            chk.toggled.connect(self._emit_tools_changed)
            self._tool_checks[tname] = chk
            layout.addWidget(chk)

        self._folders_lbl = QLabel("Allowed folders (comma-separated)", body)
        self._folders_edit = QLineEdit("~/Documents/Friday", body)
        self._folders_edit.textEdited.connect(self._emit_tools_changed)
        layout.addWidget(self._folders_lbl)
        layout.addWidget(self._folders_edit)

        self._apps_lbl = QLabel("Allowed apps (comma-separated)", body)
        self._apps_edit = QLineEdit("", body)
        self._apps_edit.setPlaceholderText("Safari, Notes, Calculator")
        self._apps_edit.textEdited.connect(self._emit_tools_changed)
        layout.addWidget(self._apps_lbl)
        layout.addWidget(self._apps_edit)

        self._activity_btn = QPushButton("Activity log", body)
        self._activity_btn.clicked.connect(self.activity_requested.emit)
        layout.addWidget(self._activity_btn)

        self._activity_lbl = QLabel("", body)
        self._activity_lbl.setWordWrap(True)
        self._activity_lbl.hide()
        layout.addWidget(self._activity_lbl)

        layout.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)
        self.apply_theme(palette)

    def set_values(self, names: list[str], mode: str, frequency: str) -> None:
        """Populate UI controls without emitting redundant change signals."""
        self._updating_ui = True
        try:
            self._names_edit.setText(", ".join(names))
            mode_idx = self._mode_combo.findData(mode)
            if mode_idx >= 0:
                self._mode_combo.setCurrentIndex(mode_idx)
            freq_idx = self._freq_combo.findData(frequency)
            if freq_idx >= 0:
                self._freq_combo.setCurrentIndex(freq_idx)
        finally:
            self._updating_ui = False

    def set_tool_values(
        self,
        enabled_tools: list[str],
        allowed_folders: list[str],
        allowed_apps: list[str],
    ) -> None:
        self._updating_ui = True
        try:
            enabled_set = set(enabled_tools)
            for name, chk in self._tool_checks.items():
                chk.setChecked(name in enabled_set)
            self._folders_edit.setText(", ".join(allowed_folders))
            self._apps_edit.setText(", ".join(allowed_apps))
        finally:
            self._updating_ui = False

    def set_activity_lines(self, lines: list[str]) -> None:
        if not lines:
            self._activity_lbl.setText("No tool activity recorded yet.")
        else:
            self._activity_lbl.setText("\n".join(lines[:15]))
        self._activity_lbl.show()

    def _emit_tools_changed(self) -> None:
        if self._updating_ui:
            return
        enabled = [name for name, chk in self._tool_checks.items() if chk.isChecked()]
        folders = [p.strip() for p in self._folders_edit.text().split(",") if p.strip()]
        apps = [a.strip() for a in self._apps_edit.text().split(",") if a.strip()]
        self.tools_settings_changed.emit(enabled, folders, apps)

    def _emit_changed(self) -> None:
        if self._updating_ui:
            return
        names = normalize_names(self._names_edit.text())
        mode = str(self._mode_combo.currentData() or "random_no_repeat")
        freq = str(self._freq_combo.currentData() or "often")
        self.address_settings_changed.emit(names, mode, freq)

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply light/dark colors to labels and controls."""
        self._palette = palette
        fs = self._metrics.chip_font_size
        for lbl in (self._names_lbl, self._mode_lbl, self._freq_lbl, self._folders_lbl, self._apps_lbl):
            lbl.setStyleSheet(f"color: {palette.text}; font-size: {fs}px; font-weight: 600;")
        field_ss = (
            f"background-color: {palette.bg}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 7px; padding: 4px 6px; font-size: {fs}px;"
        )
        self._names_edit.setStyleSheet(field_ss)
        self._mode_combo.setStyleSheet(field_ss)
        self._freq_combo.setStyleSheet(field_ss)
        self._folders_edit.setStyleSheet(field_ss)
        self._apps_edit.setStyleSheet(field_ss)
        self._activity_lbl.setStyleSheet(f"color: {palette.text_muted}; font-size: {max(9, fs - 1)}px;")
        for chk in self._tool_checks.values():
            chk.setStyleSheet(f"color: {palette.text}; font-size: {fs}px;")
