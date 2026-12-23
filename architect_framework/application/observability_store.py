"""Read-only trace_id and journey-error inspection for observability and `observe` (SPEC_12 S12.1 #13)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.observability import (
    extract_catalog_code,
    new_trace_id,
    redact_value,
    resolve_catalog_code,
)
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import TamperError


def _read_jsonl_strict(path: Path, kind: str) -> list[dict[str, Any]]:
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise corrupt_error(path, kind, "symlink or junction is not allowed")
    if not path.exists():
        return []
    if not path.is_file():
        raise corrupt_error(path, kind, "not a regular file")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise corrupt_error(path, kind, str(exc)) from exc
    rows: list[dict[str, Any]] = []
    for raw in lines:
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
        except ValueError as exc:
            raise TamperError("ERR-STATE-TAMPERED", f"Corrupt {kind} line in {path.name}: {exc}") from exc
        if not isinstance(item, dict):
            raise TamperError("ERR-STATE-TAMPERED", f"Non-object {kind} line in {path.name}")
        rows.append(item)
    return rows


def run_trace_id_for(
    workspace_root: Path | str,
    run_id: str | None = None,
    *,
    layout: WorkspaceLayout | None = None,
) -> str | None:
    """Resolve the persisted ``trace_id`` for ``run_id`` (or active run) without writing to disk."""
    lay = layout or layout_for(workspace_root)
    state_doc = read_state_json(lay.path("pipeline_state"), "run_state")
    target_run = run_id
    if isinstance(state_doc, Mapping):
        state_run = str(state_doc.get("run_id") or "") or None
        if target_run is None:
            target_run = state_run
        if (target_run is None or state_run == target_run) and isinstance(state_doc.get("trace_id"), str) and state_doc["trace_id"]:
            return str(state_doc["trace_id"])
    index_doc = read_state_json(lay.path("run_index"), "run_index")
    runs = index_doc.get("runs") if isinstance(index_doc, Mapping) else None
    if isinstance(runs, Sequence):
        for entry in reversed(list(runs)):
            if not isinstance(entry, Mapping):
                continue
            entry_run = str(entry.get("run_id") or "") or None
            if target_run is not None and entry_run != target_run:
                continue
            tid = entry.get("trace_id")
            if isinstance(tid, str) and tid:
                return tid
    for row in _read_jsonl_strict(lay.path("events"), "events"):
        row_run = str(row.get("run_id") or "") or None
        if target_run is not None and row_run != target_run:
            continue
        if row.get("event") in ("job_dispatched", "job_completed") and isinstance(row.get("run_trace_id"), str) and row["run_trace_id"]:
            return str(row["run_trace_id"])
        tid = row.get("trace_id")
        if row.get("event") not in ("job_dispatched", "job_completed") and isinstance(tid, str) and tid:
            return tid
    return None


def _safe_job_name(job_id: str) -> str:
    return job_id.replace(":", "_").replace("/", "_").replace("\\", "_")


def job_trace_id_for(
    workspace_root: Path | str,
    job_id: str,
    *,
    layout: WorkspaceLayout | None = None,
) -> str | None:
    """Resolve the persisted ``trace_id`` for ``job_id`` without writing to disk."""
    lay = layout or layout_for(workspace_root)
    safe = _safe_job_name(job_id)
    if safe and ".." not in safe and "\x00" not in job_id:
        doc = read_state_json(lay.path("job_file", name=safe), "job_record")
        if isinstance(doc, Mapping) and doc.get("job_id") == job_id and isinstance(doc.get("trace_id"), str) and doc["trace_id"]:
            return str(doc["trace_id"])
    env_doc = read_state_json(lay.path("jobs_dir") / job_id / "job_envelope.json", "job_envelope")
    if isinstance(env_doc, Mapping) and env_doc.get("job_id") == job_id and isinstance(env_doc.get("trace_id"), str) and env_doc["trace_id"]:
        return str(env_doc["trace_id"])
    for row in _read_jsonl_strict(lay.path("events"), "events"):
        if row.get("job_id") == job_id and isinstance(row.get("trace_id"), str) and row["trace_id"]:
            return str(row["trace_id"])
    return None


def open_job_dispatches(layout: WorkspaceLayout, run_id: str) -> dict[str, dict[str, Any]]:
    """Return currently open ``job_dispatched`` journal rows keyed by ``job_id`` for ``run_id``."""
    events_path = layout.path("events")
    if not events_path.exists():
        return {}
    open_map: dict[str, dict[str, Any]] = {}
    for row in _read_jsonl_strict(events_path, "events"):
        if row.get("run_id") != run_id:
            continue
        jid = row.get("job_id")
        if not isinstance(jid, str) or not jid:
            continue
        if row.get("event") == "job_dispatched":
            open_map[jid] = row
        elif row.get("event") == "job_completed":
            open_map.pop(jid, None)
    return open_map


def job_trace_fields(
    workspace_root: Path | str,
    *,
    run_id: str,
    job: Mapping[str, Any],
    existing: Mapping[str, Any] | None = None,
    layout: WorkspaceLayout | None = None,
) -> tuple[str, str]:
    """Return ``(job_trace_id, run_trace_id)`` for ``job``, preserving existing attempt trace when present."""
    lay = layout or layout_for(workspace_root)
    run_trace = str(job.get("run_trace_id") or "") or run_trace_id_for(workspace_root, run_id, layout=lay) or new_trace_id()
    existing_trace = str(existing.get("trace_id") or "") if isinstance(existing, Mapping) and existing.get("run_id") == run_id else ""
    open_trace = ""
    if not job.get("trace_id") and not existing_trace:
        open_disp = open_job_dispatches(lay, run_id).get(str(job.get("job_id") or ""))
        if isinstance(open_disp, Mapping):
            open_trace = str(open_disp.get("trace_id") or "")
    job_trace = str(job.get("trace_id") or "") or existing_trace or open_trace or new_trace_id()
    return job_trace, run_trace


def collect_job_traces(
    workspace_root: Path | str,
    *,
    layout: WorkspaceLayout | None = None,
) -> dict[str, str]:
    """Collect deterministic ``{job_id: trace_id}`` mappings across job files, envelopes, and events."""
    lay = layout or layout_for(workspace_root)
    traces: dict[str, str] = {}
    jobs_dir = lay.path("jobs_dir")
    if jobs_dir.is_dir():
        for path in sorted(jobs_dir.glob("*.json")):
            doc = read_state_json(path, "job_record")
            if isinstance(doc, Mapping) and doc.get("job_id") and isinstance(doc.get("trace_id"), str) and doc["trace_id"]:
                traces[str(doc["job_id"])] = str(doc["trace_id"])
        for env_path in sorted(jobs_dir.glob("*/job_envelope.json")):
            if env_path.parent.name.startswith("_"):
                continue
            doc = read_state_json(env_path, "job_envelope")
            if isinstance(doc, Mapping) and doc.get("job_id") and isinstance(doc.get("trace_id"), str) and doc["trace_id"]:
                traces.setdefault(str(doc["job_id"]), str(doc["trace_id"]))
    for row in _read_jsonl_strict(lay.path("events"), "events"):
        jid = row.get("job_id")
        tid = row.get("trace_id")
        if isinstance(jid, str) and jid and isinstance(tid, str) and tid:
            traces[jid] = tid
    return dict(sorted(traces.items()))


def _is_error_event(row: Mapping[str, Any]) -> bool:
    return bool(
        row.get("code")
        or row.get("action") == "error"
        or row.get("outcome") == "BLOCKED"
        or row.get("fsm_event") == "BLOCKED"
        or row.get("to") in ("BLOCKED_NEEDS_HUMAN", "BLOCKED_NEEDS_RECONCILIATION")
        or row.get("status") in ("BLOCKED", "ERROR", "FAILED")
    )


def collect_journey_errors(
    workspace_root: Path | str,
    *,
    layout: WorkspaceLayout | None = None,
) -> list[dict[str, Any]]:
    """Collect every redacted error/block record across events, harness events, markers, and job records."""
    lay = layout or layout_for(workspace_root)
    errors: list[dict[str, Any]] = []
    for row in _read_jsonl_strict(lay.path("events"), "events"):
        if not _is_error_event(row):
            continue
        errors.append(
            redact_value(
                {
                    "source": "events",
                    "event": str(row.get("event") or ""),
                    "code": resolve_catalog_code(row.get("code"), default="ERR-STAGE-EVIDENCE-BLOCKED"),
                    "trace_id": str(row.get("trace_id") or ""),
                    "run_id": str(row.get("run_id") or ""),
                    "job_id": row.get("job_id"),
                    "reason": str(row.get("blocked_reason") or row.get("reason") or ""),
                    "timestamp": row.get("timestamp"),
                }
            )
        )
    for row in _read_jsonl_strict(lay.path("harness_events"), "harness_events"):
        if not (row.get("decision") == "deny" or row.get("code") or row.get("diagnostic")):
            continue
        reason = str(row.get("diagnostic") or row.get("reason") or row.get("policy_id") or "")
        code = resolve_catalog_code(row.get("code") or extract_catalog_code(reason, policy_id=row.get("policy_id"), default="ERR-HOOK-INPUT-INVALID"))
        errors.append(
            redact_value(
                {
                    "source": "harness_events",
                    "event": str(row.get("native_event") or row.get("event") or ""),
                    "code": code,
                    "trace_id": str(row.get("trace_id") or ""),
                    "run_id": str(row.get("run_id") or ""),
                    "job_id": row.get("job_id"),
                    "reason": reason,
                    "timestamp": row.get("ts"),
                }
            )
        )
    blocked_dir = lay.path("blocked_dir")
    for folder in (blocked_dir, blocked_dir / "resolved"):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            doc = read_state_json(path, "blocked_marker")
            if not isinstance(doc, Mapping):
                continue
            default_code = "ERR-STAGE-PRECONDITION-FAILED" if path.stem.endswith("-precondition") else "ERR-STAGE-EVIDENCE-BLOCKED"
            errors.append(
                redact_value(
                    {
                        "source": "blocked_marker",
                        "event": path.stem,
                        "code": resolve_catalog_code(doc.get("code"), default=default_code),
                        "trace_id": str(doc.get("trace_id") or ""),
                        "run_id": str(doc.get("run_id") or ""),
                        "job_id": doc.get("job_id"),
                        "reason": str(doc.get("reason") or ""),
                        "timestamp": doc.get("written_at"),
                    }
                )
            )
    jobs_dir = lay.path("jobs_dir")
    if jobs_dir.is_dir():
        for path in sorted(jobs_dir.glob("*.json")):
            doc = read_state_json(path, "job_record")
            if isinstance(doc, Mapping) and (doc.get("status") == "FAILED" or doc.get("code")):
                errors.append(
                    redact_value(
                        {
                            "source": "job_record",
                            "event": str(doc.get("status") or "FAILED"),
                            "code": resolve_catalog_code(doc.get("code")),
                            "trace_id": str(doc.get("trace_id") or ""),
                            "run_id": str(doc.get("run_id") or ""),
                            "job_id": doc.get("job_id"),
                            "reason": str(doc.get("reason") or ""),
                            "timestamp": None,
                        }
                    )
                )
    return errors


def observe_observability(
    workspace_root: Path | str,
    *,
    run_id: str | None = None,
    trace_id: str | None = None,
    layout: WorkspaceLayout | None = None,
) -> dict[str, Any] | None:
    """Build read-only observability summary for ``architect_runs_observe``, or ``None`` on a fresh workspace."""
    lay = layout or layout_for(workspace_root)
    state_doc = read_state_json(lay.path("pipeline_state"), "run_state")
    events = _read_jsonl_strict(lay.path("events"), "events")
    harness_events = _read_jsonl_strict(lay.path("harness_events"), "harness_events")
    jobs_dir = lay.path("jobs_dir")
    has_jobs = jobs_dir.is_dir() and any(jobs_dir.iterdir())
    blocked_dir = lay.path("blocked_dir")
    has_blocked = blocked_dir.is_dir() and any(blocked_dir.iterdir())
    index_doc = read_state_json(lay.path("run_index"), "run_index")
    has_index = isinstance(index_doc, Mapping) and bool(index_doc.get("runs"))

    if state_doc is None and not events and not harness_events and not has_jobs and not has_blocked and not has_index:
        return None

    resolved_run_id = run_id or (str(state_doc.get("run_id") or "") if isinstance(state_doc, Mapping) else "") or None
    resolved_trace = trace_id or run_trace_id_for(workspace_root, resolved_run_id, layout=lay)
    job_traces = collect_job_traces(workspace_root, layout=lay)
    errors = collect_journey_errors(workspace_root, layout=lay)
    error_codes = sorted({str(err["code"]) for err in errors if err.get("code")})
    return {
        "trace_id": resolved_trace,
        "run_id": resolved_run_id,
        "job_traces": job_traces,
        "error_codes": error_codes,
        "errors": errors,
        "event_count": len(events),
        "redacted": True,
    }


def enrich_blocked_marker_doc(layout: WorkspaceLayout, name: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Attach catalog ``code``, ``trace_id``, and redacted reason to a blocked marker document."""
    doc = redact_value(dict(payload))
    doc.setdefault("schema_version", "aaf-blocked-marker/v1")
    doc.setdefault("written_by", "StageExecutionService")
    default_code = "ERR-STAGE-PRECONDITION-FAILED" if name.endswith("-precondition") else "ERR-STAGE-EVIDENCE-BLOCKED"
    doc["code"] = resolve_catalog_code(doc.get("code"), default=default_code)
    if not (isinstance(doc.get("trace_id"), str) and doc["trace_id"]):
        doc["trace_id"] = run_trace_id_for(layout.workspace_root, layout=layout) or new_trace_id()
    return dict(doc)



