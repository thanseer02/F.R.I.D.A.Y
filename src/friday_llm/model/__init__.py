"""Decoder-only GPT neural network components (Phases 3–5).

Planned modules:
- ``embeddings.py``: Token embedding layer (Phase 3).
- ``positional_encoding.py``: Learned and sinusoidal positional encodings (Phase 3).
- ``attention.py``: Causal self-attention and multi-head attention (Phase 4).
- ``feed_forward.py``: Position-wise GELU feed-forward network (Phase 5).
- ``transformer_block.py``: Pre-LN decoder Transformer block with residuals (Phase 5).
- ``gpt.py``: Complete GPT language model with random initialization (Phase 5).
"""

from __future__ import annotations

__all__: list[str] = []
