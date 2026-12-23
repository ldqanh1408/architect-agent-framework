"""Shared S21.4 Rail A batch, cassette, budget, HTTP 429 retry, and S12.1 #20 redaction helper."""

from __future__ import annotations

import inspect
import logging
import math
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.decision_rail import FALLBACK_REASONS, resolve_rail_setting
from architect_framework.domain.jev_cassette import MAX_JEV_CALLS_PER_RUN, MAX_JEV_QUESTIONS_PER_REQUEST, MAX_RETRY_AFTER_S
from architect_framework.domain.utils.credential_patterns import redact_credentials

_LOG = logging.getLogger(__name__)
_MISSING = object()
_SECRET_ENV_VARS: tuple[str, ...] = ("AAF_DECISION_API_KEY",)


def redact_jev_text(text: str, *, max_chars: int = 320, environ: Mapping[str, str] | None = None) -> str:
    """Redact credentials and bound outbound quote length within S12.1 #20."""
    cleaned = redact_credentials(str(text or "").replace("\r\n", "\n").replace("\r", "\n"), "[REDACTED]")
    env = environ if environ is not None else os.environ
    for key in _SECRET_ENV_VARS:
        secret = str(env.get(key) or "")
        if len(secret) >= 4 and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = cleaned.strip()
    if max_chars > 3 and len(cleaned) > max_chars:
        return cleaned[: max_chars - 3].rstrip() + "..."
    return cleaned[:max_chars]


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
                for key, val in items_fn():
                    if str(key).lower() == "retry-after" and val is not None:
                        raw = val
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


def _error_reason(exc: BaseException) -> str:
    named = getattr(exc, "reason", None)
    if named in FALLBACK_REASONS:
        return str(named)
    return "timeout" if isinstance(exc, TimeoutError) else "malformed"


def _is_cassette_error(exc: BaseException, is_cassette: bool) -> bool:
    msg = str(exc)
    return (
        is_cassette
        or type(exc).__name__ in ("CassetteMissError", "CassetteInvalidError")
        or getattr(exc, "code", None) in ("ERR-JEV-CASSETTE-MISS", "ERR-JEV-CASSETTE-INVALID")
        or "ERR-JEV-CASSETTE-MISS" in msg
        or "ERR-JEV-CASSETTE-INVALID" in msg
    )


def _escalate_item(qid: str, reason: str) -> dict[str, Any]:
    return {
        "id": qid,
        "choice": "abstain",
        "rail": "rail_b",
        "confidence": 0.0,
        "rationale": "",
        "needs_rail_b": True,
        "rail_fallback_reason": reason,
    }


