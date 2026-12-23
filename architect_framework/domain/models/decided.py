"""Provenance-Carrying `Decided[T]` Domain Value Object (`WO-V15-01` / `AX-15` / `GATE-V15-C`).

Can only be minted inside `architect_framework/application/kernel/` using `_MintToken`.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import sys
from typing import Any, Generic, TypeVar

from architect_framework.domain.models.evidence import EvidenceRef

T = TypeVar("T")

class Origin(str, Enum):
    """Provenance origin of a decision (`AX-15`)."""

    SYNTACTIC = "syntactic"
    VERIFIED_INVARIANT = "verified_invariant"
    JEV_CLASSIFIED = "jev_classified"
    SUBAGENT_EXTRACTED = "subagent_extracted"
    POLICY_CONFIG = "policy_config"
    HUMAN_ATTESTED = "human_attested"
    REPLAYED = "replayed"
    SYNTHETIC = "synthetic"

class _MintToken:
    """Capability token restricting `Decided[T]` construction to `application/kernel/` (`GATE-V15-C`)."""

    __slots__ = ("_secret",)

    def __init__(self, secret: object) -> None:
        caller_mod = sys._getframe(1).f_globals.get("__name__", "")
        if not caller_mod.startswith("architect_framework.application.kernel"):
            raise PermissionError(
                f"ERR-PROVENANCE-FORGERY: _MintToken may only be instantiated by application.kernel, got {caller_mod!r}"
            )
        self._secret = secret

@dataclass(frozen=True)
class Decided(Generic[T]):
    """Immutable provenance envelope wrapping any semantic or invariant decision `T` (`AX-15`)."""

    value: T
    origin: Origin
    decision_point_id: str
    contract_hash: str
    evidence: tuple[EvidenceRef, ...] = ()
    model_id: str | None = None
    confidence: float | None = None
    verifier_report: Any = None
    _mint_token: _MintToken | None = None

    def __post_init__(self) -> None:
        if not isinstance(self._mint_token, _MintToken):
            raise PermissionError(
                f"ERR-PROVENANCE-FORGERY: Decided[{self.decision_point_id}] constructed without a valid kernel _MintToken"
            )
        if not isinstance(self.origin, Origin):
            object.__setattr__(self, "origin", Origin(str(self.origin)))
        if not self.decision_point_id or not self.contract_hash:
            raise ValueError("Decided requires non-empty decision_point_id and contract_hash")

    def to_dict(self) -> dict[str, Any]:
        """Serialize `Decided[T]` to a provenance dictionary."""
        val: Any = self.value.to_dict() if hasattr(self.value, "to_dict") else self.value
        rep: Any = self.verifier_report.to_dict() if hasattr(self.verifier_report, "to_dict") else self.verifier_report
        return {
            "value": val,
            "origin": self.origin.value,
            "decision_point_id": self.decision_point_id,
            "contract_hash": self.contract_hash,
            "evidence": [e.to_dict() for e in self.evidence],
            "model_id": self.model_id,
            "confidence": self.confidence,
            "verifier_report": rep,
        }

MintToken = _MintToken
