"""Live transport for Rail A: the TypeSafe System One judge (JEV-001..008).

Why this module exists
----------------------
`UnifiedJevGateway.evaluate_decision` can only reach Rail A when it is given a
`transport_call`. Before this module, no shipped composition root passed one:
`interfaces/mcp/server.py` and the package bootstrap both called
`UnifiedJevGateway()` with no arguments, so `self.transport_call` was `None`,
the `if self.transport_call and self.api_key:` branch never ran, and every
decision point fell through to `abstain`/`human_gate`. A configured `AAF_DECISION_API_KEY`
changed nothing. This module supplies the missing callable.

Wire format
-----------
The endpoint is not an OpenAI-style chat completion. It takes a `state` string
and named `questions`, and answers each question by name:

    POST https://api.typesafe.ai/v1/systemone
    {"model": "jev-latest",
     "state": "<the material being judged>",
     "questions": {"verdict": {"type": "noul",
                               "instructions": "<the rubric>"}}}

    -> {"model": "jev-1.14.0",
        "answers": {"verdict": {"type": "noul", "noul": 0.71}}}

`noul` is a score in [0, 1]: how much the statement holds. The gateway compares
it to its own `min_confidence` (0.60) and only then reports `pass`.

Failure policy
--------------
Every failure path raises. `UnifiedJevGateway` catches the exception, logs it and
records `abstain` with the transport error in the rationale. That is the intended
fail-closed behaviour: a judge we could not reach must never be reported as a
verdict, and `abstain` escalates to the human gate rather than silently passing.

No network happens when `AAF_DECISION_API_KEY` is unset: `UnifiedJevGateway` checks the key
itself and skips Rail A. `transport_from_env()` returns `None` in that case so the
gateway is constructed exactly as before.
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import math
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Mapping
from urllib.parse import SplitResult, urlsplit

from architect_framework.domain.jev_cassette import MAX_RETRY_AFTER_S
from architect_framework.domain.utils.credential_patterns import clean_env_secret
from architect_framework.infrastructure.security.redaction import redact_text

if TYPE_CHECKING:
    from architect_framework.infrastructure.llm.decision_transport import JevDecisionTransport

__all__ = [
    "JevEgressError",
    "JevTransportError",
    "TypesafeTransport",
    "open_egress_request",
    "parse_egress_url",
    "read_egress_response",
    "read_response_with_429_retry",
    "retry_after_seconds",
    "transport_for_key",
    "transport_from_env",
    "validate_egress_endpoint",
    "DEFAULT_ENDPOINT",
    "DEFAULT_MODEL",
    "DP_INSTRUCTIONS",
]


class JevEgressError(ValueError):
    """Untrusted or disallowed Rail A egress destination (SPEC_12 S12.1 #11).

    Inherits ``ValueError`` so configuration composition roots handle unusable endpoints
    fail-closed (falling back to Rail B) while callers can inspect ``.code`` and type.
    """

    def __init__(self, code: str, message: str, *, reason: str = "http_4xx") -> None:
        super().__init__(message)
        self.code = code
        self.reason = reason



class JevTransportError(RuntimeError):
    """A failed judge call. ``reason`` is the rail fallback reason the gateway records: timeout, http_4xx, http_5xx or malformed.

    The message keeps its ``ERR-JEV-...`` prefix; an unreachable host is reported as a timeout (no answer came).
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


DEFAULT_ENDPOINT = "https://api.typesafe.ai/v1/systemone"
DEFAULT_MODEL = "jev-latest"

# One assertion per decision point. `noul` answers "how strongly does the assertion hold for
# `state`?", so the assertion has to be phrased as a claim about the material, not as a request
# for a rating. Measured: the same content scored 0.16 for "the page is complete" and 0.62 for
# "the content is substantive", and a TODO stub scored 0.97 for "the content is empty". The
# phrasing is the measurement, so each decision point gets the claim its rail actually asks.
DP_INSTRUCTIONS: dict[str, str] = {
    "DP-01": (
        "The proposed project archetype is clearly supported by the observed evidence kinds and snippet "
        "and beats the runner-up with a positive margin."
    ),
    "DP-05": (
        "The proposed document tree covers every obligation its sources impose: no mandatory "
        "concern is left without a page, no page is owned by a skill that cannot write it, and "
        "the page paths are consistent with the module layout the sources describe."
    ),
    "DP-TASK": (
        "The candidate task skill is warranted by observed project evidence and compatible with "
        "the active domain leaves without conflicting anti-triggers."
    ),
    "DP-CLASS": (
        "The proposed page class from the page-classes catalog best matches the slot path, leaf "
        "role, and slot checklist."
    ),
    "DP-FORM": (
        "The proposed candidate_form is named (non-empty, not unknown) and fits the page_class "
        "and evidence listed in state."
    ),
    "DP-CLAUSE": (
        "The prose clause fits the declared architectural category (functional, quality, decision, "
        "invariant, integration_event, or data) based strictly on the quoted text."
    ),
    "DP-CITE": (
        "The cited source quote directly entails and supports the stated architectural claim "
        "without contradiction or unrelated substitution."
    ),
    "DP-COHERE": (
        "Both specification pages make mutually consistent, source-grounded statements about the "
        "shared ledger identifier or entity name without semantic drift."
    ),
    "DP-IMPACT": (
        "The changed source unit causes the classified architectural impact (breaking, local, or "
        "none) on the citing specification page."
    ),
    "DP-07": (
        "The content is substantive: it states real architectural content for its stated "
        "sections and satisfies the checklist item rather than being a stub or placeholder."
    ),
}

_DEFAULT_INSTRUCTION = (
    "The content is substantive: it states real content for its stated sections rather than "
    "being a stub, a placeholder or an unfinished draft."
)

# The judge reads the subject; it does not need the whole page. Keeping the state bounded
# holds the request inside the provider's input budget and keeps one huge page from
# turning a per-page rubric into a truncation, which would be a silently wrong verdict.
MAX_STATE_CHARS = 120_000
_LOOPBACK = {"127.0.0.1", "::1", "localhost"}
_ALLOWED_JEV_PARTS = urlsplit(DEFAULT_ENDPOINT)
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_STDLIB_URLOPEN = urllib.request.urlopen


def _is_loopback_host(host: str) -> bool:
    if not host:
        return False
    if host in _LOOPBACK:
        return True
    if ":" in host:
        try:
            return ipaddress.IPv6Address(host).is_loopback
        except ValueError:
            raise JevEgressError(
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT: malformed IPv6 host",
            ) from None
    octets = host.split(".")
    if len(octets) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 and p == str(int(p)) for p in octets):
        return int(octets[0]) == 127
    return False


