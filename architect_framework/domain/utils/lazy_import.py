"""Lazy import of heavy third-party modules (program task M0-06).

``jsonschema`` costs more than a second to import because of its optional format
checkers. Hook and CLI processes that never validate a schema should not pay for it.
"""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType

# Optional format-checker backends that cost ~0.9 s to import (they build 38 lark grammars) and are only reachable
# through ``jsonschema.FormatChecker``, which this code base never passes: format keywords are annotations here.
_UNUSED_OPTIONAL_BACKENDS = {"jsonschema": ("rfc3987_syntax",)}


def lazy_module(name: str) -> ModuleType:
    """Return module ``name`` whose body runs on first attribute access.

    Raises ``ImportError`` at call time when the module cannot be found, so a missing
    dependency is still reported where it is declared.
    """
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    for backend in _UNUSED_OPTIONAL_BACKENDS.get(name, ()):
        sys.modules.setdefault(backend, None)  # type: ignore[arg-type]  # None makes the optional import fail fast
    spec = importlib.util.find_spec(name)
    if spec is None or spec.loader is None:
        raise ImportError(f"No module named {name!r}", name=name)
    spec.loader = importlib.util.LazyLoader(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


__all__ = ["lazy_module"]
