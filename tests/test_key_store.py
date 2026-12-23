"""P02-22: the decision keys: where they are found, how they are written, and that no other module or output ever holds one (S04.3, S12.1 #2, #21).

Every key here is built at runtime from obviously fake parts. The user's real home is never read or written: each test passes its own
``home`` or sets HOME/USERPROFILE to a temp folder.
"""

from __future__ import annotations

import ast
import builtins
import contextlib
import inspect
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.infrastructure.llm.key_store import KEYS, SECRETS_NAME, KeyStore, permission_problem
from tests.frame_support import bundled_skill_fixture, pipeline_skill_fixture

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "architect_framework"
NO_KEYS = {name: "" for name in ("JEV_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY", "AAF_DECISION_API_KEY")}  # the machine may have real ones
FAKE = "FAKE" + "-key-" + "Z" * 20  # a value no scanner pattern knows, so only an exact search finds it


def make_readable_by_others(path: Path) -> None:
    if os.name == "nt":
        subprocess.run(["icacls", str(path), "/grant", "Everyone:R"], capture_output=True, text=True, check=True)
    else:
        path.chmod(0o644)


class StoreCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.workspace, self.home = self.root / "ws", self.root / "home"
        self.workspace.mkdir()
        self.home.mkdir()
        self.store = KeyStore(self.workspace, self.home)


class FindOrderTests(StoreCase):
    def test_env_then_workspace_then_user(self) -> None:
        self.store.set("decision", "user-value", here=False)
        self.assertEqual((self.store.find("decision", {}).source, self.store.find("decision", {}).value), ("user", "user-value"))
        self.store.set("decision", "workspace-value", here=True)
        self.assertEqual(self.store.find("decision", {}).source, "workspace")
        found = self.store.find("decision", {"AAF_DECISION_API_KEY": "env-value"})
        self.assertEqual((found.source, found.value, found.label), ("env", "env-value", "set (env)"))

    def test_only_the_single_canonical_env_name_is_accepted(self) -> None:
        self.assertEqual(self.store.find("decision", {}).source, "")
        self.assertEqual(self.store.find("decision", {}).label, "missing")
        self.assertEqual(self.store.find("decision", {"AAF_DECISION_API_KEY": "b"}).source, "env")
        for legacy in ("JEV_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY"):
            with self.subTest(legacy=legacy):
                self.assertEqual(self.store.find("decision", {legacy: "old"}).source, "")

    def test_labels_name_the_source_and_never_the_value(self) -> None:
        self.store.set("decision", FAKE, here=True)
        self.assertEqual(self.store.find("decision", {}).label, "set (workspace file)")
        self.assertNotIn(FAKE, self.store.find("decision", {}).label)

    def test_an_unknown_name_is_refused(self) -> None:
        for bad in ("openai", "jev"):
            with self.subTest(bad=bad), self.assertRaises(Exception) as caught:
                self.store.find(bad, {})
            self.assertEqual(caught.exception.code, "ERR-CONFIG-VALUE-INVALID")  # type: ignore[attr-defined]


class WriteTests(StoreCase):
    def test_a_workspace_key_sits_in_a_folder_that_ignores_itself(self) -> None:
        self.assertFalse((self.workspace / ".aaf").exists())
        path = self.store.set("decision", FAKE, here=True)
        self.assertEqual(path, self.workspace / ".aaf" / SECRETS_NAME)
        self.assertEqual((self.workspace / ".aaf" / ".gitignore").read_text(encoding="utf-8"), "*\n")

    def test_the_file_is_owner_only_and_nothing_is_left_behind(self) -> None:
        path = self.store.set("decision", FAKE, here=True)
        self.assertEqual(permission_problem(path), "")
        self.assertEqual(sorted(p.name for p in path.parent.iterdir() if p.name.startswith(".secrets-")), [])

    def test_setting_and_removing_the_single_decision_key(self) -> None:
        self.store.set("decision", "one", here=False)
        self.assertEqual(self.store.find("decision", {}).value, "one")
        self.assertTrue(self.store.remove("decision", here=False))
        self.assertEqual(self.store.find("decision", {}).source, "")
        self.assertFalse(self.store.remove("decision", here=False), "removing what is not there says so")

    def test_user_and_workspace_files_are_separate(self) -> None:
        self.store.set("decision", "u", here=False)
        self.assertFalse((self.workspace / ".aaf").exists())
        self.assertEqual(json.loads((self.home / ".aaf" / SECRETS_NAME).read_text(encoding="utf-8")), {"decision_api_key": "u"})

    def test_an_empty_or_multiline_key_writes_nothing(self) -> None:
        for bad in ("", "  ", "a\nb"):
            with self.subTest(bad=bad), self.assertRaises(Exception):
                self.store.set("decision", bad, here=True)
        self.assertFalse((self.workspace / ".aaf").exists())

    def test_a_broken_file_is_not_overwritten(self) -> None:
        (self.workspace / ".aaf").mkdir()
        target = self.workspace / ".aaf" / SECRETS_NAME
        target.write_text("{broken", encoding="utf-8")
        with self.assertRaises(Exception):
            self.store.set("decision", "x", here=True)
        self.assertEqual(target.read_text(encoding="utf-8"), "{broken")


