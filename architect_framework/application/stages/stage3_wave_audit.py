"""Post-wave workspace scope audit and baseline lifecycle helpers (SPEC_05 S05.6, SPEC_14 S14.8)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.stage3_envelope import out_of_scope, snapshot
from architect_framework.application.stages.stage3_page_structure import validate_page_structure
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import SecurityError

WAVE_BASELINE_SCHEMA = "aaf-wave-audit-baseline/v1"
WAVE_BLOCK_MARKER = "stage3-unauthorized-write"


def validate_page_blueprint_doc(
    page_path: str, content: str, page_class: str, *, slot: Mapping[str, Any] | None = None,
    asset_resolver: Any = None, control_prefix: str = "",
) -> dict[str, Any]:
    """Validate required template H2 headings, diagram blocks, and reference/placeholder hygiene (S17.3, S09.5)."""
    violations: list[str] = []
    struct_res = validate_page_structure(page_path, content, slot=slot, page_class=page_class, asset_resolver=asset_resolver)
    violations.extend(v.message for v in struct_res.violations)
    if (("view" in page_class and "overview" not in page_class) or "diagram" in page_class) and "```mermaid" not in content:
        violations.append("Required Mermaid diagram block missing for visual view/contract page.")
    for f_ref in (control_prefix, "SKILL.md", "domain-rules.md", "output-contract.md"):
        if f_ref and f_ref in content:
            violations.append(f"Forbidden internal reference leak detected: {f_ref}")
    if "{{EACH_" in content or "<PLACEHOLDER>" in content or "TODO: " in content:
        violations.append("Unresolved placeholder detected in authored page body.")
    return {
        "path": page_path, "page_class": page_class, "valid": not violations, "violations": violations,
        "line_count": len(content.splitlines()), "sections_present": list(struct_res.present_headings),
        "required_sections": list(struct_res.required_headings),
    }


def wave_audit_baseline_rel(layout: WorkspaceLayout) -> str:
    """Workspace-relative path of the Stage 3 wave audit baseline file under ``jobs_dir``."""
    return f"{layout.rel('jobs_dir')}/_audit/wave_baseline.json"


def wave_audit_baseline_path(workspace_root: Path | str) -> Path:
    """Absolute path of the Stage 3 wave audit baseline file under ``jobs_dir``."""
    return layout_for(workspace_root).path("jobs_dir") / "_audit" / "wave_baseline.json"


def wave_audit_ignore(workspace_root: Path | str, contracts_repo: Any | None = None) -> list[str]:
    """Return ``task_graph.audit_ignore`` entries plus wave audit baseline, hook journal, and lock paths."""
    layout = layout_for(workspace_root)
    raw = DispatchPlan(layout, contracts_repo).task_rules("wave")["task_graph"]["audit_ignore"]
    items = [str(x) for x in raw if isinstance(x, str) and x.strip()]
    for extra in (wave_audit_baseline_rel(layout), layout.rel("harness_events"), layout.rel("locks_dir")):
        if extra not in items:
            items.append(extra)
    return items


def _assert_safe_path(path: Path, root: Path) -> Path:
    try:
        return PathGuard.assert_within_root(path, root)
    except SecurityError as exc:
        if exc.code == "ERR-UNAUTHORIZED-WRITE":
            raise
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", str(exc)) from exc


def _safe_file(path: Path, root: Path) -> bool:
    _assert_safe_path(path, root)
    return path.is_file()


def _read_safe_json(path: Path, root: Path, label: str) -> Any:
    _assert_safe_path(path, root)
    if not path.is_file():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"{label} is not a regular file.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"{label} is unreadable: {exc}") from exc


def _collect_wave_scopes(layout: WorkspaceLayout, run_id: str, job_scopes: Sequence[str]) -> list[str]:
    scopes: list[str] = [str(s) for s in job_scopes]
    root = layout.workspace_root.resolve()
    jobs_dir = layout.path("jobs_dir")
    _assert_safe_path(jobs_dir, root)
    if jobs_dir.is_dir():
        for entry in sorted(jobs_dir.iterdir(), key=lambda p: p.name):
            if not (entry.is_dir() or entry.is_symlink() or getattr(entry, "is_junction", lambda: False)()):
                continue
            _assert_safe_path(entry, root)
            if not entry.is_dir():
                continue
            env_path = entry / "job_envelope.json"
            _assert_safe_path(env_path, root)
            if not env_path.exists():
                continue
            env = _read_safe_json(env_path, root, f"Job envelope {env_path}")
            if isinstance(env, Mapping) and (env.get("lease_ticket") or {}).get("run_id") == run_id and (not env.get("target_path") or env.get("target_path") in job_scopes):
                scopes.extend(s for s in (env.get("write_scopes") or ()) if isinstance(s, str) and s not in scopes)
    return list(dict.fromkeys(scopes))


def _file_prefix_digest(path: Path, root: Path, prefix_len: int | None = None) -> tuple[int, str]:
    _assert_safe_path(path, root)
    if not path.exists():
        return 0, hashlib.sha256(b"").hexdigest()
    if not path.is_file():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Runtime state file {path.name} is not a regular file.")
    raw = path.read_bytes()
    chunk = raw if prefix_len is None else raw[:prefix_len]
    return len(chunk), hashlib.sha256(chunk).hexdigest()


def _write_baseline(workspace_root: Path | str, payload: Mapping[str, Any]) -> Path:
    from architect_framework.application.stages.stage3_wave import write_wave_audit_baseline  # noqa: PLC0415

    return write_wave_audit_baseline(workspace_root, payload)


def _pub_key_hashes(layout: WorkspaceLayout) -> dict[str, str]:
    root = layout.workspace_root.resolve()
    pub_dir = layout.path("public_keys_dir")
    _assert_safe_path(pub_dir, root)
    out = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (sorted(pub_dir.glob("*.pub")) if pub_dir.is_dir() else ())
        if _safe_file(p, root)
    }
    for key in ("run_fsm_state", "stage_execution", "checkpoint", "traceability_graph"):
        p = layout.path(key)
        if _safe_file(p, root):
            out[layout.rel(key)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def build_wave_baseline(
    workspace_root: Path | str, *, run_id: str, job_id: str, scopes: Sequence[str], contracts_repo: Any | None = None, phase: str = "active",
) -> dict[str, Any]:
    """Capture the post-dispatch workspace snapshot and exact declared scopes for wave audit."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    ignore = wave_audit_ignore(root, contracts_repo)
    snap = snapshot(root, ignore)
    events_size, events_sha = _file_prefix_digest(layout.path("events"), root)
    return {
        "schema_version": WAVE_BASELINE_SCHEMA, "active": True, "phase": phase, "run_id": run_id, "job_id": job_id,
        "scopes": _collect_wave_scopes(layout, run_id, scopes), "audit_ignore": ignore,
        "snapshot": {rel: [stat[0], stat[1]] for rel, stat in sorted(snap.items())},
        "events_rel": layout.rel("events"), "events_size": events_size, "events_sha256": events_sha,
        "pub_key_hashes": _pub_key_hashes(layout), "blocked_stray": [],
    }


