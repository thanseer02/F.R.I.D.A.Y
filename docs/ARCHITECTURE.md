# F.R.I.D.A.Y — System Architecture & Engineering Specification

This document defines the complete architecture, data flow, module boundaries, hardware sizing, and incremental implementation plan for **F.R.I.D.A.Y**, a decoder-only GPT-style Large Language Model built from scratch in Python and PyTorch.

---

## 1. Design Principles & Strict Constraints

1. **100% From-Scratch Implementation**:
   - No pretrained weights, pretrained tokenizers, hosted inference APIs, Ollama, `transformers`, `vllm`, or `llama.cpp`.
   - Core neural layers (`nn.Linear`, `nn.Embedding`, `nn.LayerNorm`, `nn.Dropout`), custom attention, feed-forward blocks, custom tokenizer, training loop, optimizer grouping, and decoding strategies are written directly in Python + PyTorch.
2. **Random Weight Initialization**:
   - All trainable weights start randomly initialized (`N(0, init_std)` with GPT-2 style `init_std / sqrt(2 * n_layers)` scaling on residual output projections).
3. **Hardware-First Sizing**:
   - Sized to train experimentally on an **Apple M2 with 8 GB unified memory** without swapping or out-of-memory failures.
4. **Separation of Concerns & Reproducibility**:
   - Strict separation between configuration, data/tokenization, model architecture, training, evaluation, and inference.
   - Explicit PRNG seeding across Python, NumPy, and PyTorch (`CPU` / `MPS` / `CUDA`).

---

## 2. End-to-End Data Flow

```mermaid
flowchart TD
    A["Raw Text Corpus (data/raw/*.txt)"] --> B["Preprocessing (Clean, Normalize, Train/Val Split)"]
    B --> C["Custom Tokenizer (Char or Byte-Level BPE)"]
    C --> D["Token ID Streams (train.bin / val.bin)"]
    D --> E["PyTorch Dataset (Sliding Context Windows X, Y)"]
    E --> F["Token Embeddings + Positional Encoding"]
    F --> G["N x Pre-LN Transformer Decoder Blocks (Causal MHA + GELU FFN)"]
    G --> H["Final LayerNorm + LM Head (Tied Weights)"]
    H --> I["Logits (B, T, V)"]
    I --> J["Cross-Entropy Loss (Next-Token Prediction)"]
    J --> K["AdamW + Cosine LR Schedule + Grad Clipping"]
    K --> L["Checkpoints (Model, Optimizer, RNG, Config)"]
    L --> M["Inference Engine & Autoregressive Generator (Greedy / Top-k / Top-p)"]
    I --> N["Evaluator (Validation Loss, Perplexity)"]
```

### Tensor Shape Flow (Default M2-Small Config)
Given batch size `B = 16`, context length `T = 256`, model dimension `D = 256`, heads `H = 4` (`head_dim = 64`), and vocabulary size `V = 4096`:
1. Input token IDs `x`: `(B, T)` = `(16, 256)` (`torch.int64`)
2. Target token IDs `y`: `(B, T)` = `(16, 256)` (shifted left by 1 token)
3. Token + Positional Embeddings: `(16, 256, 256)`
4. Each Decoder Block:
   - `LayerNorm` -> Causal Multi-Head Attention (`(16, 4, 256, 64)` per Q/K/V) -> Residual add -> `(16, 256, 256)`
   - `LayerNorm` -> Feed-Forward (`256 -> 1024 -> 256` with GELU) -> Residual add -> `(16, 256, 256)`
5. Final `LayerNorm` + Linear LM Head: `(16, 256, 4096)` logits
6. Cross-Entropy Loss over flattened `(4096, 4096)` vs `(4096,)` targets -> scalar loss.

---

## 3. Complete Modular Architecture

