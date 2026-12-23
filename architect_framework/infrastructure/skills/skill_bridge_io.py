"""Shared helpers of the skill bridge modules (atomic file write, logger)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from typing import TYPE_CHECKING

from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")


AAF_DIRNAME = ".aaf"
_LOG = logging.getLogger(__name__)


def _atomic_write(target_path: Path | str, content: str | bytes, sync: bool = True) -> Path:
    """Stdlib-only atomic replace (temp file in same dir + os.replace).

    ponytail: duplicated 15-line kernel primitive so infrastructure never imports
    `application` (ARC-006); upgrade path is an infrastructure-owned persistence port.
    """
    import tempfile

    target = Path(target_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    is_bytes = isinstance(content, bytes)
    tmp = tempfile.NamedTemporaryFile(
        mode="wb" if is_bytes else "w",
        dir=target.parent,
        prefix=f".tmp_{target.name}_",
        delete=False,
        encoding=None if is_bytes else "utf-8",
    )
    tmp_path = Path(tmp.name)
    try:
        tmp.write(content)
        tmp.flush()
        if sync:
            os.fsync(tmp.fileno())
        tmp.close()
        os.replace(tmp_path, target)
        return target
    except Exception:
        # justified: cleanup boundary - the temp file must be removed for every fault, and the original exception is re-raised unchanged
        if tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
