"""Shared JEV Rail A client helpers for DP-07 (batching <=20, budget <=50, 429 retry <=10s, option order)."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)

from architect_framework.application import ports as app_ports
from architect_framework.application.decision_rail import resolve_decision_model, resolve_rail_setting
from architect_framework.application.dp_registry import dp_option_keys
from architect_framework.application.jev_gate import (
    GATE_STATUS_UNMEASURED,
    LADDER_FALLBACK_REASONS,
    evaluate_dp_gate,
    normalize_fallback_reason,
    prepare_rail_a_call,
)
from architect_framework.application.stages.stage4_dp07_items import ChecklistItemSpec
from architect_framework.domain.errors import AafError
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.jev_cassette import (
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    MAX_RETRY_AFTER_S,
    CassetteMissError,
    deterministic_option_order,
)

def dp07_options(contracts_repo: Any = None) -> tuple[str, ...]:
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return tuple(dp_option_keys(repo, "DP-07", include_abstain=True))


def normalize_verdict_choice(raw_choice: str) -> str:
    lowered = str(raw_choice or "").strip().lower()
    if lowered in ("met", "pass"):
        return "met"
    if lowered in ("not_met", "fail"):
        return "not_met"
    return "abstain"


def _extract_retry_after(exc: BaseException) -> float | None:
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    reason = getattr(exc, "reason", None)
    if status == 429 or reason == "http_429" or "429" in str(exc):
        raw = getattr(exc, "retry_after", None)
        try:
            delay = float(raw) if raw is not None else 0.0
        except (TypeError, ValueError) as exc:
            _LOG.debug("Non-numeric retry_after %r on 429 error: %s", raw, exc)
            delay = 0.0
        return max(0.0, min(delay, MAX_RETRY_AFTER_S))
    return None


def _call_with_429_retry(
    fn: Callable[[dict[str, Any]], dict[str, Any]],
    payload: dict[str, Any],
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    try:
        return fn(payload)
    except CassetteMissError:
        raise
    except (OSError, TimeoutError, ValueError, RuntimeError, AafError) as exc:
        delay = _extract_retry_after(exc)
        if delay is None:
            raise
        if delay > 0.0:
            sleep_fn(delay)
        return fn(payload)


def _fallback_reason_of(exc: BaseException) -> str:
    if _extract_retry_after(exc) is not None:
        return "http_4xx"
    reason = normalize_fallback_reason(exc)
    return reason if reason in LADDER_FALLBACK_REASONS else "malformed"


def preflight_dp07_gateway(
    workspace_root: Path,
    gateway: Any,
    environ: Mapping[str, str],
    eval_dir: Path | None,
) -> tuple[Any | None, bool, str, str]:
    """Check rail mode, gateway readiness, and S21.5 DP-07 measured gate before calling Rail A."""
    setting = resolve_rail_setting(workspace_root, environ)
    if setting.mode == "b":
        return None, False, setting.mode, ""
    if gateway is not None and getattr(gateway, "rail_a", True) is False:
        return None, False, setting.mode, ("key_missing" if setting.mode == "a" else "")
    if environ is os.environ:
        active_gw, is_cassette, reason = prepare_rail_a_call(
            workspace_root, "DP-07", jev_gateway=gateway, eval_dir=eval_dir
        )
        return active_gw, is_cassette, setting.mode, str(reason or "")

    active_gw = gateway
    if active_gw is None:
        try:
            active_gw = app_ports.get_jev_gateway()
        except RuntimeError:
            return None, False, setting.mode, ("key_missing" if setting.mode == "a" else "")
    transport = getattr(active_gw, "transport_call", None)
    is_cassette = bool(
        getattr(transport, "is_cassette", False) or getattr(active_gw, "is_cassette", False)
    )
    has_key = bool(getattr(active_gw, "api_key", None))
    if not getattr(active_gw, "rail_a", False) or (not has_key and not is_cassette):
        return None, is_cassette, setting.mode, ("key_missing" if setting.mode == "a" else "")
    model = resolve_decision_model(workspace_root, environ)
    if model.kind == "jev":
        gate = evaluate_dp_gate("DP-07", eval_dir=eval_dir)
        if not gate["rail_a_allowed"]:
            return None, is_cassette, setting.mode, GATE_STATUS_UNMEASURED
    return active_gw, is_cassette, setting.mode, ""


def _parse_verdict_dict(res: Mapping[str, Any], *, min_confidence: float) -> tuple[str, float, str]:
    raw_choice = str(res.get("choice", "abstain")).strip()
    try:
        conf = float(res.get("confidence", 0.0))
    except (TypeError, ValueError):
        return "abstain", 0.0, "malformed"
    choice = normalize_verdict_choice(raw_choice)
    if choice in ("met", "not_met") and conf >= min_confidence:
        return choice, conf, ""
    return "abstain", conf, "abstain"


def _row(item: ChecklistItemSpec, verdict: str, conf: float, reason: str) -> dict[str, Any]:
    return {
        "item": item,
        "verdict": verdict,
        "rail": "rail_a" if verdict in ("met", "not_met") else "rail_b",
        "confidence": conf,
        "reason": reason,
    }


def _try_batch_chunk(
    gateway: Any,
    transport_call: Callable[[dict[str, Any]], dict[str, Any]],
    chunk: Sequence[tuple[ChecklistItemSpec, dict[str, Any]]],
    *,
    used: int,
    min_confidence: float,
    order_seed: int,
    sleep_fn: Callable[[float], None],
) -> list[dict[str, Any]] | None:
    opts = dp07_options()
    questions = [
        {
            "question_id": f"DP-07:{subj['path']}:{item.item_id}",
            "item_id": item.item_id,
            "subject": subj,
            "options": deterministic_option_order(
                f"DP-07:{subj['path']}:{item.item_id}", opts, seed=order_seed
            ),
            "seed": order_seed,
        }
        for item, subj in chunk
    ]
    try:
        gateway.calls_used = used + 1
        raw = _call_with_429_retry(
            transport_call, {"dp_id": "DP-07", "questions": questions}, sleep_fn=sleep_fn
        )
        container = next((raw[k] for k in ("results", "verdicts", "responses", "answers") if k in raw), None)
        if isinstance(container, list) and len(container) == len(chunk):
            return [_row(item, *_parse_verdict_dict(entry, min_confidence=min_confidence)) for (item, _), entry in zip(chunk, container)]
        if isinstance(container, Mapping):
            rows: list[dict[str, Any]] = []
            for item, subj in chunk:
                qid = f"DP-07:{subj['path']}:{item.item_id}"
                entry = container.get(qid) or container.get(item.item_id) or {}
                rows.append(_row(item, *_parse_verdict_dict(entry, min_confidence=min_confidence)))
            return rows
        gateway.calls_used = used
        return None
    except CassetteMissError:
        raise
    except (KeyError, TypeError):
        gateway.calls_used = used
        return None
    except (OSError, TimeoutError, ValueError, RuntimeError, AafError) as exc:
        reason = _fallback_reason_of(exc)
        return [_row(item, "abstain", 0.0, reason) for item, _ in chunk]


def judge_items_via_gateway(
    gateway: Any,
    items_with_subjects: Sequence[tuple[ChecklistItemSpec, dict[str, Any]]],
    *,
    is_cassette: bool,
    min_confidence: float,
    order_seed: int = 0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Judge DP-07 items in bounded batches (<=20), respecting per-run call budget and 429 retry-once."""
    results: list[dict[str, Any]] = []
    max_calls = int(getattr(gateway, "max_calls_per_run", MAX_JEV_CALLS_PER_RUN))
    transport_call = getattr(gateway, "transport_call", None)
    opts = dp07_options()

    for start in range(0, len(items_with_subjects), MAX_JEV_QUESTIONS_PER_REQUEST):
        chunk = items_with_subjects[start : start + MAX_JEV_QUESTIONS_PER_REQUEST]
        used = int(getattr(gateway, "calls_used", 0))
        if used >= max_calls:
            results.extend(_row(item, "abstain", 0.0, "budget") for item, _ in chunk)
            continue

        if callable(transport_call) and not is_cassette and (len(chunk) > 1 or getattr(transport_call, "supports_batch", False)):
            batch_rows = _try_batch_chunk(
                gateway,
                transport_call,
                chunk,
                used=used,
                min_confidence=min_confidence,
                order_seed=order_seed,
                sleep_fn=sleep_fn,
            )
            if batch_rows is not None:
                results.extend(batch_rows)
                continue

        for item, subj in chunk:
            used = int(getattr(gateway, "calls_used", 0))
            if used >= max_calls:
                results.append(_row(item, "abstain", 0.0, "budget"))
                continue
            qid = f"DP-07:{subj['path']}:{item.item_id}"
            ordered = deterministic_option_order(qid, opts, seed=order_seed)
            try:
                if callable(transport_call):
                    gateway.calls_used = used + 1
                    payload = {
                        "dp_id": "DP-07",
                        "question_id": qid,
                        "subject": subj if is_cassette else canonical_json(subj),
                        "options": ordered,
                        "seed": order_seed,
                    }
                    raw_res = _call_with_429_retry(transport_call, payload, sleep_fn=sleep_fn)
                    results.append(_row(item, *_parse_verdict_dict(raw_res, min_confidence=min_confidence)))
                else:
                    jev = gateway.evaluate_decision(
                        "DP-07", subj, min_confidence=min_confidence, options=opts, question_id=qid, order_seed=order_seed
                    )
                    if getattr(jev, "verified", False) and getattr(jev, "rail", "") == "rail_a":
                        v = normalize_verdict_choice(str(getattr(jev, "choice", "abstain")))
                        results.append(_row(item, v, float(getattr(jev, "confidence", 0.0)), "" if v in ("met", "not_met") else "abstain"))
                    else:
                        reason = str(getattr(jev, "rail_fallback_reason", "") or "abstain")
                        results.append(
                            _row(item, "abstain", float(getattr(jev, "confidence", 0.0)), reason if reason in LADDER_FALLBACK_REASONS else "abstain")
                        )
            except CassetteMissError:
                raise
            except (OSError, TimeoutError, ValueError, RuntimeError, AafError) as exc:
                results.append(_row(item, "abstain", 0.0, _fallback_reason_of(exc)))
    return results


def __getattr__(name: str) -> Any:
    if name == "DP07_OPTIONS":
        return dp07_options()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
