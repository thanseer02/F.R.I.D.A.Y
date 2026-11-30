"""Hardware inspection and PyTorch device resolution utilities."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
import platform
import subprocess
from typing import Any, Dict, Optional

import torch


@dataclass
class HardwareInfo:
    """Snapshot of the local OS, CPU, memory, and PyTorch accelerator state."""

    os_name: str
    os_version: str
    machine_arch: str
    python_version: str
    torch_version: str
    cpu_model: str
    cpu_cores: int
    total_ram_gb: Optional[float]
    cuda_available: bool
    cuda_device_count: int
    mps_built: bool
    mps_available: bool
    recommended_device: str

    def to_dict(self) -> Dict[str, Any]:
        """Return hardware details as a plain dictionary."""
        return asdict(self)


def _detect_cpu_model() -> str:
    """Detect CPU model string with macOS sysctl fallback."""
    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            if out:
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.processor() or platform.machine() or "unknown"


def _detect_total_ram_gb() -> Optional[float]:
    """Detect physical system RAM in GiB using POSIX sysconf or macOS sysctl."""
    try:
        if hasattr(os, "sysconf") and "SC_PAGE_SIZE" in os.sysconf_names and "SC_PHYS_PAGES" in os.sysconf_names:
            page_size = os.sysconf("SC_PAGE_SIZE")
            phys_pages = os.sysconf("SC_PHYS_PAGES")
            if page_size > 0 and phys_pages > 0:
                return round((page_size * phys_pages) / (1024 ** 3), 2)
    except (OSError, ValueError):
        pass

    if platform.system() == "Darwin":
        try:
            out = subprocess.check_output(
                ["sysctl", "-n", "hw.memsize"],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            if out.isdigit():
                return round(int(out) / (1024 ** 3), 2)
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def resolve_device(requested: str = "auto") -> torch.device:
    """Resolve a PyTorch compute device cleanly.

    Priority for ``requested='auto'`` is CUDA -> Apple MPS -> CPU.
    Explicitly requesting an unavailable accelerator raises a RuntimeError so
    hardware mismatches fail loudly instead of silently degrading.
    """
    req = requested.lower().strip()
    if req == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        if torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")

    if req == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA device requested, but CUDA is not available.")
        return torch.device("cuda")

    if req == "mps":
        if not torch.backends.mps.is_available():
            raise RuntimeError(
                "MPS device requested, but torch.backends.mps.is_available() is False."
            )
        return torch.device("mps")

    if req == "cpu":
        return torch.device("cpu")

    raise ValueError(
        f"Unsupported device '{requested}'. Expected one of: 'auto', 'cpu', 'mps', 'cuda'."
    )


def inspect_environment() -> HardwareInfo:
    """Collect OS, hardware, and PyTorch backend capability information."""
    mps_built = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_built())
    mps_available = bool(
        getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()
    )
    cuda_available = bool(torch.cuda.is_available())
    cuda_count = torch.cuda.device_count() if cuda_available else 0
    recommended = str(resolve_device("auto"))

    return HardwareInfo(
        os_name=platform.system(),
        os_version=platform.mac_ver()[0] or platform.release(),
        machine_arch=platform.machine(),
        python_version=platform.python_version(),
        torch_version=torch.__version__,
        cpu_model=_detect_cpu_model(),
        cpu_cores=os.cpu_count() or 1,
        total_ram_gb=_detect_total_ram_gb(),
        cuda_available=cuda_available,
        cuda_device_count=cuda_count,
        mps_built=mps_built,
        mps_available=mps_available,
        recommended_device=recommended,
    )
