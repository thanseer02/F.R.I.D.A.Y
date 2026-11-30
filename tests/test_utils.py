"""Unit tests for logging, reproducibility, and hardware/device utilities."""

from __future__ import annotations

from pathlib import Path
import random
import tempfile
import unittest

import numpy as np
import torch

from friday_llm.utils import inspect_environment, resolve_device, set_seed, setup_logging


class TestLoggingUtils(unittest.TestCase):
    """Tests for structured console and file logging."""

    def test_setup_logging_writes_to_file_without_duplicate_handlers(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = setup_logging(
                name="friday_llm.test_logger",
                level="DEBUG",
                log_dir=tmpdir,
                log_to_file=True,
                experiment_name="unit_test_run",
            )
            # Calling twice must replace rather than stack handlers
            logger = setup_logging(
                name="friday_llm.test_logger",
                level="INFO",
                log_dir=tmpdir,
                log_to_file=True,
                experiment_name="unit_test_run",
            )
            self.assertEqual(len(logger.handlers), 2)
            logger.info("phase1-log-check")

            for handler in list(logger.handlers):
                handler.flush()
                handler.close()
                logger.removeHandler(handler)

            log_file = Path(tmpdir) / "unit_test_run.log"
            self.assertTrue(log_file.is_file())
            self.assertIn("phase1-log-check", log_file.read_text(encoding="utf-8"))


class TestReproducibilityUtils(unittest.TestCase):
    """Tests for deterministic seeding across Python, NumPy, and PyTorch."""

    def test_set_seed_produces_identical_sequences(self) -> None:
        set_seed(1234)
        py_a = [random.random() for _ in range(5)]
        np_a = np.random.rand(5)
        torch_a = torch.randn(5)

        set_seed(1234)
        py_b = [random.random() for _ in range(5)]
        np_b = np.random.rand(5)
        torch_b = torch.randn(5)

        self.assertEqual(py_a, py_b)
        self.assertTrue(np.allclose(np_a, np_b))
        self.assertTrue(torch.equal(torch_a, torch_b))

    def test_negative_seed_raises(self) -> None:
        with self.assertRaises(ValueError):
            set_seed(-1)


class TestDeviceUtils(unittest.TestCase):
    """Tests for hardware introspection and device resolution."""

    def test_inspect_environment_returns_valid_snapshot(self) -> None:
        info = inspect_environment()
        self.assertGreaterEqual(info.cpu_cores, 1)
        self.assertIn(info.recommended_device, ("cuda", "mps", "cpu"))
        self.assertEqual(info.torch_version, torch.__version__)

    def test_resolve_device_cpu_and_auto(self) -> None:
        self.assertEqual(resolve_device("cpu").type, "cpu")
        self.assertIn(resolve_device("auto").type, ("cuda", "mps", "cpu"))

    def test_resolve_invalid_device_raises(self) -> None:
        with self.assertRaises(ValueError):
            resolve_device("tpu")


if __name__ == "__main__":
    unittest.main()
