"""Offline JEV eval corpus validator, stratified sampler, dual-order evaluator, and Rail A gate (S21.4/S21.5)."""

from __future__ import annotations

import inspect
import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.decision_rail import FALLBACK_REASONS, resolve_decision_model, resolve_rail_setting
from architect_framework.domain.jev_cassette import (
    GATE_STATUS_FAIL,
    GATE_STATUS_PASS,
    GATE_STATUS_UNMEASURED,
    RAIL_A_MAX_ABSTAIN,
    RAIL_A_MIN_ACCURACY,
    CassetteMissError,
    cassette_question_key,
)

EVAL_CATEGORIES: tuple[str, ...] = ("gold", "negative", "adversarial")
LADDER_FALLBACK_REASONS: tuple[str, ...] = (*FALLBACK_REASONS, "not_measured", "budget")
_HIGH_RISK_WORDS = 25
_MISSING = object()
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$")


def default_eval_dir() -> Path:
    """Return the active eval fixture directory (``AAF_JEV_EVAL_DIR`` or shipped ``tests/eval/dp``)."""
    override = str(os.environ.get("AAF_JEV_EVAL_DIR") or "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "tests" / "eval" / "dp"


def _split_sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(str(text or "")) if part.strip()]


def map_sentences_to_sections(doc_text: str, sections: Sequence[str] = ()) -> list[tuple[str, str]]:
    """Map sentences in ``doc_text`` to headings or section names (v4 ``stratified_sampler`` port)."""
    current = str(sections[0]) if sections else "root"
    known = {str(s).strip().lower(): str(s) for s in sections if str(s).strip()}
    mapped: list[tuple[str, str]] = []
    for raw_line in str(doc_text or "").splitlines():
        heading = _HEADING_RE.match(raw_line)
        if heading:
            title = heading.group(1).strip()
            current = known.get(title.lower(), title)
            continue
        for sent in _split_sentences(raw_line):
            mapped.append((sent, current))
    return mapped


def is_high_risk_sentence(sentence: str, plain_terms: Sequence[str] = ()) -> bool:
    """True for long (>25 words), compound (semicolon), or plain-term risk sentences."""
    if len(sentence.split()) > _HIGH_RISK_WORDS or ";" in sentence:
        return True
    lowered = sentence.lower()
    return any(str(term).lower() in lowered for term in plain_terms if str(term).strip())


def stratified_sentence_sample(
    doc_text: str,
    sections: Sequence[str] = (),
    target_count: int = 8,
    plain_terms: Sequence[str] = (),
) -> list[str]:
    """Select high-risk and section-diverse sentences while preserving original document order."""
    if isinstance(target_count, bool) or target_count < 1:
        raise ValueError(f"target_count must be >= 1, got {target_count!r}")
    mapped = map_sentences_to_sections(doc_text, sections)
    if len(mapped) <= target_count:
        return [sent for sent, _sec in mapped]
    sec_order: list[str] = []
    by_sec_high: dict[str, list[int]] = {}
    by_sec_rest: dict[str, list[int]] = {}
    for idx, (sent, sec) in enumerate(mapped):
        if sec not in by_sec_high:
            sec_order.append(sec)
            by_sec_high[sec] = []
            by_sec_rest[sec] = []
        bucket = by_sec_high if is_high_risk_sentence(sent, plain_terms) else by_sec_rest
        bucket[sec].append(idx)

    chosen: set[int] = set()
    for buckets in (by_sec_high, by_sec_rest):
        cursors = {sec: 0 for sec in sec_order}
        progressed = True
        while len(chosen) < target_count and progressed:
            progressed = False
            for sec in sec_order:
                pos = cursors[sec]
                items = buckets[sec]
                if pos < len(items):
                    chosen.add(items[pos])
                    cursors[sec] = pos + 1
                    progressed = True
                    if len(chosen) >= target_count:
                        break
    return [mapped[idx][0] for idx in sorted(chosen)]


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """Return 95% Wilson score interval ``(low, high)`` or ``None`` when ``total <= 0``."""
    if total <= 0:
        return None
    p = max(0.0, min(1.0, successes / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return round(max(0.0, center - half), 6), round(min(1.0, center + half), 6)


def cluster_intervals(rows: Sequence[Mapping[str, Any]], key: str = "source_group") -> dict[str, Any]:
    """Leave-one-cluster-out jackknife bounds on accuracy across ``source_group`` clusters."""
    clusters: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        grp = str(row.get(key) or row.get("id") or "default")
        clusters.setdefault(grp, []).append(row)
    if len(clusters) < 2:
        return {"clusters": len(clusters), "accuracy_bounds": None}
    leave_out_acc: list[float] = []
    for drop in clusters:
        kept = [r for grp, items in clusters.items() if grp != drop for r in items]
        answered = [r for r in kept if r.get("verdict") != "abstain"]
        if answered:
            acc = sum(1 for r in answered if r.get("verdict") == r.get("expected")) / len(answered)
            leave_out_acc.append(round(acc, 6))
    if not leave_out_acc:
        return {"clusters": len(clusters), "accuracy_bounds": None}
    return {"clusters": len(clusters), "accuracy_bounds": (min(leave_out_acc), max(leave_out_acc))}


def load_eval_cases(cases_path: Path, *, expected_dp_id: str | None = None) -> list[dict[str, Any]]:
    """Load and validate an eval ``cases.jsonl`` file without synthetic defaults."""
    if not cases_path.is_file():
        raise FileNotFoundError(f"ERR-JEV-EVAL-CASES-MISSING: {cases_path}")
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for lineno, raw in enumerate(cases_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        row = json.loads(raw)
        if not isinstance(row, Mapping):
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} must be a JSON object")
        cid = str(row.get("id") or "").strip()
        if not cid or cid in seen_ids:
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} missing or duplicate id {cid!r}")
        seen_ids.add(cid)
        dp_id = str(row.get("dp_id") or "").strip()
        if expected_dp_id and dp_id != expected_dp_id:
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} dp_id {dp_id!r} != {expected_dp_id!r}")
        cat = str(row.get("category") or "").strip()
        if cat not in EVAL_CATEGORIES:
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} invalid category {cat!r}")
        options = [str(o) for o in (row.get("options") or ()) if str(o).strip()]
        if not options or "abstain" not in options:
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} options must include 'abstain'")
        expected = str(row.get("expected") or "").strip()
        if expected not in options:
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} expected {expected!r} not in options")
        subject = row.get("subject")
        if not isinstance(subject, Mapping) or not subject:
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} subject must be a non-empty object")
        prov = row.get("provenance")
        if not isinstance(prov, Mapping) or not str(prov.get("source") or "").strip():
            raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path}:{lineno} provenance.source required")
        cases.append(dict(row))
    if not cases:
        raise ValueError(f"ERR-JEV-EVAL-INVALID: {cases_path} contains zero eval cases")
    return cases


