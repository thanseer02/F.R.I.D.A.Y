"""Compact resource stats view embedded inside ChatPanel."""

from __future__ import annotations

from collections import deque
import time
from typing import Any

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from friday.core.stats import (
    StatsSnapshot,
    format_clipboard_report,
    format_duration,
)
from friday.desktop.theme import PanelMetrics, ThemePalette

COLOR_GREEN = "#16a34a"
COLOR_AMBER = "#d97706"
COLOR_RED = "#dc2626"


def bar_color_for_percent(percent: float) -> str:
    """Return green (<60%), amber (60-85%), or red (>85%) bar hex color."""
    if percent < 60.0:
        return COLOR_GREEN
    if percent <= 85.0:
        return COLOR_AMBER
    return COLOR_RED


class _SparklineWidget(QWidget):
    """Lightweight QPainter sparkline for CPU % and RAM % (max 60 samples)."""

    def __init__(self, palette: ThemePalette, maxlen: int = 60, parent: Any | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self._cpu_points: deque[float] = deque(maxlen=max(2, maxlen))
        self._ram_points: deque[float] = deque(maxlen=max(2, maxlen))
        self.setFixedHeight(54)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def push(self, cpu_pct: float, ram_pct: float) -> None:
        self._cpu_points.append(max(0.0, min(100.0, cpu_pct)))
        self._ram_points.append(max(0.0, min(100.0, ram_pct)))
        self.update()

    def clear(self) -> None:
        self._cpu_points.clear()
        self._ram_points.clear()
        self.update()

    def count(self) -> int:
        return len(self._cpu_points)

    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)

        painter.setPen(QPen(QColor(self._palette.border), 1.0))
        painter.setBrush(QColor(self._palette.bg))
        painter.drawRoundedRect(rect, 8, 8)

        self._draw_series(painter, rect, self._ram_points, QColor(COLOR_AMBER))
        self._draw_series(painter, rect, self._cpu_points, QColor(self._palette.accent))

    @staticmethod
    def _draw_series(
        painter: QPainter,
        rect: Any,
        values: deque[float],
        color: QColor,
    ) -> None:
        if len(values) < 2:
            return
        path = QPainterPath()
        w = max(1, rect.width() - 8)
        h = max(1, rect.height() - 8)
        x0 = rect.left() + 4
        y0 = rect.bottom() - 4
        step = w / (len(values) - 1)
        for idx, val in enumerate(values):
            pt = QPointF(x0 + idx * step, y0 - (val / 100.0) * h)
            if idx == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        painter.setPen(QPen(color, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)


class StatsView(QWidget):
    """Compact stats card embedded in ChatPanel with 1s unload countdown and sparklines."""

    back_requested = Signal()
    free_memory_requested = Signal(str)
    visibility_changed = Signal(bool)
    high_memory_warning = Signal()

    def __init__(
        self,
        palette: ThemePalette,
        *,
        history_samples: int = 60,
        high_memory_percent: int = 90,
        metrics: PanelMetrics | None = None,
        parent: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._palette = palette
        self._metrics = metrics or PanelMetrics.from_config()
        self._high_mem_pct = float(high_memory_percent)
        self._consecutive_high_mem = 0
        self._last_high_mem_alert_ts: float | None = None
        self._last_snapshot: StatsSnapshot | None = None
        self._countdown_seconds: float | None = None

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._on_countdown_tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(max(4, self._metrics.layout_spacing))

        # Compact Header with Back button
        header = QHBoxLayout()
        header.setSpacing(4)
        title = QLabel("Stats", self)
        title.setObjectName("PanelTitle")
        self._back_btn = QPushButton("Back", self)
        self._back_btn.setMinimumHeight(max(24, self._metrics.icon_btn_size))
        self._back_btn.clicked.connect(self.back_requested.emit)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self._back_btn)
        root.addLayout(header)

        # Scrollable body so stats fit cleanly at 260x300
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        body = QWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(4)

        # Process & model readouts
        self._friday_label = QLabel("Friday: --", body)
        self._ollama_label = QLabel("Ollama: --", body)
        self._model_label = QLabel("Model: --", body)
        self._reply_label = QLabel("Last reply: --", body)

        for lbl in (
            self._friday_label,
            self._ollama_label,
            self._model_label,
            self._reply_label,
        ):
            lbl.setWordWrap(True)
            layout.addWidget(lbl)

        bar_h = self._metrics.stats_bar_height

        # System CPU bar
        self._sys_cpu_label = QLabel("System CPU: --%", body)
        self._sys_cpu_bar = QProgressBar(body)
        self._sys_cpu_bar.setRange(0, 100)
        self._sys_cpu_bar.setTextVisible(False)
        self._sys_cpu_bar.setFixedHeight(bar_h)
        layout.addWidget(self._sys_cpu_label)
        layout.addWidget(self._sys_cpu_bar)

        # System RAM bar
        self._sys_ram_label = QLabel("System RAM: -- / -- MB (--%)", body)
        self._sys_ram_bar = QProgressBar(body)
        self._sys_ram_bar.setRange(0, 100)
        self._sys_ram_bar.setTextVisible(False)
        self._sys_ram_bar.setFixedHeight(bar_h)
        layout.addWidget(self._sys_ram_label)
        layout.addWidget(self._sys_ram_bar)

        self._swap_label = QLabel("Swap: n/a", body)
        layout.addWidget(self._swap_label)

        # Sparkline (last 60 samples)
        spark_title = QLabel("History (CPU blue / RAM amber)", body)
        spark_title.setObjectName("PanelStatus")
        self._sparkline = _SparklineWidget(palette, maxlen=history_samples, parent=body)
        self._sparkline.setFixedHeight(max(36, round(42 * self._metrics.scale)))
        layout.addWidget(spark_title)
        layout.addWidget(self._sparkline)
        layout.addStretch(1)

        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        # Actions row
        actions = QHBoxLayout()
        actions.setSpacing(4)
        self._free_btn = QPushButton("Free memory", self)
        self._free_btn.setEnabled(False)
        self._free_btn.setMinimumHeight(24)
        self._free_btn.clicked.connect(self._on_free_clicked)

        self._copy_btn = QPushButton("Copy", self)
        self._copy_btn.setToolTip("Copy stats report")
        self._copy_btn.setMinimumHeight(24)
        self._copy_btn.clicked.connect(self.copy_report)

        actions.addWidget(self._free_btn)
        actions.addWidget(self._copy_btn)
        root.addLayout(actions)

        self.apply_theme(palette)

    def set_metrics(self, metrics: PanelMetrics) -> None:
        """Apply scaled compact sizes."""
        self._metrics = metrics
        self._sys_cpu_bar.setFixedHeight(metrics.stats_bar_height)
        self._sys_ram_bar.setFixedHeight(metrics.stats_bar_height)
        self._sparkline.setFixedHeight(max(36, round(42 * metrics.scale)))
        self.apply_theme(self._palette)

    def apply_theme(self, palette: ThemePalette) -> None:
        self._palette = palette
        self._sparkline.apply_theme(palette)
        fs = self._metrics.chip_font_size
        for lbl in (
            self._friday_label,
            self._ollama_label,
            self._model_label,
            self._reply_label,
            self._sys_cpu_label,
            self._sys_ram_label,
            self._swap_label,
        ):
            lbl.setStyleSheet(f"color: {palette.text}; font-size: {fs}px;")

    def _style_bar(self, bar: QProgressBar, percent: float) -> None:
        color = bar_color_for_percent(percent)
        bar.setValue(int(round(max(0.0, min(100.0, percent)))))
        bar.setStyleSheet(
            f"QProgressBar {{ background-color: {self._palette.bg}; "
            f"border: 1px solid {self._palette.border}; border-radius: 5px; }}"
            f"QProgressBar::chunk {{ background-color: {color}; border-radius: 4px; }}"
        )

    @staticmethod
    def _fmt_opt(value: float | None, fmt: str = ".1f", suffix: str = "") -> str:
        if value is None:
            return "n/a"
        return f"{format(value, fmt)}{suffix}"

    def update_snapshot(self, snapshot: StatsSnapshot) -> None:
        """Render a new StatsSnapshot into labels, progress bars, and sparkline."""
        self._last_snapshot = snapshot

        f_cpu = self._fmt_opt(snapshot.friday.cpu_percent, ".1f", "%")
        f_ram = self._fmt_opt(snapshot.friday.ram_mb, ".1f", " MB")
        f_thr = str(snapshot.friday.threads) if snapshot.friday.threads is not None else "n/a"
        self._friday_label.setText(f"Friday: CPU {f_cpu} | RAM {f_ram} | Threads {f_thr}")

        o_state = "Running" if snapshot.ollama.running else "Offline"
        o_cpu = self._fmt_opt(snapshot.ollama.cpu_percent, ".1f", "%")
        o_ram = self._fmt_opt(snapshot.ollama.ram_mb, ".1f", " MB")
        self._ollama_label.setText(f"Ollama: {o_state} | CPU {o_cpu} | RAM {o_ram}")

        self._countdown_seconds = snapshot.model.expires_in_seconds
        self._render_model_line()

        can_free = bool(snapshot.ollama.running and snapshot.model.name)
        self._free_btn.setEnabled(can_free)

        sys_cpu = snapshot.system.cpu_percent or 0.0
        self._sys_cpu_label.setText(
            f"System CPU: {self._fmt_opt(snapshot.system.cpu_percent, '.1f', '%')}"
        )
        self._style_bar(self._sys_cpu_bar, sys_cpu)

        ram_pct = snapshot.system.ram_percent
        self._sys_ram_label.setText(
            f"System RAM: {snapshot.system.ram_used_mb:.0f} / "
            f"{snapshot.system.ram_total_mb:.0f} MB ({ram_pct:.1f}%)"
        )
        self._style_bar(self._sys_ram_bar, ram_pct)

        if snapshot.system.swap_total_mb is not None and snapshot.system.swap_used_mb is not None:
            self._swap_label.setText(
                f"Swap: {snapshot.system.swap_used_mb:.0f} / "
                f"{snapshot.system.swap_total_mb:.0f} MB"
            )
        else:
            self._swap_label.setText("Swap: n/a")

        rt = self._fmt_opt(snapshot.last_reply.response_time_s, ".2f", "s")
        tps = self._fmt_opt(snapshot.last_reply.tokens_per_sec, ".1f", " tok/s")
        self._reply_label.setText(f"Last reply: {rt} | {tps}")

        self._sparkline.push(sys_cpu, ram_pct)

        # High-memory alert: >90% for 3 consecutive samples, at most once per 10 minutes.
        if ram_pct > self._high_mem_pct:
            self._consecutive_high_mem += 1
            if self._consecutive_high_mem >= 3:
                now = time.monotonic()
                if (
                    self._last_high_mem_alert_ts is None
                    or (now - self._last_high_mem_alert_ts) >= 600.0
                ):
                    self._last_high_mem_alert_ts = now
                    self.high_memory_warning.emit()
        else:
            self._consecutive_high_mem = 0

    def _render_model_line(self) -> None:
        if self._last_snapshot is None:
            return
        m = self._last_snapshot.model
        if not m.name:
            self._model_label.setText(f"Model: {m.status_text}")
            return
        size_str = self._fmt_opt(m.size_mb, ".1f", " MB")
        unload_str = format_duration(self._countdown_seconds)
        self._model_label.setText(f"Model: {m.name} | {size_str} | unloads in {unload_str}")

    def _on_countdown_tick(self) -> None:
        if self._countdown_seconds is not None and self._countdown_seconds > 0:
            self._countdown_seconds = max(0.0, self._countdown_seconds - 1.0)
            self._render_model_line()

    def _on_free_clicked(self) -> None:
        if self._last_snapshot and self._last_snapshot.model.name:
            self.free_memory_requested.emit(self._last_snapshot.model.name)

    def copy_report(self) -> None:
        """Copy plain-text snapshot report to clipboard."""
        if self._last_snapshot is None:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(format_clipboard_report(self._last_snapshot))

    def showEvent(self, event: Any) -> None:
        self._consecutive_high_mem = 0
        self._countdown_timer.start()
        self.visibility_changed.emit(True)
        super().showEvent(event)

    def hideEvent(self, event: Any) -> None:
        self._countdown_timer.stop()
        self._sparkline.clear()
        self._consecutive_high_mem = 0
        self.visibility_changed.emit(False)
        super().hideEvent(event)
