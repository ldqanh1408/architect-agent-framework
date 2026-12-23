"""S05.5 10-step validation ordering and idempotent completion helper for ``JobTools``."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.change.section_patch import finalize_rework_proposals, prepare_rework_commits
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.atomic_commit import commit_files_idempotent, load_receipt, write_receipt_file
from architect_framework.application.kernel.idempotency import load_idempotency_record, normalize_idempotency_key
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.orchestrator import ActionEnvelope
from architect_framework.application.stages.stage3_page_normalize import (
    attach_normalization_to_record,
    repair_commit_pages,
    strip_pages_thinking_blocks,
)
from architect_framework.application.stages.stage3_wave_recovery import (
    capture_interaction_requests_state,
    reconcile_idempotency_receipt_in_wave_baseline,
    reconcile_rework_artifacts_in_wave_baseline,
)
from architect_framework.application.observability_store import record_job_completed_journal
from architect_framework.domain.errors import PipelineError, SecurityError
from architect_framework.interfaces.mcp.tools_jobs_checks import (
    read_job_record as _read_job_record,
    step04_verify_lease_readonly,
    step05_check_identity as _step05_check_identity,
    step06_check_paths,
    step07_check_sizes,
    step08_check_content,
)


def _key_hash(idempotency_key: str) -> str:
    return hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]


def _completion_receipt_filename(idempotency_key: str) -> str:
    return f"job-complete-{_key_hash(idempotency_key)}.json"


def _receipt_ref(tools: Any, key: str, *, explicit_key: str | None) -> str:
    filename = _completion_receipt_filename(explicit_key) if explicit_key else f"{_key_hash(key)}.json"
    return f"{tools.layout.rel('receipts_dir')}/{filename}"


def _request_digest(job_id: str, pages: Mapping[str, Any] | None, payload: Mapping[str, Any] | None) -> str:
    norm_pages = {Path(str(k)).as_posix(): str(v) for k, v in (pages or {}).items()}
    canonical = json.dumps({"job_id": job_id, "pages": norm_pages, "payload": payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_s05_job_record(record: Mapping[str, Any] | None) -> bool:
    return isinstance(record, Mapping) and all(k in record for k in ("job_id", "run_id", "status", "attempt"))


def _current_run_id(tools: Any) -> str:
    if tools.fsm.run_id:
        return str(tools.fsm.run_id)
    state_doc = read_state_json(tools.layout.path("pipeline_state"), "run_state")
    if isinstance(state_doc, Mapping) and state_doc.get("run_id"):
        return str(state_doc["run_id"])
    return ""


def _read_leases_map(tools: Any) -> dict[str, dict[str, Any]]:
    store = tools.lease_manager.store
    return store._load() if store is not None else {}


def _load_completion_receipt(tools: Any, idempotency_key: str) -> dict[str, Any] | None:
    path = tools.layout.path("receipts_dir") / _completion_receipt_filename(idempotency_key)
    if not path.is_file() or path.is_symlink():
        return None
    data = read_state_json(path, "receipt")
    return data if isinstance(data, dict) else None


def _has_idempotency_receipt(tools: Any, idempotency_key: str | None) -> bool:
    key = normalize_idempotency_key(idempotency_key)
    if not key:
        return False
    return (
        _load_completion_receipt(tools, key) is not None
        or load_receipt(tools.workspace_root, key) is not None
        or load_idempotency_record(tools.workspace_root, key) is not None
    )


def _is_used_lease_replay(lease_token: Mapping[str, Any] | None, lease_entry: Any) -> bool:
    if not isinstance(lease_token, Mapping) or not isinstance(lease_entry, Mapping):
        return False
    return (
        lease_entry.get("status") == "used"
        and str(lease_entry.get("signature") or "") == str(lease_token.get("signature") or "")
    )


def _has_active_run_jobs(tools: Any) -> bool:
    if tools.fsm.current_state != "UNINITIALIZED":
        return True
    jobs_dir = tools.layout.path("jobs_dir")
    if not jobs_dir.is_dir():
        return False
    for entry in jobs_dir.iterdir():
        if entry.suffix == ".json" and entry.is_file():
            doc = _read_job_record(entry)
            if _is_s05_job_record(doc):
                return True
    return False


def _step02_validate_job(
    tools: Any,
    job_id: str,
    safe_name: str,
    lease_token: Mapping[str, Any] | None,
    idempotency_key: str | None,
    mutated: bool,
) -> tuple[dict[str, Any] | None, bool, str, dict[str, dict[str, Any]] | None]:
    job_record = _read_job_record(tools.layout.path("job_file", name=safe_name))
    is_s05 = _is_s05_job_record(job_record)
    run_id = _current_run_id(tools)
    leases_map: dict[str, dict[str, Any]] | None = None
    if is_s05 and job_record is not None:
        if str(job_record.get("job_id") or "") != job_id:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Job record mismatch for {job_id!r}.")
        if run_id and str(job_record.get("run_id") or "") != run_id:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Job {job_id!r} belongs to run {job_record.get('run_id')!r}, not current run {run_id!r}.")
        status = str(job_record.get("status") or "")
        if status == "COMPLETED":
            replay_ok = _has_idempotency_receipt(tools, idempotency_key)
            if not replay_ok and idempotency_key is None:
                leases_map = _read_leases_map(tools)
                replay_ok = _is_used_lease_replay(lease_token, leases_map.get(job_id))
            if not replay_ok:
                raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Job {job_id!r} is already COMPLETED; expected status 'LEASED'.")
        elif status != "LEASED":
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Job {job_id!r} has status {status!r}; expected 'LEASED'.")
    elif mutated and _has_active_run_jobs(tools):
        has_envelope = (tools.layout.path("jobs_dir") / job_id / "job_envelope.json").is_file()
        if not has_envelope and not _has_idempotency_receipt(tools, idempotency_key):
            leases_map = _read_leases_map(tools)
            if job_id not in leases_map:
                raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Job {job_id!r} does not exist in the current run.")
    return job_record, is_s05, run_id, leases_map


def _step03_check_idempotency(
    tools: Any,
    job_id: str,
    pages: Mapping[str, Any] | None,
    payload: Mapping[str, Any] | None,
    idempotency_key: str | None,
) -> tuple[str | None, dict[str, Any] | None]:
    key = normalize_idempotency_key(idempotency_key)
    if not key:
        return None, None
    if load_idempotency_record(tools.workspace_root, key) is not None:
        raise SecurityError("ERR-IDEMPOTENCY-CONFLICT", f"idempotency_key {key!r} already committed by a different operation.")
    call_digest = _request_digest(job_id, pages, payload)
    saved = _load_completion_receipt(tools, key)
    if saved is not None:
        if saved.get("payload_digest") != call_digest:
            raise SecurityError("ERR-IDEMPOTENCY-CONFLICT", f"idempotency_key {key!r} already committed with a different payload digest.")
        response = saved.get("response")
        if isinstance(response, Mapping):
            return call_digest, copy.deepcopy(dict(response))
    commit_receipt = load_receipt(tools.workspace_root, key)
    if commit_receipt is not None:
        saved_digest = commit_receipt.get("payload_digest")
        if saved_digest is not None and saved_digest != call_digest:
            raise SecurityError("ERR-IDEMPOTENCY-CONFLICT", f"idempotency_key {key!r} already committed with a different payload digest.")
    return call_digest, None


def _job_base_revisions(job_record: Mapping[str, Any] | None) -> dict[str, str]:
    """Extract optional per-page base_revision ids from a job record's inputs (S09.1, S09.3)."""
    inputs = job_record.get("inputs") if isinstance(job_record, Mapping) else None
    if isinstance(inputs, Mapping) and isinstance(inputs.get("base_revisions"), Mapping):
        return {Path(str(p)).as_posix(): str(r).strip() for p, r in inputs["base_revisions"].items() if isinstance(r, str) and r.strip()}
    if isinstance(inputs, list):
        return {
            Path(str(it["path"])).as_posix(): str(it["base_revision"]).strip()
            for it in inputs
            if isinstance(it, Mapping) and it.get("path") and isinstance(it.get("base_revision"), str) and it["base_revision"].strip()
        }
    return {}


