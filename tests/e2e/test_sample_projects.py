"""The sample projects exist, are realistic, are clean, and start with no .aaf (task M1-03)."""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from tests.e2e.projects import ALL_PROJECTS, EXPECTED_FACTS, FIXTURES, PROJECT_NAMES, materialize


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


class SampleProjectTests(unittest.TestCase):
    def test_the_four_projects_are_present(self) -> None:
        self.assertEqual(ALL_PROJECTS, ("rest_backend", "frontend_app", "documents_only_brief", "versioned_api"))
        for name in ALL_PROJECTS:
            self.assertTrue((FIXTURES / name).is_dir(), name)

    def test_no_project_contains_a_workspace_directory_or_state(self) -> None:
        for name in ALL_PROJECTS:
            leftovers = [p for p in (FIXTURES / name).rglob("*") if p.name.startswith(".aaf")]
            self.assertEqual(leftovers, [], name)

    def test_each_project_is_big_enough_to_document(self) -> None:
        for name in ALL_PROJECTS:
            self.assertGreaterEqual(len(_files(FIXTURES / name)), 3, name)

    def test_the_projects_differ_in_kind(self) -> None:
        suffixes = {name: {p.suffix for p in _files(FIXTURES / name)} for name in PROJECT_NAMES}
        self.assertIn(".py", suffixes["rest_backend"])
        self.assertTrue({".tsx", ".ts"} <= suffixes["frontend_app"])
        self.assertEqual(suffixes["documents_only_brief"], {".md"})

    def test_python_sources_parse(self) -> None:
        for path in [*_files(FIXTURES / "rest_backend"), *_files(FIXTURES / "versioned_api")]:
            if path.suffix == ".py":
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def test_versioned_api_states_the_facts_a_journey_asserts(self) -> None:
        import yaml

        facts = EXPECTED_FACTS["versioned_api"]
        spec = yaml.safe_load((FIXTURES / "versioned_api" / "openapi.yaml").read_text(encoding="utf-8"))
        self.assertEqual(spec["info"]["version"], facts["openapi_version"])
        self.assertEqual(sorted(spec["paths"]), sorted(facts["routes"]))
        self.assertEqual([r for r, ops in spec["paths"].items() if ops["get"].get("deprecated")], facts["deprecated_routes"])
        server = (FIXTURES / "versioned_api" / facts["route_modules"][0]).read_text(encoding="utf-8")
        self.assertIn("/v1/books", server)
        self.assertIn("/v2/books", server)

    def test_no_secrets_in_any_project(self) -> None:
        self.assertEqual(SecretScanner().scan_path(FIXTURES), [])

    def test_materialize_copies_into_a_fresh_directory_without_state(self) -> None:
        for name in ALL_PROJECTS:
            with tempfile.TemporaryDirectory() as tmp:
                root = materialize(name, Path(tmp))
                self.assertEqual(len(_files(root)), len(_files(FIXTURES / name)))
                self.assertFalse((root / ".aaf").exists())

    def test_unknown_project_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            materialize("nope", Path(tempfile.gettempdir()))


if __name__ == "__main__":
    unittest.main()
