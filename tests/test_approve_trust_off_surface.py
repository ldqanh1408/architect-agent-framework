"""P02-13: ``approve`` and ``trust`` are not part of the v1 command line, and no shipped entry reaches the passkey or the attestation code.

Approval is a recorded answer to a structured request (P02-12); the digest-typing verb and the passkey trust pins have no job left.
The modules stay on disk until P05-12 deletes them; what this pins is that nothing a person or a host can start reaches them.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "architect_framework"
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
RETIRED_MODULES = (
    "architect_framework.application.kernel.passkey",
    "architect_framework.application.kernel.operator_attestation",
)


def run(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(LAUNCHER), *argv], capture_output=True, text=True, timeout=120, cwd=ROOT)


class RetiredVerbsAreUnknownTests(unittest.TestCase):
    def test_approve_is_not_a_command(self) -> None:
        for verb in (["approve"], ["approve", "--actor", "x"], ["trust", "list"], ["trust", "pin", "cred-1"], ["trust", "revoke", "cred-1"]):
            with self.subTest(argv=verb), tempfile.TemporaryDirectory() as tmp:
                done = run("--workspace", tmp, *verb)
                self.assertEqual(done.returncode, 2, done.stderr[-300:])
                self.assertIn("invalid choice", done.stderr)
                self.assertEqual(list(Path(tmp).iterdir()), [], "an unknown verb writes nothing")

    def test_the_parser_does_not_offer_them(self) -> None:
        from architect_framework.interfaces.cli.main import _parser

        offered = {name for action in _parser()._actions if getattr(action, "choices", None) for name in action.choices}
        self.assertFalse({"approve", "trust"} & offered, sorted(offered))

    def test_the_help_does_not_mention_them(self) -> None:
        text = run("--help").stdout
        self.assertNotRegex(text, r"\b(approve|trust)\b")


class NoShippedEntryReachesTheRetiredCodeTests(unittest.TestCase):
    def test_importing_every_shipped_entry_and_building_the_server_loads_neither_module(self) -> None:
        code = (
            "import sys, json, tempfile\n"
            "import importlib; main = importlib.import_module('architect_framework.interfaces.cli.main')\n"
            "from architect_framework.interfaces.mcp import server\n"
            "from architect_framework.interfaces import hooks, bootstrap\n"
            "with tempfile.TemporaryDirectory() as tmp:\n"
            "    main.build_server('start', tmp)\n"
            f"    print(json.dumps([m for m in {RETIRED_MODULES!r} if m in sys.modules]))\n"
        )
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1]), [], "a shipped entry loaded retired code")

    def test_a_workspace_check_and_a_doctor_run_load_neither_module(self) -> None:
        code = (
            "import sys, json, tempfile\n"
            "import importlib; main = importlib.import_module('architect_framework.interfaces.cli.main')\n"
            "with tempfile.TemporaryDirectory() as tmp:\n"
            "    main.main(['--workspace', tmp, 'verify'])\n"
            f"    print(json.dumps([m for m in {RETIRED_MODULES!r} if m in sys.modules]))\n"
        )
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1]), [], done.stderr[-300:])

    def test_no_shipped_module_imports_the_retired_cli_module(self) -> None:
        """`interfaces/cli/approve.py` is unreferenced by the package; only the Console composition may still name the factory."""
        offenders = []
        for path in PACKAGE.rglob("*.py"):
            if path.name == "approve.py" and path.parent.name == "cli":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module, *[f"{node.module}.{alias.name}" for alias in node.names]]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                if any(n == "architect_framework.interfaces.cli.approve" for n in names):
                    offenders.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(sorted(set(offenders)), [])


if __name__ == "__main__":
    unittest.main()