def capture_wave_audit_baseline(
    workspace_root: Path | str, *, run_id: str, job_id: str, scopes: Sequence[str], contracts_repo: Any | None = None, phase: str = "active",
) -> Path:
    """Capture and persist the active Stage 3 wave audit baseline via the ``jobs_dir`` single writer."""
    baseline = build_wave_baseline(workspace_root, run_id=run_id, job_id=job_id, scopes=scopes, contracts_repo=contracts_repo, phase=phase)
    return _write_baseline(workspace_root, baseline)


def has_wave_baseline_entry(workspace_root: Path | str) -> bool:
    """True when a wave audit baseline file (or unsafe link/junction on its path) exists on disk."""
    root = Path(workspace_root).resolve()
    path = wave_audit_baseline_path(root)
    try:
        _assert_safe_path(path, root)
    except SecurityError:
        return True
    return path.exists()


def load_wave_baseline(workspace_root: Path | str) -> dict[str, Any] | None:
    """Load and strictly validate ``wave_baseline.json``; fail closed with ``ERR-UNAUTHORIZED-WRITE`` if tampered."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    path = wave_audit_baseline_path(root)
    rel = wave_audit_baseline_rel(layout)
    try:
        _assert_safe_path(path, root)
    except SecurityError as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wave audit baseline {rel} failed path safety check: {exc}") from exc
    if not path.exists():
        return None
    data = _read_safe_json(path, root, f"Wave audit baseline {rel}")
    if not isinstance(data, dict) or data.get("schema_version") != WAVE_BASELINE_SCHEMA:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wave audit baseline {rel} has invalid schema_version.")
    snap, scopes, ignore = data.get("snapshot"), data.get("scopes"), data.get("audit_ignore")
    if not (isinstance(snap, dict) and isinstance(scopes, list) and all(isinstance(s, str) for s in scopes) and isinstance(ignore, list) and all(isinstance(i, str) for i in ignore)):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wave audit baseline {rel} has invalid structure.")
    for k, v in snap.items():
        if not isinstance(k, str) or not isinstance(v, list) or len(v) != 2 or not all(isinstance(n, int) and not isinstance(n, bool) for n in v):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wave audit baseline {rel} has malformed snapshot entry for {k!r}.")
    return data


def retire_wave_baseline(workspace_root: Path | str) -> None:
    """Mark any active wave audit baseline inactive once Stage 3 finishes without stray writes."""
    baseline = load_wave_baseline(workspace_root)
    if baseline is not None and baseline.get("active"):
        _write_baseline(workspace_root, {**baseline, "active": False, "phase": "retired", "blocked_stray": []})


def mark_wave_baseline_phase(workspace_root: Path | str, phase: str) -> None:
    """Record the active wave baseline's internal runtime phase (e.g. ``preparing``)."""
    baseline = load_wave_baseline(workspace_root)
    if baseline is not None and baseline.get("active") and baseline.get("phase") != phase:
        _write_baseline(workspace_root, {**baseline, "phase": phase})


