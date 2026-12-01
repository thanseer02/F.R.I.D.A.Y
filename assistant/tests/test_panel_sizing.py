"""Unit and offscreen Qt smoke tests for compact panel sizing, placement, mini mode, and config."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from friday.core.config import load_config, save_panel_config
from friday.desktop.bubble import SpeechBubble
from friday.desktop.chat_panel import ChatPanel, compute_panel_position
from friday.desktop.theme import (
    DARK_PALETTE,
    PANEL_DEFAULT_HEIGHT,
    PANEL_DEFAULT_WIDTH,
    PANEL_MAX_HEIGHT,
    PANEL_MAX_WIDTH,
    PANEL_MIN_HEIGHT,
    PANEL_MIN_WIDTH,
    PanelMetrics,
    clamp_panel_size,
)


def test_panel_size_clamping() -> None:
    assert clamp_panel_size(100, 120) == (PANEL_MIN_WIDTH, PANEL_MIN_HEIGHT)
    assert clamp_panel_size(900, 900) == (PANEL_MAX_WIDTH, PANEL_MAX_HEIGHT)
    assert clamp_panel_size(300, 380) == (300, 380)


def test_screen_edge_placement_left_right_above_and_mini() -> None:
    bounds = (0, 0, 1280, 800)
    panel = (300, 380)

    # Character on right side -> panel sits to its left
    x, y = compute_panel_position((1100, 600, 136, 136), panel, bounds)
    assert x == 1100 - 300 - 8
    assert 8 <= y <= 800 - 380 - 8

    # Character at left edge -> panel flips to right of character
    x_right, _ = compute_panel_position((10, 500, 136, 136), panel, bounds)
    assert x_right == 10 + 136 + 8

    # Tight horizontal screen where neither side fits -> flips above/within bounds
    narrow_bounds = (0, 0, 420, 700)
    x_mid, y_above = compute_panel_position((140, 500, 136, 136), panel, narrow_bounds)
    assert 8 <= x_mid <= 420 - 300 - 8
    assert y_above == 500 - 380 - 8

    # Mini mode sits under character, or flips above near bottom edge
    mx, my = compute_panel_position((600, 100, 136, 136), (300, 48), bounds, mini_mode=True)
    assert my == 100 + 136 + 8
    _, my_top = compute_panel_position((600, 720, 136, 136), (300, 48), bounds, mini_mode=True)
    assert my_top == 720 - 48 - 8


def test_panel_config_save_and_load_roundtrip(tmp_path: Path) -> None:
    user_cfg = tmp_path / "config.toml"
    save_panel_config(user_cfg, width=340, height=440, mini_mode=True)

    loaded = load_config(user_config_path=user_cfg)
    assert loaded.desktop.panel.width == 340
    assert loaded.desktop.panel.height == 440
    assert loaded.desktop.panel.mini_mode is True

    # Out-of-bounds saved values clamp safely
    save_panel_config(user_cfg, width=10, height=9999, mini_mode=False)
    loaded2 = load_config(user_config_path=user_cfg)
    assert loaded2.desktop.panel.width == PANEL_MIN_WIDTH
    assert loaded2.desktop.panel.height == PANEL_MAX_HEIGHT
    assert loaded2.desktop.panel.mini_mode is False


def test_scale_factor_applied_to_fonts_and_paddings() -> None:
    m1 = PanelMetrics.from_config(font_size=12, scale=1.0)
    m2 = PanelMetrics.from_config(font_size=12, scale=1.25)

    assert m1.font_size == 12
    assert m1.header_height == 32
    assert m1.bubble_pad_x == 10
    assert m1.stats_bar_height == 6
    assert m1.scrollbar_width == 6
    assert m1.icon_btn_size >= 24

    assert m2.font_size > m1.font_size
    assert m2.header_height > m1.header_height
    assert m2.bubble_pad_x > m1.bubble_pad_x
    assert m2.bubble_pad_y > m1.bubble_pad_y


def test_panel_compact_offscreen_smoke_mini_resize_sources_and_views() -> None:
    QApplication.instance() or QApplication([])
    panel = ChatPanel(DARK_PALETTE, opacity=0.9)

    assert panel.width() == PANEL_DEFAULT_WIDTH
    assert panel.height() == PANEL_DEFAULT_HEIGHT
    assert panel._header_bar.height() == 32

    # Greeting + overflow chips beyond 2 rows collapse behind "..."
    panel.show_greeting(
        "Hello!",
        ["Latest news", "Fun fact", "Write email", "Search web", "Stretch break", "Extra chip"],
    )
    assert panel._chips_wrap.isHidden() is False

    # Sources collapse to single line "Sources (2)" and expand on click
    panel.add_user_message("Explain python")
    panel.append_token("Here is code:\n```py\nprint('hi')\n```")
    panel.set_sources(
        [
            {"title": "Python Docs", "url": "https://docs.python.org"},
            {"title": "PEP 8", "url": "https://peps.python.org/pep-0008/"},
        ]
    )
    panel.finish_turn()
    html_collapsed = panel._chat_view.toHtml()
    assert "Sources (2)" in html_collapsed
    assert "PEP 8" not in panel._chat_view.toPlainText()

    # Click collapsed sources toggle (index 2: greeting=0, user=1, reply=2) -> expands clickable 11px links
    panel._on_anchor_clicked(QUrl("sources:2"))
    assert "PEP 8" in panel._chat_view.toPlainText()

    # Copy code block icon copies raw code to clipboard
    panel._on_anchor_clicked(QUrl("copy:0"))
    clip = QApplication.clipboard()
    assert clip is not None and "print('hi')" in clip.text()

    # Resize down to minimum 260x300 without rebuilding messages cleanly
    panel.show()
    panel.resize(PANEL_MIN_WIDTH, PANEL_MIN_HEIGHT)
    QCoreApplication.processEvents()
    assert panel.width() == PANEL_MIN_WIDTH
    assert panel.height() == PANEL_MIN_HEIGHT

    # Render chat, stats, and reminders views at minimum size cleanly
    for switch_fn in (panel.show_chat, panel.show_stats, panel.show_reminders):
        switch_fn()
        QCoreApplication.processEvents()
        img = QImage(panel.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        panel.render(img)
        assert not img.isNull()

    # Mini mode collapses to ~300x48 under character
    panel.toggle_mini_mode()
    assert panel.is_mini_mode is True
    assert panel.height() <= 52
    panel.reset_size()
    assert panel.is_mini_mode is False
    assert (panel.width(), panel.height()) == (PANEL_DEFAULT_WIDTH, PANEL_DEFAULT_HEIGHT)
    panel.hide()

    # Verify SpeechBubble Show more button stylesheet parses cleanly and truncation triggers
    bubble = SpeechBubble(DARK_PALETTE)
    bubble.show_message(
        "Line 1\nLine 2\nLine 3\nLine 4",
        panel.geometry(),
        allow_expand=True,
    )
    assert bubble._more_btn.isHidden() is False
    bubble.hide()
