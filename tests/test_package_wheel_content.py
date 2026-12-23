"""M6-01 (D-15): the wheel is built from pyproject.toml [tool.aaf.package] and its content is asserted."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import unittest
import zipfile
from pathlib import Path

import scripts.package_wheel as package_wheel
from tests.package_support import DEV_ONLY_PARTS, load_layout, private_path_hits, project_metadata, wheel_expected


class WheelContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.layout = load_layout()
        cls.project = project_metadata()
        cls.wheel = package_wheel.build()
        with zipfile.ZipFile(cls.wheel) as archive:
            cls.members = {name: archive.read(name) for name in archive.namelist()}
        name = str(cls.project["name"]).replace("-", "_")
        cls.dist_info = f"{name}-{cls.project['version']}.dist-info"

    def test_the_file_list_equals_the_layout_in_both_directions(self) -> None:
        payload = {n for n in self.members if not n.startswith(self.dist_info + "/")}
        expected = wheel_expected(self.layout)
        self.assertEqual(sorted(expected - payload)[:10], [])
        self.assertEqual(sorted(payload - expected)[:10], [])
        self.assertEqual(
            sorted(n for n in self.members if n.startswith(self.dist_info + "/")),
            sorted(
                f"{self.dist_info}/{leaf}"
                for leaf in ("METADATA", "RECORD", "WHEEL", "entry_points.txt", "licenses/LICENSE", "licenses/NOTICE")
            ),
        )

    def test_the_oracle_skips_every_excluded_or_dev_only_path_part(self) -> None:
        """P05-32: the independent oracle drops a file when any path part, the file name included, is excluded."""
        skipped = set(self.layout["excluded_path_parts"]) | DEV_ONLY_PARTS
        hits = sorted(rel for rel in wheel_expected(self.layout) if skipped & set(Path(rel).parts))
        self.assertEqual(hits, [])

    def test_package_data_is_inside_the_wheel(self) -> None:
        for prefix in (
            "contracts/index.yml",
            "contracts/harnesses/claude.yml",
            "exported_skills/domains/",
            "exported_skills/_shared/",
            "exported_skills/architect-runtime/",
        ):
            self.assertTrue(any(n.startswith(prefix) for n in self.members), prefix)
        self.assertNotIn("exported_skills/frame-lock.json", self.members)

    def test_the_console_is_not_in_the_wheel(self) -> None:
        """The Console is frozen and not part of 1.0.0 (P02-10): its package and its three Console-named modules are excluded."""
        self.assertFalse([n for n in self.members if n.startswith("architect_framework/console/")])
        for name in ("application/console_attested.py", "application/console_commands.py", "interfaces/console_composition.py"):
            self.assertNotIn(f"architect_framework/{name}", self.members)

    def test_entry_points_are_the_pyproject_scripts(self) -> None:
        text = self.members[f"{self.dist_info}/entry_points.txt"].decode("utf-8")
        for key, target in self.project["scripts"].items():
            self.assertIn(f"{key} = {target}", text)

    def test_metadata_carries_the_pyproject_version_and_dependencies(self) -> None:
        text = self.members[f"{self.dist_info}/METADATA"].decode("utf-8")
        self.assertIn(f"Version: {self.project['version']}", text)
        for dependency in self.project["dependencies"]:
            self.assertIn(f"Requires-Dist: {dependency}", text)
        self.assertIn(str(self.project["version"]), self.wheel.name)

    def test_record_hashes_every_member(self) -> None:
        rows = list(csv.reader(io.StringIO(self.members[f"{self.dist_info}/RECORD"].decode("utf-8"))))
        recorded = {row[0]: row[1] for row in rows if row}
        self.assertEqual(set(recorded), set(self.members))
        for name, digest in recorded.items():
            if name.endswith("/RECORD"):
                continue
            expected = "sha256=" + base64.urlsafe_b64encode(
                hashlib.sha256(self.members[name]).digest()
            ).decode().rstrip("=")
            self.assertEqual(digest, expected, name)

    def test_no_development_content_ships(self) -> None:
        for name in self.members:
            self.assertFalse(set(Path(name).parts) & DEV_ONLY_PARTS, name)
            self.assertFalse(name.endswith((".pyc", ".pyo")), name)
            self.assertFalse(name.startswith(("docs/", "scripts/")), name)

    def test_two_builds_are_byte_identical(self) -> None:
        first = self.wheel.read_bytes()
        self.assertEqual(package_wheel.build().read_bytes(), first)

    def test_no_absolute_path_or_user_name_is_baked_in(self) -> None:
        self.assertEqual(private_path_hits(self.members), [])


if __name__ == "__main__":
    unittest.main()
