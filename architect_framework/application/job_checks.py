"""Job hand-in verification table, hidden source-text checks, and E-15 orchestrator (SPEC_14 S14.12, SPEC_12 S12.1)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.job_check_runners import run_extra_handin_checks
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError
from architect_framework.domain.models.evidence import EvidenceRef
from architect_framework.domain.models.task_envelope import TaskEnvelope, TaskInputRef
from architect_framework.domain.models.task_result import TaskResult
from architect_framework.domain.models.violation import Violation
from architect_framework.domain.specifications.task_specs.polarity_and_instruction import PolarityAndInstructionSpec
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.domain.utils.source_encoding import read_source_file

CHECKS_BY_JOB_KIND: dict[str, tuple[str, ...]] = {
    "wave.author": ("e13_block_removed", "page_class", "required_sections", "form_fence", "provenance", "links_and_ids", "quotes", "hidden_text"),
    "section_rework": ("e13_block_removed", "page_class", "required_sections", "form_fence", "provenance", "links_and_ids", "quotes", "hidden_text"),
    "harvest.shard": ("result_schema", "evidence_quotes", "hidden_text"),
    "probe": ("result_schema", "evidence_quotes", "hidden_text"),
    "audit": ("result_schema", "evidence_quotes", "hidden_text"),
    "decision.review": ("result_schema", "evidence_quotes", "hidden_text"),
    "review.critic": ("result_schema", "evidence_quotes", "hidden_text"),
    "review.consistency": ("evidence_quotes", "hidden_text"),
}

_KIND_ALIASES: dict[str, str] = {
    "wave": "wave.author", "wave.author": "wave.author", "rework": "section_rework", "section_rework": "section_rework",
    "harvest": "harvest.shard", "harvest.shard": "harvest.shard", "probe": "probe", "audit": "audit",
    "decide": "decision.review", "decision": "decision.review", "decision.review": "decision.review",
    "review": "review.critic", "critic": "review.critic", "review.critic": "review.critic",
    "review:consistency": "review.consistency", "consistency": "review.consistency", "review.consistency": "review.consistency",
}
_META_OPTION_IDS = frozenset({"none_of_these", "abstain", "defer", "none", "skip", "approve", "reject", "ok", "try_again", "stop"})
_CONTROL_QUESTION_IDS = frozenset({"approve_tree", "depth", "document_language", "document_language_custom", "rework_exhausted", "job_result_rejected"})


def resolve_job_kind(job_id: str, job_record: Mapping[str, Any] | None = None, *, pages: Mapping[str, str] | None = None) -> str:
    """Resolve canonical SPEC_14 S14.12 job kind from ``job_record`` or ``job_id``; fail closed on unknown."""
    raw_kind = str((job_record or {}).get("kind") or "").strip().lower()
    if raw_kind in _KIND_ALIASES:
        return _KIND_ALIASES[raw_kind]
    if pages and job_record is None:
        return "wave.author"
    full_id = str(job_id or "").strip().lower()
    if full_id in _KIND_ALIASES:
        return _KIND_ALIASES[full_id]
    prefix = full_id.partition(":")[0].partition("--")[0]
    if prefix in _KIND_ALIASES:
        return _KIND_ALIASES[prefix]
    raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Unknown job kind for job {job_id!r} (kind={raw_kind!r}).")


def checks_for_job_kind(job_kind: str) -> tuple[str, ...]:
    """Return the immutable check tuple for ``job_kind`` from ``CHECKS_BY_JOB_KIND``."""
    checks = CHECKS_BY_JOB_KIND.get(job_kind)
    if checks is None:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"No hand-in checks registered for job kind {job_kind!r}.")
    return checks


def _read_json_strict(path: Path, label: str) -> Any:
    if path.is_symlink():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"{label} must not be a symlink: {path.name}")
    if not path.exists():
        return None
    if not path.is_file():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is not a regular file: {path.name}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is unreadable or corrupt: {exc}") from exc


def _read_jsonl_strict(path: Path, label: str) -> list[dict[str, Any]]:
    if path.is_symlink():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"{label} must not be a symlink: {path.name}")
    if not path.exists():
        return []
    if not path.is_file():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is not a regular file: {path.name}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is unreadable: {exc}") from exc
    rows: list[dict[str, Any]] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        if not (line := raw.strip()):
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} line {lineno} invalid JSON: {exc}") from exc
        if not isinstance(row, dict):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} line {lineno} must be a JSON object")
        rows.append(row)
    return rows


def _read_source_file(root: Path, rel_path: str) -> str | None:
    if not rel_path or is_secret_path(rel_path):
        return None
    full = PathGuard.assert_within_root(root / rel_path, root)
    if full.is_symlink():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Source path must not be a symlink: {rel_path!r}")
    if not full.exists():
        return None
    if not full.is_file():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Source path is not a regular file: {rel_path!r}")
    try:
        decoded = read_source_file(full)
    except OSError as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Source file {rel_path!r} is unreadable: {exc}") from exc
    if decoded.ok and decoded.text is not None:
        return decoded.text
    return None


def collect_workspace_sources(
    workspace_root: Path | str, job_record: Mapping[str, Any] | None = None, source_texts: Mapping[str, str] | None = None,
) -> tuple[TaskInputRef, ...]:
    """Collect workspace source texts for V6 checks without ever opening secret-like paths."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    by_path = {Path(str(rel)).as_posix(): str(content or "") for rel, content in (source_texts or {}).items() if not is_secret_path(Path(str(rel)).as_posix())}
    candidate_paths: list[str] = []
    inputs = (job_record or {}).get("inputs")
    if isinstance(inputs, Sequence) and not isinstance(inputs, (str, bytes)):
        candidate_paths.extend(str(item["path"]) for item in inputs if isinstance(item, Mapping) and item.get("path"))
    inv = _read_json_strict(layout.path("source_inventory"), "source_inventory")
    if isinstance(inv, Mapping) and isinstance(inv.get("files"), list):
        candidate_paths.extend(str(e.get("rel_path") or e.get("path")) for e in inv["files"] if isinstance(e, Mapping) and (e.get("rel_path") or e.get("path")))
    snap = _read_json_strict(layout.path("source_snapshot"), "source_snapshot")
    if isinstance(snap, Mapping):
        files_val = snap.get("files")
        if isinstance(files_val, Mapping):
            candidate_paths.extend(str(p) for p in files_val)
        elif isinstance(files_val, list):
            candidate_paths.extend(str(e.get("rel_path") or e.get("path")) for e in files_val if isinstance(e, Mapping) and (e.get("rel_path") or e.get("path")))
    for raw_rel in candidate_paths:
        rel_str = Path(raw_rel).as_posix()
        if rel_str not in by_path and not is_secret_path(rel_str):
            if (content := _read_source_file(root, rel_str)) is not None:
                by_path[rel_str] = content
    return tuple(TaskInputRef(path=r, sha256=hashlib.sha256(by_path[r].encode("utf-8")).hexdigest(), role="untrusted_source", content=by_path[r]) for r in sorted(by_path))


