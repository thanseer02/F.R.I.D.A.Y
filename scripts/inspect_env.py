"""Phase 1 CLI diagnostic script for hardware, environment, and config verification."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

# Ensure `src` is importable even when invoked directly without editable install.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import torch

from friday_llm.config import load_config
from friday_llm.utils import inspect_environment, resolve_device, set_seed, setup_logging


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Inspect development environment, PyTorch backends, and GPT config."
    )
    parser.add_argument(
        "--config",
        type=str,
        default="configs/default.json",
        help="Path to the experiment JSON configuration file.",
    )
    parser.add_argument(
        "--no-file-log",
        action="store_true",
        help="Disable writing diagnostic logs to disk.",
    )
    return parser.parse_args()


def main() -> int:
    """Run Phase 1 environment and configuration diagnostics."""
    args = parse_args()
    cfg = load_config(args.config)

    logger = setup_logging(
        name="friday_llm",
        level=cfg.logging.level,
        log_dir=cfg.logging.log_dir,
        log_to_file=cfg.logging.log_to_file and not args.no_file_log,
        experiment_name=cfg.logging.experiment_name,
    )

    set_seed(cfg.seed)
    hw = inspect_environment()
    device = resolve_device(cfg.device)

    # Lightweight tensor smoke test on resolved device
    x = torch.randn(128, 128, device=device)
    y = x @ x.T

    est_params = cfg.model.estimate_parameter_count()
    # FP32 weights + gradients + AdamW (m, v) ≈ 16 bytes/param
    est_static_mb = (est_params * 16) / (1024 ** 2)

    logger.info("OS: %s %s (%s)", hw.os_name, hw.os_version, hw.machine_arch)
    logger.info("Python: %s | PyTorch: %s", hw.python_version, hw.torch_version)
    logger.info(
        "CPU: %s (%d cores) | RAM: %s GiB",
        hw.cpu_model,
        hw.cpu_cores,
        hw.total_ram_gb if hw.total_ram_gb is not None else "unknown",
    )
    logger.info(
        "Accelerators | CUDA: %s (%d) | MPS built: %s, available: %s",
        hw.cuda_available,
        hw.cuda_device_count,
        hw.mps_built,
        hw.mps_available,
    )
    logger.info("Resolved compute device: %s | Smoke matmul shape: %s", device, tuple(y.shape))
    logger.info(
        "Model config '%s': ~%s parameters (~%.1f MiB FP32 static state)",
        args.config,
        f"{est_params:,}",
        est_static_mb,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