```text
my-llm/
├── configs/
│   ├── default.json              # M2-Small (~4.26M params) experimental config
│   └── tiny_debug.json           # Tiny (~0.12M params) fast smoke-test config
├── data/
│   ├── raw/                      # User-provided raw training text (not auto-downloaded)
│   └── processed/                # Split text, trained tokenizer, encoded token binaries
├── docs/
│   └── ARCHITECTURE.md           # This architectural specification
├── scripts/
│   └── inspect_env.py            # Phase 1 hardware & config diagnostic CLI
├── src/friday_llm/
│   ├── config/settings.py        # [Phase 1] Typed dataclasses, validation, JSON I/O
│   ├── utils/
│   │   ├── logging.py            # [Phase 1] Console + file logging setup
│   │   ├── reproducibility.py    # [Phase 1] Deterministic PRNG seeding
│   │   └── device.py             # [Phase 1] Hardware inspection & device resolution
│   ├── data/                     # [Phase 2] Preprocessing & PyTorch Dataset
│   ├── tokenizer/                # [Phase 2] Custom Char & Byte-Level BPE tokenizers
│   ├── model/                    # [Phases 3-5] Embeddings, PosEnc, MHA, FFN, Block, GPT
│   ├── training/                 # [Phase 6] Loss, AdamW+Cosine LR, Checkpoints, Trainer
│   ├── evaluation/               # [Phase 7] Validation loss & perplexity evaluator
│   └── inference/                # [Phase 7] Autoregressive generator & sampling
└── tests/                        # Unit & integration tests per phase
```

### Module Responsibilities

| Subsystem | Planned Modules | Responsibility | Phase |
| :--- | :--- | :--- | :--- |
| **Configuration** | `config/settings.py` | Validated dataclasses (`ModelConfig`, `TrainingConfig`, `DataConfig`, etc.), parameter estimation, JSON load/save | Phase 1 (Done) |
| **Utilities** | `utils/logging.py`, `reproducibility.py`, `device.py` | Structured logging, multi-backend seeding, CPU/MPS/CUDA detection | Phase 1 (Done) |
| **Preprocessing & Data** | `data/preprocessing.py`, `data/dataset.py` | UTF-8 text cleaning, deterministic train/val split, sliding-window sequence dataset | Phase 2 |
| **Tokenizer** | `tokenizer/base.py`, `char_tokenizer.py`, `bpe_tokenizer.py` | Custom vocabulary training, encode/decode, special tokens, JSON persistence | Phase 2 |
| **Embeddings & PosEnc** | `model/embeddings.py`, `model/positional_encoding.py` | Token lookup table, learned & sinusoidal positional encodings, embedding dropout | Phase 3 |
| **Attention** | `model/attention.py` | Scaled dot-product causal self-attention with lower-triangular mask & multi-head projection | Phase 4 |
| **Feed-Forward & GPT** | `model/feed_forward.py`, `model/transformer_block.py`, `model/gpt.py` | GELU MLP, Pre-LN residual block, weight-tied LM head, random initialization | Phase 5 |
| **Training Pipeline** | `training/loss.py`, `optimizer.py`, `checkpoint.py`, `trainer.py` | Cross-entropy loss, decoupled weight-decay AdamW, warmup+cosine schedule, grad clipping, checkpointing | Phase 6 |
| **Evaluation & Inference** | `evaluation/evaluator.py`, `inference/engine.py`, `inference/generator.py` | Perplexity evaluation, KV-aware/context-cropped autoregressive generation (greedy, temp, top-k, top-p) | Phase 7 |
| **Local CLI / End-to-End** | `scripts/train.py`, `scripts/generate.py` | End-to-end local training, evaluation, and interactive prompt generation | Phase 8 |

---

## 4. Dependencies

- **Runtime**:
  - `Python >= 3.9` (verified on local `Python 3.9.6`, `arm64`)
  - `torch >= 2.8.0, < 3.0.0` (verified `torch 2.8.0`)
  - `numpy >= 2.0.0, < 3.0.0` (verified `numpy 2.0.2`)
  - Python standard library (`json`, `dataclasses`, `logging`, `pathlib`, `unittest`, `random`, `math`)