def _append_unique(out: list[str], seen: set[str], value: Any) -> None:
    text = " ".join(str(value or "").split())
    if text and (key := text.lower()) not in _META_OPTION_IDS and key not in seen:
        seen.add(key)
        out.append(text)


def _collect_unselected_options(options: Any, chosen_tokens: set[str], out: list[str], seen: set[str]) -> None:
    if not isinstance(options, Sequence) or isinstance(options, (str, bytes)):
        return
    chosen_lower = {c.strip().lower() for c in chosen_tokens if str(c).strip()}
    for opt in options:
        if not isinstance(opt, Mapping):
            continue
        opt_id, label = str(opt.get("option_id") or opt.get("key") or opt.get("id") or "").strip(), str(opt.get("label") or "").strip()
        if not opt_id or opt_id.lower() in chosen_lower or (label and label.lower() in chosen_lower) or opt_id.lower() in _META_OPTION_IDS:
            continue
        _append_unique(out, seen, opt_id)
        if label and label.lower() != opt_id.lower():
            _append_unique(out, seen, label)


def _collect_ledger_rejected(ledger: Any, out: list[str], seen: set[str]) -> None:
    if ledger is None:
        return
    if not isinstance(ledger, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "canonical_ledger must be a JSON object")
    for excl in ledger.get("exclusions") or ():
        if isinstance(excl, Mapping):
            _append_unique(out, seen, excl.get("candidate"))
            _append_unique(out, seen, excl.get("summary"))
        elif isinstance(excl, str):
            _append_unique(out, seen, excl)
    for key in ("rejected", "rejected_claims", "rejected_options", "rejected_alternatives"):
        for item in ledger.get(key) or ():
            if isinstance(item, Mapping):
                for field in ("candidate", "summary", "option_id", "label", "name", "value"):
                    _append_unique(out, seen, item.get(field))
            else:
                _append_unique(out, seen, item)
    for list_key in ("clauses", "normative_clauses"):
        for clause in ledger.get(list_key) or ():
            if isinstance(clause, Mapping) and str(clause.get("status") or clause.get("polarity") or "").strip().lower() in ("rejected", "excluded", "forbidden"):
                _append_unique(out, seen, clause.get("summary") or clause.get("claim") or clause.get("text"))


