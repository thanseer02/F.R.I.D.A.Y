"""Deterministic random seed utilities for reproducible experiments."""

from __future__ import annotations

import os
import random

import numpy as np
import torch


def set_seed(seed: int, deterministic: bool = False) -> None:
    """Seed Python, NumPy, and PyTorch PRNGs for reproducible runs.

    Args:
        seed: Non-negative integer seed applied across all PRNG backends.
        deterministic: If True, enables PyTorch deterministic algorithms where
            supported (may slightly reduce throughput).
    """
    if seed < 0:
        raise ValueError(f"seed must be >= 0, got {seed}.")

    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)

    if torch.cuda.is_available():
        torch.cuda.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)

    if hasattr(torch, "mps") and torch.backends.mps.is_available():
        torch.mps.manual_seed(seed)

    if deterministic:
        torch.use_deterministic_algorithms(True, warn_only=True)
