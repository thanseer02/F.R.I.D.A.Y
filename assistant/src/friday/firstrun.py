"""First-run Ollama & model availability check and setup dialog."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
from typing import Literal

import httpx
from PySide6.QtCore import QProcess, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

OllamaState = Literal["ready", "missing_model", "stopped", "not_installed"]
OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"


@dataclass(frozen=True, slots=True)
class OllamaStatus:
    """Result of probing local Ollama installation, daemon reachability, and model presence."""

    state: OllamaState
    model_name: str
    binary_path: str = ""
    detail: str = ""


def find_ollama_binary() -> str:
    """Locate the `ollama` executable on PATH or standard per-OS install locations."""
    found = shutil.which("ollama")
    if found:
        return found
    candidates = [
        Path("/Applications/Ollama.app/Contents/MacOS/ollama"),
        Path("/usr/local/bin/ollama"),
        Path("/opt/homebrew/bin/ollama"),
        Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return ""


def _model_matches(target: str, available: list[str]) -> bool:
    norm = target.strip().lower()
    if not norm:
        return bool(available)
    base = norm.split(":", 1)[0]
    for item in available:
        low = item.strip().lower()
        if low == norm or (":" not in norm and low == f"{base}:latest"):
            return True
    return False


def detect_ollama_status(
    model_name: str,
    *,
    host: str = "http://localhost:11434",
    timeout: float = 1.5,
) -> OllamaStatus:
    """Detect whether Ollama is installed, running, and has ``model_name`` pulled."""
    binary = find_ollama_binary()
    url = f"{host.rstrip('/')}/api/tags"
    try:
        resp = httpx.get(url, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        models = [
            str(m.get("name") or "")
            for m in (data.get("models") or [])
            if isinstance(m, dict)
        ]
        if _model_matches(model_name, models):
            return OllamaStatus(
                state="ready",
                model_name=model_name,
                binary_path=binary,
                detail="Ollama is running and the model is ready.",
            )
        return OllamaStatus(
            state="missing_model",
            model_name=model_name,
            binary_path=binary,
            detail=f"Ollama is running, but '{model_name}' is not downloaded yet.",
        )
    except Exception:
        if binary:
            return OllamaStatus(
                state="stopped",
                model_name=model_name,
                binary_path=binary,
                detail="Ollama is installed, but the background app/service isn't running.",
            )
        return OllamaStatus(
            state="not_installed",
            model_name=model_name,
            binary_path="",
            detail="Ollama was not found on this computer.",
        )


class FirstRunDialog(QDialog):
    """Friendly first-run assistant setup dialog for installing Ollama or pulling the model."""

    def __init__(
        self,
        status: OllamaStatus,
        *,
        host: str = "http://localhost:11434",
        parent: object | None = None,
    ) -> None:
        super().__init__(parent)  # type: ignore[arg-type]
        self._status = status
        self._host = host
        self._proc: QProcess | None = None

        self.setWindowTitle("Welcome to Friday")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self._headline = QLabel("Let's get Friday ready", self)
        f = self._headline.font()
        f.setPointSize(14)
        f.setBold(True)
        self._headline.setFont(f)
        layout.addWidget(self._headline)

        self._msg = QLabel(status.detail, self)
        self._msg.setWordWrap(True)
        layout.addWidget(self._msg)

        self._progress = QProgressBar(self)
        self._progress.setRange(0, 0)
        self._progress.hide()
        layout.addWidget(self._progress)

        self._pull_log = QLabel("", self)
        self._pull_log.setWordWrap(True)
        self._pull_log.hide()
        layout.addWidget(self._pull_log)

        btn_row = QHBoxLayout()
        self._download_ollama_btn = QPushButton("Download Ollama", self)
        self._download_ollama_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(OLLAMA_DOWNLOAD_URL))
        )

        self._pull_btn = QPushButton(f"Download model ({status.model_name})", self)
        self._pull_btn.clicked.connect(self._start_model_pull)

        self._recheck_btn = QPushButton("Re-check", self)
        self._recheck_btn.clicked.connect(self._recheck)

        self._continue_btn = QPushButton("Continue", self)
        self._continue_btn.clicked.connect(self.accept)

        btn_row.addWidget(self._download_ollama_btn)
        btn_row.addWidget(self._pull_btn)
        btn_row.addWidget(self._recheck_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._continue_btn)
        layout.addLayout(btn_row)

        self._sync_buttons()

    def _sync_buttons(self) -> None:
        st = self._status.state
        self._msg.setText(self._status.detail)
        self._download_ollama_btn.setVisible(st == "not_installed")
        self._pull_btn.setVisible(st == "missing_model")
        if st == "ready":
            self._continue_btn.setText("Start Friday")
        else:
            self._continue_btn.setText("Continue anyway")

    def _recheck(self) -> None:
        self._status = detect_ollama_status(self._status.model_name, host=self._host)
        self._sync_buttons()

    def _start_model_pull(self) -> None:
        binary = self._status.binary_path or find_ollama_binary() or "ollama"
        self._pull_btn.setEnabled(False)
        self._progress.show()
        self._pull_log.setText(f"Downloading {self._status.model_name}...")
        self._pull_log.show()

        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_pull_output)
        self._proc.finished.connect(self._on_pull_finished)
        self._proc.start(binary, ["pull", self._status.model_name])

    def _on_pull_output(self) -> None:
        if self._proc is None:
            return
        raw = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace").strip()
        if raw:
            last_line = raw.splitlines()[-1].strip()
            self._pull_log.setText(last_line[:120])

    def _on_pull_finished(self, exit_code: int, _status: object) -> None:
        self._progress.hide()
        self._pull_btn.setEnabled(True)
        if exit_code == 0:
            self._recheck()
        else:
            self._pull_log.setText("Model download failed. Make sure Ollama is running.")


def maybe_run_first_run_check(
    model_name: str,
    *,
    host: str = "http://localhost:11434",
) -> None:
    """Show the first-run setup dialog only when Ollama/model isn't ready (skipped offscreen)."""
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return
    status = detect_ollama_status(model_name, host=host)
    if status.state == "ready":
        return
    dlg = FirstRunDialog(status, host=host)
    dlg.exec()