def load_jev_cassette(cassette_path: Path) -> dict[str, dict[str, Any]]:
    """Load an offline ``jev_cassette.jsonl`` keyed by SHA256 question digest; fail closed on invalid rows."""
    entries: dict[str, dict[str, Any]] = {}
    for lineno, raw in enumerate(cassette_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"ERR-JEV-CASSETTE-INVALID: {cassette_path}:{lineno}: {exc}") from exc
        if not isinstance(row, Mapping) or not str(row.get("key") or "").strip():
            raise ValueError(f"ERR-JEV-CASSETTE-INVALID: {cassette_path}:{lineno} missing 'key'")
        conf = row.get("confidence")
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0.0 <= float(conf) <= 1.0:
            raise ValueError(f"ERR-JEV-CASSETTE-INVALID: {cassette_path}:{lineno} invalid confidence")
        entries[str(row["key"])] = dict(row)
    return entries


def _effective_seed_choice(entry: Mapping[str, Any], options: Sequence[str], min_confidence: float) -> str:
    choice = str(entry.get("choice") or "abstain").strip()
    conf = float(entry.get("confidence", 0.0))
    if choice not in options or choice == "abstain" or conf < min_confidence:
        return "abstain"
    return choice


def _dp_min_confidence(dp_id: str, contracts_repo: Any, override: float | None) -> float:
    if override is not None:
        return float(override)
    from architect_framework.application.dp_registry import load_dp_contract
    from architect_framework.application.ports import get_contract_repo

    repo = contracts_repo if contracts_repo is not None else get_contract_repo()
    return float(load_dp_contract(repo, dp_id)["min_confidence"])


