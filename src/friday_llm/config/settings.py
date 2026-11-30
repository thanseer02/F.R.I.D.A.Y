"""Typed configuration dataclasses, validation, and JSON serialization.

All model, tokenizer, dataset, training, generation, and logging hyperparameters
live here so every experiment is reproducible and hardware-constrained by design.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any, Dict, List, Union

VALID_TOKENIZER_TYPES = ("char", "bpe")
VALID_POSITIONAL_ENCODINGS = ("learned", "sinusoidal")
VALID_DEVICES = ("auto", "cpu", "mps", "cuda")
VALID_DTYPES = ("float32", "float16", "bfloat16")
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


@dataclass
class DataConfig:
    """Dataset paths, splitting ratios, and preprocessing settings."""

    raw_data_dir: str = "data/raw"
    processed_data_dir: str = "data/processed"
    train_split: float = 0.9
    val_split: float = 0.1
    num_workers: int = 0
    encoding: str = "utf-8"

    def validate(self) -> None:
        """Validate dataset configuration constraints."""
        if not self.raw_data_dir:
            raise ValueError("data.raw_data_dir must be a non-empty path.")
        if not self.processed_data_dir:
            raise ValueError("data.processed_data_dir must be a non-empty path.")
        if not (0.0 < self.train_split < 1.0):
            raise ValueError(f"data.train_split must be in (0, 1), got {self.train_split}.")
        if not (0.0 < self.val_split < 1.0):
            raise ValueError(f"data.val_split must be in (0, 1), got {self.val_split}.")
        if self.train_split + self.val_split > 1.0 + 1e-9:
            raise ValueError(
                "data.train_split + data.val_split must not exceed 1.0 "
                f"(got {self.train_split + self.val_split})."
            )
        if self.num_workers < 0:
            raise ValueError(f"data.num_workers must be >= 0, got {self.num_workers}.")


@dataclass
class TokenizerConfig:
    """Configuration for the custom from-scratch tokenizer."""

    tokenizer_type: str = "bpe"
    vocab_size: int = 4096
    min_frequency: int = 2
    special_tokens: List[str] = field(
        default_factory=lambda: ["<|pad|>", "<|unk|>", "<|bos|>", "<|eos|>"]
    )
    save_dir: str = "data/processed/tokenizer"

    def validate(self) -> None:
        """Validate tokenizer hyperparameters."""
        if self.tokenizer_type not in VALID_TOKENIZER_TYPES:
            raise ValueError(
                f"tokenizer.tokenizer_type must be one of {VALID_TOKENIZER_TYPES}, "
                f"got '{self.tokenizer_type}'."
            )
        if self.vocab_size <= 0:
            raise ValueError(f"tokenizer.vocab_size must be > 0, got {self.vocab_size}.")
        if self.tokenizer_type == "bpe" and self.vocab_size < 256 + len(self.special_tokens):
            raise ValueError(
                "tokenizer.vocab_size for byte-level BPE must be at least "
                f"256 + len(special_tokens) ({256 + len(self.special_tokens)}), "
                f"got {self.vocab_size}."
            )
        if self.min_frequency < 1:
            raise ValueError(
                f"tokenizer.min_frequency must be >= 1, got {self.min_frequency}."
            )
        if len(set(self.special_tokens)) != len(self.special_tokens):
            raise ValueError("tokenizer.special_tokens must not contain duplicates.")


@dataclass
class ModelConfig:
    """Hyperparameters for the decoder-only GPT transformer architecture."""

    vocab_size: int = 4096
    context_length: int = 256
    d_model: int = 256
    n_heads: int = 4
    n_layers: int = 4
    d_ff: int = 1024
    dropout: float = 0.1
    bias: bool = False
    positional_encoding: str = "learned"
    tie_weights: bool = True
    init_std: float = 0.02

    def validate(self) -> None:
        """Validate transformer architectural invariants."""
        if self.vocab_size <= 0:
            raise ValueError(f"model.vocab_size must be > 0, got {self.vocab_size}.")
        if self.context_length <= 0:
            raise ValueError(
                f"model.context_length must be > 0, got {self.context_length}."
            )
        if self.d_model <= 0:
            raise ValueError(f"model.d_model must be > 0, got {self.d_model}.")
        if self.n_heads <= 0:
            raise ValueError(f"model.n_heads must be > 0, got {self.n_heads}.")
        if self.d_model % self.n_heads != 0:
            raise ValueError(
                f"model.d_model ({self.d_model}) must be divisible by "
                f"model.n_heads ({self.n_heads})."
            )
        if self.n_layers <= 0:
            raise ValueError(f"model.n_layers must be > 0, got {self.n_layers}.")
        if self.d_ff <= 0:
            raise ValueError(f"model.d_ff must be > 0, got {self.d_ff}.")
        if not (0.0 <= self.dropout < 1.0):
            raise ValueError(f"model.dropout must be in [0.0, 1.0), got {self.dropout}.")
        if self.positional_encoding not in VALID_POSITIONAL_ENCODINGS:
            raise ValueError(
                f"model.positional_encoding must be one of {VALID_POSITIONAL_ENCODINGS}, "
                f"got '{self.positional_encoding}'."
            )
        if self.init_std <= 0.0:
            raise ValueError(f"model.init_std must be > 0.0, got {self.init_std}.")

    @property
    def head_dim(self) -> int:
        """Return dimensionality per attention head."""
        return self.d_model // self.n_heads

    def estimate_parameter_count(self) -> int:
        """Estimate total trainable parameters for this GPT configuration.

        Assumes Pre-LN decoder blocks with LayerNorm (weight + bias),
        combined QKV + output projections, a 2-layer MLP, and optional weight tying.
        """
        token_emb = self.vocab_size * self.d_model
        pos_emb = (
            self.context_length * self.d_model
            if self.positional_encoding == "learned"
            else 0
        )

        # Attention: W_qkv (d_model -> 3 * d_model) + W_o (d_model -> d_model)
        attn_weights = 4 * self.d_model * self.d_model
        attn_biases = (4 * self.d_model) if self.bias else 0

        # Feed-forward: W_1 (d_model -> d_ff) + W_2 (d_ff -> d_model)
        ffn_weights = 2 * self.d_model * self.d_ff
        ffn_biases = (self.d_ff + self.d_model) if self.bias else 0

        # Two LayerNorms per block (scale + shift each)
        ln_per_block = 4 * self.d_model
        block_params = attn_weights + attn_biases + ffn_weights + ffn_biases + ln_per_block

        final_ln = 2 * self.d_model
        lm_head = 0 if self.tie_weights else (self.vocab_size * self.d_model)

        return token_emb + pos_emb + (self.n_layers * block_params) + final_ln + lm_head


@dataclass
class TrainingConfig:
    """Optimizer, schedule, checkpointing, and training loop hyperparameters."""

    batch_size: int = 16
    gradient_accumulation_steps: int = 2
    max_steps: int = 5000
    learning_rate: float = 3e-4
    min_learning_rate: float = 3e-5
    weight_decay: float = 0.1
    beta1: float = 0.9
    beta2: float = 0.95
    grad_clip: float = 1.0
    warmup_steps: int = 200
    eval_interval: int = 250
    eval_steps: int = 20
    log_interval: int = 25
    checkpoint_interval: int = 500
    checkpoint_dir: str = "checkpoints"
    dtype: str = "float32"

    def validate(self) -> None:
        """Validate training hyperparameters."""
        if self.batch_size <= 0:
            raise ValueError(f"training.batch_size must be > 0, got {self.batch_size}.")
        if self.gradient_accumulation_steps <= 0:
            raise ValueError(
                "training.gradient_accumulation_steps must be > 0, "
                f"got {self.gradient_accumulation_steps}."
            )
        if self.max_steps <= 0:
            raise ValueError(f"training.max_steps must be > 0, got {self.max_steps}.")
        if self.learning_rate <= 0.0:
            raise ValueError(
                f"training.learning_rate must be > 0.0, got {self.learning_rate}."
            )
        if not (0.0 <= self.min_learning_rate <= self.learning_rate):
            raise ValueError(
                "training.min_learning_rate must be in [0, learning_rate], "
                f"got {self.min_learning_rate}."
            )
        if self.weight_decay < 0.0:
            raise ValueError(
                f"training.weight_decay must be >= 0.0, got {self.weight_decay}."
            )
        if not (0.0 < self.beta1 < 1.0) or not (0.0 < self.beta2 < 1.0):
            raise ValueError("training.beta1 and training.beta2 must be in (0, 1).")
        if self.grad_clip < 0.0:
            raise ValueError(f"training.grad_clip must be >= 0.0, got {self.grad_clip}.")
        if self.warmup_steps < 0:
            raise ValueError(
                f"training.warmup_steps must be >= 0, got {self.warmup_steps}."
            )
        if self.eval_interval <= 0 or self.eval_steps <= 0 or self.log_interval <= 0:
            raise ValueError("eval_interval, eval_steps, and log_interval must be > 0.")
        if self.checkpoint_interval <= 0:
            raise ValueError(
                f"training.checkpoint_interval must be > 0, got {self.checkpoint_interval}."
            )
        if self.dtype not in VALID_DTYPES:
            raise ValueError(
                f"training.dtype must be one of {VALID_DTYPES}, got '{self.dtype}'."
            )


@dataclass
class GenerationConfig:
    """Autoregressive decoding parameters."""

    max_new_tokens: int = 128
    temperature: float = 0.8
    top_k: int = 40
    top_p: float = 0.95
    do_sample: bool = True

    def validate(self) -> None:
        """Validate text generation parameters."""
        if self.max_new_tokens <= 0:
            raise ValueError(
                f"generation.max_new_tokens must be > 0, got {self.max_new_tokens}."
            )
        if self.temperature < 0.0:
            raise ValueError(
                f"generation.temperature must be >= 0.0, got {self.temperature}."
            )
        if self.top_k < 0:
            raise ValueError(f"generation.top_k must be >= 0, got {self.top_k}.")
        if not (0.0 < self.top_p <= 1.0):
            raise ValueError(f"generation.top_p must be in (0.0, 1.0], got {self.top_p}.")


@dataclass
class LoggingConfig:
    """Logging configuration for console and file outputs."""

    level: str = "INFO"
    log_dir: str = "logs"
    log_to_file: bool = True
    experiment_name: str = "friday_gpt"

    def validate(self) -> None:
        """Validate logging settings."""
        if self.level.upper() not in VALID_LOG_LEVELS:
            raise ValueError(
                f"logging.level must be one of {VALID_LOG_LEVELS}, got '{self.level}'."
            )
        if not self.experiment_name:
            raise ValueError("logging.experiment_name must be non-empty.")


@dataclass
class ExperimentConfig:
    """Root experiment configuration combining all subsystems."""

    seed: int = 42
    device: str = "auto"
    data: DataConfig = field(default_factory=DataConfig)
    tokenizer: TokenizerConfig = field(default_factory=TokenizerConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    training: TrainingConfig = field(default_factory=TrainingConfig)
    generation: GenerationConfig = field(default_factory=GenerationConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)

    def validate(self) -> None:
        """Validate every sub-configuration and cross-module invariants."""
        if self.seed < 0:
            raise ValueError(f"seed must be >= 0, got {self.seed}.")
        if self.device not in VALID_DEVICES:
            raise ValueError(
                f"device must be one of {VALID_DEVICES}, got '{self.device}'."
            )

        self.data.validate()
        self.tokenizer.validate()
        self.model.validate()
        self.training.validate()
        self.generation.validate()
        self.logging.validate()

        if self.tokenizer.vocab_size != self.model.vocab_size:
            raise ValueError(
                f"tokenizer.vocab_size ({self.tokenizer.vocab_size}) must match "
                f"model.vocab_size ({self.model.vocab_size})."
            )

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the configuration hierarchy to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> ExperimentConfig:
        """Construct and validate an ExperimentConfig from a dictionary."""
        cfg = cls(
            seed=raw.get("seed", 42),
            device=raw.get("device", "auto"),
            data=DataConfig(**raw.get("data", {})),
            tokenizer=TokenizerConfig(**raw.get("tokenizer", {})),
            model=ModelConfig(**raw.get("model", {})),
            training=TrainingConfig(**raw.get("training", {})),
            generation=GenerationConfig(**raw.get("generation", {})),
            logging=LoggingConfig(**raw.get("logging", {})),
        )
        cfg.validate()
        return cfg


def load_config(path: Union[str, Path]) -> ExperimentConfig:
    """Load, parse, and validate an ExperimentConfig from a JSON file."""
    config_path = Path(path)
    if not config_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError(f"Configuration root must be a JSON object in {config_path}.")
    return ExperimentConfig.from_dict(raw)


def save_config(config: ExperimentConfig, path: Union[str, Path]) -> Path:
    """Validate and write an ExperimentConfig to a JSON file."""
    config.validate()
    config_path = Path(path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as f:
        json.dump(config.to_dict(), f, indent=2)
        f.write("\n")
    return config_path
