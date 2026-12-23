"""`architect-runtime verify [workspace]`: the first-class check of a run (P02-08, DF-04, SPEC_08 S08.3, SPEC_07 S07.3).

Before this, the only way to run the Stage 4 gate and the receipt check from a command line was `console verify`, which needed the
Console. `verify` prints one JSON document and exits 0 when the run is verified (gate PASS and receipt VERIFIED), 1 when it is not,
2 on an error. It writes nothing: no key, no event, no state file.

A finished run is built once, through real `architect-cli mcp` processes with a key store outside the project (as in GJ-4).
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

from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS, make_project
from tests.e2e.test_gj4_process_restart import ProductDriver

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap"]
BLOCK_CONSOLE = (
    "import sys\n"
    "class _NoConsole:\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        if name == 'architect_framework.console' or name.startswith('architect_framework.console.'):\n"
    "            raise ImportError('the Console package is absent: ' + name)\n"
    "sys.meta_path.insert(0, _NoConsole())\n"
    "from architect_framework.interfaces.cli.main import main\n"
    "sys.exit(main(sys.argv[1:]))\n"
)


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


class VerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="aaf-verify-")
        cls.addClassCleanup(cls._tmp.cleanup)
        base = Path(cls._tmp.name)
        cls.keys = base / "key-store"
        cls.project = make_project(str(base))
        drivers: list[ProductDriver] = []
        cls.addClassCleanup(lambda: [d.server_process.process.kill() for d in drivers])
        first = ProductDriver(cls.project, cls.keys, workers=WORKERS, answers={"contexts": "orders"})
        drivers.append(first)
        first.drive(goal="document this project", max_steps=14, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        first.server_process.kill()
        second = ProductDriver(cls.project, cls.keys, workers=WORKERS, answers=ANSWERS)
        drivers.append(second)
        asked = second.call("architect_run_step")
        second.answer(asked["action"]["question"])
        for _ in range(12):
            response = second.call("architect_run_step")
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            second.respond(response["action"])
        else:  # pragma: no cover - a fixture failure, not a product result
            raise AssertionError("the fixture run did not reach Stage 4")
        finalize_after_critic(second)
        second.server_process.kill()

    def run_verify(self, *argv: str, workspace: Path | None = None, keys: Path | None = None, block_console: bool = False) -> tuple[int, dict[str, Any]]:
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT), "AAF_KEY_STORE": str(keys or self.keys)}
        command = [sys.executable, "-c", BLOCK_CONSOLE, "verify", *argv] if block_console else [*LAUNCHER, "verify", *argv]
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", cwd=workspace or ROOT, env=env, timeout=300)
        return done.returncode, json.loads(done.stdout) if done.stdout.strip() else {}

    def test_a_finished_run_verifies_with_the_console_package_absent(self) -> None:
        code, out = self.run_verify(str(self.project), block_console=True)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["status"], out["verified"]), ("VERIFIED", True))
        self.assertEqual(out["gate"]["status"], "PASS")
        self.assertEqual(out["receipt"]["status"], "VERIFIED")

    def test_verify_writes_nothing(self) -> None:
        before = (_tree_hash(self.project), _tree_hash(self.keys))
        self.run_verify(str(self.project))
        self.assertEqual((_tree_hash(self.project), _tree_hash(self.keys)), before)

    def test_the_workspace_defaults_to_the_current_folder(self) -> None:
        code, out = self.run_verify(workspace=self.project)
        self.assertEqual((code, out["status"]), (0, "VERIFIED"), out)

    def test_an_edited_page_is_not_verified(self) -> None:
        copy = Path(self._tmp.name) / "tampered"
        shutil.copytree(self.project, copy)
        page = next(p for p in sorted((copy / "architecture").rglob("*.md")))
        page.write_text(page.read_text(encoding="utf-8") + "\nAn edit made after the receipt was signed.\n", encoding="utf-8")
        code, out = self.run_verify(str(copy))
        self.assertEqual((code, out["status"], out["verified"]), (1, "NOT_VERIFIED", False), out)
        self.assertNotEqual(out["receipt"]["status"], "VERIFIED")

    def test_a_missing_key_store_is_unverifiable_and_no_key_is_created(self) -> None:
        empty = Path(self._tmp.name) / "no-keys"
        empty.mkdir()
        code, out = self.run_verify(str(self.project), keys=empty)
        self.assertEqual((code, out["status"]), (1, "NOT_VERIFIED"), out)
        self.assertEqual(out["receipt"]["status"], "UNVERIFIABLE_KEY_UNAVAILABLE")
        self.assertEqual(list(empty.rglob("*")), [], "verify must not create a key")

    def test_a_folder_without_a_run_is_not_verified(self) -> None:
        bare = Path(self._tmp.name) / "bare"
        bare.mkdir()
        code, out = self.run_verify(str(bare))
        self.assertEqual((code, out["status"], out["verified"]), (1, "NOT_VERIFIED", False), out)
        self.assertEqual(list(bare.rglob("*")), [], "verify must not create .aaf")

    def test_a_path_that_is_not_a_folder_is_an_error(self) -> None:
        code, out = self.run_verify(str(Path(self._tmp.name) / "does-not-exist"))
        self.assertEqual((code, out["status"]), (2, "ERROR"), out)


if __name__ == "__main__":
    unittest.main()
