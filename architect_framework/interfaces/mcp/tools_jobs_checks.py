"""Steps 6-8 (path containment, payload size caps, secret scan, and hand-in checks) for ``complete_job_in_order``."""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.job_check_runners import handle_job_handin_or_refuse
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.lease_manager import LeaseTicket, assert_independent_reviewer
from architect_framework.application.kernel.lease_store import (
    is_finite_number,
    validate_lease_attempt,
    validate_worker_identity,
)
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import corrupt_error
from architect_framework.application.stages.repair_impact import pending_pages
from architect_framework.application.stages.stage3_blueprint import frontmatter_page_class as _frontmatter_page_class
from architect_framework.application.stages.stage3_envelope import verify_job_attempt
from architect_framework.application.stages.stage3_wave import authored_pages, committed_digests
from architect_framework.application.stages.stage4_findings import normalize_critic_finding
from architect_framework.application.stages.stage4_lineage import (
    SEVERITIES as _CRITIC_SEVERITIES,
    VERDICTS as _CRITIC_VERDICTS,
    page_digests,
)
from architect_framework.domain.errors import LeaseError, SchemaError, SecurityError, TamperError
from architect_framework.interfaces.mcp.http_limits import MAX_CALL_BYTES, MAX_PAGE_BYTES, MAX_PAGES_PER_CALL


def _validate_non_empty_token_field(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or "\x00" in value or not value.strip() or value != value.strip():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Invalid {field}: expected a non-empty exact string.")
    return value


def build_lease_ticket(lease_token: Mapping[str, Any]) -> LeaseTicket:
    """Construct and validate a ``LeaseTicket`` from a mapping without consuming it."""
    if not isinstance(lease_token, Mapping):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Malformed lease token: expected mapping.")
    raw_issued = lease_token.get("issued_at", 0.0)
    raw_expires = lease_token.get("expires_at", 0.0)
    if not is_finite_number(raw_issued) or not is_finite_number(raw_expires):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Lease timestamps must be finite numbers.")
    scopes = lease_token.get("write_scopes", [])
    if not isinstance(scopes, Sequence) or isinstance(scopes, (str, bytes)) or not all(isinstance(s, str) for s in scopes):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Malformed lease write_scopes.")
    charter_hash = lease_token.get("charter_hash", "")
    if not isinstance(charter_hash, str) or "\x00" in charter_hash:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Malformed lease charter_hash.")
    job_id_str = str(lease_token.get("job_id", ""))
    raw_attempt = lease_token.get("attempt")
    attempt = validate_lease_attempt(raw_attempt, label="ticket", job_id=job_id_str) if raw_attempt is not None else None
    return LeaseTicket(
        run_id=str(lease_token.get("run_id", "")),
        job_id=job_id_str,
        agent_id=str(lease_token.get("agent_id", "")),
        charter_hash=charter_hash,
        write_scopes=list(scopes),
        issued_at=float(raw_issued),
        expires_at=float(raw_expires),
        signature=str(lease_token.get("signature", "")),
        attempt=attempt,
    )


def _check_memory_lease_readonly(
    tools: Any,
    ticket: LeaseTicket,
    lease_token: Mapping[str, Any] | None,
    job_id: str,
    job_record: Mapping[str, Any] | None,
) -> None:
    mgr = tools.lease_manager
    if ticket.job_id in mgr._revoked:
        raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {ticket.job_id} has been revoked.")
    now = mgr.clock()
    hard_cap = float(ticket.issued_at) + float(mgr.max_total_s)
    if now > float(ticket.expires_at) or now > hard_cap:
        expired_at = min(float(ticket.expires_at), hard_cap)
        raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {ticket.job_id} expired at {expired_at}.")
    verify_job_attempt(tools.workspace_root, job_id, lease_token)
    if ticket.job_id not in mgr._issued:
        raise LeaseError("ERR-LEASE-STALE", f"The runtime holds no lease for job {ticket.job_id}.")
    latest_attempt = mgr._attempts.get(ticket.job_id)
    if ticket.attempt is not None and latest_attempt is not None and ticket.attempt != latest_attempt:
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {ticket.job_id} is from stale attempt {ticket.attempt}; current attempt is {latest_attempt}.",
        )
    if (
        isinstance(job_record, Mapping)
        and isinstance(job_record.get("attempt"), int)
        and not isinstance(job_record.get("attempt"), bool)
        and ticket.attempt is not None
        and ticket.attempt < job_record["attempt"]
    ):
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {job_id} is from an old attempt; current attempt is {job_record['attempt']}.",
        )
    latest_sig = mgr._latest_signatures.get(ticket.job_id)
    if latest_sig is not None and latest_sig != ticket.signature:
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {ticket.job_id} was superseded by a newer dispatch; this worker is stale.",
        )
    if ticket.signature in mgr._used or (
        ticket.attempt is not None and (ticket.job_id, ticket.attempt) in mgr._used_attempts
    ):
        raise LeaseError("ERR-LEASE-REPLAY", f"Lease for job {ticket.job_id} was already consumed; replay rejected.")


