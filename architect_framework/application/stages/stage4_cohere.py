"""Stage 4 DP-COHERE: cross-page semantic coherence audit (SPEC_21 S21.4).

Extracted beside ``stage4_dag.py`` to keep both modules well below 500 lines (guard F11).
Candidate pairs are chosen strictly in code from shared canonical ledger ids or entity names.
Only bounded, redacted quote lines around the shared identifiers leave the machine (S12.1 #20);
a ``drift`` verdict emits a finding naming both pages, and ``abstain`` / errors / budget overflow
escalate fail-closed to Rail B (consistency auditor).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.dp_registry import dp_option_keys, load_dp_contract
from architect_framework.application.jev_batch import (
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    redact_jev_text,
    run_dp_batch,
)
from architect_framework.application.stages.repair_impact import RUN_REPORT_REL, iter_architecture_pages
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError

DP_COHERE_ID = "DP-COHERE"


def cohere_valid_choices(contracts_repo: Any = None) -> tuple[str, ...]:
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return tuple(dp_option_keys(repo, DP_COHERE_ID, include_abstain=False))


def cohere_options(contracts_repo: Any = None) -> tuple[str, ...]:
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return tuple(dp_option_keys(repo, DP_COHERE_ID, include_abstain=True))
MAX_COHERE_QUOTES_PER_PAGE = 3
MAX_COHERE_QUOTE_CHARS = 320
COHERE_ENTITY_FACT_KINDS: frozenset[str] = frozenset({"entity", "domain_entity", "table", "state_set", "endpoint"})
_ENTITY_COLLECTION_KEYS: tuple[str, ...] = (
    "entities",
    "entity_names",
    "tables",
    "discovered_sql_tables",
    "discovered_state_machines",
    "states",
)
_MODULE_ENTITY_KEYS: tuple[str, ...] = ("entities", "tables", "states")
_ID_LIST_KEYS: tuple[str, ...] = ("adrs", "e2e_flows", "requirements")
_CLAUSE_LIST_KEYS: tuple[str, ...] = ("clauses", "normative_clauses")
_ENTITY_NAME_FIELDS: tuple[str, ...] = ("name", "entity_name", "table_name", "title")


def load_dp_cohere_contract(contracts_repo: Any = None) -> dict[str, Any]:
    """Load and validate ``contracts/dp/DP-COHERE.yml`` (SPEC_21 S21.4); fail closed on invalid schema."""
    from architect_framework.application import ports as app_ports  # noqa: PLC0415

    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    data = load_dp_contract(repo, DP_COHERE_ID)
    opts = [str(o.get("key") or "") for o in (data.get("options") or []) if isinstance(o, Mapping)]
    expected_opts = cohere_options(repo)
    if set(expected_opts) - set(opts) or data.get("abstain_option") != "abstain":
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"dp/DP-COHERE.yml must declare options {list(expected_opts)}")
    mc = data.get("min_confidence")
    if isinstance(mc, bool) or not isinstance(mc, (int, float)) or not (0.0 < float(mc) <= 1.0):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "dp/DP-COHERE.yml min_confidence must be in (0, 1]")
    return dict(data)


def _is_unsafe_file(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)() or (path.exists() and not path.is_file())


def _collect_entity_item(item: Any, entity_names: set[str], ledger_ids: set[str]) -> None:
    if isinstance(item, str) and len(item.strip()) >= 2:
        entity_names.add(item.strip())
        return
    if not isinstance(item, Mapping):
        return
    for key in _ENTITY_NAME_FIELDS:
        val = item.get(key)
        if isinstance(val, str) and len(val.strip()) >= 2:
            entity_names.add(val.strip())
    for key in ("id", "entity_id", "clause_id"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            ledger_ids.add(val.strip())


def extract_ledger_cohere_tokens(ledger: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """Return sorted ``(ledger_ids, entity_names)`` extracted strictly from a canonical ledger mapping."""
    ledger_ids: set[str] = set()
    entity_names: set[str] = set()

    for list_key in _CLAUSE_LIST_KEYS:
        for clause in ledger.get(list_key) or ():
            if not isinstance(clause, Mapping):
                continue
            for key in ("clause_id", "id"):
                val = clause.get(key)
                if isinstance(val, str) and val.strip():
                    ledger_ids.add(val.strip())
            if clause.get("kind") == "structural" and clause.get("fact_kind") in COHERE_ENTITY_FACT_KINDS:
                _collect_entity_item(clause, entity_names, ledger_ids)

    modules = ledger.get("modules")
    if isinstance(modules, Mapping):
        for prof in modules.values():
            if not isinstance(prof, Mapping):
                continue
            for sid in prof.get("source_ids") or ():
                if isinstance(sid, str) and sid.strip():
                    ledger_ids.add(sid.strip())
            for mkey in _MODULE_ENTITY_KEYS:
                for item in prof.get(mkey) or ():
                    _collect_entity_item(item, entity_names, ledger_ids)

    for ekey in _ENTITY_COLLECTION_KEYS:
        for item in ledger.get(ekey) or ():
            _collect_entity_item(item, entity_names, ledger_ids)

    for excl in ledger.get("exclusions") or ():
        if isinstance(excl, Mapping):
            for key in ("anchor_ref", "clause_id", "id"):
                val = excl.get(key)
                if isinstance(val, str) and val.strip():
                    ledger_ids.add(val.strip())

    for key in _ID_LIST_KEYS:
        val = ledger.get(key)
        if isinstance(val, Mapping):
            ledger_ids.update(str(k).strip() for k in val if str(k).strip())
        elif isinstance(val, Iterable) and not isinstance(val, (str, bytes)):
            for item in val:
                if isinstance(item, str) and item.strip():
                    ledger_ids.add(item.strip())
                elif isinstance(item, Mapping):
                    for id_key in ("id", "clause_id"):
                        raw = item.get(id_key)
                        if isinstance(raw, str) and raw.strip():
                            ledger_ids.add(raw.strip())

    return sorted(ledger_ids), sorted(entity_names)


def load_ledger_cohere_tokens(ledger_path: Path) -> tuple[list[str], list[str]]:
    """Load canonical ledger JSON fail-closed and extract ``(ledger_ids, entity_names)``."""
    if _is_unsafe_file(ledger_path):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger is unsafe or not a regular file")
    if not ledger_path.exists():
        return [], []
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read canonical ledger: {type(exc).__name__}") from exc
    if not isinstance(ledger, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger must be a JSON object")
    return extract_ledger_cohere_tokens(ledger)


def _body_with_line_offset(text: str) -> tuple[str, int]:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.startswith("---\n") and (end := norm.find("\n---", 4)) >= 0:
        try:
            fm = app_ports.get_yaml_parser().safe_load(norm[4:end])
        except app_ports.YamlParseError:
            return norm, 0
        if isinstance(fm, dict):
            nl = norm.find("\n", end + 4)
            return (norm[nl + 1 :], norm[: nl + 1].count("\n")) if nl >= 0 else ("", norm.count("\n") + 1)
    return norm, 0


def _compile_token_patterns(tokens: Iterable[str], *, boundary: str, ignore_case: bool) -> list[tuple[str, re.Pattern[str]]]:
    flags = re.IGNORECASE if ignore_case else 0
    edge_left, edge_right = boundary.split("|", 1)
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for tok in sorted({t for t in tokens if t}, key=len, reverse=True):
        compiled.append((tok, re.compile(rf"{edge_left}{re.escape(tok)}{edge_right}", flags)))
    return compiled


def _matched_lines_for_page(
    content: str,
    id_patterns: list[tuple[str, re.Pattern[str]]],
    entity_patterns: list[tuple[str, re.Pattern[str]]],
) -> tuple[set[str], set[str], dict[str, list[dict[str, Any]]]]:
    body, line_offset = _body_with_line_offset(content)
    matched_ids: set[str] = set()
    matched_entities: set[str] = set()
    lines_by_token: dict[str, list[dict[str, Any]]] = {}
    for idx, raw_line in enumerate(body.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        file_line = line_offset + idx
        snippet = redact_jev_text(stripped, max_chars=MAX_COHERE_QUOTE_CHARS)
        for tok, pat in id_patterns:
            if pat.search(stripped):
                matched_ids.add(tok)
                lines_by_token.setdefault(tok, []).append({"line": file_line, "quote": snippet})
        for tok, pat in entity_patterns:
            if pat.search(stripped):
                matched_entities.add(tok)
                lines_by_token.setdefault(tok, []).append({"line": file_line, "quote": snippet})
    return matched_ids, matched_entities, lines_by_token


def _collect_pair_quotes(tokens: Iterable[str], lines_by_token: Mapping[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    quotes: list[dict[str, Any]] = []
    seen_lines: set[int] = set()
    for tok in tokens:
        for entry in lines_by_token.get(tok, ()):
            ln = int(entry["line"])
            if ln in seen_lines:
                continue
            seen_lines.add(ln)
            quotes.append(dict(entry))
            if len(quotes) >= MAX_COHERE_QUOTES_PER_PAGE:
                return quotes
    return quotes


def cohere_candidate_pairs(pages_by_path: Mapping[str, str], ledger: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Select ordered page pairs strictly when they share at least one canonical ledger id or entity name."""
    ledger_ids, entity_names = extract_ledger_cohere_tokens(ledger)
    if not ledger_ids and not entity_names:
        return []
    id_patterns = _compile_token_patterns(ledger_ids, boundary=r"(?<![A-Za-z0-9_-])|(?![A-Za-z0-9_-])", ignore_case=False)
    ent_patterns = _compile_token_patterns(entity_names, boundary=r"(?<![A-Za-z0-9_])|(?![A-Za-z0-9_])", ignore_case=True)

    ordered_pages = [
        rel.replace("\\", "/")
        for rel in sorted(pages_by_path)
        if rel.replace("\\", "/") != RUN_REPORT_REL
    ]
    page_data: dict[str, tuple[set[str], set[str], dict[str, list[dict[str, Any]]]]] = {}
    for rel in ordered_pages:
        page_data[rel] = _matched_lines_for_page(pages_by_path[rel], id_patterns, ent_patterns)

    pairs: list[dict[str, Any]] = []
    for i, page_a in enumerate(ordered_pages):
        ids_a, ents_a, lines_a = page_data[page_a]
        if not ids_a and not ents_a:
            continue
        for page_b in ordered_pages[i + 1 :]:
            ids_b, ents_b, lines_b = page_data[page_b]
            shared_ledger_ids = sorted(ids_a & ids_b)
            shared_entities = sorted(ents_a & ents_b)
            shared_ids = sorted(dict.fromkeys([*shared_ledger_ids, *shared_entities]))
            if not shared_ids:
                continue
            pairs.append(
                {
                    "pair_id": f"{page_a}::{page_b}",
                    "page_a": page_a,
                    "page_b": page_b,
                    "shared_ids": shared_ids,
                    "shared_ledger_ids": shared_ledger_ids,
                    "shared_entity_names": shared_entities,
                    "quotes_a": _collect_pair_quotes(shared_ids, lines_a),
                    "quotes_b": _collect_pair_quotes(shared_ids, lines_b),
                }
            )
    return pairs


