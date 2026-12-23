"""The transport behind Rail A: JEV, or an openai-compatible chat-completions endpoint the user named (SPEC_04 S04.3).

Both answer the same call: ``transport({"dp_id", "subject", "options"?}) -> {"choice", "confidence", "rationale"}`` or raise a
``JevTransportError`` whose ``reason`` the gateway records. The openai-compatible one sends the question, the option ids and the
evidence, nothing else: a payload longer than ``MAX_DECISION_PAYLOAD_CHARS`` is cut, anything shaped like a secret is redacted first and
the key itself is never part of the text. It asks for ``{choice, confidence, reason}``; a ``choice`` that is not one of the option ids is
``malformed``, and a confidence under 0.60 is left to the gateway, which counts it as abstaining.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

from architect_framework.domain.jev_cassette import (
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    MAX_RETRY_AFTER_S,
    RAIL_A_MAX_ABSTAIN,
    RAIL_A_MIN_ACCURACY,
    CassetteMissError,
    cassette_question_key,
    deterministic_option_order,
)
from architect_framework.domain.utils.aaf_dir import base_url_problem
from architect_framework.infrastructure.llm.jev_transport import (
    DP_INSTRUCTIONS,
    JevEgressError,
    JevTransportError,
    TypesafeTransport,
    parse_egress_url,
    read_response_with_429_retry,
    transport_for_key,
    validate_egress_endpoint,
)
from architect_framework.infrastructure.security.redaction import redact_text, scan_tokens

T = TypeVar("T")
MAX_DECISION_PAYLOAD_CHARS = 120_000
max_decision_payload_chars = MAX_DECISION_PAYLOAD_CHARS
rail_a_min_accuracy = RAIL_A_MIN_ACCURACY
rail_a_max_abstain = RAIL_A_MAX_ABSTAIN
max_jev_questions_per_request = MAX_JEV_QUESTIONS_PER_REQUEST
max_jev_calls_per_run = MAX_JEV_CALLS_PER_RUN
DEFAULT_OPTIONS = ({"id": "pass", "label": "the statement holds"}, {"id": "fail", "label": "the statement does not hold"})
_SYSTEM = (
    "You settle one closed-choice question about project documents. Reply with exactly one JSON object "
    '{"choice": <one of the option ids>, "confidence": <number from 0 to 1>, "reason": <one sentence>} and nothing else.'
)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_FORBIDDEN_FILE_KEYS: frozenset[str] = frozenset({
    "file_content",
    "raw_file",
    "full_file",
    "file_body",
    "raw_content",
    "source_code",
    "source_file_content",
    "file_bytes",
})
_EXTERNAL_PATH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_$.-]+(?:\\[^\s\"'`,;)}\]]*)*"),
    re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\s\"'`,;)}\]]+"),
    re.compile(r"(?<![A-Za-z0-9_])~[\\/][^\s\"'`,;)}\]]+"),
    re.compile(r"(?<![A-Za-z0-9_])(?:\.\.[\\/])+[^\s\"'`,;)}\]]*"),
    re.compile(
        r"(?<![A-Za-z0-9_:/.-])/(?:Users|home|etc|var|tmp|private|root|opt|mnt|proc|sys|dev|srv|usr|Library|Volumes|Windows|ProgramData)(?:/[^\s\"'`,;)}\]]*)+"
    ),
)


def _scrub_external_paths(text: str) -> str:
    """Replace filesystem paths outside the workspace with ``[path-redacted]`` (S12.1 #20)."""
    out = text
    for pattern in _EXTERNAL_PATH_PATTERNS:
        out = pattern.sub("[path-redacted]", out)
    return out


def _clean_text(text: str, key: str) -> str:
    """Scrub external paths and redact secrets from raw text before truncation or JSON serialization."""
    extras = (key,) if key else ()
    cleaned = redact_text(_scrub_external_paths(text), "[redacted]", extra_secrets=extras, include_env=True)
    return cleaned.replace(key, "[redacted]") if key else cleaned


def _check_no_raw_file_keys(value: Any) -> None:
    """Refuse explicit raw-file content keys anywhere inside decision payloads (S12.1 #20)."""
    if isinstance(value, Mapping):
        for raw_key, item in value.items():
            if isinstance(raw_key, str) and raw_key.strip().lower() in _FORBIDDEN_FILE_KEYS:
                raise JevTransportError(
                    "malformed",
                    f"ERR-JEV-RAW-FILE-CONTENT: raw file content key {raw_key!r} is forbidden in decision payloads",
                )
            _check_no_raw_file_keys(item)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for item in value:
            _check_no_raw_file_keys(item)


def _sanitize_value(value: Any, key: str) -> Any:
    """Recursively path-scrub and secret-redact nested strings before serialization (S12.1 #20)."""
    if isinstance(value, str):
        return _clean_text(value, key)
    if isinstance(value, Mapping):
        return {_clean_text(str(k), key): _sanitize_value(v, key) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [_sanitize_value(item, key) for item in value]
    return value


def _normalize_option_item(item: Any) -> dict[str, str] | None:
    if isinstance(item, Mapping):
        opt_id = str(item.get("id") or item.get("key") or "").strip()
        if not opt_id:
            return None
        return {"id": opt_id, "label": str(item.get("label", ""))}
    opt_id = str(item or "").strip()
    if not opt_id:
        return None
    return {"id": opt_id, "label": opt_id}


def build_decision_payload(
    payload: Mapping[str, Any],
    key: str,
    *,
    max_chars: int = MAX_DECISION_PAYLOAD_CHARS,
) -> tuple[str, list[str]]:
    """The user message and option ids: question, options, and evidence quotes only, bounded, path-scrubbed, redacted."""
    if not isinstance(payload, Mapping):
        raise JevTransportError("malformed", "ERR-JEV-BAD-PAYLOAD: decision payload must be a mapping")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError(f"max_chars must be a positive int, got {max_chars!r}")
    _check_no_raw_file_keys(payload)
    sanitized_subject = _sanitize_value(payload.get("subject", ""), key)
    if isinstance(sanitized_subject, str):
        evidence_text = sanitized_subject
    elif isinstance(sanitized_subject, Mapping):
        evidence_text = json.dumps(sanitized_subject, ensure_ascii=False, sort_keys=True)
    else:
        evidence_text = _clean_text(str(sanitized_subject), key)
    dp_id = _clean_text(str(payload.get("dp_id", "DP")), key)
    raw_options = payload.get("options") or DEFAULT_OPTIONS
    options = [norm for item in raw_options if (norm := _normalize_option_item(item)) is not None]
    body = {
        "question": _clean_text(DP_INSTRUCTIONS.get(dp_id, "The content is substantive."), key),
        "decision_point": dp_id,
        "options": [{"id": str(o["id"]), "label": _clean_text(str(o.get("label", "")), key)} for o in options],
        "evidence": evidence_text,
    }
    text = json.dumps(body, ensure_ascii=False)
    if len(text) > max_chars:
        empty_text = json.dumps({**body, "evidence": ""}, ensure_ascii=False)
        if len(empty_text) > max_chars:
            raise JevTransportError(
                "malformed",
                f"ERR-JEV-PAYLOAD-TOO-LARGE: decision payload metadata exceeds max_decision_payload_chars={max_chars}",
            )
        ev = body["evidence"]
        lo, hi, best = 0, len(ev) - 1, empty_text
        while lo <= hi:
            mid = (lo + hi) // 2
            cand_text = json.dumps({**body, "evidence": ev[:mid] + " [cut]"}, ensure_ascii=False)
            if len(cand_text) <= max_chars:
                best = cand_text
                lo = mid + 1
            else:
                hi = mid - 1
        text = best
    if scan_tokens(text, "decision_payload") or (key and key in text):
        raise JevTransportError(
            "malformed",
            "ERR-SECRET-IN-ARTIFACT: unredacted secret detected in outgoing decision payload",
        )
    return text, [str(o["id"]) for o in options]


class JevDecisionTransport:
    """S12.1 #20 wrapper around TypesafeTransport: enforces host, payload cap, path scrub, and redaction."""

    def __init__(
        self,
        inner: TypesafeTransport,
        *,
        max_payload_chars: int | None = None,
    ) -> None:
        if max_payload_chars is not None and (
            isinstance(max_payload_chars, bool) or not isinstance(max_payload_chars, int) or max_payload_chars < 1
        ):
            raise ValueError("max_payload_chars must be a positive int")
        validate_egress_endpoint(inner.endpoint)
        self.inner = inner
        self._explicit_max_payload_chars = max_payload_chars

    @property
    def max_payload_chars(self) -> int:
        if self._explicit_max_payload_chars is not None:
            return self._explicit_max_payload_chars
        try:
            from architect_framework.application.runtime_defaults import setting  # noqa: PLC0415

            return int(setting("decision_payload_max_chars"))
        except RuntimeError:
            return MAX_DECISION_PAYLOAD_CHARS

    @property
    def api_key(self) -> str:
        return self.inner.api_key

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def timeout(self) -> float:
        return self.inner.timeout

    @property
    def endpoint(self) -> str:
        return self.inner.endpoint

    @endpoint.setter
    def endpoint(self, value: str) -> None:
        self.inner.endpoint = value

    @property
    def sleep_fn(self) -> Callable[[float], None]:
        return self.inner.sleep_fn

    @sleep_fn.setter
    def sleep_fn(self, value: Callable[[float], None]) -> None:
        self.inner.sleep_fn = value

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        validate_egress_endpoint(self.inner.endpoint)
        user_text, option_ids = build_decision_payload(payload, self.inner.api_key, max_chars=self.max_payload_chars)
        parsed_body = json.loads(user_text)
        multi_label = bool(payload.get("multi_label"))
        dual_polarity = bool(payload.get("dual_polarity"))
        fwd: dict[str, Any] = {
            "dp_id": str(payload.get("dp_id", "DP")),
            "subject": user_text,
        }
        if payload.get("options"):
            sanitized_opts = parsed_body.get("options") if isinstance(parsed_body, Mapping) else None
            fwd["options"] = sanitized_opts if isinstance(sanitized_opts, list) and sanitized_opts else option_ids
        if multi_label:
            fwd["multi_label"] = True
        if dual_polarity:
            fwd["dual_polarity"] = True
        return self.inner(fwd)


class OpenAICompatibleTransport:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model_id: str,
        *,
        timeout: float | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_payload_chars: int = MAX_DECISION_PAYLOAD_CHARS,
    ) -> None:
        if timeout is None:
            from architect_framework.application.decision_rail import DEFAULT_DECISION_TIMEOUT_S  # noqa: PLC0415

            timeout = DEFAULT_DECISION_TIMEOUT_S
        if not api_key:
            raise ValueError("ERR-JEV-TRANSPORT-NO-KEY: a transport needs an API key")
        if isinstance(max_payload_chars, bool) or not isinstance(max_payload_chars, int) or max_payload_chars < 1:
            raise ValueError("max_payload_chars must be a positive int")
        self.validate_base_url(base_url)
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError("ERR-JEV-TRANSPORT-BAD-MODEL: a decision model ID is required")
        self.api_key, self.base_url, self.model_id, self.timeout = api_key, base_url, model_id, timeout
        self.sleep_fn = sleep_fn
        self.max_payload_chars = max_payload_chars
        self.endpoint = base_url.rstrip("/") + "/chat/completions"

    @staticmethod
    def validate_base_url(base_url: str) -> None:
        """Enforce S04.3 / S12.1 #11 egress constraints on configured openai-compatible base_url."""
        parts = parse_egress_url(base_url, label="base_url")
        if parts.query or parts.fragment or "?" in base_url or "#" in base_url:
            raise JevEgressError(
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT: query/fragment is forbidden in base_url",
            )
        problem = base_url_problem(base_url)
        if problem:
            raise JevEgressError("ERR-JEV-TRANSPORT-INSECURE", f"ERR-JEV-TRANSPORT-INSECURE: {problem}")

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        self.validate_base_url(self.base_url)
        if self.endpoint != self.base_url.rstrip("/") + "/chat/completions":
            raise JevEgressError(
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT: endpoint diverges from configured base_url",
            )
        user_text, option_ids = build_decision_payload(payload, self.api_key, max_chars=self.max_payload_chars)
        system_msg = (
            _SYSTEM
            + ' When multiple options clearly apply to the evidence, you may also include "ranking": [<ordered applicable option ids starting with choice>].'
            if payload.get("multi_label")
            else _SYSTEM
        )
        body = json.dumps(
            {"model": self.model_id, "temperature": 0, "messages": [{"role": "system", "content": system_msg}, {"role": "user", "content": user_text}]}
        ).encode("utf-8")

        def make_request() -> urllib.request.Request:
            return urllib.request.Request(
                self.endpoint,
                data=body,
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "architect-agent-framework/decision-transport"},
                method="POST",
            )

        try:
            raw = read_response_with_429_retry(
                make_request,
                timeout=self.timeout,
                sleep_fn=self.sleep_fn,
                max_delay_s=MAX_RETRY_AFTER_S,
            )
        except urllib.error.HTTPError as exc:
            raise JevTransportError("http_5xx" if exc.code >= 500 else "http_4xx", f"ERR-JEV-HTTP-{exc.code}: the decision model answered {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise JevTransportError("timeout", f"ERR-JEV-UNREACHABLE: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            raise JevTransportError("timeout", f"ERR-JEV-TRANSPORT: {type(exc).__name__}") from exc
        return self._answer(raw, option_ids)

    @staticmethod
    def _answer(raw: bytes, option_ids: Sequence[str]) -> dict[str, Any]:
        try:
            content = json.loads(raw.decode("utf-8"))["choices"][0]["message"]["content"]
            answer = json.loads(_FENCE.sub("", str(content).strip()))
        except (ValueError, KeyError, IndexError, TypeError, UnicodeDecodeError) as exc:
            raise JevTransportError("malformed", f"ERR-JEV-BAD-JSON: the decision model did not answer with the JSON object ({type(exc).__name__})") from exc
        if not isinstance(answer, dict):
            raise JevTransportError("malformed", "ERR-JEV-NO-VERDICT: the answer is not an object")
        choice, confidence = answer.get("choice"), answer.get("confidence")
        if choice not in option_ids:
            raise JevTransportError("malformed", f"ERR-JEV-NO-VERDICT: choice {str(choice)[:40]!r} is not one of the option ids")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.0 <= float(confidence) <= 1.0:
            raise JevTransportError("malformed", "ERR-JEV-BAD-SCORE: confidence is not a number from 0 to 1")
        out: dict[str, Any] = {"choice": str(choice), "confidence": float(confidence), "rationale": str(answer.get("reason", ""))[:300]}
        raw_ranking = answer.get("ranking")
        if isinstance(raw_ranking, list):
            valid_set = {str(o) for o in option_ids if str(o) != "abstain"}
            cleaned = [str(item).strip() for item in raw_ranking if str(item).strip() in valid_set]
            if str(choice) in valid_set:
                cleaned = [str(choice)] + [item for item in cleaned if item != str(choice)]
            deduped = list(dict.fromkeys(cleaned))
            if deduped:
                out["ranking"] = deduped
        return out


def chunk_jev_questions(
    questions: Sequence[T],
    *,
    max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
) -> list[list[T]]:
    """Split decision questions into batches bounded by ``max_questions_per_request`` (S21.4)."""
    if isinstance(max_questions_per_request, bool) or max_questions_per_request < 1:
        raise ValueError(f"max_questions_per_request must be >= 1, got {max_questions_per_request!r}")
    items = list(questions)
    return [items[idx : idx + max_questions_per_request] for idx in range(0, len(items), max_questions_per_request)]


class CassetteReplayTransport:
    """Offline recorded JEV replay transport keyed by question sha256; fails closed on miss (S21.5)."""

    is_cassette = True

    def __init__(self, entries: Mapping[str, Mapping[str, Any]] | Path | str) -> None:
        if isinstance(entries, (str, Path)):
            path = Path(entries)
            if not path.is_file():
                raise CassetteMissError(f"ERR-JEV-CASSETTE-MISS: cassette file missing: {path}")
            loaded: dict[str, dict[str, Any]] = {}
            for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw)
                except ValueError as exc:
                    raise ValueError(f"ERR-JEV-CASSETTE-INVALID: line {lineno} invalid JSON: {exc}") from exc
                if not isinstance(row, Mapping) or not str(row.get("key") or "").strip():
                    raise ValueError(f"ERR-JEV-CASSETTE-INVALID: line {lineno} missing 'key'")
                loaded[str(row["key"])] = dict(row)
            self._entries = loaded
        else:
            self._entries = {str(k): dict(v) for k, v in entries.items()}

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        dp_id = str(payload.get("dp_id") or "")
        subject = payload.get("subject") if isinstance(payload.get("subject"), Mapping) else {"raw": str(payload.get("subject", ""))}
        options = [str(o) for o in (payload.get("options") or ("pass", "fail", "abstain"))]
        seed = int(payload.get("seed", 0))
        key = cassette_question_key(dp_id, subject, options, seed=seed)
        if key not in self._entries:
            raise CassetteMissError(f"ERR-JEV-CASSETTE-MISS: no recorded JEV answer for {dp_id} seed={seed} key={key}")
        entry = self._entries[key]
        raw_conf = entry.get("confidence", 0.0)
        if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
            raise ValueError(f"ERR-JEV-CASSETTE-INVALID: bad confidence for {dp_id} key={key}")
        return {
            "choice": str(entry.get("choice", "abstain")).strip() or "abstain",
            "confidence": float(raw_conf),
            "rationale": str(entry.get("rationale", "cassette replay")),
            "option_order": deterministic_option_order(dp_id, options, seed=seed),
        }


