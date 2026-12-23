"""Repair: after a change only the impacted pages reopen (task M4-06).

A page depends on the ledger clauses it carries (the clauses of its context, or all of them for a page that names no
context) and, through their anchors, on the source files. ``record_page_lineage`` stores those digests when a run was
verified. ``impacted_pages`` compares them with what is on disk now; ``reopen_impacted`` marks exactly those pages
for a new Stage 3 job and deletes the stage execution record, so the stage is judged again. A page that nothing
touched keeps its digest and its lineage entry. A new receipt covers it only after the run is verified again.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.documents.disk_sync import inspect_disk_vs_head
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.domain.identity import canonical_json
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.workspace_layout import default_document_root, default_run_report_rel, layout_for
from architect_framework.domain.errors import SchemaError

LINEAGE_SCHEMA = "aaf-page-lineage/v1"
REPAIR_SCHEMA = "aaf-repair-state/v1"
MISSING = "MISSING"
RUN_REPORT_REL = default_run_report_rel()


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def iter_architecture_pages(workspace_root: Path | str) -> list[Path]:
    """Return sorted regular markdown pages under `architecture/`, excluding non-page `architecture/RUN-REPORT.md` (S18.4)."""
    root = Path(workspace_root).resolve()
    arch_dir = root / default_document_root()
    if not arch_dir.is_dir():
        return []
    return [
        p
        for p in sorted(arch_dir.rglob("*.md"))
        if p.is_file() and not p.is_symlink() and p.relative_to(root).as_posix() != RUN_REPORT_REL
    ]


def page_digests(workspace_root: Path | str) -> dict[str, str]:
    """Digest of every architecture page, by workspace-relative POSIX path."""
    root = Path(workspace_root).resolve()
    return {p.relative_to(root).as_posix(): file_digest(p) for p in iter_architecture_pages(root)}


def _nodes(workspace_root: Path) -> list[Mapping[str, Any]]:
    preview = read_state_json(layout_for(workspace_root).path("tree_preview"), "tree_preview") or {}
    return [n for n in preview.get("nodes") or [] if isinstance(n, Mapping) and n.get("path")]


def _clauses(workspace_root: Path) -> list[Mapping[str, Any]]:
    ledger = read_state_json(layout_for(workspace_root).path("canonical_ledger"), "canonical_ledger") or {}
    return [c for c in ledger.get("normative_clauses") or [] if isinstance(c, Mapping) and c.get("clause_id")]


def _clause_digest(clause: Mapping[str, Any]) -> str:
    return digest_text(canonical_json({"summary": clause.get("summary"), "anchors": clause.get("anchors") or []}))


def _source_digest(workspace_root: Path, rel: str) -> str:
    target = (workspace_root / rel).resolve()
    if not target.is_relative_to(workspace_root) or not target.is_file():
        return MISSING
    return file_digest(target)


def _basis(workspace_root: Path, node: Mapping[str, Any], clauses: list[Mapping[str, Any]]) -> dict[str, Any]:
    """What the page was written from: the clauses it carries and the source files they are anchored in."""
    context = str(node.get("context") or "")
    carried = [c for c in clauses if not context or c.get("context_slug") == context]
    files = sorted({str(a["file"]) for c in carried for a in c.get("anchors") or [] if a.get("file")})
    return {
        "sources": {f: _source_digest(workspace_root, f) for f in files},
        "clauses": {str(c["clause_id"]): _clause_digest(c) for c in carried},
    }


def _touched_pages(root: Path) -> set[str]:
    layout = layout_for(root)
    repair = read_state_json(layout.path("repair_state"), "repair_state") or {}
    touched = {str(p) for p in repair.get("reopened") or () if isinstance(p, str)}
    touched.update(str(p) for p in (repair.get("pending") or {}) if isinstance(p, str))
    change_doc = read_state_json(layout.path("change_ledger"), "change_ledger") or {}
    open_chg = next((c for c in reversed(change_doc.get("changes") or []) if c.get("status") == "OPEN"), None)
    if isinstance(open_chg, Mapping):
        touched.update(str(p) for p in open_chg.get("reopened") or () if isinstance(p, str))
    return touched


def record_page_lineage(workspace_root: Path | str) -> dict[str, Any]:
    """Store the digest and the basis of every planned page that exists, preserving untouched pages' lineage (S08.6)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    clauses = _clauses(root)
    prior = (read_state_json(layout.path("page_lineage"), "page_lineage") or {}).get("pages") or {}
    touched = _touched_pages(root)
    pages: dict[str, Any] = {}
    for n in _nodes(root):
        rel = str(n["path"])
        target = root / rel
        if not target.is_file():
            continue
        digest = file_digest(target)
        old = prior.get(rel) if isinstance(prior, Mapping) else None
        if isinstance(old, Mapping) and old.get("digest") == digest and rel not in touched:
            pages[rel] = dict(old)
        else:
            pages[rel] = {"digest": digest, **_basis(root, n, clauses)}
    record = {"schema_version": LINEAGE_SCHEMA, "pages": pages}
    atomic_write(layout.path("page_lineage"), json.dumps(record, indent=2))
    return record


