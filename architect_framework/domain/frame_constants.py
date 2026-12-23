"""Canonical domain-pure frame constants shared across domain, application, and infrastructure."""

from __future__ import annotations

NON_PROSE_SLOT_KINDS: frozenset[str] = frozenset({"structural", "graph", "folder", "test"})
UNIVERSAL_INPUTS: tuple[str, ...] = ("workspace", "output_root", "source_paths", "active_phase", "scope")
LEVELS: tuple[str, ...] = ("seed", "minimal", "standard", "maximal", "portfolio")

__all__ = [
    "LEVELS",
    "NON_PROSE_SLOT_KINDS",
    "UNIVERSAL_INPUTS",
]
