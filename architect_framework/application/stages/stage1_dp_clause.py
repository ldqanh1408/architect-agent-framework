"""Stage 1 DP-CLAUSE: prose clause classification with parser-typed bypass and JEV batching (SPEC_21 S21.4).

Extracted beside ``stage1_coverage.py`` to keep both modules well below 500 lines.
Parser-typed units (table rows, diagram nodes/edges, schema/code structural items) bypass JEV
deterministically. Prose clauses are batched per wave within ``MAX_JEV_QUESTIONS_PER_REQUEST`` (20)
and bounded by ``MAX_JEV_CALLS_PER_RUN``; ``abstain``, low confidence, errors, and budget overflow
escalate fail-closed to Rail B.
"""

from __future__ import annotations

import math
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.decision_rail import resolve_decision_model, resolve_rail_setting
from architect_framework.application.dp_registry import dp_option_keys
from architect_framework.application.jev_gate import GATE_STATUS_UNMEASURED, evaluate_dp_gate
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.jev_cassette import MAX_JEV_CALLS_PER_RUN, MAX_JEV_QUESTIONS_PER_REQUEST, MAX_RETRY_AFTER_S
from architect_framework.domain.utils.credential_patterns import redact_credentials

DP_CLAUSE_ID = "DP-CLAUSE"
_CATEGORY_ALIASES: dict[str, str] = {"integration/event": "integration_event"}


def clause_categories(contracts_repo: Any = None) -> tuple[str, ...]:
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return tuple(dp_option_keys(repo, DP_CLAUSE_ID, include_abstain=False))


def _canonical_category(raw: str) -> str:
    cleaned = str(raw or "").strip()
    return _CATEGORY_ALIASES.get(cleaned, cleaned)


_PARSER_KIND_CATEGORY: dict[str, str] = {
    "table": "data",
    "entity": "data",
    "column": "data",
    "index": "data",
    "foreign_key": "data",
    "schema": "data",
    "model": "data",
    "data": "data",
    "repository": "data",
    "store": "data",
    "endpoint": "integration_event",
    "diagram_edge": "integration_event",
    "callback": "integration_event",
    "webhooks": "integration_event",
    "outbound_call": "integration_event",
    "call": "integration_event",
    "event": "integration_event",
    "listener": "integration_event",
    "security_scheme": "quality",
    "state_set": "invariant",
    "enum": "invariant",
    "table_row": "functional",
    "diagram_node": "functional",
    "diagram_group": "functional",
    "diagram_include": "functional",
    "type": "functional",
    "interface": "functional",
    "class": "functional",
    "function": "functional",
    "resource": "functional",
    "module": "functional",
    "command": "functional",
    "controller": "functional",
    "pipeline": "data",
    "service": "functional",
    "view": "functional",
}

_TABLE_CLASS_CATEGORY: dict[str, str] = {
    "entity": "data",
    "endpoint": "integration_event",
    "integration": "integration_event",
    "state_transition": "invariant",
    "config": "decision",
}


def load_dp_clause_contract(contracts_repo: Any = None) -> dict[str, Any]:
    """Load and validate ``contracts/dp/DP-CLAUSE.yml`` (SPEC_21 S21.4); fail closed on missing options."""
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    data = repo.load_file("dp/DP-CLAUSE.yml")
    if not isinstance(data, Mapping) or data.get("decision_point_id") != DP_CLAUSE_ID:
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "dp/DP-CLAUSE.yml missing valid decision_point_id")
    opts = [str(o.get("key") or "") for o in (data.get("options") or []) if isinstance(o, Mapping)]
    expected = [*clause_categories(), "abstain"]
    if set(expected) - set(opts) or data.get("abstain_option") != "abstain":
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"dp/DP-CLAUSE.yml must declare options {expected}")
    mc = data.get("min_confidence")
    if isinstance(mc, bool) or not isinstance(mc, (int, float)) or not (0.0 < float(mc) <= 1.0):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "dp/DP-CLAUSE.yml min_confidence must be in (0, 1]")
    return dict(data)


def _unit_structure(unit: Any) -> list[Mapping[str, Any]]:
    raw = unit.get("structure", []) if isinstance(unit, Mapping) else getattr(unit, "structure", [])
    return [it for it in (raw or ()) if isinstance(it, Mapping)]


def _norm_file(path: Any) -> str:
    return str(path or "").strip().replace("\\", "/")


def _unit_file(unit: Any) -> str:
    raw = (
        unit.get("file") or unit.get("source_path")
        if isinstance(unit, Mapping)
        else getattr(unit, "file", None) or getattr(unit, "source_path", None)
    )
    return _norm_file(raw)


