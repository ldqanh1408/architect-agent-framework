"""Stage preconditions: the persisted inputs each stage needs (split from stage_runner)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import observability_store as obs_store
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import layout_for

STAGE_ARTIFACTS: dict[str, tuple[str, ...]] = {
    "stage0": ("source_inventory", "source_snapshot", "project_passport", "decision_traces", "jev_telemetry", "jev_blocked_dir"),
    "stage1": ("source_units", "harvest_demand", "canonical_ledger", "coverage_ledger", "harvest_audit_report", "blocked_dir", "tasks_dir"),
    "stage2": ("tree_preview",),
    "stage3": ("waves_dir", "jobs_dir"),
    "stage4": ("completion_receipt",),
}


def build_artifacts_summary(layout: Any, workspace_root: Path) -> dict[str, Any]:
    """Observe the known stage artifacts with existence/hash/count facts."""
    summary: dict[str, Any] = {"stage_artifacts": {}, "workspace": str(workspace_root)}
    for stage, relatives in STAGE_ARTIFACTS.items():
        entries: list[dict[str, Any]] = []
        for key in relatives:
            relative = layout.rel(key) + ("/" if key.endswith("_dir") else "")
            path = workspace_root / relative
            if relative.endswith("/"):
                entries.append({"path": relative, "kind": "directory", "exists": path.is_dir(), "entry_count": len(list(path.iterdir())) if path.is_dir() else 0})
                continue
            if not path.is_file() or path.is_symlink():
                entries.append({"path": relative, "kind": "file", "exists": False})
                continue
            raw = path.read_bytes()
            entry: dict[str, Any] = {"path": relative, "kind": "file", "exists": True, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            if path.suffix == ".json":
                try:
                    parsed: Any = json.loads(raw.decode("utf-8"))
                except (UnicodeError, ValueError) as exc:
                    parsed = str(exc)
                if isinstance(parsed, list):
                    entry["item_count"] = len(parsed)
                elif isinstance(parsed, dict):
                    entry["keys"] = sorted(parsed)[:12]
            entries.append(entry)
        summary["stage_artifacts"][stage] = entries
    summary["artifact_count"] = sum(1 for entries in summary["stage_artifacts"].values() for entry in entries if entry.get("exists"))
    execution = read_state_json(layout.path("stage_execution"), "execution_record")
    if execution:
        summary["last_execution"] = {key: execution.get(key) for key in ("schema_version", "fsm_state", "stage", "status", "executed_at", "run_id")}
    return summary


def stage_requirements(layout: Any, stage: str) -> list[tuple[str, str | None, tuple[str, ...]]]:
    if stage == "stage1":
        return [
            (
                layout.rel("source_inventory"),
                "aaf-source-inventory/v1",
                ("schema_version", "files", "source_snapshot_sha256"),
            ),
            (
                layout.rel("source_snapshot"),
                "aaf-source-snapshot/v2",
                ("schema_version", "snapshot_sha256", "snapshot_signature"),
            ),
            (
                layout.rel("project_passport"),
                "aaf-project-passport/v3",
                ("schema", "workspace", "primary", "catalog", "decision"),
            ),
        ]
    if stage == "stage2":
        return [
            (
                layout.rel("canonical_ledger"),
                "aaf-canonical-ledger/v1",
                ("schema_version", "ledger_sha256", "normative_clauses"),
            ),
        ]
    if stage == "stage3":
        return [(layout.rel("tree_preview"), None, ("nodes", "approved", "digest"))]
    return []


def missing_inputs(
    workspace_root: Path, requirements: list[tuple[str, str | None, tuple[str, ...]]]
) -> list[dict[str, Any]]:
    missing: list[dict[str, Any]] = []
    for relative, expected_schema, required_keys in requirements:
        path = workspace_root / relative
        if not path.is_file() or path.is_symlink():
            missing.append({"path": relative, "problem": "missing"})
            continue
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            missing.append({"path": relative, "problem": f"invalid JSON: {type(exc).__name__}"})
            continue
        if not isinstance(parsed, dict):
            missing.append({"path": relative, "problem": "not a JSON object"})
            continue
        if expected_schema is not None:
            actual_schema = parsed.get("schema_version") or parsed.get("schema")
            if actual_schema != expected_schema:
                missing.append(
                    {"path": relative, "problem": f"schema {actual_schema!r} != expected {expected_schema!r}"}
                )
                continue
        absent = [key for key in required_keys if key not in parsed]
        if absent:
            missing.append({"path": relative, "problem": f"missing required keys {absent}"})
    return missing


def build_preflight_report(layout: Any, workspace_root: Path, stage: str | None) -> dict[str, Any]:
    """Validate persisted inputs a stage depends on and format the precondition report."""
    if stage is None:
        return {"ok": True, "code": None, "reason": "no producer", "missing": []}
    missing = missing_inputs(workspace_root, stage_requirements(layout, stage))
    ok = not missing
    return {
        "ok": ok,
        "code": None if ok else "ERR-STAGE-PRECONDITION-FAILED",
        "reason": (
            "required precondition artifacts exist and validate"
            if ok
            else "required generated input(s) missing/corrupt: "
            + "; ".join(f"{item['path']} ({item['problem']})" for item in missing)
        ),
        "missing": missing,
    }


def write_blocked_doc(layout: Any, name: str, payload: Mapping[str, Any]) -> None:
    document = obs_store.enrich_blocked_marker_doc(layout, name, payload)
    target = layout.path("blocked_marker", name=name)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(document, indent=2))


def sync_blocked_markers(workspace_root: Path | str, markers: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Single writer syncing ``blocked_marker`` files to derived active blockers (S02.1)."""
    layout = layout_for(workspace_root)
    blocked_dir = layout.path("blocked_dir")
    if blocked_dir.is_dir():
        for path in sorted(blocked_dir.glob("*.json")):
            if path.stem not in markers:
                path.unlink(missing_ok=True)
    for name, payload in sorted(markers.items()):
        write_blocked_doc(layout, name, payload)
    return sorted(markers)