def build_hook_journal_entry(
    event: Any,
    workspace: Path,
    *,
    layout: WorkspaceLayout,
    run_id: str | None,
    decision: Any = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Build a redacted, trace-linked hook journal record for ``harness-events.jsonl``."""
    import time
    from architect_framework.domain.errors import AafError

    run_trace: str | None = None
    job_trace: str | None = None
    try:
        run_trace = run_trace_id_for(workspace, run_id, layout=layout)
        if getattr(event, "job_id", None):
            job_trace = job_trace_id_for(workspace, event.job_id, layout=layout)
    except (AafError, ValueError) as exc:
        note = (note + "; " if note else "") + f"trace lookup skipped ({getattr(exc, 'code', type(exc).__name__)})"
    trace_id = job_trace or run_trace or new_trace_id()
    document: dict[str, Any] = {
        "ts": round(time.time(), 3), "harness": event.harness, "native_event": event.native_event, "event": event.event,
        "session_id": event.session_id, "agent_id": event.agent_id, "parent_agent_id": event.parent_agent_id,
        "is_subagent": event.is_subagent, "tool_name": event.tool_name, **dict(event.detail),
        "run_id": run_id, "trace_id": trace_id,
    }
    if job_trace and run_trace:
        document["run_trace_id"] = run_trace
    if decision is not None:
        document["decision_id"] = decision.decision_id
        if decision.decision == "deny":
            code = extract_catalog_code(note or decision.reason, policy_id=decision.policy_id, default="ERR-HOOK-INPUT-INVALID")
            document.update(decision="deny", policy_id=decision.policy_id, code=code)
    if note:
        document["diagnostic"] = note
        document.setdefault("code", extract_catalog_code(note, policy_id=decision.policy_id if decision else None, default="ERR-HOOK-INPUT-INVALID"))
    return redact_value(document)


def record_job_dispatched_journal(
    layout: WorkspaceLayout, run_id: str, job_record: Mapping[str, Any], attempt: int
) -> None:
    """Append ``job_dispatched`` once while ``job_id`` is not already open in ``run_id``."""
    job_id = str(job_record["job_id"])
    if job_id in open_job_dispatches(layout, run_id):
        return
    from architect_framework.application.run_identity import RunJournal

    lease = job_record.get("lease") if isinstance(job_record.get("lease"), Mapping) else {}
    RunJournal.for_layout(layout).append(
        "job_dispatched", run_id, job_id=job_id,
        lease_id=str(lease.get("token_id") or "") or None,
        trace_id=str(job_record.get("trace_id") or new_trace_id()),
        run_trace_id=str(job_record.get("run_trace_id") or ""),
        attempt=attempt, agent_id=str(job_record.get("agent_id") or ""),
    )


def record_job_completed_journal(
    tools: Any, job_id: str, job_record: Mapping[str, Any] | None, rev_run_id: str,
    effective_agent: str, commit_receipt: Mapping[str, Any], accepted: Mapping[str, Any],
) -> None:
    """Append a trace-linked ``job_completed`` event idempotently across replays and recovery."""
    events_path = tools.layout.path("events")
    events = _read_jsonl_strict(events_path, "events") if events_path.exists() else []
    open_disp = open_job_dispatches(tools.layout, rev_run_id).get(job_id)
    had_dispatch = any(
        r.get("run_id") == rev_run_id and r.get("job_id") == job_id and r.get("event") == "job_dispatched" for r in events
    )
    if (had_dispatch and open_disp is None) or (not had_dispatch and commit_receipt.get("duplicate")):
        return
    from architect_framework.application.run_identity import RunJournal

    j_trace = (
        str((open_disp or {}).get("trace_id") or (job_record or {}).get("trace_id") or "")
        or job_trace_id_for(tools.workspace_root, job_id, layout=tools.layout)
        or new_trace_id()
    )
    pages_n = len([k for k in commit_receipt["committed_files"] if not k.startswith(tools.layout.rel("jobs_dir") + "/")])
    blocked = accepted.get("blocked")
    RunJournal.for_layout(tools.layout).append(
        "job_completed", rev_run_id, job_id=job_id, pages_committed=pages_n,
        trace_id=j_trace, run_trace_id=tools.fsm.ensure_trace_id(), agent_id=effective_agent,
        status="BLOCKED" if blocked else "COMPLETED", code=(blocked or {}).get("code"),
    )


def reconcile_open_job_completions(
    workspace_root: Path | str, layout: WorkspaceLayout, run_id: str, *,
    completed_stage: str | None = None, committed_pages: Mapping[str, Any] | None = None, critic_passed: bool = False,
) -> None:
    """Close open ``job_dispatched`` journal entries whose work already committed or completed."""
    open_map = open_job_dispatches(layout, run_id)
    if not open_map:
        return
    from architect_framework.application.run_identity import RunJournal
    from architect_framework.application.stages.repair_impact import pending_pages

    root = Path(workspace_root).resolve()
    run_trace = run_trace_id_for(root, run_id, layout=layout) or ""
    reopened = set(pending_pages(root)) if committed_pages is not None else set()
    for job_id, disp in list(open_map.items()):
        rec_doc = read_state_json(layout.path("job_file", name=_safe_job_name(job_id)), "job_record")
        rec = rec_doc if isinstance(rec_doc, Mapping) and rec_doc.get("run_id") == run_id else None
        inferred = (
            "stage0" if job_id == "decide:DP-01" else "stage1" if job_id.startswith("audit:")
            else "stage2" if job_id.startswith("decide:") else "stage3" if job_id.startswith("wave:")
            else "stage4" if job_id.startswith("review:") else ""
        )
        job_stage = str((rec or {}).get("stage") or inferred)
        is_wave = job_id.startswith("wave:") or str((rec or {}).get("kind") or "") == "wave"
        from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

        out_prefix = default_document_prefix()
        targets = [str(p) for p in ((rec or {}).get("target_paths") or []) if str(p).startswith(out_prefix) and str(p).endswith(".md")]
        pages_done = bool(
            is_wave and targets and committed_pages is not None
            and not (set(targets) & reopened) and all(t in committed_pages for t in targets)
        )
        should_close = pages_done or (critic_passed and job_id.startswith("review:critic")) or (
            completed_stage is not None and (completed_stage == "all" or job_stage == completed_stage)
        )
        if not should_close:
            continue
        pages_n = len(targets) if pages_done else (sum(1 for t in targets if (root / t).is_file()) if targets else 0)
        RunJournal.for_layout(layout).append(
            "job_completed", run_id, job_id=job_id, pages_committed=pages_n,
            trace_id=str(disp.get("trace_id") or (rec or {}).get("trace_id") or new_trace_id()),
            run_trace_id=str(disp.get("run_trace_id") or run_trace or new_trace_id()),
            agent_id=str(disp.get("agent_id") or (rec or {}).get("agent_id") or ""),
            status="COMPLETED",
        )


__all__ = [
    "build_hook_journal_entry", "collect_job_traces", "collect_journey_errors",
    "enrich_blocked_marker_doc", "job_trace_fields", "job_trace_id_for",
    "observe_observability", "open_job_dispatches", "reconcile_open_job_completions",
    "record_job_completed_journal", "record_job_dispatched_journal", "run_trace_id_for",
]
