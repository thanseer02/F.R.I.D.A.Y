"""Compact Daily Briefing view embedded inside ChatPanel."""

from __future__ import annotations

import html
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from friday.core.briefing.builder import BriefingData
from friday.desktop.theme import PanelMetrics, ThemePalette


class BriefingCard(QWidget):
    """Compact on-demand briefing card with clickable headlines, refresh, skip, and city setup."""

    back_requested = Signal()
    visibility_changed = Signal(bool)
    refresh_requested = Signal()
    skip_today_requested = Signal()
    city_saved = Signal(str)
    open_tasks_requested = Signal()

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
        self._data: BriefingData | None = None
        self._asking_city = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(max(4, self._metrics.layout_spacing))

        header = QHBoxLayout()
        header.setSpacing(4)
        self._title_lbl = QLabel("Daily Briefing", self)
        self._title_lbl.setObjectName("PanelTitle")
        self._back_btn = QPushButton("Back", self)
        self._back_btn.setMinimumHeight(max(22, self._metrics.icon_btn_size))
        self._back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(self._title_lbl)
        header.addStretch(1)
        header.addWidget(self._back_btn)
        root.addLayout(header)

        # Inline city setup prompt (only shown when [briefing] city is empty or editing)
        self._city_box = QFrame(self)
        self._city_box.setObjectName("CitySetupFrame")
        c_layout = QHBoxLayout(self._city_box)
        c_layout.setContentsMargins(6, 5, 6, 5)
        c_layout.setSpacing(4)
        self._city_edit = QLineEdit(self._city_box)
        self._city_edit.setPlaceholderText("City for weather (e.g. London)")
        self._city_edit.returnPressed.connect(self._on_save_city)
        self._city_save_btn = QPushButton("Save", self._city_box)
        self._city_save_btn.clicked.connect(self._on_save_city)
        c_layout.addWidget(self._city_edit, stretch=1)
        c_layout.addWidget(self._city_save_btn)
        self._city_box.hide()
        root.addWidget(self._city_box)

        self._offline_lbl = QLabel("", self)
        self._offline_lbl.setObjectName("OfflineNote")
        self._offline_lbl.setWordWrap(True)
        self._offline_lbl.hide()
        root.addWidget(self._offline_lbl)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._body = QWidget(self._scroll)
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.setContentsMargins(0, 0, 2, 0)
        self._body_layout.setSpacing(5)
        self._scroll.setWidget(self._body)
        root.addWidget(self._scroll, stretch=1)

        footer = QHBoxLayout()
        footer.setSpacing(4)
        self._refresh_btn = QPushButton("Refresh", self)
        self._refresh_btn.clicked.connect(self._on_refresh_clicked)
        self._city_btn = QPushButton("City", self)
        self._city_btn.setToolTip("Set city for weather")
        self._city_btn.clicked.connect(self._toggle_city_prompt)
        self._skip_btn = QPushButton("Skip today", self)
        self._skip_btn.clicked.connect(self.skip_today_requested.emit)
        footer.addWidget(self._refresh_btn)
        footer.addWidget(self._city_btn)
        footer.addStretch(1)
        footer.addWidget(self._skip_btn)
        root.addLayout(footer)

        self.apply_theme(palette)
        self._render_empty("Click Refresh to load today's briefing.")

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def has_data(self) -> bool:
        return self._data is not None

    def set_loading(self, loading: bool = True) -> None:
        self._refresh_btn.setEnabled(not loading)
        if loading:
            self._offline_lbl.hide()
            self._render_empty("Loading daily briefing...")

    def set_briefing(self, data: BriefingData) -> None:
        self._refresh_btn.setEnabled(True)
        self._data = data
        if data.needs_city and not self._asking_city:
            self._city_box.show()
        elif not data.needs_city and not self._asking_city:
            self._city_box.hide()

        if data.offline_sections:
            ts = f" (last updated {data.last_updated})" if data.last_updated else ""
            self._offline_lbl.setText(
                f"Offline — showing cached {', '.join(data.offline_sections)}{ts}"
            )
            self._offline_lbl.show()
        else:
            self._offline_lbl.hide()

        self._rebuild_sections(data)

    def _on_refresh_clicked(self) -> None:
        self.set_loading(True)
        self.refresh_requested.emit()

    def _toggle_city_prompt(self) -> None:
        self._asking_city = not self._city_box.isVisible()
        self._city_box.setVisible(self._asking_city)
        if self._asking_city:
            self._city_edit.setFocus()

    def _on_save_city(self) -> None:
        city = " ".join(self._city_edit.text().strip().split())
        if not city:
            return
        self._asking_city = False
        self._city_box.hide()
        self.set_loading(True)
        self.city_saved.emit(city)

    def _clear_body(self) -> None:
        while self._body_layout.count():
            item = self._body_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_empty(self, message: str) -> None:
        self._clear_body()
        lbl = QLabel(message, self._body)
        lbl.setObjectName("BriefMuted")
        lbl.setWordWrap(True)
        self._body_layout.addWidget(lbl)
        self._body_layout.addStretch(1)

    def _make_section_card(self, icon_glyph: str, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(self._body)
        card.setObjectName("BriefSection")
        vl = QVBoxLayout(card)
        vl.setContentsMargins(7, 6, 7, 6)
        vl.setSpacing(3)
        hdr = QLabel(f"{icon_glyph}  {title}", card)
        hdr.setObjectName("BriefSecTitle")
        vl.addWidget(hdr)
        return card, vl

    def _rebuild_sections(self, data: BriefingData) -> None:
        self._clear_body()

        intro = QLabel(data.greeting_line, self._body)
        intro.setObjectName("BriefText")
        intro.setWordWrap(True)
        self._body_layout.addWidget(intro)

        if data.polished and data.summary_text:
            polish_card, pl = self._make_section_card("✦", "Summary")
            sum_lbl = QLabel(data.summary_text, polish_card)
            sum_lbl.setObjectName("BriefText")
            sum_lbl.setWordWrap(True)
            pl.addWidget(sum_lbl)
            self._body_layout.addWidget(polish_card)

        # 1. Weather
        w_card, wl = self._make_section_card("☀", "Weather")
        if data.weather is not None:
            w = data.weather
            main = QLabel(
                f"{w.city}: {w.temperature:.0f}{w.unit_symbol} · {w.condition}",
                w_card,
            )
            main.setObjectName("BriefStrong")
            main.setWordWrap(True)
            sub = QLabel(
                f"High {w.high:.0f}{w.unit_symbol} / Low {w.low:.0f}{w.unit_symbol} · Rain {w.rain_chance}%",
                w_card,
            )
            sub.setObjectName("BriefMuted")
            wl.addWidget(main)
            wl.addWidget(sub)
        elif data.needs_city:
            msg = QLabel("Set your city above for local weather.", w_card)
            msg.setObjectName("BriefMuted")
            msg.setWordWrap(True)
            wl.addWidget(msg)
        else:
            msg = QLabel(data.weather_error or "Weather unavailable.", w_card)
            msg.setObjectName("BriefMuted")
            msg.setWordWrap(True)
            wl.addWidget(msg)
        self._body_layout.addWidget(w_card)

        # 2. Tasks & Reminders
        s_card, sl = self._make_section_card("✓", "Today")
        total_tasks = len(data.tasks_overdue) + len(data.tasks_due)
        sched_row = QHBoxLayout()
        sched_row.setContentsMargins(0, 0, 0, 0)
        sched_row.setSpacing(4)
        over_str = f" ({len(data.tasks_overdue)} overdue)" if data.tasks_overdue else ""
        s_txt = QLabel(
            f"{total_tasks} task{'s' if total_tasks != 1 else ''} due{over_str} · "
            f"{data.reminders_remaining} reminder{'s' if data.reminders_remaining != 1 else ''} left",
            s_card,
        )
        s_txt.setObjectName("BriefText")
        s_txt.setWordWrap(True)
        sched_row.addWidget(s_txt, stretch=1)
        if total_tasks > 0:
            open_btn = QPushButton("Open", s_card)
            open_btn.setObjectName("BriefInlineBtn")
            open_btn.setFixedHeight(20)
            open_btn.clicked.connect(self.open_tasks_requested.emit)
            sched_row.addWidget(open_btn)
        sl.addLayout(sched_row)
        self._body_layout.addWidget(s_card)

        # 3. Headlines (top 3 clickable links)
        h_card, hl = self._make_section_card("◈", "Headlines")
        top = data.headlines[:3]
        if top:
            for item in top:
                safe_title = html.escape(item.title)
                safe_src = html.escape(item.source)
                if item.url:
                    safe_url = html.escape(item.url, quote=True)
                    markup = (
                        f"<a href='{safe_url}' style='color: {self._palette.accent}; text-decoration: none;'>"
                        f"{safe_title}</a> "
                        f"<span style='color: {self._palette.text_muted};'>— {safe_src}</span>"
                    )
                else:
                    markup = (
                        f"{safe_title} "
                        f"<span style='color: {self._palette.text_muted};'>— {safe_src}</span>"
                    )
                link_lbl = QLabel(markup, h_card)
                link_lbl.setObjectName("BriefText")
                link_lbl.setWordWrap(True)
                link_lbl.setOpenExternalLinks(False)
                link_lbl.linkActivated.connect(lambda href: QDesktopServices.openUrl(QUrl(href)))
                hl.addWidget(link_lbl)
        else:
            err = QLabel(data.headlines_error or "No headlines fetched.", h_card)
            err.setObjectName("BriefMuted")
            err.setWordWrap(True)
            hl.addWidget(err)
        self._body_layout.addWidget(h_card)

        # 4. Health tip
        if data.tip:
            t_card, tl = self._make_section_card("♥", "Wellness tip")
            tip_lbl = QLabel(data.tip, t_card)
            tip_lbl.setObjectName("BriefText")
            tip_lbl.setWordWrap(True)
            tl.addWidget(tip_lbl)
            self._body_layout.addWidget(t_card)

        self._body_layout.addStretch(1)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        m = self._metrics
        font_px = max(10, m.chip_font_size)
        small_px = max(9, font_px - 1)
        btn_css = (
            f"QPushButton {{ background-color: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 8px; "
            f"font-size: {font_px}px; }}"
            f"QPushButton:hover {{ border-color: {palette.accent}; color: {palette.accent}; }}"
        )
        self._back_btn.setStyleSheet(btn_css)
        self._refresh_btn.setStyleSheet(btn_css)
        self._city_btn.setStyleSheet(btn_css)
        self._skip_btn.setStyleSheet(btn_css)
        self._city_save_btn.setStyleSheet(btn_css)
        self._city_edit.setStyleSheet(
            f"QLineEdit {{ background-color: {palette.surface_alt}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; padding: 3px 7px; "
            f"font-size: {font_px}px; }}"
        )
        self._city_box.setStyleSheet(
            f"QFrame#CitySetupFrame {{ background-color: {palette.surface_alt}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; }}"
        )
        self._title_lbl.setStyleSheet(
            f"color: {palette.text}; font-size: {max(12, m.font_size + 1)}px; font-weight: 600;"
        )
        self._offline_lbl.setStyleSheet(
            f"background-color: #f59e0b; color: #111827; border-radius: 5px; "
            f"padding: 3px 6px; font-size: {small_px}px; font-weight: 600;"
        )
        self._body.setStyleSheet(
            f"QFrame#BriefSection {{ background-color: {palette.surface_alt}; "
            f"border: 1px solid {palette.border}; border-radius: 6px; }}"
            f"QLabel#BriefSecTitle {{ color: {palette.accent}; font-size: {small_px}px; font-weight: 700; border: none; }}"
            f"QLabel#BriefStrong {{ color: {palette.text}; font-size: {font_px}px; font-weight: 600; border: none; }}"
            f"QLabel#BriefText {{ color: {palette.text}; font-size: {font_px}px; border: none; }}"
            f"QLabel#BriefMuted {{ color: {palette.text_muted}; font-size: {small_px}px; border: none; }}"
            f"QPushButton#BriefInlineBtn {{ background-color: {palette.surface}; color: {palette.text}; "
            f"border: 1px solid {palette.border}; border-radius: 5px; padding: 1px 6px; font-size: {small_px}px; }}"
        )
        if self._data is not None:
            self._rebuild_sections(self._data)
