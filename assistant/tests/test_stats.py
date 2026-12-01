"""Unit tests for on-demand Friday process stats, StatsMonitor, and Ollama /api/ps."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import psutil
import pytest

from friday.core.stats import (
    LastReplyMetrics,
    StatsMonitor,
    collect_stats,
    format_clipboard_report,
    format_stats,
    format_tooltip_summary,
    normalize_cpu_percent,
    unload_loaded_model,
)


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
        self.posted: list[tuple[str, dict[str, Any]]] = []

    async def get(self, url: str, timeout: float = 2.0) -> _FakeResponse:
        if isinstance(self._payload, Exception):
            raise self._payload
        return _FakeResponse(self._payload)

    async def post(self, url: str, json: dict[str, Any], timeout: float = 2.0) -> _FakeResponse:
        self.posted.append((url, json))
        if isinstance(self._payload, Exception):
            raise self._payload
        return _FakeResponse({"done": True})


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


def test_cpu_normalization() -> None:
    assert normalize_cpu_percent(400.0, 8) == pytest.approx(50.0)
    assert normalize_cpu_percent(1200.0, 8) == pytest.approx(100.0)
    assert normalize_cpu_percent(-5.0, 4) == pytest.approx(0.0)


class _FakePsProcess:
    def __init__(
        self,
        *,
        pid: int,
        name: str,
        rss_mb: float,
        cpu_raw: float,
        threads: int = 4,
        children_list: list[_FakePsProcess] | None = None,
        deny_access: bool = False,
        alive: bool = True,
    ) -> None:
        self.pid = pid
        self.info = {"pid": pid, "name": name}
        self._name = name
        self._rss_bytes = int(rss_mb * 1024 * 1024)
        self._cpu_raw = cpu_raw
        self._threads = threads
        self._children = children_list or []
        self._deny_access = deny_access
        self.alive = alive

    def name(self) -> str:
        return self._name

    def is_running(self) -> bool:
        return self.alive

    def cpu_percent(self, interval: float | None = None) -> float:
        if not self.alive:
            raise psutil.NoSuchProcess(self.pid)
        if self._deny_access:
            raise psutil.AccessDenied(self.pid)
        return self._cpu_raw

    def memory_info(self) -> SimpleNamespace:
        if not self.alive:
            raise psutil.NoSuchProcess(self.pid)
        if self._deny_access:
            raise psutil.AccessDenied(self.pid)
        return SimpleNamespace(rss=self._rss_bytes)

    def num_threads(self) -> int:
        if self._deny_access:
            raise psutil.AccessDenied(self.pid)
        return self._threads

    def children(self, recursive: bool = True) -> list[_FakePsProcess]:
        if not self.alive:
            raise psutil.NoSuchProcess(self.pid)
        return list(self._children)


def _build_fake_psutil(
    friday_proc: _FakePsProcess,
    process_list_fn: Any,
) -> SimpleNamespace:
    return SimpleNamespace(
        NoSuchProcess=psutil.NoSuchProcess,
        AccessDenied=psutil.AccessDenied,
        cpu_count=lambda logical=True: 8,
        cpu_percent=lambda interval=None: 24.0,
        Process=lambda: friday_proc,
        process_iter=lambda attrs=None: iter(process_list_fn()),
        virtual_memory=lambda: SimpleNamespace(
            total=8192 * 1024 * 1024,
            used=4096 * 1024 * 1024,
            percent=50.0,
        ),
        swap_memory=lambda: SimpleNamespace(
            total=2048 * 1024 * 1024,
            used=256 * 1024 * 1024,
        ),
    )


@pytest.mark.asyncio
async def test_stats_monitor_sums_ollama_children_normalizes_cpu_and_rediscovers_pid() -> None:
    friday_proc = _FakePsProcess(pid=100, name="python", rss_mb=110.0, cpu_raw=16.0, threads=5)
    runner_child = _FakePsProcess(pid=201, name="ollama_llama_server", rss_mb=1900.0, cpu_raw=320.0)
    ollama_v1 = _FakePsProcess(
        pid=200,
        name="ollama",
        rss_mb=100.0,
        cpu_raw=80.0,
        children_list=[runner_child],
    )
    ollama_v2 = _FakePsProcess(
        pid=300,
        name="ollama",
        rss_mb=120.0,
        cpu_raw=160.0,
        children_list=[],
    )

    current_procs = [friday_proc, ollama_v1]
    fake_ps = _build_fake_psutil(friday_proc, lambda: current_procs)
    monitor = StatsMonitor(history_size=5, logical_cores=8, psutil_module=fake_ps)

    now = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    client = _FakeHttpClient(
        {
            "models": [
                {
                    "name": "llama3.2:3b",
                    "size": 2000 * 1024 * 1024,
                    "expires_at": "2026-12-01T10:02:00Z",
                }
            ]
        }
    )

    snap1 = await monitor.sample(
        last_reply=LastReplyMetrics(response_time_s=1.25, tokens_per_sec=28.4),
        client=client,
        now_fn=lambda: now,
    )
    assert snap1.friday.cpu_percent == pytest.approx(2.0)  # 16 / 8
    assert snap1.friday.ram_mb == pytest.approx(110.0)
    assert snap1.ollama.running is True
    assert snap1.ollama.cpu_percent == pytest.approx(50.0)  # (80 + 320) / 8 = 50%
    assert snap1.ollama.ram_mb == pytest.approx(2000.0)  # 100 + 1900
    assert snap1.model.name == "llama3.2:3b"
    assert snap1.last_reply.tokens_per_sec == pytest.approx(28.4)
    assert "CPU 2% | RAM 110 MB | llama3.2:3b" == format_tooltip_summary(snap1)
    assert "llama3.2:3b" in format_clipboard_report(snap1)

    # Simulate Ollama restarting under a new PID (200 died -> 300 spawned)
    ollama_v1.alive = False
    current_procs = [friday_proc, ollama_v2]
    snap2 = await monitor.sample(client=client, now_fn=lambda: now)
    assert snap2.ollama.running is True
    assert snap2.ollama.cpu_percent == pytest.approx(20.0)  # 160 / 8
    assert snap2.ollama.ram_mb == pytest.approx(120.0)


@pytest.mark.asyncio
async def test_stats_monitor_ring_buffer_cap_and_access_denied() -> None:
    denied_proc = _FakePsProcess(
        pid=100,
        name="python",
        rss_mb=50.0,
        cpu_raw=10.0,
        deny_access=True,
    )
    fake_ps = _build_fake_psutil(denied_proc, lambda: [])
    monitor = StatsMonitor(history_size=4, logical_cores=8, psutil_module=fake_ps)
    offline_client = _FakeHttpClient(ConnectionRefusedError("offline"))

    for _ in range(7):
        snap = await monitor.sample(client=offline_client)
        assert snap.friday.cpu_percent is None
        assert snap.friday.ram_mb is None
        assert snap.model.status_text == "Ollama offline"
        assert "n/a" in format_tooltip_summary(snap)
        assert "n/a" in format_clipboard_report(snap)

    assert len(monitor.history) == 4
    monitor.clear_history()
    assert monitor.history == []


@pytest.mark.asyncio
async def test_unload_loaded_model_calls_keep_alive_zero() -> None:
    client = _FakeHttpClient({})
    ok = await unload_loaded_model("http://localhost:11434", "llama3.2:3b", client=client)
    assert ok is True
    assert client.posted == [
        (
            "http://localhost:11434/api/generate",
            {"model": "llama3.2:3b", "prompt": "", "keep_alive": 0, "stream": False},
        )
    ]
