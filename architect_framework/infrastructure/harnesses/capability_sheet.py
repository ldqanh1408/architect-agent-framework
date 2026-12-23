"""Capability sheet of the host descriptors (D-09, task M7-04): what a descriptor declares and what is proven.

A descriptor declares a dispatch shape, hook events and an enforcement tier. Only a stored T3 file proves any
of it on a real host. These functions read the descriptors and state both sides; they never raise a label.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from architect_framework.infrastructure.harnesses.registry import HarnessRegistry

NOT_PROVEN_MARKERS = ("no live run", "no stored t3", "no t3")
HOOK_GAP_CHECK = "hook-registered-not-verified"


def _has_t3_file(descriptor: Mapping[str, Any], root: Path) -> bool:
    ref = descriptor.get("evidence_ref")
    return bool(
        descriptor.get("host_verified") is True
        and isinstance(ref, str)
        and ref.startswith("artifacts/test-results/")
        and "T3" in ref
        and (root / ref).is_file()
    )


def _declared_hooks(descriptor: Mapping[str, Any]) -> list[str]:
    events = descriptor.get("hook_events") or {}
    return sorted(name for name, value in events.items() if value not in (None, "none"))


def claim_violations(descriptor: Mapping[str, Any], root: Path) -> list[str]:
    """Claims the descriptor makes without a stored T3 file. Empty for a descriptor that stays honest."""
    if _has_t3_file(descriptor, root):
        return []
    found: list[str] = []
    if descriptor.get("host_verified") is True or descriptor.get("evidence_ref"):
        found.append("T3 evidence is claimed but no stored T3 file backs it")
    gaps = {item.get("check") for item in descriptor.get("truth_table_exceptions") or []}
    hooks = _declared_hooks(descriptor)
    tier = descriptor.get("enforcement_tier")
    if tier == "hard":
        found.append("hook enforcement tier 'hard' is claimed without a stored T3 file")
    if (hooks or tier == "partial") and HOOK_GAP_CHECK not in gaps:
        found.append(f"hook enforcement {hooks or tier} is declared without the {HOOK_GAP_CHECK} exception")
    dispatch = descriptor.get("dispatch_strategy") or {}
    subagents = descriptor.get("subagents") or {}
    mp = subagents["max_parallel"] if "max_parallel" in subagents else dispatch.get("max_parallel", 1)
    declares_parallel = dispatch.get("kind") != "direct" or mp is None or int(mp) > 1
    note = str(dispatch.get("conformance_note", "")).lower()
    if declares_parallel and not any(marker in note for marker in NOT_PROVEN_MARKERS):
        found.append("parallel dispatch is declared and the conformance note does not say that no live run exists")
    return found


def _detection(descriptor: Mapping[str, Any]) -> str:
    parts = [f"env {var}" for var in descriptor.get("detect_env_vars") or []]
    parts += [f"dir {name}" for name in descriptor.get("config_dirs") or []]
    if descriptor.get("default_for_detection") is True:
        parts.append("fallback when nothing else matches")
    return ", ".join(parts) if parts else "explicit --harness only"


def capability_sheet(registry: HarnessRegistry, root: Path) -> list[dict[str, Any]]:
    entries = []
    for harness_id in registry.ids():
        descriptor = registry.get(harness_id)
        dispatch = descriptor.get("dispatch_strategy") or {}
        subagents = descriptor.get("subagents") or {}
        mp = subagents["max_parallel"] if "max_parallel" in subagents else dispatch.get("max_parallel", 1)
        proven = _has_t3_file(descriptor, root)
        entries.append(
            {
                "harness": harness_id,
                "display_name": descriptor.get("display_name", harness_id),
                "label": dispatch.get("conformance", "experimental"),
                "host_verified": bool(descriptor.get("host_verified")),
                "evidence_ref": descriptor.get("evidence_ref"),
                "dispatch_kind": dispatch.get("kind", "unknown"),
                "dispatch_tool": dispatch.get("tool_name"),
                "max_parallel_declared": mp,
                "hooks_declared": _declared_hooks(descriptor),
                "enforcement_tier": descriptor.get("enforcement_tier", "server"),
                "detection": _detection(descriptor),
                "live_status": "T3 stored" if proven else "NOT_RUN: no stored T3 run",
                "claims": claim_violations(descriptor, root),
            }
        )
    return entries


def doctor_rows(registry: HarnessRegistry, root: Path) -> list[dict[str, Any]]:
    """One row per host for `doctor`: its honest label and any claim above the stored proof."""
    return [
        {key: entry[key] for key in ("harness", "label", "host_verified", "live_status", "claims")}
        for entry in capability_sheet(registry, root)
    ]
