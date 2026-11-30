"""Structured console and file logging utilities."""

from __future__ import annotations

import logging
from pathlib import Path
import sys
from typing import Optional, Union

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(
    name: str = "friday_llm",
    level: str = "INFO",
    log_dir: Optional[Union[str, Path]] = "logs",
    log_to_file: bool = True,
    experiment_name: str = "friday_gpt",
) -> logging.Logger:
    """Configure a logger with console output and optional file output.

    Replaces any existing handlers on the target logger to prevent duplicate
    log lines when called multiple times across scripts or tests.
    """
    numeric_level = getattr(logging, level.upper(), None)
    if not isinstance(numeric_level, int):
        raise ValueError(f"Invalid logging level: '{level}'.")

    logger = logging.getLogger(name)
    logger.setLevel(numeric_level)
    logger.propagate = False

    # Close and clear existing handlers to avoid duplicate records.
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT)

    console_handler = logging.StreamHandler(stream=sys.stdout)
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    if log_to_file and log_dir is not None:
        log_path = Path(log_dir)
        log_path.mkdir(parents=True, exist_ok=True)
        file_path = log_path / f"{experiment_name}.log"
        file_handler = logging.FileHandler(file_path, encoding="utf-8")
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def get_logger(name: str = "friday_llm") -> logging.Logger:
    """Return a child or named logger under the friday_llm hierarchy."""
    return logging.getLogger(name)
