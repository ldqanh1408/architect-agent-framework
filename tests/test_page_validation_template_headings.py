"""Tests for template-derived page structure validation (SPEC_17 S17.3, SPEC_09 S09.5, P05-15)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage3_page_structure import (
    check_page_structure,
    validate_page_structure,
)
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService, WaveJob
from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver

REPO_ROOT = Path(__file__).resolve().parents[1]


def _render_page(headings: list[str], title: str = "Sample Page") -> str:
    sections = [f"## {h}\nBody for {h}." for h in headings]
    return f"# {title}\n\n" + "\n\n".join(sections) + "\n"


class TestPageTemplateStructure(unittest.TestCase):
    """Template-driven H2 heading validation tests (AC2, AC3, S17.3, S09.5)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.resolver = AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT)

    def test_valid_page_with_all_template_headings_in_order_passes(self) -> None:
        slot = {"path": "api/users.md", "page_class": "api_contract", "template": "output-template-api-contract.md"}
        headings = self.resolver.headings_for_slot(slot)
        self.assertGreater(len(headings), 5)

        content = _render_page(headings) + "\n## Appendix\nExtra section is allowed.\n"
        result = validate_page_structure("api/users.md", content, slot=slot, asset_resolver=self.resolver)
        self.assertTrue(result.valid, f"Expected valid page, got violations: {result.violations}")
        self.assertEqual(result.required_headings, tuple(headings))
        check_page_structure("api/users.md", content, slot=slot, asset_resolver=self.resolver)

    def test_missing_template_heading_fails_with_err_page_structure(self) -> None:
        """AC2: a page missing one template heading fails with ERR-PAGE-STRUCTURE naming it."""
        slot = {"path": "api/users.md", "page_class": "api_contract", "template": "output-template-api-contract.md"}
        headings = self.resolver.headings_for_slot(slot)
        missing = headings[3]
        self.assertIn(missing, headings)

        content = _render_page([h for h in headings if h != missing])
        result = validate_page_structure("api/users.md", content, slot=slot, asset_resolver=self.resolver)
        self.assertFalse(result.valid)
        self.assertEqual(len(result.violations), 1)
        v = result.violations[0]
        self.assertEqual(v.code, "ERR-PAGE-STRUCTURE")
        self.assertEqual(v.rule, "missing_section")
        self.assertEqual(v.section, missing)
        self.assertIn(missing, v.message)

        with self.assertRaises(SchemaError) as cm:
            check_page_structure("api/users.md", content, slot=slot, asset_resolver=self.resolver)
        self.assertEqual(cm.exception.code, "ERR-PAGE-STRUCTURE")
        self.assertIn(missing, str(cm.exception))
        self.assertEqual(cm.exception.details.get("path"), "api/users.md")
        self.assertEqual(cm.exception.details.get("rule"), "missing_section")

    def test_duplicate_normalized_heading_missing_second_occurrence_fails(self) -> None:
        """A template with duplicate normalized headings ('verification' and 'Verification') fails if one is dropped."""
        tpl = "# API Spec\n\n## Summary\n\n## verification\n\n## Verification\n"
        content = _render_page(["Summary", "verification"])
        with self.assertRaises(SchemaError) as cm:
            check_page_structure("api/users.md", content, template_source=tpl, asset_resolver=self.resolver)
        self.assertEqual(cm.exception.code, "ERR-PAGE-STRUCTURE")
        self.assertIn("Verification", str(cm.exception))

    def test_out_of_order_template_heading_fails_with_err_page_structure(self) -> None:
        """S17.3: required H2 sections must appear in template order."""
        slot = {"path": "overview.md", "page_class": "overview", "template": "output-template-overview.md"}
        headings = self.resolver.headings_for_slot(slot)
        self.assertGreaterEqual(len(headings), 3)

        swapped = list(headings)
        swapped[0], swapped[1] = swapped[1], swapped[0]
        content = _render_page(swapped)
        result = validate_page_structure("overview.md", content, slot=slot, asset_resolver=self.resolver)
        self.assertFalse(result.valid)
        self.assertEqual(result.violations[0].code, "ERR-PAGE-STRUCTURE")
        self.assertEqual(result.violations[0].rule, "section_order")
        self.assertIn(headings[1], result.violations[0].message)

    def test_heading_match_after_normalisation(self) -> None:
        """S09.5: heading match succeeds after case and whitespace normalisation."""
        slot = {"path": "overview.md", "page_class": "overview", "template": "output-template-overview.md"}
        headings = self.resolver.headings_for_slot(slot)
        varied = [f"  {h.upper()}  " if i % 2 == 0 else h.lower() for i, h in enumerate(headings)]
        content = _render_page(varied)
        result = validate_page_structure("overview.md", content, slot=slot, asset_resolver=self.resolver)
        self.assertTrue(result.valid, f"Normalised headings should pass: {result.violations}")

    def test_fenced_code_h2_does_not_satisfy_required_heading(self) -> None:
        """A '## Heading' inside a fenced code block is not a real page section."""
        slot = {"path": "overview.md", "page_class": "overview", "template": "output-template-overview.md"}
        headings = self.resolver.headings_for_slot(slot)
        target_heading = headings[1]
        parts = []
        for h in headings:
            if h == target_heading:
                parts.append(f"```markdown\n## {target_heading}\n```\n")
            else:
                parts.append(f"## {h}\nBody for {h}.")
        content = "# Overview\n\n" + "\n\n".join(parts) + "\n"
        result = validate_page_structure("overview.md", content, slot=slot, asset_resolver=self.resolver)
        self.assertFalse(result.valid)
        self.assertIn(target_heading, result.violations[0].message)

    def test_content_slot_without_template_uses_page_class_template(self) -> None:
        """S17.3: content slot with page_class and no template uses output-template-<page_class>.md."""
        slot = {"path": "data/order.md", "page_class": "data_entity"}
        headings = self.resolver.headings_for_slot(slot)
        self.assertGreater(len(headings), 0)

        content_missing = _render_page(headings[1:])
        with self.assertRaises(SchemaError) as cm:
            check_page_structure("data/order.md", content_missing, slot=slot, asset_resolver=self.resolver)
        self.assertEqual(cm.exception.code, "ERR-PAGE-STRUCTURE")
        self.assertIn(headings[0], str(cm.exception))

    def test_slot_without_template_has_no_required_sections(self) -> None:
        """AC3 (S17.3): a slot with no template (non-prose kinds or no template/page_class) has no required sections."""
        no_template_slots = [
            {"path": "README.md", "kind": "structural"},
            {"path": "source-map.yml", "kind": "graph"},
            {"path": "02-domains/", "kind": "folder"},
            {"path": "tests/login.feature", "kind": "test"},
            {"path": "misc/notes.md"},
        ]
        for slot in no_template_slots:
            result = validate_page_structure(
                slot["path"],
                "Plain text with no H2 headings at all.\n",
                slot=slot,
                asset_resolver=self.resolver,
            )
            self.assertTrue(result.valid, f"Slot {slot} should pass with no required sections: {result.violations}")
            self.assertEqual(result.required_headings, ())
            check_page_structure(
                slot["path"],
                "Plain text with no H2 headings at all.\n",
                slot=slot,
                asset_resolver=self.resolver,
            )

    def test_validate_page_blueprint_uses_template_headings_not_ten_sections(self) -> None:
        """S09.5: Stage3WaveAuthoringService.validate_page_blueprint uses template H2 headings, not 10 numbered sections."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0515-") as tmp:
            svc = Stage3WaveAuthoringService(
                workspace_root=Path(tmp),
                contracts_repo=ContractRepository(REPO_ROOT),
                asset_resolver=self.resolver,
            )
            slot = {"path": "00-plan/overview.md", "page_class": "overview", "template": "output-template-overview.md"}
            headings = self.resolver.headings_for_slot(slot)

            # Valid overview page (no numbered "## 1.".."## 10." headings!)
            valid_body = _render_page(headings)
            res_ok = svc.validate_page_blueprint("00-plan/overview.md", valid_body, "overview", slot=slot)
            self.assertTrue(res_ok["valid"], f"Template-matching page should pass: {res_ok['violations']}")
            self.assertEqual(res_ok["required_sections"], headings)

            # Drop one heading -> fails naming it
            target_heading = headings[1]
            missing_body = _render_page([h for h in headings if h != target_heading])
            res_fail = svc.validate_page_blueprint("00-plan/overview.md", missing_body, "overview", slot=slot)
            self.assertFalse(res_fail["valid"])
            self.assertTrue(
                any(target_heading in v for v in res_fail["violations"]),
                f"Expected violation naming {target_heading!r}, got {res_fail['violations']}",
            )

    def test_commit_job_output_uses_job_template_identity_over_page_class(self) -> None:
        """S17.3/S09.5: commit_job_output validates against job.template_identity when it differs from output-template-<page_class>.md."""
        domain_headings = self.resolver.headings_for_slot({"template": "output-template-domain.md"})
        overview_headings = self.resolver.headings_for_slot({"page_class": "overview"})
        self.assertNotEqual(domain_headings, overview_headings)
        self.assertGreater(len(domain_headings), 0)

        with tempfile.TemporaryDirectory(prefix="aaf-p0515-commit-") as tmp:
            svc = Stage3WaveAuthoringService(
                workspace_root=Path(tmp),
                contracts_repo=ContractRepository(REPO_ROOT),
                asset_resolver=self.resolver,
            )
            rel_path = "02-domains/appendix/overview.md"

            def _make_job(job_id: str) -> WaveJob:
                ticket = svc.lease_mgr.mint_lease(
                    run_id="run-p0515",
                    job_id=job_id,
                    agent_id="appendix-architect",
                    charter_hash="charter-p0515",
                    write_scopes=[rel_path],
                    duration_seconds=3600.0,
                )
                return WaveJob(
                    job_id=job_id,
                    wave_id="W0",
                    target_path=rel_path,
                    agent_id="appendix-architect",
                    page_class="overview",
                    template_identity="output-template-domain.md",
                    write_scopes=[rel_path],
                    lease_ticket=ticket,
                )

            # A page matching job.template_identity (output-template-domain.md) must commit cleanly
            domain_body = _render_page(domain_headings, title="Appendix Overview")
            committed = svc.commit_job_output(_make_job("job-domain-ok"), domain_body)
            self.assertEqual(committed.read_text(encoding="utf-8"), domain_body)

            # A page matching only output-template-overview.md must fail against job.template_identity
            overview_norm = {h.lower() for h in overview_headings}
            domain_only = [h for h in domain_headings if h.lower() not in overview_norm]
            self.assertGreater(len(domain_only), 0)
            overview_body = _render_page(overview_headings, title="Appendix Overview")
            with self.assertRaises(SchemaError) as cm_wrong_tmpl:
                svc.commit_job_output(_make_job("job-domain-wrong"), overview_body)
            self.assertEqual(cm_wrong_tmpl.exception.code, "ERR-PAGE-STRUCTURE")
            self.assertIn(domain_only[0], str(cm_wrong_tmpl.exception))

            # Dropping one required heading from job.template_identity must fail naming it
            missing_heading = domain_headings[0]
            missing_body = _render_page(domain_headings[1:], title="Appendix Overview")
            with self.assertRaises(SchemaError) as cm_missing:
                svc.commit_job_output(_make_job("job-domain-missing"), missing_body)
            self.assertEqual(cm_missing.exception.code, "ERR-PAGE-STRUCTURE")
            self.assertIn(missing_heading, str(cm_missing.exception))
