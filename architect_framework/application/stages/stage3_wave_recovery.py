"""Crash-recovery reconciliation for active Stage 3 wave audit baselines (S05.6, S12.1 #8)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.documents.revisions import digest_of
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.stages.display_projections import CHECKPOINT_SCHEMA, GRAPH_SCHEMA
from architect_framework.application.stages.stage3_pointer_prompt import safe_job_name
from architect_framework.application.stages.stage3_wave import write_wave_audit_baseline
from architect_framework.application.stages.stage3_wave_audit import (
    _valid_events_tail,
    has_wave_baseline_entry,
    load_wave_baseline,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SecurityError
from architect_framework.domain.models.interaction import REQUEST_VERSION, STATUS_VERSION

_LOG = logging.getLogger(__name__)
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
_REBUILT_RUNTIME_KEYS: Mapping[str, str] = {
    "lease_store": "lease_store",
    "run_fsm_state": "run_fsm_state",
    "stage_execution": "stage_execution",
    "checkpoint": "checkpoint",
    "traceability_graph": "traceability_graph",
}


def _is_link_or_junction(path: Path) -> bool:
    return bool(path.is_symlink() or getattr(path, "is_junction", lambda: False)())


def _matches_utf8_digest(path: Path, expected_digest: str) -> bool:
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _LOG.warning("Wave recovery skipped unreadable file %s (%s)", path, exc)
        return False
    return digest_of(text) == expected_digest or digest_of(text.replace("\r\n", "\n")) == expected_digest


def _read_journal_entries(journal_path: Path) -> list[Mapping[str, Any]]:
    if _is_link_or_junction(journal_path):
        raise corrupt_error(journal_path, "commit_journal", "symlink or junction is not allowed")
    if not journal_path.exists():
        return []
    if not journal_path.is_file():
        raise corrupt_error(journal_path, "commit_journal", "not a regular file")
    try:
        lines = journal_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise corrupt_error(journal_path, "commit_journal", str(exc)) from exc
    entries: list[Mapping[str, Any]] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise corrupt_error(journal_path, "commit_journal", str(exc)) from exc
        if not isinstance(row, Mapping):
            raise corrupt_error(journal_path, "commit_journal", "journal line is not a JSON object")
        entries.append(row)
    return entries


def reconcile_wave_baseline_after_recovery(run_service: Any, *, journal_recovered: bool) -> None:
    """Reconcile strictly verified runtime-owned files in an active wave baseline after a mid-Stage-3 crash."""
    root = Path(run_service.workspace_root).resolve()
    layout = run_service.layout
    if run_service.fsm.current_state != "STAGE3_WAVE_AUTHORING" or not has_wave_baseline_entry(root):
        return
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        return
    run_id, job_id = str(baseline.get("run_id") or ""), str(baseline.get("job_id") or "")
    phase, scopes = str(baseline.get("phase") or "active"), set(baseline.get("scopes") or ())
    snap, changed, events_meta = dict(baseline["snapshot"]), False, None

    def sync(rel: str) -> None:
        nonlocal changed
        p = root / rel
        PathGuard.assert_within_root(p, root)
        if p.is_file():
            st = [p.stat().st_size, p.stat().st_mtime_ns]
            if snap.get(rel) != st:
                snap[rel] = st
                changed = True

    def sync_job_and_lease() -> None:
        lp = layout.path("lease_store")
        if lp.is_file() and isinstance((ld := read_state_json(lp, "leases")), Mapping) and isinstance(ld.get("leases"), Mapping):
            sync(layout.rel("lease_store"))
        if job_id:
            jr_rel = layout.rel("job_file", name=safe_job_name(job_id))
            jp = root / jr_rel
            if jp.is_file() and isinstance((jd := read_state_json(jp, "job_record")), Mapping) and jd.get("run_id") == run_id:
                sync(jr_rel)

    if phase in {"leasing", "preparing"}:
        sync_job_and_lease()
        for key, schema in (("checkpoint", CHECKPOINT_SCHEMA), ("traceability_graph", GRAPH_SCHEMA)):
            p = layout.path(key)
            if p.is_file() and isinstance((doc := read_state_json(p, key)), Mapping) and doc.get("schema_version") == schema:
                sync(layout.rel(key))
        if phase == "preparing":
            wd, jd = layout.path("waves_dir"), layout.path("jobs_dir")
            if wd.is_dir() and not _is_link_or_junction(wd):
                for wf in sorted(wd.glob("*.json")):
                    if not wf.is_file() or _is_link_or_junction(wf):
                        continue
                    wdoc = read_state_json(wf, "wave_plan")
                    if (
                        isinstance(wdoc, Mapping)
                        and isinstance(wdoc.get("batch_id"), str)
                        and wdoc["batch_id"] == wf.stem
                        and (isinstance(wdoc.get("pages"), list) or isinstance(wdoc.get("jobs"), list))
                    ):
                        sync(wf.relative_to(root).as_posix())
            if jd.is_dir():
                for sub in sorted(jd.iterdir(), key=lambda p: p.name):
                    env_p = sub / "job_envelope.json"
                    if sub.is_dir() and not sub.is_symlink() and env_p.is_file() and not env_p.is_symlink():
                        env_doc = read_state_json(env_p, "job_envelope")
                        if isinstance(env_doc, Mapping) and (env_doc.get("lease_ticket") or {}).get("run_id") == run_id:
                            sync(env_p.relative_to(root).as_posix())
                            task_p = sub / "task_envelope.json"
                            if task_p.is_file() and not task_p.is_symlink():
                                sync(task_p.relative_to(root).as_posix())
        ep = layout.path("events")
        if ep.is_file() and _valid_events_tail(ep, baseline, allowed_events={"stage_started", "stage_ended", "revision", "job_dispatched", "job_completed"}, root=root):
            raw = ep.read_bytes()
            events_meta = (len(raw), hashlib.sha256(raw).hexdigest())
            sync(layout.rel("events"))
    else:
        jp = layout.path("commit_journal")
        entries = _read_journal_entries(jp)
        committed_keys = {str(e["idempotency_key"]) for e in entries if e.get("event") == "COMMITTED" and e.get("idempotency_key")}
        wave_journal = journal_recovered or any(
            (set(e.get("files") or ()) | set(e.get("committed_files") or ())) & scopes for e in entries
        )
        if wave_journal:
            if jp.is_file():
                sync(layout.rel("commit_journal"))
            sync_job_and_lease()
            rd = layout.path("receipts_dir")
            if rd.is_dir():
                for rf in sorted(rd.glob("*.json")):
                    if rf.is_file() and not rf.is_symlink() and isinstance((rdoc := read_state_json(rf, "receipt")), Mapping):
                        if rdoc.get("idempotency_key") in committed_keys or rdoc.get("job_id") == job_id:
                            sync(rf.relative_to(root).as_posix())
            rvd = layout.path("revisions_dir")
            blobs_dir = rvd / "blobs"
            if rvd.is_dir() and not _is_link_or_junction(rvd) and blobs_dir.is_dir() and not _is_link_or_junction(blobs_dir):
                for rvf in sorted(rvd.glob("*.json")):
                    if not rvf.is_file() or _is_link_or_junction(rvf):
                        continue
                    rvdoc = read_state_json(rvf, "revision")
                    if not isinstance(rvdoc, Mapping):
                        continue
                    rev_id, page_rel, digest = rvdoc.get("revision_id"), rvdoc.get("path"), rvdoc.get("content_digest")
                    if (
                        not isinstance(rev_id, str)
                        or not rev_id
                        or not isinstance(page_rel, str)
                        or page_rel not in scopes
                        or not isinstance(digest, str)
                        or _SHA256_HEX.fullmatch(digest) is None
                    ):
                        continue
                    blob = blobs_dir / digest
                    PathGuard.assert_within_root(blob, blobs_dir)
                    if not blob.is_file() or _is_link_or_junction(blob):
                        continue
                    page_path = root / page_rel
                    PathGuard.assert_within_root(page_path, root)
                    if not page_path.is_file() or _is_link_or_junction(page_path):
                        continue
                    if _matches_utf8_digest(blob, digest) and _matches_utf8_digest(page_path, digest):
                        sync(rvf.relative_to(root).as_posix())
                        sync(blob.relative_to(root).as_posix())
        ep = layout.path("events")
        if ep.is_file() and _valid_events_tail(ep, baseline, allowed_events={"revision", "stage_started", "stage_ended", "job_dispatched", "job_completed"}, root=root):
            raw = ep.read_bytes()
            events_meta = (len(raw), hashlib.sha256(raw).hexdigest())
            sync(layout.rel("events"))
    seal = getattr(run_service, "state_seal", None)
    rotation = getattr(seal, "last_lock_rotation", None)
    if isinstance(rotation, Mapping):
        lock_rel = layout.rel("run_lock")
        if snap.get(lock_rel) == rotation.get("pre_lock_stat"):
            target = rotation.get("lock_file")
            if isinstance(target, Path) and target.is_file() and not _is_link_or_junction(target):
                sync(target.resolve().relative_to(root).as_posix())
        seal.last_lock_rotation = None
    if changed:
        updated = {**baseline, "snapshot": snap}
        if events_meta is not None:
            updated["events_size"], updated["events_sha256"] = events_meta
        write_wave_audit_baseline(root, updated)


def reconcile_wave_baseline_after_repair(
    workspace_root: Path | str,
    *,
    quarantined_paths: Sequence[str],
    rebuilt_kinds: Sequence[str],
) -> None:
    """Reconcile strictly verified quarantine moves and rebuilt runtime files in an active wave baseline (S05.6, S08.7)."""
    root = Path(workspace_root).resolve()
    if not has_wave_baseline_entry(root):
        return
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        return
    layout = layout_for(root)
    quarantine_root = layout.aaf_dir / "quarantine"
    snap = dict(baseline["snapshot"])
    changed = False

    def _sync_verified(path: Path, anchor: Path, rel_override: str | None = None) -> None:
        nonlocal changed
        resolved = PathGuard.assert_within_root(path, anchor)
        if _is_link_or_junction(path) or _is_link_or_junction(resolved) or not resolved.is_file():
            return
        rel = rel_override if rel_override is not None else resolved.relative_to(root).as_posix()
        st = [resolved.stat().st_size, resolved.stat().st_mtime_ns]
        if snap.get(rel) != st:
            snap[rel] = st
            changed = True

    for rel in quarantined_paths:
        if not isinstance(rel, str) or not rel.strip():
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid quarantine path for wave baseline reconciliation: {rel!r}")
        _sync_verified(root / rel, quarantine_root)

    for kind in rebuilt_kinds:
        layout_key = _REBUILT_RUNTIME_KEYS.get(str(kind))
        if layout_key is None:
            continue
        rel = layout.rel(layout_key)
        _sync_verified(root / rel, root, rel_override=rel)

    if changed:
        write_wave_audit_baseline(root, {**baseline, "snapshot": snap})


def reconcile_idempotency_receipt_in_wave_baseline(workspace_root: Path | str, receipt_path: Path) -> None:
    """Record a runtime-owned idempotency receipt in an active Stage 3 wave baseline (S05.6, S12.1 #7)."""
    root = Path(workspace_root).resolve()
    if not has_wave_baseline_entry(root):
        return
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        return
    layout = layout_for(root)
    receipts_root = layout.path("receipts_dir")
    resolved = PathGuard.assert_within_root(receipt_path, receipts_root)
    if _is_link_or_junction(receipt_path) or _is_link_or_junction(resolved) or not resolved.is_file():
        return
    rel = resolved.relative_to(root).as_posix()
    st = [resolved.stat().st_size, resolved.stat().st_mtime_ns]
    snap = dict(baseline["snapshot"])
    if snap.get(rel) != st:
        snap[rel] = st
        write_wave_audit_baseline(root, {**baseline, "snapshot": snap})


def capture_interaction_requests_state(workspace_root: Path | str) -> tuple[tuple[int, int] | None, str]:
    """Capture ``interaction_requests`` stat and SHA-256 digest immediately before rework proposal persistence."""
    root = Path(workspace_root).resolve()
    req_path = PathGuard.assert_within_root(layout_for(root).path("interaction_requests"), root)
    if _is_link_or_junction(req_path) or _is_link_or_junction(req_path.parent):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Interaction requests path {req_path.name} is a symlink or junction.")
    if not req_path.exists():
        return None, hashlib.sha256(b"").hexdigest()
    if not req_path.is_file():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Interaction requests path {req_path.name} is not a regular file.")
    raw = req_path.read_bytes()
    st = req_path.stat()
    return (st.st_size, st.st_mtime_ns), hashlib.sha256(raw).hexdigest()


def _verified_proposal_stat(
    root: Path, prop_dir: Path, blobs_dir: Path, scopes: set[str], item: Mapping[str, Any]
) -> tuple[str, list[int], str] | None:
    prop_id, rel_page = str(item.get("proposal_id") or ""), str(item.get("path") or "")
    if not prop_id or rel_page not in scopes or _is_link_or_junction(prop_dir):
        return None
    prop_path = PathGuard.assert_within_root(prop_dir / f"{prop_id}.json", prop_dir)
    if _is_link_or_junction(prop_path) or not prop_path.is_file():
        return None
    doc = read_state_json(prop_path, "proposal")
    if not isinstance(doc, Mapping) or doc.get("proposal_id") != prop_id or doc.get("path") != rel_page or doc.get("state") != "open":
        return None
    digest = doc.get("content_digest")
    if not isinstance(digest, str) or _SHA256_HEX.fullmatch(digest) is None:
        return None
    blob = PathGuard.assert_within_root(blobs_dir / digest, blobs_dir)
    if _is_link_or_junction(blobs_dir) or _is_link_or_junction(blob) or not blob.is_file() or not _matches_utf8_digest(blob, digest):
        return None
    st = prop_path.stat()
    return prop_path.relative_to(root).as_posix(), [st.st_size, st.st_mtime_ns], f"proposal_conflict:{prop_id}"


def _verified_requests_tail_stat(
    root: Path,
    layout: Any,
    baseline: Mapping[str, Any],
    interaction_requests: Sequence[Mapping[str, Any]],
    expected_qids: set[str],
    pre_requests_stat: tuple[int, int] | None,
    pre_requests_sha256: str,
) -> tuple[str, list[int]] | None:
    req_rel = layout.rel("interaction_requests")
    baseline_stat = baseline["snapshot"].get(req_rel)
    pre_list = [pre_requests_stat[0], pre_requests_stat[1]] if pre_requests_stat is not None else None
    if pre_list != baseline_stat:
        return None
    req_path = PathGuard.assert_within_root(layout.path("interaction_requests"), root)
    if _is_link_or_junction(req_path) or _is_link_or_junction(req_path.parent) or not req_path.is_file():
        return None
    raw = req_path.read_bytes()
    pre_size = pre_requests_stat[0] if pre_requests_stat is not None else 0
    if len(raw) <= pre_size or (pre_requests_sha256 and hashlib.sha256(raw[:pre_size]).hexdigest() != pre_requests_sha256):
        return None
    try:
        tail_text = raw[pre_size:].decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Interaction requests log {req_path.name} is unreadable: {exc}") from exc
    run_id = str(baseline.get("run_id") or "")
    expected_req_ids = {str(r.get("request_id") or "") for r in interaction_requests if r.get("request_id")}
    seen_req_ids: set[str] = set()
    for line in tail_text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Interaction requests log {req_path.name} has corrupt entry: {exc}") from exc
        if not isinstance(row, Mapping):
            return None
        schema = row.get("schema_version")
        if schema == REQUEST_VERSION:
            rid = str(row.get("request_id") or "")
            if (
                rid not in expected_req_ids
                or (run_id and str(row.get("run_id") or "") != run_id)
                or row.get("question_id") not in expected_qids
                or row.get("type") != "SELECTION"
                or row.get("status") != "OPEN"
            ):
                return None
            seen_req_ids.add(rid)
        elif not (schema == STATUS_VERSION and row.get("status") == "SUPERSEDED"):
            return None
    if not expected_req_ids or seen_req_ids != expected_req_ids:
        return None
    st = req_path.stat()
    return req_rel, [st.st_size, st.st_mtime_ns]


def reconcile_rework_artifacts_in_wave_baseline(
    workspace_root: Path | str,
    *,
    proposals: Sequence[Mapping[str, Any]],
    interaction_requests: Sequence[Mapping[str, Any]],
    pre_requests_stat: tuple[int, int] | None = None,
    pre_requests_sha256: str = "",
) -> None:
    """Verify and reconcile runtime rework proposals and appended interaction requests into an active wave baseline (S05.6, S09.3)."""
    if not proposals and not interaction_requests:
        return
    root = Path(workspace_root).resolve()
    if not has_wave_baseline_entry(root):
        return
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        return
    layout = layout_for(root)
    prop_dir = PathGuard.assert_within_root(layout.path("proposals_dir"), root)
    blobs_dir = PathGuard.assert_within_root(layout.path("revisions_dir") / "blobs", root)
    scopes = set(baseline.get("scopes") or ())
    snap = dict(baseline["snapshot"])
    changed = False
    expected_qids: set[str] = set()
    for item in proposals:
        verified = _verified_proposal_stat(root, prop_dir, blobs_dir, scopes, item)
        if verified is None:
            continue
        rel, st, qid = verified
        expected_qids.add(qid)
        if snap.get(rel) != st:
            snap[rel] = st
            changed = True
    if interaction_requests:
        verified_req = _verified_requests_tail_stat(
            root, layout, baseline, interaction_requests, expected_qids, pre_requests_stat, pre_requests_sha256
        )
        if verified_req is not None and snap.get(verified_req[0]) != verified_req[1]:
            snap[verified_req[0]] = verified_req[1]
            changed = True
    if changed:
        write_wave_audit_baseline(root, {**baseline, "snapshot": snap})


def reconcile_proposal_resolution_in_wave_baseline(
    workspace_root: Path | str, *, proposal_id: str, page_path: str
) -> None:
    """Reconcile runtime files mutated by ``proposal_conflict:*`` resolution into an active wave baseline."""
    root = Path(workspace_root).resolve()
    if not has_wave_baseline_entry(root):
        return
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        return
    layout = layout_for(root)
    snap, changed, events_meta = dict(baseline["snapshot"]), False, None

    def _sync(path: Path, anchor: Path) -> None:
        nonlocal changed
        resolved = PathGuard.assert_within_root(path, anchor)
        if _is_link_or_junction(path) or _is_link_or_junction(resolved):
            return
        rel = resolved.relative_to(root).as_posix()
        if not resolved.is_file():
            if rel in snap:
                snap.pop(rel, None)
                changed = True
            return
        st = [resolved.stat().st_size, resolved.stat().st_mtime_ns]
        if snap.get(rel) != st:
            snap[rel] = st
            changed = True

    prop_path = layout.path("proposals_dir") / f"{proposal_id}.json"
    doc = read_state_json(prop_path, "proposal") if prop_path.is_file() else None
    if isinstance(doc, Mapping) and doc.get("path") == page_path and doc.get("state") in ("applied", "rejected"):
        _sync(prop_path, layout.path("proposals_dir"))
    _sync(layout.path("interaction_answers"), layout.aaf_dir)
    _sync(layout.path("source_facts"), layout.aaf_dir)
    _sync(layout.path("repair_state"), layout.aaf_dir)
    _sync(layout.path("stage_execution"), layout.aaf_dir)
    revs_dir = PathGuard.assert_within_root(layout.path("revisions_dir"), root)
    if revs_dir.is_dir():
        for rfile in revs_dir.rglob("*"):
            if rfile.is_file() and not _is_link_or_junction(rfile):
                _sync(rfile, revs_dir)
    ep = layout.path("events")
    if ep.is_file() and _valid_events_tail(ep, baseline, allowed_events={"revision", "state_transition", "job_dispatched", "job_completed"}, root=root):
        raw = ep.read_bytes()
        events_meta = (len(raw), hashlib.sha256(raw).hexdigest())
        _sync(ep, layout.aaf_dir)
    if changed or events_meta is not None:
        updated = {**baseline, "snapshot": snap}
        if events_meta is not None:
            updated["events_size"], updated["events_sha256"] = events_meta
        write_wave_audit_baseline(root, updated)


__all__ = [
    "capture_interaction_requests_state",
    "reconcile_idempotency_receipt_in_wave_baseline",
    "reconcile_proposal_resolution_in_wave_baseline",
    "reconcile_rework_artifacts_in_wave_baseline",
    "reconcile_wave_baseline_after_recovery",
    "reconcile_wave_baseline_after_repair",
]
