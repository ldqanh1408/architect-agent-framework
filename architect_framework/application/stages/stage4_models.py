"""Stage 4 report and receipt records (split from stage4_verify)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class DagVerificationReport:
    """Report of the 10 deterministic global DAG checks (DTG-01..10)."""

    status: str  # PASS | FAIL
    checks: dict[str, dict[str, Any]]
    total_pages: int
    broken_links: list[str]
    orphan_pages: list[str]
    stub_pages: list[str]
    violations: list[str]
    findings: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CompletionReceipt:
    """Cryptographically signed final completion receipt."""

    receipt_id: str
    run_id: str
    status: str
    attestation_level: str
    attestation_ceiling: str
    timestamp: str
    verified_pages: int
    dag_status: str
    core_assurance: str
    specialist_assurance: str
    dp_verdicts: dict[str, str]
    c1_to_c6_coverage: dict[str, Any]
    unresolved_items: list[str]
    hmac_signature: str
    # Evidence the signature covers (M4-05): changing any of it, or the receipt, invalidates the receipt.
    plan_digest: str = ""
    plan_file_digest: str = ""
    ledger_digest: str = ""
    lineage_digest: str = ""
    page_digests: dict[str, str] = field(default_factory=dict)
    attempt_lineage: list[dict[str, Any]] = field(default_factory=list)
    actor: str = ""
    # S10.7 / S08.1: pinned catalog digest and origins of every leaf.
    catalog_digest: str = ""
    leaf_origins: dict[str, Any] = field(default_factory=dict)
    # The model that settled the decisions, as {kind, model_id, endpoint_host}: never a key (S04.3).
    decision_model: dict[str, str] = field(default_factory=dict)
    # S08.1 / S08.2: receipt v2 schema, workspace identity, rail, decisions, approval, artifact, supersession, signature kind.
    schema_version: str = "aaf-completion-receipt/v2"
    workspace_id: str = ""
    decision_rail: dict[str, str] = field(default_factory=dict)
    rail_fallback_reason: str = ""
    decisions: list[dict[str, Any]] = field(default_factory=list)
    approval: dict[str, Any] = field(default_factory=dict)
    artifact: dict[str, Any] | None = None
    supersedes: str | None = None
    report_sha256: str = ""
    signature_kind: str = "hmac"
    # S05.7 #6: per-job dispatch kind, subagent marker seen (or none), and agent name.
    jobs: list[dict[str, Any]] = field(default_factory=list)
    rail_a_gates: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


__all__ = ["CompletionReceipt", "DagVerificationReport"]
