"""Unit tests for on-demand Friday process stats and Ollama /api/ps monitoring."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import psutil
import pytest

from friday.core.stats import collect_stats, format_stats


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeHttpClient:
    def __init__(self, payload: dict[str, Any] | Exception) -> None:
        self._payload = payload

    async def get(self, url: str, timeout: float = 2.0) -> _FakeResponse:
        if isinstance(self._payload, Exception):
            raise self._payload
        return _FakeResponse(self._payload)


def _mock_psutil_process(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_proc = SimpleNamespace(
        memory_info=lambda: SimpleNamespace(rss=48 * 1024 * 1024),
        cpu_percent=lambda interval=0.05: 3.5,
        num_threads=lambda: 6,
    )
    monkeypatch.setattr(psutil, "Process", lambda: fake_proc)


@pytest.mark.asyncio
async def test_collect_stats_with_mocked_psutil_and_ollama_ps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_psutil_process(monkeypatch)
    now = datetime(2026, 11, 30, 10, 0, 15, tzinfo=timezone.utc)
    fake_client = _FakeHttpClient(
        {
            "models": [
                {
                    "name": "llama3.2:3b",
                    "size": 2048 * 1024 * 1024,
                    "expires_at": "2026-11-30T10:02:00.123456789Z",
                }
            ]
        }
    )

    stats = await collect_stats(
        "http://localhost:11434",
        client=fake_client,
        now_fn=lambda: now,
    )

    assert stats.process.ram_mb == pytest.approx(48.0)
    assert stats.process.cpu_percent == pytest.approx(3.5)
    assert stats.process.threads == 6
    assert stats.ollama_reachable is True
    assert len(stats.ollama_models) == 1
    assert stats.ollama_models[0].name == "llama3.2:3b"
    assert stats.ollama_models[0].ram_mb == pytest.approx(2048.0)
    assert stats.ollama_models[0].expires_in_seconds == pytest.approx(105.0, abs=0.5)

    rendered = format_stats(stats)
    assert "Friday process: RAM 48.0 MB | CPU 3.5% | Threads 6" in rendered
    assert "Ollama model: llama3.2:3b | RAM 2048.0 MB | Unload in 1m 45s" in rendered


@pytest.mark.asyncio
async def test_collect_stats_when_ollama_not_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_psutil_process(monkeypatch)
    fake_client = _FakeHttpClient(ConnectionRefusedError("Connection refused"))

    stats = await collect_stats("http://localhost:11434", client=fake_client)

    assert stats.process.ram_mb == pytest.approx(48.0)
    assert stats.ollama_reachable is False
    assert stats.ollama_models == []
    assert "ConnectionRefusedError" in (stats.ollama_error or "")

    rendered = format_stats(stats)
    assert "Friday process: RAM 48.0 MB" in rendered
    assert "Ollama: not reachable" in rendered


@pytest.mark.asyncio
async def test_collect_stats_when_ollama_has_no_model_loaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mock_psutil_process(monkeypatch)
    fake_client = _FakeHttpClient({"models": []})

    stats = await collect_stats("http://localhost:11434", client=fake_client)

    assert stats.ollama_reachable is True
    assert stats.ollama_models == []
    assert "Ollama: reachable (no model loaded)" in format_stats(stats)