def parse_egress_url(url: str, *, label: str = "endpoint") -> SplitResult:
    """Validate egress URL syntax, host, port, and absence of control chars or userinfo."""
    if (
        not isinstance(url, str)
        or not url
        or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url)
        or "\\" in url
    ):
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
            f"ERR-JEV-TRANSPORT-BAD-ENDPOINT: invalid {label}",
        )
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
            f"ERR-JEV-TRANSPORT-BAD-ENDPOINT: malformed {label}",
        ) from None
    if not parts.netloc or not parts.hostname:
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
            f"ERR-JEV-TRANSPORT-BAD-ENDPOINT: {label} has no host",
        )
    if parts.username is not None or parts.password is not None:
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT: userinfo is forbidden in egress URL",
        )
    return parts


def validate_egress_endpoint(endpoint: str, *, allow_loopback: bool = True) -> str:
    """Enforce SPEC_12 S12.1 #11: allow only ``DEFAULT_ENDPOINT`` (or loopback test seams)."""
    parts = parse_egress_url(endpoint, label="endpoint")
    host = (parts.hostname or "").strip().lower()
    loopback = _is_loopback_host(host)
    if parts.scheme not in ("http", "https") or (parts.scheme != "https" and not loopback):
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-INSECURE",
            "ERR-JEV-TRANSPORT-INSECURE: endpoint is not https and not loopback",
        )
    if parts.query or parts.fragment or "?" in endpoint or "#" in endpoint:
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT: query/fragment is forbidden in egress endpoint",
        )
    port = parts.port
    if loopback:
        if not allow_loopback:
            raise JevEgressError(
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
                "ERR-JEV-TRANSPORT-BAD-ENDPOINT: loopback endpoint is disabled",
            )
        return endpoint
    if (
        host != (_ALLOWED_JEV_PARTS.hostname or "")
        or port not in (None, 443)
        or parts.path != _ALLOWED_JEV_PARTS.path
    ):
        raise JevEgressError(
            "ERR-JEV-TRANSPORT-BAD-ENDPOINT",
            f"ERR-JEV-TRANSPORT-BAD-ENDPOINT: endpoint is not allowed (expected {DEFAULT_ENDPOINT!r})",
        )
    return endpoint


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects on Rail A egress connections (SPEC_12 S12.1 #11)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        if fp is not None:
            with contextlib.suppress(OSError):
                fp.close()
        raise JevTransportError(
            "http_4xx",
            f"ERR-JEV-TRANSPORT-BAD-ENDPOINT: egress redirect ({code}) to {newurl!r} refused",
        )


# _NoRedirectHandler.redirect_request fails closed on 301/302/303/307/308 before a second socket opens.
_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def open_egress_request(request: urllib.request.Request, *, timeout: float) -> Any:
    """Open an HTTP(S) egress request without following redirects (SPEC_12 S12.1 #11)."""
    # Preserve test monkey-patches on urllib.request.urlopen while using no-redirect opener in live calls.
    if urllib.request.urlopen is not _STDLIB_URLOPEN:
        return urllib.request.urlopen(request, timeout=timeout)
    return _NO_REDIRECT_OPENER.open(request, timeout=timeout)


def read_egress_response(request: urllib.request.Request, *, timeout: float) -> bytes:
    """Open an egress request, refuse 3xx status codes even on patched urlopen, and read body bytes."""
    with open_egress_request(request, timeout=timeout) as response:
        status = getattr(response, "status", None)
        if status in _REDIRECT_STATUSES:
            raise JevTransportError(
                "http_4xx",
                f"ERR-JEV-TRANSPORT-BAD-ENDPOINT: egress redirect ({status}) refused",
            )
        return response.read()


def retry_after_seconds(exc: BaseException, *, max_delay_s: float = MAX_RETRY_AFTER_S) -> float:
    """Parse HTTP 429 ``Retry-After`` seconds cleanly, bounded by ``max_delay_s`` (SPEC_21 S21.4)."""
    raw: Any = getattr(exc, "retry_after", None)
    if raw is None:
        headers = getattr(exc, "headers", None)
        getter = getattr(headers, "get", None)
        if callable(getter):
            raw = getter("Retry-After")
            if raw is None:
                raw = getter("retry-after")
        if raw is None and callable(getattr(headers, "items", None)):
            for key, val in headers.items():
                if str(key).lower() == "retry-after" and val is not None:
                    raw = val
                    break
    if raw is None or isinstance(raw, bool):
        return min(1.0, max(0.0, float(max_delay_s)))
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return min(1.0, max(0.0, float(max_delay_s)))
    if not math.isfinite(val):
        return min(1.0, max(0.0, float(max_delay_s)))
    return min(max(0.0, val), max(0.0, float(max_delay_s)))


def read_response_with_429_retry(
    request_fn: Callable[[], urllib.request.Request],
    *,
    timeout: float,
    sleep_fn: Callable[[float], None] = time.sleep,
    max_delay_s: float = MAX_RETRY_AFTER_S,
) -> bytes:
    """Read an egress HTTP response, honoring ``Retry-After`` once on HTTP 429 before failing closed."""
    try:
        return read_egress_response(request_fn(), timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code != 429:
            raise
        if getattr(exc, "fp", None) is not None:
            with contextlib.suppress(OSError):
                exc.close()
        sleep_fn(retry_after_seconds(exc, max_delay_s=max_delay_s))
        return read_egress_response(request_fn(), timeout=timeout)


class TypesafeTransport:
    """Callable that asks the System One judge one yes/no-with-confidence question."""

    def __init__(
        self,
        api_key: str,
        *,
        endpoint: str = DEFAULT_ENDPOINT,
        model: str = DEFAULT_MODEL,
        timeout: float | None = None,
        instructions: str | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if timeout is None:
            from architect_framework.application.decision_rail import DEFAULT_DECISION_TIMEOUT_S  # noqa: PLC0415

            timeout = DEFAULT_DECISION_TIMEOUT_S
        if not api_key:
            raise ValueError("ERR-JEV-TRANSPORT-NO-KEY: a transport needs an API key")
        self.api_key = api_key
        self.endpoint = endpoint
        self.model = model
        self.timeout = timeout
        self.instructions = instructions
        self.sleep_fn = sleep_fn
        self._check_endpoint(endpoint)

    @staticmethod
    def _check_endpoint(endpoint: str) -> None:
        """Refuse any endpoint other than ``DEFAULT_ENDPOINT`` (or loopback test seams)."""
        validate_egress_endpoint(endpoint)

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """One judge call. Returns `{choice, confidence, rationale}` or raises."""
        self._check_endpoint(self.endpoint)
        try:
            from architect_framework.application.runtime_defaults import setting  # noqa: PLC0415

            state_cap = max(MAX_STATE_CHARS, int(setting("decision_payload_max_chars")))
        except RuntimeError:
            state_cap = MAX_STATE_CHARS
        subject = payload.get("subject", "")
        state = str(subject)[:state_cap]
        dp_id = str(payload.get("dp_id", "DP"))

        # An explicit instruction wins; otherwise each decision point gets the claim it asks.
        instruction = self.instructions or DP_INSTRUCTIONS.get(dp_id, _DEFAULT_INSTRUCTION)

        raw_options = payload.get("options")
        non_abstain_opts: list[str] = []
        opt_labels: dict[str, str] = {}
        if isinstance(raw_options, (list, tuple)):
            for item in raw_options:
                if isinstance(item, Mapping):
                    opt = str(item.get("id") or item.get("key") or "").strip()
                    label = str(item.get("label") or "").strip()
                else:
                    opt = str(item).strip()
                    label = ""
                if opt and opt != "abstain" and opt not in non_abstain_opts:
                    non_abstain_opts.append(opt)
                    if label and label != opt:
                        opt_labels[opt] = label
        multi_label = bool(payload.get("multi_label", False))
        is_multi_choice = (
            len(non_abstain_opts) > 1 or (multi_label and len(non_abstain_opts) == 1)
        ) and set(non_abstain_opts) != {"pass", "fail"}
        dual_polarity = is_multi_choice and bool(payload.get("dual_polarity", False))

        if is_multi_choice:
            opts_list = ", ".join(non_abstain_opts)
            questions: dict[str, dict[str, str]] = {}
            for idx, opt in enumerate(non_abstain_opts):
                label_suffix = f" ({opt_labels[opt]})" if opt in opt_labels else ""
                if dual_polarity and dp_id == "DP-01":
                    questions[f"need_{idx}"] = {
                        "type": "noul",
                        "instructions": (
                            f"The project specification or evidence in state establishes a real architectural need "
                            f"for the domain discipline '{opt}'{label_suffix} to govern requirements, seams, quality "
                            "attributes, delivery, or documentation in state (matching by underlying architectural "
                            "responsibility even when state stays tool-neutral)."
                        ),
                    }
                    questions[f"excl_{idx}"] = {
                        "type": "noul",
                        "instructions": (
                            f"Domain discipline '{opt}'{label_suffix} should be EXCLUDED because state has NO "
                            "requirement for its domain area, contradicts it via non-goals, lacks a brownfield "
                            "codebase it requires, or because it targets an unrequested client/UI channel, concrete "
                            "container/IaC orchestration platform, or niche specialty absent from state."
                        ),
                    }
                    continue
                if dual_polarity:
                    questions[f"need_{idx}"] = {
                        "type": "noul",
                        "instructions": (
                            f"The project specification or evidence in state establishes a real need for the "
                            f"architectural capability, analysis, view, security/testing/ops practice, or governance "
                            f"deliverable covered by task '{opt}'{label_suffix}, matching by underlying requirement "
                            "even when state is tool-neutral or uses different terminology/acronyms."
                        ),
                    }
                    questions[f"excl_{idx}"] = {
                        "type": "noul",
                        "instructions": (
                            f"Task '{opt}'{label_suffix} should be EXCLUDED because state has NO requirement for its "
                            "underlying capability, contradicts it via non-goals, lacks a brownfield codebase it "
                            "requires, or prescribes an unrequested deployment/IaC packaging format, client-UI "
                            "channel, or alternative architectural style not favored by state (do NOT exclude a "
                            "task merely because its description cites a reference standard or tool for a "
                            "capability that state actually requires)."
                        ),
                    }
                    continue
                if multi_label:
                    q_inst = (
                        f"For decision point {dp_id}, '{opt}'{label_suffix} is clearly required as a core "
                        "architectural concern by the project evidence in state."
                    )
                else:
                    q_inst = (
                        f"For decision point {dp_id}, '{opt}'{label_suffix} is the most accurate choice among "
                        f"[{opts_list}] based strictly on the evidence in state."
                    )
                questions[f"opt_{idx}"] = {"type": "noul", "instructions": q_inst}
        else:
            questions = {"verdict": {"type": "noul", "instructions": instruction}}

        body = json.dumps(
            {
                "model": self.model,
                "state": state,
                "questions": questions,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        def make_request() -> urllib.request.Request:
            return urllib.request.Request(
                self.endpoint,
                data=body,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "architect-agent-framework/jev-transport",
                },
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
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:400]
            except OSError:
                detail = "<unreadable body>"
            reason = "http_5xx" if exc.code >= 500 else "http_4xx"
            safe_detail = redact_text(detail, extra_secrets=(self.api_key,), include_env=True)
            raise JevTransportError(reason, f"ERR-JEV-HTTP-{exc.code}: {safe_detail}") from exc
        except urllib.error.URLError as exc:
            safe_reason = redact_text(str(exc.reason), extra_secrets=(self.api_key,), include_env=True)
            raise JevTransportError("timeout", f"ERR-JEV-UNREACHABLE: {safe_reason}") from exc
        except (TimeoutError, OSError) as exc:
            safe_exc = redact_text(f"{type(exc).__name__}: {exc}", extra_secrets=(self.api_key,), include_env=True)
            raise JevTransportError("timeout", f"ERR-JEV-TRANSPORT: {safe_exc}") from exc

        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise JevTransportError("malformed", f"ERR-JEV-BAD-JSON: {type(exc).__name__}") from exc

        if not isinstance(data, dict):
            raise JevTransportError("malformed", f"ERR-JEV-NO-ANSWERS: the answer is a {type(data).__name__}, not an object")
        answers = data.get("answers")
        if not isinstance(answers, dict):
            raise JevTransportError("malformed", f"ERR-JEV-NO-ANSWERS: keys={sorted(data)[:8]}")

        from architect_framework.application.runtime_defaults import setting

        threshold = float(setting("binary_pass_threshold"))

        if is_multi_choice:
            scored: list[tuple[float, str]] = []
            for idx, opt in enumerate(non_abstain_opts):
                if dual_polarity:
                    need_ans = answers.get(f"need_{idx}")
                    excl_ans = answers.get(f"excl_{idx}")
                    if not isinstance(need_ans, dict) or not isinstance(need_ans.get("noul"), (int, float)):
                        raise JevTransportError("malformed", f"ERR-JEV-NO-VERDICT: missing noul for need_{idx} ({opt!r})")
                    if not isinstance(excl_ans, dict) or not isinstance(excl_ans.get("noul"), (int, float)):
                        raise JevTransportError("malformed", f"ERR-JEV-NO-VERDICT: missing noul for excl_{idx} ({opt!r})")
                    need_val = float(need_ans["noul"])
                    excl_val = float(excl_ans["noul"])
                    if not (0.0 <= need_val <= 1.0 and 0.0 <= excl_val <= 1.0):
                        raise JevTransportError("malformed", f"ERR-JEV-SCORE-RANGE: need={need_val} excl={excl_val}")
                    val = need_val if need_val >= excl_val else min(need_val, 1.0 - excl_val)
                    scored.append((val, opt))
                    continue
                ans = answers.get(f"opt_{idx}")
                if not isinstance(ans, dict) or not isinstance(ans.get("noul"), (int, float)):
                    raise JevTransportError("malformed", f"ERR-JEV-NO-VERDICT: missing noul for opt_{idx} ({opt!r})")
                val = float(ans["noul"])
                if not 0.0 <= val <= 1.0:
                    raise JevTransportError("malformed", f"ERR-JEV-SCORE-RANGE: {val}")
                scored.append((val, opt))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            best_score, best_opt = scored[0]
            runner_up_score = scored[1][0] if len(scored) > 1 else 0.0
            scores_map = {opt: round(val, 4) for val, opt in scored}
            ranking_list = [opt for val, opt in scored if val >= threshold]
            if best_score >= threshold and (multi_label or best_score > runner_up_score):
                return {
                    "choice": best_opt,
                    "confidence": best_score,
                    "rationale": f"{dp_id}: choice={best_opt} noul={best_score:.4f} runner_up={runner_up_score:.4f} model={data.get('model', self.model)}",
                    "ranking": ranking_list,
                    "scores": scores_map,
                }
            return {
                "choice": "abstain",
                "confidence": best_score,
                "rationale": f"{dp_id}: abstain best={best_opt}({best_score:.4f}) runner_up={runner_up_score:.4f} model={data.get('model', self.model)}",
                "ranking": ranking_list,
                "scores": scores_map,
            }

        verdict = answers.get("verdict")
        if not isinstance(verdict, dict):
            raise JevTransportError("malformed", f"ERR-JEV-NO-VERDICT: answers={sorted(answers)[:8]}")

        score = verdict.get("noul")
        if not isinstance(score, (int, float)):
            safe_verdict = redact_text(repr(verdict)[:400], extra_secrets=(self.api_key,), include_env=True)
            raise JevTransportError("malformed", f"ERR-JEV-BAD-SCORE: verdict={safe_verdict}")
        score = float(score)
        if not 0.0 <= score <= 1.0:
            raise JevTransportError("malformed", f"ERR-JEV-SCORE-RANGE: {score}")

        # Binary classification and decision confidence are independent policies.
        # Reporting the score and letting the gateway decide keeps one threshold in one place;
        # this split only maps a continuous score onto the gateway's discrete vocabulary.
        passed = score >= threshold
        return {
            "choice": "pass" if passed else "fail",
            "confidence": score,
            "rationale": f"{dp_id}: noul={score:.4f} model={data.get('model', self.model)}",
        }


def transport_for_key(key: str, environ: Mapping[str, str] | None = None) -> TypesafeTransport:
    """The JEV transport for an explicit key; the endpoint, model and timeout still come from the environment overrides."""
    from architect_framework.application.decision_rail import resolve_decision_timeout  # noqa: PLC0415

    env = os.environ if environ is None else environ
    endpoint = str(env.get("AAF_JEV_ENDPOINT", "")).strip() or DEFAULT_ENDPOINT
    model = str(env.get("AAF_JEV_MODEL", "")).strip() or DEFAULT_MODEL
    timeout, _ = resolve_decision_timeout("jev", env)
    return TypesafeTransport(key, endpoint=endpoint, model=model, timeout=timeout)


def transport_from_env() -> JevDecisionTransport | None:
    """Build the sanitized JEV transport from the environment, or `None` when no key is configured.

    Returning `None` (rather than raising) keeps an unconfigured install working exactly
    as it did: the gateway skips Rail A, abstains, and escalates to the human gate.
    """
    key = clean_env_secret(os.environ.get("AAF_DECISION_API_KEY"))
    if not key:
        return None
    from architect_framework.infrastructure.llm.decision_transport import JevDecisionTransport

    return JevDecisionTransport(transport_for_key(key))
