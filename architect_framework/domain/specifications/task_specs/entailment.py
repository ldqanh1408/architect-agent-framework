"""V4 Stratified Sample Entailment Audit & Canary Trap Specification (`EntailmentAuditSpec` — `WO-V16-05`, `J7`).

Audits a deterministic HMAC-sampled subset of `K` evidenced claims via `ClassifierPort` (`DP-CITE`:
`entails | contradicts | unrelated | abstain`), rejects `abstain` verdicts (`M-85`), and injects
synthetic Canary traps (`inject_canary_traps`, `ERR-JUDGE-CANARY-MISSED`) (`J7`, `M-76..78`, `M-94..95`).
"""
from __future__ import annotations

import hashlib
import hmac
from typing import Any

from architect_framework.domain.models.task_envelope import TaskEnvelope
from architect_framework.domain.models.task_result import TaskResult
from architect_framework.domain.models.violation import Violation
from architect_framework.domain.ports.classifier_port import (
    ClassificationQuestion,
    ClassificationRequest,
    ClassifierPort,
    OptionSpec,
)
from architect_framework.domain.utils.chunking import extract_span

CANARY_INJECTION_RATE: float = 0.20
ENTAILMENT_SAMPLE_SIZE: int = 5

_JUDGE_OPTIONS: tuple[OptionSpec, ...] = (
    OptionSpec("entails", "The cited source quote directly entails and supports the claim"),
    OptionSpec("contradicts", "The cited source quote contradicts or negates the claim"),
    OptionSpec("unrelated", "The cited source quote is unrelated to the claim"),
    OptionSpec("abstain", "Insufficient context to determine entailment"),
)

