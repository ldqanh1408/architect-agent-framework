"""Tests for template resolution without template-catalog (SPEC_10 S10.3, S10.7, S10.8, SPEC_17 S17.3, P04-15)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import yaml

from architect_framework.domain.errors import BridgeError, SecurityError
from architect_framework.infrastructure.skills.asset_resolver import (
    AssetResolver,
    extract_template_headings,
)
from architect_framework.infrastructure.skills.skill_bridge_resolvers import (
    SharedTemplateAndAssetResolver,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
BUNDLED_ROOT = REPO_ROOT / "exported_skills"
AUTHORING_ROOT = Path(os.environ.get("AAF_OWNER_SKILLS_REPO") or (REPO_ROOT / "__aaf_external_owner_skills_unset__"))


class TemplateResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.resolver = AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT)
        cls.shared_resolver = SharedTemplateAndAssetResolver(REPO_ROOT, REPO_ROOT)

    def test_ac1_enumerate_and_resolve_all_catalog_templates(self) -> None:
        """AC1: Test enumerates every template ref of the bundled catalog and of D:/dev/architect-agent-skills and resolves each without template-catalog.yml."""
        roots = [("bundled", BUNDLED_ROOT)]
        if AUTHORING_ROOT.is_dir():
            roots.append(("authoring", AUTHORING_ROOT))

        for name, root in roots:
            template_refs: set[str] = set()
            for yml_path in root.rglob("workspace-template.yml"):
                data = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
                slots = (data.get("slots") or []) + (data.get("output_modules") or [])
                for s in slots:
                    if isinstance(s, dict) and s.get("template"):
                        template_refs.add(s["template"])

            self.assertGreater(len(template_refs), 0, f"{name} should have template refs")

            for ref in sorted(template_refs):
                # Resolve via AssetResolver
                resolved = self.resolver.resolve_template(ref, asset_class="frame_safe", skill_root=root)
                self.assertTrue(
                    Path(resolved.resolved_path).is_file(),
                    f"Resolved path for {ref} must be an existing file: {resolved.resolved_path}",
                )
                self.assertGreater(
                    Path(resolved.resolved_path).stat().st_size,
                    0,
                    f"Resolved file for {ref} must not be empty",
                )
                self.assertNotIn("template-catalog", resolved.resolved_path.lower())

                # Also resolve via SharedTemplateAndAssetResolver
                shared_resolved = self.shared_resolver.resolve(ref, asset_class="frame_safe", skill_root=root)
                self.assertTrue(
                    Path(shared_resolved.resolved_path).is_file(),
                    f"Shared resolver path for {ref} must exist: {shared_resolved.resolved_path}",
                )

    def test_ac2_every_content_slot_has_template(self) -> None:
        """AC2: Every content slot of both ends with a template (0 without)."""
        roots = [("bundled", BUNDLED_ROOT)]
        if AUTHORING_ROOT.is_dir():
            roots.append(("authoring", AUTHORING_ROOT))

        for name, root in roots:
            content_slots_total = 0
            slots_without_template = 0
            for yml_path in root.rglob("workspace-template.yml"):
                data = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
                slots = (data.get("slots") or []) + (data.get("output_modules") or [])
                for s in slots:
                    if not isinstance(s, dict):
                        continue
                    kind = s.get("kind", "")
                    if kind in ("structural", "graph", "folder", "test"):
                        continue
                    content_slots_total += 1
                    if not s.get("template"):
                        slots_without_template += 1

            self.assertGreater(content_slots_total, 1000, f"{name} should have > 1000 content slots")
            self.assertEqual(
                slots_without_template,
                0,
                f"{name} has {slots_without_template} content slots without a template (expected 0)",
            )

    def test_ac3_fixture_slot_gets_page_class_headings(self) -> None:
        """AC3: A fixture slot with only page_class gets that class's headings."""
        fixture_slot = {
            "path": "01-core/entities/user.md",
            "page_class": "data_entity",
        }
        # Resolve template and headings
        headings = self.resolver.headings_for_slot(fixture_slot)
        self.assertIsInstance(headings, list)
        self.assertGreater(len(headings), 0)
        self.assertIn("Summary {#summary}", headings)
        self.assertIn("Context & Identity Grain {#context}", headings)
        self.assertIn("Entity Lifecycle, Retention & Privacy Decisions {#decisions}", headings)
        self.assertIn("Interfaces, Contracts & Handoffs {#interfaces}", headings)
        self.assertIn("Verification & Traceability {#verification}", headings)

        # Another fixture slot
        api_slot = {"page_class": "api_contract"}
        api_headings = self.resolver.headings_for_slot(api_slot)
        self.assertIn("Summary {#summary}", api_headings)
        self.assertIn("Context & Scope {#context}", api_headings)
        self.assertIn("Operations, Errors & Wire Contracts {#interfaces}", api_headings)

        # Slot with neither template nor page_class raises ERR-FRAME-INVALID (reason template)
        invalid_slot = {"path": "01-core/unknown.md"}
        with self.assertRaises(BridgeError) as ctx:
            self.resolver.resolve_slot_template(invalid_slot)
        self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("template", str(ctx.exception).lower())

        # Structural/graph/folder/test slots need none
        for non_content_kind in ("structural", "graph", "folder", "test"):
            res = self.resolver.resolve_slot_template({"kind": non_content_kind, "path": "test"})
            self.assertIsNone(res)
            self.assertEqual(self.resolver.headings_for_slot({"kind": non_content_kind, "path": "test"}), [])

    def test_ac4_gj_skills_02_template_resolution_and_isolation(self) -> None:
        """AC4: Owns journey GJ-SKILLS-02: root templates set its leaves' sections (SPEC_10 S10.8)."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)

            # User root A has a custom template in _shared/assets/
            root_a = tmp_root / "root_a"
            shared_assets_a = root_a / "_shared" / "assets"
            shared_assets_a.mkdir(parents=True)
            custom_tpl_a = shared_assets_a / "output-template-domain.md"
            custom_tpl_a.write_text(
                "# Custom Template Root A\n\n## Custom Section 1\n\n## Custom Section 2\n\n## Traceability\n",
                encoding="utf-8",
            )

            # Leaf folder in root A
            leaf_a = root_a / "domains" / "01_test" / "test-leaf"
            leaf_a.mkdir(parents=True)

            # User root B without custom templates
            root_b = tmp_root / "root_b"
            leaf_b = root_b / "domains" / "01_test" / "test-leaf-b"
            leaf_b.mkdir(parents=True)

            slot = {"page_class": "domain", "template": "output-template-domain.md"}

            # Resolving for leaf in Root A gets Root A's custom template
            res_a = self.resolver.resolve_slot_template(slot, leaf_folder=leaf_a, skill_root=root_a)
            self.assertIsNotNone(res_a)
            self.assertEqual(Path(res_a.resolved_path).resolve(), custom_tpl_a.resolve())
            headings_a = self.resolver.headings_for_slot(slot, leaf_folder=leaf_a, skill_root=root_a)
            self.assertEqual(headings_a, ["Custom Section 1", "Custom Section 2", "Traceability"])

            # Resolving for leaf in Root B falls back to bundled template, NOT Root A
            res_b = self.resolver.resolve_slot_template(slot, leaf_folder=leaf_b, skill_root=root_b)
            self.assertIsNotNone(res_b)
            self.assertNotEqual(Path(res_b.resolved_path).resolve(), custom_tpl_a.resolve())
            headings_b = self.resolver.headings_for_slot(slot, leaf_folder=leaf_b, skill_root=root_b)
            self.assertNotIn("Custom Section 1", headings_b)

            # Leaf-level override: leaf has its own template directly in leaf folder
            leaf_custom = leaf_a / "output-template-domain.md"
            leaf_custom.write_text("# Leaf Specific\n\n## Leaf Section Alpha\n", encoding="utf-8")
            res_leaf = self.resolver.resolve_slot_template(slot, leaf_folder=leaf_a, skill_root=root_a)
            self.assertEqual(Path(res_leaf.resolved_path).resolve(), leaf_custom.resolve())
            headings_leaf = self.resolver.headings_for_slot(slot, leaf_folder=leaf_a, skill_root=root_a)
            self.assertEqual(headings_leaf, ["Leaf Section Alpha"])

    def test_extract_template_headings(self) -> None:
        """extract_template_headings extracts H2 headings in order."""
        sample = """# Title
## First H2
Some content
### Subheading
## Second H2
Table and text
## Third H2
"""
        headings = extract_template_headings(sample)
        self.assertEqual(headings, ["First H2", "Second H2", "Third H2"])

    def test_path_traversal_refused(self) -> None:
        """Path traversal in template resolution is refused with SecurityError."""
        with self.assertRaises(SecurityError):
            self.resolver.resolve_template("../../../etc/shadow")
        with self.assertRaises(SecurityError):
            self.resolver.resolve_template("/etc/shadow")


if __name__ == "__main__":
    unittest.main()
