"""P07-12: Incremental vs full-recompute impact oracle tests over page lineage (SPEC_08 S08.5, SPEC_09 S09.7)."""

from __future__ import annotations

import json
import os
import posixpath
import random
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.change import impact as impact_mod
from architect_framework.application.change.drift import detect_drift
from architect_framework.application.change.impact import compute_impact
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError, SecurityError, StateCorruptError


def _rel_href(from_page: str, to_page: str) -> str:
    return posixpath.relpath(to_page, posixpath.dirname(from_page))


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _build_seeded_workspace(root: Path, seed: int) -> tuple[dict[str, Any], list[str], set[tuple[str, str, str]], set[tuple[str, str, str]], set[str]]:
    """Build a randomized workspace with sources, clauses, pages, page_lineage, tree_preview, and markdown links."""
    rng = random.Random(seed)
    layout = layout_for(root)
    layout.aaf_dir.mkdir(parents=True, exist_ok=True)

    n_sources = rng.randint(3, 7)
    source_paths = [
        f"docs/s{i}.md" if i % 2 == 0 else f"docs/sub/s{i}.md"
        for i in range(n_sources)
    ]
    for sp in source_paths:
        _write_text(root / sp, f"# {sp}\nseed={seed}\n")

    use_scanner = (seed % 50 == 0)
    if use_scanner:
        scan = SourceInventoryScanner(root).scan()
        _write_text(layout.path("source_inventory"), json.dumps(scan))

    n_clauses = rng.randint(2, 7)
    clauses: list[dict[str, Any]] = []
    for ci in range(n_clauses):
        cid = f"CL-{seed}-{ci}"
        k = rng.randint(0, min(3, n_sources))
        chosen = sorted(rng.sample(source_paths, k))
        clauses.append(
            {
                "clause_id": cid,
                "context_slug": f"ctx{ci % 2}",
                "summary": f"Clause {cid}",
                "anchors": [{"file": src} for src in chosen],
            }
        )
    _write_text(layout.path("canonical_ledger"), json.dumps({"normative_clauses": clauses}))

    n_pages = rng.randint(4, 12)
    all_pages = [
        f"architecture/p{i}.md" if i % 3 else f"architecture/domains/d{i % 2}/p{i}.md"
        for i in range(n_pages)
    ]
    # Optionally hold back one intermediate page from tree_preview while keeping it in page_lineage.
    removed_from_preview: set[str] = set()
    if n_pages >= 5 and rng.random() < 0.35:
        removed_from_preview.add(all_pages[rng.randrange(1, n_pages - 1)])
    planned_pages = [p for p in all_pages if p not in removed_from_preview]

    # Generate randomized DAG edges in topological order (consumer > source), plus optional reference cycles.
    old_edges: set[tuple[str, str, str]] = set()
    new_edges: set[tuple[str, str, str]] = set()
    page_cited: dict[str, list[str]] = {}
    page_links: dict[str, list[str]] = {p: [] for p in all_pages}

    preview_nodes: dict[str, dict[str, Any]] = {
        p: {"path": p, "context": f"ctx{idx % 2}"} for idx, p in enumerate(planned_pages)
    }
    lineage_pages: dict[str, dict[str, Any]] = {}
    top_deps: dict[str, list[str]] = {}
    lineage_edges: list[Any] = []

    for idx, p in enumerate(all_pages):
        cite_k = rng.randint(0, min(3, n_clauses))
        page_cited[p] = [c["clause_id"] for c in rng.sample(clauses, cite_k)]
        if p not in removed_from_preview or rng.random() < 0.7:
            lineage_pages[p] = {"digest": f"dig-{seed}-{idx}"}

    for i in range(n_pages):
        for j in range(i + 1, n_pages):
            if rng.random() >= 0.30:
                continue
            src, cons = all_pages[i], all_pages[j]
            in_old = rng.random() < 0.65
            in_new = rng.random() < 0.65
            if not (in_old or in_new):
                in_new = True
            if in_old:
                lineage_pages.setdefault(cons, {"digest": f"dig-{seed}-{j}"})
                lineage_pages.setdefault(src, {"digest": f"dig-{seed}-{i}"})
                channel = rng.choice(
                    ("depends_on", "dependencies", "parents", "dependents", "children", "whitebox_of", "links", "references", "derived_from", "top_deps", "edge_list", "edge_dict")
                )
                if channel in ("depends_on", "dependencies", "parents", "links", "references", "derived_from"):
                    lineage_pages[cons].setdefault(channel, []).append(src)
                    rel = "derived_from" if channel == "derived_from" else "references"
                elif channel == "whitebox_of":
                    lineage_pages[cons]["whitebox_of"] = src
                    rel = "whitebox_of"
                elif channel in ("dependents", "children"):
                    lineage_pages[src].setdefault(channel, []).append(cons)
                    rel = "dependents"
                elif channel == "top_deps":
                    top_deps.setdefault(cons, []).append(src)
                    rel = "depends_on"
                elif channel == "edge_list":
                    lineage_edges.append([cons, src, "depends_on"])
                    rel = "depends_on"
                else:
                    lineage_edges.append({"consumer": cons, "source": src, "relation": "references"})
                    rel = "references"
                old_edges.add((cons, src, rel))
            if in_new and cons in preview_nodes and src in preview_nodes:
                channel = rng.choice(("depends_on", "dependencies", "parents", "dependents", "children", "whitebox_of", "derived_from", "md_link"))
                if channel == "md_link":
                    page_links[cons].append(src)
                    rel = "references"
                elif channel in ("depends_on", "dependencies", "parents", "derived_from"):
                    preview_nodes[cons].setdefault(channel, []).append(src)
                    rel = channel
                elif channel == "whitebox_of":
                    preview_nodes[cons]["whitebox_of"] = src
                    rel = "whitebox_of"
                else:
                    preview_nodes[src].setdefault(channel, []).append(cons)
                    rel = "dependents"
                new_edges.add((cons, src, rel))

    # Optional non-derived_from reference cycle on disk or preview.
    if len(planned_pages) >= 3 and rng.random() < 0.25:
        a, b = rng.sample(planned_pages, 2)
        page_links[a].append(b)
        page_links[b].append(a)
        new_edges.add((a, b, "references"))
        new_edges.add((b, a, "references"))

    # Write page files on disk (occasionally leave one planned leaf unwritten).
    skip_disk = planned_pages[-1] if (len(planned_pages) >= 5 and rng.random() < 0.15) else None
    for p in all_pages:
        if p == skip_disk:
            continue
        cites_text = " ".join(page_cited[p])
        links_text = " ".join(
            f"[{Path(tgt).stem}]({_rel_href(p, tgt)}#sec)"
            for tgt in page_links[p]
            if tgt != skip_disk
        )
        _write_text(root / p, f"# {p}\n\n{cites_text}\n\n{links_text}\n")

    # Write tree_preview (or occasionally omit tree_preview when lineage covers all non-removed pages).
    if not removed_from_preview and all(p in lineage_pages for p in planned_pages) and not any(page_links.values()) and rng.random() < 0.25:
        pass
    else:
        _write_text(layout.path("tree_preview"), json.dumps({"digest": f"plan-{seed}", "nodes": list(preview_nodes.values())}))

    lineage_doc: dict[str, Any] = {"schema_version": "aaf-page-lineage/v1", "pages": lineage_pages}
    if top_deps:
        lineage_doc["dependencies"] = top_deps
    if lineage_edges:
        lineage_doc["edges"] = lineage_edges
    _write_text(layout.path("page_lineage"), json.dumps(lineage_doc))

    # Mutate sources to induce realistic drift: modified, removed, added (anchored or unanchored).
    changed_list: list[dict[str, Any]] = []
    removed_list: list[dict[str, Any]] = []
    added_list: list[dict[str, Any]] = []
    for sp in sorted(rng.sample(source_paths, rng.randint(1, min(3, len(source_paths))))):
        action = rng.choice(("modify", "modify", "remove"))
        if action == "modify":
            _write_text(root / sp, f"# {sp}\nmodified seed={seed}\n")
            changed_list.append({"path": sp, "before": "b", "after": "a"})
        else:
            (root / sp).unlink()
            removed_list.append({"path": sp, "before": "b"})
    if rng.random() < 0.4:
        extra_src = f"docs/added_{seed}.md"
        _write_text(root / extra_src, f"# added {seed}\n")
        added_list.append({"path": extra_src, "after": "a"})

    drift = detect_drift(root) if use_scanner else {
        "status": "DRIFT",
        "changed": changed_list,
        "added": added_list,
        "removed": removed_list,
    }
    changed_pages: list[str] = []
    if rng.random() < 0.3:
        changed_pages = sorted(rng.sample(planned_pages, rng.randint(1, min(2, len(planned_pages)))))
    changed_graph_subjects = set(rng.sample(all_pages, rng.randint(0, min(3, len(all_pages)))))
    return drift, changed_pages, old_edges, new_edges, changed_graph_subjects


