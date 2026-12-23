"""Tests for P06-30: drift detection, generated outputs exclusion, transitive page-lineage impact, and re-harvest signal."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import architect_framework  # noqa: F401
from architect_framework.application.change.drift import detect_drift, drifted_paths
from architect_framework.application.change.generated import generated_outputs
from architect_framework.application.change.impact import compute_impact
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import StateCorruptError


def _clause(clause_id: str, source: str, context: str = "orders") -> dict:
    return {"clause_id": clause_id, "context_slug": context, "summary": clause_id, "anchors": [{"file": source}]}


def _init_workspace(*, with_preview: bool = True, snapshot_only: bool = False) -> Path:
    root = Path(tempfile.mkdtemp())
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("a source\n", encoding="utf-8")
    (root / "docs" / "b.md").write_text("b source\n", encoding="utf-8")
    (root / "docs" / "c.md").write_text("c source\n", encoding="utf-8")
    layout = layout_for(root)
    layout.aaf_dir.mkdir(parents=True, exist_ok=True)
    scan = SourceInventoryScanner(root).scan()
    if not snapshot_only:
        layout.path("source_inventory").write_text(json.dumps(scan), encoding="utf-8")
    layout.path("source_snapshot").write_text(
        json.dumps(
            {
                "schema_version": "aaf-source-snapshot/v2",
                "snapshot_sha256": scan["source_snapshot_sha256"],
                "source_count": scan["source_count"],
                "sources": scan["files"],
            }
        ),
        encoding="utf-8",
    )
    if with_preview:
        (root / "architecture").mkdir()
        pages = {
            "architecture/p1.md": "# p1\nFR-A1\n",
            "architecture/p2.md": "# p2\nNo direct clause.\n",
            "architecture/p3.md": "# p3\nDepends on [P2](p2.md).\n",
            "architecture/p4.md": "# p4\nDownstream summary.\n",
            "architecture/p5.md": "# p5\nFR-B1\n",
        }
        for rel, body in pages.items():
            (root / rel).write_text(body, encoding="utf-8")
        nodes = [
            {"path": "architecture/p1.md", "context": "orders"},
            {"path": "architecture/p2.md", "context": "orders"},
            {"path": "architecture/p3.md", "context": "orders"},
            {"path": "architecture/p4.md", "context": "orders", "depends_on": ["architecture/p3.md"]},
            {"path": "architecture/p5.md", "context": "orders"},
        ]
        layout.path("tree_preview").write_text(json.dumps({"digest": "plan-1", "nodes": nodes}), encoding="utf-8")
        layout.path("canonical_ledger").write_text(
            json.dumps({"normative_clauses": [_clause("FR-A1", "docs/a.md"), _clause("FR-B1", "docs/b.md")]}),
            encoding="utf-8",
        )
    return root


class DriftImpactTests(unittest.TestCase):
    def test_runtime_written_paths_never_drift(self) -> None:
        root = _init_workspace(with_preview=False)
        layout = layout_for(root)
        # Even before tree-preview.json exists, artifact roots, control dirs, and generated_files are non-source.
        (root / "architecture").mkdir(exist_ok=True)
        (root / "architecture" / "draft.md").write_text("# draft\n", encoding="utf-8")
        (root / "architecture" / "RUN-REPORT.md").write_text("# report\n", encoding="utf-8")
        (root / ".v32-implementation").mkdir(exist_ok=True)
        (root / ".v32-implementation" / "gate.md").write_text("gate\n", encoding="utf-8")
        (root / "COMPLETION-STATUS.md").write_text("done\n", encoding="utf-8")
        (root / ".aaf-legacy-v4").mkdir(exist_ok=True)
        (root / ".aaf-legacy-v4" / "old.json").write_text("{}\n", encoding="utf-8")
        (root / "architecture_notes").mkdir(exist_ok=True)
        (root / "architecture_notes" / "spec.md").write_text("user note\n", encoding="utf-8")

        # Simulate a baseline that mistakenly included runtime-written paths.
        inv = json.loads(layout.path("source_inventory").read_text(encoding="utf-8"))
        inv["files"].append({"rel_path": ".v32-implementation/gate.md", "sha256": "stale"})
        inv["files"].append({"rel_path": ".aaf/events.jsonl", "sha256": "stale"})
        layout.path("source_inventory").write_text(json.dumps(inv), encoding="utf-8")
        snap = json.loads(layout.path("source_snapshot").read_text(encoding="utf-8"))
        snap["sources"] = inv["files"]
        layout.path("source_snapshot").write_text(json.dumps(snap), encoding="utf-8")

        generated = generated_outputs(root)
        for runtime_path in (
            "architecture/draft.md",
            "architecture\\draft.md",
            "architecture/RUN-REPORT.md",
            ".v32-implementation/gate.md",
            "COMPLETION-STATUS.md",
            "./COMPLETION-STATUS.md",
            ".aaf/events.jsonl",
            ".aaf-legacy-v4/old.json",
        ):
            self.assertIn(runtime_path, generated, runtime_path)
        self.assertNotIn("docs/a.md", generated)
        self.assertNotIn("architecture_notes/spec.md", generated)

        drift = detect_drift(root)
        self.assertEqual(drift["status"], "DRIFT")
        self.assertEqual([a["path"] for a in drift["added"]], ["architecture_notes/spec.md"])
        self.assertEqual(drift["changed"], [])
        self.assertEqual(drift["removed"], [])

    def test_detect_drift_snapshot_baseline_and_ignore_rules(self) -> None:
        root = Path(tempfile.mkdtemp())
        (root / ".gitignore").write_text("*.log\ndrafts/\n!important.log\n", encoding="utf-8")
        (root / "docs").mkdir()
        (root / "docs" / "a.md").write_text("a\n", encoding="utf-8")
        (root / "docs" / "b.md").write_text("b\n", encoding="utf-8")
        (root / "important.log").write_text("kept\n", encoding="utf-8")
        (root / "debug.log").write_text("ignored\n", encoding="utf-8")
        (root / "drafts").mkdir()
        (root / "drafts" / "wip.md").write_text("wip\n", encoding="utf-8")
        (root / "node_modules" / "pkg").mkdir(parents=True)
        (root / "node_modules" / "pkg" / "index.js").write_text("module\n", encoding="utf-8")
        (root / "package-lock.json").write_text("{}\n", encoding="utf-8")
        (root / ".env").write_text("SECRET=1\n", encoding="utf-8")

        layout = layout_for(root)
        layout.aaf_dir.mkdir(parents=True, exist_ok=True)
        scan = SourceInventoryScanner(root).scan()
        # Snapshot-only baseline (source_inventory absent) still serves as baseline (S08.4).
        layout.path("source_snapshot").write_text(
            json.dumps(
                {
                    "schema_version": "aaf-source-snapshot/v2",
                    "snapshot_sha256": scan["source_snapshot_sha256"],
                    "source_count": scan["source_count"],
                    "sources": scan["files"],
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(detect_drift(root)["status"], "NO_DRIFT")

        (root / "docs" / "a.md").write_text("a modified\n", encoding="utf-8")
        (root / "docs" / "b.md").unlink()
        (root / "docs" / "d.md").write_text("d added\n", encoding="utf-8")
        (root / "extra.log").write_text("ignored added\n", encoding="utf-8")
        (root / "drafts" / "wip2.md").write_text("ignored dir added\n", encoding="utf-8")
        (root / "yarn.lock").write_text("lock\n", encoding="utf-8")
        (root / "secrets.json").write_text("{}\n", encoding="utf-8")

        report = detect_drift(root)
        self.assertEqual(report["status"], "DRIFT")
        self.assertEqual([c["path"] for c in report["changed"]], ["docs/a.md"])
        self.assertEqual([a["path"] for a in report["added"]], ["docs/d.md"])
        self.assertEqual([r["path"] for r in report["removed"]], ["docs/b.md"])
        self.assertEqual(drifted_paths(report), ["docs/a.md", "docs/b.md", "docs/d.md"])

        layout.path("source_snapshot").write_text("{not-json", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx:
            detect_drift(root)
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

    def test_compute_impact_closes_transitively_over_page_lineage(self) -> None:
        root = _init_workspace(with_preview=True)
        layout = layout_for(root)
        # Add a mutual link cycle p2 <-> p3 alongside page-lineage.json dependency p2 -> p1 and tree-preview p4 -> p3.
        (root / "architecture" / "p2.md").write_text("# p2\nSee [P3](p3.md#top).\n", encoding="utf-8")
        layout.path("page_lineage").write_text(
            json.dumps(
                {
                    "schema_version": "aaf-page-lineage/v1",
                    "pages": {
                        "architecture/p1.md": {"digest": "d1", "sources": {}, "clauses": {}},
                        "architecture/p2.md": {
                            "digest": "d2",
                            "sources": {},
                            "clauses": {},
                            "depends_on": ["architecture/p1.md"],
                        },
                        "architecture/p5.md": {"digest": "d5", "sources": {}, "clauses": {}},
                    },
                }
            ),
            encoding="utf-8",
        )
        (root / "docs" / "a.md").write_text("a changed\n", encoding="utf-8")
        drift = detect_drift(root)
        impact = compute_impact(root, drift)
        self.assertEqual(impact["obligations"], ["FR-A1"])
        self.assertEqual(
            impact["pages"],
            ["architecture/p1.md", "architecture/p2.md", "architecture/p3.md", "architecture/p4.md"],
        )
        self.assertEqual(impact["tasks"], impact["pages"])
        self.assertEqual(impact["unaffected_pages"], ["architecture/p5.md"])
        self.assertEqual(impact["unmapped"], [])
        self.assertFalse(impact["reharvest_required"])
        self.assertEqual(impact["reopen_target"], "STAGE3_WAVE_AUTHORING")

        # Also verify whitebox_of in tree_preview and lineage-only (no tree_preview) closure with dependents.
        preview = json.loads(layout.path("tree_preview").read_text(encoding="utf-8"))
        preview["nodes"].append({"path": "architecture/p6.md", "context": "orders", "whitebox_of": "architecture/p4.md"})
        (root / "architecture" / "p6.md").write_text("# p6\nWhitebox view.\n", encoding="utf-8")
        layout.path("tree_preview").write_text(json.dumps(preview), encoding="utf-8")
        with_wb = compute_impact(root, drift)
        self.assertIn("architecture/p6.md", with_wb["pages"])

        layout.path("tree_preview").unlink()
        layout.path("page_lineage").write_text(
            json.dumps(
                {
                    "schema_version": "aaf-page-lineage/v1",
                    "pages": {
                        "architecture/p1.md": {"digest": "d1", "dependents": ["architecture/p2.md"]},
                        "architecture/p2.md": {"digest": "d2"},
                        "architecture/p5.md": {"digest": "d5"},
                    },
                }
            ),
            encoding="utf-8",
        )
        lineage_only = compute_impact(root, drift)
        self.assertEqual(lineage_only["pages"], ["architecture/p1.md", "architecture/p2.md"])
        self.assertEqual(lineage_only["unaffected_pages"], ["architecture/p5.md"])

    def test_added_source_without_anchor_requests_reharvest(self) -> None:
        root = _init_workspace(with_preview=True)
        (root / "docs" / "new_req.md").write_text("New unharvested requirement.\n", encoding="utf-8")
        added_only = compute_impact(root, detect_drift(root))
        self.assertEqual(added_only["obligations"], [])
        self.assertEqual(added_only["pages"], [])
        self.assertEqual(added_only["unmapped"], ["docs/new_req.md"])
        self.assertTrue(added_only["reharvest_required"])
        self.assertEqual(added_only["reopen_target"], "STAGE1_HARVESTING")

        # Removing the added file and modifying an existing unanchored file is unmapped, not an added source.
        (root / "docs" / "new_req.md").unlink()
        (root / "docs" / "c.md").write_text("c edited\n", encoding="utf-8")
        modified_unanchored = compute_impact(root, detect_drift(root))
        self.assertEqual(modified_unanchored["unmapped"], ["docs/c.md"])
        self.assertFalse(modified_unanchored["reharvest_required"])
        self.assertIsNone(modified_unanchored["reopen_target"])

        # Adding an unanchored source alongside a modified anchored source still requests STAGE1_HARVESTING.
        (root / "docs" / "c.md").write_text("c source\n", encoding="utf-8")
        (root / "docs" / "a.md").write_text("a modified\n", encoding="utf-8")
        (root / "docs" / "new_req.md").write_text("New unharvested requirement.\n", encoding="utf-8")
        combined = compute_impact(root, detect_drift(root))
        self.assertEqual(combined["obligations"], ["FR-A1"])
        self.assertEqual(combined["pages"], ["architecture/p1.md"])
        self.assertEqual(combined["unmapped"], ["docs/new_req.md"])
        self.assertTrue(combined["reharvest_required"])
        self.assertEqual(combined["reopen_target"], "STAGE1_HARVESTING")

    def test_impact_fails_closed_on_corrupt_lineage_or_preview(self) -> None:
        root = _init_workspace(with_preview=True)
        layout = layout_for(root)
        drift = {"status": "NO_DRIFT", "changed": [], "added": [], "removed": []}
        layout.path("page_lineage").write_text("{corrupt", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx_lin:
            compute_impact(root, drift)
        self.assertEqual(ctx_lin.exception.code, "ERR-STATE-CORRUPT")

        layout.path("page_lineage").unlink()
        layout.path("tree_preview").write_text("{corrupt", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx_prev:
            compute_impact(root, drift)
        self.assertEqual(ctx_prev.exception.code, "ERR-STATE-CORRUPT")


if __name__ == "__main__":
    unittest.main()
