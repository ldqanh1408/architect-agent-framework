"""Head-vs-disk comparison and external-edit synchronization for planned pages (SPEC_09 S09.1, S09.2).

``inspect_disk_vs_head`` is strictly read-only: ``verify`` and ``observe`` use it to report
differences (``STALE``, ``user_view``) without touching any file under ``.aaf/``.
``sync_disk_revisions`` is the mutating counterpart for ``step``, ``change``, and ``finalize``:
changed planned pages with no active running job targeting them are recorded as ``actor="person"``,
``base_revision=<previous head>``, ``reason="external_edit"``; unchanged pages cost no rewrite;
deleted planned pages block with ``ERR-PAGE-MISSING`` and are never re-created silently.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from architect_framework.application.documents.revisions import Revision, RevisionStore
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import WorkspaceLayout, default_run_report_rel, layout_for
from architect_framework.domain.errors import PipelineError

PAGE_MISSING_CODE = "ERR-PAGE-MISSING"
EXTERNAL_EDIT_REASON = "external_edit"
RUN_REPORT_REL = default_run_report_rel()
_ACTIVE_JOB_STATUSES: frozenset[str] = frozenset({"LEASED", "RUNNING", "DISPATCHED", "ACTIVE"})


def _norm_rel(path: str) -> str:
    norm = str(path).strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


@dataclass(frozen=True)
class PageDiff:
    path: str
    kind: str  # "changed" | "missing"
    head_revision: str | None
    head_digest: str | None
    disk_digest: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind,
            "head_revision": self.head_revision,
            "head_digest": self.head_digest,
            "disk_digest": self.disk_digest,
        }


@dataclass(frozen=True)
class DiskSyncReport:
    status: str  # "CLEAN" | "STALE" | "NO_HISTORY"
    changed: tuple[PageDiff, ...] = ()
    missing: tuple[PageDiff, ...] = ()
    unchanged: tuple[str, ...] = ()
    active_job_pages: tuple[str, ...] = ()
    recorded: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def has_differences(self) -> bool:
        return bool(self.changed or self.missing)

    @property
    def changed_paths(self) -> list[str]:
        return sorted({d.path for d in (*self.changed, *self.missing)})

    @property
    def missing_paths(self) -> list[str]:
        return sorted({d.path for d in self.missing})

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": self.status,
            "changed": [d.to_dict() for d in self.changed],
            "missing": [d.to_dict() for d in self.missing],
            "unchanged": list(self.unchanged),
            "active_job_pages": list(self.active_job_pages),
        }
        if self.recorded:
            payload["recorded"] = list(self.recorded)
        return payload


def planned_page_paths(workspace_root: Path | str, *, heads: Mapping[str, Revision] | None = None) -> list[str]:
    """Return sorted workspace-relative paths of planned pages (excluding ``architecture/RUN-REPORT.md``)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    preview = read_state_json(layout.path("tree_preview"), "tree_preview")
    paths: set[str] = set()
    if isinstance(preview, Mapping):
        for node in preview.get("nodes") or ():
            if isinstance(node, Mapping) and node.get("path"):
                rel = _norm_rel(str(node["path"]))
                if rel and rel != RUN_REPORT_REL:
                    paths.add(rel)
    if not paths and heads:
        paths.update(p for p in heads if p and p != RUN_REPORT_REL)
    return sorted(paths)


def _extract_job_targets(doc: Mapping[str, Any]) -> set[str]:
    targets: set[str] = set()
    raw_scopes = doc.get("write_scopes")
    if isinstance(raw_scopes, list):
        for item in raw_scopes:
            if isinstance(item, str) and item.strip():
                targets.add(_norm_rel(item))
    raw_target = doc.get("target_path")
    if isinstance(raw_target, str) and raw_target.strip():
        targets.add(_norm_rel(raw_target))
    job_input = doc.get("input")
    if isinstance(job_input, Mapping):
        pages = job_input.get("pages")
        if isinstance(pages, list):
            for entry in pages:
                if isinstance(entry, str) and entry.strip():
                    targets.add(_norm_rel(entry))
                elif isinstance(entry, Mapping) and entry.get("path"):
                    targets.add(_norm_rel(str(entry["path"])))
    return targets


