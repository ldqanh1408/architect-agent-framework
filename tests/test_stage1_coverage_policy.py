"""Tests for Stage 1 distinct demand states and immutable coverage policy (P06-13, SPEC_03 S03.1)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from architect_framework.application import ports as app_ports
from architect_framework.application.stages import stage1_coverage
from architect_framework.application.stages.stage1_coverage import calculate_coverage
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage1_units import HarvestDemand, SourceUnit
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import canonical_json


def _unit(uid: str, path: str, kind: str = "table") -> SourceUnit:
    item = {"kind": kind, "file": path, "name": "orders", "tokens": [], "members": [], "undecided_reason": ""}
    return SourceUnit(
        unit_id=uid,
        source_path=path,
        unit_type="code",
        heading="h",
        line_start=1,
        line_end=1,
        content="x",
        digest="d",
        tier_role="code",
        evidence_tokens=[],
        disposition="harvested",
        structure=[item],
    )


def _demand(did: str, predicate: str, ctx: str = "orders", status: str = "pending") -> HarvestDemand:
    return HarvestDemand(
        demand_id=did,
        context_slug=ctx,
        field_path=f"modules.{ctx}.{predicate}",
        predicate=predicate,
        status=status,
    )


class DemandStateTests(unittest.TestCase):
    def test_all_four_demand_states_are_distinct_and_never_collapse(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            # Run 1: all sources parsed -> absent demand is absent_established; satisfied is satisfied; N/A is not_applicable
            demands = [
                _demand("DEM-0001", "persistence_schema"),
                _demand("DEM-0002", "inbound_api_surface"),
            ]
            not_app = [{"context_slug": "orders", "predicate": "outbound_integrations", "reason": "no client"}]
            ledger_modules = {"modules": {"orders": {"tables": ["orders"], "endpoints": []}}, "normative_clauses": []}
            cov_established = calculate_coverage(
                aaf,
                {"files": [{"disposition": "included"}]},
                [_unit("SU-00001", "schema.sql", "table")],
                demands,
                ledger_modules,
                not_applicable=not_app,
                run_id="run-established",
            )
            states_est = cov_established["demand_states"]
            self.assertEqual(states_est["DEM-0001"], "satisfied")
            self.assertEqual(states_est["DEM-0002"], "absent_established")
            self.assertEqual(states_est["modules.orders.outbound_integrations"], "not_applicable")

            # Run 2: unparsed structural source -> absent demand is absent_unestablished
            cov_unest = calculate_coverage(
                aaf,
                {"files": [{"disposition": "included"}]},
                [_unit("SU-00001", "schema.sql", "table"), _unit("SU-00002", "src/Main.kt", "unparsed")],
                demands,
                ledger_modules,
                not_applicable=not_app,
                run_id="run-unestablished",
            )
            states_unest = cov_unest["demand_states"]
            self.assertEqual(states_unest["DEM-0001"], "satisfied")
            self.assertEqual(states_unest["DEM-0002"], "absent_unestablished")
            self.assertEqual(states_unest["modules.orders.outbound_integrations"], "not_applicable")

            observed_states = set(states_est.values()) | set(states_unest.values())
            self.assertEqual(
                observed_states,
                {"satisfied", "absent_established", "absent_unestablished", "not_applicable"},
            )

    def test_absent_established_vs_absent_unestablished_affect_c5_denominator_differently(self) -> None:
        demands = [_demand("DEM-0001", "persistence_schema"), _demand("DEM-0002", "inbound_api_surface")]
        ledger = {"modules": {"orders": {"tables": ["orders"], "endpoints": []}}, "normative_clauses": []}
        inventory = {"files": [{"disposition": "included"}]}

        with tempfile.TemporaryDirectory() as tmp:
            cov_est = calculate_coverage(
                Path(tmp), inventory, [_unit("SU-1", "schema.sql", "table")], demands, ledger
            )
        c5_est = cov_est["metrics"]["C5_demand_satisfaction"]
        self.assertEqual(cov_est["demand_states"]["DEM-0002"], "absent_established")
        self.assertEqual((c5_est["numerator"], c5_est["denominator"], c5_est["score"]), (1, 1, 1.0))

        with tempfile.TemporaryDirectory() as tmp:
            cov_unest = calculate_coverage(
                Path(tmp),
                inventory,
                [_unit("SU-1", "schema.sql", "table"), _unit("SU-2", "src/App.kt", "unparsed")],
                demands,
                ledger,
            )
        c5_unest = cov_unest["metrics"]["C5_demand_satisfaction"]
        self.assertEqual(cov_unest["demand_states"]["DEM-0002"], "absent_unestablished")
        self.assertEqual((c5_unest["numerator"], c5_unest["denominator"], c5_unest["score"]), (1, 2, 0.5))


class CoveragePolicyTests(unittest.TestCase):
    _EXPECTED_CRITERIA = {
        "C1_source_role_coverage",
        "C2_source_unit_disposition",
        "C3_evidence_anchoring",
        "C4_identifier_reconciliation",
        "C5_demand_satisfaction",
        "C6_traceability",
    }

    def _base_inputs(self) -> tuple[dict[str, Any], list[SourceUnit], list[HarvestDemand], dict[str, Any]]:
        inventory = {"files": [{"disposition": "included"}] * 5}
        units = [_unit(f"SU-{i}", f"src/f{i}.py", "table") for i in range(1, 6)]
        demands = [_demand("DEM-0001", "persistence_schema")]
        clauses = [{"clause_id": f"FR-{i:02d}", "summary": f"clause {i}", "source_unit_ids": ["SU-1"]} for i in range(1, 6)]
        ledger = {"modules": {"orders": {"tables": ["orders"]}}, "normative_clauses": clauses}
        return inventory, units, demands, ledger

    def test_denominators_and_policy_digest_recorded_in_ledger(self) -> None:
        inventory, units, demands, ledger = self._base_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            result = calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            on_disk = json.loads((aaf / "coverage-ledger.json").read_text(encoding="utf-8"))

        self.assertEqual(on_disk["run_id"], "run-001")
        policy = on_disk["policy"]
        self.assertEqual(policy["pass_threshold"], 0.80)
        self.assertTrue(isinstance(policy["formula_version"], str) and policy["formula_version"])
        self.assertEqual(set(policy["denominators"]), self._EXPECTED_CRITERIA)
        self.assertTrue(all(isinstance(v, str) and v for v in policy["denominators"].values()))

        expected_digest = hashlib.sha256(canonical_json(policy).encode("utf-8")).hexdigest()
        self.assertEqual(on_disk["policy_digest"], expected_digest)
        self.assertEqual(result["policy_digest"], expected_digest)

        recorded_denoms = on_disk["denominators"]
        self.assertEqual(set(recorded_denoms), self._EXPECTED_CRITERIA)
        for key in self._EXPECTED_CRITERIA:
            self.assertEqual(recorded_denoms[key]["definition"], policy["denominators"][key])
            self.assertEqual(recorded_denoms[key]["numerator"], on_disk["metrics"][key]["numerator"])
            self.assertEqual(recorded_denoms[key]["denominator"], on_disk["metrics"][key]["denominator"])
            self.assertEqual(recorded_denoms[key]["status"], on_disk["metrics"][key]["status"])

    def test_mid_run_policy_change_via_override_is_refused(self) -> None:
        inventory, units, demands, ledger = self._base_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            first = calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            changed_policy = {
                "formula_version": first["policy"]["formula_version"],
                "pass_threshold": 0.50,
                "denominators": dict(first["policy"]["denominators"]),
            }
            with pytest.raises(PipelineError) as exc_info:
                calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001", policy=changed_policy)

            self.assertEqual(exc_info.value.code, "ERR-STAGE-PRECONDITION-FAILED")
            self.assertIn("coverage policy changed mid-run", exc_info.value.message)
            on_disk = json.loads((aaf / "coverage-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk["policy_digest"], first["policy_digest"])

    def test_mid_run_threshold_mutation_is_refused(self) -> None:
        inventory, units, demands, ledger = self._base_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            (aaf / "pipeline-state.json").write_text(json.dumps({"run_id": "run-002"}), encoding="utf-8")
            first = calculate_coverage(aaf, inventory, units, demands, ledger)
            with patch.object(stage1_coverage, "setting", return_value=0.50):
                with pytest.raises(PipelineError) as exc_info:
                    calculate_coverage(aaf, inventory, units, demands, ledger)

            self.assertEqual(exc_info.value.code, "ERR-STAGE-PRECONDITION-FAILED")
            self.assertIn("coverage policy changed mid-run", exc_info.value.message)
            on_disk = json.loads((aaf / "coverage-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk["policy_digest"], first["policy_digest"])

    def test_same_policy_rerun_and_new_run_are_allowed(self) -> None:
        inventory, units, demands, ledger = self._base_inputs()
        # 4/5 included -> score 0.80: passes under 0.80, fails under 0.90
        inventory["files"][0] = {"disposition": "excluded"}
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            first = calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            second = calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            self.assertEqual(second["policy_digest"], first["policy_digest"])
            self.assertEqual(second["status"], "PASS")

            stricter_policy = {
                "formula_version": first["policy"]["formula_version"],
                "pass_threshold": 0.90,
                "denominators": dict(first["policy"]["denominators"]),
            }
            new_run = calculate_coverage(
                aaf, inventory, units, demands, ledger, run_id="run-002", policy=stricter_policy
            )
            self.assertNotEqual(new_run["policy_digest"], first["policy_digest"])
            self.assertEqual(new_run["status"], "NEEDS_IMPROVEMENT")

    def test_corrupt_or_tampered_existing_coverage_ledger_fails_closed(self) -> None:
        inventory, units, demands, ledger = self._base_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            (aaf / "coverage-ledger.json").write_text("{corrupt", encoding="utf-8")
            with pytest.raises(PipelineError) as corrupt_exc:
                calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            self.assertEqual(corrupt_exc.value.code, "ERR-STAGE-PRECONDITION-FAILED")

        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            first = calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            tampered = dict(first)
            tampered["policy"] = dict(first["policy"], pass_threshold=0.10)
            (aaf / "coverage-ledger.json").write_text(json.dumps(tampered), encoding="utf-8")
            with pytest.raises(PipelineError) as tamper_exc:
                calculate_coverage(aaf, inventory, units, demands, ledger, run_id="run-001")
            self.assertEqual(tamper_exc.value.code, "ERR-STAGE-PRECONDITION-FAILED")
            self.assertIn("coverage policy changed mid-run", tamper_exc.value.message)

    def test_execute_harvest_persists_denominators_and_refuses_mid_run_policy_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "docs").mkdir()
            (ws / "docs" / "orders.md").write_text(
                "# Orders\n\nThe orders service SHALL accept new orders.\n",
                encoding="utf-8",
            )
            service = Stage1HarvestService(ws)
            first = service.execute_harvest(
                candidate_contexts=["orders"],
                source_inventory=[{"path": "docs/orders.md", "rel_path": "docs/orders.md", "disposition": "included"}],
            )
            self.assertEqual(first["status"], "HARVESTED")
            on_disk = json.loads((ws / ".aaf" / "coverage-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(set(on_disk["denominators"]), self._EXPECTED_CRITERIA)
            self.assertTrue(on_disk["policy_digest"])
            self.assertTrue(all(v == "not_applicable" for v in on_disk["demand_states"].values()))

            with patch.object(stage1_coverage, "FORMULA_VERSION", "aaf-coverage-formulas/v2"):
                with pytest.raises(PipelineError) as exc_info:
                    service.execute_harvest(
                        candidate_contexts=["orders"],
                        source_inventory=[
                            {"path": "docs/orders.md", "rel_path": "docs/orders.md", "disposition": "included"}
                        ],
                    )
            self.assertEqual(exc_info.value.code, "ERR-STAGE-PRECONDITION-FAILED")
            self.assertIn("coverage policy changed mid-run", exc_info.value.message)


class Dp01RoleConsistencyTests(unittest.TestCase):
    """S25.20: which unparsed file can leave an absence unestablished follows the role DP-01 declares."""

    _STRUCTURAL = {"source", "schema", "markup", "document", "infrastructure_code"}
    _NON_STRUCTURAL = {"manifest", "script", "template"}

    def test_could_carry_structure_agrees_with_every_dp01_role(self) -> None:
        vocabulary = app_ports.get_contract_repo().load_file("dp/DP-01.yml")["fact_vocabulary"]
        entries = [(f"src/{name}", e["role"]) for name, e in vocabulary["names"].items()]
        entries += [(f"src/file{suffix}", e["role"]) for suffix, e in vocabulary["suffixes"].items()]
        self.assertTrue(any(role in self._NON_STRUCTURAL for _, role in entries))
        for path, role in entries:
            with self.subTest(path=path, role=role):
                if role in self._STRUCTURAL:
                    self.assertTrue(stage1_coverage._could_carry_structure(path))
                elif role in self._NON_STRUCTURAL:
                    self.assertFalse(stage1_coverage._could_carry_structure(path))

    def test_unclassified_lockfiles_assets_and_binaries_stay_non_structural(self) -> None:
        for path in ("yarn.lock", "poetry.lock", "logo.png", "app.jar", "style.css"):
            self.assertFalse(stage1_coverage._could_carry_structure(path), path)


if __name__ == "__main__":
    unittest.main()