def _drift_finding(pair: Mapping[str, Any], *, rail: str, confidence: float, rationale: str) -> dict[str, Any]:
    page_a, page_b = str(pair["page_a"]), str(pair["page_b"])
    shared = list(pair.get("shared_ids") or ())
    detail = f": {rationale}" if rationale else ""
    return {
        "code": "COHERE-DRIFT",
        "error_code": "ERR-DAG-VERIFICATION-FAILED",
        "severity": "major",
        "dp_id": DP_COHERE_ID,
        "pair_id": str(pair["pair_id"]),
        "page_a": page_a,
        "page_b": page_b,
        "target_page": page_a,
        "other_page": page_b,
        "target_pages": sorted([page_a, page_b]),
        "shared_ids": shared,
        "rail": rail,
        "confidence": confidence,
        "message": f"DP-COHERE drift between {page_a} and {page_b} on {', '.join(shared)}{detail}",
    }


def _read_workspace_pages_and_ledger(
    root: Path,
    pages_by_path: Mapping[str, str] | None,
    ledger: Mapping[str, Any] | None,
) -> tuple[dict[str, str], Mapping[str, Any]]:
    if pages_by_path is None:
        loaded_pages: dict[str, str] = {}
        for p in iter_architecture_pages(root):
            rel = p.relative_to(root).as_posix()
            try:
                loaded_pages[rel] = p.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Unreadable page {rel}: {type(exc).__name__}") from exc
    else:
        loaded_pages = {str(k).replace("\\", "/"): str(v) for k, v in pages_by_path.items()}

    if ledger is None:
        ledger_path = layout_for(root).path("canonical_ledger")
        if _is_unsafe_file(ledger_path):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger is unsafe or not a regular file")
        if not ledger_path.exists():
            loaded_ledger: Mapping[str, Any] = {}
        else:
            try:
                parsed = json.loads(ledger_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read canonical ledger: {type(exc).__name__}") from exc
            if not isinstance(parsed, Mapping):
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger must be a JSON object")
            loaded_ledger = parsed
    else:
        loaded_ledger = ledger
    return loaded_pages, loaded_ledger


def evaluate_dp_cohere(
    workspace_root: Path | str,
    *,
    pages_by_path: Mapping[str, str] | None = None,
    ledger: Mapping[str, Any] | None = None,
    wave: str = "stage4",
    contracts_repo: Any = None,
    jev_gateway: Any = None,
    batch_transport: Callable[[dict[str, Any]], Mapping[str, Mapping[str, Any]]] | None = None,
    max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
    max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
    calls_used: int = 0,
    sleep_fn: Callable[[float], None] = time.sleep,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Evaluate DP-COHERE across page pairs selected strictly by shared ledger id or entity name (S21.4)."""
    root = Path(workspace_root).resolve()
    contract = load_dp_cohere_contract(contracts_repo)
    loaded_pages, loaded_ledger = _read_workspace_pages_and_ledger(root, pages_by_path, ledger)
    pairs = cohere_candidate_pairs(loaded_pages, loaded_ledger)

    questions = [
        {
            "pair_id": p["pair_id"],
            "question": "Do both pages state consistent facts about the shared ledger id or entity name?",
            "subject": {
                "shared_ids": p["shared_ids"],
                "page_a": {"path": p["page_a"], "quotes": p["quotes_a"]},
                "page_b": {"path": p["page_b"], "quotes": p["quotes_b"]},
            },
        }
        for p in pairs
    ]
    batch = run_dp_batch(
        root,
        DP_COHERE_ID,
        questions,
        valid_choices=cohere_valid_choices(),
        all_options=cohere_options(),
        min_confidence=float(contract["min_confidence"]),
        wave=wave,
        id_key="pair_id",
        jev_gateway=jev_gateway,
        batch_transport=batch_transport,
        max_questions_per_request=max_questions_per_request,
        max_calls_per_run=max_calls_per_run,
        calls_used=calls_used,
        sleep_fn=sleep_fn,
        environ=environ,
    )

    verdicts: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    rail_b_queue: list[dict[str, Any]] = []
    coherent_count = 0

    for pair, res in zip(pairs, batch["results"]):
        entry = {
            **pair,
            "verdict": res["choice"],
            "rail": res["rail"],
            "confidence": res["confidence"],
            "rationale": res["rationale"],
            "needs_rail_b": res["needs_rail_b"],
            "rail_fallback_reason": res["rail_fallback_reason"],
        }
        verdicts.append(entry)
        if res["choice"] == "coherent":
            coherent_count += 1
        elif res["choice"] == "drift":
            findings.append(
                _drift_finding(pair, rail=res["rail"], confidence=res["confidence"], rationale=res["rationale"])
            )
        if res["needs_rail_b"]:
            rail_b_queue.append(entry)

    return {
        "dp_id": DP_COHERE_ID,
        "wave": wave,
        "candidate_pairs": pairs,
        "verdicts": verdicts,
        "findings": findings,
        "rail_b_queue": rail_b_queue,
        "jev_requests": batch["jev_requests"],
        "jev_calls_made": batch["jev_calls_made"],
        "counts": {
            "candidate_pairs": len(pairs),
            "coherent": coherent_count,
            "drift": len(findings),
            "rail_a_decided": batch["rail_a_decided"],
            "rail_b_escalated": len(rail_b_queue),
        },
    }


def apply_cohere_rail_b_verdicts(
    evaluation: Mapping[str, Any],
    verdicts: Mapping[str, str | Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply Rail B consistency auditor verdicts to abstained DP-COHERE pairs; emit findings on drift."""
    allowed_opts = cohere_options()
    parsed: dict[str, tuple[str, str]] = {}
    for pair_id, raw_val in verdicts.items():
        if isinstance(raw_val, Mapping):
            choice = str(raw_val.get("choice") or "").strip()
            rationale = str(raw_val.get("rationale") or "").strip()
        else:
            choice = str(raw_val or "").strip()
            rationale = ""
        if choice not in allowed_opts:
            raise ValueError(f"Invalid DP-COHERE Rail B choice {choice!r} for {pair_id!r}; expected {allowed_opts}")
        parsed[str(pair_id)] = (choice, rationale)

    updated: list[dict[str, Any]] = []
    remaining_rb: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    coherent_count = 0

    for item in evaluation.get("verdicts") or ():
        row = dict(item)
        pid = str(row["pair_id"])
        if pid in parsed:
            choice, rationale = parsed[pid]
            row["verdict"] = choice
            row["rail"] = "rail_b"
            row["rationale"] = rationale or row.get("rationale", "")
            row["needs_rail_b"] = choice == "abstain"
            if choice != "abstain":
                row["rail_fallback_reason"] = ""
        if row["verdict"] == "coherent":
            coherent_count += 1
        elif row["verdict"] == "drift":
            findings.append(
                _drift_finding(
                    row,
                    rail=str(row.get("rail") or "rail_b"),
                    confidence=float(row.get("confidence") or 0.0),
                    rationale=str(row.get("rationale") or ""),
                )
            )
        if row.get("needs_rail_b"):
            remaining_rb.append(row)
        updated.append(row)

    counts = dict(evaluation.get("counts") or {})
    counts["coherent"] = coherent_count
    counts["drift"] = len(findings)
    counts["rail_b_escalated"] = len(remaining_rb)
    return {
        **dict(evaluation),
        "verdicts": updated,
        "findings": findings,
        "rail_b_queue": remaining_rb,
        "counts": counts,
    }


if False:  # pragma: no cover
    COHERE_OPTIONS: tuple[str, ...]
    COHERE_VALID_CHOICES: tuple[str, ...]


def __getattr__(name: str) -> Any:
    if name == "COHERE_OPTIONS":
        return cohere_options()
    if name == "COHERE_VALID_CHOICES":
        return cohere_valid_choices()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "COHERE_OPTIONS",
    "DP_COHERE_ID",
    "apply_cohere_rail_b_verdicts",
    "cohere_candidate_pairs",
    "evaluate_dp_cohere",
    "extract_ledger_cohere_tokens",
    "load_dp_cohere_contract",
    "load_ledger_cohere_tokens",
]