class BudgetedDecisionTransport:
    """Transport wrapper enforcing per-request question limits and per-run JEV call caps (S21.4/S21.5)."""

    def __init__(
        self,
        inner: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
        max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
        calls_used: int = 0,
    ) -> None:
        if isinstance(max_questions_per_request, bool) or max_questions_per_request < 1:
            raise ValueError("max_questions_per_request must be >= 1")
        if isinstance(max_calls_per_run, bool) or max_calls_per_run < 0:
            raise ValueError("max_calls_per_run must be >= 0")
        self.inner = inner
        self.max_questions_per_request = max_questions_per_request
        self.max_calls_per_run = max_calls_per_run
        self.calls_used = calls_used
        self.is_cassette = bool(getattr(inner, "is_cassette", False))

    def __call__(self, payload: dict[str, Any]) -> dict[str, Any]:
        questions = payload.get("questions")
        if isinstance(questions, Sequence) and not isinstance(questions, (str, bytes)) and len(questions) > self.max_questions_per_request:
            raise JevTransportError(
                "malformed",
                f"ERR-JEV-BATCH-LIMIT: {len(questions)} questions exceeds max_jev_questions_per_request={self.max_questions_per_request}",
            )
        if self.calls_used >= self.max_calls_per_run:
            raise JevTransportError(
                "budget",
                f"ERR-JEV-BUDGET-EXHAUSTED: reached max_jev_calls_per_run={self.max_calls_per_run}",
            )
        self.calls_used += 1
        return self.inner(payload)


