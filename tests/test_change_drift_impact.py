"""Drift detection, impact set and receipt supersession (task M7-01, tier T1)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.change.drift import detect_drift
from architect_framework.application.change.impact import compute_impact
from architect_framework.application.change.recompute import supersede_receipt
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.workspace_layout import layout_for


def clause(clause_id: str, source: str, context: str = "orders") -> dict:
    return {"clause_id": clause_id, "context_slug": context, "summary": clause_id, "anchors": [{"file": source}]}


def workspace() -> Path:
    """Three sources (a, b, c); a and b carry obligations; four pages, each citing some of them."""
    root = Path(tempfile.mkdtemp())
    (root / "docs").mkdir()
    (root / "architecture").mkdir()
    for name in ("a", "b", "c"):
        (root / "docs" / f"{name}.md").write_text(f"{name} source\n", encoding="utf-8")
    layout = layout_for(root)
    layout.path("source_inventory").parent.mkdir(parents=True, exist_ok=True)
    layout.path("source_inventory").write_text(json.dumps(SourceInventoryScanner(root).scan()), encoding="utf-8")
    cites = {"p1": "FR-A1 FR-A2", "p2": "FR-A2", "p3": "FR-B1", "p4": "no obligations here"}
    for page, text in cites.items():
        (root / "architecture" / f"{page}.md").write_text(f"# {page}\n{text}\n", encoding="utf-8")
    nodes = [{"path": f"architecture/{p}.md", "context": "orders"} for p in cites]
    layout.path("tree_preview").write_text(json.dumps({"digest": "plan", "nodes": nodes}), encoding="utf-8")
    ledger = {
        "normative_clauses": [
            clause("FR-A1", "docs/a.md"),
            clause("FR-A2", "docs/a.md"),
            clause("FR-B1", "docs/b.md"),
        ]
    }
    layout.path("canonical_ledger").write_text(json.dumps(ledger), encoding="utf-8")
    return root


class DriftTests(unittest.TestCase):
    def test_an_unchanged_workspace_has_no_drift(self) -> None:
        report = detect_drift(workspace())
        self.assertEqual(report["status"], "NO_DRIFT")
        self.assertEqual((report["changed"], report["added"], report["removed"]), ([], [], []))

    def test_changed_added_and_removed_sources_are_reported_in_order(self) -> None:
        root = workspace()
        (root / "docs" / "b.md").write_text("b changed\n", encoding="utf-8")
        (root / "docs" / "a.md").write_text("a changed\n", encoding="utf-8")
        (root / "docs" / "c.md").unlink()
        (root / "docs" / "d.md").write_text("new\n", encoding="utf-8")
        report = detect_drift(root)
        self.assertEqual(report["status"], "DRIFT")
        self.assertEqual([c["path"] for c in report["changed"]], ["docs/a.md", "docs/b.md"])
        self.assertNotEqual(report["changed"][0]["before"], report["changed"][0]["after"])
        self.assertEqual([r["path"] for r in report["removed"]], ["docs/c.md"])
        self.assertEqual([r["path"] for r in report["added"]], ["docs/d.md"])
        self.assertEqual(report, detect_drift(root), "deterministic")

    def test_generated_outputs_are_not_sources(self) -> None:
        root = workspace()
        (root / "COMPLETION-STATUS.md").write_text("status\n", encoding="utf-8")
        (root / "architecture" / "p1.md").write_text("# rewritten page of the plan\n", encoding="utf-8")
        self.assertEqual(detect_drift(root)["status"], "NO_DRIFT")
        (root / "architecture" / "stray.md").write_text("# not in the plan\n", encoding="utf-8")
        self.assertEqual(detect_drift(root)["status"], "NO_DRIFT", "debris in the artifact roots is not a source")
        (root / "docs" / "stray.md").write_text("# a source\n", encoding="utf-8")
        self.assertEqual([a["path"] for a in detect_drift(root)["added"]], ["docs/stray.md"])

    def test_without_an_inventory_there_is_nothing_to_compare(self) -> None:
        self.assertEqual(detect_drift(Path(tempfile.mkdtemp()))["status"], "NO_BASELINE")


class ImpactTests(unittest.TestCase):
    def test_one_changed_source_impacts_only_the_obligations_pages_and_tasks_that_cite_it(self) -> None:
        root = workspace()
        (root / "docs" / "a.md").write_text("a changed\n", encoding="utf-8")
        impact = compute_impact(root, detect_drift(root))
        self.assertEqual(impact["obligations"], ["FR-A1", "FR-A2"])
        self.assertEqual(impact["pages"], ["architecture/p1.md", "architecture/p2.md"])
        self.assertEqual(impact["tasks"], impact["pages"])
        self.assertEqual(impact["unmapped"], [])
        self.assertLess(len(impact["pages"]), 4)

    def test_a_source_with_no_lineage_is_unmapped_never_ignored(self) -> None:
        root = workspace()
        (root / "docs" / "c.md").write_text("c changed\n", encoding="utf-8")
        (root / "docs" / "d.md").write_text("new\n", encoding="utf-8")
        impact = compute_impact(root, detect_drift(root))
        self.assertEqual((impact["obligations"], impact["pages"]), ([], []))
        self.assertEqual(impact["unmapped"], ["docs/c.md", "docs/d.md"])

    def test_a_removed_source_impacts_its_obligations(self) -> None:
        root = workspace()
        (root / "docs" / "b.md").unlink()
        impact = compute_impact(root, detect_drift(root))
        self.assertEqual((impact["obligations"], impact["pages"]), (["FR-B1"], ["architecture/p3.md"]))


class SupersedeTests(unittest.TestCase):
    def test_the_old_receipt_is_kept_and_marked_superseded(self) -> None:
        root = workspace()
        layout = layout_for(root)
        layout.path("completion_receipt").write_text(json.dumps({"receipt_id": "receipt-1"}), encoding="utf-8")
        supersede_receipt(root, "receipt-2")
        kept = json.loads(layout.path("receipts_dir").joinpath("receipt-1.json").read_text(encoding="utf-8"))
        self.assertEqual((kept["status"], kept["superseded_by"]), ("SUPERSEDED", "receipt-2"))
        self.assertEqual(kept["receipt"], {"receipt_id": "receipt-1"})

    def test_nothing_to_supersede_when_there_is_no_receipt(self) -> None:
        root = workspace()
        supersede_receipt(root, "receipt-1")
        self.assertFalse(layout_for(root).path("receipts_dir").exists())


if __name__ == "__main__":
    unittest.main()
