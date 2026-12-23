"""Tests for the lazy third-party import used to keep hook start-up fast (task M0-06)."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8")


class TestLazyImport(unittest.TestCase):
    def test_lazy_module_defers_execution_until_first_attribute_access(self) -> None:
        proc = _run(
            "import sys\n"
            "from architect_framework.domain.utils.lazy_import import lazy_module\n"
            "m = lazy_module('json.tool')\n"
            "before = type(m).__name__ == '_LazyModule'\n"
            "after = hasattr(m, 'main') and type(m).__name__ == 'module'\n"
            "print(before, after)\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.split(), ["True", "True"])

    def test_lazy_module_for_a_missing_package_raises_import_error(self) -> None:
        proc = _run(
            "from architect_framework.domain.utils.lazy_import import lazy_module\n"
            "try:\n    lazy_module('no_such_package_xyz')\nexcept ImportError:\n    print('ImportError')\n"
        )
        self.assertEqual(proc.stdout.strip(), "ImportError")

    def test_importing_the_cli_does_not_execute_jsonschema(self) -> None:
        proc = _run(
            "import sys\nimport architect_framework.interfaces.cli.main\nprint('jsonschema._format' in sys.modules)\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "False")

    def test_jsonschema_still_validates_after_lazy_import(self) -> None:
        proc = _run(
            "from architect_framework.infrastructure.skills.frame_catalog import _validator_for\n"
            'v = _validator_for(b\'{"type": "object", "required": ["a"]}\', \'x\')\n'
            "print(v.is_valid({'a': 1}), v.is_valid({}))\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.split(), ["True", "False"])

    def test_cli_help_renders_without_executing_jsonschema(self) -> None:
        """M12-18: the cheap path (``--help``) works AND still costs no schema validator.

        The first half is asserted elsewhere (tests/test_operator_docs.py runs ``--help`` for every verb), but never
        together with the cost: a regression that pulls ``jsonschema`` back to module scope would keep help green.
        """
        proc = _run(
            "import sys, io\n"
            "from contextlib import redirect_stdout\n"
            "from architect_framework.interfaces.cli.main import main\n"
            "buf = io.StringIO()\n"
            "try:\n"
            "    with redirect_stdout(buf):\n"
            "        main(['--help'])\n"
            "except SystemExit as exc:\n"
            "    assert exc.code == 0, exc.code\n"
            "assert 'usage:' in buf.getvalue()\n"
            "print('jsonschema._format' in sys.modules)\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "False")

    def test_the_server_binding_still_resolves_after_the_deferred_import(self) -> None:
        """M12-18: deferring the MCP server import must not break the commands that need it.

        ``build_server`` is the one place that reaches the server, so a function-local import there is only correct if
        the name still resolves and the real module (not a half-initialised proxy) comes back.
        """
        proc = _run(
            "import sys\n"
            "from pathlib import Path\n"
            "from architect_framework.interfaces.cli.main import build_server\n"
            "assert 'jsonschema._format' not in sys.modules, 'importing the CLI already paid for jsonschema'\n"
            "server = build_server('observe', Path('.'))\n"
            "print(type(server).__name__, 'jsonschema._format' in sys.modules)\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.split(), ["ArchitectMcpServer", "True"])


if __name__ == "__main__":
    unittest.main()
