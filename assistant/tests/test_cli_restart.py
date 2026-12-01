"""Tests for `friday restart`, `friday desktop --restart`, and lock takeover."""

from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typer.testing import CliRunner

from friday.cli.main import app
from friday.desktop.app import _acquire_or_restart_lock
from friday.platform.desktop import install_qt_signal_wakeup, stop_process_by_pid


def test_cli_restart_and_desktop_restart_flags(monkeypatch) -> None:
    calls: list[tuple[Path | None, bool]] = []

    def fake_launch(*, config_path: Path | None = None, restart: bool = False) -> int:
        calls.append((config_path, restart))
        return 0

    monkeypatch.setattr("friday.desktop.app.launch_desktop", fake_launch)

    runner = CliRunner()
    res_restart = runner.invoke(app, ["restart"])
    assert res_restart.exit_code == 0

    res_flag = runner.invoke(app, ["desktop", "--restart"])
    assert res_flag.exit_code == 0

    res_default = runner.invoke(app, ["desktop"])
    assert res_default.exit_code == 0

    assert calls == [(None, True), (None, True), (None, False)]


def test_acquire_or_restart_lock_stops_existing_holder(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    lock_path = cache_dir / "friday-desktop.lock"

    ready_marker = tmp_path / "locked.ready"
    holder_code = (
        "import pathlib, time\n"
        "from PySide6.QtCore import QLockFile\n"
        f"lf = QLockFile({str(lock_path)!r})\n"
        "lf.setStaleLockTime(0)\n"
        "assert lf.tryLock(1000)\n"
        f"pathlib.Path({str(ready_marker)!r}).write_text('ok')\n"
        "time.sleep(30)\n"
    )
    proc = subprocess.Popen([sys.executable, "-c", holder_code])
    try:
        deadline = time.monotonic() + 5.0
        while not ready_marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready_marker.exists()

        # Without restart, lock acquisition fails cleanly
        assert _acquire_or_restart_lock(cache_dir, restart=False) is None

        # With restart=True, stops existing holder and acquires the lock
        acquired = _acquire_or_restart_lock(cache_dir, restart=True)
        assert acquired is not None
        acquired.unlock()
        assert proc.wait(timeout=3.0) is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)


def test_stop_process_by_pid_ignores_self_and_missing() -> None:
    assert stop_process_by_pid(os.getpid()) is False
    assert stop_process_by_pid(0) is False
    assert stop_process_by_pid(999_999_999) is True


def test_install_qt_signal_wakeup_quits_on_sigint() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    qt_app = QApplication.instance() or QApplication([])
    cleanup = install_qt_signal_wakeup(qt_app)
    try:
        QTimer.singleShot(20, lambda: os.kill(os.getpid(), signal.SIGINT))
        QTimer.singleShot(1500, qt_app.quit)
        started = time.monotonic()
        qt_app.exec()
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
    finally:
        cleanup()
