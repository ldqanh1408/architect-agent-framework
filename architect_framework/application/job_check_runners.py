"""E-15 job hand-in check runners, refusal/repair-round state, and 3rd-refusal SELECTION handling (SPEC_14 S14.12)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.orchestrator import ActionEnvelope
from architect_framework.application.stages.stage3_blueprint import validate_page_blueprint_for_job
from architect_framework.application.stages.stage3_page_links import validate_page_links_and_ids
from architect_framework.application.stages.stage3_wave import write_wave_audit_baseline
from architect_framework.application.stages.stage3_wave_audit import load_wave_baseline
from architect_framework.application.stages.stage_runner import write_job_record
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError
from architect_framework.domain.models.evidence import EvidenceRef
from architect_framework.domain.specifications.task_specs.anchoring import AnchorResolver
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.domain.utils.lazy_import import lazy_module

if TYPE_CHECKING:
    import jsonschema
else:
    jsonschema = lazy_module("jsonschema")

MAX_JOB_REPAIR_ROUNDS = 2
JOB_RESULT_REJECTED_QID = "job_result_rejected"
_LEADING_THINK_RE = re.compile(r"(?is)\A\s*<think>.*?</think>")
def _derive_task_dirs() -> dict[str, str]:
    from architect_framework.application import ports as app_ports  # noqa: PLC0415

    repo = app_ports.get_contract_repo()
    contracts_root = getattr(repo, "contracts_root", None)
    if contracts_root is None:
        contracts_root = Path(__file__).resolve().parents[2] / "contracts"
    tasks_dir = Path(contracts_root) / "tasks"
    mapping: dict[str, str] = {}
    if tasks_dir.is_dir():
        for task_yml in sorted(tasks_dir.glob("*/task.yml")):
            data = repo.load_file(f"tasks/{task_yml.parent.name}/task.yml")
            if isinstance(data, dict) and data.get("task_kind"):
                mapping[str(data["task_kind"])] = task_yml.parent.name
    if "probe.initial" in mapping:
        mapping.setdefault("probe", mapping["probe.initial"])
    if "harvest.audit" in mapping:
        mapping.setdefault("audit", mapping["harvest.audit"])
    return mapping


_HINT_BY_RULE = {
    "e13_block_removed": "Strip any leading <think>...</think> block before handing in the page.",
    "unknown_page_class": "Declare a known page_class from contracts/page-classes.yml.",
    "missing_section": "Add every required H2 heading from the slot template in order.",
    "section_order": "Reorder the H2 headings to match the slot template order.",
    "missing_code_fence": "Add the required fenced code block inside the contract section.",
    "form_fence_mismatch": "Fix the fenced code block language or structure to match the fixed form.",
    "missing_provenance": "Include every non-empty provenance frontmatter field required by the owning leaf.",
    "link_escape": "Replace escaping/absolute links with relative links inside architecture/.",
    "broken_link": "Fix or remove links pointing to missing pages.",
    "duplicate_id": "Rename duplicate stable IDs so each slot ID is unique across the run.",
    "quotes": "Ensure every cited quote matches the source document verbatim.",
    "evidence_quotes": "Ensure every cited evidence_quotes entry matches the named file verbatim.",
    "result_schema": "Fix payload fields to conform to the task output JSON schema.",
}


def _problem(rule: str, path: str, message: str, *, line: int = 0, hint: str | None = None) -> dict[str, Any]:
    return {"rule": rule, "path": path, "line": int(line or 0), "message": message, "hint": hint or _HINT_BY_RULE.get(rule, "Fix the reported validation issue and resubmit.")}


def _safe_job_name(job_id: str) -> str:
    safe = job_id.replace(":", "_").replace("/", "_").replace("\\", "_")
    if not safe or ".." in safe or "\x00" in job_id:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe job_id: {job_id!r}")
    return safe


def _goal_text(workspace_root: Path) -> str | None:
    layout = layout_for(workspace_root)
    facts = read_state_json(layout.path("source_facts"), "source_facts")
    if isinstance(facts, Mapping):
        for fact in facts.get("facts") or ():
            if isinstance(fact, Mapping) and fact.get("kind") == "goal" and fact.get("value"):
                return str(fact["value"])
    state = read_state_json(layout.path("pipeline_state"), "pipeline_state")
    if isinstance(state, Mapping) and state.get("goal"):
        return str(state["goal"])
    return None


def _read_doc_for_quote(
    root: Path, doc_path: str, source_texts: Mapping[str, str] | None
) -> tuple[str | None, str | None]:
    norm = str(doc_path or "").strip().replace("\\", "/")
    if not norm:
        return None, "empty document path"
    if norm == "goal":
        return _goal_text(root), None
    if source_texts and norm in source_texts:
        return str(source_texts[norm]), None
    if is_secret_path(norm):
        return None, "secret path disallowed"
    try:
        full = PathGuard.assert_within_root(root / norm, root)
    except SecurityError as exc:
        return None, f"path security violation: {exc}"
    if full.is_symlink() or getattr(full, "is_junction", lambda: False)() or not full.is_file():
        return None, "missing file or symbolic link"
    try:
        return full.read_text(encoding="utf-8"), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"unreadable file: {exc}"


def _iter_quote_entries(obj: Any, loc: str = "payload") -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            child_loc = f"{loc}.{key}"
            if key in ("evidence_quotes", "evidence") and isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
                for idx, item in enumerate(val):
                    if isinstance(item, Mapping) and "quote" in item:
                        dp = str(item.get("doc_path") or item.get("path") or item.get("file") or item.get("source") or "")
                        found.append((f"{child_loc}[{idx}]", dp, str(item.get("quote") or "")))
            elif key == "evidence" and isinstance(val, Mapping) and "quote" in val:
                dp = str(val.get("doc_path") or val.get("path") or val.get("file") or val.get("source") or "")
                found.append((child_loc, dp, str(val.get("quote") or "")))
            else:
                found.extend(_iter_quote_entries(val, child_loc))
    elif isinstance(obj, Sequence) and not isinstance(obj, (str, bytes)):
        for idx, item in enumerate(obj):
            found.extend(_iter_quote_entries(item, f"{loc}[{idx}]"))
    return found


def _verify_quotes(
    root: Path,
    *,
    payload: Mapping[str, Any] | None,
    evidence_map: Mapping[str, Sequence[EvidenceRef]] | None,
    source_texts: Mapping[str, str] | None,
    rule_name: str,
) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    if payload:
        for loc, doc_path, quote in _iter_quote_entries(payload):
            if doc_path == "goal" and _goal_text(root) is None:
                continue
            if not doc_path:
                problems.append(_problem(rule_name, loc, f"Evidence quote at {loc} is missing doc_path."))
                continue
            doc_text, read_err = _read_doc_for_quote(root, doc_path, source_texts)
            if doc_text is None:
                detail = f" ({read_err})" if read_err else ""
                problems.append(_problem(rule_name, loc, f"Evidence quote source file {doc_path!r} is missing or unreadable{detail}."))
                continue
            try:
                AnchorResolver.resolve(doc_path, quote, doc_text)
            except ValueError as exc:
                problems.append(_problem(rule_name, loc, f"Quote verification failed for {doc_path!r}: {exc}"))
    for jpath, refs in sorted((evidence_map or {}).items()):
        for idx, ref in enumerate(refs):
            loc = f"{jpath}#evidence[{idx}]"
            doc_text, read_err = _read_doc_for_quote(root, ref.doc_path, source_texts)
            if doc_text is None:
                detail = f" ({read_err})" if read_err else ""
                problems.append(_problem(rule_name, loc, f"EvidenceRef source file {ref.doc_path!r} is missing or unreadable{detail}."))
                continue
            try:
                AnchorResolver.resolve(ref.doc_path, ref.quote, doc_text)
            except ValueError as exc:
                problems.append(_problem(rule_name, loc, f"EvidenceRef quote failed for {ref.doc_path!r}: {exc}"))
    return problems


def _resolve_schema_ref(root: Path, job_kind: str, job_record: Mapping[str, Any] | None, contracts_repo: Any | None) -> str | None:
    raw = str((job_record or {}).get("output_schema") or (job_record or {}).get("output_schema_ref") or "").strip()
    if raw:
        return raw.removeprefix("contracts/")
    task_dir = _derive_task_dirs().get(job_kind)
    if not task_dir:
        return None
    for base in (getattr(contracts_repo, "root", None), root, Path(__file__).resolve().parents[2]):
        if base is None:
            continue
        task_yml = Path(base) / "contracts" / "tasks" / task_dir / "task.yml"
        if task_yml.is_file():
            try:
                doc = app_ports.get_yaml_parser().safe_load(task_yml.read_text(encoding="utf-8"))
            except (OSError, app_ports.YamlParseError) as exc:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Failed to read task metadata {task_yml}: {exc}",
                ) from exc
            ref = str((doc or {}).get("output_schema_ref") or "").strip()
            if ref:
                return ref.removeprefix("contracts/")
    return None


def _validate_schema(root: Path, schema_ref: str, payload: Mapping[str, Any], contracts_repo: Any | None) -> list[str]:
    repo = contracts_repo
    if repo is None and "contract_repo" in getattr(app_ports, "_BOUND", {}):
        repo = app_ports.get_contract_repo()
    if repo is not None and hasattr(repo, "violations_against"):
        return list(repo.violations_against(schema_ref, dict(payload)))
    schema_path, _, fragment = schema_ref.partition("#")
    for base in (root, Path(__file__).resolve().parents[2]):
        cand = Path(base) / "contracts" / schema_path
        if cand.is_file():
            doc = json.loads(cand.read_text(encoding="utf-8"))
            target = doc
            for part in [p for p in fragment.strip("/").split("/") if p]:
                target = target[part]
            return [f"{'/'.join(str(p) for p in e.path)}: {e.message}" for e in jsonschema.Draft202012Validator(target).iter_errors(dict(payload))]
    return []


def run_extra_handin_checks(
    workspace_root: Path | str,
    *,
    job_id: str,
    job_kind: str,
    checks: Sequence[str],
    job_record: Mapping[str, Any] | None = None,
    payload: Mapping[str, Any] | None = None,
    pages: Mapping[str, str] | None = None,
    evidence_map: Mapping[str, Sequence[EvidenceRef]] | None = None,
    source_texts: Mapping[str, str] | None = None,
    contracts_repo: Any | None = None,
    asset_resolver: Any | None = None,
    frame_catalog: Any | None = None,
) -> list[dict[str, Any]]:
    """Run all non-hidden_text E-15 hand-in checks for ``job_kind`` and return normalized problem dicts."""
    root = Path(workspace_root).resolve()
    problems: list[dict[str, Any]] = []
    page_map = {str(k): str(v) for k, v in (pages or {}).items()}
    is_page_job = job_kind in ("wave.author", "section_rework")

    if is_page_job:
        for rel_path, content in page_map.items():
            if "e13_block_removed" in checks and rel_path.lower().endswith(".md") and _LEADING_THINK_RE.match(content or ""):
                problems.append(_problem("e13_block_removed", rel_path, f"Leading <think> block was not removed from {rel_path}", line=1))
            if any(c in checks for c in ("page_class", "required_sections", "form_fence", "provenance")):
                try:
                    validate_page_blueprint_for_job(root, job_id, rel_path, content, asset_resolver=asset_resolver, frame_catalog=frame_catalog)
                except SchemaError as exc:
                    det = exc.details if isinstance(exc.details, Mapping) else {}
                    rule = str(det.get("rule") or "page_structure")
                    problems.append(_problem(rule, str(det.get("path") or rel_path), exc.message, line=int(det.get("line") or 0)))
            if "links_and_ids" in checks:
                norm_content = content
                if importlib.util.find_spec("architect_framework.application.stages.stage3_page_normalize") is not None:
                    from architect_framework.application.stages.stage3_page_normalize import auto_repair_relative_links  # noqa: PLC0415

                    norm_content, _ = auto_repair_relative_links(content, rel_path, root)
                for v in validate_page_links_and_ids(root, rel_path, norm_content, batch_paths=list(page_map)):
                    rule = str(v.get("rule") or "links_and_ids")
                    problems.append(_problem(rule, str(v.get("page") or rel_path), str(v.get("message") or ""), line=int(v.get("line") or 0)))
        if "quotes" in checks:
            problems.extend(_verify_quotes(root, payload=payload, evidence_map=evidence_map, source_texts=source_texts, rule_name="quotes"))
    else:
        if "result_schema" in checks and payload is not None:
            schema_ref = _resolve_schema_ref(root, job_kind, job_record, contracts_repo)
            if schema_ref:
                for err in _validate_schema(root, schema_ref, payload, contracts_repo):
                    problems.append(_problem("result_schema", "payload", f"Schema {schema_ref} violation: {err}"))
        if "evidence_quotes" in checks and (payload or evidence_map):
            problems.extend(_verify_quotes(root, payload=payload, evidence_map=evidence_map, source_texts=source_texts, rule_name="evidence_quotes"))
    return problems


def _reconcile_wave_baseline_paths(root: Path, rel_paths: Sequence[str]) -> None:
    baseline = load_wave_baseline(root)
    if not baseline or not baseline.get("active"):
        return
    snap = dict(baseline.get("snapshot") or {})
    changed = False
    for rel in rel_paths:
        p = root / rel
        if p.is_file() and not p.is_symlink():
            st = p.stat()
            val = [st.st_size, st.st_mtime_ns]
            if snap.get(rel) != val:
                snap[rel] = val
                changed = True
    if changed:
        write_wave_audit_baseline(root, {**baseline, "snapshot": snap})


def record_job_refusal(root: Path, job_id: str, problems: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
    """Persist ``prior_problems`` and incremented ``refusal_count`` on the job file, reconciling any wave baseline."""
    layout = layout_for(root)
    safe = _safe_job_name(job_id)
    job_path = layout.path("job_file", name=safe)
    job_rel = layout.rel("job_file", name=safe)
    doc = read_state_json(job_path, "job_record")
    record: dict[str, Any] = dict(doc) if isinstance(doc, Mapping) else {"job_id": job_id}
    count = int(record.get("refusal_count") or 0) + 1
    max_refusals = int(record.get("max_refusals") or MAX_JOB_REPAIR_ROUNDS)
    history = list(record.get("prior_problems_rounds") or [])
    prob_list = [dict(p) for p in problems]
    history.append({"round": count, "problems": prob_list})
    record["refusal_count"] = count
    record["max_refusals"] = max_refusals
    record["prior_problems"] = prob_list
    record["prior_problems_rounds"] = history
    write_job_record(root, safe, record)
    _reconcile_wave_baseline_paths(root, [job_rel])
    return count, max_refusals


def handle_job_handin_or_refuse(
    tools: Any,
    job_id: str,
    *,
    page_files: Mapping[str, str],
    payload: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Run all E-15 hand-in checks; on failure persist ``prior_problems`` without consuming lease or writing pages."""
    from architect_framework.application.job_checks import check_job_handin  # noqa: PLC0415

    root = Path(tools.workspace_root).resolve()
    layout = tools.layout
    safe = _safe_job_name(job_id)
    job_rec = read_state_json(layout.path("job_file", name=safe), "job_record")
    if job_rec is None and ".." not in job_id and "\x00" not in job_id:
        job_rec = read_state_json(layout.path("jobs_dir") / job_id / "job_envelope.json", "job_envelope")
    wave_svc = getattr(getattr(tools, "stage_execution", None), "wave", None)
    contracts_repo = getattr(getattr(tools, "stage_execution", None), "contracts_repo", None)

    result = check_job_handin(
        root, job_id=job_id, job_record=job_rec if isinstance(job_rec, Mapping) else None,
        payload=payload, pages=page_files or None, contracts_repo=contracts_repo,
        asset_resolver=getattr(wave_svc, "asset_resolver", None),
        frame_catalog=getattr(wave_svc, "frame_catalog", None), raise_on_failure=False,
    )
    if not (problems := list(result.get("problems") or ())):
        return None
    if (
        result.get("job_kind") == "decision.review"
        and job_id == "decide:DP-01"
        and all(p.get("rule") == "evidence_quotes" for p in problems)
    ):
        # Stage0Decision.accept_verdict verifies DP-01 quotes via ranking_problems and escalates to person SELECTION (S04.1).
        return None
    refusal_count, max_refusals = record_job_refusal(root, job_id, problems)
    if refusal_count <= max_refusals:
        summary = "; ".join(f"[{p['rule']}] {p['message']}" for p in problems[:3])
        raise PipelineError(
            "ERR-JOB-RESULT-REJECTED",
            f"Job {job_id!r} hand-in refused ({len(problems)} problem(s), attempt {refusal_count}/{max_refusals}): {summary}",
            details={"job_id": job_id, "problems": problems, "refusal_count": refusal_count},
        )
    run_id = tools.fsm.ensure_run_id()
    digest = hashlib.sha256(json.dumps({"job_id": job_id, "refusal_count": refusal_count, "problems": problems}, sort_keys=True).encode("utf-8")).hexdigest()
    req = tools.leader.interactions.raise_request(
        run_id=run_id, workspace_id=str(getattr(tools.run_service, "workspace_id", "") or ""),
        state_version=tools.fsm.state_version, subject_digest=digest, type="SELECTION",
        question_id=f"{JOB_RESULT_REJECTED_QID}:{job_id}",
        prompt_intent=f"Job '{job_id}' failed hand-in validation {refusal_count} times: {problems[0]['message']}. Choose try_again or stop.",
        subject_kind="decision",
        options=[
            {"option_id": "try_again", "label": "Try again", "detail": "Allow one additional repair attempt inside the active job."},
            {"option_id": "stop", "label": "Stop", "detail": "Leave target pages unwritten and stop the run with the problems list."},
        ],
    )
    _reconcile_wave_baseline_paths(root, [layout.rel("interaction_requests")])
    envelope = ActionEnvelope(
        action="ASK_USER", stage=tools.fsm.current_state, job_id=job_id, question=req,
        details={"code": "ERR-JOB-RESULT-REJECTED", "job_id": job_id, "problems": problems, "refusal_count": refusal_count},
    ).to_dict()
    return {
        "status": "ASK_USER", "code": "ERR-JOB-RESULT-REJECTED", "job_id": job_id,
        "refusal_count": refusal_count, "problems": problems, "interaction_request": req, "envelope": envelope,
    }