def collect_rejected_claims(
    workspace_root: Path | str, *, extra_context: Mapping[str, Any] | None = None, job_record: Mapping[str, Any] | None = None,
) -> list[str]:
    """Collect rejected options/claims from context, Stage 0 answers, and canonical ledger exclusions."""
    layout = layout_for(Path(workspace_root).resolve())
    out: list[str] = []
    seen: set[str] = set()
    for ctx in (extra_context, (job_record or {}).get("context")):
        if isinstance(ctx, Mapping):
            for key in ("rejected_claims", "rejected_options", "rejected_alternatives", "exclusions"):
                for item in ctx.get(key) or ():
                    if isinstance(item, Mapping):
                        for field in ("candidate", "summary", "option_id", "label", "name", "value"):
                            _append_unique(out, seen, item.get(field))
                    else:
                        _append_unique(out, seen, item)
    _collect_ledger_rejected(_read_json_strict(layout.path("canonical_ledger"), "canonical_ledger"), out, seen)
    passport = _read_json_strict(layout.path("project_passport"), "project_passport")
    if isinstance(passport, Mapping):
        for key in ("rejected_claims", "rejected_options", "rejected_alternatives"):
            for item in passport.get(key) or ():
                _append_unique(out, seen, item)
    reqs = {str(r["request_id"]): r for r in _read_jsonl_strict(layout.path("interaction_requests"), "interaction_requests") if r.get("request_id")}
    for ans in _read_jsonl_strict(layout.path("interaction_answers"), "interaction_answers"):
        req = reqs.get(str(ans.get("request_id") or ""))
        qid = str((req or {}).get("question_id") or ans.get("question_id") or "")
        if qid.split(":", 1)[0] in _CONTROL_QUESTION_IDS or (req and req.get("type") == "APPROVAL"):
            continue
        chosen = {str(x) for x in (ans.get("option_ids") or ()) if str(x).strip()} | ({str(ans["text"]).strip()} if ans.get("text") else set())
        if req is not None:
            _collect_unselected_options(req.get("options"), chosen, out, seen)
        for key in ("rejected", "rejected_options", "rejected_claims"):
            if isinstance(raw_rej := ans.get(key), Sequence) and not isinstance(raw_rej, (str, bytes)):
                for item in raw_rej:
                    _append_unique(out, seen, item)
    clar_rows = _read_jsonl_strict(layout.path("clarifications"), "clarifications")
    stale_seqs = {r.get("stale_answer_seq") for r in clar_rows if r.get("record") == "stale"}
    clar_qs: dict[str, dict[str, Any]] = {}
    for idx, row in enumerate(clar_rows):
        qid = str(row.get("question_id") or "")
        if row.get("record") == "question" and qid:
            clar_qs[qid] = row
        elif row.get("record") == "answer" and qid and idx not in stale_seqs and qid not in _CONTROL_QUESTION_IDS:
            chosen = set()
            val = row.get("value")
            if isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
                chosen.update(str(v).strip() for v in val if str(v).strip())
            elif isinstance(val, str) and val.strip():
                chosen.update([val.strip(), *(p.strip() for p in val.split(",") if p.strip())])
            if isinstance(row.get("answer"), str) and row["answer"].strip():
                chosen.add(row["answer"].strip())
            if (q_rec := clar_qs.get(qid)) is not None:
                _collect_unselected_options(q_rec.get("options"), chosen, out, seen)
            for key in ("rejected", "rejected_options", "rejected_claims"):
                if isinstance(raw_rej := row.get(key), Sequence) and not isinstance(raw_rej, (str, bytes)):
                    for item in raw_rej:
                        _append_unique(out, seen, item)
    return out


def violation_to_problem(violation: Violation) -> dict[str, Any]:
    """Convert a domain ``Violation`` into the S14.12 problem dict ``{rule, path, line, message, hint}``."""
    return {"rule": violation.code, "path": violation.json_path, "line": 0, "message": violation.message, "hint": violation.remediation_hint}