def step04_verify_lease_readonly(
    tools: Any,
    lease_token: Mapping[str, Any] | None,
    agent_id: str,
    job_id: str,
    leases_map: Mapping[str, Any] | None,
    job_record: Mapping[str, Any] | None = None,
) -> LeaseTicket:
    """Step 4 read-only lease verification aligned with P09-05 fencing without consuming the lease."""
    ticket = build_lease_ticket(lease_token if lease_token is not None else {})
    _validate_non_empty_token_field(ticket.run_id, field="ticket.run_id")
    _validate_non_empty_token_field(ticket.job_id, field="ticket.job_id")
    _validate_non_empty_token_field(ticket.signature, field="ticket.signature")
    validate_worker_identity(ticket.agent_id, role_label="ticket")
    validate_worker_identity(agent_id, role_label="claimed")
    if ticket.agent_id != agent_id:
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            f"Agent identity mismatch: ticket issued to {ticket.agent_id}, claimed by {agent_id}.",
        )
    if ticket.job_id != job_id:
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            f"Job ID mismatch: ticket issued for {ticket.job_id}, claimed for {job_id}.",
        )
    try:
        tools.lease_manager.key_provider.verify(ticket.payload_bytes(), ticket.signature)
    except (TamperError, TypeError, ValueError) as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Forged or tampered lease signature: {exc}") from exc
    store = tools.lease_manager.store
    if store is None:
        _check_memory_lease_readonly(tools, ticket, lease_token, job_id, job_record)
        return ticket
    active_leases = store._load() if leases_map is None else leases_map
    record = active_leases.get(ticket.job_id)
    if not isinstance(record, Mapping):
        verify_job_attempt(tools.workspace_root, job_id, lease_token)
        raise LeaseError("ERR-LEASE-STALE", f"The runtime holds no lease for job {ticket.job_id}.")
    if record.get("run_id") != ticket.run_id:
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            f"Run ID mismatch for job {job_id}: lease belongs to {record.get('run_id')}, ticket claimed {ticket.run_id}.",
        )
    if record.get("agent_id") != ticket.agent_id:
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            f"Agent identity mismatch for job {job_id}: lease issued to {record.get('agent_id')}, ticket claimed {ticket.agent_id}.",
        )
    if record.get("signature") != ticket.signature:
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {ticket.job_id} was superseded by a newer dispatch; this worker is stale.",
        )
    if ticket.attempt is not None and "attempt" in record and ticket.attempt != record["attempt"]:
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {job_id} is from stale attempt {ticket.attempt}; current attempt is {record['attempt']}.",
        )
    if (
        isinstance(job_record, Mapping)
        and isinstance(job_record.get("attempt"), int)
        and not isinstance(job_record.get("attempt"), bool)
        and ticket.attempt is not None
        and ticket.attempt < job_record["attempt"]
    ):
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {job_id} is from an old attempt; current attempt is {job_record['attempt']}.",
        )
    if record.get("status") == "revoked":
        raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {ticket.job_id} has been revoked.")
    if record.get("status") == "used":
        raise LeaseError("ERR-LEASE-REPLAY", f"Lease for job {ticket.job_id} was already consumed; replay rejected.")
    if not is_finite_number(record.get("issued_at")) or not is_finite_number(record.get("expires_at")):
        raise corrupt_error(store.path, "lease_store", f"invalid lease timestamps for {ticket.job_id!r}")
    now = store.clock()
    hard_cap = float(record["issued_at"]) + float(store.max_total_s)
    if now > float(record["expires_at"]) or now > hard_cap:
        expired_at = min(float(record["expires_at"]), hard_cap)
        raise LeaseError("ERR-LEASE-EXPIRED", f"Lease for job {ticket.job_id} expired at {expired_at}.")
    return ticket


