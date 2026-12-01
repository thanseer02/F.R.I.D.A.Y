"""Light/dark palettes and single-scale compact stylesheet builders for Friday desktop."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PANEL_MIN_WIDTH = 260
PANEL_MAX_WIDTH = 480
PANEL_MIN_HEIGHT = 300
PANEL_MAX_HEIGHT = 640
PANEL_DEFAULT_WIDTH = 300
PANEL_DEFAULT_HEIGHT = 380


def clamp_panel_size(width: int, height: int) -> tuple[int, int]:
    """Clamp panel dimensions within [260x300, 480x640]."""
    w = max(PANEL_MIN_WIDTH, min(PANEL_MAX_WIDTH, int(width)))
    h = max(PANEL_MIN_HEIGHT, min(PANEL_MAX_HEIGHT, int(height)))
    return w, h


@dataclass(frozen=True, slots=True)
class PanelMetrics:
    """Computed UI sizes derived from a single ``scale`` and ``base_font_size``."""

    scale: float
    font_size: int
    chip_font_size: int
    source_font_size: int
    code_font_size: int
    header_height: int
    outer_margin: int
    layout_spacing: int
    bubble_pad_y: int
    bubble_pad_x: int
    bubble_radius: int
    message_spacing: int
    input_min_height: int
    input_max_height: int
    send_btn_size: int
    icon_btn_size: int
    stats_bar_height: int
    scrollbar_width: int
    mini_width: int
    mini_height: int

    @classmethod
    def from_config(
        cls,
        *,
        font_size: int = 12,
        scale: float = 1.0,
    ) -> PanelMetrics:
        """Compute scaled compact metrics with safe tap targets (>= 24 px)."""
        s = max(0.75, min(1.5, float(scale)))
        base_f = max(10, min(18, int(font_size)))
        scaled_f = max(10, round(base_f * s))
        return cls(
            scale=s,
            font_size=scaled_f,
            chip_font_size=max(9, round((base_f - 1) * s)),
            source_font_size=max(9, round((base_f - 1) * s)),
            code_font_size=max(9, round((base_f - 1) * s)),
            header_height=max(26, round(32 * s)),
            outer_margin=max(5, round(8 * s)),
            layout_spacing=max(4, round(6 * s)),
            bubble_pad_y=max(4, round(6 * s)),
            bubble_pad_x=max(6, round(10 * s)),
            bubble_radius=max(6, round(10 * s)),
            message_spacing=max(4, round(6 * s)),
            input_min_height=max(28, round(32 * s)),
            input_max_height=max(56, round(72 * s)),
            send_btn_size=max(24, round(28 * s)),
            icon_btn_size=max(24, round(24 * s)),
            stats_bar_height=max(4, round(6 * s)),
            scrollbar_width=max(4, round(6 * s)),
            mini_width=clamp_panel_size(round(300 * s), PANEL_MIN_HEIGHT)[0],
            mini_height=max(42, round(48 * s)),
        )


@dataclass(frozen=True, slots=True)
class ThemePalette:
    """Color palette for the character, speech bubble, and compact chat panel."""

    is_dark: bool
    bg: str
    surface: str
    surface_alt: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_text: str
    user_bubble: str
    user_text: str
    assistant_bubble: str
    danger: str
    error_orange: str
    orb_top: str
    orb_bottom: str
    visor_bg: str


LIGHT_PALETTE = ThemePalette(
    is_dark=False,
    bg="#f4f7fb",
    surface="#ffffff",
    surface_alt="#e8eef6",
    border="#cbd5e1",
    text="#0f172a",
    text_muted="#475569",
    accent="#0284c7",
    accent_text="#ffffff",
    user_bubble="#0369a1",
    user_text="#ffffff",
    assistant_bubble="#eef3f9",
    danger="#dc2626",
    error_orange="#f97316",
    orb_top="#f8fbff",
    orb_bottom="#dbe7f5",
    visor_bg="#0f172a",
)

DARK_PALETTE = ThemePalette(
    is_dark=True,
    bg="#0d121b",
    surface="#141c29",
    surface_alt="#1c2738",
    border="#2a3950",
    text="#edf4ff",
    text_muted="#94a8c6",
    accent="#38bdf8",
    accent_text="#061422",
    user_bubble="#0369a1",
    user_text="#ffffff",
    assistant_bubble="#1a2436",
    danger="#ef4444",
    error_orange="#fb923c",
    orb_top="#23324a",
    orb_bottom="#0d1523",
    visor_bg="#060a11",
)


def resolve_theme(preference: str = "system", app: Any | None = None) -> ThemePalette:
    """Resolve light or dark ThemePalette from config preference and OS hints."""
    pref = preference.strip().lower()
    if pref == "light":
        return LIGHT_PALETTE
    if pref == "dark":
        return DARK_PALETTE

    if app is not None:
        try:
            from PySide6.QtCore import Qt

            hints = app.styleHints()
            if hints.colorScheme() == Qt.ColorScheme.Dark:
                return DARK_PALETTE
            if hints.colorScheme() == Qt.ColorScheme.Light:
                return LIGHT_PALETTE
        except Exception:
            pass
    return DARK_PALETTE


def build_panel_stylesheet(p: ThemePalette, metrics: PanelMetrics | None = None) -> str:
    """Build compact Qt stylesheet driven by ``PanelMetrics``."""
    m = metrics or PanelMetrics.from_config()
    sb_w = m.scrollbar_width
    sb_r = max(2, sb_w // 2)
    send_r = m.send_btn_size // 2
    chip_py = max(2, round(3 * m.scale))
    chip_px = max(6, round(8 * m.scale))
    btn_py = max(4, round(5 * m.scale))
    btn_px = max(8, round(10 * m.scale))
    title_font = max(11, m.font_size + 1)
    status_font = max(9, m.font_size - 2)
    pill_font = max(9, m.chip_font_size)

    return f"""
    QFrame#PanelRoot {{
        background-color: {p.surface};
        border: 1px solid {p.border};
        border-radius: 12px;
    }}
    QFrame#PanelHeader {{
        background-color: transparent;
        border: none;
    }}
    QLabel#PanelTitle {{
        color: {p.text};
        font-size: {title_font}px;
        font-weight: 700;
    }}
    QLabel#PanelStatus {{
        color: {p.text_muted};
        font-size: {status_font}px;
    }}
    QLabel#SearchPill {{
        background-color: {p.surface_alt};
        border: 1px solid {p.border};
        border-radius: 8px;
        color: {p.accent};
        padding: 3px 8px;
        font-size: {pill_font}px;
    }}
    QTextBrowser#ChatView {{
        background-color: {p.bg};
        border: 1px solid {p.border};
        border-radius: 10px;
        color: {p.text};
        padding: 4px;
        font-size: {m.font_size}px;
    }}
    QPlainTextEdit#PromptInput {{
        background-color: {p.bg};
        border: 1px solid {p.border};
        border-radius: 10px;
        color: {p.text};
        padding: 4px 8px;
        font-size: {m.font_size}px;
    }}
    QPlainTextEdit#PromptInput:focus {{
        border: 1px solid {p.accent};
    }}
    QPushButton {{
        background-color: {p.surface_alt};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 8px;
        padding: {btn_py}px {btn_px}px;
        font-size: {m.chip_font_size}px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        border-color: {p.accent};
    }}
    QPushButton#HeaderIconBtn {{
        background-color: transparent;
        border: none;
        border-radius: 6px;
        padding: 2px;
    }}
    QPushButton#HeaderIconBtn:hover {{
        background-color: {p.surface_alt};
    }}
    QPushButton#ChipBtn, QPushButton#ChipMoreBtn {{
        background-color: {p.surface_alt};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: {chip_py}px {chip_px}px;
        font-size: {m.chip_font_size}px;
        font-weight: 500;
    }}
    QPushButton#ChipBtn:hover, QPushButton#ChipMoreBtn:hover {{
        border-color: {p.accent};
        color: {p.accent};
    }}
    QPushButton#SendButton {{
        background-color: {p.user_bubble};
        color: {p.user_text};
        border: none;
        border-radius: {send_r}px;
        padding: 0px;
    }}
    QPushButton#StopButton {{
        background-color: {p.danger};
        color: #ffffff;
        border: none;
        border-radius: {send_r}px;
        padding: 0px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: {sb_w}px;
        margin: 2px 0px;
    }}
    QScrollBar::handle:vertical {{
        background: transparent;
        border-radius: {sb_r}px;
        min-height: 20px;
    }}
    QScrollBar::handle:vertical:hover, QAbstractScrollArea:hover QScrollBar::handle:vertical {{
        background: {p.border};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        height: 0px;
        background: transparent;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: {sb_w}px;
        margin: 0px 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: transparent;
        border-radius: {sb_r}px;
        min-width: 20px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {p.border};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        width: 0px;
        background: transparent;
    }}
    """