class ImpactOracleTests(unittest.TestCase):
    def test_randomized_lineage_graphs_incremental_equals_full_for_200_seeds(self) -> None:
        """AC1: Randomized lineage graphs — incremental impact equals full recompute oracle for 200 seeds."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for seed in range(200):
                ws = base / f"ws_{seed}"
                drift, changed_pages, old_edges, new_edges, graph_changed = _build_seeded_workspace(ws, seed)
                inc = compute_impact(ws, drift, changed_pages=changed_pages)
                oracle = impact_mod.full_impact_oracle(ws, drift, changed_pages=changed_pages)
                self.assertEqual(inc, oracle, f"Workspace impact mismatch on seed={seed}")

                inc_graph = impact_mod.affected(old_edges, new_edges, graph_changed)
                oracle_graph = impact_mod.graph_impact_oracle(old_edges, new_edges, graph_changed)
                self.assertEqual(inc_graph, oracle_graph, f"Graph impact mismatch on seed={seed}")

    def test_incremental_matches_full_across_mutating_lineage_steps(self) -> None:
        """Incremental closure over old+new lineage union matches full recompute across multi-step graph edits."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            layout = layout_for(root)
            layout.aaf_dir.mkdir(parents=True, exist_ok=True)
            _write_text(root / "docs" / "a.md", "source a v1\n")
            _write_text(root / "docs" / "b.md", "source b v1\n")
            _write_text(layout.path("source_inventory"), json.dumps(SourceInventoryScanner(root).scan()))
            _write_text(
                layout.path("canonical_ledger"),
                json.dumps(
                    {
                        "normative_clauses": [],
                        "clauses": [
                            {"clause_id": "FR-1", "context_slug": "core", "summary": "FR-1", "anchors": [{"file": "docs/a.md"}]},
                            {"clause_id": "FR-2", "context_slug": "core", "summary": "FR-2", "anchors": [{"file": "docs/b.md"}]},
                        ]
                    }
                ),
            )
            _write_text(root / "architecture" / "p1.md", "# p1\nFR-1\n")
            _write_text(root / "architecture" / "p2.md", "# p2\nIntermediate.\n")
            _write_text(root / "architecture" / "p3.md", "# p3\nConsumer.\n")
            _write_text(root / "architecture" / "p4.md", "# p4\nFR-2\n")

            # Step 1: p2 (removed from tree_preview!) bridges p1 -> p3 via page_lineage only.
            _write_text(
                layout.path("tree_preview"),
                json.dumps(
                    {
                        "digest": "plan-1",
                        "nodes": [
                            {"path": "architecture/p1.md", "context": "core"},
                            {"path": "architecture/p3.md", "context": "core"},
                            {"path": "architecture/p4.md", "context": "core"},
                        ],
                    }
                ),
            )
            _write_text(
                layout.path("page_lineage"),
                json.dumps(
                    {
                        "schema_version": "aaf-page-lineage/v1",
                        "pages": {
                            "architecture/p1.md": {"digest": "d1"},
                            "architecture/p2.md": {"digest": "d2", "depends_on": ["architecture/p1.md"]},
                            "architecture/p3.md": {"digest": "d3", "links": ["architecture/p2.md"]},
                            "architecture/p4.md": {"digest": "d4"},
                        },
                    }
                ),
            )
            _write_text(root / "docs" / "a.md", "source a v2\n")
            drift = detect_drift(root)
            inc_step1 = compute_impact(root, drift)
            oracle_step1 = impact_mod.full_impact_oracle(root, drift)
            self.assertEqual(inc_step1, oracle_step1)
            self.assertEqual(inc_step1["pages"], ["architecture/p1.md", "architecture/p3.md"])
            self.assertEqual(inc_step1["unaffected_pages"], ["architecture/p4.md"])

            # Step 2: person edits p4 directly (no source drift), p3 gains whitebox_of p4 in preview.
            _write_text(root / "docs" / "a.md", "source a v1\n")
            _write_text(
                layout.path("tree_preview"),
                json.dumps(
                    {
                        "digest": "plan-2",
                        "nodes": [
                            {"path": "architecture/p1.md", "context": "core"},
                            {"path": "architecture/p3.md", "context": "core", "whitebox_of": "architecture/p4.md"},
                            {"path": "architecture/p4.md", "context": "core"},
                        ],
                    }
                ),
            )
            no_drift = detect_drift(root)
            inc_step2 = compute_impact(root, no_drift, changed_pages=["architecture/p4.md"])
            oracle_step2 = impact_mod.full_impact_oracle(root, no_drift, changed_pages=["architecture/p4.md"])
            self.assertEqual(inc_step2, oracle_step2)
            self.assertEqual(inc_step2["pages"], ["architecture/p3.md", "architecture/p4.md"])
            self.assertEqual(inc_step2["reopen_target"], "STAGE3_WAVE_AUTHORING")

            # Verify LineageGraph upstream & downstream primitives directly.
            g = impact_mod.LineageGraph(
                frozenset(
                    {
                        ("architecture/p2.md", "architecture/p1.md", "depends_on"),
                        ("architecture/p3.md", "architecture/p2.md", "references"),
                    }
                )
            )
            self.assertEqual(
                g.downstream(["architecture/p1.md"]),
                {"architecture/p1.md", "architecture/p2.md", "architecture/p3.md"},
            )
            self.assertEqual(
                g.upstream(["architecture/p3.md"]),
                {"architecture/p1.md", "architecture/p2.md", "architecture/p3.md"},
            )

    def test_reference_cycles_terminate_and_derived_from_cycle_fails_closed(self) -> None:
        """Reference/markdown cycles terminate cleanly; derived_from cycles fail closed (S09.7)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            layout = layout_for(root)
            layout.aaf_dir.mkdir(parents=True, exist_ok=True)
            _write_text(root / "docs" / "a.md", "a1\n")
            _write_text(layout.path("source_inventory"), json.dumps(SourceInventoryScanner(root).scan()))
            _write_text(
                layout.path("canonical_ledger"),
                json.dumps({"normative_clauses": [{"clause_id": "FR-1", "anchors": [{"file": "docs/a.md"}]}]}),
            )
            _write_text(root / "architecture" / "p1.md", "# p1\nFR-1\n[p2](p2.md)\n")
            _write_text(root / "architecture" / "p2.md", "# p2\n[p1](p1.md)\n")
            _write_text(
                layout.path("tree_preview"),
                json.dumps(
                    {
                        "digest": "plan",
                        "nodes": [
                            {"path": "architecture/p1.md", "depends_on": ["architecture/p2.md"]},
                            {"path": "architecture/p2.md", "depends_on": ["architecture/p1.md"]},
                        ],
                    }
                ),
            )
            _write_text(root / "docs" / "a.md", "a2\n")
            drift = detect_drift(root)
            self.assertEqual(compute_impact(root, drift), impact_mod.full_impact_oracle(root, drift))
            self.assertEqual(compute_impact(root, drift)["pages"], ["architecture/p1.md", "architecture/p2.md"])

            # Now introduce a derived_from cycle across page_lineage and tree_preview -> must fail closed.
            _write_text(
                layout.path("page_lineage"),
                json.dumps(
                    {
                        "schema_version": "aaf-page-lineage/v1",
                        "pages": {
                            "architecture/p1.md": {"digest": "d1", "derived_from": ["architecture/p2.md"]},
                            "architecture/p2.md": {"digest": "d2", "derived_from": ["architecture/p1.md"]},
                        },
                    }
                ),
            )
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(SchemaError) as ctx:
                    fn(root, drift)
                self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_fail_closed_on_invalid_and_corrupt_inputs(self) -> None:
        """All invalid/corrupt drift, ledger, preview, lineage, and disk page inputs fail closed."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            layout = layout_for(root)
            layout.aaf_dir.mkdir(parents=True, exist_ok=True)
            _write_text(root / "docs" / "a.md", "a\n")
            _write_text(root / "architecture" / "p1.md", "# p1\nFR-1\n")
            valid_ledger = {"normative_clauses": [{"clause_id": "FR-1", "anchors": [{"file": "docs/a.md"}]}]}
            valid_preview = {"digest": "plan", "nodes": [{"path": "architecture/p1.md"}]}
            valid_lineage = {"schema_version": "aaf-page-lineage/v1", "pages": {"architecture/p1.md": {"digest": "d1"}}}
            valid_drift = {"status": "DRIFT", "changed": [{"path": "docs/a.md"}], "added": [], "removed": []}

            def reset_valid() -> None:
                _write_text(layout.path("canonical_ledger"), json.dumps(valid_ledger))
                _write_text(layout.path("tree_preview"), json.dumps(valid_preview))
                _write_text(layout.path("page_lineage"), json.dumps(valid_lineage))

            reset_valid()
            # 1. Invalid drift shapes and traversal paths.
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(SchemaError):
                    fn(root, ["not-a-mapping"])  # type: ignore[arg-type]
                with self.assertRaises(SchemaError):
                    fn(root, {"changed": "not-a-list"})
                with self.assertRaises(SecurityError):
                    fn(root, {"changed": [{"path": "../escape.md"}], "added": [], "removed": []})
                with self.assertRaises(SecurityError):
                    fn(root, valid_drift, changed_pages=["/abs/escape.md"])

            # 2. Invalid page_lineage schema_version / types / edges.
            for bad_lineage in (
                {"schema_version": "aaf-page-lineage/v999", "pages": {}},
                {"schema_version": "aaf-page-lineage/v1", "pages": ["not-a-mapping"]},
                {"schema_version": "aaf-page-lineage/v1", "pages": {"architecture/p1.md": "not-a-dict"}},
                {"schema_version": "aaf-page-lineage/v1", "pages": {"architecture/p1.md": {"depends_on": 123}}},
                {"schema_version": "aaf-page-lineage/v1", "pages": {}, "edges": [["a.md"]]},
            ):
                reset_valid()
                _write_text(layout.path("page_lineage"), json.dumps(bad_lineage))
                for fn in (compute_impact, impact_mod.full_impact_oracle):
                    with self.assertRaises(StateCorruptError) as ctx:
                        fn(root, valid_drift)
                    self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

            # Traversal path inside page_lineage raises SecurityError.
            reset_valid()
            _write_text(
                layout.path("page_lineage"),
                json.dumps({"schema_version": "aaf-page-lineage/v1", "pages": {"../escape.md": {"digest": "x"}}}),
            )
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(SecurityError) as ctx_sec:
                    fn(root, valid_drift)
                self.assertEqual(ctx_sec.exception.code, "ERR-UNAUTHORIZED-WRITE")

            # 3. Invalid tree_preview nodes & canonical_ledger clauses.
            reset_valid()
            _write_text(layout.path("tree_preview"), json.dumps({"digest": "plan", "nodes": "bad"}))
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(StateCorruptError) as ctx_prev:
                    fn(root, valid_drift)
                self.assertEqual(ctx_prev.exception.code, "ERR-STATE-CORRUPT")

            reset_valid()
            _write_text(layout.path("canonical_ledger"), json.dumps({"normative_clauses": "bad"}))
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(StateCorruptError) as ctx_led:
                    fn(root, valid_drift)
                self.assertEqual(ctx_led.exception.code, "ERR-STATE-CORRUPT")

            # 4. Non-UTF-8 page bytes -> ERR-STATE-CORRUPT.
            reset_valid()
            (root / "architecture" / "p1.md").write_bytes(b"\xff\xfe\xfd")
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(StateCorruptError) as ctx_utf8:
                    fn(root, valid_drift)
                self.assertEqual(ctx_utf8.exception.code, "ERR-STATE-CORRUPT")

            # 5. Non-regular file (directory) or symlink at page path -> ERR-UNAUTHORIZED-WRITE.
            (root / "architecture" / "p1.md").unlink()
            (root / "architecture" / "p1.md").mkdir()
            for fn in (compute_impact, impact_mod.full_impact_oracle):
                with self.assertRaises(SecurityError) as ctx_dir:
                    fn(root, valid_drift)
                self.assertEqual(ctx_dir.exception.code, "ERR-UNAUTHORIZED-WRITE")
            (root / "architecture" / "p1.md").rmdir()
            _write_text(root / "architecture" / "p1.md", "# p1\nFR-1\n")

            with mock.patch.object(Path, "is_symlink", return_value=True):
                for fn in (compute_impact, impact_mod.full_impact_oracle):
                    with self.assertRaises(SecurityError) as ctx_sym:
                        fn(root, valid_drift)
                    self.assertEqual(ctx_sym.exception.code, "ERR-UNAUTHORIZED-WRITE")

            # 6. Verify os.path.lexists handles normal unauthored planned pages without error.
            (root / "architecture" / "p1.md").unlink()
            self.assertFalse(os.path.lexists(root / "architecture" / "p1.md"))
            self.assertEqual(compute_impact(root, valid_drift), impact_mod.full_impact_oracle(root, valid_drift))


if __name__ == "__main__":
    unittest.main()
