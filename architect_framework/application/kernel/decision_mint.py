"""Kernel-only capability minting for provenance-carrying `Decided[T]` envelopes (`GATE-V15-C`, `AX-15`)."""

from __future__ import annotations

from typing import Any, TypeVar

from architect_framework.domain.models.decided import Decided, MintToken, Origin
from architect_framework.domain.models.evidence import EvidenceRef

T = TypeVar("T")

_KERNEL_SECRET = object()


def mint_decided(
    value: T,
    *,
    origin: Origin,
    decision_point_id: str,
    contract_hash: str,
    evidence: tuple[EvidenceRef, ...] = (),
    model_id: str | None = None,
    confidence: float | None = None,
    verifier_report: Any = None,
) -> Decided[T]:
    """Mint a provenance-wrapped `Decided[T]` inside `application/kernel/`."""
    token = MintToken(_KERNEL_SECRET)
    return Decided(
        value=value,
        origin=origin,
        decision_point_id=decision_point_id,
        contract_hash=contract_hash,
        evidence=evidence,
        model_id=model_id,
        confidence=confidence,
        verifier_report=verifier_report,
        _mint_token=token,
    )


__all__ = ["mint_decided"]
