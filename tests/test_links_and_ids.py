"""Stage 3/4 relative links containment and slot stable-ID uniqueness tests (SPEC_09 S09.5, P07-11)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage3_page_links import (
    extract_declared_ids,
    validate_page_links,
    validate_unique_slot_ids,
)
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

REPO_ROOT = Path(__file__).resolve().parent.parent


def _ten_section_body(title: str, extra: str = "") -> str:
    sections = "\n".join(f"## {i}. Section {i}\nContent for {title} section {i}." for i in range(1, 11))
    return f"# {title}\n\n{sections}\n\n{extra}\n"


class LinksAndIdsTests(unittest.TestCase):
    def test_valid_relative_links_and_ignored_anchors_urls_fences_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target = ws / "architecture" / "sub" / "detail.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("# Detail\n", encoding="utf-8")

            content = "\n".join(
                [
                    "---",
                    "title: Overview",
                    "example_link: '[bad](/etc/passwd)'",
                    "---",
                    "# Overview",
                    "See [Detail](sub/detail.md#sec-1) and [Planned](00-plan/index.md) and [Batch](sub/batch.md).",
                    "Also [Anchor](#local) and [Web](https://example.com/docs) and [Mail](mailto:a@example.com).",
                    "```markdown",
                    "[CodeExample](/etc/passwd)",
                    "[Escaped](../../outside.md)",
                    "```",
                ]
            )
            violations = validate_page_links(
                "architecture/overview.md",
                content,
                ws,
                planned_pages={"architecture/00-plan/index.md"},
                batch_paths={"architecture/sub/batch.md"},
            )
            self.assertEqual(violations, [])

    def test_escape_links_and_broken_links_rejected_in_unit_and_dag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "outside.md").write_text("# Outside\n", encoding="utf-8")
            arch = ws / "architecture"
            arch.mkdir(parents=True, exist_ok=True)

            for bad_href in ("/etc/passwd", "C:/Windows/win.ini", "C:\\temp\\a.md", "file:///etc/hosts", "../outside.md", "../../outside.md"):
                page_text = _ten_section_body("Overview", f"Bad link: [Escape]({bad_href}).")
                violations = validate_page_links("architecture/overview.md", page_text, ws)
                self.assertEqual(len(violations), 1, bad_href)
                self.assertEqual(violations[0]["rule"], "link_escape", bad_href)

                (arch / "overview.md").write_text(page_text, encoding="utf-8")
                report = Stage4VerificationService(ws).verify_dag()
                self.assertEqual(report.status, "FAIL")
                dtg03 = [f for f in report.findings if f["check_id"] == "DTG-03"]
                self.assertTrue(dtg03 and dtg03[0]["severity"] == "blocker" and dtg03[0]["status"] == "OPEN")

            broken_text = _ten_section_body("Overview", "Missing: [Missing](missing-page.md).")
            broken = validate_page_links("architecture/overview.md", broken_text, ws, planned_pages=set())
            self.assertEqual(len(broken), 1)
            self.assertEqual(broken[0]["rule"], "broken_link")

            (arch / "overview.md").write_text(broken_text, encoding="utf-8")
            report2 = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report2.status, "FAIL")
            dtg03_broken = [f for f in report2.findings if f["check_id"] == "DTG-03"]
            self.assertTrue(dtg03_broken and dtg03_broken[0]["severity"] == "blocker")

    def test_unique_ids_and_cross_page_duplicates_and_reauthor_self_exempt(self) -> None:
        page_a = "---\nid_prefix: CAP\n---\n# Capabilities A\n\n## CAP-001: Auth\nAuth capability.\n| CAP-002 | Billing |\n"
        page_b_ok = "---\nid_prefix: CAP\n---\n# Capabilities B\n\n## CAP-003: Ledger\nDepends on CAP-001 from A.\n"
        page_b_dup = "---\nid_prefix: CAP\n---\n# Capabilities B\n\n- **CAP-001**: Duplicate auth.\n"

        self.assertEqual([ident for _, ident in extract_declared_ids(page_a, "CAP")], ["CAP-001", "CAP-002"])
        self.assertEqual([ident for _, ident in extract_declared_ids(page_b_ok, "CAP")], ["CAP-003"])

        existing = {"architecture/cap-a.md": page_a, "architecture/cap-b.md": page_b_ok}
        self.assertEqual(validate_unique_slot_ids("architecture/cap-b.md", page_b_ok, "CAP", existing), [])
        # Re-authoring cap-a.md with its own CAP-001 must NOT self-collide.
        self.assertEqual(validate_unique_slot_ids("architecture/cap-a.md", page_a, "CAP", existing), [])

        dups = validate_unique_slot_ids("architecture/cap-b.md", page_b_dup, "CAP", existing)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["rule"], "duplicate_id")
        self.assertEqual(dups[0]["id"], "CAP-001")
        self.assertEqual(dups[0]["other_page"], "architecture/cap-a.md")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            arch = ws / "architecture"
            arch.mkdir(parents=True, exist_ok=True)
            (arch / "cap-a.md").write_text(_ten_section_body("Cap A", "## CAP-001: Auth\nDeclared here."), encoding="utf-8")
            (arch / "cap-b.md").write_text(_ten_section_body("Cap B", "- CAP-001: Re-declared here."), encoding="utf-8")
            (ws / ".aaf").mkdir(parents=True, exist_ok=True)
            (ws / ".aaf" / "tree-preview.json").write_text(
                json.dumps(
                    {
                        "nodes": [
                            {"path": "architecture/cap-a.md", "id_prefix": "CAP", "owner_skill": "cap-skill"},
                            {"path": "architecture/cap-b.md", "id_prefix": "CAP", "owner_skill": "cap-skill"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-06_valid_ownership"]["passed"])
            dtg06 = [f for f in report.findings if f["check_id"] == "DTG-06" and "CAP-001" in f["message"]]
            self.assertEqual(len(dtg06), 1)
            self.assertEqual(dtg06[0]["severity"], "blocker")

    def test_stage3_commit_job_output_enforces_links_and_duplicate_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            svc = Stage3WaveAuthoringService(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=REPO_ROOT))
            headings = svc.asset_resolver.headings_for_slot({"page_class": "overview"})
            valid_base = "\n".join(["# 01 Overview", "", *[f"## {h}\nOverview prose for {h}." for h in headings]])
            other_rel = "architecture/01-global-strategy/00-context/glossary.md"
            idx_node = {"path": "architecture/index.md", "owner_skill": "system-architect-agent", "page_class": "overview", "source": "skeleton", "id_prefix": "REQ"}
            other_node = {"path": other_rel, "owner_skill": "system-architect-agent", "page_class": "overview", "source": "skeleton", "id_prefix": "REQ"}
            (ws / ".aaf").mkdir(parents=True, exist_ok=True)
            (ws / ".aaf" / "tree-preview.json").write_text(
                json.dumps({"nodes": [{"path": "architecture/index.md", "id_prefix": "REQ"}, {"path": other_rel, "id_prefix": "REQ"}]}),
                encoding="utf-8",
            )

            # Broken link refused on commit_job_output.
            j_broken = svc.prepare_wave(run_id="run-links", wave_id="W0", nodes=[idx_node])[0]
            with self.assertRaises(SchemaError) as broken_exc:
                svc.commit_job_output(j_broken, valid_base + "\nSee [Ghost](ghost.md).\n")
            self.assertEqual(broken_exc.exception.code, "ERR-PAGE-STRUCTURE")
            self.assertEqual(broken_exc.exception.details["rule"], "broken_link")

            # Escape link refused on commit_job_output.
            j_escape = svc.prepare_wave(run_id="run-links", wave_id="W1", nodes=[idx_node])[0]
            with self.assertRaises(SchemaError) as esc_exc:
                svc.commit_job_output(j_escape, valid_base + "\nSee [Host](/etc/passwd).\n")
            self.assertEqual(esc_exc.exception.code, "ERR-PAGE-STRUCTURE")
            self.assertEqual(esc_exc.exception.details["rule"], "link_escape")

            # Valid commit with planned link + REQ-001 succeeds; re-authoring same page succeeds.
            ok_text = "---\nid_prefix: REQ\n---\n" + valid_base + "\nSee [Glossary](01-global-strategy/00-context/glossary.md).\n- REQ-001: Auth requirement.\n"
            j_ok = svc.prepare_wave(run_id="run-links", wave_id="W2", nodes=[idx_node])[0]
            svc.commit_job_output(j_ok, ok_text)
            j_reauthor = svc.prepare_wave(run_id="run-links", wave_id="W3", nodes=[idx_node])[0]
            svc.commit_job_output(j_reauthor, ok_text + "\n<!-- reauthored -->\n")

            # Second page declaring duplicate REQ-001 fails with ERR-PAGE-STRUCTURE rule=duplicate_id.
            dup_text = "---\nid_prefix: REQ\n---\n" + valid_base + "\n- REQ-001: Duplicate requirement.\n"
            j_dup = svc.prepare_wave(run_id="run-links", wave_id="W4", nodes=[other_node])[0]
            with self.assertRaises(SchemaError) as dup_exc:
                svc.commit_job_output(j_dup, dup_text)
            self.assertEqual(dup_exc.exception.code, "ERR-PAGE-STRUCTURE")
            self.assertEqual(dup_exc.exception.details["rule"], "duplicate_id")
