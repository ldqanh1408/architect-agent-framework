"""Stage 4 DP-CITE entailment audit over HMAC-sampled cited claims and canary traps (SPEC_21 S21.4)."""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from architect_framework.application.decision_ladder import RECORD_SCHEMA, write_decision_record
from architect_framework.application.decision_rail import FALLBACK_REASONS, resolve_rail_setting
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.repair_impact import digest_text, page_digests
from architect_framework.application.stages.stage4_entailment_claims import (
    extract_page_claims,
    load_citation_index,
    validate_pages,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.models.decided import Decided
from architect_framework.domain.models.task_envelope import TaskEnvelope, TaskLimits
from architect_framework.domain.models.task_result import TaskResult
from architect_framework.domain.ports.classifier_port import (
    ClassificationRequest,
    ClassifiedVerdict,
    ClassifierPort,
    classifier_for_gateway,
    get_classifier,
)
from architect_framework.domain.specifications.task_specs.entailment import (
    CANARY_INJECTION_RATE,
    ENTAILMENT_SAMPLE_SIZE,
    EntailmentAuditSpec,
    compute_canary_hmac,
)

if TYPE_CHECKING:
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService

DP_ID = "DP-CITE"
AUDIT_SCHEMA = "aaf-dp-cite-audit/v1"
AUDIT_FILENAME = "dp-cite-audit.json"


class _RecordingClassifier:
    """Transparent `ClassifierPort` proxy recording raw verdicts and call telemetry per request."""

    def __init__(self, inner: ClassifierPort, floor: float) -> None:
        self._floor = floor
        self._inner = inner
        self.calls: list[tuple[ClassificationRequest, Decided[ClassifiedVerdict]]] = []

    def classify_closed_set(self, request: ClassificationRequest) -> Decided[ClassifiedVerdict]:
        request = replace(request, min_confidence=self._floor)
        decided = self._inner.classify_closed_set(request)
        self.calls.append((request, decided))
        return decided


def _effective_run_id(workspace_root: Path, run_id: str) -> str:
    if run_id.strip():
        return run_id.strip()
    state = read_state_json(layout_for(workspace_root).path("pipeline_state"), "pipeline_state") or {}
    return str(state.get("run_id") or "run-default")


def _gateway_rail_a_ready(gateway: Any) -> bool:
    if gateway is None or not bool(getattr(gateway, "rail_a", True)):
        return False
    is_cassette = bool(
        getattr(getattr(gateway, "transport_call", None), "is_cassette", False)
        or getattr(gateway, "is_cassette", False)
    )
    if not is_cassette and hasattr(gateway, "api_key") and not getattr(gateway, "api_key", None):
        return False
    if hasattr(gateway, "transport_call") and getattr(gateway, "transport_call", None) is None:
        return False
    return True


def _analyze_call_telemetry(
    recorded: list[tuple[ClassificationRequest, Decided[ClassifiedVerdict]]],
    violations: Sequence[Any],
    enable_canary: bool,
) -> tuple[bool, bool, list[str]]:
    canary_missed = False
    saw_abstain = False
    reasons: list[str] = []
    for _req, decided in recorded:
        verdicts = decided.value.verdicts
        calls_by_qid = {str(c.get("question_id")): c for c in decided.value.calls if isinstance(c, Mapping)}
        non_canary_answered = any(
            not qid.startswith("canary_") and not v.abstained and v.choice != "abstain"
            for qid, v in verdicts.items()
        )
        for call in decided.value.calls:
            rfr = str(call.get("rail_fallback_reason") or "").strip() if isinstance(call, Mapping) else ""
            if rfr in (*FALLBACK_REASONS, "budget") and rfr not in reasons:
                reasons.append(rfr)
        if enable_canary:
            for c_qid in ("canary_contradicts", "canary_unrelated"):
                cv = verdicts.get(c_qid)
                c_call = calls_by_qid.get(c_qid) or {}
                c_rfr = str(c_call.get("rail_fallback_reason") or "").strip()
                if cv is None or cv.choice == "entails":
                    canary_missed = True
                elif (
                    cv.choice == "abstain"
                    and c_rfr in ("", "abstain")
                    and (non_canary_answered or bool(c_call.get("verified")))
                ):
                    canary_missed = True
        for qid, v in verdicts.items():
            if not qid.startswith("canary_") and (v.abstained or v.choice == "abstain"):
                saw_abstain = True
    if enable_canary and not recorded and any(getattr(v, "code", "") == "ERR-JUDGE-CANARY-MISSED" for v in violations):
        canary_missed = True
    return canary_missed, saw_abstain, reasons


def _finding_key(item: Mapping[str, Any]) -> tuple[str, int, str, str]:
    return (str(item.get("page") or ""), int(item.get("line") or 0), str(item.get("anchor") or ""), str(item.get("verdict") or ""))


def _persist_audit_and_decision(
    workspace_root: Path,
    payload: Mapping[str, Any],
    *,
    contract_hash: str,
) -> None:
    layout = layout_for(workspace_root)
    reviews_dir = layout.path("reviews_dir")
    reviews_dir.mkdir(parents=True, exist_ok=True)
    audit_path = reviews_dir / AUDIT_FILENAME
    prior = read_state_json(audit_path, "dp_cite_audit")
    current_pages_digest = digest_text(canonical_json(page_digests(workspace_root)))
    fixed_total = 0
    if isinstance(prior, Mapping) and prior.get("run_id") == payload["run_id"]:
        fixed_total = int(prior.get("fixed_findings") or 0)
        if not payload["canary_missed"] and payload["effective_rail"] == "rail_a" and not prior.get("canary_missed"):
            prev_keys = {_finding_key(f) for f in (prior.get("findings") or ()) if isinstance(f, Mapping)}
            cur_keys = {_finding_key(f) for f in (payload.get("findings") or ()) if isinstance(f, Mapping)}
            fixed_total += len(prev_keys - cur_keys)
    persisted = {**dict(payload), "pages_digest": current_pages_digest, "fixed_findings": fixed_total}
    atomic_write(audit_path, json.dumps(persisted, indent=2, sort_keys=True))

    is_rail_a = payload["effective_rail"] == "rail_a" and not payload["canary_missed"]
    dec_record: dict[str, Any] = {
        "schema_version": RECORD_SCHEMA,
        "dp_id": DP_ID,
        "status": "DECIDED" if is_rail_a else "REVIEW_REQUESTED",
        "choice": ("findings" if payload["findings"] else "pass") if is_rail_a else "",
        "rail": payload["effective_rail"],
        "decision_source": "rail_a" if is_rail_a else "rail_b",
        "rail_fallback_reason": payload["rail_fallback_reason"],
        "subject_sha256": current_pages_digest,
        "contract_hash": contract_hash,
        "claims_checked": payload["claims_checked"],
        "canary_missed": payload["canary_missed"],
        "error_code": payload["error_code"],
        "rationale": (
            f"Checked {payload['claims_checked']} cited claims ({len(payload['findings'])} findings)"
            if is_rail_a
            else (payload["error_code"] or f"Routed to Rail B ({payload['rail_fallback_reason'] or 'configured'})")
        ),
    }
    write_decision_record(workspace_root, f"{DP_ID}.json", dec_record, overwrite=True)


def run_entailment_audit(
    svc: Stage4VerificationService,
    pages: Sequence[Path | str] | None = None,
    *,
    run_id: str = "",
    hmac_secret: str | None = None,
    sample_size: int | None = None,
    min_confidence: float | None = None,
    classifier: ClassifierPort | None = None,
) -> dict[str, Any]:
    """Run Stage 4 DP-CITE entailment audit across every page (`SPEC_21 S21.4`, `SPEC_15 S15.3`)."""
    from architect_framework.application.dp_registry import load_dp_contract

    contract = load_dp_contract(svc.contracts_repo, DP_ID)
    floor = contract["min_confidence"] if min_confidence is None else min_confidence
    if type(floor) not in (float, int) or not 0 <= floor <= 1:
        raise ValueError("min_confidence must be in [0, 1]")
    contract_hash = str(contract.get("contract_hash") or "")
    contract_ver = str(contract.get("schema_version") or "aaf-dp-contract/v16.4")
    task_kind = str(contract.get("task_kind") or "verification.entailment_audit")
    effective_run = _effective_run_id(svc.workspace_root, run_id)
    effective_secret = hmac_secret if hmac_secret is not None else f"{contract_hash}:{effective_run}"
    k_limit = max(1, int(sample_size or ENTAILMENT_SAMPLE_SIZE))

    loaded_pages = validate_pages(svc.workspace_root, pages)
    index, id_re = load_citation_index(svc.workspace_root)
    page_claims = [
        {"rel": rel, "claims": extract_page_claims(svc.workspace_root, rel, content, index, id_re)}
        for rel, content in loaded_pages
    ]

    setting = resolve_rail_setting(svc.workspace_root, os.environ)
    explicit_classifier = classifier if classifier is not None else getattr(svc, "classifier", None)
    bound_classifier = get_classifier()
    resolved_classifier = (
        explicit_classifier
        if explicit_classifier is not None
        else (classifier_for_gateway(svc.gateway) or bound_classifier)
    )

    def _finish_rail_b(reason: str) -> dict[str, Any]:
        res = {
            "dp_id": DP_ID, "run_id": effective_run, "configured_mode": setting.mode,
            "effective_rail": "rail_b", "rail_fallback_reason": reason, "requires_critic_job": True,
            "canary_missed": False, "answers_discarded": False, "error_code": "",
            "canary_injected": 0, "canary_caught": 0, "claims_sampled": 0, "claims_checked": 0,
            "sampled_by_page": {}, "verdicts": {}, "findings": [],
        }
        _persist_audit_and_decision(svc.workspace_root, res, contract_hash=contract_hash)
        return res

    if setting.mode == "b":
        return _finish_rail_b("")
    if explicit_classifier is None and not _gateway_rail_a_ready(svc.gateway):
        bound_gw = getattr(bound_classifier, "_gateway", None) if bound_classifier is not None else None
        if svc.gateway is not None or bound_classifier is None or (bound_gw is not None and not _gateway_rail_a_ready(bound_gw)):
            return _finish_rail_b("key_missing" if setting.mode == "a" else "")
    if resolved_classifier is None:
        return _finish_rail_b("key_missing" if setting.mode == "a" else "")

    with_claims = [entry for entry in page_claims if entry["claims"]]
    canary_page_count = math.ceil(len(with_claims) * CANARY_INJECTION_RATE) if (with_claims and CANARY_INJECTION_RATE > 0.0) else 0
    ranked_canary = sorted(with_claims, key=lambda e: compute_canary_hmac(effective_secret, f"{effective_run}:canary", e["rel"]))
    canary_rels = {e["rel"] for e in ranked_canary[:canary_page_count]}

    sampled_by_page: dict[str, list[str]] = {}
    verdicts_by_page: dict[str, dict[str, Any]] = {}
    findings: list[dict[str, Any]] = []
    canary_injected = canary_caught = claims_sampled = claims_checked = 0
    any_canary_missed = any_abstain = False
    fallback_reasons: list[str] = []

    for entry in with_claims:
        rel, claims = entry["rel"], entry["claims"]
        inject_canary = rel in canary_rels
        envelope = TaskEnvelope(
            task_id=f"{effective_run}:{rel}", task_kind=task_kind, decision_point_id=DP_ID,
            contract_version=contract_ver, contract_hash=contract_hash, prompt_template=DP_ID,
            output_schema={}, limits=TaskLimits(entailment_sample_size=k_limit),
            context={"judge_hmac_secret": effective_secret, "judge_dp_id": DP_ID, "enable_canary_traps": inject_canary},
        )
        task_result = TaskResult(
            task_id=envelope.task_id, task_kind=task_kind,
            payload={"page": rel, "claims": [{"line": c["line"], "anchor": c["anchor"], "claim": c["claim"], "quote": c["quote"]} for c in claims]},
            evidence_map={f"$.claims[{i}].claim": (c["evidence_ref"],) for i, c in enumerate(claims)},
        )
        session = _RecordingClassifier(resolved_classifier, floor)
        violations, sampled_paths, c_inj, c_cgt = EntailmentAuditSpec(classifier=session).evaluate_with_telemetry(envelope, task_result)
        canary_injected += c_inj
        canary_caught += c_cgt
        claims_sampled += len(sampled_paths)
        claims_by_jpath = {f"$.claims[{i}].claim": c for i, c in enumerate(claims)}
        sampled_by_page[rel] = [claims_by_jpath[jp]["anchor"] for jp in sampled_paths if jp in claims_by_jpath]

        missed, abstained, page_reasons = _analyze_call_telemetry(session.calls, violations, inject_canary)
        if missed:
            any_canary_missed = True
        if abstained:
            any_abstain = True
        fallback_reasons.extend(r for r in page_reasons if r not in fallback_reasons)

        page_verdicts: dict[str, Any] = {}
        decided_verdicts = session.calls[-1][1].value.verdicts if session.calls else {}
        for idx, jpath in enumerate(sampled_paths):
            claim = claims_by_jpath.get(jpath)
            qv = decided_verdicts.get(f"entail_{idx:02d}")
            # Injected classifiers may not enforce the gateway policy.
            conf_valid = (
                qv is not None
                and type(qv.confidence) in (int, float)
                and math.isfinite(qv.confidence)
                and floor <= qv.confidence <= 1.0
            )
            accepted = (
                qv is not None
                and qv.choice in ("entails", "contradicts", "unrelated")
                and not qv.abstained
                and not qv.low_confidence
                and conf_valid
            )
            choice = qv.choice if qv is not None and accepted else "abstain"
            if choice == "abstain":
                any_abstain = True
            if claim is None:
                continue
            page_verdicts[claim["anchor"]] = {
                "choice": choice,
                "line": claim["line"],
                "confidence": float(qv.confidence) if (qv is not None and type(qv.confidence) in (int, float) and math.isfinite(qv.confidence)) else 0.0,
            }
            if choice != "abstain":
                claims_checked += 1
            if choice in ("contradicts", "unrelated"):
                findings.append(
                    {
                        "page": rel, "target_page": rel, "line": claim["line"], "quote": claim["quote"],
                        "claim": claim["claim"], "anchor": claim["anchor"], "verdict": choice,
                        "error_code": f"ERR-V4-{choice.upper()}", "severity": "major", "kind": "citation entailment",
                        "description": f"Citation claim ({choice}) against quote: {claim['quote']}",
                    }
                )
        verdicts_by_page[rel] = page_verdicts

    if any_canary_missed:
        result: dict[str, Any] = {
            "dp_id": DP_ID, "run_id": effective_run, "configured_mode": setting.mode,
            "effective_rail": "rail_b", "rail_fallback_reason": fallback_reasons[0] if fallback_reasons else "malformed",
            "requires_critic_job": True, "canary_missed": True, "answers_discarded": True,
            "error_code": "ERR-JUDGE-CANARY-MISSED", "canary_injected": canary_injected, "canary_caught": canary_caught,
            "claims_sampled": claims_sampled, "claims_checked": 0, "sampled_by_page": sampled_by_page,
            "verdicts": {}, "findings": [],
        }
    elif any_abstain or fallback_reasons:
        result = {
            "dp_id": DP_ID, "run_id": effective_run, "configured_mode": setting.mode,
            "effective_rail": "rail_b", "rail_fallback_reason": fallback_reasons[0] if fallback_reasons else "abstain",
            "requires_critic_job": True, "canary_missed": False, "answers_discarded": False,
            "error_code": "", "canary_injected": canary_injected, "canary_caught": canary_caught,
            "claims_sampled": claims_sampled, "claims_checked": claims_checked, "sampled_by_page": sampled_by_page,
            "verdicts": verdicts_by_page, "findings": findings,
        }
    else:
        result = {
            "dp_id": DP_ID, "run_id": effective_run, "configured_mode": setting.mode,
            "effective_rail": "rail_a", "rail_fallback_reason": "", "requires_critic_job": bool(findings),
            "canary_missed": False, "answers_discarded": False, "error_code": "",
            "canary_injected": canary_injected, "canary_caught": canary_caught,
            "claims_sampled": claims_sampled, "claims_checked": claims_checked, "sampled_by_page": sampled_by_page,
            "verdicts": verdicts_by_page, "findings": findings,
        }
    _persist_audit_and_decision(svc.workspace_root, result, contract_hash=contract_hash)
    return result


__all__ = ["AUDIT_FILENAME", "AUDIT_SCHEMA", "DP_ID", "run_entailment_audit"]