def evaluate_dp_gate(
    dp_id: str,
    *,
    eval_dir: Path | None = None,
    min_accuracy: float = RAIL_A_MIN_ACCURACY,
    max_abstain: float = RAIL_A_MAX_ABSTAIN,
    min_confidence: float | None = None,
    contracts_repo: Any = None,
    strict_cassette: bool = True,
) -> dict[str, Any]:
    """Evaluate offline cassette quality and option-order stability for ``dp_id`` (S21.5)."""
    from architect_framework.application.dp_registry import V1_DECISION_POINTS  # noqa: PLC0415

    if dp_id not in V1_DECISION_POINTS:
        raise ValueError(f"Unknown decision point {dp_id!r}; expected one of {', '.join(V1_DECISION_POINTS)}")
    root = Path(eval_dir) if eval_dir is not None else default_eval_dir()
    cases_path = root / dp_id / "cases.jsonl"
    cassette_path = root / dp_id / "jev_cassette.jsonl"
    if not cases_path.is_file():
        return {
            "dp_id": dp_id,
            "status": GATE_STATUS_UNMEASURED,
            "rail_a": GATE_STATUS_UNMEASURED,
            "rail_a_allowed": False,
            "passed": False,
            "reason": "cases_missing",
            "cases_total": 0,
            "categories": {c: 0 for c in EVAL_CATEGORIES},
            "accuracy": None,
            "abstain_rate": None,
            "accuracy_ci_95": None,
        }

    cases = load_eval_cases(cases_path, expected_dp_id=dp_id)
    cat_counts = {cat: sum(1 for c in cases if c["category"] == cat) for cat in EVAL_CATEGORIES}
    if not cassette_path.is_file() or not cassette_path.read_text(encoding="utf-8").strip():
        return {
            "dp_id": dp_id,
            "status": GATE_STATUS_UNMEASURED,
            "rail_a": GATE_STATUS_UNMEASURED,
            "rail_a_allowed": False,
            "passed": False,
            "reason": GATE_STATUS_UNMEASURED,
            "cases_total": len(cases),
            "categories": cat_counts,
            "accuracy": None,
            "abstain_rate": None,
            "accuracy_ci_95": None,
        }

    entries = load_jev_cassette(cassette_path)
    conf_floor = _dp_min_confidence(dp_id, contracts_repo, min_confidence)
    records: list[dict[str, Any]] = []
    missing_keys: list[str] = []
    for case in cases:
        options = [str(o) for o in case["options"]]
        k0 = cassette_question_key(dp_id, case["subject"], options, seed=0)
        k1 = cassette_question_key(dp_id, case["subject"], options, seed=1)
        if k0 not in entries or k1 not in entries:
            missing_key = k0 if k0 not in entries else k1
            missing_seed = 0 if k0 not in entries else 1
            if strict_cassette:
                raise CassetteMissError(
                    f"ERR-JEV-CASSETTE-MISS: missing answer for {dp_id} case={case['id']} seed={missing_seed} key={missing_key}"
                )
            missing_keys.append(f"{case['id']}:seed={missing_seed}")
            continue
        c0 = _effective_seed_choice(entries[k0], options, conf_floor)
        c1 = _effective_seed_choice(entries[k1], options, conf_floor)
        flipped = c0 != c1
        verdict = "abstain" if (flipped or c0 == "abstain") else c0
        records.append({
            "id": case["id"],
            "category": case["category"],
            "expected": case["expected"],
            "verdict": verdict,
            "flipped": flipped,
            "source_group": case.get("source_group"),
        })

    if missing_keys:
        return {
            "dp_id": dp_id,
            "status": GATE_STATUS_UNMEASURED,
            "rail_a": GATE_STATUS_UNMEASURED,
            "rail_a_allowed": False,
            "passed": False,
            "reason": f"ERR-JEV-CASSETTE-MISS ({len(missing_keys)})",
            "cases_total": len(cases),
            "categories": cat_counts,
            "accuracy": None,
            "abstain_rate": None,
            "accuracy_ci_95": None,
        }

    total = len(records)
    abstained = sum(1 for r in records if r["verdict"] == "abstain")
    flips = sum(1 for r in records if r["flipped"])
    answered = total - abstained
    correct = sum(1 for r in records if r["verdict"] != "abstain" and r["verdict"] == r["expected"])
    accuracy = round(correct / answered, 6) if answered > 0 else 0.0
    abstain_rate = round(abstained / total, 6) if total > 0 else 1.0
    has_all_cats = all(cat_counts[c] > 0 for c in EVAL_CATEGORIES)
    passed = total > 0 and answered > 0 and has_all_cats and accuracy >= min_accuracy and abstain_rate <= max_abstain
    order_failed = not passed and flips > 0 and abstain_rate > max_abstain
    fail_label = f"{GATE_STATUS_UNMEASURED}-by-order" if order_failed else GATE_STATUS_UNMEASURED
    return {
        "dp_id": dp_id,
        "status": GATE_STATUS_PASS if passed else GATE_STATUS_FAIL,
        "rail_a": "allowed" if passed else fail_label,
        "rail_a_allowed": passed,
        "passed": passed,
        "reason": "" if passed else (fail_label if order_failed else GATE_STATUS_FAIL),
        "cases_total": total,
        "answered": answered,
        "correct": correct,
        "abstained": abstained,
        "flips": flips,
        "categories": cat_counts,
        "accuracy": accuracy,
        "abstain_rate": abstain_rate,
        "accuracy_ci_95": wilson(correct, answered),
        "cluster_ci": cluster_intervals(records),
    }


