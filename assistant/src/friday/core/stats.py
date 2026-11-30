"""On-demand process and Ollama resource monitoring (no background polling)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import re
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
    """Combined Friday process and local Ollama status snapshot."""

    process: ProcessStats
    ollama_reachable: bool
    ollama_models: list[OllamaModelStatus]
    ollama_error: str | None = None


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
    # Clamp >6 fractional digits (Go nanoseconds) to microseconds for Python 3.11.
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
    timeout: float = 2.0,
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


async def collect_stats(
    host: str = "http://localhost:11434",
    *,
    process: Any | None = None,
    cpu_interval: float = 0.05,
    client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> ResourceStats:
    """Collect process stats and Ollama status on demand."""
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
