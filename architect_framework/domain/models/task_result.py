"""Task Result & Executor Metadata Domain Models (`WO-V15-01`)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from architect_framework.domain.models.evidence import EvidenceRef, UnknownClaim

@dataclass(frozen=True)
class ExecutorMetadata:
    """Telemetry and provenance metadata emitted by a `TaskExecutorPort`."""

    executor_kind: str
    model_id: str
    prompt_sha256: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    cassette_key: str | None = None
    raw_response_sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize `ExecutorMetadata` to a dictionary."""
        return asdict(self)

@dataclass(frozen=True)
class TaskResult:
    """Raw structured proposal returned by a `TaskExecutorPort` before `VerifierChain` adjudication."""

    task_id: str
    task_kind: str
    payload: dict[str, Any]
    evidence_map: dict[str, tuple[EvidenceRef, ...]] = field(default_factory=dict)
    unknowns: dict[str, UnknownClaim] = field(default_factory=dict)
    metadata: ExecutorMetadata = field(
        default_factory=lambda: ExecutorMetadata("replay", "cassette-v15", "")
    )
    raw_output: str = ""

    def __init__(
        self,
        task_id: str,
        task_kind: str,
        payload: dict[str, Any],
        evidence_map: dict[str, tuple[EvidenceRef, ...]] | None = None,
        unknowns: dict[str, UnknownClaim] | None = None,
        metadata: ExecutorMetadata | None = None,
        raw_output: str = "",
        *,
        executor_meta: ExecutorMetadata | None = None,
    ) -> None:
        resolved_meta = metadata or executor_meta or ExecutorMetadata("replay", "cassette-v15", "")
        object.__setattr__(self, "task_id", task_id)
        object.__setattr__(self, "task_kind", task_kind)
        object.__setattr__(self, "payload", payload)
        object.__setattr__(self, "evidence_map", dict(evidence_map or {}))
        object.__setattr__(self, "unknowns", dict(unknowns or {}))
        object.__setattr__(self, "metadata", resolved_meta)
        object.__setattr__(self, "raw_output", str(raw_output or ""))

    @property
    def executor_meta(self) -> ExecutorMetadata:
        """Backward-compatible alias for `self.metadata`."""
        return self.metadata

    def to_dict(self) -> dict[str, Any]:
        """Serialize `TaskResult` to a dictionary."""
        return {
            "task_id": self.task_id,
            "task_kind": self.task_kind,
            "payload": self.payload,
            "evidence_map": {k: [e.to_dict() for e in v] for k, v in self.evidence_map.items()},
            "unknowns": {k: u.to_dict() for k, u in self.unknowns.items()},
            "metadata": self.metadata.to_dict(),
        }