def handle_job_result_rejected_answer(
    tools: Any,
    question_id: str,
    chosen: Sequence[str],
    base: Mapping[str, Any],
    attestation: Mapping[str, Any],
) -> dict[str, Any]:
    """Process person's ``try_again`` or ``stop`` choice on a 3rd-refusal SELECTION."""
    job_id = question_id.split(":", 1)[1] if ":" in question_id else ""
    root = Path(tools.workspace_root).resolve()
    layout = tools.layout
    safe = _safe_job_name(job_id) if job_id else ""
    job_path = layout.path("job_file", name=safe) if safe else None
    doc = dict(read_state_json(job_path, "job_record") or {}) if job_path is not None else {}
    problems = list(doc.get("prior_problems") or ())
    if list(chosen) == ["try_again"] and job_path is not None:
        doc["extra_try_granted"] = True
        doc["max_refusals"] = int(doc.get("refusal_count") or MAX_JOB_REPAIR_ROUNDS) + 1
        write_job_record(root, safe, doc)
        _reconcile_wave_baseline_paths(root, [layout.rel("job_file", name=safe)])
        return {
            **base, "replayed": False, "human_attested": attestation["human_attested"],
            "approval_verified": False, "attestation_source": attestation["source"],
            "state": tools.fsm.current_state, "action": tools.leader.step({}).to_dict(),
        }

    if job_id:
        tools.lease_manager.revoke(job_id)
    reason = f"Job '{job_id}' hand-in stopped by person after repeated validation refusals."
    tools.fsm.transition_to("BLOCKED_NEEDS_HUMAN", reason, expected_version=tools.fsm.state_version)
    blocked = tools.run_service.blocked_result(reason=reason, code="ERR-JOB-RESULT-REJECTED", stage=tools.fsm.current_state)
    envelope = ActionEnvelope(
        action="BLOCKED", stage=tools.fsm.current_state, job_id=job_id or None,
        details={"code": "ERR-JOB-RESULT-REJECTED", "problems": problems},
    ).to_dict()
    return {
        **base, **blocked, "replayed": False, "problems": problems,
        "human_attested": attestation["human_attested"], "attestation_source": attestation["source"],
        "state": tools.fsm.current_state, "action": envelope,
    }


def __getattr__(name: str) -> Any:
    if name == "_TASK_DIR_BY_KIND":
        return _derive_task_dirs()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
