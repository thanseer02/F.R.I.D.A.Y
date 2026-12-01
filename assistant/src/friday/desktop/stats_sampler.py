"""QTimer-based stats sampler active ONLY while the desktop stats card is open."""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal


class StatsSampler(QObject):
    """Triggers worker-thread sampling every N seconds only while visible."""

    sample_requested = Signal()
    history_clear_requested = Signal()

    def __init__(
        self,
        *,
        interval_seconds: int = 2,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(max(1, int(interval_seconds)) * 1000)
        self._timer.timeout.connect(self.sample_requested.emit)

    @property
    def interval_ms(self) -> int:
        """Return configured sampling interval in milliseconds."""
        return self._timer.interval()

    def is_running(self) -> bool:
        """Return True when the periodic sampler timer is active."""
        return self._timer.isActive()

    def start(self) -> None:
        """Start periodic sampling and request one immediate sample."""
        if not self._timer.isActive():
            self._timer.start()
        self.sample_requested.emit()

    def stop(self) -> None:
        """Stop periodic sampling and request history cleanup."""
        if self._timer.isActive():
            self._timer.stop()
        self.history_clear_requested.emit()

    def set_visible(self, visible: bool) -> None:
        """Start sampling on show; stop and discard history on hide."""
        if visible:
            self.start()
        else:
            self.stop()
