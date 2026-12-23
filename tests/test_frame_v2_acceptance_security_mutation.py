"""Plan A acceptance tests, part of the split of test_frame_v2_acceptance.py (see that module for the plan reference)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from architect_framework.domain.errors import SecurityError, SchemaError
from architect_framework.infrastructure.skills.frame_catalog import (
    FrameCatalog,
    FrameDescriptorLoader,
)
from tests.frame_v2_support import (
    _audit,
    _copy_plugin,
    _first_frame,
    _load_yaml,
    _resolve,
    _write_yaml,
)


class TestA5PathSecurity(unittest.TestCase):
    """ACC-025: path traversal, absolute paths, symlink escape are rejected."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = _copy_plugin(Path(self.tmp.name))
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()
        self.catalog = FrameCatalog(self.workspace, plugin_root=self.plugin)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_acc025_absolute_owns_root_is_rejected(self) -> None:
        target = _first_frame(self.plugin, "domain")
        template = _load_yaml(target / "workspace-template.yml")
        template["owns_root"] = str(self.workspace / "escaped-root") + "/"
        _write_yaml(target / "workspace-template.yml", template)
        with self.assertRaises(SecurityError) as caught:
            _audit(self.catalog)
        self.assertIn(target.name, str(caught.exception))

    def test_acc025_traversal_in_contract_ownership_is_rejected(self) -> None:
        target = _first_frame(self.plugin, "domain")
        contract = _load_yaml(target / "skill-contract.yml")
        contract["owns"] = ["../outside-root/**"]
        _write_yaml(target / "skill-contract.yml", contract)
        with self.assertRaises(SecurityError) as caught:
            _audit(self.catalog)
        self.assertIn(target.name, str(caught.exception))

    def test_acc025_traversal_in_workspace_slot_path_is_rejected(self) -> None:
        """ACC-025: slot paths are workspace-relative and must reject traversal.

        Expected RED until Phase 1/2 validates slot paths against the resolved
        workspace root (the current auditor checks owns_root and ownership patterns
        but does not validate slot paths).
        """
        target = _first_frame(self.plugin, "domain")
        template = _load_yaml(target / "workspace-template.yml")
        self.assertTrue(template.get("slots"), "domain template must declare slots")
        template["slots"][0]["path"] = "../../escaped/page.md"
        _write_yaml(target / "workspace-template.yml", template)
        with self.assertRaises(SecurityError) as caught:
            _audit(self.catalog)
        self.assertIn(target.name, str(caught.exception))

    def test_acc025_symlinked_frame_directory_is_rejected(self) -> None:
        target = _first_frame(self.plugin, "domain")
        linked = target.parent / "symlink-probe-skill"
        if not hasattr(os, "symlink"):
            self.skipTest("platform has no symlink support")
        try:
            os.symlink(target, linked, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symlink creation not permitted by this environment: {exc}")
        try:
            with self.assertRaises(SecurityError):
                _audit(self.catalog)
        finally:
            linked.unlink(missing_ok=True)


class TestA6ContractMutation(unittest.TestCase):
    """ACC-022: mutating a contract changes the consumer projection, no code edits."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = _copy_plugin(Path(self.tmp.name))
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()
        self.frame = _first_frame(self.plugin, "domain")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _envelope(self):
        return _resolve(self.plugin, self.workspace, self.frame, self.frame.name, body_present=False)

    def test_acc022_ownership_mutation_changes_resolver_projection(self) -> None:
        contract = _load_yaml(self.frame / "skill-contract.yml")
        contract["owns"] = ["<output_root>/mutated/ownership/tree/**"]
        _write_yaml(self.frame / "skill-contract.yml", contract)
        envelope = self._envelope()
        # The resolver interpolates <output_root>; the projection must reflect the
        # mutated ownership value, not the original declaration.
        self.assertEqual(tuple(envelope.owns), ("architecture/mutated/ownership/tree/**",))

    def test_acc022_forbidden_writes_mutation_changes_resolver_projection(self) -> None:
        contract = _load_yaml(self.frame / "skill-contract.yml")
        contract["forbidden_writes"] = ["mutated/forbidden/scope"]
        _write_yaml(self.frame / "skill-contract.yml", contract)
        envelope = self._envelope()
        self.assertIn("mutated/forbidden/scope", envelope.forbidden_writes)

    def test_acc022_id_prefix_and_slot_checklist_mutations_change_envelope(self) -> None:
        contract = _load_yaml(self.frame / "skill-contract.yml")
        contract["id_prefix"] = "MUT"
        contract["slot_checklist"] = "mutated-checklist-value"
        _write_yaml(self.frame / "skill-contract.yml", contract)
        envelope = self._envelope()
        self.assertEqual(envelope.id_prefix, "MUT")
        self.assertEqual(envelope.slot_checklist, "mutated-checklist-value")

    def test_acc022_workspace_slot_mutation_changes_descriptor_projection_and_audit(self) -> None:
        template_path = self.frame / "workspace-template.yml"
        template = _load_yaml(template_path)
        template["slots"][0]["path"] = "mutated-slot/page.md"
        template["slots"][0]["when"] = "module_count >= 2"
        _write_yaml(template_path, template)
        loaded = FrameDescriptorLoader(self.frame).load_descriptors()
        projected_slot = loaded["workspace-template.yml"]["parsed"]["slots"][0]
        self.assertEqual(projected_slot["path"], "mutated-slot/page.md")
        self.assertEqual(projected_slot["when"], "module_count >= 2")
        # The mutated frame must remain valid: the mutation is data, not code.
        report = FrameCatalog(self.workspace, plugin_root=self.plugin).audit_frames_integrity()
        self.assertEqual(report["status"], "PASS")

    def test_acc022_domain_cannot_mutate_to_no_workspace_contribution(self) -> None:
        template_path = self.frame / "workspace-template.yml"
        template = _load_yaml(template_path)
        template["workspace"] = {"contribution": "none", "reason": "mutated"}
        _write_yaml(template_path, template)
        with self.assertRaises((SecurityError, SchemaError)):
            FrameCatalog(self.workspace, plugin_root=self.plugin).audit_frames_integrity()

    def test_acc022_frame_projection_mutation_matrix_without_code_edits(self) -> None:
        """ACC-022: the normalized projection reflects every contract mutation.

        Each mutation is data-only (YAML content in a copied plugin tree); no Python
        or JavaScript source is changed. The projection must change accordingly.
        """
        contract_path = self.frame / "skill-contract.yml"
        template_path = self.frame / "workspace-template.yml"
        catalog = FrameCatalog(self.workspace, plugin_root=self.plugin)
        baseline = self._project(catalog)

        contract = _load_yaml(contract_path)
        contract["role"] = "MUTATED ROLE FOR ACC-022"
        contract["triggers"] = ["mutated-trigger-token"]
        contract["inputs"] = [{"name": "mutated-input-token", "type": "md", "required": True, "source": "workspace"}]
        template = _load_yaml(template_path)
        contract["owns"] = [template["owns_root"], "<output_root>/architecture/mutated/tree/**"]
        contract["required_outputs"] = [
            {"path": "architecture/mutated/output.md", "page_class": "overview", "diataxis_quadrant": "explanation"}
        ]
        _write_yaml(contract_path, contract)

        template["slots"][0]["path"] = "mutated-slot/page.md"
        template["slots"][0]["when"] = "module_count >= 2"
        template["slots"][0]["repeat"] = "per_module"
        template["slots"][0]["template"] = "output-template-overview"
        _write_yaml(template_path, template)

        mutated = self._project(catalog)
        self.assertEqual(mutated["skill_id"], self.frame.name)
        self.assertEqual(mutated["role"], "MUTATED ROLE FOR ACC-022")
        self.assertIn("mutated-trigger-token", mutated["triggers"])
        self.assertIn("mutated-input-token", mutated["inputs"]["required"])
        self.assertIn("<output_root>/architecture/mutated/tree/**", mutated["ownership"]["owns"])
        self.assertEqual(mutated["required_outputs"][0]["path"], "architecture/mutated/output.md")
        slot = mutated["workspace"]["slots"][0]
        self.assertEqual(slot["path"], "mutated-slot/page.md")
        self.assertEqual(slot["when"], "module_count >= 2")
        self.assertEqual(slot["repeat"], "per_module")
        self.assertIn("output-template-overview", mutated["workspace"]["template_refs"])
        # The baseline projection must differ, proving the consumer is data-driven.
        self.assertNotEqual(
            json.dumps(baseline["workspace"], sort_keys=True),
            json.dumps(mutated["workspace"], sort_keys=True),
        )

    def _project(self, catalog: FrameCatalog) -> dict:
        projection = catalog.frame_projection()
        entry = next(
            (frame for frame in projection["frames"] if frame["skill_id"] == self.frame.name),
            None,
        )
        self.assertIsNotNone(entry, "frame missing from normalized projection")
        return entry


if __name__ == "__main__":
    unittest.main()
