"""Training loop, loss computation, optimizer, and checkpoints (Phase 6).

Planned modules:
- ``loss.py``: Next-token cross-entropy loss with padding mask support.
- ``optimizer.py``: AdamW parameter grouping (decayed vs. non-decayed) and cosine LR schedule.
- ``checkpoint.py``: Versioned checkpoint save/load for model, optimizer, RNG, and config.
- ``trainer.py``: Gradient accumulation, clipping, validation, and training loop.
"""

from __future__ import annotations

__all__: list[str] = []
