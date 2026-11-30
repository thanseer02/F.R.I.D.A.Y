# F.R.I.D.A.Y — From-Scratch GPT Language Model

A modular, decoder-only GPT-style Large Language Model built **100% from scratch** in Python and PyTorch—with zero pretrained weights, zero external LLM APIs, and zero inference engine wrappers.

> **Current Status:** **Phase 1 Complete** (Environment Inspection, Project Structure, Dependencies, Config Management, Logging, Reproducibility, and Architectural Documentation).

---

## Target Hardware Profile

This project is sized specifically for local experimental training on:
- **OS:** macOS (`arm64`)
- **Chip:** Apple M2 (8 cores)
- **Memory:** 8 GiB unified RAM
- **Default Model Budget:** ~4.26M parameters (`d_model=256`, `n_layers=4`, `n_heads=4`, `context_length=256`, `vocab_size=4096`), requiring **< 500 MiB** peak FP32 memory during training.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full architectural diagrams, tensor shapes, memory budgets, and known limitations.

---

## Setup Commands

### 1. Create and Activate Virtual Environment
*(Skip `python3 -m venv venv` if your `venv/` already exists.)*

```bash
python3 -m venv venv
source venv/bin/activate
```

### 2. Upgrade `pip` and Install Dependencies
```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

For editable package installation (plus optional `pytest` and `ruff`):
```bash
pip install -e ".[dev]"
```

### 3. Verify Environment & Phase 1 Setup
Run the Phase 1 environment and configuration diagnostic:
```bash
PYTHONPATH=src venv/bin/python scripts/inspect_env.py --config configs/default.json
```

Run the existing PyTorch matmul smoke test:
```bash
venv/bin/python check.py
```

### 4. Run Unit Tests
Using Python's built-in `unittest` (no extra packages required):
```bash
PYTHONPATH=src venv/bin/python -m unittest discover -s tests -v
```

Or with `pytest` (if dev extras are installed):
```bash
pytest
```

---

## Project Structure

```text
my-llm/
├── configs/
│   ├── default.json              # M2-Small (~4.26M params) configuration
│   └── tiny_debug.json           # Ultra-small (~0.12M params) smoke-test config
├── data/
│   ├── raw/                      # Place local training text files here
│   └── processed/                # Tokenizers and tokenized datasets
├── docs/
│   └── ARCHITECTURE.md           # Full system architecture & design spec
├── scripts/
│   └── inspect_env.py            # Hardware, device, and config diagnostic CLI
├── src/friday_llm/
│   ├── config/                   # Typed dataclass configs + JSON serialization
│   ├── utils/                    # Logging, seeding, hardware & device helpers
│   ├── data/                     # [Phase 2] Dataset & preprocessing
│   ├── tokenizer/                # [Phase 2] Custom Char & BPE tokenizers
│   ├── model/                    # [Phases 3–5] Embeddings, Attention, Transformer, GPT
│   ├── training/                 # [Phase 6] Loss, AdamW, Checkpoints, Trainer
│   ├── evaluation/               # [Phase 7] Validation loss & perplexity
│   └── inference/                # [Phase 7] Autoregressive text generation
├── tests/                        # Unit tests
├── pyproject.toml                # Package metadata & dependencies
└── requirements.txt              # Runtime dependencies
```

---

## Implementation Phases

- [x] **Phase 1:** Environment inspection, project structure, dependencies, config management, logging, reproducibility, documentation, Phase 1 tests
- [ ] **Phase 2:** Dataset preprocessing & custom tokenizer (Char + Byte-Level BPE)
- [ ] **Phase 3:** Token embeddings & positional encoding
- [ ] **Phase 4:** Causal self-attention & multi-head attention
- [ ] **Phase 5:** Feed-forward network, Transformer block, full GPT & random init
- [ ] **Phase 6:** Loss, AdamW optimizer, cosine LR schedule, checkpoints, training loop
- [ ] **Phase 7:** Evaluation (perplexity) & text generation (greedy, top-k, top-p)
- [ ] **Phase 8:** End-to-end training & local inference verification
