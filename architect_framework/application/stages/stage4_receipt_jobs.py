"""Read-only per-job subagent dispatch/marker/agent evidence for Stage 4 receipts and run reports (SPEC_05 S05.7 #6)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.dispatch_strategy import SUBAGENT_DISPATCH_KINDS, helper_agent_job_counts
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import AafError, PipelineError

_JOB_COMPLETE = "architect_job_complete"
_KNOWN_DISPATCH_KINDS: frozenset[str] = SUBAGENT_DISPATCH_KINDS | frozenset({"direct", "unknown"})


def _is_job_complete_tool(tool_name: Any) -> bool:
    return isinstance(tool_name, str) and (tool_name == _JOB_COMPLETE or tool_name.endswith("__" + _JOB_COMPLETE))


def _read_json_obj(path: Path, label: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt {label} {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PipelineError("ERR-STATE-CORRUPT", f"{label} {path} must be a JSON object")
    return data


def _dispatch_kind_for_harness(harness_id: str | None, contracts_repo: Any) -> str:
    if not harness_id or contracts_repo is None:
        return "unknown"
    try:
        desc = contracts_repo.load_file(f"harnesses/{harness_id}.yml")
    except (AafError, OSError, ValueError, KeyError):
        return "unknown"
    if not isinstance(desc, Mapping):
        return "unknown"
    sub = desc.get("subagents") if isinstance(desc.get("subagents"), Mapping) else {}
    dispatch = sub.get("dispatch") or (desc.get("dispatch_strategy") or {}).get("kind") or "unknown"
    return str(dispatch)


def _harness_markers_by_job(layout: Any, run_id: str | None) -> tuple[dict[str, tuple[str, str]], str | None]:
    """Scan ``harness_events`` read-only for allowed subagent ``architect_job_complete`` markers."""
    events_path = layout.path("harness_events")
    markers: dict[str, tuple[str, str]] = {}
    inferred_harness: str | None = None
    if not events_path.is_file() or events_path.is_symlink():
        return markers, inferred_harness
    try:
        lines = events_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Unreadable harness events {events_path}: {exc}") from exc
    for raw in lines:
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError as exc:
            raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt harness events line in {events_path}: {exc}") from exc
        if not isinstance(row, Mapping):
            continue
        if row.get("harness") and not inferred_harness:
            inferred_harness = str(row["harness"])
        if row.get("event") != "tool_pre" or row.get("decision") == "deny":
            continue
        if not _is_job_complete_tool(row.get("tool_name")):
            continue
        row_run = row.get("run_id")
        if run_id and isinstance(row_run, str) and row_run and row_run != run_id:
            continue
        job_id = str(row.get("completed_job_id") or row.get("job_id") or "").strip()
        if not job_id:
            continue
        harness = str(row.get("harness") or "")
        if row.get("is_subagent") is True:
            label = str(row.get("subagent_marker") or "").strip() or "none"
        else:
            label = "none"
        markers[job_id] = (label, harness)
    return markers, inferred_harness


def _collect_completed_job_agents(layout: Any, run_id: str | None) -> dict[str, str]:
    """Collect ``job_id -> agent`` from completed job records, wave job envelopes, and critic lineage."""
    jobs: dict[str, str] = {}
    jobs_dir = layout.path("jobs_dir")
    if jobs_dir.is_dir():
        for path in sorted(jobs_dir.glob("*.json")):
            if path.is_symlink():
                continue
            doc = _read_json_obj(path, "job_record")
            if str(doc.get("status") or "").upper() != "COMPLETED":
                continue
            doc_run = doc.get("run_id")
            if run_id and isinstance(doc_run, str) and doc_run and doc_run != run_id:
                continue
            job_id = str(doc.get("job_id") or "").strip()
            agent = str(doc.get("agent_id") or doc.get("owner_skill") or "").strip()
            if job_id and agent:
                jobs[job_id] = agent
        has_completed_wave_records = any(jid.startswith("wave:") for jid in jobs)
        if not has_completed_wave_records:
            for env_path in sorted(jobs_dir.glob("*/job_envelope.json")):
                if env_path.is_symlink():
                    continue
                doc = _read_json_obj(env_path, "job_envelope")
                job_id = str(doc.get("job_id") or "").strip()
                agent = str(doc.get("agent_id") or "").strip()
                if job_id and agent and job_id not in jobs:
                    jobs[job_id] = agent

    lineage_path = layout.path("critic_lineage")
    if lineage_path.is_file() and not lineage_path.is_symlink():
        lineage = _read_json_obj(lineage_path, "critic_lineage")
        for attempt in lineage.get("attempts") or []:
            if not isinstance(attempt, Mapping):
                continue
            job_id = str(attempt.get("job_id") or "").strip()
            reviewer = str(attempt.get("reviewer") or "").strip()
            if job_id and reviewer and job_id not in jobs:
                jobs[job_id] = reviewer

    return jobs


def collect_receipt_jobs(
    workspace_root: Path | str,
    *,
    contracts_repo: Any = None,
    harness_id: str | None = None,
    run_id: str | None = None,
) -> list[dict[str, str]]:
    """Build deterministic per-job ``{job_id, agent, dispatch, marker}`` records for the signed receipt (S05.7 #6)."""
    root = Path(workspace_root)
    layout = layout_for(root)
    markers, inferred_harness = _harness_markers_by_job(layout, run_id)
    effective_harness = harness_id or inferred_harness
    default_dispatch = _dispatch_kind_for_harness(effective_harness, contracts_repo)
    completed = _collect_completed_job_agents(layout, run_id)
    rows: list[dict[str, str]] = []
    for job_id in sorted(completed):
        marker, job_harness = markers.get(job_id, ("none", ""))
        dispatch = _dispatch_kind_for_harness(job_harness, contracts_repo) if job_harness else default_dispatch
        rows.append(
            {
                "job_id": job_id,
                "agent": completed[job_id],
                "dispatch": dispatch,
                "marker": marker,
            }
        )
    return rows


def helper_agents_report_line(receipt_or_jobs: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> str:
    """Format the S05.7 #6 / S18.4 section 9 run report line ``jobs run by helper agents: N of N``."""
    jobs = list(receipt_or_jobs.get("jobs") or []) if isinstance(receipt_or_jobs, Mapping) else list(receipt_or_jobs)
    helpers, total = helper_agent_job_counts(jobs)
    return f"jobs run by helper agents: {helpers} of {total}"


def validate_receipt_jobs_field(jobs: Any) -> bool:
    """Return True when ``receipt['jobs']`` conforms to the per-job S05.7 #6 record shape."""
    if not isinstance(jobs, list):
        return False
    for row in jobs:
        if not isinstance(row, Mapping):
            return False
        if not all(isinstance(row.get(k), str) and str(row.get(k)).strip() for k in ("job_id", "agent", "dispatch", "marker")):
            return False
    return True


def receipt_jobs_match(actual_jobs: Any, expected_jobs: Sequence[Mapping[str, Any]]) -> bool:
    """Compare receipt ``jobs`` against workspace truth, allowing known dispatch kinds when offline verify lacks harness context."""
    if not isinstance(actual_jobs, list) or len(actual_jobs) != len(expected_jobs):
        return False
    for actual, expected in zip(actual_jobs, expected_jobs):
        if not isinstance(actual, Mapping):
            return False
        if any(actual.get(k) != expected.get(k) for k in ("job_id", "agent", "marker")):
            return False
        exp_dispatch = expected.get("dispatch")
        act_dispatch = actual.get("dispatch")
        if exp_dispatch == "unknown":
            if act_dispatch not in _KNOWN_DISPATCH_KINDS:
                return False
        elif act_dispatch != exp_dispatch:
            return False
    return True


__all__ = [
    "SUBAGENT_DISPATCH_KINDS",
    "collect_receipt_jobs",
    "helper_agent_job_counts",
    "helper_agents_report_line",
    "receipt_jobs_match",
    "validate_receipt_jobs_field",
]
