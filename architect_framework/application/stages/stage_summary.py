"""Bounded summary of a deterministic stage output, shared by the MCP tools."""

from __future__ import annotations

from typing import Any, Mapping


def stage_output_summary(output: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Bounded summary of deterministic stage output (no full artifact bodies)."""
    if not isinstance(output, Mapping):
        return None
    keys = (
        "status",
        "executed",
        "stage",
        "fsm_state",
        "source_count",
        "needs_clarification",
        "awaiting",
        "clarification_question",
        "candidate_bounded_contexts",
        "source_snapshot_sha256",
        "source_inventory_path",
        "source_unit_count",
        "shard_count",
        "demand_count",
        "coverage_status",
        "audit_passed",
        "canonical_ledger_path",
        "preview_path",
        "node_count",
        "approved",
        "materialized",
        "batch_count",
        "job_count",
        "dag_status",
        "receipt_status",
        "finalized",
        "reason",
        "note",
    )
    summary = {key: output[key] for key in keys if key in output}
    if "passport" in output and isinstance(output["passport"], Mapping):
        passport = output["passport"]
        summary["passport"] = {
            key: passport.get(key) for key in ("project_slug", "primary", "decision", "skills") if key in passport
        }
    return summary
