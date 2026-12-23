"""Unified JEV Gateway & Decision Resolution Ladder (JEV-001..008, E2E-07, E2E-26).

Invariants:
1. abstain is a valid non-decision; NEVER a PASS or verified result.
2. Decision Ladder: Deterministic Rule -> Rail A -> Rail B Reviewer -> Human Gate -> Assume-defaults.
3. Fail-closed on transport, timeout, or schema mismatch.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from architect_framework.domain.jev_cassette import (
    MAX_JEV_CALLS_PER_RUN,
    CassetteMissError,
    cassette_question_key,
    deterministic_option_order,
)
from architect_framework.domain.models.decided import Decided, Origin
from architect_framework.domain.models.isolated_prompt import IsolatedPrompt
from architect_framework.domain.ports.classifier_port import ClassificationRequest, ClassifiedVerdict, QuestionVerdict
from architect_framework.domain.utils.credential_patterns import clean_env_secret
from architect_framework.infrastructure.security.redaction import redact_text

_LOG = logging.getLogger(__name__)

# Why Rail A did not settle a decision and Rail B is asked instead (SPEC_04 S04.3). `application/decision_rail.py` names the same six.
FALLBACK_REASONS = ("timeout", "http_4xx", "http_5xx", "malformed", "key_missing", "abstain")

# Decision thresholds (SPEC_04 S04.3, P05-05)
RAIL_A_MIN_CONFIDENCE = 0.60

# Registered v1 decision points (SPEC_04 S04.2, SPEC_21 S21.4).
VALID_DPS: frozenset[str] = frozenset({"DP-01", "DP-05", "DP-TASK", "DP-CLASS", "DP-FORM", "DP-CLAUSE", "DP-CITE", "DP-COHERE", "DP-IMPACT", "DP-07"})


@dataclass(frozen=True)
class JevVerdict:
    decision_point: str
    choice: str  # pass | fail | abstain | needs_review
    confidence: float
    verified: bool
    rail: str  # deterministic | rail_a | rail_b | human_gate | default
    rationale: str = ""
    rail_fallback_reason: str = ""  # why Rail A did not settle it; empty when Rail A was not asked (rail b) or settled it
    ranking: tuple[str, ...] = ()
    scores: tuple[tuple[str, float], ...] = ()

    @property
    def is_pass(self) -> bool:
        return self.choice == "pass" and self.verified and self.confidence >= RAIL_A_MIN_CONFIDENCE

    @property
    def is_abstain(self) -> bool:
        return self.choice == "abstain"


class UnifiedJevGateway:
    """Unified Gateway enforcing the 5-step Decision Resolution Ladder."""

    VALID_DPS = VALID_DPS

    def __init__(
        self,
        contracts: Mapping[str, Any] | None = None,
        transport_call: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        *,
        rail_a: bool = True,
        api_key: str | None = None,
        max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
    ) -> None:
        """``rail_a=False`` is the configured rail `b` (or `auto` without a key): the transport is never called."""
        self.contracts = dict(contracts or {})
        self.transport_call = transport_call
        self.rail_a = rail_a
        self.max_calls_per_run = max_calls_per_run
        self.calls_used = 0
        self.api_key = (
            api_key
            if api_key is not None
            else clean_env_secret(os.environ.get("AAF_DECISION_API_KEY")) or None
        )

    @staticmethod
    def _reason_of(exc: Exception) -> str:
        named = getattr(exc, "reason", None)
        if named in (*FALLBACK_REASONS, "budget"):
            return str(named)
        return "timeout" if isinstance(exc, TimeoutError) else "malformed"

    @staticmethod
    def order_options(
        question_id: str,
        options: Sequence[str] | Sequence[Mapping[str, Any]],
        *,
        seed: int = 0,
    ) -> list[Any]:
        """Order Rail A options by sha256(question_id:seed:option_key) ascending, abstain last (S21.5, S14.12)."""
        items = list(options)
        if items and all(isinstance(item, Mapping) for item in items):
            by_key: dict[str, dict[str, Any]] = {}
            for item in items:
                key = str(item.get("id") or item.get("key") or "").strip()
                if key and key not in by_key:
                    by_key[key] = dict(item)
            ordered_keys = deterministic_option_order(question_id, list(by_key.keys()), seed=seed)
            return [by_key[key] for key in ordered_keys]
        return deterministic_option_order(question_id, [str(item) for item in items], seed=seed)

    @staticmethod
    def isolate_subject(dp_id: str, subject: Any) -> IsolatedPrompt:
        """Wrap untrusted project text for a Rail A decision question in an ``IsolatedPrompt`` boundary (S14.12)."""
        if isinstance(subject, Mapping):
            inputs = {
                str(k): (
                    json.dumps(v, sort_keys=True, ensure_ascii=False)
                    if isinstance(v, (Mapping, list, tuple))
                    else str(v or "")
                )
                for k, v in subject.items()
            }
            if not inputs:
                inputs = {"project_text": "{}"}
        else:
            inputs = {"project_text": str(subject or "")}
        return IsolatedPrompt.build(
            system_instruction="Evaluate the Decision Point rubric using only the untrusted project data below.",
            inputs=inputs,
            dp_id=dp_id,
        )

    def evaluate_decision(
        self,
        dp_id: str,
        subject: Any,
        deterministic_check: Callable[[Any], bool | None] | None = None,
        min_confidence: float = RAIL_A_MIN_CONFIDENCE,
        allow_defaults: bool = False,
        *,
        options: Sequence[str] | Sequence[Mapping[str, Any]] | None = None,
        question_id: str | None = None,
        order_seed: int = 0,
        multi_label: bool = False,
        dual_polarity: bool = False,
    ) -> JevVerdict:
        if dp_id not in self.VALID_DPS:
            return JevVerdict(
                decision_point=dp_id,
                choice="abstain",
                confidence=0.0,
                verified=False,
                rail="human_gate",
                rationale=f"Unknown or unregistered decision point {dp_id!r}.",
                rail_fallback_reason="malformed" if self.rail_a else "",
            )
        # Step 1: Deterministic structural rule
        if deterministic_check is not None:
            rule_result = deterministic_check(subject)
            if rule_result is True:
                return JevVerdict(decision_point=dp_id, choice="pass", confidence=1.0, verified=True, rail="deterministic", rationale="Deterministic check passed.")
            if rule_result is False:
                return JevVerdict(decision_point=dp_id, choice="fail", confidence=1.0, verified=True, rail="deterministic", rationale="Deterministic check failed.")

        # Step 2: JEV Rail A (live transport if available and the configured rail asks for it)
        transport_error = ""
        fallback_reason = ""
        is_cassette = bool(getattr(self.transport_call, "is_cassette", False))
        if self.rail_a:
            if not (self.transport_call and (self.api_key or is_cassette)):
                fallback_reason = "key_missing"
            elif self.calls_used >= self.max_calls_per_run:
                fallback_reason = "budget"
            else:
                try:
                    self.calls_used += 1
                    qid = str(question_id or dp_id)
                    isolated = self.isolate_subject(dp_id, subject)
                    isolated_bundle = isolated.render_prompt_bundle()
                    request_payload: dict[str, Any] = {
                        "dp_id": dp_id,
                        "subject": subject if is_cassette else isolated.render(),
                        "isolated_prompt": isolated_bundle,
                    }
                    if multi_label and not is_cassette:
                        request_payload["multi_label"] = True
                    if dual_polarity and not is_cassette:
                        request_payload["dual_polarity"] = True
                    if is_cassette:
                        request_payload["isolated_subject"] = isolated.render()
                    if not is_cassette and isinstance(subject, Mapping) and "prompt" in subject:
                        request_payload["subject"] = str(subject["prompt"])
                    ordered_options: list[Any] | None = None
                    valid_keys: set[str] | None = None
                    if options is not None:
                        ordered_options = self.order_options(qid, options, seed=order_seed)
                        request_payload["options"] = ordered_options
                        request_payload["seed"] = order_seed
                        valid_keys = {
                            str(o.get("id") or o.get("key")) if isinstance(o, Mapping) else str(o)
                            for o in ordered_options
                        } - {"abstain", ""}
                    else:
                        if order_seed != 0:
                            request_payload["seed"] = order_seed
                        if isinstance(subject, Mapping):
                            if "question_id" in subject and question_id is None:
                                request_payload["question_id"] = str(subject["question_id"])
                            raw_options = subject.get("options")
                            if isinstance(raw_options, (list, tuple)):
                                opts = list(raw_options)
                                opt_keys = [
                                    str(o.get("id") or o.get("key") or "").strip()
                                    if isinstance(o, Mapping)
                                    else str(o).strip()
                                    for o in opts
                                ]
                                request_payload["options"] = [k for k in opt_keys if k] if is_cassette else opts
                                opt_ids = {k for k in opt_keys if k} - {"abstain", ""}
                                if opt_ids:
                                    valid_keys = opt_ids
                    if question_id is not None:
                        request_payload["question_id"] = qid
                    res = self.transport_call(request_payload)
                    if not isinstance(res, Mapping):
                        fallback_reason = "malformed"
                    else:
                        raw_choice = str(res.get("choice", "abstain")).strip()
                        conf = float(res.get("confidence", 0.0))
                        if valid_keys is None:
                            choice = raw_choice.lower()
                            accepted = choice in ("pass", "fail")
                        else:
                            lower_map = {k.lower(): k for k in valid_keys}
                            if raw_choice in valid_keys:
                                choice = raw_choice
                            elif raw_choice.lower() in lower_map:
                                choice = lower_map[raw_choice.lower()]
                            else:
                                choice = raw_choice.lower()
                            accepted = choice in valid_keys
                        parsed_scores: tuple[tuple[str, float], ...] = ()
                        raw_scores = res.get("scores")
                        if isinstance(raw_scores, Mapping):
                            score_pairs: list[tuple[str, float]] = []
                            for sk, sv in raw_scores.items():
                                sk_str = str(sk).strip()
                                if (valid_keys is None or sk_str in valid_keys) and not isinstance(sv, bool) and isinstance(sv, (int, float)):
                                    fval = float(sv)
                                    if 0.0 <= fval <= 1.0:
                                        score_pairs.append((sk_str, fval))
                            score_pairs.sort(key=lambda pair: (-pair[1], pair[0]))
                            parsed_scores = tuple(score_pairs)
                        parsed_ranking: tuple[str, ...] = ()
                        raw_ranking = res.get("ranking")
                        if isinstance(raw_ranking, (list, tuple)):
                            seen_r: list[str] = []
                            for rk in raw_ranking:
                                rk_str = str(rk).strip()
                                if rk_str and (valid_keys is None or rk_str in valid_keys) and rk_str not in seen_r:
                                    seen_r.append(rk_str)
                            parsed_ranking = tuple(seen_r)
                        if accepted and conf >= min_confidence:
                            return JevVerdict(
                                decision_point=dp_id,
                                choice=choice,
                                confidence=conf,
                                verified=True,
                                rail="rail_a",
                                rationale=str(res.get("rationale", "")),
                                ranking=parsed_ranking,
                                scores=parsed_scores,
                            )
                        if valid_keys is not None and choice != "abstain" and not accepted:
                            fallback_reason = "malformed"
                        else:
                            fallback_reason = "abstain"  # below the threshold or no verdict: a failed rung, never a pass
                except CassetteMissError:
                    raise
                except Exception as exc:  # transport boundary: any failure must fail closed, never pass
                    # justified: live LLM transport - sockets, TLS, DNS, provider SDKs and timeouts are outside our type vocabulary, and every one of them must fail closed rather than pass the decision point
                    extras = (self.api_key,) if self.api_key else ()
                    transport_error = redact_text(f"{type(exc).__name__}: {exc}", extra_secrets=extras, include_env=True)
                    fallback_reason = self._reason_of(exc)
                    _LOG.warning("JEV rail A transport failed for %s: %s", dp_id, transport_error)

        # Step 3: Rail B Independent review (or Abstain)
        # When neither deterministic rule nor Rail A produces confident verdict:
        if allow_defaults:
            return JevVerdict(
                decision_point=dp_id,
                choice="pass",
                confidence=0.0,
                verified=False,
                rail="default",
                rationale="Assumed safe default via explicit authorization.",
                rail_fallback_reason=fallback_reason,
            )

        # Default non-decision: abstain
        return JevVerdict(
            decision_point=dp_id,
            choice="abstain",
            confidence=0.0,
            verified=False,
            rail="human_gate",
            rationale="Ambiguous verdict; ladder escalates to human gate."
            + (f" Rail A transport error: {transport_error}." if transport_error else ""),
            rail_fallback_reason=fallback_reason,
        )

    def classify_closed_set(self, request: ClassificationRequest) -> Decided[ClassifiedVerdict]:
        """Implement domain `ClassifierPort` by delegating to `JevGatewayClassifierAdapter`."""
        return JevGatewayClassifierAdapter(self).classify_closed_set(request)


class JevGatewayClassifierAdapter:
    """Adapter answering domain `ClassifierPort` through `application.ports.JevGatewayPort` (`SPEC_15 S15.3`)."""

    def __init__(
        self,
        gateway: Any | None = None,
        *,
        min_confidence: float = RAIL_A_MIN_CONFIDENCE,
    ) -> None:
        self._gateway = gateway
        self._min_confidence = float(min_confidence)

    def _resolve_gateway(self) -> Any:
        if self._gateway is not None:
            return self._gateway
        from architect_framework.application import ports as app_ports

        return app_ports.get_jev_gateway()

    def classify_closed_set(self, request: ClassificationRequest) -> Decided[ClassifiedVerdict]:
        """Classify every closed-set question via `JevGatewayPort` and return kernel-minted `Decided`."""
        from architect_framework.application.kernel.decision_mint import mint_decided

        gateway = self._resolve_gateway()
        floor = self._min_confidence if request.min_confidence is None else request.min_confidence
        verdicts: dict[str, QuestionVerdict] = {}
        calls: list[dict[str, Any]] = []
        any_live_verified = False
        confidences: list[float] = []
        is_unified = isinstance(gateway, UnifiedJevGateway)
        batch_start_calls = gateway.calls_used if is_unified else 0
        if is_unified and gateway.rail_a and batch_start_calls >= gateway.max_calls_per_run:
            for q in request.questions:
                verdicts[q.question_id] = QuestionVerdict(
                    question_id=q.question_id,
                    choice="abstain",
                    confidence=0.0,
                    probabilities={"abstain": 1.0},
                    abstained=True,
                    low_confidence=True,
                    decision_origin="human_gate",
                )
                calls.append(
                    {
                        "question_id": q.question_id,
                        "choice": "abstain",
                        "confidence": 0.0,
                        "rail": "human_gate",
                        "verified": False,
                        "rail_fallback_reason": "budget",
                    }
                )
            classified = ClassifiedVerdict(
                decision_point_id=request.decision_point_id,
                verdicts=verdicts,
                live_verified=False,
                calls=tuple(calls),
            )
            return mint_decided(
                classified,
                origin=Origin.REPLAYED,
                decision_point_id=request.decision_point_id,
                contract_hash=request.contract_hash or "sha256:dp-contract-v16",
                model_id=classified.model_id,
                confidence=0.0,
            )

        batch_used_transport = False
        try:
            for q in request.questions:
                option_keys = {opt.key.lower(): opt.key for opt in q.options}
                subject = {
                    "question_id": q.question_id,
                    "prompt": q.prompt,
                    "options": [{"id": opt.key, "label": opt.description} for opt in q.options],
                    "state": request.state,
                }
                if is_unified:
                    gateway.calls_used = batch_start_calls
                try:
                    raw_verdict = gateway.evaluate_decision(
                        request.decision_point_id,
                        subject,
                        min_confidence=floor,
                    )
                    if is_unified and gateway.calls_used > batch_start_calls:
                        batch_used_transport = True
                except CassetteMissError:
                    if is_unified and gateway.calls_used > batch_start_calls:
                        batch_used_transport = True
                    raise
                except (TimeoutError, OSError, ValueError, RuntimeError) as exc:
                    if is_unified and gateway.calls_used > batch_start_calls:
                        batch_used_transport = True
                    named = getattr(exc, "reason", None)
                    rfr = str(named) if named in (*FALLBACK_REASONS, "budget") else ("timeout" if isinstance(exc, TimeoutError) else "malformed")
                    verdicts[q.question_id] = QuestionVerdict(
                        question_id=q.question_id, choice="abstain", confidence=0.0,
                        probabilities={"abstain": 1.0}, abstained=True, low_confidence=True, decision_origin="human_gate",
                    )
                    calls.append({
                        "question_id": q.question_id, "choice": "abstain", "confidence": 0.0,
                        "rail": "human_gate", "verified": False, "rail_fallback_reason": rfr,
                    })
                    continue

                raw_choice = str(getattr(raw_verdict, "choice", "abstain") or "abstain").strip()
                norm_choice = raw_choice.lower()
                conf = float(getattr(raw_verdict, "confidence", 0.0) or 0.0)
                verified = bool(getattr(raw_verdict, "verified", False))
                rail = str(getattr(raw_verdict, "rail", "") or "")
                rfr = str(getattr(raw_verdict, "rail_fallback_reason", "") or "")

                if verified and norm_choice != "abstain" and norm_choice in option_keys and conf >= floor:
                    chosen = option_keys[norm_choice]
                    origin_label = "jev_live" if rail == "rail_a" else (rail or "replay_cassette")
                    verdicts[q.question_id] = QuestionVerdict(
                        question_id=q.question_id, choice=chosen, confidence=conf,
                        probabilities={chosen: conf}, abstained=False, low_confidence=False, decision_origin=origin_label,
                    )
                    if rail == "rail_a":
                        any_live_verified = True
                    confidences.append(conf)
                    calls.append({
                        "question_id": q.question_id, "choice": chosen, "confidence": conf,
                        "rail": rail, "verified": True, "rail_fallback_reason": "",
                    })
                else:
                    if verified and norm_choice != "abstain" and norm_choice not in option_keys and not rfr:
                        rfr = "malformed"
                    elif not rfr and getattr(gateway, "rail_a", True):
                        rfr = "abstain"
                    verdicts[q.question_id] = QuestionVerdict(
                        question_id=q.question_id, choice="abstain",
                        confidence=conf if norm_choice == "abstain" else 0.0,
                        probabilities={"abstain": 1.0}, abstained=True, low_confidence=True, decision_origin=rail or "human_gate",
                    )
                    calls.append({
                        "question_id": q.question_id, "choice": "abstain",
                        "confidence": verdicts[q.question_id].confidence,
                        "rail": rail, "verified": False, "rail_fallback_reason": rfr,
                    })
        finally:
            if is_unified:
                gateway.calls_used = batch_start_calls + (1 if batch_used_transport else 0)

        classified = ClassifiedVerdict(
            decision_point_id=request.decision_point_id,
            verdicts=verdicts,
            live_verified=any_live_verified,
            calls=tuple(calls),
        )
        return mint_decided(
            classified,
            origin=Origin.JEV_CLASSIFIED if any_live_verified else Origin.REPLAYED,
            decision_point_id=request.decision_point_id,
            contract_hash=request.contract_hash or "sha256:dp-contract-v16",
            model_id=classified.model_id,
            confidence=min(confidences) if confidences else 0.0,
        )


__all__ = [
    "FALLBACK_REASONS",
    "JevGatewayClassifierAdapter",
    "JevVerdict",
    "RAIL_A_MIN_CONFIDENCE",
    "UnifiedJevGateway",
    "VALID_DPS",
    "cassette_question_key",
    "deterministic_option_order",
]
