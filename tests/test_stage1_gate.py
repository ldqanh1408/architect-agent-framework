"""Honest Stage 1 gate (D-07, task M1-05): not-applicable criteria, independent audit job, no self-audit."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.stages.stage1_audit import Stage1Audit
from architect_framework.application.stages.stage1_harvest import SourceUnit, Stage1HarvestService
from architect_framework.infrastructure.contracts.repository import ContractRepository

ROOT = Path(__file__).resolve().parent.parent
TEXT = "The orders service SHALL accept new orders from customers."


def _unit(uid: str = "su-1", content: str = TEXT) -> SourceUnit:
    return SourceUnit(
        uid,
        "docs/orders.md",
        "prose_block",
        "Orders",
        1,
        2,
        content,
        hashlib.sha256(content.encode()).hexdigest(),
        "tier1_authority",
        [],
    )


def _clause(cid: str = "FR-1", unit: str = "su-1", summary: str = TEXT) -> dict[str, Any]:
    return {"clause_id": cid, "summary": summary, "source_unit_ids": [unit]}


class CoverageNotApplicableTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.service = Stage1HarvestService(Path(self._tmp.name))

    def _coverage(self, units: list[SourceUnit], clauses: list[dict[str, Any]], demands: int = 0) -> dict[str, Any]:
        inventory = {"files": [{"disposition": "included"}]}
        ledger = {"normative_clauses": clauses, "modules": {}}
        return self.service.calculate_coverage(inventory, units, [], ledger) if not demands else {}

    def test_a_zero_denominator_is_not_applicable_and_does_not_fail_the_gate(self) -> None:
        coverage = self._coverage([_unit()], [])
        for key in (
            "C3_evidence_anchoring",
            "C4_identifier_reconciliation",
            "C5_demand_satisfaction",
            "C6_traceability",
        ):
            metric = coverage["metrics"][key]
            self.assertEqual((metric["status"], metric["score"]), ("NOT_APPLICABLE", None), key)
        self.assertEqual(coverage["metrics"]["C1_source_role_coverage"]["status"], "SCORED")
        self.assertEqual(coverage["status"], "PASS")

    def test_an_applicable_metric_below_the_threshold_still_fails(self) -> None:
        coverage = self._coverage([_unit()], [_clause(unit="missing")])
        self.assertEqual(coverage["metrics"]["C3_evidence_anchoring"]["score"], 1.0)
        unanchored = self.service.calculate_coverage(
            {"files": [{"disposition": "included"}]},
            [_unit()],
            [],
            {"normative_clauses": [{"clause_id": "FR-1", "source_unit_ids": []}], "modules": {}},
        )
        self.assertEqual(unanchored["metrics"]["C3_evidence_anchoring"]["score"], 0.0)
        self.assertEqual(unanchored["status"], "NEEDS_IMPROVEMENT")

    def test_nothing_applicable_is_not_a_pass(self) -> None:
        coverage = self.service.calculate_coverage({"files": []}, [], [], {"normative_clauses": [], "modules": {}})
        self.assertEqual(coverage["status"], "NOT_APPLICABLE")


class AuditJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.aaf = self.root / ".aaf"
        self.aaf.mkdir()
        self.repo = ContractRepository(ROOT)
        self.audit = Stage1Audit(self.root, self.aaf, contracts_repo=self.repo)

    def _write(self, units: list[SourceUnit], clauses: list[dict[str, Any]]) -> str:
        (self.aaf / "source-units.json").write_text(json.dumps([u.to_dict() for u in units]), encoding="utf-8")
        ledger = {"normative_clauses": clauses}
        (self.aaf / "canonical-architecture-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        return self.audit.ledger_sha256()

    def _report(self, **overrides: Any) -> dict[str, Any]:
        report = {
            "schema_version": "HarvestAuditReport/v1",
            "status": "PASS",
            "audit_sample_units": ["su-1"],
            "sampled_claims_count": 1,
            "verified_claims_count": 1,
            "disagreements": [],
            "precision": 1.0,
            "recall": 1.0,
        }
        report.update(overrides)
        return report

    def test_the_job_comes_from_the_task_contract_and_names_a_different_auditor(self) -> None:
        self._write([_unit()], [_clause()])
        job = self.audit.job()
        self.assertEqual(job["job_id"], "audit:harvest")
        self.assertEqual(job["stage"], "stage1")
        self.assertIn("independent", job["prompt"])
        self.assertEqual(job["output_schema"], "contracts/schemas/tasks/harvest.audit.v1.json")
        self.assertNotEqual(job["target_agent"], self.audit.harvester_agent())

    def test_a_valid_independent_report_is_accepted_and_bound_to_the_ledger(self) -> None:
        digest = self._write([_unit()], [_clause()])
        result = self.audit.accept("audit:harvest", "harvest-auditor-agent", self._report())
        self.assertEqual(result["audit_passed"], True)
        saved = json.loads((self.aaf / "harvest-audit-report.json").read_text(encoding="utf-8"))
        self.assertEqual(
            (saved["independent"], saved["ledger_sha256"], saved["job_id"]), (True, digest, "audit:harvest")
        )
        self.assertEqual(self.audit.state()["status"], "ACCEPTED")

    def test_no_report_means_the_audit_is_absent_not_failed(self) -> None:
        self._write([_unit()], [_clause()])
        self.assertEqual(self.audit.state()["status"], "ABSENT")

    def test_a_changed_ledger_makes_an_earlier_report_stale(self) -> None:
        self._write([_unit()], [_clause()])
        self.audit.accept("audit:harvest", "harvest-auditor-agent", self._report())
        self._write([_unit()], [_clause(), _clause("FR-2")])
        self.assertEqual(self.audit.state()["status"], "ABSENT")

    def test_the_harvester_cannot_audit_itself(self) -> None:
        self._write([_unit()], [_clause()])
        result = self.audit.accept("audit:harvest", self.audit.harvester_agent(), self._report())
        self.assertFalse(result["audit_passed"])
        self.assertIn("author", " ".join(result["problems"]))

    def test_an_audit_that_sampled_nothing_while_units_exist_is_a_defect(self) -> None:
        self._write([_unit()], [_clause()])
        result = self.audit.accept(
            "audit:harvest",
            "harvest-auditor-agent",
            self._report(audit_sample_units=[], sampled_claims_count=0, verified_claims_count=0),
        )
        self.assertFalse(result["audit_passed"])
        self.assertIn("sampled nothing", " ".join(result["problems"]))

    def test_a_sample_that_names_unknown_units_is_rejected(self) -> None:
        self._write([_unit()], [_clause()])
        result = self.audit.accept("audit:harvest", "harvest-auditor-agent", self._report(audit_sample_units=["ghost"]))
        self.assertFalse(result["audit_passed"])

    def test_an_auditor_cannot_understate_what_the_server_recomputes(self) -> None:
        self._write([_unit()], [_clause(summary="This sentence is not in the source unit at all.")])
        result = self.audit.accept("audit:harvest", "harvest-auditor-agent", self._report())
        self.assertFalse(result["audit_passed"])
        self.assertIn("understated", " ".join(result["problems"]))

    def test_an_honest_reject_report_is_recorded_as_failed(self) -> None:
        self._write([_unit()], [_clause(summary="Not in the unit.")])
        report = self._report(
            status="REJECT", verified_claims_count=0, disagreements=[{"claim_id": "FR-1", "reason": "not in source"}]
        )
        result = self.audit.accept("audit:harvest", "harvest-auditor-agent", report)
        self.assertFalse(result["audit_passed"])
        self.assertEqual(
            json.loads((self.aaf / "harvest-audit-report.json").read_text(encoding="utf-8"))["audit_passed"], False
        )

    def test_a_report_that_does_not_match_the_schema_is_rejected(self) -> None:
        self._write([_unit()], [_clause()])
        result = self.audit.accept("audit:harvest", "harvest-auditor-agent", {"status": "PASS"})
        self.assertFalse(result["audit_passed"])
        self.assertTrue(any(p.startswith("schema") for p in result["problems"]))

    def test_the_disagreement_threshold_is_read_from_the_contract(self) -> None:
        task = self.repo.load_file("tasks/harvest.audit/task.yml")
        self.assertIn("max_disagreement_rate", task["limits"])


if __name__ == "__main__":
    unittest.main()
