"""Blocked-state resolution and marker lifecycle helpers (SPEC_02 S02.4, SPEC_07 S07.1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.fsm.advance_table import AdvanceTable
from architect_framework.application.observability import redact_log_text, resolve_catalog_code
from architect_framework.application.recovery import recovery_for
from architect_framework.application.run_identity import plugin_root_for, verify_handshake
from architect_framework.application.stages.stage_summary import stage_output_summary
from architect_framework.application.workspace_layout import WorkspaceLayout
from architect_framework.domain.errors import PipelineError, TamperError


def validate_blocked_exit(
    current_state: str,
    next_state: str,
    *,
    fsm_event: str,
    reason: str,
    payload: Mapping[str, Any],
) -> None:
    """Enforce S02.4: leaving BLOCKED_NEEDS_HUMAN (except to STOPPED_BY_USER) requires RESOLVED naming the marker."""
    if current_state != "BLOCKED_NEEDS_HUMAN" or next_state == "STOPPED_BY_USER":
        return
    marker = str(payload.get("marker") or "").strip()
    if fsm_event != "RESOLVED" or not marker or marker not in reason:
        raise PipelineError(
            "ERR-STAGE-PRECONDITION-FAILED",
            "Leaving BLOCKED_NEEDS_HUMAN requires a RESOLVED event whose reason names the marker it resolves.",
        )


def active_blocked_markers(layout: WorkspaceLayout) -> list[str]:
    """Return sorted stems of active ``blocked/*.json`` marker files."""
    blocked_dir = layout.path("blocked_dir")
    if not blocked_dir.is_dir():
        return []
    return sorted(path.stem for path in blocked_dir.glob("*.json") if path.is_file())


def archive_blocked_markers(layout: WorkspaceLayout, markers: Sequence[str] | None = None) -> list[str]:
    """Move active ``blocked/<name>.json`` markers to ``blocked/resolved/<name>.json`` without deleting them (S02.4)."""
    blocked_dir = layout.path("blocked_dir")
    if not blocked_dir.is_dir():
        return []
    resolved_dir = blocked_dir / "resolved"
    wanted = set(markers) if markers is not None else None
    archived: list[str] = []
    for path in sorted(blocked_dir.glob("*.json")):
        if not path.is_file():
            continue
        if wanted is not None and path.stem not in wanted:
            continue
        resolved_dir.mkdir(parents=True, exist_ok=True)
        path.replace(resolved_dir / path.name)
        archived.append(path.stem)
    return archived


def _read_marker_doc(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TamperError("ERR-STATE-TAMPERED", f"Corrupt blocked marker {path}: {exc}") from exc
    if not isinstance(doc, dict):
        raise TamperError("ERR-STATE-TAMPERED", f"Blocked marker {path} is not a JSON object")
    return doc


def _latest_block_event(fsm: Any) -> dict[str, Any] | None:
    events_path = fsm.layout.path("events")
    if not events_path.is_file():
        return None
    run_id = fsm.ensure_run_id()
    latest: dict[str, Any] | None = None
    for raw in events_path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError as exc:
            raise TamperError("ERR-STATE-TAMPERED", f"Corrupt event record in {events_path}: {exc}") from exc
        if (
            isinstance(row, dict)
            and row.get("event") == "state_transition"
            and row.get("to") == "BLOCKED_NEEDS_HUMAN"
            and (not row.get("run_id") or row.get("run_id") == run_id)
        ):
            latest = row
    return latest


def active_blocker_info(fsm: Any) -> dict[str, Any] | None:
    """Return active blocker metadata from the BLOCKED event and/or ``blocked/*.json`` marker, or None."""
    event = _latest_block_event(fsm)
    markers = active_blocked_markers(fsm.layout)
    event_marker = str(event.get("marker") or "").strip() if event else ""
    marker_name = event_marker if event_marker in markers else (markers[0] if markers else event_marker)
    marker_doc = _read_marker_doc(fsm.layout.path("blocked_marker", name=marker_name)) if marker_name in markers else {}

    has_event_block = bool(event and event.get("fsm_event") == "BLOCKED" and event.get("code"))
    if not has_event_block and not marker_doc:
        return None

    code = str(
        (event.get("code") if has_event_block else None)
        or marker_doc.get("code")
        or ("ERR-STAGE-PRECONDITION-FAILED" if marker_name.endswith("-precondition") else "ERR-STAGE-EVIDENCE-BLOCKED")
    )
    reason = str(marker_doc.get("reason") or (event.get("reason") if event else "") or "run is BLOCKED_NEEDS_HUMAN")
    resume_state = marker_doc.get("resume_state") or (event.get("resume_state") if event else None) or (event.get("from") if event else None)
    stage = marker_doc.get("stage") or (
        AdvanceTable.from_contract(fsm.contract).stage_of(str(resume_state)) if resume_state else None
    ) or (event.get("actor") if has_event_block else None) or "blocked"
    artifact = marker_doc.get("artifact") or (event.get("artifact") if has_event_block else None)
    return {
        "code": code,
        "reason": reason,
        "artifact": str(artifact) if artifact else None,
        "stage": str(stage),
        "marker": marker_name or None,
        "resume_state": str(resume_state) if resume_state else None,
    }


def resume_target_for_block(fsm: Any) -> tuple[str, str]:
    """Resolve ``(resume_state, marker_name)`` for a run in ``BLOCKED_NEEDS_HUMAN``."""
    allowed = set(fsm.allowed_transitions.get("BLOCKED_NEEDS_HUMAN", []))
    markers = active_blocked_markers(fsm.layout)
    event = _latest_block_event(fsm)

    resume_state: str | None = None
    marker_name = markers[0] if markers else ""
    for name in markers:
        doc = _read_marker_doc(fsm.layout.path("blocked_marker", name=name))
        cand = doc.get("resume_state")
        if isinstance(cand, str) and cand in allowed:
            resume_state = cand
            marker_name = name
            break
    if resume_state is None and event:
        cand = event.get("resume_state") or event.get("from")
        if isinstance(cand, str) and cand in allowed:
            resume_state = cand
        if not marker_name and event.get("marker"):
            marker_name = str(event["marker"])
    if resume_state is None:
        resume_state = next(
            (
                str(e["from"])
                for e in reversed(fsm._pipeline_transition_log())
                if e.get("to") == "BLOCKED_NEEDS_HUMAN" and e.get("from") in allowed
            ),
            "STAGE0_PROBING",
        )
    return resume_state, marker_name or "run-block"


def record_blocked_transition(
    fsm: Any,
    contracts_repo: Any,
    *,
    reason: str,
    code: str,
    stage: str,
    current_state: str,
    artifact: str | None = None,
    marker: str | None = None,
) -> None:
    """Transition a non-blocked state into ``BLOCKED_NEEDS_HUMAN`` via a ``BLOCKED`` FSM event."""
    if current_state == "BLOCKED_NEEDS_HUMAN" or "BLOCKED_NEEDS_HUMAN" not in fsm.allowed_transitions.get(current_state, []):
        return
    clean_code = resolve_catalog_code(code, default="ERR-STAGE-EVIDENCE-BLOCKED")
    clean_reason = redact_log_text(reason)
    markers = active_blocked_markers(fsm.layout)
    marker_name = (
        marker
        if marker and marker in markers
        else next((m for m in markers if m.startswith(stage)), markers[0] if markers else (marker or f"{stage}-blocked"))
    )
    rec = recovery_for(contracts_repo, clean_code, clean_reason, artifact=artifact)
    fsm.apply_event(
        "BLOCKED",
        clean_reason[:400],
        expected_version=fsm.state_version,
        actor=stage,
        code=clean_code,
        artifact=rec.get("artifact"),
        next_command=rec.get("next_command"),
        marker=marker_name,
        resume_state=current_state,
    )


def resolve_and_rerun(run_service: Any, selected_harness: str | None) -> dict[str, Any] | None:
    """Re-run the blocked stage gate before leaving ``BLOCKED_NEEDS_HUMAN``; emit ``RESOLVED`` only when it passes."""
    fsm = run_service.fsm
    resume_state, marker_name = resume_target_for_block(fsm)
    verify_handshake(
        run_service.workspace_root,
        plugin_root_for(run_service.contracts_repo, fsm),
        fsm.ensure_run_id(),
        layout=run_service.layout,
        check_workspace_id=False,
    )
    run_service.writes_blocked = False
    from architect_framework.application.stages.stage3_editor_edits import accept_editor_edits_for_resume, editor_write_block_paths

    if editor_write_block_paths(run_service.workspace_root):
        accept_editor_edits_for_resume(
            run_service.workspace_root, run_id=fsm.ensure_run_id(), contracts_repo=run_service.contracts_repo
        )
        run_service.lease_manager.revoke_all()
    from architect_framework.application.documents.disk_sync import (  # noqa: PLC0415
        PAGE_MISSING_CODE,
        sync_disk_revisions,
    )

    sync_report = sync_disk_revisions(
        run_service.workspace_root,
        run_id=fsm.ensure_run_id(),
        layout=run_service.layout,
        raise_on_missing=False,
    )
    if sync_report.missing:
        missing_paths = sync_report.missing_paths
        reason = f"Planned page(s) deleted from disk: {', '.join(missing_paths)}. Restore the file or reopen the page."
        stage_name = run_service.stage_execution.stage_for_state(resume_state) or "blocked"
        return run_service.blocked_result(
            reason=reason,
            code=PAGE_MISSING_CODE,
            stage=stage_name,
            selected_harness=selected_harness,
            artifact=missing_paths[0],
            extra={"missing_pages": missing_paths, "files": missing_paths},
        )
    stage = run_service.stage_execution.stage_for_state(resume_state)
    if stage is None:
        archived = archive_blocked_markers(run_service.layout)
        resolved_marker = archived[0] if archived else marker_name
        fsm.apply_event(
            "RESOLVED",
            f"Resolved {resolved_marker}",
            expected_version=fsm.state_version,
            actor="runtime",
            marker=resolved_marker,
            resume_state=resume_state,
        )
        return None

    produced = run_service.stage_execution.execute_current_stage(
        resume_state, run_id=fsm.ensure_run_id(), rerun=True
    )
    awaiting_job = bool(produced.get("awaiting") and produced.get("dispatch_job"))
    executed_and_blocked = produced.get("executed") and produced.get("advance_allowed") is False
    preflight_blocked = produced.get("status") == "BLOCKED" and not produced.get("executed")
    if not awaiting_job and (executed_and_blocked or preflight_blocked):
        return run_service._step_blocked(selected_harness, produced)

    archived = archive_blocked_markers(run_service.layout)
    resolved_marker = archived[0] if archived else marker_name
    fsm.apply_event(
        "RESOLVED",
        f"Resolved {resolved_marker}",
        expected_version=fsm.state_version,
        actor="runtime",
        marker=resolved_marker,
        resume_state=resume_state,
    )
    if produced.get("awaiting") and produced.get("dispatch_job"):
        return run_service.awaiting_job("STEPPED", produced, harness=selected_harness, host_stage_output_supplied=False)
    if produced.get("status") == "NOOP_ALREADY_EXECUTED":
        return {
            "status": "STEP_NOOP",
            "state": fsm.current_state,
            "harness": selected_harness,
            "executed": False,
            "cached": True,
            "stage_output": stage_output_summary(produced),
            "artifacts": produced.get("artifacts") or run_service.stage_execution.artifacts_summary(),
        }
    return run_service._step_advance(selected_harness, produced)


def step_blocked_response(run_service: Any, selected_harness: str | None) -> dict[str, Any]:
    """Return the active blocker's identical recovery payload, or raise the S03.4/S06.3 rework SELECTION."""
    critic = run_service.stage_execution.critic.status()
    if critic.get("state") == "EXHAUSTED":
        from architect_framework.application.stages.stage4_lineage import BLOCKING  # noqa: PLC0415
        from architect_framework.application.stages.stage4_verify import rework_exhausted_question  # noqa: PLC0415

        code, reason = BLOCKING["EXHAUSTED"]
        if critic.get("can_grant_extra_round"):
            max_rounds = int(critic.get("base_budget") or critic.get("budget") or 3)
            question = rework_exhausted_question(
                critic.get("failing_pages") or [],
                attempt=int(critic.get("attempts") or 0),
                rounds_used=min(int(critic.get("rework_rounds") or 0), max_rounds),
                max_rounds=max_rounds,
                findings=critic.get("prior_findings") or [],
            )
            envelope = run_service.leader.ask("stage4", question)
            recovery = recovery_for(run_service.contracts_repo, code, reason)
            return {
                "status": "AWAITING_USER",
                "state": run_service.fsm.current_state,
                "harness": selected_harness,
                "action": envelope.to_dict(),
                "blocked_reason": reason,
                "code": code,
                "recovery": recovery,
                "artifacts": run_service.stage_execution.artifacts_summary(),
            }
        return run_service.blocked_result(
            reason=reason,
            code=code,
            stage="stage4",
            selected_harness=selected_harness,
        )
    blocker = active_blocker_info(run_service.fsm)
    if blocker is not None:
        return run_service.blocked_result(
            reason=blocker["reason"],
            code=blocker["code"],
            stage=blocker["stage"],
            selected_harness=selected_harness,
            artifact=blocker.get("artifact"),
        )
    return run_service.blocked_result(
        reason="run is BLOCKED_NEEDS_HUMAN; no stage executes until a person reconciles it",
        code="ERR-RUN-BLOCKED",
        stage="blocked",
        selected_harness=selected_harness,
    )


__all__ = [
    "active_blocked_markers",
    "active_blocker_info",
    "archive_blocked_markers",
    "record_blocked_transition",
    "resolve_and_rerun",
    "resume_target_for_block",
    "step_blocked_response",
    "validate_blocked_exit",
]
