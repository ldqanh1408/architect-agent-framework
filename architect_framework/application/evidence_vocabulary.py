"""Infer AAF's Stage 1 runtime evidence vocabulary from skill-assembled document tree & page classes.

AAF owns its own evidence vocabulary (Stage 1 emitted tokens plus deterministic derived run-mode
signals), completely independent of marketplace SRS matcher files and with zero static YAML list.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from architect_framework.application import ports as app_ports
from architect_framework.domain.conditions import extract_evidence_kinds

if TYPE_CHECKING:
    DECLARED_EVIDENCE: frozenset[str]
    DERIVED_EVIDENCE_KINDS: frozenset[str]
    EMITTED_EVIDENCE_KINDS: frozenset[str]
    EVIDENCE_KINDS: frozenset[str]

# Run-mode signals synthesized by the Stage 2 solver rather than emitted by Stage 1 parsers.
DERIVED_RUN_SIGNALS: frozenset[str] = frozenset({"audit_mode", "change_request", "domain_fact"})


def derive_evidence_vocabulary(
    tree: Mapping[str, Any],
    page_classes: Mapping[str, Any],
) -> tuple[frozenset[str], frozenset[str]]:
    """Infer ``(emitted, derived)`` evidence token sets from ``tree`` and ``page_classes``."""
    exprs: list[str] = []
    for band in tree.get("bands") or ():
        if not isinstance(band, Mapping):
            continue
        for slot in band.get("slots") or ():
            if isinstance(slot, Mapping) and slot.get("when") is not None:
                exprs.append(str(slot["when"]))
    for slot in tree.get("module_slots") or ():
        if isinstance(slot, Mapping) and slot.get("when") is not None:
            exprs.append(str(slot["when"]))
    for cdata in (page_classes.get("page_classes") or {}).values():
        if not isinstance(cdata, Mapping):
            continue
        for fdata in (cdata.get("forms") or {}).values():
            if isinstance(fdata, Mapping) and fdata.get("when") is not None:
                exprs.append(str(fdata["when"]))

    tokens = extract_evidence_kinds(exprs)
    derived = frozenset(tokens & DERIVED_RUN_SIGNALS)
    emitted = frozenset(tokens - DERIVED_RUN_SIGNALS)
    return emitted, derived


def load_evidence_vocabulary(contract_repo: Any | None = None) -> tuple[frozenset[str], frozenset[str]]:
    """Return ``(emitted, derived)`` evidence token sets inferred from skill contracts + page classes."""
    repo = contract_repo or app_ports.get_contract_repo()
    tree = repo.load("document-tree")
    page_classes = repo.load("page-classes")
    return derive_evidence_vocabulary(tree, page_classes)


def emitted_evidence_kinds(contract_repo: Any | None = None) -> frozenset[str]:
    emitted, _ = load_evidence_vocabulary(contract_repo)
    return emitted


def derived_evidence_kinds(contract_repo: Any | None = None) -> frozenset[str]:
    _, derived = load_evidence_vocabulary(contract_repo)
    return derived


def evidence_kinds(contract_repo: Any | None = None) -> frozenset[str]:
    emitted, derived = load_evidence_vocabulary(contract_repo)
    return emitted | derived


def __getattr__(name: str) -> frozenset[str]:
    if name == "EMITTED_EVIDENCE_KINDS":
        return emitted_evidence_kinds()
    if name == "DERIVED_EVIDENCE_KINDS":
        return derived_evidence_kinds()
    if name in ("EVIDENCE_KINDS", "DECLARED_EVIDENCE"):
        return evidence_kinds()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DECLARED_EVIDENCE",
    "DERIVED_EVIDENCE_KINDS",
    "DERIVED_RUN_SIGNALS",
    "EMITTED_EVIDENCE_KINDS",
    "EVIDENCE_KINDS",
    "derive_evidence_vocabulary",
    "derived_evidence_kinds",
    "emitted_evidence_kinds",
    "evidence_kinds",
    "load_evidence_vocabulary",
]
