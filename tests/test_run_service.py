"""M12-01: the run use cases live in the application layer; the MCP tools only authorize and delegate."""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.run_service import RunService
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parents[1]
TOOLS_RUN = ROOT / "architect_framework" / "interfaces" / "mcp" / "tools_run.py"
SERVICE = ROOT / "architect_framework" / "application" / "run_service.py"
MAX_TOOLS_RUN_LINES = 200


class RunServiceMovedTests(unittest.TestCase):
    def test_the_tool_module_is_small_and_makes_no_transition(self) -> None:
        text = TOOLS_RUN.read_text(encoding="utf-8")
        self.assertLess(len(text.splitlines()), MAX_TOOLS_RUN_LINES)
        for forbidden in ("transition_to", "leader.step", "execute_current_stage", ".fsm."):
            self.assertNotIn(forbidden, text)

    def test_the_service_imports_no_interface_or_infrastructure(self) -> None:
        tree = ast.parse(SERVICE.read_text(encoding="utf-8"))
        modules = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertFalse([m for m in modules if ".interfaces" in m or ".infrastructure" in m])

    def test_the_server_delegates_start_and_step_to_the_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = ArchitectMcpServer(tmp)
            self.assertIsInstance(server.run_service, RunService)
            calls: list[tuple[str, tuple[object, ...]]] = []
            server.run_service.start = lambda *a: calls.append(("start", a)) or {"status": "STARTED"}  # type: ignore[method-assign,assignment]
            server.run_service.step = lambda *a: calls.append(("step", a)) or {"status": "STEPPED"}  # type: ignore[method-assign,assignment]
            self.assertEqual(server.architect_run_start("g", "standard", None)["status"], "STARTED")
            self.assertEqual(server.architect_run_step(None, None, True)["status"], "STEPPED")
            self.assertEqual([c[0] for c in calls], ["start", "step"])
            self.assertEqual(calls[1][1], (None, None, True))

    def test_an_unauthorized_caller_never_reaches_the_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = ArchitectMcpServer(tmp, stage_execution_authority=False, caller_role="user")
            server.run_service.start = lambda *a: self.fail("service reached")  # type: ignore[method-assign,assignment]
            with self.assertRaises(Exception):
                server.architect_run_start("g")

    def test_the_write_block_flag_lives_in_the_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            server = ArchitectMcpServer(tmp)
            self.assertFalse(server.run_service.writes_blocked)


if __name__ == "__main__":
    unittest.main()
