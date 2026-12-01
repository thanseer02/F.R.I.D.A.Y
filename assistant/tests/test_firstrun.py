"""Unit tests for firstrun Ollama detection, FirstRunDialog, and `friday --version`."""

from __future__ import annotations

import sys

import httpx
from PySide6.QtWidgets import QApplication

from friday import __version__
from friday.cli.main import main
from friday.firstrun import FirstRunDialog, OllamaStatus, detect_ollama_status


def test_cli_version_flag(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["friday", "--version"])
    main()
    captured = capsys.readouterr()
    assert f"friday {__version__}" in captured.out


def test_detect_ollama_status_all_four_states(monkeypatch) -> None:
    # 1. not_installed
    monkeypatch.setattr("friday.firstrun.find_ollama_binary", lambda: "")
    monkeypatch.setattr(
        "friday.firstrun.httpx.get",
        lambda *_a, **_kw: (_ for _ in ()).throw(httpx.ConnectError("offline")),
    )
    st1 = detect_ollama_status("llama3.2:3b")
    assert st1.state == "not_installed"

    # 2. stopped (binary exists, daemon unreachable)
    monkeypatch.setattr("friday.firstrun.find_ollama_binary", lambda: "/usr/local/bin/ollama")
    st2 = detect_ollama_status("llama3.2:3b")
    assert st2.state == "stopped"

    # 3. missing_model (daemon running, model not pulled)
    class _FakeResp:
        def __init__(self, models: list[dict[str, str]]) -> None:
            self._models = models

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {"models": self._models}

    monkeypatch.setattr(
        "friday.firstrun.httpx.get",
        lambda *_a, **_kw: _FakeResp([{"name": "mistral:latest"}]),
    )
    st3 = detect_ollama_status("llama3.2:3b")
    assert st3.state == "missing_model"

    # 4. ready (daemon running and target model present)
    monkeypatch.setattr(
        "friday.firstrun.httpx.get",
        lambda *_a, **_kw: _FakeResp([{"name": "llama3.2:3b"}]),
    )
    st4 = detect_ollama_status("llama3.2:3b")
    assert st4.state == "ready"


def test_firstrun_dialog_offscreen_smoke() -> None:
    QApplication.instance() or QApplication([])
    dlg_no_ollama = FirstRunDialog(
        OllamaStatus(state="not_installed", model_name="llama3.2:3b", detail="Not installed")
    )
    assert not dlg_no_ollama._download_ollama_btn.isHidden()
    assert dlg_no_ollama._pull_btn.isHidden()
    dlg_no_ollama.close()

    dlg_no_model = FirstRunDialog(
        OllamaStatus(state="missing_model", model_name="llama3.2:3b", detail="Missing model")
    )
    assert dlg_no_model._download_ollama_btn.isHidden()
    assert not dlg_no_model._pull_btn.isHidden()
    dlg_no_model.close()
