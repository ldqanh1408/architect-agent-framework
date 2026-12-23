"""Stage 1 evidence (task M2-07): anchored ledger entries, one coverage key set, a non-zero audit sample."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage1_audit import Stage1Audit
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService

ORDERS = (
    "# Orders\n\nThe orders service SHALL accept new orders from customers.\n"
    "The orders service MUST reject an order without a customer.\n\n"
    "## Interface\n\n```yaml\nopenapi: 3.0.0\ninfo: {title: Orders, version: 1.0.0}\npaths:\n"
    "  /orders:\n    post: {summary: Create an order}\n    get: {summary: List orders}\n```\n\n"
    "## Data\n\n```sql\nCREATE TABLE orders (id int, customer text);\n```\n"
)
ANCHOR_KEYS = {"file", "line_start", "line_end", "sha256"}


class Stage1EvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        self.service = Stage1HarvestService(self.root)
        inventory = {"files": [{"path": "docs/orders.md", "rel_path": "docs/orders.md", "disposition": "included"}]}
        self.inventory = inventory
        self.units = self.service.partition_inventory(inventory)
        self.ledger = self.service.merge_canonical_ledger(["orders"], self.units)

    def _assert_anchor_points_at_source(self, anchor: dict) -> None:
        self.assertEqual(set(anchor), ANCHOR_KEYS)
        lines = (self.root / anchor["file"]).read_text(encoding="utf-8").splitlines()
        exact = "\n".join(lines[anchor["line_start"] - 1 : anchor["line_end"]])
        self.assertEqual(hashlib.sha256(exact.encode("utf-8")).hexdigest(), anchor["sha256"])

    def test_every_clause_carries_anchors_that_match_the_file(self) -> None:
        self.assertTrue(self.ledger["clauses"])
        for clause in self.ledger["clauses"]:
            self.assertTrue(clause["anchors"])
            for anchor in clause["anchors"]:
                self._assert_anchor_points_at_source(anchor)
            line = (self.root / clause["anchors"][0]["file"]).read_text(encoding="utf-8").splitlines()
            self.assertIn(clause["summary"], line[clause["anchors"][0]["line_start"] - 1])

    def test_tables_and_modules_carry_anchors_that_match_the_file(self) -> None:
        self.assertTrue(self.ledger["tables"])
        entries = list(self.ledger["tables"]) + list(self.ledger["modules"].values())
        for entry in entries:
            self.assertTrue(entry["anchors"])
            for anchor in entry["anchors"]:
                self._assert_anchor_points_at_source(anchor)
        table_anchor = self.ledger["tables"][0]["anchors"][0]
        self.assertIn(
            "CREATE TABLE",
            (self.root / table_anchor["file"]).read_text(encoding="utf-8").splitlines()[table_anchor["line_start"] - 1],
        )

    def test_endpoint_and_state_entries_are_anchored(self) -> None:
        module = self.ledger["modules"]["orders"]
        self.assertTrue(module["endpoints"])
        self.assertTrue(module["endpoint_anchors"])
        for anchors in module["endpoint_anchors"].values():
            self.assertTrue(anchors)
            for anchor in anchors:
                self._assert_anchor_points_at_source(anchor)

    def test_an_unanchored_module_is_reported_not_emitted(self) -> None:
        ledger = self.service.merge_canonical_ledger(["orders", "ghost"], self.units)
        self.assertNotIn("ghost", ledger["modules"])
        self.assertIn("ghost", [u["name"] for u in ledger["unanchored"]])

    def test_coverage_ledger_has_one_key_set(self) -> None:
        coverage = self.service.calculate_coverage(self.inventory, self.units, [], self.ledger)
        keys = set(coverage["metrics"])
        self.assertEqual(
            keys,
            {
                "C1_source_role_coverage",
                "C2_source_unit_disposition",
                "C3_evidence_anchoring",
                "C4_identifier_reconciliation",
                "C5_demand_satisfaction",
                "C6_traceability",
                # P06-57 (S25.20 section 3.5): unparsed files are counted per DP-01 language beside the scores.
                "unparsed_by_language",
            },
        )
        on_disk = json.loads((self.root / ".aaf" / "coverage-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(set(on_disk["metrics"]), keys)


class Stage1AuditSampleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        self.service = Stage1HarvestService(self.root)
        inventory = {"files": [{"path": "docs/orders.md", "rel_path": "docs/orders.md", "disposition": "included"}]}
        self.units = self.service.partition_inventory(inventory)
        self.ledger = self.service.merge_canonical_ledger(["orders"], self.units)
        self.audit = Stage1Audit(self.root, self.root / ".aaf", contracts_repo=self.service.contracts_repo)

    def _payload(self, sample: list[str], disagreements: list[dict]) -> dict:
        return {
            "schema_version": "HarvestAuditReport/v1",
            "status": "PASS",
            "audit_sample_units": sample,
            "sampled_claims_count": 2,
            "verified_claims_count": 2,
            "disagreements": disagreements,
            "precision": 1.0,
            "recall": 1.0,
        }

    def test_an_empty_sample_is_refused_while_units_exist(self) -> None:
        self.assertTrue(self.units)
        result = self.audit.accept("audit:harvest", "independent-auditor", self._payload([], []))
        self.assertFalse(result["saved"])
        self.assertIn("the audit sampled nothing while source units exist", result["problems"])

    def test_understated_disagreements_are_recomputed_by_the_server(self) -> None:
        units_file = self.root / ".aaf" / "source-units.json"
        data = json.loads(units_file.read_text(encoding="utf-8"))
        for u in data:
            u["content"] = "nothing here"
        units_file.write_text(json.dumps(data), encoding="utf-8")
        sample = [u["unit_id"] for u in data]
        result = self.audit.accept("audit:harvest", "independent-auditor", self._payload(sample, []))
        self.assertFalse(result["saved"])
        self.assertTrue(any("understated" in p for p in result["problems"]))


if __name__ == "__main__":
    unittest.main()