def _matched_parser_item(clause: Mapping[str, Any], unit_map: Mapping[str, Any]) -> Mapping[str, Any] | None:
    for key in ("fact_kind", "unit_kind", "item_kind"):
        val = str(clause.get(key) or "")
        if val in _PARSER_KIND_CATEGORY:
            return {"kind": val, "table_class": clause.get("table_class")}
    if clause.get("kind") == "structural":
        return {"kind": str(clause.get("fact_kind") or "table")}
    anchors = clause.get("anchors") or ()
    anchor_ranges: list[tuple[str, int, int]] = []
    for a in anchors:
        if not isinstance(a, Mapping):
            continue
        ls = int(a.get("line_start") or 0)
        if ls < 1:
            continue
        le = int(a.get("line_end") or ls)
        anchor_ranges.append((_norm_file(a.get("file")), ls, max(ls, le)))
    if not anchor_ranges:
        return None
    best: Mapping[str, Any] | None = None
    clause_summary = str(clause.get("summary") or "").strip()
    for uid in clause.get("source_unit_ids") or ():
        unit = unit_map.get(str(uid))
        if unit is None:
            continue
        ufile = _unit_file(unit)
        for item in _unit_structure(unit):
            kind = str(item.get("kind") or "")
            if kind not in _PARSER_KIND_CATEGORY:
                continue
            istart = int(item.get("line_start") or item.get("line") or 0)
            if istart < 1:
                continue
            iend = max(istart, int(item.get("line_end") or istart))
            item_file = _norm_file(item.get("file")) or ufile
            overlaps = any(
                (not item_file or afile == item_file) and istart <= ce and cs <= iend
                for afile, cs, ce in anchor_ranges
            )
            if overlaps:
                if kind == "table_row" or (clause_summary and str(item.get("name") or "").strip() == clause_summary):
                    return item
                if best is None:
                    best = item
    return best


def is_parser_typed_clause(clause: Mapping[str, Any], unit_map: Mapping[str, Any] | None = None) -> bool:
    """True when ``clause`` comes from a parser-typed unit (table row, diagram node/edge, schema item; S21.4)."""
    if not isinstance(clause, Mapping):
        raise ValueError("clause must be a mapping")
    return _matched_parser_item(clause, unit_map or {}) is not None


def _parser_category(item: Mapping[str, Any]) -> str:
    kind = str(item.get("kind") or "")
    if kind == "table_row":
        tclass = str(item.get("table_class") or "")
        if tclass in _TABLE_CLASS_CATEGORY:
            return _TABLE_CLASS_CATEGORY[tclass]
    return _PARSER_KIND_CATEGORY.get(kind, "functional")


def _clause_question(clause: Mapping[str, Any], options: Sequence[str]) -> dict[str, Any]:
    """Quote-only question payload within S12.1 #20 (never a whole page, never a secret)."""
    anchors = clause.get("anchors") or ()
    anchor_str = ""
    if anchors and isinstance(anchors[0], Mapping):
        a0 = anchors[0]
        anchor_str = f"{a0.get('file', '')}#L{a0.get('line_start', '')}"
    quote = redact_credentials(str(clause.get("summary") or "").strip(), "[REDACTED]")
    return {
        "clause_id": str(clause.get("clause_id") or "").strip(),
        "question": f"Classify clause category ({', '.join(options)}).",
        "options": list(options),
        "quote": quote,
        "anchor": anchor_str,
    }


def _escalate_entry(clause: Mapping[str, Any], reason: str) -> dict[str, Any]:
    return {
        **dict(clause),
        "category": "abstain",
        "category_source": "rail_b",
        "rail": "rail_b",
        "needs_rail_b": True,
        "rail_fallback_reason": reason,
    }


def _is_http_429(exc: BaseException) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status", None)
    if code == 429:
        return True
    return "HTTP-429" in str(exc) or getattr(exc, "reason", None) == "http_429"


def _retry_after_seconds(exc: BaseException) -> float:
    raw = getattr(exc, "retry_after", None)
    if raw is None:
        headers = getattr(exc, "headers", None)
        getter = getattr(headers, "get", None)
        if callable(getter):
            raw = getter("Retry-After")
            if raw is None:
                raw = getter("retry-after")
        if raw is None:
            items_fn = getattr(headers, "items", None)
            if callable(items_fn):
                for k, v in items_fn():
                    if str(k).lower() == "retry-after" and v is not None:
                        raw = v
                        break
    if raw is None or isinstance(raw, bool):
        return 1.0
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(val):
        return 1.0
    return min(max(0.0, val), MAX_RETRY_AFTER_S)