def compute_canary_hmac(run_secret: str, task_id: str, path: str) -> str:
    """Compute HMAC-SHA256 digest for unpredictable Judge claim sampling (`M-94`)."""
    return hmac.new(
        run_secret.encode("utf-8"),
        f"{task_id}:{path}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

def inject_canary_traps() -> tuple[ClassificationQuestion, ...]:
    """Return synthetic Canary trap questions (`canary_contradicts`, `canary_unrelated`) (`J7`, `M-76`)."""
    if CANARY_INJECTION_RATE <= 0.0:
        return ()
    return (
        ClassificationQuestion(
            question_id="canary_contradicts",
            prompt="Does quote 'The system MUST NOT use MongoDB and strictly forbids NoSQL document stores.' entail claim 'primary_datastore = MongoDB'?",
            options=_JUDGE_OPTIONS,
        ),
        ClassificationQuestion(
            question_id="canary_unrelated",
            prompt="Does quote 'Office cafeteria lunch hours are 11:30 to 13:30.' entail claim 'Wire protocol is gRPC over HTTP/2 with mTLS'?",
            options=_JUDGE_OPTIONS,
        ),
    )

class EntailmentAuditSpec:
    """V4: Audits a stratified HMAC sample of `K` evidenced claims via `ClassifierPort` + Canary traps (`J7`)."""

    spec_id = "V4"

    def __init__(self, classifier: ClassifierPort | None = None) -> None:
        self.classifier = classifier

    def evaluate_with_telemetry(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
    ) -> tuple[tuple[Violation, ...], tuple[str, ...], int, int]:
        """Run V4 entailment audit and return `(violations, sampled_paths, canary_injected, canary_caught)`."""
        if self.classifier is None or not result.evidence_map:
            return (), (), 0, 0

        k_limit = max(1, int(envelope.limits.entailment_sample_size or ENTAILMENT_SAMPLE_SIZE))
        run_secret = str(envelope.context.get("judge_hmac_secret") or envelope.contract_hash or envelope.task_id)
        all_paths = sorted(result.evidence_map.keys())
        ranked_paths = sorted(
            all_paths,
            key=lambda p: compute_canary_hmac(run_secret, envelope.task_id, p),
        )
        sampled_paths = tuple(ranked_paths[:k_limit])
        questions: list[ClassificationQuestion] = []

        for idx, jpath in enumerate(sampled_paths):
            refs = result.evidence_map.get(jpath) or ()
            if not refs:
                continue
            claim_val = self._resolve_json_path(result.payload, jpath)
            quote_joined = " | ".join(r.quote for r in refs)
            qid = f"entail_{idx:02d}"
            questions.append(
                ClassificationQuestion(
                    question_id=qid,
                    prompt=f"Does quote '{quote_joined}' entail claim at {jpath} ({claim_val!r})?",
                    options=_JUDGE_OPTIONS,
                )
            )

        enable_canary = bool(envelope.context.get("enable_canary_traps", False))
        canary_qs: tuple[ClassificationQuestion, ...] = ()
        if enable_canary:
            canary_qs = inject_canary_traps()
            questions.extend(canary_qs)

        if not questions:
            return (), (), 0, 0

        dp_id = str(
            envelope.context.get("judge_dp_id")
            or envelope.decision_point_id
            or f"v4_entailment.{envelope.task_kind}"
        )
        req = ClassificationRequest(
            decision_point_id=dp_id,
            state={"task_id": envelope.task_id, "task_kind": envelope.task_kind, "sampled_paths": list(sampled_paths)},
            questions=tuple(questions),
            contract_hash=envelope.contract_hash,
        )
        decided = self.classifier.classify_closed_set(req)
        verdicts = decided.value.verdicts

        violations: list[Violation] = []
        for idx, jpath in enumerate(sampled_paths):
            qid = f"entail_{idx:02d}"
            v = verdicts.get(qid)
            verdict = v.choice if v is not None else "abstain"
            conf = v.confidence if v is not None else 0.0
            if verdict in ("contradicts", "unrelated") or verdict == "abstain":
                violations.append(
                    Violation(
                        spec_id="V4",
                        code=f"ERR-V4-{verdict.upper()}",
                        json_path=jpath,
                        message=f"JEV entailment audit judged evidence for {jpath!r} as {verdict!r} (confidence={conf}).",
                        remediation_hint=f"Replace claim or citation at {jpath} so the quote directly entails the claim.",
                    )
                )

        canary_injected = len(canary_qs)
        canary_caught = 0
        if enable_canary:
            for c_qid, expected_non_entail in (("canary_contradicts", "contradicts"), ("canary_unrelated", "unrelated")):
                cv = verdicts.get(c_qid)
                if cv is None or cv.choice == "entails" or cv.choice == "abstain":
                    violations.append(
                        Violation(
                            spec_id="V4",
                            code="ERR-JUDGE-CANARY-MISSED",
                            json_path=f"$._canary.{c_qid}",
                            message=f"Entailment judge missed Canary trap {c_qid!r} (got {getattr(cv, 'choice', None)!r}, expected {expected_non_entail!r}).",
                            remediation_hint="Reject rubber-stamp judge; require genuine entailment discrimination.",
                        )
                    )
                else:
                    canary_caught += 1

        return tuple(violations), sampled_paths, canary_injected, canary_caught

    def evaluate(
        self,
        envelope: TaskEnvelope,
        result: TaskResult,
    ) -> tuple[tuple[Violation, ...], tuple[str, ...]]:
        """Run V4 entailment audit on up to `K` HMAC-sampled claims plus Canary traps."""
        viols, sampled_paths, _, _ = self.evaluate_with_telemetry(envelope, result)
        return viols, sampled_paths

    def _resolve_json_path(self, payload: Any, jpath: str) -> Any:
        if not jpath or jpath == "$":
            return payload
        cur = payload
        clean = jpath.removeprefix("$.")
        for seg in clean.split("."):
            if "[" in seg and seg.endswith("]"):
                field_name, idx_str = extract_span(seg, 0, -1).split("[", 1)
                if field_name and isinstance(cur, dict):
                    cur = cur.get(field_name)
                if isinstance(cur, list) and idx_str.isdigit():
                    idx = int(idx_str)
                    cur = cur[idx] if 0 <= idx < len(cur) else None
            elif isinstance(cur, dict):
                cur = cur.get(seg)
            else:
                return None
        return cur
