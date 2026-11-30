"""Unit tests for configuration dataclasses, validation, and JSON serialization."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from friday_llm.config import ExperimentConfig, ModelConfig, load_config, save_config


class TestExperimentConfig(unittest.TestCase):
    """Tests for ExperimentConfig defaults, disk I/O, and invariant checks."""

    def test_default_and_tiny_configs_load_and_validate(self) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        for rel_path in ("configs/default.json", "configs/tiny_debug.json"):
            cfg = load_config(repo_root / rel_path)
            cfg.validate()
            self.assertEqual(cfg.tokenizer.vocab_size, cfg.model.vocab_size)
            self.assertGreater(cfg.model.estimate_parameter_count(), 0)

    def test_save_and_load_roundtrip(self) -> None:
        cfg = ExperimentConfig()
        cfg.seed = 99
        cfg.model.d_model = 128
        cfg.model.n_heads = 4
        cfg.model.d_ff = 512

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "nested" / "config.json"
            save_config(cfg, target)
            loaded = load_config(target)

        self.assertEqual(loaded, cfg)
        self.assertEqual(loaded.model.head_dim, 32)

    def test_invalid_head_divisibility_raises(self) -> None:
        model_cfg = ModelConfig(d_model=130, n_heads=4)
        with self.assertRaises(ValueError):
            model_cfg.validate()

    def test_vocab_mismatch_between_tokenizer_and_model_raises(self) -> None:
        cfg = ExperimentConfig()
        cfg.tokenizer.vocab_size = 512
        cfg.model.vocab_size = 1024
        with self.assertRaises(ValueError):
            cfg.validate()

    def test_invalid_data_splits_raise(self) -> None:
        cfg = ExperimentConfig()
        cfg.data.train_split = 0.8
        cfg.data.val_split = 0.3
        with self.assertRaises(ValueError):
            cfg.validate()

    def test_estimate_parameter_count_weight_tying_difference(self) -> None:
        tied = ModelConfig(vocab_size=1000, d_model=64, n_heads=2, n_layers=2, d_ff=256, tie_weights=True)
        untied = ModelConfig(vocab_size=1000, d_model=64, n_heads=2, n_layers=2, d_ff=256, tie_weights=False)
        self.assertEqual(
            untied.estimate_parameter_count() - tied.estimate_parameter_count(),
            1000 * 64,
        )


if __name__ == "__main__":
    unittest.main()