def evaluate_all_dp_gates(*, eval_dir: Path | None = None, strict_cassette: bool = True) -> dict[str, dict[str, Any]]:
    """Evaluate S21.5 Rail A gates across every registered v1 DP."""
    from architect_framework.application.dp_registry import V1_DECISION_POINTS  # noqa: PLC0415

    return {
        dp_id: evaluate_dp_gate(dp_id, eval_dir=eval_dir, strict_cassette=strict_cassette)
        for dp_id in V1_DECISION_POINTS
    }


def receipt_rail_a_gates(*, eval_dir: Path | None = None) -> dict[str, str]:
    """Compact per-DP gate summary included in completion receipts (S21.5, S08.1)."""
    gates = evaluate_all_dp_gates(eval_dir=eval_dir, strict_cassette=False)
    return {dp_id: str(info["status"]) for dp_id, info in gates.items()}


def doctor_jev_gates(*, eval_dir: Path | None = None) -> dict[str, Any]:
    """Structured JEV gate report for ``architect_doctor`` (S21.5)."""
    gates = evaluate_all_dp_gates(eval_dir=eval_dir, strict_cassette=False)
    measured = [dp for dp, info in gates.items() if info["status"] == GATE_STATUS_PASS]
    failed = [dp for dp, info in gates.items() if info["status"] == GATE_STATUS_FAIL]
    not_measured = [dp for dp, info in gates.items() if info["status"] == GATE_STATUS_UNMEASURED]
    return {
        "rail_a_min_accuracy": RAIL_A_MIN_ACCURACY,
        "rail_a_max_abstain": RAIL_A_MAX_ABSTAIN,
        "measured": measured,
        "failed": failed,
        "not_measured": not_measured,
        "decision_points": gates,
    }


def prepare_rail_a_call(
    workspace_root: Path | str,
    dp_id: str,
    *,
    jev_gateway: Any = None,
    eval_dir: Path | None = None,
) -> tuple[Any | None, bool, str | None]:
    """Shared Rail A preflight (rail setting, key availability, JEV S21.5 eval gate)."""
    root = Path(workspace_root)
    setting = resolve_rail_setting(root, os.environ)
    if setting.mode == "b":
        return None, False, None
    gateway = jev_gateway
    if gateway is None:
        try:
            gateway = app_ports.get_jev_gateway()
        except RuntimeError:
            return None, False, ("key_missing" if setting.mode == "a" else None)

    rail_a_raw = inspect.getattr_static(gateway, "rail_a", _MISSING)
    rail_a_enabled = bool(rail_a_raw) if rail_a_raw is not _MISSING else False
    transport = inspect.getattr_static(gateway, "transport_call", None)
    api_key_raw = inspect.getattr_static(gateway, "api_key", _MISSING)
    has_api_key_attr = api_key_raw is not _MISSING
    api_key_val = None if not has_api_key_attr else api_key_raw
    is_cassette = bool(
        (transport is not None and inspect.getattr_static(transport, "is_cassette", False))
        or inspect.getattr_static(gateway, "is_cassette", False)
    )
    missing_key = has_api_key_attr and not api_key_val and not is_cassette
    if setting.mode == "auto" and (not rail_a_enabled or missing_key):
        return None, is_cassette, None
    if setting.mode == "a" and ((rail_a_raw is not _MISSING and not rail_a_enabled) or missing_key):
        return None, is_cassette, "key_missing"

    model = resolve_decision_model(root, os.environ)
    if model.kind == "jev":
        gate = evaluate_dp_gate(dp_id, eval_dir=eval_dir)
        if not gate["rail_a_allowed"]:
            return None, is_cassette, GATE_STATUS_UNMEASURED
    return gateway, is_cassette, None


def normalize_fallback_reason(exc: BaseException) -> str:
    """Map transport/gateway errors to allowed ladder fallback reasons."""
    named = getattr(exc, "reason", None)
    if named in LADDER_FALLBACK_REASONS:
        return str(named)
    return "timeout" if isinstance(exc, TimeoutError) else "malformed"


__all__ = [
    "EVAL_CATEGORIES",
    "GATE_STATUS_FAIL",
    "GATE_STATUS_PASS",
    "GATE_STATUS_UNMEASURED",
    "LADDER_FALLBACK_REASONS",
    "cluster_intervals",
    "default_eval_dir",
    "doctor_jev_gates",
    "evaluate_all_dp_gates",
    "evaluate_dp_gate",
    "is_high_risk_sentence",
    "load_eval_cases",
    "load_jev_cassette",
    "map_sentences_to_sections",
    "normalize_fallback_reason",
    "prepare_rail_a_call",
    "receipt_rail_a_gates",
    "stratified_sentence_sample",
    "wilson",
]