def active_job_page_targets(workspace_root: Path | str, *, now: float | None = None) -> set[str]:
    """Return page paths currently targeted by an active unexpired lease/job (read-only)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    lease_path = layout.path("lease_store")
    if not lease_path.is_file() or lease_path.is_symlink():
        return set()
    data = read_state_json(lease_path, "lease_store")
    if not isinstance(data, Mapping) or not isinstance(data.get("leases"), Mapping):
        return set()
    stamp = time.time() if now is None else now
    active_job_ids: set[str] = set()
    targets: set[str] = set()
    for job_id, record in data["leases"].items():
        if not isinstance(record, Mapping):
            continue
        if record.get("status") != "active":
            continue
        expires_at = record.get("expires_at")
        if isinstance(expires_at, (int, float)) and not isinstance(expires_at, bool) and float(expires_at) <= stamp:
            continue
        active_job_ids.add(str(job_id))
        targets.update(_extract_job_targets(record))
    if not active_job_ids:
        return targets
    jobs_dir = layout.path("jobs_dir")
    if jobs_dir.is_dir():
        for entry in sorted(jobs_dir.glob("*.json")):
            if not entry.is_file() or entry.is_symlink():
                continue
            doc = read_state_json(entry, "job_record")
            if not isinstance(doc, Mapping):
                continue
            doc_job_id = str(doc.get("job_id") or "")
            doc_status = str(doc.get("status") or "")
            if doc_job_id in active_job_ids and (not doc_status or doc_status in _ACTIVE_JOB_STATUSES):
                targets.update(_extract_job_targets(doc))
    return targets


def _disk_matches_head(target: Path, disk_digest: str, head_digest: str) -> bool:
    """True when disk bytes match ``head_digest`` (including Windows ``atomic_write`` LF->CRLF text translation)."""
    if disk_digest == head_digest:
        return True
    if os.name != "nt":
        return False
    raw = target.read_bytes()
    return b"\r\n" in raw and hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() == head_digest


def _has_active_wave_baseline(root: Path) -> bool:
    from architect_framework.application.stages.stage3_wave_audit import (  # noqa: PLC0415
        has_wave_baseline_entry,
        load_wave_baseline,
    )

    if not has_wave_baseline_entry(root):
        return False
    baseline = load_wave_baseline(root)
    return bool(baseline and baseline.get("active"))


def inspect_disk_vs_head(
    workspace_root: Path | str,
    *,
    layout: WorkspaceLayout | None = None,
    include_untracked: bool = False,
) -> DiskSyncReport:
    """Compare planned pages on disk with their RevisionStore head without writing anything (S09.2)."""
    root = Path(workspace_root).resolve()
    eff_layout = layout or layout_for(root)
    if not eff_layout.aaf_dir.is_dir():
        return DiskSyncReport(status="NO_HISTORY")
    store = RevisionStore(eff_layout)
    has_history = store.has_history()
    heads = store.heads() if has_history else {}
    planned = planned_page_paths(root, heads=heads)
    if not planned or (not has_history and not include_untracked):
        return DiskSyncReport(status="NO_HISTORY" if not has_history else "CLEAN")

    from architect_framework.application.stages.repair_impact import file_digest, page_digests  # noqa: PLC0415

    disk_map = page_digests(root)
    active_targets = active_job_page_targets(root)
    changed: list[PageDiff] = []
    missing: list[PageDiff] = []
    unchanged: list[str] = []
    skipped_active: list[str] = []

    for rel in planned:
        head = heads.get(rel)
        target = root / rel
        if rel in disk_map:
            disk_digest: str | None = disk_map[rel]
        elif target.is_file() and not target.is_symlink():
            disk_digest = file_digest(target)
        else:
            disk_digest = None

        if disk_digest is None:
            if head is not None:
                missing.append(
                    PageDiff(
                        path=rel,
                        kind="missing",
                        head_revision=head.revision_id,
                        head_digest=head.content_digest,
                        disk_digest=None,
                    )
                )
            continue

        if head is not None and _disk_matches_head(target, disk_digest, head.content_digest):
            unchanged.append(rel)
            continue

        if rel in active_targets:
            skipped_active.append(rel)
            continue

        if head is not None or has_history or include_untracked:
            changed.append(
                PageDiff(
                    path=rel,
                    kind="changed",
                    head_revision=head.revision_id if head is not None else None,
                    head_digest=head.content_digest if head is not None else None,
                    disk_digest=disk_digest,
                )
            )

    status = "STALE" if (changed or missing) else ("CLEAN" if (unchanged or has_history) else "NO_HISTORY")
    return DiskSyncReport(
        status=status,
        changed=tuple(changed),
        missing=tuple(missing),
        unchanged=tuple(unchanged),
        active_job_pages=tuple(skipped_active),
    )


def missing_page_error(missing_paths: list[str]) -> PipelineError:
    """Build the canonical ``ERR-PAGE-MISSING`` blocker with S09.2 #3 recovery guidance."""
    joined = ", ".join(missing_paths)
    return PipelineError(
        PAGE_MISSING_CODE,
        f"Planned page(s) deleted from disk: {joined}. Restore the file or reopen the page.",
        details={"missing_pages": list(missing_paths), "files": list(missing_paths)},
    )


def sync_disk_revisions(
    workspace_root: Path | str,
    *,
    run_id: str | None = None,
    layout: WorkspaceLayout | None = None,
    raise_on_missing: bool = True,
) -> DiskSyncReport:
    """Detect disk-vs-head drift, block on deleted pages, and record ``person`` external edits (S09.1, S09.2)."""
    root = Path(workspace_root).resolve()
    eff_layout = layout or layout_for(root)
    report = inspect_disk_vs_head(root, layout=eff_layout, include_untracked=True)
    if report.missing and raise_on_missing:
        raise missing_page_error(report.missing_paths)
    if not report.changed or _has_active_wave_baseline(root):
        return report

    store = RevisionStore(eff_layout, run_id)
    recorded: list[dict[str, Any]] = []
    for diff in report.changed:
        target = root / diff.path
        if not target.is_file() or target.is_symlink():
            continue
        raw = target.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED",
                f"Edited planned page {diff.path} is not valid UTF-8: {exc}",
            ) from exc
        rev = store.record_person_edit(
            diff.path,
            text,
            base_revision=diff.head_revision,
            reason=EXTERNAL_EDIT_REASON,
        )
        recorded.append(rev.to_dict())
    return DiskSyncReport(
        status="STALE" if report.missing else "CLEAN",
        changed=report.changed,
        missing=report.missing,
        unchanged=report.unchanged,
        active_job_pages=report.active_job_pages,
        recorded=tuple(recorded),
    )


