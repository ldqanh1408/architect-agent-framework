"""K1: a code-only project's ledger carries anchored ``structural`` clauses, and Stage 4 verifies every anchor."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage1_anchors import anchor_rehashes, structural_clauses
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService, SuPartitioner
from tests import test_stages_0_to_4 as _stages

_SQL = "CREATE TABLE orders (\n  id INTEGER PRIMARY KEY,\n  status TEXT\n);\n"
_SPEC_MD = "# Orders\n\nOrders are placed by customers.\n\n## Lifecycle\n\n```sql\n" + _SQL + "```\n"


def _resign(ledger_path: Path, ledger: dict) -> None:
    unsigned = {k: v for k, v in ledger.items() if k not in ("ledger_signature", "ledger_sha256")}
    canonical = json.dumps(unsigned, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    ledger["ledger_sha256"] = digest
    ledger["ledger_signature"] = KeyProvider.get_run_key().sign(f"aaf-canonical-ledger/v1|{digest}")
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")


class StructuralClauseTests(unittest.TestCase):
    def test_code_only_project_yields_anchored_structural_clauses(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "schema.sql").write_text(_SQL, encoding="utf-8")
            Stage1HarvestService(workspace_root=ws).execute_harvest(
                candidate_contexts=["schema"], run_id="run-k1", source_inventory=[{"rel_path": "schema.sql"}]
            )
            ledger = json.loads((ws / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
            structural = [c for c in ledger["clauses"] if c.get("kind") == "structural"]
            self.assertTrue(structural)
            self.assertEqual(structural[0]["fact_kind"], "table")
            self.assertEqual(structural[0]["summary"], "CREATE TABLE orders (")
            for clause in structural:
                self.assertTrue(clause["source_unit_ids"])
                self.assertTrue(all(anchor_rehashes(ws, a) for a in clause["anchors"]))

    def test_anchor_rehashes_rejects_wrong_digest_and_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "a.sql").write_text(_SQL, encoding="utf-8")
            good = hashlib.sha256(b"CREATE TABLE orders (").hexdigest()
            self.assertTrue(anchor_rehashes(ws, {"file": "a.sql", "line_start": 1, "line_end": 1, "sha256": good}))
            self.assertFalse(anchor_rehashes(ws, {"file": "a.sql", "line_start": 1, "line_end": 1, "sha256": "0" * 64}))
            self.assertFalse(anchor_rehashes(ws, {"file": "a.sql", "line_start": 1, "line_end": 99, "sha256": good}))
            self.assertFalse(anchor_rehashes(ws, {"file": "../a.sql", "line_start": 1, "line_end": 1, "sha256": good}))
            self.assertFalse(anchor_rehashes(ws, {"file": "a.sql", "line_start": 1, "line_end": 1}))

    def test_headings_and_code_fences_never_become_structural_clauses(self) -> None:
        # S25.10: a structural clause carries a decided fact (an item with a token); containers carry none.
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "spec.md").write_text(_SPEC_MD, encoding="utf-8")
            units = SuPartitioner(ws).partition_document("spec.md", _SPEC_MD, "tier1_authority")
            kinds = {item["kind"] for u in units for item in u.structure}
            self.assertTrue({"heading", "code_fence", "table"} <= kinds)
            unanchored: list[dict] = []
            clauses, _ = structural_clauses(ws, "orders", units, 1, unanchored)
            self.assertEqual([(c["fact_kind"], c["name"]) for c in clauses], [("table", "orders")])
            self.assertEqual(unanchored, [])

    def test_tokenless_undecided_free_item_is_not_a_structural_clause(self) -> None:
        line = "data class Money(val amount: Long)"
        digest = hashlib.sha256(line.encode("utf-8")).hexdigest()

        def item(kind: str, tokens: list[str]) -> dict:
            return {
                "kind": kind,
                "name": "Money",
                "file": "Money.kt",
                "line_start": 1,
                "line_end": 1,
                "sha256": digest,
                "tokens": tokens,
                "members": [],
                "undecided_reason": "",
            }

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "Money.kt").write_text(line + "\n", encoding="utf-8")
            unit = SimpleNamespace(
                unit_id="SU-0001", content=line, structure=[item("type", []), item("entity", ["domain_entity"])]
            )
            unanchored: list[dict] = []
            clauses, counter = structural_clauses(ws, "money", [unit], 1, unanchored)
            self.assertEqual([(c["fact_kind"], c["name"]) for c in clauses], [("entity", "Money")])
            self.assertEqual(counter, 2)
            self.assertEqual(unanchored, [])


class Stage4LedgerAnchorTests(unittest.TestCase):
    def _case(self, mutate) -> list[str]:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            verifier = _stages.TestStages0To4("test_stage0_probe_source_scan")._materialize_verified_workspace(ws)
            path = ws / ".aaf" / "canonical-architecture-ledger.json"
            ledger = json.loads(path.read_text(encoding="utf-8"))
            mutate(ledger)
            _resign(path, ledger)
            report = verifier.verify_dag()
            self.assertEqual(report.status, "FAIL")
            return list(report.violations)

    def test_empty_ledger_fails(self) -> None:
        def mutate(ledger: dict) -> None:
            ledger["clauses"] = []
            ledger["normative_clauses"] = []

        self.assertTrue(any("non-empty source-backed clauses" in v for v in self._case(mutate)))

    def test_tampered_clause_anchor_sha_fails(self) -> None:
        def mutate(ledger: dict) -> None:
            ledger["clauses"][0]["anchors"] = [{**ledger["clauses"][0]["anchors"][0], "sha256": "0" * 64}]
            ledger["normative_clauses"] = ledger["clauses"]

        self.assertTrue(any("does not re-hash" in v for v in self._case(mutate)))

    def test_unanchored_clause_fails(self) -> None:
        def mutate(ledger: dict) -> None:
            ledger["clauses"][0]["anchors"] = []
            ledger["normative_clauses"] = ledger["clauses"]

        self.assertTrue(any("no line-range anchor" in v for v in self._case(mutate)))

    def test_tampered_module_anchor_fails(self) -> None:
        def mutate(ledger: dict) -> None:
            module = next(iter(ledger["modules"].values()))
            module["anchors"] = [{**module["anchors"][0], "sha256": "f" * 64}]

        self.assertTrue(any("module" in v and "does not re-hash" in v for v in self._case(mutate)))


if __name__ == "__main__":
    unittest.main()