def _record_stat(target: dict[str, tuple[int, int]], rel: str, path: Path) -> None:
    st = path.stat()
    target[rel] = (st.st_size, st.st_mtime_ns)


def _active_run_id(layout: WorkspaceLayout, run_id: str | None) -> str:
    if run_id:
        return str(run_id)
    pipe_path = layout.path("pipeline_state")
    if not _safe_file(pipe_path, layout.workspace_root):
        return ""
    doc = read_state_json(pipe_path, "run_state")
    return str(doc.get("run_id") or "") if isinstance(doc, Mapping) else ""


def _has_active_wave_job(layout: WorkspaceLayout, run_id: str) -> bool:
    root = layout.workspace_root
    jobs_dir = layout.path("jobs_dir")
    _assert_safe_path(jobs_dir, root)
    if jobs_dir.is_dir():
        for jf in sorted(jobs_dir.glob("*.json")):
            doc = _read_safe_json(jf, root, f"Job record {jf.name}")
            if isinstance(doc, Mapping) and str(doc.get("kind") or "") == "wave" and (not run_id or str(doc.get("run_id") or "") == run_id):
                return True
    lease_path = layout.path("lease_store")
    if _safe_file(lease_path, root):
        raw = _read_safe_json(lease_path, root, f"Lease store {lease_path.name}")
        leases = raw.get("leases") if isinstance(raw, Mapping) else None
        if isinstance(leases, Mapping):
            return any(
                str(k).startswith("wave:") and isinstance(v, Mapping) and (not run_id or str(v.get("run_id") or "") == run_id)
                for k, v in leases.items()
            )
    return False


def _safe_job_name_if_valid(job_id: str) -> str | None:
    safe = job_id.replace(":", "_").replace("/", "_").replace("\\", "_")
    return None if (not safe or ".." in safe or "\x00" in job_id) else safe


