"""GJ-ONBOARD-01: install once, then onboard two folders with no config edit (task P03-09, SPEC_18 S18.8, S18.8.4).

`install --harness dsh` writes one MCP entry into a scratch DSH home. That entry is then run, unchanged, as DSH runs it: a fresh process per folder, the
folder being the only difference (the working directory; DSH sets no project variable and offers no roots). Each process binds to its own folder, the
per-folder check reports each, and `run_start` works in both. A folder with old runtime state is reported, set aside only on request with its pages
untouched, and then runs. Started from the home folder the server refuses with `ERR-WORKSPACE-NOT-A-PROJECT`.

The v4 fixture keeps its old runtime state in `legacy_state/` (a `.aaf` folder cannot be committed here); the test copies it to `.aaf` in a scratch folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

from tests.e2e.projects import materialize

ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
LEGACY = ROOT / "tests" / "fixtures" / "workspaces" / "v4_legacy"


def tree_hash(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


class OnboardTwoWorkspacesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.dsh_home = self.home / ".dsh"
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k not in ("AAF_WORKSPACE", "DSH_SESSION_ID")},
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "DSH_HOME": str(self.dsh_home),
            "PYTHONIOENCODING": "utf-8",
            "AAF_KEY_STORE": str(self.base / "key-store"),
        }
        done = subprocess.run([sys.executable, str(LAUNCHER), "--bootstrap", "install", "--harness", "dsh"], capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=ROOT, env=self.env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        patch = yaml.safe_load((self.dsh_home / "cordis.patch.yml").read_text(encoding="utf-8"))
        entry = next(item for row in patch for item in row["insert"] if "architect" in json.dumps(item).lower())
        self.command = [entry["config"]["command"], *entry["config"]["args"]]
        self.assertNotIn("--workspace", self.command, "the installed entry names no folder")
        self.assertEqual(self.command[-2:], ["--harness", "dsh"], "DSH sets no session signal, so the entry must say which host it is")

    # -- the installed MCP entry, as DSH runs it: same command, only the folder differs -----------------------------
    def server_call(self, folder: Path, tool: str = "architect_runs_observe", **arguments: Any) -> dict[str, Any]:
        process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", cwd=folder, env=self.env)
        try:
            assert process.stdin and process.stdout
            calls = [("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "dsh-test", "version": "0"}}), ("tools/call", {"name": tool, "arguments": arguments})]
            for number, (method, params) in enumerate(calls, start=1):
                process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}) + "\n")
                process.stdin.flush()
                answer = json.loads(process.stdout.readline())
            return answer["result"]["structuredContent"]  # type: ignore[no-any-return]
        finally:
            process.kill()
            process.wait(timeout=30)

    def onboard(self, folder: Path, *extra: str) -> dict[str, Any]:
        done = subprocess.run([sys.executable, str(LAUNCHER), "--bootstrap", "--workspace", str(folder), "onboard", *extra], capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=folder, env=self.env)
        return json.loads(done.stdout)  # type: ignore[no-any-return]

    def test_one_install_serves_two_folders_without_a_config_edit(self) -> None:
        shop = materialize("rest_backend", self.base)
        brief = materialize("documents_only_brief", self.base)
        patch_before = (self.dsh_home / "cordis.patch.yml").read_bytes()
        home_before = tree_hash(self.home)

        reports = [self.onboard(folder) for folder in (shop, brief)]
        self.assertEqual([Path(r["workspace"]) for r in reports], [shop.resolve(), brief.resolve()])
        self.assertTrue(reports[0]["sources"].get("code") and not reports[1]["sources"].get("code"), "each report describes its own folder")
        self.assertEqual(tree_hash(self.home), home_before, "onboarding wrote into the home folder")
        for folder in (shop, brief):
            self.assertFalse((folder / ".aaf").exists(), "onboarding wrote into the project folder")

        for folder in (shop, brief):
            seen = self.server_call(folder)
            self.assertEqual(Path(seen["user_view"]["workspace"]), folder.resolve(), "the server bound to another folder")

        for folder in (shop, brief):
            started = self.server_call(folder, "architect_run_start", goal="document this project")
            self.assertIn(started["status"], ("STARTED", "RESUMED"), started)
            self.assertEqual(Path(started["user_view"]["workspace"]), folder.resolve())
        self.assertEqual((self.dsh_home / "cordis.patch.yml").read_bytes(), patch_before, "a config was edited between the folders")

    def test_old_state_is_reported_set_aside_on_request_and_the_pages_stay_byte_identical(self) -> None:
        folder = self.base / "billing"
        shutil.copytree(LEGACY, folder)
        shutil.copytree(folder / "legacy_state", folder / ".aaf")
        shutil.rmtree(folder / "legacy_state")
        pages = tree_hash(folder / "architecture")
        seen = self.onboard(folder)
        self.assertEqual((seen["old_state"], seen["pages"]), ("unsupported", 1))
        self.assertIn("archive_legacy", seen["offers"])
        self.assertTrue((folder / ".aaf" / "pipeline-state.json").is_file(), "nothing was moved before the person said yes")
        moved = self.onboard(folder, "--archive-legacy")
        self.assertTrue(moved["archived_to"])
        self.assertTrue((folder / ".aaf-legacy-v4" / "pipeline-state.json").is_file())
        self.assertFalse((folder / ".aaf").exists(), "the old state was copied, not moved")
        self.assertEqual(tree_hash(folder / "architecture"), pages)
        started = self.server_call(folder, "architect_run_start", goal="document this project")
        self.assertIn(started["status"], ("STARTED", "RESUMED"), started)
        self.assertEqual(tree_hash(folder / "architecture"), pages)

    def test_starting_from_the_home_folder_is_refused(self) -> None:
        refused = self.server_call(self.home)
        self.assertEqual(refused["code"], "ERR-WORKSPACE-NOT-A-PROJECT")
        self.assertEqual(refused["user_view"]["next"], "Open your project folder in your assistant and run /architect-onboard again.")


if __name__ == "__main__":
    unittest.main()