class InsecureFileTests(StoreCase):
    def test_a_file_others_can_read_is_reported_and_never_used(self) -> None:
        path = self.store.set("decision", FAKE, here=True)
        self.assertEqual(self.store.problems(), [])
        make_readable_by_others(path)
        problems = self.store.problems()
        self.assertEqual([p["file"] for p in problems], ["workspace"])
        self.assertIn("readable by others", problems[0]["problem"])
        self.assertEqual(self.store.find("decision", {}).source, "", "an insecure file is not a key source")
        self.assertNotIn(FAKE, json.dumps(problems))

    def test_a_write_refuses_to_touch_an_insecure_file(self) -> None:
        path = self.store.set("decision", "first", here=True)
        make_readable_by_others(path)
        with self.assertRaises(Exception):
            self.store.set("decision", "second", here=True)

    def test_doctor_calls_it_an_error(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        path = self.store.set("decision", FAKE, here=True)
        make_readable_by_others(path)
        clean = {**NO_KEYS, "AAF_DECISION_RAIL": ""}
        with bundled_skill_fixture(), mock.patch.dict(os.environ, {**clean, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            report = ArchitectMcpServer(self.workspace).architect_doctor()
        self.assertEqual(report["status"], "UNHEALTHY")
        self.assertEqual(report["decision_rail"]["secrets_files"][0]["file"], "workspace")
        self.assertNotIn(FAKE, json.dumps(report))


class OnlyTheStoreOpensTheFileTests(unittest.TestCase):
    def test_no_other_module_spells_the_file_name(self) -> None:
        spellers = []
        for path in sorted(PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs and "secrets.json" in node.value.replace("\\.", "."):
                    spellers.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(
            sorted(set(spellers)),
            [
                "architect_framework/domain/utils/credential_patterns.py",
                "architect_framework/infrastructure/llm/key_store.py",
            ],
        )

    def test_every_open_of_the_file_comes_from_the_store(self) -> None:
        opened: list[tuple[str, list[str]]] = []
        real_open = builtins.open

        def spy(file, *args, **kwargs):  # noqa: ANN001
            if str(file).endswith(SECRETS_NAME):
                opened.append((str(file), [f.filename.replace("\\", "/") for f in inspect.stack()]))
            return real_open(file, *args, **kwargs)

        from architect_framework.interfaces.bootstrap import build_jev_gateway

        with tempfile.TemporaryDirectory() as tmp:
            workspace, home = Path(tmp) / "ws", Path(tmp) / "home"
            workspace.mkdir()
            home.mkdir()
            store = KeyStore(workspace, home)
            store.set("decision", FAKE, here=True)
            store.set("decision", FAKE, here=False)
            with mock.patch("builtins.open", spy), mock.patch("io.open", spy):
                store.find("decision", {})
                store.problems()
                build_jev_gateway(workspace, {}, home)
                store.remove("decision", here=False)
        self.assertTrue(opened, "the spy saw nothing: the test is not looking")
        self.assertTrue(all(any(c.endswith("infrastructure/llm/key_store.py") for c in callers) for _, callers in opened), "an open of the secrets file did not come through key_store.py")

    def test_the_scanner_classifies_the_file_by_name_only(self) -> None:
        from architect_framework.infrastructure.security.secret_scanner import SecretScanner

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / SECRETS_NAME).write_text("{}", encoding="utf-8")
            findings = SecretScanner().scan_path(folder)
        self.assertTrue(any(SECRETS_NAME in f for f in findings), findings)


class NoKeyEverLeavesTheStoreTests(unittest.TestCase):
    """Plant a fake key, run a whole journey, and look for it everywhere a run writes or says something."""

    def journey(self, *, key_in: str, env: dict[str, str]) -> tuple[Path, str]:
        from tests.e2e.critic_worker import finalize_after_critic
        from tests.e2e.host_driver import HostDriver
        from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
        from tests.e2e.test_stage1_audit_flow import ORDERS

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project, home = Path(tmp.name) / "orders", Path(tmp.name) / "home"
        (project / "docs").mkdir(parents=True)
        home.mkdir()
        (project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        base = {"HOME": str(home), "USERPROFILE": str(home), "AAF_DECISION_RAIL": "b", **NO_KEYS}
        if key_in == "workspace":
            KeyStore(project, home).set("decision", FAKE, here=True)
        outputs: list[str] = []
        with pipeline_skill_fixture(project), mock.patch.dict(os.environ, {**base, **env}):
            driver = HostDriver(project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "orders"})
            driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
            outputs.append(json.dumps(finalize_after_critic(driver), default=str))
            for tool in ("architect_doctor", "architect_runs_observe", "architect_harness_probe"):
                outputs.append(json.dumps(driver.call(tool), default=str))
            from architect_framework.interfaces.cli.main import main

            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                for argv in (["doctor"], ["config"], ["observe"], ["snapshot", "export", "--out", str(project.parent / "snap")]):
                    main(["--workspace", str(project), *argv])
            outputs.append(out.getvalue())
            outputs.append(json.dumps(driver.transcript, default=str))
        return project, "\n".join(outputs)

    def assert_nowhere(self, project: Path, outputs: str) -> None:
        self.assertNotIn(FAKE, outputs, "a key reached a tool result, a document or the CLI")
        leaked = []
        for path in project.rglob("*"):
            if path.is_file() and path.name != SECRETS_NAME and FAKE in path.read_bytes().decode("utf-8", "replace"):
                leaked.append(path.relative_to(project).as_posix())
        snapshot = project.parent / "snap"
        if snapshot.is_dir():
            leaked += [p.name for p in snapshot.rglob("*") if p.is_file() and FAKE in p.read_bytes().decode("utf-8", "replace")]
        self.assertEqual(leaked, [], f"the key is in: {leaked}")

    def test_a_workspace_file_key_is_in_no_output_log_event_receipt_job_or_export(self) -> None:
        project, outputs = self.journey(key_in="workspace", env={})
        self.assert_nowhere(project, outputs)
        self.assertIn("set (workspace file)", outputs)  # doctor says where the key is, never what it is
        self.assertEqual(json.loads((project / ".aaf" / SECRETS_NAME).read_text(encoding="utf-8"))["decision_api_key"], FAKE)

    def test_an_environment_key_is_in_no_output_log_event_receipt_job_or_export(self) -> None:
        project, outputs = self.journey(key_in="env", env={"AAF_DECISION_API_KEY": FAKE})
        self.assert_nowhere(project, outputs)
        self.assertIn("set (env)", outputs)

    def test_the_receipt_names_the_decision_model_and_no_key(self) -> None:
        project, _ = self.journey(key_in="workspace", env={})
        receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["decision_model"], {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"})


class CommandLineHasNoKeyArgumentTests(unittest.TestCase):
    def test_no_config_option_or_word_carries_a_key(self) -> None:
        from architect_framework.interfaces.cli.main import _parser

        config = next(a for a in _parser()._subparsers._group_actions[0].choices.items() if a[0] == "config")[1]
        options = {s for action in config._actions for s in action.option_strings}
        self.assertFalse({o for o in options if any(w in o for w in ("key", "token", "secret", "password"))}, options)
        self.assertEqual(set(KEYS), {"decision"})


if __name__ == "__main__":
    unittest.main()
