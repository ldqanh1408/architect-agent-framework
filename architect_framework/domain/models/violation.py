"""Violation & Verifier Report Domain Models (`WO-V15-01` / `WO-V16-05` / `AX-12`)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

@dataclass(frozen=True)
class Violation:
    """A single deterministic specification violation returned by `VerifierChain`."""

    spec_id: str
    code: str
    json_path: str
    message: str
    remediation_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize `Violation` to a dictionary."""
        return asdict(self)

@dataclass(frozen=True)
class VerifierReport:
    """Aggregate report produced by running `VerifierChain` (V1..V6) on a `TaskResult`."""

    passed: bool
    checked_specs: tuple[str, ...]
    violations: tuple[Violation, ...] = ()
    repair_round: int = 0
    entailment_audited_paths: tuple[str, ...] = ()
    anchored_quotes_count: int = 0
    total_quotes_count: int = 0
    candidate_ids_count: int = 0
    accounted_ids_count: int = 0
    phantom_ids_count: int = 0
    canary_injected: int = 0
    canary_caught: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize `VerifierReport` to a dictionary."""
        return {
            "passed": self.passed,
            "checked_specs": list(self.checked_specs),
            "violations": [v.to_dict() for v in self.violations],
            "repair_round": self.repair_round,
            "entailment_audited_paths": list(self.entailment_audited_paths),
            "anchored_quotes_count": self.anchored_quotes_count,
            "total_quotes_count": self.total_quotes_count,
            "candidate_ids_count": self.candidate_ids_count,
            "accounted_ids_count": self.accounted_ids_count,
            "phantom_ids_count": self.phantom_ids_count,
            "canary_injected": self.canary_injected,
            "canary_caught": self.canary_caught,
        }