def _parse_verdict(
    qid: str,
    ans: Any,
    *,
    valid_choices: set[str],
    min_confidence: float,
    normalize_choice: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    if not isinstance(ans, Mapping):
        return _escalate_item(qid, "malformed")
    raw_choice = str(ans.get("choice") or "").strip()
    choice = normalize_choice(raw_choice) if normalize_choice is not None else raw_choice
    conf_raw = ans.get("confidence", 0.0)
    if isinstance(conf_raw, bool) or not isinstance(conf_raw, (int, float)):
        return _escalate_item(qid, "malformed")
    conf = float(conf_raw)
    if not math.isfinite(conf) or not (0.0 <= conf <= 1.0):
        return _escalate_item(qid, "malformed")
    rationale = str(ans.get("rationale") or "")
    if choice in valid_choices and conf >= min_confidence:
        return {
            "id": qid,
            "choice": choice,
            "rail": "rail_a",
            "confidence": conf,
            "rationale": rationale,
            "needs_rail_b": False,
            "rail_fallback_reason": "",
        }
    if choice == "abstain" or (choice in valid_choices and conf < min_confidence):
        return _escalate_item(qid, "abstain")
    return _escalate_item(qid, "malformed")


def _resolve_caller(
    workspace_root: Path,
    jev_gateway: Any,
    batch_transport: Callable[[dict[str, Any]], Mapping[str, Mapping[str, Any]]] | None,
    environ: Mapping[str, str],
) -> tuple[str, Any, bool, str, str]:
    """Return ``(mode_kind, caller, is_cassette, configured_mode, no_rail_a_reason)``."""
    setting = resolve_rail_setting(workspace_root, environ)
    if setting.mode == "b":
        return "none", None, False, setting.mode, ""
    if batch_transport is not None:
        return "batch", batch_transport, bool(inspect.getattr_static(batch_transport, "is_cassette", False)), setting.mode, ""

    gateway = jev_gateway
    if gateway is None:
        try:
            gateway = app_ports.get_jev_gateway()
        except RuntimeError as exc:
            _LOG.warning("jev_gateway port unbound (%s); Rail A unavailable", exc)
            return "none", None, False, setting.mode, ("key_missing" if setting.mode == "a" else "")

    rail_a_raw = inspect.getattr_static(gateway, "rail_a", _MISSING)
    rail_a_enabled = bool(rail_a_raw) if rail_a_raw is not _MISSING else False
    eval_batch = inspect.getattr_static(gateway, "evaluate_batch", None)
    transport = inspect.getattr_static(gateway, "transport_call", None)
    eval_decision = inspect.getattr_static(gateway, "evaluate_decision", None)
    api_key_raw = inspect.getattr_static(gateway, "api_key", _MISSING)
    has_api_key_attr = api_key_raw is not _MISSING
    api_key_val = None if not has_api_key_attr else api_key_raw
    is_cassette = bool(
        (transport is not None and inspect.getattr_static(transport, "is_cassette", False))
        or inspect.getattr_static(gateway, "is_cassette", False)
    )
    missing_key = has_api_key_attr and not api_key_val and not is_cassette
    if setting.mode == "auto" and (not rail_a_enabled or missing_key):
        return "none", None, is_cassette, setting.mode, ""
    if setting.mode == "a" and ((rail_a_raw is not _MISSING and not rail_a_enabled) or missing_key):
        return "none", None, is_cassette, setting.mode, "key_missing"
    if callable(eval_batch):
        return "batch", gateway.evaluate_batch, is_cassette, setting.mode, ""
    if callable(transport) and (api_key_val or is_cassette):
        return "single_transport", gateway.transport_call, is_cassette, setting.mode, ""
    if callable(eval_decision) and (api_key_val or is_cassette):
        return "single_gateway", gateway.evaluate_decision, is_cassette, setting.mode, ""
    return "none", None, is_cassette, setting.mode, ("key_missing" if setting.mode == "a" else "")


def _call_with_429_retry(
    fn: Callable[[Any], Any],
    arg: Any,
    *,
    is_cassette: bool,
    sleep_fn: Callable[[float], None],
) -> tuple[Any, str | None]:
    try:
        return fn(arg), None
    except (TimeoutError, OSError, ValueError, RuntimeError) as exc:
        if _is_cassette_error(exc, is_cassette):
            raise
        if _is_http_429(exc):
            sleep_fn(_retry_after_seconds(exc))
            try:
                return fn(arg), None
            except (TimeoutError, OSError, ValueError, RuntimeError) as retry_exc:
                if _is_cassette_error(retry_exc, is_cassette):
                    raise
                return None, "http_4xx"
        return None, _error_reason(exc)


def run_dp_batch(
    workspace_root: Path,
    dp_id: str,
    questions: Sequence[Mapping[str, Any]],
    *,
    valid_choices: Sequence[str],
    all_options: Sequence[str],
    min_confidence: float,
    wave: str = "stage4",
    id_key: str = "question_id",
    jev_gateway: Any = None,
    batch_transport: Callable[[dict[str, Any]], Mapping[str, Mapping[str, Any]]] | None = None,
    max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
    max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
    calls_used: int = 0,
    sleep_fn: Callable[[float], None] = time.sleep,
    environ: Mapping[str, str] | None = None,
    normalize_choice: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Run closed-choice DP questions in S21.4 waves with budget, 429 retry, and fail-closed Rail B escalation."""
    for label, val, floor in (
        ("max_questions_per_request", max_questions_per_request, 1),
        ("max_calls_per_run", max_calls_per_run, 0),
        ("calls_used", calls_used, 0),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val < floor:
            raise ValueError(f"{label} must be an integer >= {floor}, got {val!r}")

    from architect_framework.application.stages.stage2_form_guards import deterministic_option_order  # noqa: PLC0415

    env = environ if environ is not None else os.environ
    ordered_options = deterministic_option_order(dp_id, all_options)
    valid_set = set(valid_choices)
    mode_kind, caller, is_cassette, configured_mode, no_rail_a_reason = _resolve_caller(
        Path(workspace_root).resolve(), jev_gateway, batch_transport, env
    )

    results: list[dict[str, Any]] = []
    jev_requests: list[dict[str, Any]] = []
    calls_made = 0
    rail_a_decided = 0
    rail_b_escalated = 0

    for start in range(0, len(questions), max_questions_per_request):
        chunk = [dict(q) for q in questions[start : start + max_questions_per_request]]
        chunk_ids = [str(q[id_key]) for q in chunk]
        if mode_kind == "none":
            for qid in chunk_ids:
                results.append(_escalate_item(qid, no_rail_a_reason))
                rail_b_escalated += 1
            continue

        if mode_kind == "batch":
            if calls_used + calls_made >= max_calls_per_run:
                for qid in chunk_ids:
                    results.append(_escalate_item(qid, "budget"))
                    rail_b_escalated += 1
                continue
            payload_qs = [{**q, "options": list(ordered_options)} for q in chunk]
            req_payload = {"dp_id": dp_id, "wave": wave, "options": list(ordered_options), "questions": payload_qs}
            calls_made += 1
            jev_requests.append({"dp_id": dp_id, "wave": wave, "question_count": len(chunk), "question_ids": chunk_ids})
            raw, err_reason = _call_with_429_retry(caller, req_payload, is_cassette=is_cassette, sleep_fn=sleep_fn)
            if err_reason is not None:
                for qid in chunk_ids:
                    results.append(_escalate_item(qid, err_reason))
                    rail_b_escalated += 1
                continue
            answers = raw.get("answers", raw) if isinstance(raw, Mapping) else {}
            for qid in chunk_ids:
                ans = answers.get(qid) if isinstance(answers, Mapping) else None
                parsed = _parse_verdict(
                    qid, ans, valid_choices=valid_set, min_confidence=min_confidence, normalize_choice=normalize_choice
                )
                results.append(parsed)
                if parsed["needs_rail_b"]:
                    rail_b_escalated += 1
                else:
                    rail_a_decided += 1
            continue

        for q, qid in zip(chunk, chunk_ids):
            if calls_used + calls_made >= max_calls_per_run:
                results.append(_escalate_item(qid, "budget"))
                rail_b_escalated += 1
                continue
            calls_made += 1
            jev_requests.append({"dp_id": dp_id, "wave": wave, "question_count": 1, "question_ids": [qid]})
            if mode_kind == "single_transport":
                req_one = {"dp_id": dp_id, "subject": q.get("subject", {}), "options": list(ordered_options)}
                raw, err_reason = _call_with_429_retry(caller, req_one, is_cassette=is_cassette, sleep_fn=sleep_fn)
            else:
                def _call_gw(sub: Any) -> Any:
                    return caller(dp_id, sub, min_confidence=min_confidence)

                verdict, err_reason = _call_with_429_retry(
                    _call_gw, q.get("subject", {}), is_cassette=is_cassette, sleep_fn=sleep_fn
                )
                raw = (
                    {
                        "choice": getattr(verdict, "choice", "abstain"),
                        "confidence": getattr(verdict, "confidence", 0.0),
                        "rationale": getattr(verdict, "rationale", ""),
                    }
                    if verdict is not None
                    else None
                )
            if err_reason is not None:
                results.append(_escalate_item(qid, err_reason))
                rail_b_escalated += 1
                continue
            parsed = _parse_verdict(
                qid, raw, valid_choices=valid_set, min_confidence=min_confidence, normalize_choice=normalize_choice
            )
            results.append(parsed)
            if parsed["needs_rail_b"]:
                rail_b_escalated += 1
            else:
                rail_a_decided += 1

    return {
        "dp_id": dp_id,
        "wave": wave,
        "options": ordered_options,
        "configured_mode": configured_mode,
        "results": results,
        "jev_requests": jev_requests,
        "jev_calls_made": calls_made,
        "rail_a_decided": rail_a_decided,
        "rail_b_escalated": rail_b_escalated,
    }


__all__ = [
    "MAX_JEV_CALLS_PER_RUN",
    "MAX_JEV_QUESTIONS_PER_REQUEST",
    "MAX_RETRY_AFTER_S",
    "redact_jev_text",
    "run_dp_batch",
]
