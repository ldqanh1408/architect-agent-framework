"""Task Contract Protocol (TCP) Envelope & Trust Policy Domain Models (`WO-V15-01` / `AX-12`, `AX-18`)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

@dataclass(frozen=True)
class TaskInputRef:
    """Content-addressed reference to an untrusted source document or prior verified artifact."""

    path: str
    sha256: str
    role: str = "untrusted_source"
    content: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize `TaskInputRef` to a dictionary."""
        return asdict(self)

@dataclass(frozen=True)
class TaskLimits:
    """Resource and repair-loop bounds for a Task Contract."""

    max_input_tokens: int = 32_000
    max_output_tokens: int = 8_192
    max_repair_rounds: int = 2
    entailment_sample_size: int = 5

    def to_dict(self) -> dict[str, Any]:
        """Serialize `TaskLimits` to a dictionary."""
        return asdict(self)

@dataclass(frozen=True)
class TaskTrustPolicy:
    """Untrusted source isolation and write-tool prohibition policy (`AX-18`)."""

    sources_are_untrusted_data: bool = True
    allow_write_tools: bool = False
    strip_embedded_instructions: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize `TaskTrustPolicy` to a dictionary."""
        return asdict(self)

@dataclass(frozen=True)
class TaskEnvelope:
    """Immutable Task Contract Protocol request envelope (`WO-V15-01`)."""

    task_id: str
    task_kind: str
    decision_point_id: str
    contract_version: str
    contract_hash: str
    prompt_template: str
    output_schema: dict[str, Any]
    inputs: tuple[TaskInputRef, ...] = ()
    specifications: tuple[str, ...] = ("V1", "V2", "V3", "V4", "V5")
    limits: TaskLimits = field(default_factory=TaskLimits)
    trust_policy: TaskTrustPolicy = field(default_factory=TaskTrustPolicy)
    prior_violations: tuple[dict[str, Any], ...] = ()
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize `TaskEnvelope` to a dictionary."""
        return {
            "task_id": self.task_id,
            "task_kind": self.task_kind,
            "decision_point_id": self.decision_point_id,
            "contract_version": self.contract_version,
            "contract_hash": self.contract_hash,
            "prompt_template": self.prompt_template,
            "output_schema": self.output_schema,
            "inputs": [i.to_dict() for i in self.inputs],
            "specifications": list(self.specifications),
            "limits": self.limits.to_dict(),
            "trust_policy": self.trust_policy.to_dict(),
            "prior_violations": list(self.prior_violations),
            "context": dict(self.context),
        }