def sync_step_disk_revisions(run_service: Any, selected_harness: str | None) -> dict[str, Any] | None:
    """RunService.step hook: record external edits or block with ``ERR-PAGE-MISSING`` (S09.2)."""
    if not run_service.stage_execution_authority:
        return None
    report = sync_disk_revisions(
        run_service.workspace_root,
        run_id=run_service.fsm.ensure_run_id(),
        layout=run_service.layout,
        raise_on_missing=False,
    )
    if not report.missing:
        return None
    from architect_framework.application.fsm.blocked_resolution import record_blocked_transition  # noqa: PLC0415

    missing_paths = report.missing_paths
    current_state = str(run_service.fsm.current_state)
    stage = run_service.stage_execution.stage_for_state(current_state) or current_state.lower()
    reason = f"Planned page(s) deleted from disk: {', '.join(missing_paths)}. Restore the file or reopen the page."
    if current_state != "BLOCKED_NEEDS_HUMAN" and "BLOCKED_NEEDS_HUMAN" in run_service.fsm.allowed_transitions.get(current_state, []):
        run_service.stage_execution.write_blocked_marker(
            "page-missing",
            {
                "stage": stage,
                "status": "BLOCKED",
                "code": PAGE_MISSING_CODE,
                "reason": reason,
                "artifact": missing_paths[0],
                "missing_pages": missing_paths,
                "files": missing_paths,
                "resume_state": current_state,
            },
        )
        record_blocked_transition(
            run_service.fsm,
            run_service.contracts_repo,
            reason=reason,
            code=PAGE_MISSING_CODE,
            stage=stage,
            current_state=current_state,
            artifact=missing_paths[0],
            marker="page-missing",
        )
    return run_service.blocked_result(
        reason=reason,
        code=PAGE_MISSING_CODE,
        stage=stage,
        selected_harness=selected_harness,
        artifact=missing_paths[0],
        extra={"missing_pages": missing_paths, "files": missing_paths},
    )


def enrich_user_view_with_disk_sync(
    view: dict[str, Any],
    head_vs_disk: DiskSyncReport | Mapping[str, Any] | None,
    *,
    control_dir: str = ".aaf",
    max_named: int = 5,
) -> dict[str, Any]:
    """Attach read-only disk-vs-head change/missing summary to ``user_view`` without exposing ``.aaf/`` (S09.2)."""
    if not isinstance(head_vs_disk, (DiskSyncReport, Mapping)):
        return view
    if isinstance(head_vs_disk, DiskSyncReport):
        changed_only = [d.path for d in head_vs_disk.changed]
        missing_paths = head_vs_disk.missing_paths
    else:
        changed_only = sorted(
            {
                str(d["path"])
                for d in head_vs_disk.get("changed") or ()
                if isinstance(d, Mapping) and d.get("path")
            }
        )
        missing_paths = sorted(
            {
                str(d["path"])
                for d in head_vs_disk.get("missing") or ()
                if isinstance(d, Mapping) and d.get("path")
            }
        )
    if not changed_only and not missing_paths:
        return view
    updated = dict(view)
    progress = str(updated.get("progress") or "")
    next_text = str(updated.get("next") or "")
    files = list(updated.get("files") or ())
    if missing_paths:
        shown = ", ".join(missing_paths[:max_named])
        progress = " ".join(p for p in (progress, f"Missing planned page(s): {shown}.") if p)
        next_text = " ".join(p for p in ("Restore the file or reopen the page.", next_text) if p)
    if changed_only:
        shown = ", ".join(changed_only[:max_named])
        progress = " ".join(p for p in (progress, f"Edited on disk since last revision: {shown}.") if p)
    prefix = f"{control_dir}/"
    for rel in sorted({*missing_paths, *changed_only}):
        norm = _norm_rel(rel)
        if norm != control_dir and not norm.startswith(prefix) and norm not in files:
            files.append(norm)
    updated["progress"] = progress
    updated["next"] = next_text
    updated["files"] = files
    return updated


__all__ = [
    "DiskSyncReport",
    "EXTERNAL_EDIT_REASON",
    "PAGE_MISSING_CODE",
    "PageDiff",
    "active_job_page_targets",
    "enrich_user_view_with_disk_sync",
    "inspect_disk_vs_head",
    "missing_page_error",
    "planned_page_paths",
    "sync_disk_revisions",
    "sync_step_disk_revisions",
]