def runtime_complete_snapshot(workspace_root: Path | str, job_id: str) -> dict[str, tuple[int, int]]:
    """Snapshot only the runtime-owned files mutated during ``complete_job_in_order``."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    keys = [layout.rel("commit_journal"), layout.rel("events"), layout.rel("lease_store")]
    safe = _safe_job_name_if_valid(job_id)
    if safe:
        keys.append(layout.rel("job_file", name=safe))
    seen: dict[str, tuple[int, int]] = {}
    for rel in keys:
        p = root / rel
        if _safe_file(p, root):
            _record_stat(seen, rel, p)
    for dir_key in ("receipts_dir", "revisions_dir"):
        dir_path = layout.path(dir_key)
        _assert_safe_path(dir_path, root)
        if dir_path.is_dir():
            for folder, dirs, files in os.walk(dir_path):
                for d in dirs:
                    _assert_safe_path(Path(folder) / d, root)
                for name in files:
                    child = Path(folder) / name
                    if _safe_file(child, root):
                        _record_stat(seen, child.relative_to(root).as_posix(), child)
    return seen


def reconcile_runtime_complete(workspace_root: Path | str, pre_snapshot: Mapping[str, tuple[int, int]], job_id: str) -> None:
    """Reconcile only legitimate runtime files written during a successful ``architect_job_complete``."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        if job_id.startswith("wave:"):
            state = "missing" if baseline is None else "inactive"
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wave audit baseline {wave_audit_baseline_rel(layout)} is {state} while completing wave job {job_id}.")
        return
    post = runtime_complete_snapshot(root, job_id)
    snap = dict(baseline["snapshot"])
    events_rel = layout.rel("events")
    updated_events_meta: tuple[int, str] | None = None
    changed = False
    for rel, stat in post.items():
        if pre_snapshot.get(rel) == stat:
            continue
        if rel == events_rel:
            events_path = layout.path("events")
            if not _valid_events_tail(events_path, baseline, allowed_events={"revision", "job_dispatched", "job_completed"}, root=root):
                continue
            raw = events_path.read_bytes()
            updated_events_meta = (len(raw), hashlib.sha256(raw).hexdigest())
        snap[rel] = [stat[0], stat[1]]
        changed = True
    if not changed:
        return
    updated = {**baseline, "snapshot": snap}
    if updated_events_meta is not None:
        updated["events_size"], updated["events_sha256"] = updated_events_meta
    _write_baseline(root, updated)


def _valid_events_tail(
    events_path: Path, baseline: Mapping[str, Any], *, allowed_events: set[str], require_stage3_start: bool = False, root: Path | None = None,
) -> bool:
    check_root = root.resolve() if root is not None else events_path.parent.resolve()
    if not _safe_file(events_path, check_root):
        return False
    raw = events_path.read_bytes()
    prev_size = int(baseline.get("events_size") or 0)
    prev_sha = str(baseline.get("events_sha256") or "")
    if len(raw) < prev_size or hashlib.sha256(raw[:prev_size]).hexdigest() != prev_sha:
        return False
    if len(raw) == prev_size:
        return True
    try:
        tail_text = raw[prev_size:].decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Events log {events_path.name} is unreadable: {exc}") from exc
    run_id = str(baseline.get("run_id") or "")
    for line in tail_text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Events log {events_path.name} has corrupt entry: {exc}") from exc
        if not isinstance(row, Mapping) or str(row.get("run_id") or "") != run_id:
            return False
        ev = str(row.get("event") or "")
        if ev not in allowed_events:
            return False
        if require_stage3_start and ev == "stage_started" and row.get("stage") != "stage3":
            return False
        if ev == "state_transition" and row.get("to") != "BLOCKED_NEEDS_HUMAN":
            return False
    return True


def _reconcile_events_for_step(layout: WorkspaceLayout, baseline: Mapping[str, Any], effective_before: dict[str, tuple[int, int]]) -> None:
    events_path = layout.path("events")
    blocked_mode = bool(baseline.get("blocked_stray"))
    allowed = {"stage_started", "stage_ended", "state_transition", "control", "job_dispatched", "job_completed"} if blocked_mode else {"stage_started", "job_dispatched", "job_completed"}
    if _valid_events_tail(events_path, baseline, allowed_events=allowed, require_stage3_start=not blocked_mode, root=layout.workspace_root):
        _record_stat(effective_before, layout.rel("events"), events_path)


