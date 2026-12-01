"""Friday: lightweight, event-driven local AI assistant."""

from __future__ import annotations

import sys
import types


def _ensure_eager_imports_for_qt() -> None:
    """Prevent Python 3.15+ PEP 810 lazy_import objects breaking under shiboken6 import hooks."""
    set_filter = getattr(sys, "set_lazy_imports_filter", None)
    if callable(set_filter):
        set_filter(lambda *_args: False)
    lazy_type = getattr(types, "LazyImportType", None)
    if lazy_type is not None:
        for mod in list(sys.modules.values()):
            mod_dict = getattr(mod, "__dict__", None)
            if not isinstance(mod_dict, dict):
                continue
            for key, val in list(mod_dict.items()):
                if type(val) is lazy_type:
                    try:
                        mod_dict[key] = val.resolve()
                    except Exception:
                        pass


_ensure_eager_imports_for_qt()

__version__ = "0.1.0"
__all__ = ["__version__"]
