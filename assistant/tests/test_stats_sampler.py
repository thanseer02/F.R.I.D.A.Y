"""Tests for StatsSampler lifecycle and offscreen StatsView UI behavior."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from friday.core.stats import (
    FridayProcessMetrics,
    LastReplyMetrics,
    LoadedModelMetrics,
    OllamaProcessMetrics,
    StatsSnapshot,
    SystemMetrics,
)
from friday.desktop.chat_panel import ChatPanel
from friday.desktop.stats_sampler import StatsSampler
from friday.desktop.stats_view import COLOR_AMBER, COLOR_GREEN, COLOR_RED, bar_color_for_percent
from friday.desktop.theme import DARK_PALETTE


def _make_snapshot(
    *,
    sys_ram_pct: float = 55.0,
    sys_cpu_pct: float = 20.0,
    ollama_running: bool = True,
    model_name: str | None = "llama3.2:3b",
) -> StatsSnapshot:
    return StatsSnapshot(
        friday=FridayProcessMetrics(cpu_percent=1.5, ram_mb=95.0, threads=5),
        ollama=OllamaProcessMetrics(
            cpu_percent=18.0 if ollama_running else None,
            ram_mb=2048.0 if ollama_running else None,
            running=ollama_running,
        ),
        model=LoadedModelMetrics(
            name=model_name,
            size_mb=2048.0 if model_name else None,
            expires_in_seconds=102.0 if model_name else None,
            status_text=model_name or ("No model loaded" if ollama_running else "Ollama offline"),
        ),
        system=SystemMetrics(
            cpu_percent=sys_cpu_pct,
            ram_used_mb=4096.0,
            ram_total_mb=8192.0,
            ram_percent=sys_ram_pct,
            swap_used_mb=128.0,
            swap_total_mb=2048.0,
        ),
        last_reply=LastReplyMetrics(response_time_s=1.12, tokens_per_sec=26.5),
    )


def test_bar_color_thresholds() -> None:
    assert bar_color_for_percent(25.0) == COLOR_GREEN
    assert bar_color_for_percent(60.0) == COLOR_AMBER
    assert bar_color_for_percent(85.0) == COLOR_AMBER
    assert bar_color_for_percent(86.0) == COLOR_RED


def test_stats_sampler_starts_on_show_and_stops_on_hide() -> None:
    _app = QApplication.instance() or QApplication([])
    sampler = StatsSampler(interval_seconds=2)

    samples_requested = 0
    cleared = 0

    def _on_sample() -> None:
        nonlocal samples_requested
        samples_requested += 1

    def _on_clear() -> None:
        nonlocal cleared
        cleared += 1

    sampler.sample_requested.connect(_on_sample)
    sampler.history_clear_requested.connect(_on_clear)

    assert sampler.is_running() is False

    sampler.set_visible(True)
    assert sampler.is_running() is True
    assert samples_requested == 1

    sampler.set_visible(False)
    assert sampler.is_running() is False
    assert cleared == 1


def test_stats_view_offscreen_smoke_two_samples_report_and_high_memory_alert() -> None:
    qt_app = QApplication.instance() or QApplication([])
    panel = ChatPanel(DARK_PALETTE, history_samples=60, high_memory_percent=90)
    sampler = StatsSampler(interval_seconds=2)
    panel.stats_view.visibility_changed.connect(sampler.set_visible)

    high_mem_alerts = 0

    def _on_high_mem() -> None:
        nonlocal high_mem_alerts
        high_mem_alerts += 1

    panel.stats_view.high_memory_warning.connect(_on_high_mem)

    # Hidden initially -> sampler not running
    assert sampler.is_running() is False

    panel.show()
    panel.show_stats()
    qt_app.processEvents()
    assert panel.is_stats_visible() is True
    assert sampler.is_running() is True

    # Feed two normal samples
    panel.stats_view.update_snapshot(_make_snapshot(sys_ram_pct=52.0))
    panel.stats_view.update_snapshot(_make_snapshot(sys_ram_pct=68.0))
    assert panel.stats_view._sparkline.count() == 2
    assert "llama3.2:3b" in panel.stats_view._model_label.text()
    assert "1m 42s" in panel.stats_view._model_label.text()
    assert panel.stats_view._free_btn.isEnabled() is True

    # Copy report populates clipboard
    panel.stats_view.copy_report()
    clipboard_text = qt_app.clipboard().text()
    assert "llama3.2:3b" in clipboard_text
    assert "26.5 tok/s" in clipboard_text

    # 3 consecutive >90% samples trigger gentle memory alert once
    for _ in range(4):
        panel.stats_view.update_snapshot(_make_snapshot(sys_ram_pct=93.0))
    assert high_mem_alerts == 1

    # Closing panel stops sampler & discards sparkline history
    panel.hide()
    qt_app.processEvents()
    assert sampler.is_running() is False
    assert panel.stats_view._sparkline.count() == 0