def _reconcile_block_artifacts_for_rerun(layout: WorkspaceLayout, baseline: Mapping[str, Any], effective_before: dict[str, tuple[int, int]]) -> None:
    root = layout.workspace_root
    run_id = str(baseline.get("run_id") or "")
    marker_path = layout.path("blocked_marker", name=WAVE_BLOCK_MARKER)
    if _safe_file(marker_path, root):
        doc = read_state_json(marker_path, "blocked_marker")
        if isinstance(doc, Mapping) and doc.get("code") == "ERR-UNAUTHORIZED-WRITE":
            _record_stat(effective_before, layout.rel("blocked_marker", name=WAVE_BLOCK_MARKER), marker_path)
    exec_path = layout.path("stage_execution")
    if _safe_file(exec_path, root):
        rec = read_state_json(exec_path, "execution_record")
        if isinstance(rec, Mapping) and str(rec.get("run_id") or "") == run_id and rec.get("stage") == "stage3":
            _record_stat(effective_before, layout.rel("stage_execution"), exec_path)
    pipe_path = layout.path("pipeline_state")
    pipe_doc = read_state_json(pipe_path, "run_state") if _safe_file(pipe_path, root) else None
    pipe_ok = isinstance(pipe_doc, Mapping) and str(pipe_doc.get("run_id") or "") == run_id and (pipe_doc.get("state") or pipe_doc.get("current_state")) == "BLOCKED_NEEDS_HUMAN"
    if pipe_ok:
        _record_stat(effective_before, layout.rel("pipeline_state"), pipe_path)
        fsm_path = layout.path("run_fsm_state")
        if _safe_file(fsm_path, root):
            fsm_doc = read_state_json(fsm_path, "run_state")
            if isinstance(fsm_doc, Mapping) and fsm_doc.get("current_state") == "BLOCKED_NEEDS_HUMAN" and fsm_doc.get("projection_of") == pipe_path.name:
                _record_stat(effective_before, layout.rel("run_fsm_state"), fsm_path)
        idx_path = layout.path("run_index")
        if _safe_file(idx_path, root):
            from architect_framework.application.run_identity import RunIndex  # noqa: PLC0415

            entry = RunIndex.for_layout(layout).entry(run_id)
            if isinstance(entry, Mapping) and entry.get("state") == "BLOCKED_NEEDS_HUMAN":
                _record_stat(effective_before, layout.rel("run_index"), idx_path)


