"""Light and dark color palettes following OS appearance for Friday desktop."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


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


def build_panel_stylesheet(p: ThemePalette) -> str:
    """Build Qt stylesheet for the compact desktop chat panel."""
    return f"""
    QFrame#PanelRoot {{
        background-color: {p.surface};
        border: 1px solid {p.border};
        border-radius: 16px;
    }}
    QLabel#PanelTitle {{
        color: {p.text};
        font-size: 14px;
        font-weight: 700;
    }}
    QLabel#PanelStatus {{
        color: {p.text_muted};
        font-size: 11px;
    }}
    QLabel#SearchPill {{
        background-color: {p.surface_alt};
        border: 1px solid {p.border};
        border-radius: 10px;
        color: {p.accent};
        padding: 4px 10px;
        font-size: 11px;
    }}
    QTextBrowser#ChatView {{
        background-color: {p.bg};
        border: 1px solid {p.border};
        border-radius: 12px;
        color: {p.text};
        padding: 8px;
        font-size: 13px;
    }}
    QPlainTextEdit#PromptInput {{
        background-color: {p.bg};
        border: 1px solid {p.border};
        border-radius: 12px;
        color: {p.text};
        padding: 8px;
        font-size: 13px;
    }}
    QPlainTextEdit#PromptInput:focus {{
        border: 1px solid {p.accent};
    }}
    QPushButton {{
        background-color: {p.surface_alt};
        color: {p.text};
        border: 1px solid {p.border};
        border-radius: 10px;
        padding: 6px 12px;
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        border-color: {p.accent};
    }}
    QPushButton#SendButton {{
        background-color: {p.user_bubble};
        color: {p.user_text};
        border: none;
    }}
    QPushButton#StopButton {{
        background-color: {p.danger};
        color: #ffffff;
        border: none;
    }}
    """
