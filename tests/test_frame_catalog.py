"""Structural security tests for the 296 Free agent skill frames."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog, FrameDescriptorLoader
from tests.frame_support import shared_file_count

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestFrameCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.catalog = FrameCatalog(Path(self._tmp.name), REPO_ROOT)

    def test_leaf_frame_cardinality_and_integrity(self) -> None:
        report = self.catalog.audit_frames_integrity()
        self.assertEqual(report["total_frames"], 344)
        self.assertEqual(report["domain_frames"], 95)
        self.assertEqual(report["task_frames"], 249)
        self.assertEqual(report["frame_descriptor_pairs_verified"], 344)
        self.assertEqual(report["shared_files_verified"], shared_file_count())  # git ls-files (P05-31)
        self.assertEqual(report["status"], "PASS")

    def test_each_leaf_contains_only_the_two_neutral_yaml_descriptors(self) -> None:
        frames = self.catalog.enumerate_leaf_frames()
        self.assertEqual(len(frames), 344)
        exported = REPO_ROOT / "exported_skills"
        forbidden_payload = {"SKILL.md", "README.md", "package.yml", "agents", "evaluations", "references"}
        domain_count = 0
        task_count = 0
        for frame in frames:
            folder = exported / frame["rel_path"]
            actual_files = sorted(path.name for path in folder.iterdir())

            # Non-frame payload must never exist in neutral Free frames
            self.assertTrue(
                set(actual_files).isdisjoint(forbidden_payload),
                f"Frame {frame['skill_id']} contains forbidden payload: {set(actual_files) & forbidden_payload}",
            )

            if frame["kind"] == "domain":
                domain_count += 1
                expected_files = ["skill-contract.yml", "workspace-template.yml"]
            elif frame["kind"] == "task":
                task_count += 1
                # SPEC_10 S10.1 (P04-03): a task leaf has the contract only; its pages come from required_outputs.
                expected_files = ["skill-contract.yml"]
            else:
                self.fail(f"Unexpected frame kind: {frame['kind']}")

            self.assertEqual(
                actual_files,
                expected_files,
                f"Frame {frame['skill_id']} contains unexpected payload: {actual_files}; expected {expected_files}",
            )
            loaded = FrameDescriptorLoader(folder).load_descriptors()
            self.assertEqual(
                set(loaded),
                set(expected_files),
                f"FrameDescriptorLoader for {frame['skill_id']} loaded {set(loaded)}; expected {set(expected_files)}",
            )
            # Per-frame validated identity/schema replaces the legacy neutral-placeholder
            # signals (Frame V2 s3.4/MIG-0306: content_class: neutral_structure_only and
            # frame_state: NOT_CONFIGURED are removed, not asserted).
            contract = loaded["skill-contract.yml"]["parsed"]
            self.assertEqual(
                contract.get("skill"),
                frame["skill_id"],
                f"Frame {frame['skill_id']} contract identity must match its directory",
            )
            for name, descriptor in loaded.items():
                self.assertRegex(
                    descriptor["sha256"],
                    r"^[0-9a-f]{64}$",
                    f"Frame {frame['skill_id']}/{name} must be fingerprinted",
                )

        self.assertEqual(domain_count, 95)
        self.assertEqual(task_count, 249)

    def _copy_plugin_tree(self, tmp: Path) -> Path:
        plugin = tmp / "plugin"
        shutil.copytree(REPO_ROOT / "exported_skills", plugin / "exported_skills")
        shutil.copytree(REPO_ROOT / "contracts", plugin / "contracts")
        return plugin

    def test_added_package_file_in_a_frame_is_allowed_by_the_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugin = self._copy_plugin_tree(Path(tmp))
            frame = next((plugin / "exported_skills" / "domains").rglob("skill-contract.yml")).parent
            (frame / "SKILL.md").write_text("# fabricated specialist payload\n", encoding="utf-8")
            # P04-03 (SPEC_10 S10.1): package files in a leaf are allowed and never parsed; the bundled root ships descriptors
            # only by the build rule (P13), not by a catalog rejection.
            FrameCatalog(plugin).audit_frames_integrity()

    def test_audit_frames_integrity_passes_without_integrity_manifest(self) -> None:
        """P04-08: free-shared-content-manifest.yml deleted; audit_frames_integrity passes cleanly."""
        report = self.catalog.audit_frames_integrity()
        self.assertEqual(report["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
