"""Pure S02.4 FSM event payload and target-resolution helpers split from ``run_fsm``."""

from __future__ import annotations

from typing import Any, Callable, Mapping

from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.domain.errors import PipelineError

ADVANCE_EVENT_PAYLOADS: dict[str, tuple[str, ...]] = {
    "COMPLETED": ("stage", "reason"),
    "AWAITING.user": ("request_id", "reason"),
    "ANSWERED": ("request_id", "reprobe", "reason"),
    "APPROVED": ("plan_digest", "request_id", "reason"),
    "REJECTED": ("plan_digest", "request_id", "reason"),
    "DEFERRED": ("plan_digest", "request_id", "reason"),
    "REWORK": ("attempt", "reopen", "reason"),
    "FINALIZED": ("receipt_id", "reason"),
    "REOPENED": ("sources_changed", "reopen", "reason"),
    "BLOCKED": ("code", "reason", "artifact", "next_command", "marker", "resume_state"),
    "RESOLVED": ("marker", "resume_state", "reason"),
    "STOPPED": ("resume_state", "leases_revoked", "reason"),
    "RESUMED": ("resume_state", "reason"),
}


def is_interrupted_projection(projection: Mapping[str, Any], canonical: Mapping[str, Any], state_version: int, pipeline_filename: str) -> bool:
    """Return True when ``projection`` trails ``canonical`` by exactly one interrupted persist step."""
    return (
        str(projection.get("current_state", "UNINITIALIZED")) == canonical.get("previous_state")
        and projection.get("state_version") == state_version - 1
        and projection.get("projection_of") == pipeline_filename
    )


def resolve_event_target(
    cur: str,
    contract: Mapping[str, Any],
    allowed_transitions: Mapping[str, list[str]],
    layout: Any,
    transition_log_fn: Callable[[], list[dict[str, Any]]],
    event: str,
    reason: str,
    payload: dict[str, Any],
) -> str:
    """Resolve and validate the target state for an S02.4 FSM event without mutating disk."""
    advance = contract.get("advance") or {}
    row = advance.get(cur) if isinstance(advance, Mapping) else {}
    row = row if isinstance(row, Mapping) else {}
    if event == "DEFERRED":
        if row.get("DEFERRED") != cur:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Event 'DEFERRED' is not valid from {cur!r}")
        return cur
    if event in ("STOPPED", "BLOCKED"):
        target = "STOPPED_BY_USER" if event == "STOPPED" else "BLOCKED_NEEDS_HUMAN"
        forbidden = ("UNINITIALIZED", "FINALIZED_DONE", "STOPPED_BY_USER") if event == "STOPPED" else ("FINALIZED_DONE", "BLOCKED_NEEDS_HUMAN")
        if cur in forbidden or target not in allowed_transitions.get(cur, []):
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Event {event!r} is not valid from {cur!r}")
        payload.setdefault("resume_state", cur)
        return target
    if event == "RESOLVED":
        marker = str(payload.get("marker") or "").strip()
        if cur != "BLOCKED_NEEDS_HUMAN" or "RESOLVED" not in row or not marker or marker not in reason:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "RESOLVED requires BLOCKED_NEEDS_HUMAN, marker, and reason naming marker")
        resume = payload.get("resume_state")
        if not resume:
            marker_doc = read_state_json(layout.path("blocked_marker", name=marker), "blocked_marker")
            resume = marker_doc.get("resume_state") if marker_doc is not None else None
        resume = resume or next((e.get("from") for e in reversed(transition_log_fn()) if e.get("to") == "BLOCKED_NEEDS_HUMAN"), None)
        if not isinstance(resume, str) or resume not in allowed_transitions.get("BLOCKED_NEEDS_HUMAN", []):
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Invalid RESOLVED resume_state: {resume!r}")
        payload["resume_state"] = resume
        return resume
    if event == "RESUMED":
        resume = payload.get("resume_state") or next(
            (e.get("from") for e in reversed(transition_log_fn()) if e.get("to") == "STOPPED_BY_USER"), None
        )
        if cur != "STOPPED_BY_USER" or "RESUMED" not in row or not isinstance(resume, str) or resume not in allowed_transitions.get("STOPPED_BY_USER", []):
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Invalid RESUMED from {cur!r} to {resume!r}")
        payload["resume_state"] = resume
        return resume
    if event == "ANSWERED" and "ANSWERED" in row:
        return "STAGE0_PROBING" if payload.get("reprobe") else str(row["ANSWERED"])
    if event == "REOPENED" and "REOPENED" in row:
        return "STAGE1_HARVESTING" if payload.get("sources_changed") else str(row["REOPENED"])
    target = row.get(event)
    if not target:
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Event {event!r} is not valid from {cur!r}")
    return str(target)


__all__ = ["ADVANCE_EVENT_PAYLOADS", "is_interrupted_projection", "resolve_event_target"]