def audit_active_wave(
    workspace_root: Path | str, *, contracts_repo: Any | None = None, step_context: bool = False, run_id: str | None = None,
) -> list[str]:
    """Compare current workspace state against the persisted active wave baseline using ``out_of_scope``."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    baseline = load_wave_baseline(root)
    if baseline is None:
        if _has_active_wave_job(layout, _active_run_id(layout, run_id)):
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Wave audit baseline {wave_audit_baseline_rel(layout)} is missing after wave job lease.")
        return []
    if not baseline.get("active"):
        return []
    effective_before: dict[str, tuple[int, int]] = {rel: (int(val[0]), int(val[1])) for rel, val in baseline["snapshot"].items()}
    for rel, expected_sha in (baseline.get("pub_key_hashes") or {}).items():
        pub_path = root / rel
        if _safe_file(pub_path, root) and hashlib.sha256(pub_path.read_bytes()).hexdigest() == expected_sha:
            _record_stat(effective_before, rel, pub_path)
    if step_context:
        _reconcile_events_for_step(layout, baseline, effective_before)
        if baseline.get("blocked_stray"):
            _reconcile_block_artifacts_for_rerun(layout, baseline, effective_before)
    ignore = list(baseline.get("audit_ignore") or wave_audit_ignore(root, contracts_repo))
    return out_of_scope(root, effective_before, list(baseline["scopes"]), ignore)


def block_for_unauthorized_writes(
    workspace_root: Path | str, stage_execution: Any, stray: Sequence[str], *, reason_override: str | None = None,
) -> dict[str, Any]:
    """Persist ``stage3-unauthorized-write`` blocked marker and return a fail-closed Stage 3 BLOCKED result."""
    layout = layout_for(workspace_root)
    paths = [str(p) for p in stray]
    reason = reason_override or f"Unauthorized write outside declared wave scopes: {', '.join(paths)}"
    artifact = paths[0] if paths else wave_audit_baseline_rel(layout)
    marker = {
        "stage": "stage3", "status": "BLOCKED", "code": "ERR-UNAUTHORIZED-WRITE", "reason": reason,
        "artifact": artifact, "stray_paths": paths, "resume_state": "STAGE3_WAVE_AUTHORING",
    }
    stage_execution.write_blocked_marker(WAVE_BLOCK_MARKER, marker)
    if reason_override is None and (baseline := load_wave_baseline(workspace_root)) is not None:
        _write_baseline(workspace_root, {**baseline, "blocked_stray": paths})
    return {"status": "BLOCKED", "advance_allowed": False, "code": "ERR-UNAUTHORIZED-WRITE", "blocked_reason": reason, "fsm_event": "BLOCKED", "stray_paths": paths}


def check_stage3_wave_audit(
    workspace_root: Path | str, stage_execution: Any, contracts_repo: Any | None = None, *, step_context: bool = True, run_id: str | None = None,
) -> dict[str, Any] | None:
    """Run post-wave scope audit; return a fail-closed BLOCKED dict naming stray paths, or None if clean."""
    try:
        stray = audit_active_wave(workspace_root, contracts_repo=contracts_repo, step_context=step_context, run_id=run_id)
    except SecurityError as exc:
        return block_for_unauthorized_writes(workspace_root, stage_execution, [], reason_override=str(exc))
    return None if not stray else block_for_unauthorized_writes(workspace_root, stage_execution, stray)


def audit_wave_scopes_for_jobs(
    workspace_root: Path | str, write_scopes: Sequence[str], before: Mapping[str, tuple[int, int]], ignore: Sequence[str],
) -> None:
    """Direct ``Stage3WaveAuthoringService.audit_write_scopes`` check using ``out_of_scope`` (S05.6)."""
    stray = out_of_scope(workspace_root, before, list(write_scopes), list(ignore))
    if stray:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"workers wrote outside their declared write scopes: {stray}")


def reconcile_and_audit_wave_complete(tools: Any, pre_snapshot: Mapping[str, tuple[int, int]], job_id: str) -> dict[str, Any] | None:
    """Reconcile Step-9 runtime mutations, then audit wave scopes and block if stray writes exist."""
    from architect_framework.application.fsm.blocked_resolution import record_blocked_transition  # noqa: PLC0415

    try:
        reconcile_runtime_complete(tools.workspace_root, pre_snapshot, job_id)
    except SecurityError as exc:
        blocked = block_for_unauthorized_writes(tools.workspace_root, tools.stage_execution, [], reason_override=str(exc))
    else:
        if not job_id.startswith("wave:"):
            return None
        blocked = check_stage3_wave_audit(tools.workspace_root, tools.stage_execution, tools.contracts_repo, step_context=False, run_id=tools.fsm.ensure_run_id())
    if blocked is None:
        return None
    stray = list(blocked.get("stray_paths") or [])
    artifact = stray[0] if stray else wave_audit_baseline_rel(layout_for(tools.workspace_root))
    record_blocked_transition(tools.fsm, tools.contracts_repo, reason=blocked["blocked_reason"], code=blocked["code"], stage="stage3", current_state=tools.fsm.current_state, artifact=artifact)
    return tools.run_service.blocked_result(reason=blocked["blocked_reason"], code=blocked["code"], stage="stage3", artifact=artifact, extra={"stray_paths": stray})


__all__ = [
    "WAVE_BASELINE_SCHEMA", "WAVE_BLOCK_MARKER", "audit_active_wave", "audit_wave_scopes_for_jobs", "block_for_unauthorized_writes",
    "build_wave_baseline", "capture_wave_audit_baseline", "check_stage3_wave_audit", "has_wave_baseline_entry", "load_wave_baseline",
    "mark_wave_baseline_phase", "reconcile_and_audit_wave_complete", "reconcile_runtime_complete", "retire_wave_baseline",
    "runtime_complete_snapshot", "validate_page_blueprint_doc", "wave_audit_baseline_path", "wave_audit_baseline_rel", "wave_audit_ignore",
]
