"""Stage 3 wave commit, S09.3 three-way merge, and authored-page digest helpers (SPEC_09 S09.1, S09.3)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from architect_framework.application.change.section_patch import apply_surgical_section_patch, proposal_conflict_question
from architect_framework.application.documents.commands import DocumentCommands, merge3
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.atomic_commit import commit_files_idempotent
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.stages.stage2_form_class import assert_page_form_fixed
from architect_framework.application.stages.stage3_page_links import assert_page_links_and_ids
from architect_framework.application.stages.stage3_page_normalize import auto_repair_relative_links, strip_thinking_blocks
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.domain.identity import workspace_id_for

CRLF, LF = b"\r\n", b"\n"


def committed_digests(workspace_root: Path) -> dict[str, tuple[str, str]]:
    """Path -> (idempotency key, digest) of its latest COMMITTED completion in the write-ahead journal."""
    journal = layout_for(workspace_root).path("commit_journal")
    if not journal.is_file():
        return {}
    prepared: dict[str, dict[str, str]] = {}
    recorded: dict[str, tuple[str, str]] = {}
    for line in journal.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError as exc:
            raise corrupt_error(journal, "commit_journal", str(exc)) from exc
        key = entry.get("idempotency_key")
        if entry.get("event") == "PREPARED" and isinstance(entry.get("files"), dict):
            prepared[key] = {Path(rel).as_posix(): digest for rel, digest in entry["files"].items()}
        elif entry.get("event") == "COMMITTED":
            recorded.update({path: (key, digest) for path, digest in prepared.get(key, {}).items()})
    return recorded


def authored_pages(workspace_root: Path, planned: list[str]) -> set[str]:
    """Planned pages whose file matches the digest of their latest committed completion; a stray or partial file is not authored."""
    recorded = {path: digest for path, (_, digest) in committed_digests(workspace_root).items()}

    def matches(path: str) -> bool:
        target = workspace_root / path
        if not recorded.get(path) or not target.is_file():
            return False
        raw = target.read_bytes()  # the journal digests the text as written; Windows text mode stores CRLF
        return recorded[path] in {
            hashlib.sha256(raw).hexdigest(),
            hashlib.sha256(raw.replace(CRLF, LF)).hexdigest(),
        }

    from architect_framework.application.stages.stage3_editor_edits import kept_person_edited_pages

    return {path for path in planned if matches(path)} | kept_person_edited_pages(workspace_root, planned) | _resolved_proposal_pages(workspace_root, planned)


def _resolved_proposal_pages(workspace_root: Path, planned: list[str]) -> set[str]:
    """Planned pages settled via conflict resolution (``apply_proposal`` or ``keep_mine``) matching head digest."""
    layout = layout_for(workspace_root)
    prop_dir = layout.path("proposals_dir")
    if not prop_dir.is_dir():
        return set()
    store = RevisionStore(layout)
    if not store.has_history():
        return set()
    planned_set = set(planned)
    open_paths: set[str] = set()
    rejected_by_path: dict[str, set[str]] = {}
    for pfile in sorted(prop_dir.glob("*.json")):
        if pfile.is_symlink() or not pfile.is_file():
            continue
        doc = read_state_json(pfile, "proposal")
        rel = str(doc.get("path") or "") if isinstance(doc, dict) else ""
        if rel not in planned_set:
            continue
        state = str(doc.get("state") or "")
        if state == "open":
            open_paths.add(rel)
        elif state == "rejected" and doc.get("proposal_id"):
            rejected_by_path.setdefault(rel, set()).add(f"proposal_conflict:{doc['proposal_id']}")

    resolved: set[str] = set()
    kept_qids: set[str] | None = None
    for rel in planned:
        if rel in open_paths:
            continue
        target = workspace_root / rel
        if target.is_symlink() or not target.is_file():
            continue
        head = store.head(rel)
        if head is None or not _same_digest(target.read_bytes().decode("utf-8"), head.content_digest):
            continue
        if head.reason == "apply_proposal":
            resolved.add(rel)
            continue
        if qids := rejected_by_path.get(rel):
            if kept_qids is None:
                svc = InteractionService(workspace_root)
                views = svc._views()
                kept_qids = {
                    str((views.get(str(ans.get("request_id") or "")) or {}).get("question_id") or "")
                    for ans in svc._read(svc.answers_path)
                    if list(ans.get("option_ids") or ()) == ["keep_mine"]
                }
            if qids & kept_qids:
                resolved.add(rel)
    return resolved


def _same_digest(text: str, expected_digest: str) -> bool:
    return digest_of(text) == expected_digest or digest_of(text.replace("\r\n", "\n")) == expected_digest


def commit_wave_job_output(
    service: Any,
    job: Any,
    content: str,
    *,
    base_revision: str | None = None,
    reason: str | None = None,
) -> Path:
    """Verify lease and write scope, run S09.3 3-way merge when needed, validate blueprint, commit, and record revision."""
    # 1. Verify lease and write scope
    service.lease_mgr.verify_lease(job.lease_ticket, job.agent_id, job.job_id)
    target_path = service.workspace_root / job.target_path
    PathGuard.assert_write_scope(target_path, job.write_scopes, service.workspace_root)
    PathGuard.assert_write_scope(target_path, list(job.lease_ticket.write_scopes), service.workspace_root)

    layout = layout_for(service.workspace_root)
    run_id = job.lease_ticket.run_id or None
    store = RevisionStore(layout, run_id)
    eff_base = base_revision if base_revision is not None else job.base_revision
    head = store.head(job.target_path)
    disk_exists = target_path.is_file() and not target_path.is_symlink()
    disk_text = target_path.read_bytes().decode("utf-8") if disk_exists else ""
    disk_external_edit = bool(disk_exists and head is not None and not _same_digest(disk_text, head.content_digest))
    head_moved = bool(eff_base and head is not None and head.revision_id != eff_base)

    content = strip_thinking_blocks(content)

    # 2. Resolve S09.3 3-way merge or surgical section patch
    merged_from_base = False
    commit_content: str | bytes = content
    final_text = content
    if eff_base is not None and (head_moved or disk_external_edit):
        base_text = store.content(eff_base) if store.get(eff_base) is not None else disk_text
        person_text = disk_text if disk_external_edit else (store.content(head.revision_id) if head is not None else disk_text)
        worker_from_base = (
            apply_surgical_section_patch(base_text, content, target_sections=job.target_sections)["content"]
            if job.target_sections
            else content
        )
        merged = merge3(base_text, worker_from_base, person_text, preserve_eol=True)
        if merged is None:
            head_rev = head.revision_id if head is not None else eff_base
            if disk_external_edit:
                head_rev = store.record_person_edit(
                    job.target_path,
                    disk_text,
                    base_revision=head.revision_id if head is not None else eff_base,
                    reason="external_edit",
                ).revision_id
            prop = DocumentCommands(
                service.workspace_root,
                layout,
                actor=job.agent_id or "runtime",
                run_id=run_id,
            ).propose(job.target_path, f"Wave proposal from {job.job_id}", worker_from_base, eff_base)
            state_doc = read_state_json(layout.path("pipeline_state"), "run_state") if layout.path("pipeline_state").is_file() else None
            eff_run_id = str(run_id or (state_doc.get("run_id") if isinstance(state_doc, dict) else "") or "run-default")
            state_ver = int(state_doc.get("state_version", 0)) if isinstance(state_doc, dict) else 0
            req = InteractionService(service.workspace_root).raise_for_question(
                proposal_conflict_question(
                    job.target_path, str(prop["proposal_id"]), base_revision=eff_base, head_revision=head_rev
                ),
                run_id=eff_run_id,
                workspace_id=workspace_id_for(service.workspace_root),
                state_version=state_ver,
            )
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED",
                f"Merge conflict on {job.target_path} against base_revision {eff_base}; person edits kept and proposal {prop['proposal_id']} recorded.",
                details={
                    "path": job.target_path,
                    "base_revision": eff_base,
                    "proposal_id": prop["proposal_id"],
                    "request_id": req["request_id"],
                    "conflict": True,
                },
            )
        final_text = merged
        commit_content = merged.encode("utf-8")
        merged_from_base = True
    elif job.target_sections and disk_exists:
        final_text = apply_surgical_section_patch(disk_text, content, target_sections=job.target_sections)["content"]
        commit_content = final_text.encode("utf-8")

    # 3. Repair unambiguous relative links, ensure page form is fixed (AC2, S21.3), and validate blueprint
    final_text, repaired_links = auto_repair_relative_links(final_text, job.target_path, service.workspace_root)
    commit_content = final_text.encode("utf-8") if isinstance(commit_content, bytes) else final_text
    assert_page_form_fixed(service.workspace_root, job.target_path, job.page_class)
    slot: dict[str, Any] = {"path": job.target_path, "page_class": job.page_class}
    if job.template_identity:
        slot["template"] = job.template_identity
    val = service.validate_page_blueprint(job.target_path, final_text, job.page_class, slot=slot)
    if not val["valid"]:
        if val.get("link_id_violations"):
            assert_page_links_and_ids(service.workspace_root, job.target_path, final_text, slot=slot)
        raise SchemaError(
            "ERR-PAGE-STRUCTURE",
            f"Page blueprint validation failed for {job.target_path}: {val['violations']}",
            details={"path": job.target_path, "rule": "page_structure", "violations": val["violations"]},
        )

    # 4. Record unrecorded person edit first (if any), then commit atomically and record merge/worker revision
    if merged_from_base and disk_external_edit:
        store.record_person_edit(
            job.target_path,
            disk_text,
            base_revision=head.revision_id if head is not None else eff_base,
            reason="external_edit",
        )
    on_disk = hashlib.sha256(target_path.read_bytes()).hexdigest()[:16] if target_path.is_file() else "absent"
    commit_files_idempotent(
        service.workspace_root, {job.target_path: commit_content}, f"page_commit:{job.job_id}:{job.target_path}:{on_disk}"
    )
    if merged_from_base:
        store.record_runtime_rewrite(
            job.target_path,
            final_text,
            reason="merge",
            base_revision=eff_base,
            job_id=job.job_id,
            links_repaired=repaired_links,
        )
    else:
        store.record_worker_commit(
            job.target_path,
            final_text,
            agent_id=job.agent_id,
            job_id=job.job_id,
            base_revision=eff_base,
            reason=reason,
            links_repaired=repaired_links,
        )
    return target_path


__all__ = [
    "authored_pages",
    "commit_wave_job_output",
    "committed_digests",
]
