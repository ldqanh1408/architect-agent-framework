"""Stage 2 JEV cassette transport, Rail A multi-choice helper, and AC2 form-fixity guards (SPEC_21 S21.3, S21.5)."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.decision_ladder import resolve_rail_a
from architect_framework.application.jev_gate import normalize_fallback_reason, prepare_rail_a_call
from architect_framework.application.stages.stage3_page_validation import load_page_classes_catalog
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.domain.jev_cassette import (
    CassetteMissError,
    cassette_question_key,
    deterministic_option_order,
)
from architect_framework.domain.ports.contract_port import default_stage_owner

_LOG = logging.getLogger(__name__)

DP_CLASS_ID = "DP-CLASS"
DP_FORM_ID = "DP-FORM"
QUESTION_CLASS_PREFIX = "DP-CLASS-SELECTION"
MAX_FORM_EVIDENCE_QUOTES = 5
VERDICT_SCHEMA = "schemas/jev_verdict_contract.schema.json"


def safe_decision_scope(raw: str, *, include_hash: bool = False) -> str:
    """Return a deterministic filesystem- and job_id-safe scope slug for per-leaf/per-page DP records."""
    norm = str(raw).replace("\\", "/").strip()
    if not norm:
        return ""
    if not include_hash:
        cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", norm).strip("_")
        if cleaned and cleaned == norm and len(cleaned) <= 64:
            return cleaned
        digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]
        return f"{cleaned[:32]}_{digest}" if cleaned else digest
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(norm).stem).strip("_")[:24]
    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]
    return f"{stem}_{digest}" if stem else digest


class CassetteJevTransport:
    """Offline deterministic JEV cassette replay transport; fails closed on cassette miss (SPEC_21 S21.5)."""

    is_cassette = True

    def __init__(self, entries: Mapping[str, Mapping[str, Any]] | Path | str) -> None:
        if isinstance(entries, (str, Path)):
            loaded: dict[str, dict[str, Any]] = {}
            for lineno, raw in enumerate(Path(entries).read_text(encoding="utf-8").splitlines(), start=1):
                if not raw.strip():
                    continue
                row = json.loads(raw)
                if not isinstance(row, Mapping) or not row.get("key"):
                    raise ValueError(f"ERR-JEV-CASSETTE-INVALID: line {lineno} missing 'key'")
                loaded[str(row["key"])] = dict(row)
            self._entries = loaded
        else:
            self._entries = {str(k): dict(v) for k, v in entries.items()}

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        dp_id = str(payload.get("dp_id") or "")
        subject = payload.get("subject") if isinstance(payload.get("subject"), Mapping) else {}
        options = [str(o) for o in (payload.get("options") or ())]
        key = cassette_question_key(dp_id, subject, options)
        if key not in self._entries:
            raise CassetteMissError(f"ERR-JEV-CASSETTE-MISS: no recorded JEV answer for {dp_id} key {key}")
        entry = self._entries[key]
        return {
            "choice": str(entry.get("choice", "abstain")),
            "confidence": float(entry.get("confidence", 0.0)),
            "rationale": str(entry.get("rationale", "cassette replay")),
        }


def evaluate_jev_choice(
    workspace_root: Path,
    dp_id: str,
    subject_payload: Mapping[str, Any],
    *,
    min_confidence: float,
    valid_choices: Sequence[str],
    evidence: Sequence[Any],
    jev_gateway: Any = None,
    eval_dir: Path | None = None,
) -> tuple[dict[str, Any] | None, str | None, str]:
    """Run Rail A for a multi-choice DP; return ``(verified, fallback_reason, suggested_choice)``."""
    gateway, is_cassette, preflight_reason = prepare_rail_a_call(
        workspace_root, dp_id, jev_gateway=jev_gateway, eval_dir=eval_dir
    )
    if gateway is None:
        return None, preflight_reason, ""

    transport = inspect.getattr_static(gateway, "transport_call", None)
    raw_key = inspect.getattr_static(gateway, "api_key", None)
    api_key_val = None if raw_key is None or raw_key is inspect._sentinel else raw_key  # type: ignore[attr-defined]
    ordered_options = deterministic_option_order(dp_id, valid_choices)
    if callable(transport) and (api_key_val or is_cassette):
        try:
            res = transport({"dp_id": dp_id, "subject": subject_payload, "options": ordered_options})
        except CassetteMissError:
            raise
        except (TimeoutError, OSError, ValueError, RuntimeError) as exc:
            msg = str(exc)
            if is_cassette or "ERR-JEV-CASSETTE-MISS" in msg or "ERR-JEV-CASSETTE-INVALID" in msg:
                raise
            _LOG.warning("Rail A transport failed for %s: %s", dp_id, exc)
            return None, normalize_fallback_reason(exc), ""
        choice = str((res or {}).get("choice", "abstain")).strip()
        try:
            conf = float((res or {}).get("confidence", 0.0))
        except (TypeError, ValueError):
            return None, "malformed", ""
        if choice in valid_choices:
            if conf >= min_confidence:
                return {"choice": choice, "rail": "rail_a", "confidence": conf, "evidence": list(evidence)}, None, choice
            return None, "abstain", choice
        if choice == "abstain" or not choice:
            return None, "abstain", ""
        return None, "malformed", ""

    verified, fallback = resolve_rail_a(
        workspace_root,
        dp_id,
        subject_payload,
        min_confidence=min_confidence,
        pass_choice="",
        valid_choices=list(valid_choices),
        evidence=evidence,
        jev_gateway=gateway,
        eval_dir=eval_dir,
    )
    suggested = str((verified or {}).get("choice") or "")
    return verified, fallback, suggested


def reviewer_job_for(
    workspace_root: Path,
    aaf_dir: Path,
    contracts_repo: Any,
    dp_id: str,
    dp_contract: Mapping[str, Any],
    job_id: str,
    candidates: Sequence[Mapping[str, Any]],
    extra_input: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a standard Rail B reviewer dispatch job envelope for a Stage 2 decision point."""
    from architect_framework.application.stages.stage2_decision import TASK_FILE

    task = contracts_repo.load_file(TASK_FILE)
    prompt = (Path(contracts_repo.root) / str(task["prompt_ref"])).read_text(encoding="utf-8")
    job_file = aaf_dir / "jobs" / (str(job_id).replace(":", "_").replace("/", "_").replace("\\", "_") + ".json")
    return {
        "job_id": job_id,
        "stage": "stage2",
        "target_agent": default_stage_owner("stage4_verification"),
        "prompt": prompt,
        "output_schema": task["output_schema_ref"],
        "write_scopes": [job_file.relative_to(workspace_root).as_posix()],
        "input": {
            "dp_id": dp_id,
            "contract_hash": dp_contract["contract_hash"],
            "min_confidence": dp_contract["min_confidence"],
            "candidates": list(candidates),
            **dict(extra_input),
        },
    }


