"""The task envelope a Stage 3 worker receives, and the permission boundary around it (task M4-03).

An envelope holds only what one page needs: the ledger clauses of its context, the contract of the frame that owns it,
the template identity, its dependencies and the write scope its lease allows. Sources and the frame contract are
bounded by the context token budget constant; what does not fit is counted, never silently cut mid-way.
``snapshot`` and ``out_of_scope`` let the leader refuse the writes a worker made outside its declared scope.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Mapping, Sequence

from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.change.section_patch import attach_rework_job_fields
from architect_framework.application.kernel.context_broker import CONTEXT_TOKEN_BUDGET, SkillContextBroker
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.observability_store import job_trace_fields
from architect_framework.application.stages.prompt_isolation import apply_envelope_isolation
from architect_framework.application.stages.stage2_allocation import select_envelope_clauses
from architect_framework.application.stages.stage3_pointer_prompt import (
    MAX_SUBAGENT_PROMPT_CHARS as MAX_SUBAGENT_PROMPT_CHARS,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    POINTER_PROMPT_INSTRUCTION as POINTER_PROMPT_INSTRUCTION,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    build_pointer_prompt as build_pointer_prompt,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    pointer_prompt_for_job as pointer_prompt_for_job,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    resolve_job_context,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    safe_job_name as safe_job_name,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    validate_pointer_prompt as validate_pointer_prompt,
)
from architect_framework.application.stages.stage3_wave_budget import envelope_budget_report, validate_token_budget
from architect_framework.application.stages.stage3_wave_scope import (
    collect_target_paths,
    validate_envelope_scope,
)
from architect_framework.application.stages.stage3_wave_scope import (
    out_of_scope as out_of_scope,
)
from architect_framework.application.stages.stage3_wave_scope import (
    resolve_job_write_scopes as resolve_job_write_scopes,
)
from architect_framework.application.stages.stage3_wave_scope import (
    snapshot as snapshot,
)
from architect_framework.application.stages.stage3_wave_scope import (
    validate_wave_target as validate_wave_target,
)
from architect_framework.application.stages.stage3_wave_scope import (
    wave_write_scopes as wave_write_scopes,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, SchemaError
from architect_framework.domain.models.isolated_prompt import IsolatedPrompt
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")


def assemble_envelope(
    *, job_id: str, node: Mapping[str, Any], template_identity: str, write_scopes: Sequence[str],
    clauses: Iterable[Mapping[str, Any]], frame_contract: str | None, budget: int | None = None,
    context: Mapping[str, Any] | None = None, instructions: str | None = None,
    owned_clause_ids: Sequence[str] | None = None, reference_clauses: Iterable[Mapping[str, Any]] = (),
    workspace_root: Path | str | None = None,
) -> dict[str, Any]:
    """The envelope of one page job, carrying every owned clause (pointer over budget) within ``budget`` tokens."""
    if budget is None:
        budget = SkillContextBroker.default_token_budget()
    budget = validate_token_budget(budget, limit=CONTEXT_TOKEN_BUDGET, label="token_budget")
    for scope in write_scopes:
        validate_envelope_scope(scope)
    spent = 0
    contract = None
    if frame_contract:
        cost = SkillContextBroker.estimate_tokens(frame_contract)
        if cost <= budget:
            contract, spent = frame_contract, cost
    sources, spent, omitted = select_envelope_clauses(
        node, clauses, budget=budget, spent=spent, estimate_tokens=SkillContextBroker.estimate_tokens,
        owned_clause_ids=owned_clause_ids, reference_clauses=reference_clauses,
    )
    sys_inst = instructions if isinstance(instructions, str) else None
    isolated_prompt = IsolatedPrompt.wrap_job_envelope(job_id=job_id, sources=sources, frame_contract=contract, instructions=sys_inst).render_prompt_bundle()
    envelope = {
        "job_id": job_id, "target_path": str(node["path"]),
        "page_class": str(node.get("page_class", "")), "owner_skill": str(node.get("owner_skill", "")),
        "template": {"identity": template_identity, "path": str(node.get("resolved_template_path", ""))},
        "frame_contract": contract,
        "sources": sources,
        "isolated_prompt": isolated_prompt,
        "omitted_sources": omitted,
        "depends_on": list(node.get("depends_on") or []),
        "write_scopes": list(write_scopes),
        "tokens": spent,
        "token_budget": budget,
        "budget_report": envelope_budget_report(
            tokens_used=spent, token_budget=budget, omitted_count=omitted, frame_contract_included=contract is not None
        ),
        "context": dict(context) if context is not None else {},
    }
    if isinstance(instructions, str) and instructions.strip():
        envelope["instructions"] = instructions
    return apply_envelope_isolation(envelope, workspace_root=workspace_root, instructions=instructions)


def load_job_record_schema(contracts_repo: Any | None = None) -> dict[str, Any]:
    """Load the S05.2 ``job_record`` JSON Schema definition from ``contracts/schemas/run-surface.schema.json``."""
    try:
        if contracts_repo is not None:
            doc = contracts_repo.load_file("schemas/run-surface.schema.json")
        else:
            schema_path = Path(__file__).resolve().parents[3] / "contracts" / "schemas" / "run-surface.schema.json"
            doc = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read run-surface schema: {exc}") from exc
    defs = doc.get("$defs") if isinstance(doc, Mapping) else None
    if not isinstance(defs, Mapping) or "job_record" not in defs:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "run-surface.schema.json is missing $defs.job_record")
    return {"$ref": "#/$defs/job_record", "$defs": dict(defs)}


def validate_job_record(record: Mapping[str, Any], *, contracts_repo: Any | None = None) -> None:
    """Validate ``record`` against the S05.2 ``job_record`` schema (SPEC_05 S05.2)."""
    schema = load_job_record_schema(contracts_repo)
    try:
        jsonschema.Draft202012Validator(schema).validate(dict(record))
    except jsonschema.ValidationError as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Invalid S05.2 job record: {exc.message}") from exc


def _read_json_dict(path: Path, label: str) -> dict[str, Any] | None:
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is not a regular file")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is unreadable: {exc}") from exc
    if not isinstance(data, dict):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} must be a JSON object")
    return data


def _read_existing_job_record(path: Path) -> dict[str, Any] | None:
    return _read_json_dict(path, f"Job file {path.name}")


def next_job_attempt(
    workspace_root: Path | str, run_id: str, job_id: str, memory_attempts: Mapping[tuple[str, str], int] | None = None,
) -> int:
    """Return the next attempt number (>= 1) for ``(run_id, job_id)``, incrementing on re-issue (SPEC_05 S05.2)."""
    job_path = layout_for(workspace_root).path("job_file", name=safe_job_name(job_id))
    existing = _read_existing_job_record(job_path)
    disk_attempt = 0
    if existing and existing.get("run_id") == run_id and existing.get("job_id") == job_id:
        raw_attempt = existing.get("attempt")
        if isinstance(raw_attempt, int) and not isinstance(raw_attempt, bool) and raw_attempt >= 1:
            disk_attempt = raw_attempt
    mem_attempt = int((memory_attempts or {}).get((run_id, job_id), 0))
    return max(disk_attempt, mem_attempt) + 1


def _source_snapshot_digest(root: Path, job: Mapping[str, Any]) -> str:
    explicit = job.get("source_snapshot_sha256")
    if isinstance(explicit, str) and explicit:
        return explicit
    data = _read_json_dict(layout_for(root).path("source_snapshot"), "source-snapshot.json")
    return str(data.get("snapshot_sha256") or data.get("sha256") or "") if data else ""


def _collect_job_inputs(root: Path, job: Mapping[str, Any]) -> list[dict[str, str]]:
    explicit = job.get("inputs")
    if isinstance(explicit, Sequence) and not isinstance(explicit, (str, bytes)):
        return [{"path": str(item["path"]), "sha256": str(item.get("sha256") or "")} for item in explicit if isinstance(item, Mapping) and item.get("path")]
    job_input = job.get("input")
    if not isinstance(job_input, Mapping):
        return []
    collected: list[dict[str, str]] = []
    pages = job_input.get("pages")
    if isinstance(pages, Mapping):
        collected.extend({"path": str(rel), "sha256": str(pages[rel])} for rel in sorted(pages))
    for key in sorted(job_input):
        val = job_input[key]
        if not isinstance(val, str) or not val or "\x00" in val or val.startswith("/"):
            continue
        candidate = Path(val)
        if candidate.is_absolute() or ".." in candidate.parts or is_secret_path(candidate):
            continue
        full = root / candidate
        if full.is_file() and not full.is_symlink():
            PathGuard.assert_within_root(full, root)
            collected.append({"path": candidate.as_posix(), "sha256": hashlib.sha256(full.read_bytes()).hexdigest()})
    return collected


def build_job_record(
    workspace_root: Path | str, *, job: Mapping[str, Any], run_id: str, attempt: int,
    lease: Mapping[str, Any], status: str = "LEASED",
) -> dict[str, Any]:
    """Build an S05.2 job record carrying all required and optional S05.2 fields (SPEC_05 S05.2)."""
    root = Path(workspace_root).resolve()
    job_id = str(job["job_id"])
    kind = str(job.get("kind") or job_id.partition(":")[0].partition("--")[0] or "job")
    agent_id = str(job.get("agent_id") or job.get("target_agent") or job.get("owner_skill") or "")
    owner_skill = str(job.get("owner_skill") or job.get("target_agent") or agent_id)
    frame_digest = str(job.get("frame_digest") or pinned_digest(root, run_id) or "")
    target_paths = collect_target_paths(job)
    write_scopes = resolve_job_write_scopes(root, job)
    context = resolve_job_context(root, job, run_id=run_id, owner_skill=owner_skill, target_paths=target_paths)
    job_trace, run_trace = job_trace_fields(root, run_id=run_id, job=job)
    record: dict[str, Any] = {
        "schema_version": "aaf-job-record/v1", "job_id": job_id, "trace_id": job_trace, "run_trace_id": run_trace, "kind": kind,
        "stage": str(job.get("stage") or "stage3"), "run_id": run_id, "attempt": int(attempt),
        "agent_id": agent_id, "owner_skill": owner_skill,
        "frame_digest": frame_digest,
        "inputs": _collect_job_inputs(root, job), "source_snapshot_sha256": _source_snapshot_digest(root, job),
        "target_paths": target_paths, "write_scopes": write_scopes,
        "context": context,
        "lease": {
            "token_id": str(lease.get("token_id") or lease.get("signature") or ""),
            "issued_at": lease["issued_at"], "expires_at": lease["expires_at"],
        },
        "host_dispatch_id": job.get("host_dispatch_id"), "status": status,
        "result_ref": job.get("result_ref"), "idempotency_key": job.get("idempotency_key"),
    }
    instructions = job.get("instructions") or job.get("prompt") or job.get("subagent_prompt")
    if isinstance(instructions, str) and instructions:
        record["instructions"] = instructions
    if isinstance(job.get("charter"), str) and job["charter"]:
        record["charter"] = job["charter"]
    output_schema = job.get("output_schema") or job.get("output_schema_ref")
    if isinstance(output_schema, str) and output_schema:
        record["output_schema"] = output_schema
    if isinstance(job.get("input"), Mapping):
        record["input"] = dict(job["input"])
    attach_rework_job_fields(root, job, record)
    return record


def verify_job_attempt(workspace_root: Path | str, job_id: str, lease_token: Mapping[str, Any] | None) -> None:
    """Refuse completion of an old attempt with ``ERR-LEASE-STALE`` (SPEC_05 S05.2)."""
    if lease_token is None:
        return
    job_path = layout_for(workspace_root).path("job_file", name=safe_job_name(job_id))
    record = _read_existing_job_record(job_path)
    if record is None or "attempt" not in record or not isinstance(record.get("lease"), Mapping):
        return
    token_id = str(lease_token.get("token_id") or lease_token.get("signature") or "")
    expected_token = str(record["lease"].get("token_id") or "")
    claimed_attempt = lease_token.get("attempt")
    stale_attempt = claimed_attempt is not None and claimed_attempt != record["attempt"]
    if stale_attempt or (expected_token and token_id != expected_token):
        raise LeaseError(
            "ERR-LEASE-STALE",
            f"Lease for job {job_id} is from an old attempt; current attempt is {record['attempt']}. "
            "Request a new lease by stepping the run again.",
        )


def issue_job_lease(run_service: Any, job: Mapping[str, Any]) -> dict[str, Any]:
    """Mint a lease for ``job``, increment its S05.2 attempt, validate, and persist ``job_file``."""
    run_id = run_service.fsm.ensure_run_id()
    job_id = str(job["job_id"])
    safe_name = safe_job_name(job_id)
    attempts = run_service.__dict__.setdefault("_job_attempts", {})
    attempt = next_job_attempt(run_service.workspace_root, run_id, job_id, attempts)
    base_charter = str(job.get("charter_hash") or "")
    charter_hash = f"{base_charter}#attempt:{attempt}" if base_charter else f"attempt:{attempt}"
    scopes = resolve_job_write_scopes(run_service.workspace_root, job)
    from architect_framework.application.stages.stage3_wave_audit import capture_wave_audit_baseline  # noqa: PLC0415

    is_wave = str(job.get("kind") or "") == "wave" or job_id.startswith("wave:")
    if is_wave:
        capture_wave_audit_baseline(run_service.workspace_root, run_id=run_id, job_id=job_id, scopes=scopes, contracts_repo=run_service.contracts_repo, phase="leasing")
    lease = run_service.lease_manager.mint_lease(run_id, job_id, job["target_agent"], charter_hash, scopes)
    lease_dict = asdict(lease)
    record = build_job_record(run_service.workspace_root, job=job, run_id=run_id, attempt=attempt, lease=lease_dict)
    validate_job_record(record, contracts_repo=run_service.contracts_repo)
    run_service.stage_execution.write_job_file(safe_name, record)
    run_service.stage_execution.record_job_dispatched(record, attempt)
    attempts[(run_id, job_id)] = attempt
    if str(record.get("kind") or "") == "wave":
        capture_wave_audit_baseline(run_service.workspace_root, run_id=run_id, job_id=job_id, scopes=scopes, contracts_repo=run_service.contracts_repo)
    return lease_dict
