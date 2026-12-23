"""M6-01 (D-15): the plugin bundle is built from scripts/build_plugin_bundle.py and pyproject.toml and its content is asserted."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.build_plugin_bundle import MANIFEST_NAME, _forbidden, build
from tests.package_support import (
    DEV_ONLY_PARTS,
    REPO_ROOT,
    bundle_expected,
    load_layout,
    private_path_hits,
    project_metadata,
)


class PluginBundleContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.layout = load_layout()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.bundle = build(Path(cls.tmp.name) / "first")
        with zipfile.ZipFile(cls.bundle) as archive:
            cls.members = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
        cls.manifest = json.loads(cls.members[MANIFEST_NAME])

    def test_the_file_list_equals_the_layout_in_both_directions(self) -> None:
        expected = bundle_expected(self.layout) | {MANIFEST_NAME}
        actual = set(self.members)
        self.assertEqual(sorted(expected - actual)[:10], [], "the layout lists files the bundle lacks")
        self.assertEqual(sorted(actual - expected)[:10], [], "the bundle carries files the layout does not list")

    def test_no_member_has_an_excluded_path_part(self) -> None:
        """P05-32: excluded_path_parts applies to every path part, the file name included (the package_wheel.py rule)."""
        excluded = set(self.layout["excluded_path_parts"])
        hits = sorted(name for name in self.members if excluded & set(Path(name).parts))
        self.assertEqual(hits, [])

    def test_the_bundle_holds_the_d15_roots(self) -> None:
        required = (
            ".claude-plugin/plugin.json",
            ".codex-plugin/plugin.json",
            "hooks/hooks.json",
            ".mcp.json",
            "codex.mcp.json",
            "scripts/architect_runtime.py",
            "architect_framework/__init__.py",
            "contracts/index.yml",
            "exported_skills/architect-runtime/SKILL.md",
            "README.md",
        )
        for path in required:
            self.assertIn(path, self.members)
        self.assertNotIn("exported_skills/frame-lock.json", self.members)
        for prefix in ("commands/", "agents/", "exported_skills/domains/", "exported_skills/_shared/"):
            self.assertTrue(any(name.startswith(prefix) for name in self.members), prefix)
        self.assertFalse([n for n in self.members if n.startswith("architect_framework/console/")], "the frozen Console ships")

    def test_no_development_content_ships(self) -> None:
        for name in self.members:
            parts = set(Path(name).parts)
            self.assertFalse(parts & DEV_ONLY_PARTS, name)
            self.assertFalse(name.startswith("docs/"), name)
            leaf = Path(name).name
            self.assertFalse(name.endswith((".pyc", ".pyo")) or leaf == ".env" or leaf.startswith(".env."), name)
        self.assertEqual(sorted(n for n in self.members if n.startswith("scripts/")), ["scripts/architect_runtime.py"])
        self.assertNotIn(".claude-plugin/plugin.json.test", self.members)
        self.assertIsNotNone(_forbidden(".claude-plugin/plugin.json.test"))

    def test_the_manifest_lists_every_file_with_its_sha256(self) -> None:
        files = self.manifest["files"]
        self.assertEqual(set(files), set(self.members) - {MANIFEST_NAME})
        for name, digest in files.items():
            self.assertEqual(hashlib.sha256(self.members[name]).hexdigest(), digest, name)
        self.assertEqual(self.manifest["version"], str(project_metadata()["version"]))

    def test_two_builds_are_byte_identical(self) -> None:
        with tempfile.TemporaryDirectory() as other:
            second = build(Path(other) / "second")
            self.assertEqual(second.read_bytes(), self.bundle.read_bytes())

    def test_no_absolute_path_or_user_name_is_baked_in(self) -> None:
        self.assertEqual(private_path_hits(self.members), [])

    def test_the_version_is_the_same_in_every_place_it_is_written(self) -> None:
        version = str(project_metadata()["version"])
        init = (REPO_ROOT / "architect_framework" / "__init__.py").read_text(encoding="utf-8")
        found = re.search(r'__version__\s*=\s*"([^"]+)"', init)
        self.assertIsNotNone(found)
        self.assertEqual(found.group(1), version)  # type: ignore[union-attr]
        for manifest in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
            self.assertEqual(json.loads(self.members[manifest])["version"], version, manifest)
        self.assertEqual(self.members["VERSION"].decode("utf-8").strip(), version)
        self.assertIn(version, self.bundle.name)

    def test_host_files_name_only_files_the_bundle_carries(self) -> None:
        hooks = self.members["hooks/hooks.json"].decode("utf-8")
        mcp = self.members[".mcp.json"].decode("utf-8") + self.members["codex.mcp.json"].decode("utf-8")
        for text in (hooks, mcp):
            for relative in set(re.findall(r"scripts/[A-Za-z0-9_./-]+\.py", text)):
                self.assertIn(relative, self.members)


if __name__ == "__main__":
    unittest.main()