def _reasons(
    root: Path, node: Mapping[str, Any], recorded: Mapping[str, Any] | None, clauses: list[Mapping[str, Any]]
) -> list[str]:
    if recorded is None:
        return ["not_verified"]
    path = root / str(node["path"])
    reasons = (
        ["page_missing"]
        if not path.is_file()
        else (["page_changed"] if file_digest(path) != recorded["digest"] else [])
    )
    basis = _basis(root, node, clauses)
    old_sources, old_clauses = recorded.get("sources") or {}, recorded.get("clauses") or {}
    reasons += [f"source_changed:{f}" for f, d in basis["sources"].items() if old_sources.get(f) != d]
    reasons += [
        f"clause_changed:{c}"
        for c in sorted(set(basis["clauses"]) | set(old_clauses))
        if basis["clauses"].get(c) != old_clauses.get(c)
    ]
    return reasons


def impacted_pages(workspace_root: Path | str) -> dict[str, Any]:
    """The planned pages whose basis or content differs from the verified baseline, with the reasons."""
    root = Path(workspace_root).resolve()
    baseline = read_state_json(layout_for(root).path("page_lineage"), "page_lineage")
    if baseline is None:
        return {
            "impact": "NO_BASELINE",
            "pages": {},
            "unaffected": [],
            "changed_sources": [],
            "reharvest_required": False,
        }
    clauses, recorded = _clauses(root), baseline.get("pages") or {}
    pages: dict[str, list[str]] = {}
    unaffected: list[str] = []
    for node in _nodes(root):
        path = str(node["path"])
        reasons = _reasons(root, node, recorded.get(path), clauses)
        if reasons:
            pages[path] = reasons
        else:
            unaffected.append(path)
    changed = sorted({r.split(":", 1)[1] for why in pages.values() for r in why if r.startswith("source_changed:")})
    return {
        "impact": "IMPACTED" if pages else "CLEAN",
        "pages": pages,
        "unaffected": sorted(unaffected),
        "changed_sources": changed,
        "reharvest_required": bool(changed),
    }


def _repair_state(root: Path) -> dict[str, Any]:
    return read_state_json(layout_for(root).path("repair_state"), "repair_state") or {"generation": 0, "pending": {}}


def generation(workspace_root: Path | str) -> int:
    """How many times pages were reopened; part of the idempotency key of a re-dispatched job."""
    return int(_repair_state(Path(workspace_root).resolve()).get("generation", 0))


