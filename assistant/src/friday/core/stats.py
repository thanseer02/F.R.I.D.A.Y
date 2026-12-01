"""Process, Ollama, and system resource monitoring (pure Python, no Qt)."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import platform
import re
import time
from typing import Any

FRACTIONAL_SECONDS_RE = re.compile(r"\.(\d+)")


@dataclass(frozen=True, slots=True)
class ProcessStats:
    """Memory, CPU, and thread count for the current Friday Python process."""

    ram_mb: float
    cpu_percent: float
    threads: int


@dataclass(frozen=True, slots=True)
class OllamaModelStatus:
    """Runtime memory and unload countdown for a single loaded Ollama model."""

    name: str
    ram_mb: float
    expires_in_seconds: float | None


@dataclass(frozen=True, slots=True)
class ResourceStats:
    """Combined Friday process and local Ollama status snapshot (CLI summary)."""

    process: ProcessStats
    ollama_reachable: bool
    ollama_models: list[OllamaModelStatus]
    ollama_error: str | None = None


@dataclass(frozen=True, slots=True)
class FridayProcessMetrics:
    """Normalized Friday process metrics (None renders as 'n/a' on AccessDenied)."""

    cpu_percent: float | None = None
    ram_mb: float | None = None
    threads: int | None = None


@dataclass(frozen=True, slots=True)
class OllamaProcessMetrics:
    """Aggregated Ollama server + runner child process metrics."""

    cpu_percent: float | None = None
    ram_mb: float | None = None
    running: bool = False


@dataclass(frozen=True, slots=True)
class LoadedModelMetrics:
    """Loaded model metadata from Ollama GET /api/ps."""

    name: str | None = None
    size_mb: float | None = None
    expires_in_seconds: float | None = None
    status_text: str = "Ollama offline"


@dataclass(frozen=True, slots=True)
class SystemMetrics:
    """Host CPU, RAM, and swap metrics."""

    cpu_percent: float | None = None
    ram_used_mb: float = 0.0
    ram_total_mb: float = 0.0
    ram_percent: float = 0.0
    swap_used_mb: float | None = None
    swap_total_mb: float | None = None


@dataclass(frozen=True, slots=True)
class LastReplyMetrics:
    """Timing and generation throughput from the latest reply."""

    response_time_s: float | None = None
    tokens_per_sec: float | None = None


@dataclass(frozen=True, slots=True)
class StatsPoint:
    """Single compact sample stored in the sparkline ring buffer."""

    friday_cpu: float
    friday_ram_mb: float
    ollama_cpu: float
    ollama_ram_mb: float
    system_cpu: float
    system_ram_percent: float


@dataclass(frozen=True, slots=True)
class StatsSnapshot:
    """Complete live snapshot consumed by the desktop stats view and tooltip."""

    friday: FridayProcessMetrics
    ollama: OllamaProcessMetrics
    model: LoadedModelMetrics
    system: SystemMetrics
    last_reply: LastReplyMetrics = field(default_factory=LastReplyMetrics)
    timestamp: float = 0.0


def normalize_cpu_percent(raw_cpu: float, logical_cores: int) -> float:
    """Normalize process CPU% by logical cores so values stay within [0, 100]."""
    cores = max(1, int(logical_cores))
    return round(min(100.0, max(0.0, float(raw_cpu) / cores)), 2)


def get_process_ram_mb(process: Any | None = None) -> float:
    """Return current Friday process RSS in MB using psutil."""
    import psutil

    proc = process or psutil.Process()
    return float(proc.memory_info().rss) / (1024 * 1024)


def get_process_stats(
    process: Any | None = None,
    *,
    cpu_interval: float = 0.05,
) -> ProcessStats:
    """Read Friday process RAM (MB), CPU %, and thread count on demand."""
    import psutil

    proc = process or psutil.Process()
    ram_mb = float(proc.memory_info().rss) / (1024 * 1024)
    cpu_pct = float(proc.cpu_percent(interval=cpu_interval))
    threads = int(proc.num_threads())
    return ProcessStats(ram_mb=ram_mb, cpu_percent=cpu_pct, threads=threads)


def _parse_iso_timestamp(value: str) -> datetime | None:
    raw = value.strip()
    if not raw:
        return None
    normalized = FRACTIONAL_SECONDS_RE.sub(
        lambda m: "." + m.group(1)[:6],
        raw,
    )
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_ollama_models(
    payload: dict[str, Any],
    now: datetime,
) -> list[OllamaModelStatus]:
    models: list[OllamaModelStatus] = []
    for item in payload.get("models") or ():
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "unknown")
        size_bytes = float(item.get("size") or item.get("size_vram") or 0)
        ram_mb = size_bytes / (1024 * 1024)

        expires_in: float | None = None
        expires_raw = item.get("expires_at")
        if isinstance(expires_raw, str) and expires_raw.strip():
            expires_dt = _parse_iso_timestamp(expires_raw)
            if expires_dt is not None:
                expires_in = max(0.0, (expires_dt - now).total_seconds())

        models.append(
            OllamaModelStatus(
                name=name,
                ram_mb=ram_mb,
                expires_in_seconds=expires_in,
            )
        )
    return models


async def fetch_ollama_status(
    host: str = "http://localhost:11434",
    *,
    timeout: float = 1.5,
    client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> tuple[bool, list[OllamaModelStatus], str | None]:
    """Query Ollama `GET /api/ps` once; return reachable=False on failure."""
    url = f"{host.rstrip('/')}/api/ps"
    clock = now_fn or (lambda: datetime.now(timezone.utc))

    try:
        if client is not None:
            response = await client.get(url, timeout=timeout)
        else:
            import httpx

            async with httpx.AsyncClient(timeout=timeout) as managed_client:
                response = await managed_client.get(url)

        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            payload = {}
        return True, _parse_ollama_models(payload, clock()), None
    except Exception as exc:
        return False, [], f"{type(exc).__name__}: {exc}"


async def unload_loaded_model(
    host: str,
    model_name: str,
    *,
    timeout: float = 2.0,
    client: Any | None = None,
) -> bool:
    """Ask Ollama to unload ``model_name`` immediately (`keep_alive = 0`)."""
    if not model_name:
        return False
    url = f"{host.rstrip('/')}/api/generate"
    body = {"model": model_name, "prompt": "", "keep_alive": 0, "stream": False}
    try:
        if client is not None:
            response = await client.post(url, json=body, timeout=timeout)
        else:
            import httpx

            async with httpx.AsyncClient(timeout=timeout) as managed_client:
                response = await managed_client.post(url, json=body)
        response.raise_for_status()
        return True
    except Exception:
        return False


async def collect_stats(
    host: str = "http://localhost:11434",
    *,
    process: Any | None = None,
    cpu_interval: float = 0.05,
    client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> ResourceStats:
    """Collect process stats and Ollama status on demand (CLI `/stats` & `friday stats`)."""
    proc_stats = await asyncio.to_thread(
        get_process_stats,
        process,
        cpu_interval=cpu_interval,
    )
    reachable, models, error = await fetch_ollama_status(
        host,
        client=client,
        now_fn=now_fn,
    )
    return ResourceStats(
        process=proc_stats,
        ollama_reachable=reachable,
        ollama_models=models,
        ollama_error=error,
    )


def _is_ollama_process_name(name: str) -> bool:
    lower = name.strip().lower()
    return lower in {"ollama", "ollama.exe"} or lower.startswith("ollama ")


def _is_ollama_runner_name(name: str) -> bool:
    lower = name.strip().lower()
    return "ollama" in lower


class StatsMonitor:
    """Cached psutil sampler with CPU normalization and bounded sparkline ring buffer."""

    def __init__(
        self,
        *,
        host: str = "http://localhost:11434",
        history_size: int = 60,
        logical_cores: int | None = None,
        psutil_module: Any | None = None,
    ) -> None:
        self.host = host
        self._history: deque[StatsPoint] = deque(maxlen=max(1, int(history_size)))
        self._psutil_override = psutil_module
        self._logical_cores = logical_cores
        self._primed = False
        self._friday_proc: Any | None = None
        self._ollama_proc: Any | None = None
        self._ollama_children: dict[int, Any] = {}

    def _ps(self) -> Any:
        if self._psutil_override is not None:
            return self._psutil_override
        import psutil

        return psutil

    def _cores(self) -> int:
        if self._logical_cores is not None:
            return max(1, int(self._logical_cores))
        count = self._ps().cpu_count(logical=True)
        self._logical_cores = max(1, int(count or os.cpu_count() or 1))
        return self._logical_cores

    def _ensure_primed(self) -> None:
        ps = self._ps()
        if self._friday_proc is None:
            self._friday_proc = ps.Process()
        if not self._primed:
            self._primed = True
            try:
                ps.cpu_percent(interval=None)
            except Exception:
                pass
            try:
                self._friday_proc.cpu_percent(interval=None)
            except Exception:
                pass

    def _discover_ollama_process(self) -> Any | None:
        ps = self._ps()
        fallback: Any | None = None
        try:
            for proc in ps.process_iter(["pid", "name"]):
                try:
                    info = proc.info if hasattr(proc, "info") else {}
                    name = str(info.get("name") or proc.name() or "")
                    if _is_ollama_process_name(name):
                        proc.cpu_percent(interval=None)
                        return proc
                    if fallback is None and _is_ollama_runner_name(name):
                        fallback = proc
                except (ps.NoSuchProcess, ps.AccessDenied):
                    continue
        except Exception:
            return None
        if fallback is not None:
            try:
                fallback.cpu_percent(interval=None)
            except Exception:
                pass
        return fallback

    def _read_single_process(self, proc: Any, cores: int) -> tuple[float | None, float | None, int | None]:
        ps = self._ps()
        cpu: float | None = None
        ram_mb: float | None = None
        threads: int | None = None
        try:
            raw_cpu = proc.cpu_percent(interval=None)
            cpu = normalize_cpu_percent(float(raw_cpu), cores)
        except (ps.AccessDenied, ps.NoSuchProcess):
            cpu = None
        try:
            ram_mb = float(proc.memory_info().rss) / (1024 * 1024)
        except (ps.AccessDenied, ps.NoSuchProcess):
            ram_mb = None
        try:
            threads = int(proc.num_threads())
        except (ps.AccessDenied, ps.NoSuchProcess):
            threads = None
        return cpu, ram_mb, threads

    def _read_ollama_metrics(self, cores: int) -> OllamaProcessMetrics:
        ps = self._ps()
        if self._ollama_proc is not None:
            try:
                if hasattr(self._ollama_proc, "is_running") and not self._ollama_proc.is_running():
                    self._ollama_proc = None
                    self._ollama_children.clear()
            except (ps.NoSuchProcess, ps.AccessDenied):
                self._ollama_proc = None
                self._ollama_children.clear()

        if self._ollama_proc is None:
            self._ollama_proc = self._discover_ollama_process()
            self._ollama_children.clear()

        if self._ollama_proc is None:
            return OllamaProcessMetrics(cpu_percent=None, ram_mb=None, running=False)

        # Read parent + children; re-discover once if parent vanished mid-read.
        for attempt in range(2):
            if self._ollama_proc is None:
                break
            try:
                raw_cpu = float(self._ollama_proc.cpu_percent(interval=None))
                total_rss = float(self._ollama_proc.memory_info().rss)
                children_list = list(self._ollama_proc.children(recursive=True))
                seen_pids: set[int] = set()

                for child in children_list:
                    try:
                        pid = int(child.pid)
                        seen_pids.add(pid)
                        cached_child = self._ollama_children.get(pid)
                        if cached_child is None:
                            # Prime newly spawned runner child process once
                            try:
                                child.cpu_percent(interval=None)
                            except (ps.AccessDenied, ps.NoSuchProcess):
                                pass
                            self._ollama_children[pid] = child
                            cached_child = child
                        raw_cpu += float(cached_child.cpu_percent(interval=None))
                        total_rss += float(cached_child.memory_info().rss)
                    except (ps.NoSuchProcess, ps.AccessDenied):
                        continue

                # Prune exited children
                for stale_pid in list(self._ollama_children):
                    if stale_pid not in seen_pids:
                        del self._ollama_children[stale_pid]

                return OllamaProcessMetrics(
                    cpu_percent=normalize_cpu_percent(raw_cpu, cores),
                    ram_mb=total_rss / (1024 * 1024),
                    running=True,
                )
            except ps.NoSuchProcess:
                self._ollama_proc = self._discover_ollama_process() if attempt == 0 else None
                self._ollama_children.clear()
            except ps.AccessDenied:
                return OllamaProcessMetrics(cpu_percent=None, ram_mb=None, running=True)

        return OllamaProcessMetrics(cpu_percent=None, ram_mb=None, running=False)

    def _collect_psutil_pass(self) -> tuple[FridayProcessMetrics, OllamaProcessMetrics, SystemMetrics]:
        ps = self._ps()
        self._ensure_primed()
        cores = self._cores()

        f_cpu, f_ram, f_threads = self._read_single_process(self._friday_proc, cores)
        friday_metrics = FridayProcessMetrics(
            cpu_percent=f_cpu,
            ram_mb=f_ram,
            threads=f_threads,
        )

        ollama_metrics = self._read_ollama_metrics(cores)

        sys_cpu: float | None = None
        try:
            sys_cpu = min(100.0, max(0.0, float(ps.cpu_percent(interval=None))))
        except Exception:
            sys_cpu = None

        vm = ps.virtual_memory()
        ram_total_mb = float(vm.total) / (1024 * 1024)
        ram_used_mb = float(vm.used) / (1024 * 1024)
        ram_percent = float(vm.percent)

        swap_used_mb: float | None = None
        swap_total_mb: float | None = None
        try:
            swap = ps.swap_memory()
            if getattr(swap, "total", 0) > 0:
                swap_used_mb = float(swap.used) / (1024 * 1024)
                swap_total_mb = float(swap.total) / (1024 * 1024)
        except Exception:
            pass

        system_metrics = SystemMetrics(
            cpu_percent=sys_cpu,
            ram_used_mb=ram_used_mb,
            ram_total_mb=ram_total_mb,
            ram_percent=ram_percent,
            swap_used_mb=swap_used_mb,
            swap_total_mb=swap_total_mb,
        )
        return friday_metrics, ollama_metrics, system_metrics

    @property
    def history(self) -> list[StatsPoint]:
        """Return bounded ring-buffer points in chronological order."""
        return list(self._history)

    def clear_history(self) -> None:
        """Discard sparkline history when the stats view closes."""
        self._history.clear()

    async def sample(
        self,
        *,
        last_reply: LastReplyMetrics | None = None,
        client: Any | None = None,
        now_fn: Callable[[], datetime] | None = None,
        record_history: bool = True,
    ) -> StatsSnapshot:
        """Take one psutil + Ollama /api/ps sample and optionally append to ring buffer."""
        friday_m, ollama_m, system_m = await asyncio.to_thread(self._collect_psutil_pass)
        reachable, models, _ = await fetch_ollama_status(
            self.host,
            timeout=1.5,
            client=client,
            now_fn=now_fn,
        )

        if not reachable:
            model_m = LoadedModelMetrics(status_text="Ollama offline")
        elif not models:
            model_m = LoadedModelMetrics(status_text="No model loaded")
        else:
            top = models[0]
            model_m = LoadedModelMetrics(
                name=top.name,
                size_mb=top.ram_mb,
                expires_in_seconds=top.expires_in_seconds,
                status_text=top.name,
            )

        ollama_running = ollama_m.running or reachable
        final_ollama = OllamaProcessMetrics(
            cpu_percent=ollama_m.cpu_percent,
            ram_mb=ollama_m.ram_mb,
            running=ollama_running,
        )

        if record_history:
            self._history.append(
                StatsPoint(
                    friday_cpu=friday_m.cpu_percent or 0.0,
                    friday_ram_mb=friday_m.ram_mb or 0.0,
                    ollama_cpu=final_ollama.cpu_percent or 0.0,
                    ollama_ram_mb=final_ollama.ram_mb or 0.0,
                    system_cpu=system_m.cpu_percent or 0.0,
                    system_ram_percent=system_m.ram_percent,
                )
            )

        return StatsSnapshot(
            friday=friday_m,
            ollama=final_ollama,
            model=model_m,
            system=system_m,
            last_reply=last_reply or LastReplyMetrics(),
            timestamp=time.monotonic(),
        )


def format_duration(seconds: float | None) -> str:
    """Format remaining seconds until model unload."""
    if seconds is None:
        return "unknown"
    total = int(round(seconds))
    if total <= 0:
        return "0s (unloading)"
    minutes, rem = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours}h {minutes}m {rem}s"
    if minutes > 0:
        return f"{minutes}m {rem}s"
    return f"{rem}s"


def format_stats(stats: ResourceStats) -> str:
    """Render a concise multi-line resource summary."""
    lines = [
        (
            f"Friday process: RAM {stats.process.ram_mb:.1f} MB | "
            f"CPU {stats.process.cpu_percent:.1f}% | "
            f"Threads {stats.process.threads}"
        )
    ]
    if not stats.ollama_reachable:
        lines.append("Ollama: not reachable")
    elif not stats.ollama_models:
        lines.append("Ollama: reachable (no model loaded)")
    else:
        for model in stats.ollama_models:
            unload_str = format_duration(model.expires_in_seconds)
            lines.append(
                f"Ollama model: {model.name} | "
                f"RAM {model.ram_mb:.1f} MB | "
                f"Unload in {unload_str}"
            )
    return "\n".join(lines)


def format_tooltip_summary(snapshot: StatsSnapshot) -> str:
    """Format one-line hover tooltip summary for the floating character."""
    cpu_str = (
        f"{snapshot.friday.cpu_percent:.0f}%"
        if snapshot.friday.cpu_percent is not None
        else "n/a"
    )
    ram_str = (
        f"{snapshot.friday.ram_mb:.0f} MB"
        if snapshot.friday.ram_mb is not None
        else "n/a"
    )
    model_str = snapshot.model.name if snapshot.model.name else snapshot.model.status_text
    return f"CPU {cpu_str} | RAM {ram_str} | {model_str}"


def format_clipboard_report(snapshot: StatsSnapshot) -> str:
    """Format a plain-text diagnostic report for copying to clipboard."""
    def _opt(val: float | None, fmt: str = ".1f", suffix: str = "") -> str:
        if val is None:
            return "n/a"
        return f"{format(val, fmt)}{suffix}"

    lines = [
        f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python: {platform.python_version()}",
        (
            f"Friday: CPU {_opt(snapshot.friday.cpu_percent, '.1f', '%')} | "
            f"RAM {_opt(snapshot.friday.ram_mb, '.1f', ' MB')} | "
            f"Threads {snapshot.friday.threads if snapshot.friday.threads is not None else 'n/a'}"
        ),
        (
            f"Ollama: {'Running' if snapshot.ollama.running else 'Offline'} | "
            f"CPU {_opt(snapshot.ollama.cpu_percent, '.1f', '%')} | "
            f"RAM {_opt(snapshot.ollama.ram_mb, '.1f', ' MB')}"
        ),
        (
            f"Model: {snapshot.model.status_text} | "
            f"Size {_opt(snapshot.model.size_mb, '.1f', ' MB')} | "
            f"Unload in {format_duration(snapshot.model.expires_in_seconds)}"
        ),
        (
            f"System: CPU {_opt(snapshot.system.cpu_percent, '.1f', '%')} | "
            f"RAM {snapshot.system.ram_used_mb:.0f}/{snapshot.system.ram_total_mb:.0f} MB "
            f"({snapshot.system.ram_percent:.1f}%)"
        ),
    ]
    if snapshot.system.swap_total_mb is not None and snapshot.system.swap_used_mb is not None:
        lines.append(
            f"Swap: {snapshot.system.swap_used_mb:.0f}/{snapshot.system.swap_total_mb:.0f} MB"
        )
    lines.append(
        f"Last reply: {_opt(snapshot.last_reply.response_time_s, '.2f', 's')} | "
        f"{_opt(snapshot.last_reply.tokens_per_sec, '.1f', ' tok/s')}"
    )
    return "\n".join(lines)
