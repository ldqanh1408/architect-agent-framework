"""Plan A acceptance tests, part of the split of test_frame_v2_acceptance.py (see that module for the plan reference)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path


from architect_framework.domain.errors import SecurityError, SchemaError
from architect_framework.infrastructure.skills.frame_catalog import (
    FrameCatalog,
    FrameDescriptorLoader,
)
from tests.frame_v2_support import (
    DESCRIPTOR_PAIR,
    _audit,
    _copy_plugin,
    _first_frame,
    _frame_dirs,
    _load_yaml,
    _write_yaml,
)


class TestA2PerFrameIsolation(unittest.TestCase):
    """ACC-014/ACC-015/ACC-026: one bad frame is quarantined with a scoped diagnostic."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = _copy_plugin(Path(self.tmp.name))
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()
        self.catalog = FrameCatalog(self.workspace, plugin_root=self.plugin)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _assert_scoped_error(self, frame: Path, exc_types=(SecurityError, SchemaError)) -> str:
        target = _first_frame(self.plugin, "domain")
        # Mutate exactly one frame; all other frames stay untouched.
        frame.parent.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(exc_types) as caught:
            _audit(self.catalog)
        message = str(caught.exception)
        self.assertIn(target.name, message, f"diagnostic must name the offending frame: {message}")
        return message

    def _others_still_discoverable(self) -> None:
        frames = FrameCatalog(self.workspace, plugin_root=self.plugin).enumerate_leaf_frames()
        self.assertGreaterEqual(len(frames), 343, "unrelated frames disappeared after one frame fault")
        # An unrelated, untouched frame must still load its descriptor pair.
        untouched = [frame for group, sid, frame in _frame_dirs(self.plugin, "domain") if sid != "business-architect"]
        self.assertTrue(untouched, "no unrelated frame available to prove isolation")
        loaded = FrameDescriptorLoader(untouched[0]).load_descriptors()
        self.assertEqual(set(loaded), DESCRIPTOR_PAIR)

    def test_acc015_package_files_in_a_frame_are_allowed_and_never_parsed(self) -> None:
        """ACC-015 (changed by P04-03, SPEC_10 S10.1): README/SKILL/package files inside a leaf are package content: allowed, never parsed."""
        target = _first_frame(self.plugin, "domain")
        (target / "README.md").write_text("payload\n", encoding="utf-8")
        (target / "SKILL.md").write_text("payload\n", encoding="utf-8")
        (target / "package.yml").write_text(": : not yaml at all\n", encoding="utf-8")
        report = FrameCatalog(self.workspace, plugin_root=self.plugin).inspect_frames()
        self.assertEqual((report["counts"]["valid"], report["counts"]["quarantined"], report["counts"]["invalid"]), (344, 0, 0))
        self._others_still_discoverable()

    def test_acc014_missing_workspace_template_is_rejected_scoped(self) -> None:
        """ACC-014: a missing descriptor invalidates only its own frame."""
        target = _first_frame(self.plugin, "domain")
        (target / "workspace-template.yml").unlink()
        message = self._assert_scoped_error(target)
        self.assertIn("workspace-template.yml", message)
        self._others_still_discoverable()

    def test_acc026_invalid_descriptor_yaml_is_rejected_scoped(self) -> None:
        """ACC-026: invalid YAML/type in one descriptor is an explicit invalid frame state."""
        target = _first_frame(self.plugin, "domain")
        (target / "workspace-template.yml").write_text("schema_version: [unterminated\n", encoding="utf-8")
        message = self._assert_scoped_error(target)
        self.assertTrue(
            any(token in message for token in ("YAML", "yaml", "invalid", "Invalid", "SCHEMA")),
            f"diagnostic must classify the invalid descriptor: {message}",
        )

    def test_acc026_wrong_descriptor_type_is_rejected_scoped(self) -> None:
        """ACC-026: wrong field types fail schema validation for only that frame."""
        target = _first_frame(self.plugin, "domain")
        template = _load_yaml(target / "workspace-template.yml")
        template["slots"] = "not-a-list"
        _write_yaml(target / "workspace-template.yml", template)
        self._assert_scoped_error(target)

    def test_acc026_identity_mismatch_is_rejected_scoped(self) -> None:
        """ACC-026: descriptor identity must agree with the frame directory."""
        target = _first_frame(self.plugin, "domain")
        contract = _load_yaml(target / "skill-contract.yml")
        contract["skill"] = "identity-does-not-match-directory"
        _write_yaml(target / "skill-contract.yml", contract)
        message = self._assert_scoped_error(target)
        self.assertIn("identity", message)

    def test_acc014_catalog_reports_valid_and_invalid_frames_separately(self) -> None:
        """ACC-014: discovery produces valid entries PLUS explicit invalid diagnostics.

        Plan A section 4.3: counts distinguish discovered, valid, invalid, quarantined
        and unavailable entries without disabling unrelated valid frames.
        """
        target = _first_frame(self.plugin, "domain")
        contract = _load_yaml(target / "skill-contract.yml")
        contract["skill"] = "identity-does-not-match-directory"
        _write_yaml(target / "skill-contract.yml", contract)
        catalog = FrameCatalog(self.workspace, plugin_root=self.plugin)
        report = catalog.inspect_frames()
        self.assertEqual(report["counts"]["discovered"], 344)
        self.assertEqual((report["counts"]["invalid"], report["counts"]["quarantined"]), (1, 0))
        self.assertEqual(report["counts"]["valid"], 343)
        self.assertTrue(report["diagnostics"], "invalid frame must yield an explicit diagnostic")
        self.assertTrue(
            any(target.name in json.dumps(item) for item in report["diagnostics"]),
            "diagnostics must identify the offending frame",
        )
        # The normalized projection stays usable: valid frames are still projected.
        projection = catalog.frame_projection()
        self.assertEqual(projection["status"], "PARTIAL")
        self.assertEqual(len(projection["frames"]), 344)
        self.assertEqual(
            sum(1 for frame in projection["frames"] if frame["availability"]["contract"] == "VALID"),
            343,
        )


if __name__ == "__main__":
    unittest.main()