def reopen_pages(
    workspace_root: Path | str,
    reasons: Mapping[str, list[str]],
    *,
    target_sections: Mapping[str, list[str] | None] | None = None,
    base_revisions: Mapping[str, str | None] | None = None,
    run_id: str | None = None,
) -> list[str]:
    """Mark ``reasons`` (page to causes) for a new Stage 3 job; the stage record is dropped so the stage runs again."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    store = RevisionStore(layout, run_id)
    state = _repair_state(root)
    still_pending = set(pending_pages(root))
    pending = {rel: mark for rel, mark in (state.get("pending") or {}).items() if rel in still_pending}
    for rel, why in reasons.items():
        target = root / rel
        present = target.is_file()
        entry: dict[str, Any] = {
            "digest": file_digest(target) if present else None,
            "mtime_ns": target.stat().st_mtime_ns if present else None,
            "reasons": list(why),
        }
        if target_sections is not None and rel in target_sections:
            raw_t = target_sections[rel]
            entry["target_sections"] = list(raw_t) if raw_t is not None else None
        if base_revisions is not None and base_revisions.get(rel):
            entry["base_revision"] = str(base_revisions[rel])
        elif present and not target.is_symlink():
            head = store.head(rel)
            if head is not None:
                disk_text = target.read_bytes().decode("utf-8")
                if head.content_digest not in {digest_of(disk_text), digest_of(disk_text.replace("\r\n", "\n"))}:
                    head = store.record(rel, disk_text, actor="person", reason="external_edit")
                entry["base_revision"] = head.revision_id
        pending[rel] = entry
    from architect_framework.application.stages.stage_runner import clear_stage_execution  # noqa: PLC0415

    record = {
        "schema_version": REPAIR_SCHEMA,
        "generation": int(state.get("generation", 0)) + 1,
        "reopened": sorted(pending),
        "pending": pending,
    }
    atomic_write(layout.path("repair_state"), json.dumps(record, indent=2))
    clear_stage_execution(root)
    return sorted(reasons)


def pending_pages(workspace_root: Path | str) -> list[str]:
    """Reopened pages not written again since they were reopened (a new digest or a new write time clears one)."""
    root = Path(workspace_root).resolve()
    still = []
    for rel, mark in sorted((_repair_state(root).get("pending") or {}).items()):
        target = root / rel
        now = (file_digest(target), target.stat().st_mtime_ns) if target.is_file() else (None, None)
        if now == (mark.get("digest"), mark.get("mtime_ns")):
            still.append(rel)
    return still


def person_edit_impact(workspace_root: Path | str) -> dict[str, Any]:
    """Detect person-edited pages unreviewed at current revision/digest and compute downstream impact (S09.2, S08.5)."""
    from architect_framework.application.change.impact import compute_impact  # noqa: PLC0415

    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    edited: set[str] = set()
    disk_report = inspect_disk_vs_head(root, layout=layout)
    edited.update(disk_report.changed_paths)

    lineage_doc = read_state_json(layout.path("critic_lineage"), "critic_lineage") or {}
    attempts = lineage_doc.get("attempts") if isinstance(lineage_doc.get("attempts"), list) else []
    last_pass = next((a for a in reversed(attempts) if isinstance(a, Mapping) and a.get("verdict") == "PASS"), None)
    covered_revs = last_pass.get("covered_revisions") if isinstance(last_pass, Mapping) and isinstance(last_pass.get("covered_revisions"), Mapping) else {}
    covered_digests = last_pass.get("covered_page_digests") if isinstance(last_pass, Mapping) and isinstance(last_pass.get("covered_page_digests"), Mapping) else {}
    pass_ts: float | None = None
    if isinstance(last_pass, Mapping) and isinstance(last_pass.get("recorded_at"), str):
        try:
            pass_ts = datetime.fromisoformat(last_pass["recorded_at"]).timestamp()
        except ValueError as exc:
            raise corrupt_error(
                layout.path("critic_lineage"), "critic_lineage", f"invalid recorded_at timestamp: {exc}"
            ) from exc

    if layout.path("revisions_dir").is_dir():
        store = RevisionStore(layout)
        if store.has_history():
            for rel, head in store.heads().items():
                if head.actor != "person":
                    continue
                if covered_revs and covered_revs.get(rel) == head.revision_id:
                    continue
                if covered_digests and covered_digests.get(rel) == head.content_digest:
                    continue
                if pass_ts is not None and not covered_revs and not covered_digests and head.created_at <= pass_ts:
                    continue
                edited.add(rel)

    if not edited:
        return {"person_edited": [], "impacted_pages": [], "unaffected_pages": []}
    impact = compute_impact(root, {"changed": [], "added": [], "removed": []}, changed_pages=sorted(edited))
    impacted = sorted(set(impact.get("pages") or ()) | edited)
    return {
        "person_edited": sorted(edited),
        "impacted_pages": impacted,
        "unaffected_pages": [p for p in (impact.get("unaffected_pages") or ()) if p not in impacted],
    }


def covered_page_revisions(workspace_root: Path | str) -> dict[str, str]:
    """Read-only map of current committed revision_id per page for critic coverage stamps."""
    layout = layout_for(Path(workspace_root).resolve())
    if not layout.path("revisions_dir").is_dir():
        return {}
    store = RevisionStore(layout)
    return {rel: rev.revision_id for rel, rev in store.heads().items()} if store.has_history() else {}


def assert_person_edit_review_coverage(
    workspace_root: Path | str, payload: Mapping[str, Any], verdict: str
) -> dict[str, Any]:
    """Fail closed if a PASS critic verdict narrows scope and omits person-edited or dependent pages (S09.2)."""
    info = person_edit_impact(workspace_root)
    impacted = info["impacted_pages"]
    if verdict == "PASS" and impacted:
        raw_pages = payload.get("reviewed_pages") if "reviewed_pages" in payload else payload.get("pages")
        if isinstance(raw_pages, (list, tuple, set)):
            covered = {str(p).strip().replace("\\", "/") for p in raw_pages}
            missing = [p for p in impacted if p not in covered]
            if missing:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Critic PASS must cover all impacted pages {impacted}; missing {missing}.",
                )
        else:
            tp = str(payload.get("target_page") or "").strip().replace("\\", "/")
            if tp and tp.rstrip("/") != default_document_root():
                missing = [p for p in impacted if p != tp]
                if missing:
                    raise SchemaError(
                        "ERR-SCHEMA-VALIDATION-FAILED",
                        f"Critic PASS targeting only {tp!r} omits impacted dependent pages {missing}.",
                    )
    return info


def reopen_impacted(workspace_root: Path | str, *, run_id: str | None = None) -> dict[str, Any]:
    """Compare with the verified baseline and reopen exactly the impacted pages (none when nothing changed)."""
    report = impacted_pages(workspace_root)
    return {
        **report,
        "reopened": reopen_pages(workspace_root, report["pages"], run_id=run_id) if report["pages"] else [],
    }


def clear_pending_pages(workspace_root: Path | str, paths: Iterable[str]) -> list[str]:
    """Remove resolved ``paths`` from ``repair_state['pending']`` without disturbing generation or other pending pages."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    state = _repair_state(root)
    pending = dict(state.get("pending") or {})
    removed = [rel for rel in paths if rel in pending]
    if not removed:
        return []
    for rel in removed:
        pending.pop(rel, None)
    record = {
        "schema_version": REPAIR_SCHEMA,
        "generation": int(state.get("generation", 0)),
        "reopened": sorted(pending),
        "pending": pending,
    }
    atomic_write(layout.path("repair_state"), json.dumps(record, indent=2))
    return sorted(removed)


__all__ = [
    "clear_pending_pages",
    "covered_page_revisions",
    "assert_person_edit_review_coverage",
    "digest_text",
    "file_digest",
    "generation",
    "page_digests",
    "impacted_pages",
    "pending_pages",
    "person_edit_impact",
    "record_page_lineage",
    "reopen_impacted",
    "reopen_pages",
]
