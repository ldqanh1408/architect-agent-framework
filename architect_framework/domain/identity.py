"""Neutral workspace identity and canonical JSON helpers (P05-12, SPEC_07 S07.5/S07.6)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


def canonical_json(value: Mapping[str, Any]) -> str:
    """Serialize a mapping deterministically for hashing and HMAC/signature verification."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def workspace_id_for(workspace_root: str | Path) -> str:
    """Return the stable workspace identifier derived from its resolved root path."""
    resolved = Path(workspace_root).resolve()
    return "ws-" + hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:16]


__all__ = ["canonical_json", "workspace_id_for"]