def _is_unchanged_job_replay_page(tools: Any, job_id: str, rel_path: str, content: str) -> bool:
    authored = authored_pages(tools.workspace_root, [rel_path]) - set(pending_pages(tools.workspace_root))
    if rel_path not in authored:
        return False
    entry = committed_digests(tools.workspace_root).get(rel_path)
    if entry is None:
        return False
    rec_key, rec_digest = entry
    if not rec_key.startswith(f"job_complete:{job_id}:"):
        return False
    raw_bytes = content.encode("utf-8")
    return rec_digest in {
        hashlib.sha256(raw_bytes).hexdigest(),
        hashlib.sha256(raw_bytes.replace(b"\r\n", b"\n")).hexdigest(),
    }


def step06_check_paths(
    tools: Any,
    job_id: str,
    safe_name: str,
    pages: Mapping[str, Any] | None,
    ticket: LeaseTicket,
    job_record: Mapping[str, Any] | None,
    is_s05: bool,
    idempotency_key: str | None = None,
) -> dict[str, str]:
    """Enforce PathGuard root containment, no unauthorized control paths, and exact target_paths/write_scopes."""
    control_prefix = tools.layout.root_name.strip("/") + "/"
    own_result = f"{tools.layout.rel('jobs_dir')}/{job_id}/result.json"
    record_scopes = list(job_record.get("write_scopes") or []) if is_s05 and job_record else None
    raw_targets = job_record.get("target_paths") if is_s05 and job_record else None
    declared_targets = (
        {Path(str(t)).as_posix() for t in raw_targets}
        if isinstance(raw_targets, Sequence) and not isinstance(raw_targets, (str, bytes))
        else None
    )
    files: dict[str, str] = {}
    for page_path, page_content in (pages or {}).items():
        raw = str(page_path)
        pp = Path(raw)
        if not raw or "\x00" in raw or raw.startswith("/") or ntpath.splitdrive(raw)[0] or os.path.splitdrive(raw)[0]:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe page_path: {page_path!r}")
        if pp.is_absolute() or ".." in pp.parts:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe page_path (absolute or traversal): {page_path!r}")
        target_full = PathGuard.assert_within_root(tools.workspace_root / pp, tools.workspace_root)
        rel_path = target_full.relative_to(tools.workspace_root).as_posix()
        if rel_path.startswith(control_prefix) and rel_path != own_result:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Control path {rel_path!r} cannot be written by job {job_id!r} (safe job file: {safe_name}).",
            )
        try:
            PathGuard.assert_write_scope(target_full, list(ticket.write_scopes), tools.workspace_root)
            if record_scopes is not None:
                PathGuard.assert_write_scope(target_full, record_scopes, tools.workspace_root)
            if declared_targets is not None and rel_path not in declared_targets:
                raise SecurityError(
                    "ERR-UNAUTHORIZED-WRITE",
                    f"Path {rel_path!r} is outside exact target_paths for job {job_id!r}.",
                )
        except SecurityError:
            if idempotency_key or not _is_unchanged_job_replay_page(tools, job_id, rel_path, str(page_content)):
                raise
        files[rel_path] = str(page_content)
    return files


def step07_check_sizes(page_files: Mapping[str, str], payload: Mapping[str, Any] | None) -> dict[str, str]:
    """Enforce http_limits per-page, per-call byte limits, and page-count cap before content scanning."""
    texts = dict(page_files)
    if payload:
        texts["payload"] = json.dumps(payload, indent=2)
    sizes = {name: len(text.encode("utf-8")) for name, text in texts.items()}
    oversized = [name for name, size in sizes.items() if size > MAX_PAGE_BYTES]
    if oversized or len(page_files) > MAX_PAGES_PER_CALL or sum(sizes.values()) > MAX_CALL_BYTES:
        raise SecurityError(
            "ERR-CONTENT-TOO-LARGE",
            f"{len(texts)} item(s), {sum(sizes.values())} bytes; limits: {MAX_PAGE_BYTES} bytes per page, "
            f"{MAX_CALL_BYTES} per call, {MAX_PAGES_PER_CALL} pages per call; too large: {oversized[:5]}. "
            "No files were written.",
        )
    return texts