def classify_clauses_dp_clause(
    clauses: Sequence[Mapping[str, Any]],
    source_units: Sequence[Any] = (),
    *,
    wave: str = "stage1",
    contracts_repo: Any = None,
    jev_gateway: Any = None,
    batch_transport: Callable[[dict[str, Any]], Mapping[str, Mapping[str, Any]]] | None = None,
    max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
    max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
    calls_used: int = 0,
    sleep_fn: Callable[[float], None] = time.sleep,
    workspace_root: Path | str | None = None,
    eval_dir: Path | None = None,
) -> dict[str, Any]:
    """Classify clauses via DP-CLAUSE: typed units bypass JEV; prose clauses batch per wave (S21.4)."""
    for label, val, floor in (
        ("max_questions_per_request", max_questions_per_request, 1),
        ("max_calls_per_run", max_calls_per_run, 0),
        ("calls_used", calls_used, 0),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val < floor:
            raise ValueError(f"{label} must be an integer >= {floor}, got {val!r}")

    contract = load_dp_clause_contract(contracts_repo)
    min_conf = float(contract["min_confidence"])
    options = [str(o["key"]) for o in contract["options"]]
    unit_map = {
        str(u.get("unit_id") if isinstance(u, Mapping) else u.unit_id): u for u in source_units
    }

    classified: list[dict[str, Any] | None] = [None] * len(clauses)
    clause_ids: list[str] = [""] * len(clauses)
    typed_bypassed: list[str] = []
    prose_indices: list[int] = []
    for idx, clause in enumerate(clauses):
        if not isinstance(clause, Mapping):
            raise ValueError(f"clause at index {idx} must be a mapping")
        cid = str(clause.get("clause_id") or "").strip()
        if not cid:
            raise ValueError(f"clause at index {idx} has no clause_id")
        clause_ids[idx] = cid
        matched = _matched_parser_item(clause, unit_map)
        if matched is not None:
            typed_bypassed.append(cid)
            classified[idx] = {
                **dict(clause),
                "category": _parser_category(matched),
                "category_source": "parser",
                "rail": "deterministic",
                "needs_rail_b": False,
                "rail_fallback_reason": "",
            }
        else:
            prose_indices.append(idx)

    caller = batch_transport
    no_rail_a_reason = ""
    if caller is None and jev_gateway is not None:
        if not getattr(jev_gateway, "rail_a", False):
            no_rail_a_reason = ""
        else:
            eval_batch = getattr(jev_gateway, "evaluate_batch", None)
            if callable(eval_batch):
                caller = eval_batch
            elif getattr(jev_gateway, "api_key", None) and callable(getattr(jev_gateway, "transport_call", None)):
                caller = jev_gateway.transport_call
            else:
                no_rail_a_reason = "key_missing"
    elif caller is None:
        no_rail_a_reason = "key_missing"

    if caller is not None and batch_transport is None and (workspace_root is not None or eval_dir is not None):
        ws_root = Path(workspace_root) if workspace_root is not None else Path.cwd()
        setting = resolve_rail_setting(ws_root, os.environ)
        if setting.mode == "b":
            caller = None
            no_rail_a_reason = ""
        elif resolve_decision_model(ws_root, os.environ).kind == "jev":
            gate = evaluate_dp_gate(DP_CLAUSE_ID, eval_dir=eval_dir)
            if not gate["rail_a_allowed"]:
                caller = None
                no_rail_a_reason = GATE_STATUS_UNMEASURED

    jev_requests: list[dict[str, Any]] = []
    rail_b_queue: list[dict[str, Any]] = []
    calls_made = 0
    rail_a_decided = 0

    for start in range(0, len(prose_indices), max_questions_per_request):
        chunk_idxs = prose_indices[start : start + max_questions_per_request]
        if calls_used + calls_made >= max_calls_per_run:
            for idx in chunk_idxs:
                entry = _escalate_entry(clauses[idx], "budget")
                classified[idx] = entry
                rail_b_queue.append(entry)
            continue
        if caller is None:
            for idx in chunk_idxs:
                entry = _escalate_entry(clauses[idx], no_rail_a_reason)
                classified[idx] = entry
                rail_b_queue.append(entry)
            continue

        questions = [_clause_question(clauses[idx], options) for idx in chunk_idxs]
        req_payload = {"dp_id": DP_CLAUSE_ID, "wave": wave, "options": options, "questions": questions}
        calls_made += 1
        jev_requests.append(
            {
                "dp_id": DP_CLAUSE_ID,
                "wave": wave,
                "question_count": len(questions),
                "clause_ids": [q["clause_id"] for q in questions],
            }
        )
        try:
            raw_answers = caller(req_payload)
        except (TimeoutError, OSError, ValueError, RuntimeError) as exc:
            if _is_http_429(exc):
                sleep_fn(_retry_after_seconds(exc))
                try:
                    raw_answers = caller(req_payload)
                except (TimeoutError, OSError, ValueError, RuntimeError):
                    for idx in chunk_idxs:
                        entry = _escalate_entry(clauses[idx], "http_4xx")
                        classified[idx] = entry
                        rail_b_queue.append(entry)
                    continue
            else:
                reason = str(getattr(exc, "reason", "") or ("timeout" if isinstance(exc, TimeoutError) else "malformed"))
                for idx in chunk_idxs:
                    entry = _escalate_entry(clauses[idx], reason)
                    classified[idx] = entry
                    rail_b_queue.append(entry)
                continue

        answers = raw_answers.get("answers", raw_answers) if isinstance(raw_answers, Mapping) else {}
        for idx in chunk_idxs:
            cid = clause_ids[idx]
            ans = answers.get(cid) if isinstance(answers, Mapping) else None
            if not isinstance(ans, Mapping):
                entry = _escalate_entry(clauses[idx], "malformed")
                classified[idx] = entry
                rail_b_queue.append(entry)
                continue
            choice = _canonical_category(str(ans.get("choice") or ""))
            conf_raw = ans.get("confidence", 0.0)
            if isinstance(conf_raw, bool) or not isinstance(conf_raw, (int, float)):
                entry = _escalate_entry(clauses[idx], "malformed")
                classified[idx] = entry
                rail_b_queue.append(entry)
                continue
            conf = float(conf_raw)
            if not math.isfinite(conf) or not (0.0 <= conf <= 1.0):
                entry = _escalate_entry(clauses[idx], "malformed")
                classified[idx] = entry
                rail_b_queue.append(entry)
                continue
            valid_categories = clause_categories()
            if choice in valid_categories and conf >= min_conf:
                rail_a_decided += 1
                classified[idx] = {
                    **dict(clauses[idx]),
                    "category": choice,
                    "category_source": "rail_a",
                    "rail": "rail_a",
                    "confidence": conf,
                    "needs_rail_b": False,
                    "rail_fallback_reason": "",
                }
            elif choice == "abstain" or (choice in valid_categories and conf < min_conf):
                entry = _escalate_entry(clauses[idx], "abstain")
                classified[idx] = entry
                rail_b_queue.append(entry)
            else:
                entry = _escalate_entry(clauses[idx], "malformed")
                classified[idx] = entry
                rail_b_queue.append(entry)

    final_clauses = [c for c in classified if c is not None]
    return {
        "dp_id": DP_CLAUSE_ID,
        "wave": wave,
        "clauses": final_clauses,
        "typed_bypassed": typed_bypassed,
        "jev_requests": jev_requests,
        "rail_b_queue": rail_b_queue,
        "jev_calls_made": calls_made,
        "counts": {
            "total": len(final_clauses),
            "parser_typed": len(typed_bypassed),
            "rail_a_decided": rail_a_decided,
            "rail_b_escalated": len(rail_b_queue),
        },
    }


def apply_rail_b_verdicts(
    classification: Mapping[str, Any],
    verdicts: Mapping[str, str],
) -> dict[str, Any]:
    """Apply Rail B reviewer categories to abstained/fallback clauses; fail closed on invalid categories."""
    valid_categories = clause_categories()
    normalized_verdicts: dict[str, str] = {}
    for cid, raw_cat in verdicts.items():
        cat = _canonical_category(raw_cat)
        if cat not in valid_categories:
            raise ValueError(f"Rail B verdict for {cid!r} has invalid category {raw_cat!r}; expected {valid_categories}")
        normalized_verdicts[str(cid).strip()] = cat
    updated: list[dict[str, Any]] = []
    remaining_rb: list[dict[str, Any]] = []
    for clause in classification.get("clauses") or ():
        item = dict(clause)
        cid = str(item.get("clause_id") or "").strip()
        if cid in normalized_verdicts:
            item["category"] = normalized_verdicts[cid]
            item["category_source"] = "rail_b"
            item["rail"] = "rail_b"
            item["needs_rail_b"] = False
        elif item.get("needs_rail_b"):
            remaining_rb.append(item)
        updated.append(item)
    counts = dict(classification.get("counts") or {})
    counts["rail_b_escalated"] = len(remaining_rb)
    return {**dict(classification), "clauses": updated, "rail_b_queue": remaining_rb, "counts": counts}


if False:  # pragma: no cover
    CLAUSE_CATEGORIES: tuple[str, ...]


def __getattr__(name: str) -> Any:
    if name == "CLAUSE_CATEGORIES":
        return clause_categories()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "CLAUSE_CATEGORIES",
    "DP_CLAUSE_ID",
    "MAX_JEV_CALLS_PER_RUN",
    "MAX_JEV_QUESTIONS_PER_REQUEST",
    "apply_rail_b_verdicts",
    "clause_categories",
    "classify_clauses_dp_clause",
    "is_parser_typed_clause",
    "load_dp_clause_contract",
]