def build_decision_transport(
    kind: str,
    key: str,
    *,
    base_url: str = "",
    model_id: str = "",
    environ: Mapping[str, str] | None = None,
    cassette_path: Path | str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_calls_per_run: int | None = None,
) -> Callable[[dict[str, Any]], dict[str, Any]] | None:
    """The transport for the configured decision model, an offline cassette, or None without a key."""
    if cassette_path is not None:
        cassette: Callable[[dict[str, Any]], dict[str, Any]] = CassetteReplayTransport(cassette_path)
        return (
            BudgetedDecisionTransport(cassette, max_calls_per_run=max_calls_per_run)
            if max_calls_per_run is not None
            else cassette
        )
    if not key:
        return None
    if kind == "jev":
        transport = transport_for_key(key, environ)
        if sleep_fn is not time.sleep:
            transport.sleep_fn = sleep_fn
        wrapped: Callable[[dict[str, Any]], dict[str, Any]] = JevDecisionTransport(transport)
        return (
            BudgetedDecisionTransport(wrapped, max_calls_per_run=max_calls_per_run)
            if max_calls_per_run is not None
            else wrapped
        )
    if kind != "openai-compatible":
        raise ValueError(f"ERR-JEV-TRANSPORT-BAD-KIND: unsupported decision model kind {kind!r}")
    from architect_framework.application.decision_rail import resolve_decision_timeout  # noqa: PLC0415

    timeout, _ = resolve_decision_timeout(kind, os.environ if environ is None else environ)
    openai_transport = OpenAICompatibleTransport(key, base_url, model_id, timeout=timeout, sleep_fn=sleep_fn)
    return (
        BudgetedDecisionTransport(openai_transport, max_calls_per_run=max_calls_per_run)
        if max_calls_per_run is not None
        else openai_transport
    )


__all__ = [
    "BudgetedDecisionTransport",
    "CassetteReplayTransport",
    "JevDecisionTransport",
    "MAX_DECISION_PAYLOAD_CHARS",
    "MAX_JEV_CALLS_PER_RUN",
    "MAX_JEV_QUESTIONS_PER_REQUEST",
    "MAX_RETRY_AFTER_S",
    "OpenAICompatibleTransport",
    "RAIL_A_MAX_ABSTAIN",
    "RAIL_A_MIN_ACCURACY",
    "build_decision_payload",
    "build_decision_transport",
    "chunk_jev_questions",
    "max_decision_payload_chars",
    "max_jev_calls_per_run",
    "max_jev_questions_per_request",
    "rail_a_max_abstain",
    "rail_a_min_accuracy",
]
