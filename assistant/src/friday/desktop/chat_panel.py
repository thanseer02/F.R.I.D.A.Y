"""Compact 360x480 chat panel anchored beside the Friday character."""

from __future__ import annotations

import html
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from friday.desktop.theme import ThemePalette, build_panel_stylesheet
from friday.platform.desktop import get_panel_window_flags


class _ChatInputEdit(QPlainTextEdit):
    """Multi-line input box: Enter sends, Shift+Enter inserts a newline."""

    submitted = Signal()
    typing = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                self.typing.emit()
                return
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)
        self.typing.emit()


class ChatPanel(QWidget):
    """Compact floating chat panel (360x480) with streaming, search pill, and sources."""

    message_submitted = Signal(str)
    stop_requested = Signal()
    new_chat_requested = Signal()
    typing_activity = Signal()
    closed = Signal()

    def __init__(
        self,
        palette: ThemePalette,
        *,
        persona_name: str = "Friday",
        always_on_top: bool = True,
    ) -> None:
        super().__init__(None, get_panel_window_flags(always_on_top))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(360, 480)

        self._palette = palette
        self._persona_name = persona_name
        self._messages: list[dict[str, Any]] = []
        self._streaming_text = ""
        self._streaming_sources: list[dict[str, str]] = []
        self._is_streaming = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._root = QFrame(self)
        self._root.setObjectName("PanelRoot")
        outer.addWidget(self._root)

        root_layout = QVBoxLayout(self._root)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(8)

        # Header
        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self._title_label = QLabel(persona_name, self._root)
        self._title_label.setObjectName("PanelTitle")
        self._status_label = QLabel("Ready", self._root)
        self._status_label.setObjectName("PanelStatus")
        title_col.addWidget(self._title_label)
        title_col.addWidget(self._status_label)
        header.addLayout(title_col)
        header.addStretch(1)

        self._new_btn = QPushButton("New", self._root)
        self._new_btn.setToolTip("Start a new chat")
        self._new_btn.clicked.connect(self.new_chat_requested.emit)

        self._copy_btn = QPushButton("Copy", self._root)
        self._copy_btn.setToolTip("Copy last reply")
        self._copy_btn.clicked.connect(self.copy_last_reply)

        self._close_btn = QPushButton("X", self._root)
        self._close_btn.setFixedWidth(28)
        self._close_btn.setToolTip("Close (Esc)")
        self._close_btn.clicked.connect(self.hide)

        header.addWidget(self._new_btn)
        header.addWidget(self._copy_btn)
        header.addWidget(self._close_btn)
        root_layout.addLayout(header)

        # Search indicator pill
        self._search_pill = QLabel("", self._root)
        self._search_pill.setObjectName("SearchPill")
        self._search_pill.setWordWrap(True)
        self._search_pill.hide()
        root_layout.addWidget(self._search_pill)

        # Chat transcript view
        self._chat_view = QTextBrowser(self._root)
        self._chat_view.setObjectName("ChatView")
        self._chat_view.setOpenExternalLinks(True)
        root_layout.addWidget(self._chat_view, stretch=1)

        # Suggestion chips shown under greeting until first user message
        self._chips_wrap = QWidget(self._root)
        self._chips_layout = QHBoxLayout(self._chips_wrap)
        self._chips_layout.setContentsMargins(0, 0, 0, 0)
        self._chips_layout.setSpacing(4)
        self._chips_wrap.hide()
        root_layout.addWidget(self._chips_wrap)

        # Input row
        input_row = QHBoxLayout()
        input_row.setSpacing(6)

        self._input = _ChatInputEdit(self._root)
        self._input.setObjectName("PromptInput")
        self._input.setPlaceholderText("Message Friday... (Enter to send)")
        self._input.setFixedHeight(58)
        self._input.submitted.connect(self._on_submit)
        self._input.typing.connect(self.typing_activity.emit)
        input_row.addWidget(self._input, stretch=1)

        self._send_btn = QPushButton("Send", self._root)
        self._send_btn.setObjectName("SendButton")
        self._send_btn.setFixedHeight(58)
        self._send_btn.clicked.connect(self._on_submit)
        input_row.addWidget(self._send_btn)

        self._stop_btn = QPushButton("Stop", self._root)
        self._stop_btn.setObjectName("StopButton")
        self._stop_btn.setFixedHeight(58)
        self._stop_btn.clicked.connect(self.stop_requested.emit)
        self._stop_btn.hide()
        input_row.addWidget(self._stop_btn)

        root_layout.addLayout(input_row)
        self.apply_theme(palette)
        self._render_messages()

    def apply_theme(self, palette: ThemePalette) -> None:
        """Apply light or dark stylesheet."""
        self._palette = palette
        self._root.setStyleSheet(build_panel_stylesheet(palette))
        self._render_messages()

    def set_always_on_top(self, always_on_top: bool) -> None:
        """Update always-on-top window flag."""
        was_visible = self.isVisible()
        self.setWindowFlags(get_panel_window_flags(always_on_top))
        if was_visible:
            self.show()

    def anchor_near(self, char_rect: QRect) -> None:
        """Position panel beside the character widget within screen bounds."""
        screen = QApplication.screenAt(char_rect.center()) or QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)

        gap = 10
        x = char_rect.left() - self.width() - gap
        if x < bounds.left() + 8:
            x = char_rect.right() + gap
        y = char_rect.bottom() - self.height()
        x = max(bounds.left() + 8, min(x, bounds.right() - self.width() - 8))
        y = max(bounds.top() + 8, min(y, bounds.bottom() - self.height() - 8))
        self.move(QPoint(x, y))

    def set_status_text(self, text: str) -> None:
        """Update header sub-status label (model / RAM / online status)."""
        self._status_label.setText(text)

    def clear_chat(self) -> None:
        """Clear displayed messages and search pill."""
        self._messages.clear()
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self._clear_chips()
        self._render_messages()

    def _clear_chips(self) -> None:
        while self._chips_layout.count():
            item = self._chips_layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()
        self._chips_wrap.hide()

    def show_greeting(self, greeting_text: str, suggestions: list[str]) -> None:
        """Display UI-only startup greeting and clickable suggestion chips."""
        if self._messages:
            return
        self._messages.append(
            {"role": "assistant", "content": greeting_text, "sources": [], "ui_only": True}
        )
        self._clear_chips()
        for label in suggestions[:4]:
            btn = QPushButton(label, self._chips_wrap)
            btn.setToolTip(f"Send: {label}")
            btn.clicked.connect(lambda _checked=False, text=label: self._submit_suggestion(text))
            self._chips_layout.addWidget(btn)
        if suggestions:
            self._chips_wrap.show()
        self._render_messages()

    def _submit_suggestion(self, text: str) -> None:
        if self._is_streaming:
            return
        self._clear_chips()
        self.add_user_message(text)
        self.set_streaming(True)
        self.message_submitted.emit(text)

    def _on_submit(self) -> None:
        if self._is_streaming:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self._clear_chips()
        self.add_user_message(text)
        self.set_streaming(True)
        self.message_submitted.emit(text)

    def add_user_message(self, text: str) -> None:
        """Append a user bubble to the transcript."""
        self._messages.append({"role": "user", "content": text, "sources": []})
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self._render_messages()

    def set_search_status(self, message: str) -> None:
        """Show the search status pill."""
        self._search_pill.setText(message)
        self._search_pill.show()

    def append_token(self, token: str) -> None:
        """Append a streamed response chunk and refresh transcript."""
        self._streaming_text += token
        self._render_messages()

    def set_sources(self, sources: list[dict[str, str]]) -> None:
        """Attach clickable source links to the current response."""
        self._streaming_sources = list(sources)
        self._render_messages()

    def finish_turn(self, cancelled: bool = False) -> str:
        """Commit streamed reply into message history and stop streaming UI."""
        reply = self._streaming_text
        if reply:
            self._messages.append(
                {
                    "role": "assistant",
                    "content": reply,
                    "sources": list(self._streaming_sources),
                }
            )
        elif cancelled:
            self._messages.append(
                {"role": "assistant", "content": "(Stopped)", "sources": []}
            )
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self.set_streaming(False)
        self._render_messages()
        return reply

    def show_error(self, message: str) -> None:
        """Display an error message in the transcript and stop streaming."""
        self._messages.append({"role": "error", "content": message, "sources": []})
        self._streaming_text = ""
        self._streaming_sources = []
        self._search_pill.hide()
        self.set_streaming(False)
        self._render_messages()

    def set_streaming(self, active: bool) -> None:
        """Toggle Send vs Stop buttons."""
        self._is_streaming = active
        self._send_btn.setVisible(not active)
        self._stop_btn.setVisible(active)

    def copy_last_reply(self) -> None:
        """Copy the latest assistant message to the system clipboard."""
        for msg in reversed(self._messages):
            if msg["role"] == "assistant" and msg["content"]:
                clipboard = QApplication.clipboard()
                if clipboard is not None:
                    clipboard.setText(msg["content"])
                return

    def _render_messages(self) -> None:
        p = self._palette
        if not self._messages and not self._streaming_text:
            self._chat_view.setHtml(
                f"<div style='color:{p.text_muted}; padding:18px; text-align:center;'>"
                f"<b>Hi, I'm {html.escape(self._persona_name)}</b><br>"
                "Ask a question or click Stop anytime."
                "</div>"
            )
            return

        blocks: list[str] = []
        items = list(self._messages)
        if self._streaming_text:
            items.append(
                {
                    "role": "assistant",
                    "content": self._streaming_text,
                    "sources": self._streaming_sources,
                }
            )

        for msg in items:
            safe_text = html.escape(msg["content"]).replace("\n", "<br>")
            if msg["role"] == "user":
                blocks.append(
                    f"<div align='right' style='margin:6px 0;'>"
                    f"<span style='background:{p.user_bubble}; color:{p.user_text}; "
                    f"padding:6px 10px; border-radius:10px;'>{safe_text}</span></div>"
                )
            elif msg["role"] == "error":
                blocks.append(
                    f"<div style='margin:6px 0; color:{p.error_orange};'>"
                    f"<b>Error:</b> {safe_text}</div>"
                )
            else:
                src_html = ""
                if msg["sources"]:
                    links = []
                    for idx, src in enumerate(msg["sources"], start=1):
                        url = html.escape(src.get("url", ""))
                        title = html.escape(src.get("title", url))
                        links.append(
                            f"<a href='{url}' style='color:{p.accent};'>[{idx}] {title}</a>"
                        )
                    src_html = (
                        f"<div style='margin-top:4px; font-size:11px; color:{p.text_muted};'>"
                        + "<br>".join(links)
                        + "</div>"
                    )
                blocks.append(
                    f"<div style='margin:6px 0; background:{p.assistant_bubble}; "
                    f"color:{p.text}; padding:8px 10px; border-radius:10px;'>"
                    f"{safe_text}{src_html}</div>"
                )

        self._chat_view.setHtml("".join(blocks))
        sb = self._chat_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.closed.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event: Any) -> None:
        self.closed.emit()
        super().hideEvent(event)
