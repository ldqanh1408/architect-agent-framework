"""Pure interaction request identity helpers (SPEC_03 S03.0, SPEC_06 S06.3)."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

from architect_framework.domain.errors import SchemaError

GENERIC_QUESTION_IDS = frozenset({"clarify", "CLARIFICATION", "SELECTION", "INFORMATION", "APPROVAL", "CONSENT"})
VALID_SUBJECT_KINDS = frozenset({"plan", "decision", "question", "operation", "info"})
_FORBIDDEN_FINDING_ACCEPT_IDS = frozenset(
    {"accept_findings", "accept_open_findings", "accept_with_findings", "finding_acceptance", "waive_findings", "accepted_finding"}
)


def reject_accepted_finding_interaction(raw: Mapping[str, Any]) -> None:
    """Reject any 1.0.0 interaction or status attempting to mark/accept open findings as ACCEPTED (S09.4)."""
    status = str(raw.get("status") or "").strip().upper()
    sk = str(raw.get("subject_kind") or "").strip().lower()
    qid = str(raw.get("id") or raw.get("question_id") or "").strip().lower()
    bad_opt = any(
        isinstance(opt, Mapping)
        and (
            str(opt.get("status") or "").strip().upper() == "ACCEPTED"
            or str(opt.get("option_id") or opt.get("key") or opt.get("id") or "").strip().lower() in _FORBIDDEN_FINDING_ACCEPT_IDS
        )
        for opt in (raw.get("options") or ())
    )
    if status == "ACCEPTED" or sk in _FORBIDDEN_FINDING_ACCEPT_IDS or qid in _FORBIDDEN_FINDING_ACCEPT_IDS or bad_opt:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            "1.0.0 does not support ACCEPTED finding status or accepting open findings (S09.4).",
        )


def stable_question_id(run_id: str, subject_kind: str, prompt_intent: str) -> str:
    """Deterministic SHA-256 question_id from (run_id, subject_kind, prompt_intent) (S03.0 step 8)."""
    payload = json.dumps(
        [str(run_id), str(subject_kind), str(prompt_intent)],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def resolve_question_id(
    raw: Mapping[str, Any],
    subject_kind: str,
    prompt_intent: str,
    *,
    run_id: str | None = None,
) -> str:
    """Return an explicit protocol question id or derive stable_question_id when absent/generic."""
    explicit = str(raw.get("id") or raw.get("question_id") or raw.get("type") or "").strip()
    if run_id and (raw.get("use_stable_id") or not explicit or explicit in GENERIC_QUESTION_IDS):
        return stable_question_id(run_id, subject_kind, prompt_intent)
    return explicit or "clarify"


def resolve_subject_kind(raw: Mapping[str, Any], default: str) -> str:
    """Use an explicit schema-valid subject_kind if provided, else default."""
    reject_accepted_finding_interaction(raw)
    candidate = str(raw.get("subject_kind") or "").strip()
    return candidate if candidate in VALID_SUBJECT_KINDS else default


def extract_plan_rejections(
    views: Mapping[str, Mapping[str, Any]],
    answers: Sequence[Mapping[str, Any]],
    *,
    question_id: str = "approve_tree",
    default_reason: str = "the plan was rejected",
) -> list[dict[str, Any]]:
    """Return recorded APPROVAL reject answers in order with rejected digest and reason (SPEC_03 S03.2, S06.2)."""
    rejections: list[dict[str, Any]] = []
    for answer in answers:
        req_id = str(answer.get("request_id") or "")
        if not req_id:
            continue
        req = views.get(req_id) or {}
        if req.get("type") != "APPROVAL" or req.get("question_id") != question_id:
            continue
        if list(answer.get("option_ids") or []) != ["reject"]:
            continue
        raw_text = str(answer.get("text") or "").strip()
        rejections.append(
            {
                "request_id": req_id,
                "question_id": question_id,
                "rejected_digest": str(req.get("subject_digest") or ""),
                "reason": raw_text or default_reason,
                "has_reason_text": bool(raw_text),
                "answered_at": str(answer.get("answered_at") or ""),
                "assurance": str(answer.get("assurance") or ""),
                "harness": str(answer.get("harness") or ""),
                "kind": "CLARIFICATION",
                "provenance": "person",
            }
        )
    return rejections
