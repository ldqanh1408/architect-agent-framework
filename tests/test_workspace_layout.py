"""The single .aaf layout authority and the .gitignore entry (D-14, D-18, task M1-08)."""

from __future__ import annotations

import ast
import re
import tempfile
import unittest
from pathlib import Path

import yaml

import architect_framework  # noqa: F401  (binds the contract repository)
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for

ROOT = Path(__file__).resolve().parent.parent
SPEC = yaml.safe_load((ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))
AUTHORITY = "architect_framework/application/workspace_layout.py"
MIGRATED = (
    "application/stages/stage_runner.py",
    "interfaces/mcp/server.py",
    "application/orchestrator.py",
    "application/fsm/run_fsm.py",
    "interfaces/bootstrap.py",
    "application/kernel/atomic_commit.py",
    "application/kernel/state_seal.py",
)


class LayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_names_resolve_from_the_contract(self) -> None:
        layout = layout_for(self.root)
        self.assertEqual(layout.rel("source_inventory"), ".aaf/source-inventory.json")
        self.assertEqual(layout.rel("job_file", name="decide_DP-01"), ".aaf/jobs/decide_DP-01.json")
        self.assertEqual(layout.path("run_lock"), self.root.resolve() / ".aaf" / "run.lock")

    def test_an_unknown_name_is_an_error_not_a_guess(self) -> None:
        with self.assertRaises(KeyError):
            layout_for(self.root).rel("not_a_path")

    def test_every_declared_path_is_relative_and_stays_under_the_root(self) -> None:
        for name, tail in SPEC["paths"].items():
            self.assertFalse(Path(tail).is_absolute() or ".." in Path(tail).parts or tail.startswith("/"), name)

    def test_changing_the_contract_changes_every_path_with_no_code_edit(self) -> None:
        other = WorkspaceLayout(
            self.root, {**SPEC, "aaf_root": ".state", "paths": {**SPEC["paths"], "tree_preview": "tree/preview.json"}}
        )
        self.assertEqual(other.rel("tree_preview"), ".state/tree/preview.json")
        self.assertEqual(other.rel("source_inventory"), ".state/source-inventory.json")

    def test_migrated_modules_spell_no_control_directory_path(self) -> None:
        pattern = re.compile(r"\.aaf\b")
        for rel in MIGRATED:
            tree = ast.parse((ROOT / "architect_framework" / rel).read_text(encoding="utf-8"))
            docstrings = {
                id(node.body[0].value)
                for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body
                and isinstance(node.body[0], ast.Expr)
            }
            spelled = [
                node.value
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
                and pattern.search(node.value)
            ]
            self.assertEqual(spelled, [], rel)


class IgnoreEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.layout = layout_for(self.root)
        self.ignore = self.root / ".gitignore"

    def test_a_git_repository_without_an_ignore_file_gets_one(self) -> None:
        (self.root / ".git").mkdir()
        self.assertEqual(self.layout.ensure_ignored(), "created")
        self.assertEqual(self.ignore.read_text(encoding="utf-8"), ".aaf/\n")

    def test_an_existing_ignore_file_gets_the_entry_appended_once(self) -> None:
        self.ignore.write_bytes(b"node_modules/\n__pycache__")
        self.assertEqual(self.layout.ensure_ignored(), "added")
        self.assertEqual(self.ignore.read_bytes(), b"node_modules/\n__pycache__\n.aaf/\n")

    def test_a_repeat_run_changes_nothing(self) -> None:
        (self.root / ".git").mkdir()
        self.layout.ensure_ignored()
        before = self.ignore.read_bytes()
        self.assertEqual(self.layout.ensure_ignored(), "present")
        self.assertEqual(self.ignore.read_bytes(), before)

    def test_every_spelling_of_the_entry_counts_as_present(self) -> None:
        for spelling in (".aaf", ".aaf/", "/.aaf", "/.aaf/"):
            self.ignore.write_bytes(f"build/\n{spelling}\n".encode())
            before = self.ignore.read_bytes()
            self.assertEqual(self.layout.ensure_ignored(), "present", spelling)
            self.assertEqual(self.ignore.read_bytes(), before)

    def test_the_line_ending_style_of_the_file_is_kept(self) -> None:
        self.ignore.write_bytes(b"a/\r\nb/\r\n")
        self.layout.ensure_ignored()
        self.assertEqual(self.ignore.read_bytes(), b"a/\r\nb/\r\n.aaf/\r\n")

    def test_a_folder_that_is_not_a_git_repository_is_left_alone(self) -> None:
        self.assertEqual(self.layout.ensure_ignored(), "skipped_not_a_git_repository")
        self.assertFalse(self.ignore.exists())

    def test_starting_a_run_adds_the_entry_and_a_second_start_leaves_the_file_as_it_was(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        (self.root / ".git").mkdir()
        (self.root / "README.md").write_text("# Sample\n", encoding="utf-8")
        ArchitectMcpServer(self.root, harness="dsh").architect_run_start(goal="x")
        first = self.ignore.read_bytes()
        self.assertIn(b".aaf/", first)
        ArchitectMcpServer(self.root, harness="dsh").architect_run_start(goal="x")
        self.assertEqual(self.ignore.read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
