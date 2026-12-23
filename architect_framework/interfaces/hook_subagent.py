"""Subagent marker resolution and POL-LEADER-NO-JOB enforcement for host hooks (SPEC_05 S05.7, SPEC_23 S23.3 #4)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from architect_framework.interfaces import hook_protocol as _hp

VALID_MARKER_KINDS: frozenset[str] = frozenset({"env", "hook_field", "plugin_agent_identity", "none"})
ERR_JOB_NOT_FROM_SUBAGENT = "ERR-JOB-NOT-FROM-SUBAGENT"


def marker_spec(harness: str, root: Path | None = None) -> tuple[str, str]:
    """Return ``(kind, name)`` from the harness descriptor's ``subagents.marker`` block."""
    desc = _hp._descriptor(harness, root)
    subagents = desc.get("subagents") if isinstance(desc.get("subagents"), Mapping) else {}
    marker = subagents.get("marker") if isinstance(subagents.get("marker"), Mapping) else {}
    raw_kind = str(marker.get("kind") or "none").strip()
    kind = raw_kind if raw_kind in VALID_MARKER_KINDS else "none"
    raw_name = marker.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else ""
    if kind == "none":
        return "none", ""
    return kind, name


def marker_label(kind: str, name: str) -> str:
    """Canonical short label recorded in ``harness_events`` and correlated into the receipt."""
    if kind == "none":
        return "none"
    return f"{kind}:{name}" if name else kind


def _dotted_get(mapping: Mapping[str, Any], dotted: str) -> Any:
    current: Any = mapping
    for part in dotted.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _is_truthy_marker_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, int):
        return value > 0
    return False


def evaluate_subagent_marker(
    harness: str,
    payload: Mapping[str, Any],
    event: _hp.HookEvent,
    root: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> tuple[bool, str, str, str]:
    """Evaluate the descriptor's subagent marker without reading undeclared env vars (S05.7, S23.3 #4)."""
    kind, name = marker_spec(harness, root)
    label = marker_label(kind, name)
    if kind == "none":
        return False, kind, name, label

    if kind == "plugin_agent_identity":
        # DSH Cordis adapter identity: derived from normalized event, explicit is_subagent bool, or nested marker path.
        # Never reads any undeclared host hook environment variable (SPEC_23 S23.3 #4).
        nested = _dotted_get(payload, name) if name else None
        nested_sub = (isinstance(nested, str) and nested.strip().lower() == "subagent") or (nested is True)
        is_sub = bool(
            event.is_subagent
            or payload.get("is_subagent") is True
            or event.parent_agent_id is not None
            or nested_sub
        )
        return is_sub, kind, name, label

    if kind == "hook_field":
        value = _dotted_get(payload, name) if ("." in name) else payload.get(name) if name else None
        is_sub = _is_truthy_marker_value(value)
        return is_sub, kind, name, label

    if kind == "env":
        env = os.environ if environ is None else environ
        raw = env.get(name, "") if name else ""
        is_sub = bool(isinstance(raw, str) and raw.strip() and raw.strip().lower() not in {"0", "false", "no"})
        return is_sub, kind, name, label

    return False, "none", "", "none"


def enrich_event_with_marker(
    harness: str,
    payload: Mapping[str, Any],
    event: _hp.HookEvent,
    root: Path | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> _hp.HookEvent:
    """Return ``event`` enriched with descriptor-evaluated ``is_subagent`` and journal marker detail."""
    is_sub, kind, name, label = evaluate_subagent_marker(harness, payload, event, root, environ=environ)
    effective_sub = event.is_subagent if kind == "none" else is_sub
    detail = dict(event.detail)
    detail["subagent_marker"] = label
    detail["marker_kind"] = kind
    if name:
        detail["marker_name"] = name
    if _hp._is_job_complete(event.tool_name) and isinstance(event.tool_input, Mapping):
        raw_job = event.tool_input.get("job_id")
        if isinstance(raw_job, str) and raw_job.strip():
            detail["completed_job_id"] = raw_job.strip()
    return replace(event, is_subagent=effective_sub, detail=detail)


def should_record_marker(event: _hp.HookEvent, root: Path | None = None) -> bool:
    """S05.7 #5: record the subagent marker on every write-class call and ``architect_job_complete`` where a marker exists."""
    if event.event != "tool_pre":
        return False
    kind, _ = marker_spec(event.harness, root)
    return kind != "none" and _hp.is_write_class(event, root)


def enforce_leader_no_job(event: _hp.HookEvent, decision: _hp.Decision, root: Path | None = None) -> _hp.Decision:
    """Ensure ``POL-LEADER-NO-JOB`` denies non-worker ``architect_job_complete`` with ``ERR-JOB-NOT-FROM-SUBAGENT`` (S05.7 #5)."""
    if event.event != "tool_pre" or not _hp._is_job_complete(event.tool_name):
        return decision
    if decision.decision == "deny" and decision.policy_id == "POL-LEADER-NO-JOB":
        reason = decision.reason or "the leader session cannot complete a job: a helper agent does the job and hands it in"
        if ERR_JOB_NOT_FROM_SUBAGENT not in reason:
            reason = f"{ERR_JOB_NOT_FROM_SUBAGENT}: {reason}"
        return _hp.Decision("deny", "POL-LEADER-NO-JOB", reason, decision.recovery, None, decision.decision_id)
    kind, _ = marker_spec(event.harness, root)
    if decision.decision == "allow" and kind != "none" and not event.is_subagent:
        return _hp._deny(
            "POL-LEADER-NO-JOB",
            f"{ERR_JOB_NOT_FROM_SUBAGENT}: the leader session cannot complete a job: a helper agent does the job and hands it in",
            "Dispatch the job to a helper agent; it calls architect_job_complete itself.",
        )
    return decision


__all__ = [
    "ERR_JOB_NOT_FROM_SUBAGENT",
    "VALID_MARKER_KINDS",
    "enrich_event_with_marker",
    "enforce_leader_no_job",
    "evaluate_subagent_marker",
    "marker_label",
    "marker_spec",
    "should_record_marker",
]
