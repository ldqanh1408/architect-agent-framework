#!/usr/bin/env python3
"""Record offline JEV eval cassettes (tests/eval/dp/<DP>/jev_cassette.jsonl) once with owner key (S21.5)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.dp_registry import V1_DECISION_POINTS
from architect_framework.application.jev_gate import (
    default_eval_dir,
    evaluate_dp_gate,
    load_eval_cases,
)
from architect_framework.domain.jev_cassette import cassette_question_key, deterministic_option_order
from architect_framework.infrastructure.llm.decision_transport import (
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    MAX_RETRY_AFTER_S,
    RAIL_A_MAX_ABSTAIN,
    RAIL_A_MIN_ACCURACY,
    BudgetedDecisionTransport,
    build_decision_transport,
    chunk_jev_questions,
)
from architect_framework.infrastructure.security.redaction import redact_text


def _resolve_api_key(environ: Mapping[str, str], *, workspace_root: Path | None = None) -> str:
    val = str(environ.get("AAF_DECISION_API_KEY") or "").strip()
    if val:
        return val
    if workspace_root is not None:
        from architect_framework.application.key_store import resolve_jev_api_key  # noqa: PLC0415

        stored = resolve_jev_api_key(workspace_root)
        if stored.value:
            return stored.value
    return ""


def _normalize_verdict(res: Mapping[str, Any], options: Sequence[str]) -> tuple[str, float, str]:
    raw_choice = str(res.get("choice") or "abstain").strip()
    conf = float(res.get("confidence") or 0.0)
    rationale = str(res.get("rationale") or "")[:300]
    non_abstain = [o for o in options if o != "abstain"]
    if raw_choice in options:
        return raw_choice, conf, rationale
    if raw_choice == "pass" and len(non_abstain) == 1:
        return non_abstain[0], conf, rationale
    if raw_choice == "fail" and len(non_abstain) == 1:
        return "abstain", conf, rationale
    return "abstain", conf, rationale


def record_dp_cassette(
    dp_id: str,
    *,
    eval_dir: Path | None = None,
    transport: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
    max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
    min_accuracy: float = RAIL_A_MIN_ACCURACY,
    max_abstain: float = RAIL_A_MAX_ABSTAIN,
    environ: Mapping[str, str] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Record seed=0 and seed=1 cassette entries for ``dp_id`` and return offline gate metrics."""
    if dp_id not in V1_DECISION_POINTS:
        raise ValueError(f"Unknown decision point {dp_id!r}")
    root = Path(eval_dir) if eval_dir is not None else default_eval_dir()
    cases = load_eval_cases(root / dp_id / "cases.jsonl", expected_dp_id=dp_id)

    active_transport = transport
    if active_transport is None:
        env = os.environ if environ is None else environ
        key = _resolve_api_key(env)
        if not key:
            raise ValueError("ERR-JEV-TRANSPORT-NO-KEY: set AAF_DECISION_API_KEY (or key store entry) before recording")
        active_transport = build_decision_transport(
            "jev",
            key,
            environ=env,
            sleep_fn=sleep_fn,
            max_calls_per_run=max_calls_per_run,
        )
        assert active_transport is not None
    elif not isinstance(active_transport, BudgetedDecisionTransport):
        active_transport = BudgetedDecisionTransport(
            active_transport,
            max_questions_per_request=max_questions_per_request,
            max_calls_per_run=max_calls_per_run,
        )

    pairs: list[tuple[dict[str, Any], int, list[str], str]] = []
    for case in cases:
        options = [str(o) for o in case["options"]]
        for seed in (0, 1):
            ordered = deterministic_option_order(dp_id, options, seed=seed)
            key = cassette_question_key(dp_id, case["subject"], options, seed=seed)
            pairs.append((case, seed, ordered, key))

    rows_by_key: dict[str, dict[str, Any]] = {}
    for batch in chunk_jev_questions(pairs, max_questions_per_request=max_questions_per_request):
        for case, seed, ordered, key in batch:
            raw = active_transport({
                "dp_id": dp_id,
                "subject": case["subject"],
                "options": ordered,
                "seed": seed,
            })
            choice, conf, rationale = _normalize_verdict(raw, ordered)
            rows_by_key[key] = {
                "key": key,
                "dp_id": dp_id,
                "case_id": case["id"],
                "seed": seed,
                "options": ordered,
                "choice": choice,
                "confidence": round(conf, 6),
                "rationale": redact_text(rationale, include_env=True),
            }

    cassette_path = root / dp_id / "jev_cassette.jsonl"
    cassette_path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(rows_by_key[k], ensure_ascii=False, sort_keys=True) + "\n" for k in sorted(rows_by_key))
    cassette_path.write_bytes(text.encode("utf-8"))
    report = evaluate_dp_gate(
        dp_id,
        eval_dir=root,
        min_accuracy=min_accuracy,
        max_abstain=max_abstain,
    )
    report["cassette_path"] = str(cassette_path)
    report["recorded_entries"] = len(rows_by_key)
    report["order_seeds"] = [0, 1]
    report["retry_after_cap_s"] = MAX_RETRY_AFTER_S
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record offline JEV eval cassettes (SPEC_21 S21.5).")
    parser.add_argument("--dp", action="append", dest="dps", help="DP id to record (repeatable; defaults to all).")
    parser.add_argument("--eval-dir", type=Path, default=None, help="Override eval fixture root.")
    parser.add_argument("--max-questions", type=int, default=MAX_JEV_QUESTIONS_PER_REQUEST)
    parser.add_argument("--max-calls", type=int, default=MAX_JEV_CALLS_PER_RUN)
    parser.add_argument("--strict-gate", action="store_true", help="Exit 1 if any DP fails gate thresholds.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    targets = tuple(args.dps) if args.dps else V1_DECISION_POINTS
    results: dict[str, Any] = {}
    for dp_id in targets:
        try:
            results[dp_id] = record_dp_cassette(
                dp_id,
                eval_dir=args.eval_dir,
                max_questions_per_request=args.max_questions,
                max_calls_per_run=args.max_calls,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            safe = redact_text(f"{type(exc).__name__}: {exc}", include_env=True)
            sys.stderr.write(json.dumps({"dp_id": dp_id, "error_code": "ERR-JEV-RECORD-FAILED", "error": safe}) + "\n")
            return 2

    print(json.dumps({"results": results}, indent=2, sort_keys=True))
    if args.strict_gate and any(not info.get("passed", False) for info in results.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