def _validate_critic_payload_readonly(tools: Any, payload: Mapping[str, Any]) -> None:
    verdict = payload.get("verdict")
    findings = payload.get("findings")
    well_formed = isinstance(findings, list) and all(
        isinstance(f, Mapping)
        and f.get("severity") in _CRITIC_SEVERITIES
        and isinstance(f.get("error_code"), str)
        and isinstance(f.get("message"), str)
        for f in findings
    )
    if (
        payload.get("schema_version") != "ReviewCriticResult/v1"
        or payload.get("status") != "COMPLETED"
        or verdict not in _CRITIC_VERDICTS
        or not well_formed
    ):
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            "the critic result does not match ReviewCriticResult/v1; it was not recorded.",
        )
    normalized = [normalize_critic_finding(finding) for finding in findings]
    named = sorted({str(finding["page"]) for finding in normalized if finding["page"]})
    if named:
        PathGuard.assert_page_paths(named, tools.workspace_root)
    if verdict == "FAIL":
        pages = page_digests(tools.workspace_root)
        if not named or any(p not in pages for p in named):
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                "a FAIL verdict must name, in its findings, the existing pages to rework.",
            )


def step08_check_content(
    tools: Any,
    job_id: str,
    texts: Mapping[str, str],
    page_files: Mapping[str, str],
    payload: Mapping[str, Any] | None,
) -> frozenset[str] | dict[str, Any]:
    """Run secret scan, pending review checks, and full E-15 hand-in checks without writing target pages."""
    findings = [finding for name, text in texts.items() for finding in tools.scanner.scan_text(text, name)]
    if findings:
        raise SecurityError("ERR-SECRET-IN-ARTIFACT", f"{'; '.join(findings[:5])}. No files were written.")
    reviews = tools._pending_reviews(job_id, payload)
    if "critic" in reviews and payload is not None:
        _validate_critic_payload_readonly(tools, payload)
    if getattr(tools, "layout", None) is not None:
        ask_user = handle_job_handin_or_refuse(tools, job_id, page_files=page_files, payload=payload)
        if ask_user is not None:
            return ask_user
    return reviews




def read_job_record(job_path: Path) -> dict[str, Any] | None:
    """Read and validate an S05.2 job record JSON object if present."""
    if not job_path.exists() and not job_path.is_symlink():
        return None
    if job_path.is_symlink() or not job_path.is_file():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Job file {job_path.name} is not a regular file.")
    try:
        data = json.loads(job_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Job file {job_path.name} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Job file {job_path.name} must contain a JSON object.")
    return data


def _review_authors(tools: Any, job_id: str, run_id: str, *, kind: str = "") -> set[str]:
    authors: set[str] = set()
    if job_id.startswith("review:") or kind == "review":
        authors.update(tools.stage_execution.critic.author_agent_ids())
        jobs_dir = tools.layout.path("jobs_dir")
        if jobs_dir.is_dir():
            for entry in jobs_dir.glob("*.json"):
                doc = read_job_record(entry)
                if doc and str(doc.get("kind") or "") == "wave" and doc.get("agent_id"):
                    val = str(doc["agent_id"]).strip()
                    if val:
                        authors.add(val)
        store = RevisionStore(tools.layout, run_id or None)
        for page_rel in page_digests(tools.workspace_root):
            for rev in store.history(page_rel):
                author = rev.author_agent_id()
                if author:
                    authors.add(author)
    if job_id.startswith("audit:"):
        harvester = tools.stage_execution.audit.harvester_agent()
        if harvester and str(harvester).strip():
            authors.add(str(harvester).strip())
    return authors


def step05_check_identity(
    tools: Any,
    job_id: str,
    agent_id: str,
    ticket: LeaseTicket | None,
    job_record: Mapping[str, Any] | None,
    is_s05: bool,
    run_id: str,
) -> str:
    """Enforce reviewer/auditor independence and expected job agent_id match."""
    del ticket
    claimed_agent = agent_id
    kind = str(job_record.get("kind") or "") if is_s05 and job_record else ""
    if job_id.startswith("review:") or kind == "review":
        tools.stage_execution.critic.assert_reviewer_allowed(claimed_agent)
        assert_independent_reviewer(claimed_agent, _review_authors(tools, job_id, run_id, kind=kind))
    elif job_id.startswith("audit:"):
        assert_independent_reviewer(claimed_agent, _review_authors(tools, job_id, run_id, kind=kind))
    if is_s05 and job_record and job_record.get("agent_id"):
        expected_agent = str(job_record["agent_id"])
        if claimed_agent != expected_agent:
            raise SecurityError(
                "ERR-UNAUTHORIZED-WRITE",
                f"Agent identity mismatch: job {job_id!r} expects agent {expected_agent!r}, got {claimed_agent!r}.",
            )
    return claimed_agent

__all__ = [
    "_frontmatter_page_class",
    "read_job_record",
    "step05_check_identity",
    "build_lease_ticket",
    "step04_verify_lease_readonly",
    "step06_check_paths",
    "step07_check_sizes",
    "step08_check_content",
]
