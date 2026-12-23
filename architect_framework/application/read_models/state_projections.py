"""Derived read-only projections for journal, blockers, and envelopes from canonical state + events (S02.1)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for

BLOCKED_STATES = frozenset({"BLOCKED_NEEDS_HUMAN", "BLOCKED_NEEDS_RECONCILIATION"})


def _read_canonical_state(layout: WorkspaceLayout) -> dict[str, Any] | None:
    from architect_framework.application.kernel.state_repair import read_state_json  # noqa: PLC0415

    return read_state_json(layout.path("pipeline_state"), "run_state")


def _read_event_records(layout: WorkspaceLayout) -> tuple[list[tuple[int, dict[str, Any]]], int]:
    path = layout.path("events")
    if not path.is_file():
        return [], 0
    rows: list[tuple[int, dict[str, Any]]] = []
    damaged = 0
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
        except ValueError:
            damaged += 1
            continue
        if isinstance(item, dict) and "event" in item:
            rows.append((number, item))
        else:
            damaged += 1
    return rows, damaged


def _state_version(state_doc: dict[str, Any]) -> Any:
    rev = state_doc.get("state_revision")
    return rev if rev is not None else state_doc.get("state_version")


def derive_journal(layout: WorkspaceLayout, after: int | None = None, limit: int = 100) -> dict[str, Any]:
    """Derive bounded journal view from canonical ``pipeline_state`` and ``events``."""
    state_doc = _read_canonical_state(layout) or {}
    rows, damaged = _read_event_records(layout)
    start = max(int(after or 0), 0)
    fresh = [(num, row) for num, row in rows if num > start]
    shown = fresh[: max(0, int(limit))]
    events = [{**row, "line": num} for num, row in shown]
    cursor = shown[-1][0] if shown else start
    return {
        "run_id": state_doc.get("run_id"),
        "state": state_doc.get("state") or state_doc.get("current_state"),
        "state_version": _state_version(state_doc),
        "cursor": cursor,
        "source_revision": rows[-1][0] if rows else 0,
        "events": events,
        "truncated": len(fresh) > len(shown),
        "damaged": damaged,
    }


def derive_blockers(layout: WorkspaceLayout) -> list[dict[str, Any]]:
    """Derive active blockers strictly from canonical ``pipeline_state`` + ``events`` (never stale markers)."""
    state_doc = _read_canonical_state(layout)
    if not state_doc:
        return []
    state_name = str(state_doc.get("state") or state_doc.get("current_state") or "")
    if state_name not in BLOCKED_STATES:
        return []
    run_id = state_doc.get("run_id")
    state_version = _state_version(state_doc)
    rows, _ = _read_event_records(layout)
    latest_block: dict[str, Any] | None = None
    for _, row in reversed(rows):
        if row.get("event") == "state_transition" and row.get("to") == state_name:
            if run_id is None or row.get("run_id") == run_id:
                latest_block = row
                break
    return [
        {
            "state": state_name,
            "state_version": state_version,
            "run_id": run_id,
            "reason": str(
                (latest_block or {}).get("reason")
                or state_doc.get("last_reason")
                or state_doc.get("reason")
                or ""
            ),
            "from_state": str((latest_block or {}).get("from") or state_doc.get("previous_state") or ""),
            "at": (latest_block or {}).get("timestamp") or state_doc.get("updated_at"),
            "authority": "pipeline-state.json + events.jsonl",
        }
    ]


def derive_envelopes(layout: WorkspaceLayout) -> list[dict[str, Any]]:
    """Derive action/stage envelopes from canonical ``pipeline_state`` + ``events``."""
    state_doc = _read_canonical_state(layout)
    rows, _ = _read_event_records(layout)
    envelopes: list[dict[str, Any]] = []
    for num, row in rows:
        ev = str(row.get("event") or "")
        if ev == "state_transition":
            envelopes.append(
                {
                    "kind": "state_transition",
                    "line": num,
                    "run_id": row.get("run_id"),
                    "from": row.get("from"),
                    "to": row.get("to"),
                    "revision": row.get("revision"),
                    "reason": row.get("reason", ""),
                    "timestamp": row.get("timestamp"),
                }
            )
        elif ev in ("stage_started", "stage_ended"):
            envelopes.append(
                {
                    "kind": "stage",
                    "event": ev,
                    "line": num,
                    "run_id": row.get("run_id"),
                    "stage": row.get("stage"),
                    "outcome": row.get("outcome"),
                    "duration_ms": row.get("duration_ms"),
                    "code": row.get("code"),
                    "timestamp": row.get("timestamp"),
                }
            )
    if state_doc and not envelopes:
        envelopes.append(
            {
                "kind": "current_state",
                "run_id": state_doc.get("run_id"),
                "state": state_doc.get("state") or state_doc.get("current_state"),
                "revision": _state_version(state_doc),
                "reason": state_doc.get("last_reason") or state_doc.get("reason") or "",
                "timestamp": state_doc.get("updated_at"),
            }
        )
    return envelopes


def _should_project_display(layout: WorkspaceLayout) -> bool:
    waves_dir = layout.path("waves_dir")
    has_waves = waves_dir.is_dir() and any(waves_dir.glob("*.json"))
    return (
        has_waves
        or layout.path("page_lineage").is_file()
        or layout.path("checkpoint").is_file()
        or layout.path("traceability_graph").is_file()
    )


def derive_stage_execution(layout: WorkspaceLayout) -> dict[str, Any] | None:
    """Derive ``stage-execution.json`` from canonical ``pipeline_state`` and ``stage_ended`` events."""
    state_doc = _read_canonical_state(layout)
    if state_doc is None:
        return None
    run_id = state_doc.get("run_id")
    rows, _ = _read_event_records(layout)
    ended: dict[str, Any] | None = None
    for _, row in reversed(rows):
        if row.get("event") != "stage_ended" or row.get("outcome") == "AWAITING" or "fsm_state" not in row:
            continue
        if run_id is None or row.get("run_id") == run_id:
            ended = row
            break
    if ended is None:
        return None
    ts = ended.get("timestamp")
    executed_at = (
        datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
        if isinstance(ts, (int, float))
        else str(ts or "")
    )
    return {
        "schema_version": "aaf-stage-execution/v1",
        "run_id": run_id,
        "fsm_state": ended.get("fsm_state"),
        "stage": ended.get("stage"),
        "status": ended.get("status"),
        "advance_allowed": bool(ended.get("advance_allowed")),
        "blocked_reason": ended.get("blocked_reason"),
        "code": ended.get("code"),
        "executed_at": executed_at,
    }


def _read_json_if_present(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _derive_stage1_incomplete_marker(layout: WorkspaceLayout) -> dict[str, Any]:
    from architect_framework.application.stages.stage1_audit import Stage1Audit  # noqa: PLC0415

    coverage = _read_json_if_present(layout.path("coverage_ledger"))
    coverage_doc = coverage if isinstance(coverage, dict) else {}
    metrics = coverage_doc.get("metrics") or {}
    scored = {
        key: value.get("score")
        for key, value in metrics.items()
        if isinstance(value, dict) and value.get("score") is not None
    }
    audit = Stage1Audit(layout.workspace_root, layout.aaf_dir, contracts_repo=None).state()
    audit_passed = audit["status"] == "ACCEPTED"
    coverage_status = coverage_doc.get("status")
    units = _read_json_if_present(layout.path("source_units"))
    source_units = len(units) if isinstance(units, list) else 0
    inventory = _read_json_if_present(layout.path("source_inventory"))
    source_count = int((inventory if isinstance(inventory, dict) else {}).get("source_count") or 0)
    empty_project = source_count == 0 and source_units == 0
    reason = (
        "Stage 1 harvest evidence is incomplete/unaudited: "
        f"audit_passed={audit_passed}, coverage_status={coverage_status}, "
        f"source_unit_count={source_units}. Accepted evidence cannot advance to Stage 2; "
        "add authoritative sources or resolve the flagged coverage gaps."
    )
    next_actions = [
        "add authoritative source documents under the workspace source roots",
        "rerun the stage after sources are available",
    ]
    unparsed = metrics.get("unparsed_by_language") if isinstance(metrics, dict) else None
    if isinstance(unparsed, dict) and unparsed:
        next_actions.append(
            "install CodeGraph v1.6.5 (`codegraph` on PATH or set AAF_CODEGRAPH_BIN) so source code files are parsed"
        )
    return {
        "stage": "stage1",
        "status": "BLOCKED",
        "reason": reason,
        "harvest_gate": {
            "audit_passed": audit_passed,
            "audit_status": audit["status"],
            "coverage_status": coverage_status,
            "coverage_scores": scored,
            "source_count": source_count,
            "source_unit_count": source_units,
            "mode": "NO_SOURCES_EMPTY_PASS" if empty_project else "AUDITED_EVIDENCE_REQUIRED",
            "required": "audit_passed is True and coverage_status == PASS and source_unit_count > 0",
        },
        "next_actions": next_actions,
    }


def derive_blocked_markers(layout: WorkspaceLayout) -> dict[str, dict[str, Any]]:
    """Derive active ``blocked/*.json`` markers from canonical ``pipeline_state`` + ``events`` + stage artifacts."""
    state_doc = _read_canonical_state(layout)
    if state_doc is None:
        return {}
    state_name = str(state_doc.get("state") or state_doc.get("current_state") or "")
    if state_name not in BLOCKED_STATES:
        return {}
    blockers = derive_blockers(layout)
    reason = str(blockers[0].get("reason") or "") if blockers else ""
    if reason.startswith("required generated input(s) missing/corrupt:"):
        from architect_framework.application.stages.stage_runner_preflight import (  # noqa: PLC0415
            missing_inputs,
            stage_requirements,
        )

        for stage in ("stage1", "stage2", "stage3"):
            missing = missing_inputs(layout.workspace_root, stage_requirements(layout, stage))
            if not missing:
                continue
            preflight = {
                "ok": False,
                "code": "ERR-STAGE-PRECONDITION-FAILED",
                "reason": "required generated input(s) missing/corrupt: "
                + "; ".join(f"{item['path']} ({item['problem']})" for item in missing),
                "missing": missing,
            }
            if preflight["reason"][:400] == reason:
                return {
                    f"{stage}-precondition": {
                        "stage": stage,
                        "status": "BLOCKED",
                        "reason": preflight["reason"],
                        "preflight": preflight,
                    }
                }
    run_id = state_doc.get("run_id")
    rows, _ = _read_event_records(layout)
    ended: dict[str, Any] | None = None
    for _, row in reversed(rows):
        if row.get("event") == "stage_ended" and (run_id is None or row.get("run_id") == run_id):
            ended = row
            break
    if ended and ended.get("outcome") == "BLOCKED" and ended.get("code") == "ERR-STAGE-EVIDENCE-BLOCKED":
        stage = str(ended.get("stage") or "")
        if stage == "stage1":
            return {"stage1-evidence-incomplete": _derive_stage1_incomplete_marker(layout)}
        if stage == "stage2":
            return {
                "stage2-no-bounded-context": {
                    "stage": "stage2",
                    "status": "BLOCKED",
                    "reason": str(
                        ended.get("blocked_reason")
                        or "The harvest found no bounded context, so there is no domain to plan; the tree would be empty."
                    ),
                    "next_actions": ["add source documents that describe at least one domain, then rerun Stage 1"],
                }
            }
    return {}


def rebuild_projections(workspace_root: Path | str) -> dict[str, Any]:
    """Recompute runtime projections and read models from canonical ``pipeline-state`` + ``events`` + stage artifacts (S02.1)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    state_doc = _read_canonical_state(layout)
    read_models = {
        "journal": derive_journal(layout),
        "blockers": derive_blockers(layout),
        "envelopes": derive_envelopes(layout),
    }
    if state_doc is None:
        return {
            "rebuilt": [],
            "canonical_present": False,
            "run_fsm_state": None,
            "stage_execution": None,
            "blocked_markers": [],
            "display": None,
            "read_models": read_models,
        }

    from architect_framework.application.fsm.run_fsm import rebuild_run_fsm_state  # noqa: PLC0415
    from architect_framework.application.stages.display_projections import project_display_artifacts  # noqa: PLC0415
    from architect_framework.application.stages.stage_runner import (  # noqa: PLC0415
        rebuild_stage_execution,
        sync_blocked_markers,
    )

    rebuilt: list[str] = []
    fsm_doc = rebuild_run_fsm_state(root)
    if fsm_doc is not None:
        rebuilt.append("run_fsm_state")
    stage_exec = derive_stage_execution(layout)
    if stage_exec is not None:
        rebuild_stage_execution(root, stage_exec)
        rebuilt.append("stage_execution")
    written_markers = sync_blocked_markers(root, derive_blocked_markers(layout))
    if written_markers:
        rebuilt.append("blocked_markers")
    display: dict[str, Any] | None = None
    if _should_project_display(layout):
        display = project_display_artifacts(root)
        if display["checkpoint"].get("written"):
            rebuilt.append("checkpoint")
        if display["traceability_graph"].get("written"):
            rebuilt.append("traceability_graph")
    rebuilt.extend(["journal", "blockers", "envelopes"])
    return {
        "rebuilt": rebuilt,
        "canonical_present": True,
        "run_fsm_state": fsm_doc,
        "stage_execution": stage_exec,
        "blocked_markers": written_markers,
        "display": display,
        "read_models": read_models,
    }


__all__ = [
    "BLOCKED_STATES",
    "derive_blocked_markers",
    "derive_blockers",
    "derive_envelopes",
    "derive_journal",
    "derive_stage_execution",
    "rebuild_projections",
]
