"""Tests for SPEC_21 S21.1-S21.2 page class catalog, forms, 2-step DP-CLASS, and anchor-aware validation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import unittest

import jsonschema
import yaml

from architect_framework.application.stages.stage2_class_decision import Stage2ClassDecision
from architect_framework.application.stages.stage3_page_validation import _locate_contract_section, validate_page_form
from architect_framework.domain.conditions import parse_condition
from architect_framework.infrastructure.contracts.repository import ContractRepository

REPO_ROOT = Path(__file__).resolve().parents[1]
PAGE_CLASSES_PATH = REPO_ROOT / "contracts" / "page-classes.yml"
SCHEMA_PATH = REPO_ROOT / "contracts" / "schemas" / "page-classes.schema.json"
ASSETS_DIR = REPO_ROOT / "exported_skills" / "_shared" / "assets"
UPSTREAM_ASSETS_DIR = REPO_ROOT.parent / "architect-agent-skills" / "_shared" / "assets"
FORMS_DIR = ASSETS_DIR / "forms"

NINE_APPROVED_CLASSES = frozenset({
    "ui_screen_flow",
    "cli_command",
    "library_api",
    "data_pipeline",
    "infrastructure_topology",
    "operations_runbook",
    "integration_contract",
    "data_classification",
    "glossary",
})

DEAD_FIELDS = (
    "page_anatomy",
    "page_profile_rules",
    "polymorphic_page_classes",
    "depth_dimensions",
    "depth_dimension_hints",
    "viewpoint_diagram_contracts",
    "plane_executable_contract_archetypes",
    "min_lines",
    "max_lines",
)

# Every schema-allowed key on a page_class or form must have an active reader in shipped runtime code.
EXPECTED_LIVE_READERS: dict[str, str] = {
    "template": "architect_framework/infrastructure/skills/asset_resolver.py",
    "base_class": "architect_framework/application/stages/stage2_class_decision.py",
    "contract_section": "architect_framework/application/stages/stage3_page_validation.py",
    "contract_section_anchors": "architect_framework/application/stages/stage3_page_validation.py",
    "forms": "architect_framework/application/stages/stage3_page_validation.py",
    "form_default": "architect_framework/application/stages/stage3_page_validation.py",
    "label": "architect_framework/application/stages/stage2_form_class.py",
    "clause_categories": "architect_framework/application/stages/stage2_clause_alloc.py",
    "when": "architect_framework/application/stages/stage2_form_class.py",
    "selection_mode": "architect_framework/application/stages/stage2_form_class.py",
    "fence": "architect_framework/application/stages/stage3_page_validation.py",
    "fence_aliases": "architect_framework/application/stages/stage3_page_validation.py",
    "required_pattern": "architect_framework/application/stages/stage3_page_validation.py",
    "required_message": "architect_framework/application/stages/stage3_page_validation.py",
    "describe": "architect_framework/application/stages/stage2_form_class.py",
}


def _resolve_template_path(template_name: str) -> Path | None:
    for root in (UPSTREAM_ASSETS_DIR, ASSETS_DIR):
        candidate = root / template_name
        if candidate.is_file():
            return candidate
    return None


class TestPageClassCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = dict(ContractRepository(REPO_ROOT).load("page-classes"))
        self.raw_text = yaml.safe_dump(self.catalog, sort_keys=False)
        self.schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_ac1_every_class_has_template_base_class_and_valid_forms(self) -> None:
        jsonschema.Draft202012Validator.check_schema(self.schema)
        validator = jsonschema.Draft202012Validator(self.schema)
        errors = list(validator.iter_errors(self.catalog))
        self.assertEqual([e.message for e in errors], [], f"Schema validation errors: {errors}")

        page_classes = self.catalog.get("page_classes", {})
        self.assertGreaterEqual(len(page_classes), 30, "Expected at least 30 page classes in catalog")

        has_upstream = UPSTREAM_ASSETS_DIR.is_dir()
        has_bundled = ASSETS_DIR.is_dir()
        forms_count = 0
        for class_id, class_data in page_classes.items():
            template_name = class_data.get("template")
            self.assertTrue(bool(template_name), f"Class {class_id} missing template")
            self.assertTrue(bool(class_data.get("base_class")), f"Class {class_id} missing base_class")

            if has_upstream:
                upstream_file = UPSTREAM_ASSETS_DIR / template_name
                self.assertTrue(upstream_file.is_file(), f"Template missing in upstream SSOT for {class_id}: {upstream_file}")
                self.assertGreater(upstream_file.stat().st_size, 0, f"Template empty for {class_id}: {upstream_file}")
            elif has_bundled and class_id in NINE_APPROVED_CLASSES:
                bundled_file = ASSETS_DIR / template_name
                self.assertTrue(bundled_file.is_file(), f"Template missing in bundled assets for {class_id}: {bundled_file}")

            forms = class_data.get("forms")
            if forms:
                default_form = class_data.get("form_default")
                self.assertIn(default_form, forms, f"Class {class_id} form_default {default_form!r} not in forms")
                self.assertTrue(
                    bool(class_data.get("contract_section")),
                    f"Class {class_id} with forms missing contract_section",
                )
                self.assertTrue(
                    bool(class_data.get("contract_section_anchors")),
                    f"Class {class_id} with forms missing contract_section_anchors",
                )

                for form_id, form_data in forms.items():
                    forms_count += 1
                    when_expr = form_data.get("when")
                    selection_mode = form_data.get("selection_mode")
                    self.assertTrue(
                        bool(when_expr) or selection_mode == "jev_or_human",
                        f"Form {class_id}.{form_id} must declare either `when` or `selection_mode: jev_or_human`",
                    )
                    if when_expr:
                        parsed = parse_condition(when_expr)
                        self.assertIsInstance(parsed, tuple, f"Invalid when condition {when_expr!r} in {class_id}.{form_id}")

                    fence = form_data.get("fence")
                    self.assertTrue(bool(fence), f"Form {class_id}.{form_id} missing fence")
                    describe = form_data.get("describe")
                    self.assertTrue(bool(describe), f"Form {class_id}.{form_id} missing describe")

                    if FORMS_DIR.is_dir():
                        guidance_file = FORMS_DIR / f"{form_id}.md"
                        self.assertTrue(guidance_file.is_file(), f"Guidance file missing for {form_id}: {guidance_file}")
                        self.assertGreater(guidance_file.stat().st_size, 0, f"Guidance file empty: {guidance_file}")

        self.assertGreaterEqual(forms_count, 35, f"Expected at least 35 forms, got {forms_count}")

    def test_ac2_no_field_without_reader(self) -> None:
        for field in DEAD_FIELDS:
            self.assertNotIn(field, self.catalog, f"Dead field {field!r} still in page-classes.yml")
            self.assertNotIn(f"{field}:", self.raw_text, f"Dead field literal {field!r} found in page-classes.yml")

        allowed_top = set(self.schema["properties"].keys())
        allowed_class = set(self.schema["$defs"]["page_class"]["properties"].keys())
        allowed_form = set(self.schema["$defs"]["form"]["properties"].keys())
        self.assertTrue(set(self.catalog.keys()).issubset(allowed_top), f"Unexpected top-level fields: {set(self.catalog.keys()) - allowed_top}")

        # Verify every schema-declared class/form key has a live reader in shipped code.
        for key in sorted(allowed_class | allowed_form):
            self.assertIn(key, EXPECTED_LIVE_READERS, f"Schema key {key!r} missing from EXPECTED_LIVE_READERS")
            reader = REPO_ROOT / EXPECTED_LIVE_READERS[key]
            self.assertTrue(reader.is_file(), f"Reader file missing for {key!r}: {reader}")
            self.assertIn(key, reader.read_text(encoding="utf-8"), f"Reader {reader} does not reference {key!r}")

        for cid, cdata in self.catalog.get("page_classes", {}).items():
            self.assertTrue(set(cdata.keys()).issubset(allowed_class), f"Unexpected keys in class {cid}: {set(cdata.keys()) - allowed_class}")
            for fid, fdata in cdata.get("forms", {}).items():
                self.assertTrue(set(fdata.keys()).issubset(allowed_form), f"Unexpected keys in form {cid}.{fid}: {set(fdata.keys()) - allowed_form}")

    def test_ac3_every_class_used_by_project_kinds(self) -> None:
        coverage_kinds = {
            "overview": "every project",
            "viewpoint": "every project",
            "diagram": "every project",
            "requirement": "briefs, empty idea",
            "use_case": "briefs, empty idea",
            "runtime_scenario": "briefs, empty idea",
            "decision": "every project",
            "adr": "every project",
            "api_contract": "backends, event-driven, integrations",
            "event_message": "event-driven",
            "data_entity": "every data-holding project",
            "mechanism": "generic slots",
            "verification": "every project",
            "test_strategy": "every project",
            "fitness_function": "every project",
            "artifact": "universal artifacts",
            "planning": "universal plan",
            "audit_report": "audit and review",
            "change_request": "living change loop",
            "repository_documentation": "delivery docs",
            "standard_entry": "standards and principles",
            "ui_screen_flow": "frontend_app",
            "cli_command": "cli_library",
            "library_api": "cli_library, monorepo shared libs",
            "data_pipeline": "data_pipeline",
            "infrastructure_topology": "infra_only, monorepo",
            "operations_runbook": "every deployed system",
            "integration_contract": "third-party services",
            "data_classification": "personal data, retention, deletion",
            "glossary": "every project with a domain language",
        }
        page_classes = self.catalog.get("page_classes", {})
        for cid, expected_kind in coverage_kinds.items():
            self.assertIn(cid, page_classes, f"Class {cid} for {expected_kind} missing from catalog")

    def test_ac4_nine_new_classes_approved(self) -> None:
        page_classes = self.catalog.get("page_classes", {})
        for new_class in NINE_APPROVED_CLASSES:
            self.assertIn(new_class, page_classes, f"Approved new class {new_class} missing from catalog")
            tmpl = page_classes[new_class].get("template")
            self.assertTrue(bool(tmpl), f"Class {new_class} has no template declared")
            resolved = _resolve_template_path(tmpl)
            self.assertIsNotNone(resolved, f"Template {tmpl} for {new_class} does not exist in upstream or bundled assets")

    def test_ac5_gj_forms_contract(self) -> None:
        page_classes = self.catalog.get("page_classes", {})
        classes_with_forms = [cid for cid, c in page_classes.items() if c.get("forms")]
        expected_classes_with_forms = {
            "diagram",
            "adr",
            "api_contract",
            "event_message",
            "data_entity",
            "mechanism",
            "verification",
            "data_pipeline",
            "infrastructure_topology",
        }
        self.assertEqual(set(classes_with_forms), expected_classes_with_forms)

        for cid in expected_classes_with_forms:
            forms = page_classes[cid]["forms"]
            default_form = page_classes[cid]["form_default"]
            self.assertIn(default_form, forms)
            if FORMS_DIR.is_dir():
                for fid, fdata in forms.items():
                    guidance_path = FORMS_DIR / f"{fid}.md"
                    self.assertTrue(guidance_path.is_file(), f"Guidance {fid}.md must exist for GJ-FORMS-01")
                    guidance_content = guidance_path.read_text(encoding="utf-8")
                    self.assertIn(fdata["fence"], guidance_content, f"Guidance {fid}.md should illustrate its fence language")

    def test_contract_section_locates_both_v1_headings_and_v2_anchors(self) -> None:
        page_classes = self.catalog.get("page_classes", {})
        classes_with_forms = {cid: c for cid, c in page_classes.items() if c.get("forms")}
        self.assertEqual(len(classes_with_forms), 9)

        for cid, cdata in classes_with_forms.items():
            template_name = cdata["template"]
            template_path = _resolve_template_path(template_name)
            self.assertIsNotNone(template_path, f"Template missing: {template_name}")
            content = template_path.read_text(encoding="utf-8")
            span, matched_heading = _locate_contract_section(content, cdata)
            self.assertIsNotNone(
                span,
                f"Template {template_name} for {cid} matched neither contract_section nor contract_section_anchors",
            )
            self.assertTrue(matched_heading.startswith("## "), matched_heading)
            lines = content.splitlines()
            assert span is not None
            sec_body = "\n".join(lines[span[0] : span[1]])
            self.assertNotIn("`\t", sec_body, f"Corrupted tab escape in {template_name}")
            self.assertFalse(re.search(r"(?m)^`[a-zA-Z\t]", sec_body), f"Single-backtick fence in {template_name}")

        # Verify anchor-aware form validation works end-to-end on SPYS-1.0 v2 pages (adr + verification + api_contract).
        v2_adr = (
            "---\nform: madr\n---\n# ADR-001\n\n"
            "## Architectural Decisions & Rejected Alternatives {#decisions}\n\n"
            "```markdown\n## Context\nDecision recorded.\n```\n"
        )
        res_adr = validate_page_form("adr.md", v2_adr, "adr", catalog=self.catalog)
        self.assertTrue(res_adr.valid, res_adr.violations)

        v2_fit = (
            "---\nform: slo_oracle\n---\n# FIT-001\n\n"
            "## Verification & Traceability {#verification}\n\n"
            "```yaml\nslo: p99_latency_ms <= 200\n```\n"
        )
        res_fit = validate_page_form("fit.md", v2_fit, "verification", catalog=self.catalog)
        self.assertTrue(res_fit.valid, res_fit.violations)

        # v1 heading continues to pass identically.
        v1_sql = (
            "---\nform: relational_ddl\n---\n# Data\n\n"
            "## 3. Executable Boilerplate\n\n"
            "```sql\nCREATE TABLE orders (id BIGINT PRIMARY KEY);\n```\n"
        )
        res_sql = validate_page_form("data.md", v1_sql, "data_entity", catalog=self.catalog)
        self.assertTrue(res_sql.valid, res_sql.violations)

    def test_ac6_dp_class_stays_within_64_options_per_turn_and_reaches_every_class(self) -> None:
        page_classes = self.catalog.get("page_classes", {})
        self.assertGreater(len(page_classes), 64, "Catalog scales beyond 64 classes via 2-step base_class selection")

        # Verify two-step DP-CLASS keeps every emitted SELECTION question <= 64 options and covers 100% of classes.
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            aaf_dir = ws / ".aaf"
            aaf_dir.mkdir()
            repo = ContractRepository(REPO_ROOT)
            decider = Stage2ClassDecision(ws, aaf_dir, contracts_repo=repo, reviewer_rail=False)
            step1 = decider.resolve_leaf(
                "custom-leaf",
                "domain",
                [{"path": "01-custom/spec.md", "checklist": ["define contract"]}],
                catalog=self.catalog,
            )
            self.assertEqual(step1["status"], "NEEDS_HUMAN")
            q1 = step1["question"]
            self.assertEqual(q1["selection_stage"], "base_class")
            self.assertLessEqual(len(q1["options"]), 64)
            self.assertGreaterEqual(len(q1["options"]), 2)

            reachable: set[str] = set()
            for opt in q1["options"]:
                step2 = decider.accept_human(opt["key"], leaf_id="custom-leaf")
                self.assertEqual(step2["status"], "NEEDS_HUMAN")
                q2 = step2["question"]
                self.assertEqual(q2["selection_stage"], "page_class")
                self.assertLessEqual(len(q2["options"]), 64)
                self.assertGreaterEqual(len(q2["options"]), 1)
                reachable.update(o["key"] for o in q2["options"])
            self.assertEqual(reachable, set(page_classes.keys()))

            final = decider.accept_human("api_contract", leaf_id="custom-leaf")
            self.assertEqual((final["status"], final["choice"]), ("DECIDED", "api_contract"))

        # Check every bundled Open Core B-template and skill-referenced page_class is registered.
        if ASSETS_DIR.is_dir():
            starter_templates = {
                "output-template-domain.md",
                "output-template-fitness.md",
                "output-template-task.md",
            }
            mapped_templates = {str(v.get("template") or "") for v in page_classes.values()}
            b_templates = {
                p.name
                for p in ASSETS_DIR.iterdir()
                if p.is_file() and p.name.startswith("output-template-") and p.name not in starter_templates
            }
            # Legacy v1 templates consolidated in taxonomy.d are superseded by their canonical v2 defaults.
            superseded_v1 = {
                "output-template-adr.md",
                "output-template-audit-report.md",
                "output-template-change-request.md",
                "output-template-planning.md",
                "output-template-repository-documentation.md",
                "output-template-standard-entry.md",
                "output-template-verification.md",
            }
            self.assertEqual(
                sorted(b_templates - mapped_templates - superseded_v1),
                [],
                "Unregistered B-templates found in exported_skills/_shared/assets",
            )

        skills_root = Path(os.environ.get("AAF_OWNER_SKILLS_REPO") or "")
        if not skills_root.is_dir():
            skills_root = REPO_ROOT / "exported_skills"
        if skills_root.is_dir():
            used_classes: set[str] = set()
            for folder in ("domains", "tasks"):
                base = skills_root / folder
                if not base.is_dir():
                    continue
                for desc in base.rglob("*.yml"):
                    if desc.name not in ("skill-contract.yml", "workspace-template.yml"):
                        continue
                    doc = yaml.safe_load(desc.read_text(encoding="utf-8")) or {}
                    for field in ("required_outputs", "slots", "output_modules"):
                        for item in doc.get(field) or []:
                            if isinstance(item, dict) and item.get("page_class"):
                                used_classes.add(str(item["page_class"]))
            self.assertEqual(
                sorted(used_classes - set(page_classes.keys())),
                [],
                "Every page_class referenced in skills must be declared in contracts/page-classes.yml",
            )