def load_catalog(catalog: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
    return catalog if catalog is not None else load_page_classes_catalog()


def class_requires_form(page_class: str, catalog: Mapping[str, Any] | None = None) -> bool:
    """Return True when ``page_class`` declares more than one executable contract form (SPEC_21 S21.3)."""
    cdef = (load_catalog(catalog).get("page_classes") or {}).get(str(page_class or ""))
    if not isinstance(cdef, Mapping):
        return False
    forms = cdef.get("forms")
    return isinstance(forms, Mapping) and len(forms) > 1


def assert_forms_fixed_for_approval(preview: Mapping[str, Any], *, catalog: Mapping[str, Any] | None = None) -> None:
    """Fail closed if any planned multi-form page lacks a valid fixed form before APPROVAL (AC2, S21.3)."""
    cat = load_catalog(catalog)
    page_classes = cat.get("page_classes") or {}
    unfixed: list[str] = []
    for node in preview.get("nodes") or ():
        if not isinstance(node, Mapping):
            continue
        pclass = str(node.get("page_class") or "")
        if not class_requires_form(pclass, cat):
            continue
        forms = (page_classes.get(pclass) or {}).get("forms") or {}
        form_id = str(node.get("form") or "").strip()
        if not form_id or form_id not in forms:
            unfixed.append(f"{node.get('path')} ({pclass})")
    if unfixed:
        raise SecurityError(
            "ERR-TREE-DECISION-OPEN",
            f"Planned pages lack a fixed contract form before approval: {', '.join(unfixed[:5])}. "
            "Recovery: resolve page forms in Stage 2 and preview the plan again.",
        )


def assert_page_form_fixed(
    workspace_root: Path | str,
    rel_path: str,
    page_class: str = "",
    *,
    job_form: str = "",
    catalog: Mapping[str, Any] | None = None,
) -> str:
    """Enforce AC2 before committing a page: refuse commit if a multi-form planned page has no fixed form."""
    cat = load_catalog(catalog)
    page_classes = cat.get("page_classes") or {}
    norm_rel = Path(str(rel_path)).as_posix()
    preview_path = layout_for(workspace_root).path("tree_preview")
    planned_node: Mapping[str, Any] | None = None
    if preview_path.is_file():
        try:
            preview_data = json.loads(preview_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Tree preview {preview_path.name} is unreadable: {exc}") from exc
        if not isinstance(preview_data, Mapping):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Tree preview {preview_path.name} must be a JSON object.")
        for dec in preview_data.get("decisions") or ():
            if isinstance(dec, Mapping) and dec.get("dp_id") == DP_FORM_ID and dec.get("status") != "DECIDED":
                if norm_rel in {Path(str(p)).as_posix() for p in (dec.get("planes") or ())} or dec.get("path") == norm_rel:
                    raise SecurityError(
                        "ERR-TREE-DECISION-OPEN",
                        f"Cannot commit page {norm_rel!r}: contract form decision is still open. Recovery: resolve page forms first.",
                    )
        for node in preview_data.get("nodes") or ():
            if isinstance(node, Mapping) and Path(str(node.get("path") or "")).as_posix() == norm_rel:
                planned_node = node
                break

    effective_class = str((planned_node or {}).get("page_class") or page_class or "")
    cdef = page_classes.get(effective_class)
    if not isinstance(cdef, Mapping):
        return ""
    forms = cdef.get("forms")
    if not isinstance(forms, Mapping) or not forms:
        return ""
    if len(forms) == 1:
        return next(iter(forms))

    fixed = str((planned_node or {}).get("form") or "").strip() if planned_node is not None else str(job_form or "").strip()
    if planned_node is not None and (not fixed or fixed not in forms):
        raise SecurityError(
            "ERR-TREE-DECISION-OPEN",
            f"Cannot commit page {norm_rel!r}: contract form is not fixed for page class {effective_class!r}. "
            "Recovery: resolve page forms before approval and rerun.",
        )
    if planned_node is None and job_form and job_form not in forms:
        raise SchemaError(
            "ERR-PAGE-STRUCTURE",
            f"Cannot commit page {norm_rel!r}: form {job_form!r} is not valid for page class {effective_class!r}.",
        )
    return fixed


__all__ = [
    "CassetteJevTransport",
    "CassetteMissError",
    "DP_CLASS_ID",
    "DP_FORM_ID",
    "MAX_FORM_EVIDENCE_QUOTES",
    "QUESTION_CLASS_PREFIX",
    "VERDICT_SCHEMA",
    "assert_forms_fixed_for_approval",
    "assert_page_form_fixed",
    "cassette_question_key",
    "class_requires_form",
    "deterministic_option_order",
    "evaluate_jev_choice",
    "load_catalog",
    "reviewer_job_for",
    "safe_decision_scope",
]
