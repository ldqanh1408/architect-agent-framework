"""Stage 1 Polyglot AST & Semantic Evidence Harvester (HARV-001, HARV-002, E2E-15, E2E-16).

Invariants:
1. Zero synthetic or fake data: all ledger entities anchor to real source units.
2. Exact verbatim quote extraction with SHA-256 span verification.
3. Strict C1..C6 coverage metrics with authentic numerators and denominators.
4. Independent harvest audit verifying quote anchoring against source text.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.stages.prompt_isolation import contains_html_comment
from architect_framework.application.stages.stage1_audit import write_harvest_audit_report
from architect_framework.application.stages.stage1_coverage import calculate_coverage
from architect_framework.application.stages.stage1_demand_policy import applicable_predicates, load_source_facts
from architect_framework.application.stages.stage1_ledger import merge_canonical_ledger
from architect_framework.application.stages.stage1_parsers import ParserRegistry
from architect_framework.application.stages.stage1_units import (
    HarvestDemand,
    SourceUnit,
    SuPartitioner,
)
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.domain.utils.source_encoding import REASON_ENCODING, read_source_file


def _clause_anchored(clause: dict[str, Any], unit_map: dict[str, SourceUnit]) -> bool:
    """A clause is anchored when one of its units is intact and contains the clause summary verbatim."""
    u_ids = clause.get("source_unit_ids", [])
    summary = str(clause.get("summary", "")).strip()
    if not isinstance(u_ids, list) or not summary:
        return False
    for uid in u_ids:
        unit = unit_map.get(uid)
        if unit and hashlib.sha256(unit.content.encode("utf-8")).hexdigest() == unit.digest and summary in unit.content:
            return True
    return False


def _clause_violations(clause: Any, unit_map: dict[str, Any]) -> list[str]:
    u_ids = clause.get("source_unit_ids", []) if isinstance(clause, dict) else []
    summary = str(clause.get("summary", "")).strip() if isinstance(clause, dict) else ""
    if not isinstance(u_ids, list) or not u_ids:
        label = clause.get("clause_id") if isinstance(clause, dict) else "<invalid>"
        return [f"Clause {label} has no source unit anchoring."]
    found: list[str] = []
    matched = False
    for uid in u_ids:
        unit = unit_map.get(uid)
        if unit and summary and summary in str(unit.get("content", "")):
            matched = True
        elif not unit:
            found.append(f"Clause {clause.get('clause_id')} references missing source unit {uid}.")
    if not matched:
        found.append(f"Clause {clause.get('clause_id')} summary is not present in its anchored source unit.")
    if summary and contains_html_comment(summary):
        found.append(f"Clause {clause.get('clause_id')} summary contains a hidden HTML comment.")
    return found


class Stage1HarvestService:
    """Executes Stage 1 source partitioning, sharded harvest planning, canonical merging, and audit."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        jev_gateway: app_ports.JevGatewayPort | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.jev_gateway = jev_gateway or app_ports.get_jev_gateway()
        self.partitioner = SuPartitioner(self.workspace_root, self.contracts_repo)
        self.layout = layout_for(self.workspace_root)
        self.aaf_dir = self.layout.aaf_dir
        ensure_aaf_dir(self.aaf_dir)
        self.ledger_file = self.layout.path("canonical_ledger")
        self.unread: list[dict[str, str]] = []
        self.not_applicable_demands: list[dict[str, str]] = []

    def index_code(self, files: list[dict[str, Any]]) -> app_ports.CodeIndexResult:
        """One code index of the run's files (S25.60): CodeGraph runs at most once per partition."""
        rel_paths = [
            str(f.get("rel_path") or f.get("path") or "")
            for f in files
            if not is_secret_path(f.get("rel_path") or f.get("path") or "")
        ]
        try:
            port = app_ports.get_code_index()
        except RuntimeError as exc:
            return app_ports.CodeIndexResult(available=False, error=str(exc))
        return port.index_workspace(self.workspace_root, rel_paths)

    def partition_inventory(self, inventory: dict[str, Any]) -> list[SourceUnit]:
        units: list[SourceUnit] = []
        self.unread = []
        files = inventory.get("files", [])
        counter = 1
        self.partitioner.registry = ParserRegistry(code_index_result=self.index_code(files))

        for f in files:
            path_str = f.get("path") or f.get("rel_path", "")
            rel_path = f.get("rel_path") or path_str
            tier = f.get("tier_role", "tier2_implementation")
            p = Path(path_str) if Path(path_str).is_absolute() else (self.workspace_root / path_str)
            if is_secret_path(rel_path) or is_secret_path(p) or not p.exists() or not p.is_file():
                continue
            try:
                decoded = read_source_file(p)
            except OSError as exc:
                self.unread.append({"source_path": rel_path, "reason": f"source could not be read: {exc}"})
                continue
            if not decoded.ok or decoded.text is None:
                self.unread.append({"source_path": rel_path, "reason": decoded.reason or REASON_ENCODING})
                continue
            content = decoded.text

            file_units = self.partitioner.partition_document(rel_path, content, tier, start_index=counter)
            counter += len(file_units)
            units.extend(file_units)

        su_file = self.layout.path("source_units")
        atomic_write(su_file, json.dumps([u.to_dict() for u in units], indent=2, ensure_ascii=False))
        return units

    def plan_harvest_demands(
        self, candidate_contexts: list[str], source_units: list[SourceUnit] | None = None
    ) -> list[HarvestDemand]:
        """Raise the five demands per context; with ``source_units`` only those the project's facts say can apply."""
        demands: list[HarvestDemand] = []
        self.not_applicable_demands = []
        applicable = (
            applicable_predicates(source_units, load_source_facts(self.aaf_dir)) if source_units is not None else None
        )
        predicates = [
            ("domain_entity_model", "Entities, core columns, and primary keys"),
            ("inbound_api_surface", "REST/gRPC/GraphQL endpoints and wire representations"),
            ("outbound_integrations", "External dependencies, third-party clients, webhooks"),
            ("persistence_schema", "Datastore tables, partitions, indexing"),
            ("lifecycle_state_machine", "Domain aggregate states and lifecycle transitions"),
        ]
        counter = 1
        for ctx in candidate_contexts:
            for pred, desc in predicates:
                if applicable is not None and not applicable[pred]:
                    self.not_applicable_demands.append(
                        {
                            "context_slug": ctx,
                            "predicate": pred,
                            "reason": "no dependency, schema object, file role or parsed structure says this predicate can apply",
                        }
                    )
                    continue
                demands.append(
                    HarvestDemand(
                        demand_id=f"DEM-{counter:04d}",
                        context_slug=ctx,
                        field_path=f"modules.{ctx}.{pred}",
                        predicate=desc,
                        status="pending",
                    )
                )
                counter += 1

        demand_file = self.layout.path("harvest_demand")
        atomic_write(demand_file, json.dumps([d.to_dict() for d in demands], indent=2))
        return demands

    def create_harvest_shards(
        self, source_units: list[SourceUnit], max_units_per_shard: int = 50
    ) -> list[dict[str, Any]]:
        shards: list[dict[str, Any]] = []
        shards_dir = self.layout.path("harvest_dir")
        shards_dir.mkdir(parents=True, exist_ok=True)

        for i in range(0, max(1, len(source_units)), max_units_per_shard):
            shard_id = f"shard_{len(shards)}"
            chunk = source_units[i : i + max_units_per_shard]
            shard_data = {
                "shard_id": shard_id,
                "unit_count": len(chunk),
                "source_units": [u.to_dict() for u in chunk],
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            shard_file = shards_dir / f"{shard_id}.json"
            atomic_write(shard_file, json.dumps(shard_data, indent=2))
            shards.append(shard_data)

        return shards

    def merge_canonical_ledger(self, candidate_contexts: list[str], source_units: list[SourceUnit]) -> dict[str, Any]:
        """Merges extracted evidence into canonical architecture ledger (.aaf/canonical-architecture-ledger.json)."""
        return merge_canonical_ledger(
            self.workspace_root, self.ledger_file, candidate_contexts, source_units, self.unread
        )

    def calculate_coverage(
        self,
        inventory: dict[str, Any],
        source_units: list[SourceUnit],
        demands: list[HarvestDemand],
        ledger: dict[str, Any],
    ) -> dict[str, Any]:
        """Calculates authentic C1..C6 coverage metrics."""
        return calculate_coverage(
            self.aaf_dir, inventory, source_units, demands, ledger, not_applicable=self.not_applicable_demands
        )

    def run_harvest_audit(
        self,
        source_units: list[SourceUnit],
        ledger: dict[str, Any],
        sample_size: int = 5,
    ) -> dict[str, Any]:
        """Runs independent harvest audit verifying quote anchoring against original sources."""
        unit_map = {u.unit_id: u for u in source_units}
        sample = ledger.get("normative_clauses", [])[:sample_size]
        verified_count = sum(1 for c in sample if _clause_anchored(c, unit_map))
        disagreements = len(sample) - verified_count
        disagreement_rate = round(disagreements / max(1, len(sample)), 4)
        report = {
            "audit_schema": "aaf-harvest-audit/v1",
            "audited_at": datetime.now(timezone.utc).isoformat(),
            "auditor_role": "harvester-analyst-agent",
            "sample_size": len(sample),
            "verified_count": verified_count,
            "disagreements": disagreements,
            "disagreement_rate": disagreement_rate,
            "audit_passed": bool(unit_map) and bool(sample) and disagreement_rate <= 0.05,
        }
        write_harvest_audit_report(self.workspace_root, report)
        return report

    def audit_harvest(self) -> dict[str, Any]:
        """Independent harvest audit verifying clause quote anchoring against source units."""
        if not self.ledger_file.exists():
            raise PipelineError("ERR-HARVEST-LEDGER-MISSING", "Harvest ledger missing.")
        data = json.loads(self.ledger_file.read_text(encoding="utf-8"))
        clauses = data.get("clauses", []) or data.get("normative_clauses", [])
        unit_map = self._persisted_units()
        violations: list[str] = []
        if not unit_map:
            violations.append("Source-unit evidence is missing or empty.")
        if not clauses:
            violations.append("Canonical ledger contains no source-backed clauses.")
        for c in clauses:
            violations.extend(_clause_violations(c, unit_map))
        return {
            "status": "PASS" if not violations else "NEEDS_IMPROVEMENT",
            "violations": violations,
            "audited_clauses": len(clauses),
            "audited_clause_list": [c.get("clause_id") for c in clauses],
            "unanchored_count": len(violations),
        }

    def _persisted_units(self) -> dict[str, Any]:
        units_file = self.layout.path("source_units")
        if not units_file.is_file() or units_file.is_symlink():
            return {}
        try:
            raw_payload = json.loads(units_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        raw_units = raw_payload.get("units", []) if isinstance(raw_payload, dict) else raw_payload
        if not isinstance(raw_units, list):
            return {}
        return {r.get("unit_id"): r for r in raw_units if isinstance(r, dict) and isinstance(r.get("unit_id"), str)}

    def execute_harvest(
        self,
        candidate_contexts: list[str] | None = None,
        run_id: str = "run-default",
        source_inventory: list[dict[str, Any]] | None = None,
        self_audit: bool = True,
    ) -> dict[str, Any]:
        """Runs full Stage 1 harvest lifecycle. ``self_audit=False`` leaves the audit to a dispatched auditor job."""
        inv_file = self.layout.path("source_inventory")

        inventory: dict[str, Any]
        if source_inventory is not None:
            inventory = {"files": source_inventory, "source_count": len(source_inventory)}
        elif inv_file.exists():
            inventory = json.loads(inv_file.read_text(encoding="utf-8"))
        else:
            inventory = {"files": [], "source_count": 0}

        contexts = candidate_contexts or ["core", "auth", "integration"]
        units = self.partition_inventory(inventory)
        demands = self.plan_harvest_demands(contexts, units)
        shards = self.create_harvest_shards(units)
        ledger = self.merge_canonical_ledger(contexts, units)
        coverage = self.calculate_coverage(inventory, units, demands, ledger)
        audit = self.run_harvest_audit(units, ledger) if self_audit else {}

        return {
            "status": "HARVESTED",
            "run_id": run_id,
            "source_unit_count": len(units),
            "shard_count": len(shards),
            "demand_count": len(demands),
            "not_applicable_demand_count": len(self.not_applicable_demands),
            "coverage_status": coverage.get("status"),
            "audit_passed": audit.get("audit_passed"),
            "canonical_ledger_path": str(self.ledger_file),
            "job_dispatch": DispatchPlan(self.layout).job_dispatch("harvest"),
        }


__all__ = ["HarvestDemand", "SourceUnit", "Stage1HarvestService", "SuPartitioner"]
