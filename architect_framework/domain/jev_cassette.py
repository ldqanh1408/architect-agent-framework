"""Pure domain cassette identity, deterministic option ordering, and S21.4/S21.5 Rail A gate constants."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from architect_framework.domain.identity import canonical_json

RAIL_A_MIN_ACCURACY = 0.90
RAIL_A_MAX_ABSTAIN = 0.20
MAX_JEV_QUESTIONS_PER_REQUEST = 20
MAX_JEV_CALLS_PER_RUN = 50
MAX_RETRY_AFTER_S = 10.0

GATE_STATUS_PASS = "measured_pass"
GATE_STATUS_FAIL = "measured_fail"
GATE_STATUS_UNMEASURED = "not_measured"
GATE_STATUSES = (GATE_STATUS_PASS, GATE_STATUS_FAIL, GATE_STATUS_UNMEASURED)


class CassetteMissError(ValueError):
    """Raised when an offline JEV cassette has no recorded answer for a DP question (SPEC_21 S21.5)."""


def deterministic_option_order(question_id: str, options: Sequence[str], *, seed: int = 0) -> list[str]:
    """Order closed-choice options deterministically by sha256(question_id:seed:option) ascending (SPEC_21 S21.5)."""
    unique = list(dict.fromkeys(str(opt) for opt in options if str(opt)))
    non_abstain = [opt for opt in unique if opt != "abstain"]
    ordered = sorted(
        non_abstain,
        key=lambda opt: hashlib.sha256(f"{question_id}:{seed}:{opt}".encode("utf-8")).hexdigest(),
    )
    if "abstain" in unique:
        ordered.append("abstain")
    return ordered


def _canonical_cassette_subject(subject: Mapping[str, Any]) -> Mapping[str, Any]:
    """Strip per-call 128-bit isolation nonces while preserving trusted metadata and attachment SHA-256 digests."""
    nonce = subject.get("boundary_nonce")
    digests = subject.get("attachment_digests")
    if isinstance(nonce, str) and nonce and isinstance(digests, Mapping):
        system = str(subject.get("system") or "").replace(nonce, "<NONCE>")
        return {
            "dp_id": subject.get("dp_id"),
            "system": system,
            "attachment_digests": digests,
        }
    return subject


def cassette_question_key(dp_id: str, subject: Mapping[str, Any], options: Sequence[str], *, seed: int = 0) -> str:
    """Return the deterministic SHA256 cassette key for a DP question and option order (SPEC_21 S21.5)."""
    ordered = deterministic_option_order(dp_id, options, seed=seed)
    payload = {"dp_id": str(dp_id), "options": ordered, "subject": _canonical_cassette_subject(subject)}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


__all__ = [
    "CassetteMissError",
    "GATE_STATUSES",
    "GATE_STATUS_FAIL",
    "GATE_STATUS_PASS",
    "GATE_STATUS_UNMEASURED",
    "MAX_JEV_CALLS_PER_RUN",
    "MAX_JEV_QUESTIONS_PER_REQUEST",
    "MAX_RETRY_AFTER_S",
    "RAIL_A_MAX_ABSTAIN",
    "RAIL_A_MIN_ACCURACY",
    "cassette_question_key",
    "deterministic_option_order",
]