def _build_completed_record(
    job_record: Mapping[str, Any],
    idem_key: str,
    receipt_ref: str,
    payload: Mapping[str, Any] | None,
    *,
    reasoning_removed: bool = False,
    links_repaired: Sequence[Mapping[str, str]] = (),
) -> dict[str, Any]:
    updated = {**job_record, "status": "COMPLETED", "idempotency_key": idem_key, "result_ref": receipt_ref}
    if payload is not None:
        updated["result"] = dict(payload)
    return attach_normalization_to_record(updated, reasoning_removed=reasoning_removed, links_repaired=links_repaired)


def _step10_envelope(
    tools: Any,
    job_id: str,
    effective_agent: str,
    commit_receipt: Mapping[str, Any] | None,
    blocked: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    details = {
        "job_id": job_id,
        "committed_files": list(commit_receipt.get("committed_files") or []) if commit_receipt else [],
        "commit_receipt_id": commit_receipt.get("receipt_id") if commit_receipt else None,
    }
    envelope = ActionEnvelope(
        action="BLOCKED" if blocked else "WAIT",
        stage=tools.fsm.current_state,
        job_id=job_id,
        target_agent=effective_agent or None,
        receipt=dict(commit_receipt or {}),
        details=details,
    ).to_dict()
    return details, envelope


def _wrap_job_result(
    tools: Any,
    job_id: str,
    payload: Mapping[str, Any],
    *,
    default_action: str = "WAIT",
    default_details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    res = tools._wrap_run_envelope(payload, default_action=default_action, job_id=job_id, default_details=default_details)
    res.setdefault("envelope", dict(res["action"]))
    return res


def complete_job_in_order(
    tools: Any,
    job_id: str,
    agent_id: str = "",
    payload: Mapping[str, Any] | None = None,
    pages: Mapping[str, Any] | None = None,
    lease_token: Mapping[str, Any] | None = None,
    idempotency_key: str | None = None,
    post_commit: Callable[[], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Execute SPEC_05 S05.5 steps 1..10 in strict order; first failure stops with zero writes."""
    # Step 1: Role check
    tools._authorize("architect_job_complete")

    # KRN-015 / GJ-CTRL-01: when stopped, a revoked lease fails with its typed LeaseError; without a lease, ERR-RUN-STOPPED.
    if tools.run_service.writes_blocked or tools.fsm.current_state == "STOPPED_BY_USER":
        if lease_token is not None:
            step04_verify_lease_readonly(tools, lease_token, agent_id, job_id, None, None)
        raise PipelineError("ERR-RUN-STOPPED", "Run is stopped; job commits are blocked.")

    # Step 2: Job exists, belongs to current run, status LEASED
    safe_name = tools._safe_job_filename(job_id)
    mutated = bool(pages) or bool(payload)
    job_record, is_s05, run_id, leases_map = _step02_validate_job(
        tools, job_id, safe_name, lease_token, idempotency_key, mutated
    )

    # Step 3: Idempotency replay or digest conflict
    call_digest, cached_response = _step03_check_idempotency(tools, job_id, pages, payload, idempotency_key)
    if cached_response is not None:
        if post_commit is not None and (blocked := post_commit()) is not None:
            return _wrap_job_result(tools, job_id, blocked, default_action="BLOCKED")
        return cached_response

    # Step 4: Lease check (read-only until Step 9)
    if mutated and lease_token is None:
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            "ERR-LEASE-REQUIRED: a file-mutating completion requires a verified, unexpired, "
            "single-use lease bound to this job/agent; no files were written.",
        )
    if not mutated:
        if lease_token is not None:
            ticket = step04_verify_lease_readonly(tools, lease_token, agent_id, job_id, leases_map, job_record)
            _step05_check_identity(tools, job_id, agent_id, ticket, job_record, is_s05, run_id)
        elif job_id.startswith(("review:", "audit:")) or (
            is_s05 and job_record and str(job_record.get("kind") or "") == "review"
        ):
            _step05_check_identity(tools, job_id, agent_id, None, job_record, is_s05, run_id)
        return _wrap_job_result(
            tools,
            job_id,
            tools._inert_completion(job_id, agent_id, idempotency_key),
            default_details={"job_id": job_id, "no_write_completion": True},
        )
    ticket = step04_verify_lease_readonly(tools, lease_token, agent_id, job_id, leases_map, job_record)

    # Step 5: Identity & review author conflict
    effective_agent = _step05_check_identity(tools, job_id, agent_id, ticket, job_record, is_s05, run_id)

    # Step 6: Paths containment, exact target_paths / write_scopes, no .aaf/ control files
    page_files = step06_check_paths(
        tools, job_id, safe_name, pages, ticket, job_record, is_s05, idempotency_key=idempotency_key
    )

    # Step 7: Sizes & call limits
    texts = step07_check_sizes(page_files, payload)

    # Step 8: Content checks (secret scan, pending reviews, read-only surgical patch/merge & form checks)
    page_files, reasoning_removed = strip_pages_thinking_blocks(page_files)
    rework = prepare_rework_commits(tools.workspace_root, tools.layout, page_files, job_record)
    reviews = step08_check_content(tools, job_id, texts, rework["validation_texts"], payload)
    if isinstance(reviews, Mapping):
        return dict(reviews)

    # Step 9: Repair relative links before commit, commit atomically, record revisions, consume lease
    links_repaired = repair_commit_pages(
        tools.workspace_root, rework["commit_files"], rework["revision_texts"], set(rework["revision_texts"])
    )
    idem_key = idempotency_key or ""
    commit_pages = rework["commit_files"]
    rev_texts = rework["revision_texts"]
    page_keys = set(rev_texts)
    if payload:
        job_file_payload = (
            _build_completed_record(
                job_record,
                idem_key or f"job_complete:{job_id}",
                _receipt_ref(tools, idem_key or f"job_complete:{job_id}", explicit_key=idempotency_key),
                payload,
                reasoning_removed=reasoning_removed,
                links_repaired=links_repaired,
            )
            if is_s05 and job_record is not None
            else payload
        )

        def _payload_identity(all_files: dict[str, Any]) -> tuple[dict[str, Any], str]:
            str_files = {k: rev_texts[k] if k in rev_texts else str(v) for k, v in all_files.items()}
            fresh, key = tools._completion_identity(job_id, str_files, page_keys)
            return {k: commit_pages[k] if k in commit_pages else v for k, v in fresh.items()}, key

        commit_receipt, files, idem_key = tools.stage_execution.commit_job_output_files(
            page_files=commit_pages,
            payload=job_file_payload,
            safe_job_filename=safe_name,
            write_scopes=list(ticket.write_scopes),
            idempotency_key=idempotency_key,
            identity_fn=_payload_identity,
        )
        if is_s05 and job_record is not None and not idempotency_key and not commit_receipt.get("duplicate"):
            final_rec = _build_completed_record(
                job_record,
                idem_key,
                _receipt_ref(tools, idem_key, explicit_key=None),
                payload,
                reasoning_removed=reasoning_removed,
                links_repaired=links_repaired,
            )
            tools.stage_execution.write_job_file(safe_name, final_rec)
    else:
        if idempotency_key:
            files = dict(commit_pages)
            idem_key = idempotency_key
            commit_digest = call_digest
        else:
            fresh_str, idem_key = tools._completion_identity(job_id, dict(rev_texts), page_keys)
            files = {k: commit_pages[k] if k in commit_pages else v for k, v in fresh_str.items()}
            commit_digest = None
        commit_receipt = commit_files_idempotent(tools.workspace_root, files, idem_key, payload_digest=commit_digest)

    rev_run_id = tools.fsm.ensure_run_id()
    proposals: list[dict[str, Any]] = []
    proposal_requests: list[dict[str, Any]] = []
    if not commit_receipt.get("duplicate"):
        store = RevisionStore(tools.layout, rev_run_id)
        base_revisions = _job_base_revisions(job_record)
        pending_person = {str(e["path"]): e for e in rework.get("pending_person_edits") or ()}
        for page_path in files:
            if page_path in page_keys:
                actor_ov, reason_ov = rework["revision_meta"].get(page_path, (None, None))
                page_links = [r for r in links_repaired if r["page"] == page_path]
                if actor_ov == "runtime":
                    if pe := pending_person.get(page_path):
                        store.record_person_edit(page_path, str(pe["text"]), base_revision=pe.get("base_revision"), reason="external_edit")
                    store.record_runtime_rewrite(page_path, rev_texts[page_path], reason=reason_ov or "merge", base_revision=base_revisions.get(page_path), job_id=job_id, links_repaired=page_links)
                else:
                    store.record_worker_commit(page_path, rev_texts[page_path], agent_id=effective_agent, job_id=job_id, base_revision=base_revisions.get(page_path), reason=reason_ov, links_repaired=page_links)
        pre_req = capture_interaction_requests_state(tools.workspace_root) if rework["pending_proposals"] else None
        proposals, proposal_requests = finalize_rework_proposals(
            tools.workspace_root, tools.layout, rework["pending_proposals"],
            job_id=job_id, actor=effective_agent, run_id=rev_run_id, state_version=tools.fsm.state_version,
        )
        if pre_req is not None and (proposals or proposal_requests):
            reconcile_rework_artifacts_in_wave_baseline(tools.workspace_root, proposals=proposals, interaction_requests=proposal_requests, pre_requests_stat=pre_req[0], pre_requests_sha256=pre_req[1])

    accepted = tools._accept_reviews(reviews, job_id, effective_agent, payload or {})
    tools.lease_manager.verify_lease(ticket, effective_agent, job_id, ticket.charter_hash or None, claimed_attempt=ticket.attempt)
    if is_s05 and job_record is not None and not payload and not commit_receipt.get("duplicate"):
        completed_rec = _build_completed_record(
            job_record, idem_key, _receipt_ref(tools, idem_key, explicit_key=idempotency_key), None,
            reasoning_removed=reasoning_removed, links_repaired=links_repaired,
        )
        tools.stage_execution.write_job_file(safe_name, completed_rec)
    record_job_completed_journal(tools, job_id, job_record, rev_run_id, effective_agent, commit_receipt, accepted)

    # Step 10: Return next ActionEnvelope + backward-compatible MCP payload
    details, envelope = _step10_envelope(tools, job_id, effective_agent, commit_receipt, accepted.get("blocked"))
    if accepted.get("blocked"):
        response: dict[str, Any] = {**accepted["blocked"], "job_id": job_id, "details": details, "envelope": envelope}
    else:
        response = {
            **accepted["fields"],
            "status": "ACCEPTED",
            "job_id": job_id,
            "agent_id": agent_id,
            "pages_committed": len(
                [k for k in commit_receipt["committed_files"] if not k.startswith(tools.layout.rel("jobs_dir") + "/")]
            ),
            "payload_accepted": bool(payload),
            "lease_verified": True,
            "writes_performed": len(commit_receipt["committed_files"]),
            "idempotency_key": idem_key,
            "receipt_id": commit_receipt["receipt_id"],
            "details": details,
            "envelope": envelope,
        }
        attach_normalization_to_record(response, reasoning_removed=reasoning_removed, links_repaired=links_repaired)
        if rework["surgical_patches"]:
            response["surgical_patches"] = rework["surgical_patches"]
        if proposals:
            response["proposals"] = proposals
        if proposal_requests:
            response["interaction_requests"] = proposal_requests
    if post_commit is not None and (blocked := post_commit()) is not None:
        return _wrap_job_result(tools, job_id, blocked, default_action="BLOCKED")
    response = _wrap_job_result(tools, job_id, response)
    if idempotency_key:
        written = write_receipt_file(
            tools.workspace_root, _completion_receipt_filename(idempotency_key),
            {"idempotency_key": idempotency_key, "payload_digest": call_digest, "job_id": job_id, "response": response},
        )
        reconcile_idempotency_receipt_in_wave_baseline(tools.workspace_root, written)
    return response


__all__ = ["complete_job_in_order"]