- **Development (Optional)**:
  - `pytest >= 7.0`
  - `ruff >= 0.4`

No Hugging Face `transformers`, `tokenizers`, `datasets`, `accelerate`, or external LLM runtimes are used anywhere in the dependency chain.

---

## 5. Hardware Analysis & Memory Budget

### Measured Local Environment
- **OS**: macOS 27.2.1 (`arm64`)
- **Processor**: Apple M2 (8 CPU cores)
- **Memory**: 8.0 GiB unified memory (shared between CPU and GPU/MPS)
- **Storage**: ~136 GiB free disk space
- **PyTorch Backend**: `torch 2.8.0` compiled with MPS (`mps_built: True`). Note: in restricted subprocess environments `mps_available` may report `False` and fall back to `cpu`; in an interactive local macOS shell, `resolve_device("auto")` selects `mps` when available.

### Memory Sizing for `configs/default.json` (M2-Small)
- `vocab_size = 4096`, `context_length = 256`, `d_model = 256`, `n_heads = 4`, `n_layers = 4`, `d_ff = 1024`, `tie_weights = True`
- **Estimated Parameters**: `4,264,448` (~4.26M parameters)
- **Static FP32 Training State (~16 bytes/param)**:
  - Weights: ~16.3 MiB
  - Gradients: ~16.3 MiB
  - AdamW first & second moments (`m`, `v`): ~32.5 MiB
  - Total static state: **~65.1 MiB**
- **Activations (`batch_size = 16`, `context_length = 256`)**: ~150–300 MiB depending on PyTorch MPS allocator overhead.
- **Total Peak Footprint**: **< 500 MiB**, leaving ample headroom within 8 GiB unified RAM alongside macOS and an editor.

---

## 6. Known Limitations

1. **8 GiB Unified Memory Ceiling**: Models beyond ~30–50M parameters or long contexts (`>= 1024`) with large batch sizes will trigger macOS memory compression/swap and severe slowdowns. Keep micro-batches small and use `gradient_accumulation_steps`.
2. **Pre-training Data Scale**: Training a genuinely fluent general-purpose chatbot requires tens of billions of tokens and cluster-scale compute. On a single M2 laptop, this architecture is designed for **educational mastery, small-corpus specialization (e.g., code snippets, literature, domain text), and verifiable language modeling experiments**.
3. **MPS Kernel Coverage**: Certain PyTorch ops or `bfloat16` behaviors on older macOS/PyTorch combinations can behave differently on MPS vs. CPU/CUDA; default configs therefore use `float32` for numerical stability.
4. **No KV-Cache Initially**: Phases 5–7 prioritize clean, mathematically transparent attention before adding optional KV-caching optimizations.

---

## 7. Incremental Phase Roadmap

- **Phase 1 (Current)**: Environment & hardware inspection, folder structure, dependencies, configuration & validation, logging, reproducibility, architecture docs, and Phase 1 tests.
- **Phase 2**: Custom text preprocessing pipeline, character & byte-level BPE tokenizers from scratch, and PyTorch `Dataset`.
- **Phase 3**: Token embeddings and learned/sinusoidal positional encodings.
- **Phase 4**: Scaled dot-product causal self-attention and multi-head attention.
- **Phase 5**: GELU feed-forward layer, Pre-LN Transformer decoder block, full GPT model, and random initialization.
- **Phase 6**: Cross-entropy loss, AdamW parameter groups, cosine LR schedule, gradient clipping, checkpoint manager, and trainer.
- **Phase 7**: Evaluation (loss & perplexity) and autoregressive decoding (`greedy`, `temperature`, `top-k`, `top-p`).
- **Phase 8**: End-to-end training & local generation CLI on an approved small dataset.
