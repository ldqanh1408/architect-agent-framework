"""Corrupt runtime state is a typed block with a repair path, never a silent reset (task M4-07, S08.7).

``read_state_json`` is the one reader for persisted runtime JSON that must not be guessed at. ``repair_runtime_state``
quarantines unreadable files under ``.aaf/quarantine/<ts>/`` (never deletes them) and rebuilds what is derivable.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from architect_framework.application import ports as app_ports
from architect_framework.application.read_models.state_projections import (
    derive_blocked_markers,
    derive_stage_execution,
    rebuild_projections,
)
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import StateCorruptError

_NOTES = {
    "lease_store": (
        "derived",
        "The store starts empty; the old leases are stale, so step the run again to request new ones.",
    ),
    "execution_record": ("derived", "The stage is judged again on the next step."),
    "receipt": ("manual", "Finalize the run again to sign a new receipt."),
    "tree_preview": ("manual", "Step the run through Stage 2 again to propose a new tree preview."),
    "run_state": ("manual", "Canonical run state is lost; the run stays BLOCKED until reconciled or started explicitly."),
    "checkpoint": ("derived", "Rebuilt checkpoint projection from canonical state."),
    "traceability_graph": ("derived", "Rebuilt traceability_graph projection from canonical state."),
    "blocked_marker": ("derived", "Rebuilt blocked markers from canonical state."),
    "job_file": ("manual", "Step the run again to re-issue any lost job envelope."),
}
_PROJECTION_KINDS = frozenset({"run_fsm_state", "stage_execution", "checkpoint", "traceability_graph", "blocked_markers"})
_READ_MODEL_KINDS = frozenset({"journal", "blockers", "envelopes"})
# Runtime files `observe` checks besides the run state it already reads (owner decision D-DAMAGED, S25.71).
# (layout key, kind) in a fixed order; `.aaf/receipts/*.json` is deliberately absent: observe never scans it blind.
_OBSERVED_FILES = (
    ("lease_store", "lease_store"),
    ("tree_preview", "tree_preview"),
    ("completion_receipt", "receipt"),
)


def read_state_json(path: Path | str, kind: str) -> dict[str, Any] | None:
    """The JSON object at ``path``; ``None`` when absent; a typed ``ERR-STATE-CORRUPT`` when truncated or not an object."""
    target = Path(path)
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise corrupt_error(target, kind, str(exc)) from exc
    if not isinstance(data, dict):
        raise corrupt_error(target, kind, "not a JSON object")
    return data


def _control_relative_label(path: Path) -> str:
    """Workspace-relative control path (e.g. ``.aaf/receipts/<id>.json``) without host prefixes."""
    root_name = str(app_ports.get_contract_repo().load("workspace-layout")["aaf_root"])
    parts = path.parts
    if root_name and root_name in parts:
        idx = len(parts) - 1 - parts[::-1].index(root_name)
        return "/".join(parts[idx:])
    return path.name


def corrupt_error(path: Path, kind: str, reason: str) -> StateCorruptError:
    """Build a typed ``ERR-STATE-CORRUPT`` naming the unreadable file (S08.7)."""
    label = _control_relative_label(path)
    return StateCorruptError(
        "ERR-STATE-CORRUPT",
        f"{kind} file {label} is unreadable ({reason}) and was left untouched. "
        "Run `architect-cli repair` to quarantine it and rebuild what can be derived.",
        {"kind": kind, "path": str(path), "file": path.name, "relative_path": label},
    )


def verify_observed_state_integrity(workspace_root: Path | str) -> None:
    """Raise ``ERR-STATE-CORRUPT`` for the first damaged file ``observe`` checks; read-only, absent files pass (S25.71)."""
    layout = layout_for(workspace_root)
    for key, kind in _OBSERVED_FILES:
        read_state_json(layout.path(key), kind)


def canonical_quarantined_path(layout: WorkspaceLayout) -> str | None:
    """Return the workspace-relative path of a quarantined canonical ``pipeline-state.json``, or ``None`` (S08.7)."""
    canonical_name = layout.path("pipeline_state").name
    quarantine_root = layout.aaf_dir / "quarantine"
    if not quarantine_root.is_dir():
        return None
    matches = sorted(p for p in quarantine_root.glob(f"*/{canonical_name}") if p.is_file())
    if not matches:
        return None
    latest = matches[-1]
    return latest.relative_to(layout.workspace_root).as_posix() if latest.is_relative_to(layout.workspace_root) else str(latest)


def _quarantine_dir(layout: WorkspaceLayout, clock: Callable[[], float]) -> Path:
    stamp = str(int(clock()))
    root = layout.aaf_dir / "quarantine"
    candidate = root / stamp
    count = 0
    while candidate.exists():
        count += 1
        candidate = root / f"{stamp}-{count}"
    return candidate


def _quarantine(path: Path, quarantine_dir: Path, aaf_dir: Path) -> Path:
    try:
        rel = path.relative_to(aaf_dir)
    except ValueError:
        rel = Path(path.name)
    target = quarantine_dir / rel
    count = 0
    while target.exists():
        count += 1
        target = target.with_name(f"{path.name}.{count}")
    target.parent.mkdir(parents=True, exist_ok=True)
    path.rename(target)
    return target


def _leases_from_job_files(
    layout: WorkspaceLayout,
    canonical_state: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Derive lease store entries from valid ``aaf-job-record/v1`` files under ``jobs_dir`` (S08.7)."""
    jobs_dir = layout.path("jobs_dir")
    if not jobs_dir.is_dir():
        return {}
    canonical_run_id = str((canonical_state or {}).get("run_id") or "")
    canonical_name = str((canonical_state or {}).get("state") or (canonical_state or {}).get("current_state") or "")
    rebuilt: dict[str, tuple[int, dict[str, Any]]] = {}
    for path in sorted(jobs_dir.glob("*.json")):
        data = read_state_json(path, "job_file")
        if not isinstance(data, dict) or data.get("schema_version") != "aaf-job-record/v1":
            continue
        job_id = data.get("job_id")
        lease = data.get("lease")
        if not isinstance(job_id, str) or not job_id or not isinstance(lease, dict):
            continue
        token_id = str(lease.get("token_id") or "")
        issued_at = lease.get("issued_at")
        expires_at = lease.get("expires_at")
        if not token_id or isinstance(issued_at, bool) or not isinstance(issued_at, (int, float)):
            continue
        if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
            continue
        doc_run_id = str(data.get("run_id") or "")
        if canonical_run_id and doc_run_id and doc_run_id != canonical_run_id:
            continue
        attempt_raw = data.get("attempt")
        attempt = attempt_raw if isinstance(attempt_raw, int) and not isinstance(attempt_raw, bool) else 0
        raw_status = str(data.get("status") or "LEASED").upper()
        if raw_status == "COMPLETED":
            status = "used"
        elif raw_status in ("REVOKED", "EXPIRED", "FAILED") or canonical_name == "STOPPED_BY_USER":
            status = "revoked"
        else:
            status = "active"
        hb = lease.get("heartbeat_at")
        heartbeat_at = float(hb) if isinstance(hb, (int, float)) and not isinstance(hb, bool) else float(issued_at)
        entry = {
            "signature": token_id,
            "run_id": doc_run_id or canonical_run_id,
            "agent_id": str(data.get("agent_id") or data.get("owner_skill") or ""),
            "issued_at": float(issued_at),
            "expires_at": float(expires_at),
            "heartbeat_at": heartbeat_at,
            "status": status,
        }
        prev = rebuilt.get(job_id)
        if prev is None or attempt >= prev[0]:
            rebuilt[job_id] = (attempt, entry)
    return {job_id: entry for job_id, (_, entry) in rebuilt.items()}