def evaluate_hidden_source_text(
    workspace_root: Path | str, *, job_id: str, job_record: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None, pages: Mapping[str, str] | None = None,
    evidence_map: Mapping[str, Sequence[EvidenceRef]] | None = None, source_texts: Mapping[str, str] | None = None,
    extra_context: Mapping[str, Any] | None = None,
) -> tuple[Violation, ...]:
    """Run ``PolarityAndInstructionSpec`` (V6) against workspace sources, Stage 0 answers, and ledger rejections."""
    inputs = collect_workspace_sources(workspace_root, job_record=job_record, source_texts=source_texts)
    rejected = collect_rejected_claims(workspace_root, extra_context=extra_context, job_record=job_record)
    combined_payload: dict[str, Any] = dict(payload or {})
    if pages:
        combined_payload["__pages__"] = {str(k): str(v) for k, v in pages.items()}
    envelope = TaskEnvelope(
        task_id=str(job_id), task_kind=str((job_record or {}).get("kind") or "job"),
        decision_point_id="V6", contract_version="1.0.0", contract_hash="", prompt_template="",
        output_schema={}, inputs=inputs, specifications=("V6",), context={"rejected_claims": rejected},
    )
    result = TaskResult(
        task_id=str(job_id), task_kind=envelope.task_kind, payload=combined_payload,
        evidence_map={str(k): tuple(v) for k, v in (evidence_map or {}).items()},
    )
    return PolarityAndInstructionSpec().evaluate(envelope, result)


def check_hidden_source_text(
    workspace_root: Path | str, *, job_id: str, job_record: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None, pages: Mapping[str, str] | None = None,
    evidence_map: Mapping[str, Sequence[EvidenceRef]] | None = None, source_texts: Mapping[str, str] | None = None,
    extra_context: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], ...]:
    """Fail closed with typed ``SecurityError(ERR-V6-*)`` when ``PolarityAndInstructionSpec`` reports violations."""
    violations = evaluate_hidden_source_text(
        workspace_root, job_id=job_id, job_record=job_record, payload=payload,
        pages=pages, evidence_map=evidence_map, source_texts=source_texts, extra_context=extra_context,
    )
    if violations:
        problems = [violation_to_problem(v) for v in violations]
        first = violations[0]
        raise SecurityError(first.code, first.message, details={"problems": problems, "violations": [v.to_dict() for v in violations]})
    return ()


def check_job_handin(
    workspace_root: Path | str,
    *,
    job_id: str,
    job_record: Mapping[str, Any] | None = None,
    job_kind: str | None = None,
    payload: Mapping[str, Any] | None = None,
    pages: Mapping[str, str] | None = None,
    evidence_map: Mapping[str, Sequence[EvidenceRef]] | None = None,
    source_texts: Mapping[str, str] | None = None,
    extra_context: Mapping[str, Any] | None = None,
    contracts_repo: Any | None = None,
    asset_resolver: Any | None = None,
    frame_catalog: Any | None = None,
    raise_on_failure: bool = True,
) -> dict[str, Any]:
    """Run all registered E-15 hand-in checks for ``job_kind``."""
    kind = job_kind or resolve_job_kind(job_id, job_record, pages=pages)
    checks = checks_for_job_kind(kind)
    problems = run_extra_handin_checks(
        workspace_root, job_id=job_id, job_kind=kind, checks=checks, job_record=job_record,
        payload=payload, pages=pages, evidence_map=evidence_map, source_texts=source_texts,
        contracts_repo=contracts_repo, asset_resolver=asset_resolver, frame_catalog=frame_catalog,
    )
    if "hidden_text" in checks:
        try:
            check_hidden_source_text(
                workspace_root, job_id=job_id, job_record=job_record, payload=payload,
                pages=pages, evidence_map=evidence_map, source_texts=source_texts, extra_context=extra_context,
            )
        except SecurityError as exc:
            if raise_on_failure and not problems:
                raise
            sec_probs = exc.details.get("problems") if isinstance(exc.details, Mapping) else None
            if isinstance(sec_probs, list) and sec_probs:
                problems.extend(sec_probs)
            else:
                problems.append({"rule": exc.code, "path": "payload", "line": 0, "message": exc.message, "hint": "Remove tainted or rejected claims."})
    if problems and raise_on_failure:
        raise PipelineError(
            "ERR-JOB-RESULT-REJECTED",
            f"Job {job_id!r} hand-in failed ({len(problems)} problem(s)): {problems[0]['message']}",
            details={"job_id": job_id, "job_kind": kind, "problems": problems},
        )
    return {"job_id": job_id, "job_kind": kind, "checks": list(checks), "passed": not problems, "problems": problems}


__all__ = [
    "CHECKS_BY_JOB_KIND",
    "check_hidden_source_text",
    "check_job_handin",
    "checks_for_job_kind",
    "collect_rejected_claims",
    "collect_workspace_sources",
    "evaluate_hidden_source_text",
    "resolve_job_kind",
    "violation_to_problem",
]