def repair_runtime_state(workspace_root: Path | str, clock: Callable[[], float] = time.time) -> dict[str, Any]:
    """Quarantine every unreadable runtime state file under ``.aaf/quarantine/<ts>/`` and rebuild derivable state (S08.7)."""
    layout = layout_for(workspace_root)
    canonical_path = layout.path("pipeline_state")
    fsm_projection_path = layout.path("run_fsm_state")
    stage_exec_path = layout.path("stage_execution")
    checkpoint_path = layout.path("checkpoint")
    graph_path = layout.path("traceability_graph")
    lease_store_path = layout.path("lease_store")
    jobs_dir = layout.path("jobs_dir")
    targets = [
        ("run_state", canonical_path),
        ("run_state", fsm_projection_path),
        ("execution_record", stage_exec_path),
        ("checkpoint", checkpoint_path),
        ("traceability_graph", graph_path),
        ("lease_store", lease_store_path),
        ("tree_preview", layout.path("tree_preview")),
        ("receipt", layout.path("completion_receipt")),
        *(("job_file", path) for path in (sorted(jobs_dir.glob("*.json")) if jobs_dir.is_dir() else ())),
        *(("blocked_marker", path) for path in sorted(layout.path("blocked_dir").glob("*.json"))),
        *(("receipt", path) for path in sorted(layout.path("receipts_dir").glob("*.json"))),
    ]
    report: dict[str, Any] = {"quarantined": [], "rebuilt": [], "left_to_do": []}
    canonical_lost = False
    canonical_state: dict[str, Any] | None = None
    quarantine_dir: Path | None = None
    quarantined_projections: list[tuple[str, Path]] = []
    lease_store_quarantined = False
    execution_corrupt = False
    for kind, path in targets:
        try:
            loaded = read_state_json(path, kind)
            if path == canonical_path:
                canonical_state = loaded
        except StateCorruptError:
            if quarantine_dir is None:
                quarantine_dir = _quarantine_dir(layout, clock)
            moved = _quarantine(path, quarantine_dir, layout.aaf_dir)
            moved_rel = (
                moved.relative_to(layout.workspace_root).as_posix()
                if moved.is_relative_to(layout.workspace_root)
                else str(moved)
            )
            report["quarantined"].append({"kind": kind, "path": path.name, "moved_to": moved_rel})
            if path == canonical_path:
                canonical_lost = True
                report["left_to_do"].append({"kind": kind, "note": _NOTES[kind][1]})
            elif kind == "lease_store":
                lease_store_quarantined = True
            elif kind in ("receipt", "job_file", "tree_preview"):
                report["left_to_do"].append({"kind": kind, "note": _NOTES[kind][1]})
            else:
                if kind == "execution_record":
                    execution_corrupt = True
                quarantined_projections.append((kind, path))

    job_leases = _leases_from_job_files(layout, canonical_state) if (lease_store_quarantined or not lease_store_path.is_file()) else {}
    if job_leases:
        from architect_framework.application.kernel.lease_store import LeaseStore  # noqa: PLC0415

        LeaseStore(workspace_root, clock=clock)._save(job_leases)
        report["rebuilt"].append(
            {"kind": "lease_store", "note": f"Rebuilt lease_store ({len(job_leases)} lease(s)) from job files."}
        )
    elif lease_store_quarantined:
        report["rebuilt"].append({"kind": "lease_store", "note": _NOTES["lease_store"][1]})

    waves_dir = layout.path("waves_dir")
    has_display_sources = (waves_dir.is_dir() and any(waves_dir.glob("*.json"))) or layout.path("page_lineage").is_file()
    missing_display = has_display_sources and (not checkpoint_path.is_file() or not graph_path.is_file())
    if canonical_path.is_file():
        missing_exec = not stage_exec_path.is_file() and derive_stage_execution(layout) is not None
        missing_blocked = any(
            not layout.path("blocked_marker", name=name).is_file() for name in derive_blocked_markers(layout)
        )
        rebuilt_names: set[str] = set()
        if report["quarantined"] or not fsm_projection_path.is_file() or missing_display or missing_exec or missing_blocked:
            rebuilt = rebuild_projections(workspace_root)
            for name in rebuilt["rebuilt"]:
                if name in _PROJECTION_KINDS:
                    report["rebuilt"].append({"kind": name, "note": f"Rebuilt {name} projection from canonical state."})
                    rebuilt_names.add(name)
                elif name in _READ_MODEL_KINDS:
                    report["rebuilt"].append({"kind": name, "note": f"Rebuilt {name} read model from canonical state."})
                    rebuilt_names.add(name)
            report["read_models"] = rebuilt["read_models"]
        if execution_corrupt and "stage_execution" not in rebuilt_names:
            report["left_to_do"].append({"kind": "execution_record", "note": _NOTES["execution_record"][1]})
    else:
        for kind, _ in quarantined_projections:
            report["left_to_do"].append({"kind": kind, "note": _NOTES[kind][1]})
        if canonical_lost or canonical_quarantined_path(layout) is not None:
            report["blocked"] = True
    if report["quarantined"] or report["rebuilt"]:
        from architect_framework.application.stages.stage3_wave_recovery import (  # noqa: PLC0415
            reconcile_wave_baseline_after_repair,
        )

        reconcile_wave_baseline_after_repair(
            workspace_root,
            quarantined_paths=[str(item["moved_to"]) for item in report["quarantined"] if item.get("moved_to")],
            rebuilt_kinds=[str(item["kind"]) for item in report["rebuilt"] if item.get("kind")],
        )
    return report


__all__ = [
    "canonical_quarantined_path",
    "corrupt_error",
    "read_state_json",
    "repair_runtime_state",
    "repair_with_ports",
    "verify_observed_state_integrity",
]


def repair_with_ports(
    workspace_root: Path | str,
    contract_repo: Any,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Bind the contract repository, then repair: the command line runs without a server."""
    app_ports.bind_ports(contract_repo=contract_repo)
    return repair_runtime_state(workspace_root, clock=clock)
