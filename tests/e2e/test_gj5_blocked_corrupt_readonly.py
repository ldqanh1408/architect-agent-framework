"""GJ-5: blocked, corrupt, and uninitialized runs read the same on MCP and the CLI (SPEC_11 S11.3, tier T2).

A blocked run (rest_backend with a context answer the harvest cannot satisfy), a corrupt-state run, and an
uninitialized workspace are read through the MCP tools and a real CLI process.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any


from architect_framework.application.kernel.state_seal import StateSealManager
from architect_framework.domain.errors import StateCorruptError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.gj5_support import cli_json, journey, mcp_call
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

_TMP = tempfile.TemporaryDirectory(prefix="aaf-gj5-bcr-")
_BASE = Path(_TMP.name)
_STATE: dict[str, Any] = {}
RECOVERY_KEYS = ("cause", "artifact", "next_command", "next_action")


def tearDownModule() -> None:
    _TMP.cleanup()


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _blocked() -> dict[str, Any]:
    """A run the harvest cannot satisfy: the first step that hits the gate blocks with its own code, and subsequent steps repeat identical recovery."""
    if "blocked" not in _STATE:
        project = materialize("rest_backend", _BASE / "blocked")
        driver = HostDriver(project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "endpoints"})
        response = driver.call("architect_run_start", goal="document this project", profile="standard")
        steps = []
        for _ in range(8):
            if response["state"] == "BLOCKED_NEEDS_HUMAN":
                break
            driver.respond(response["action"])
            response = driver.call("architect_run_step")
            steps.append(response)
        again = driver.call("architect_run_step")
        StateSealManager(project).release_run_lock()
        snapshot = _BASE / "blocked-snap"
        shutil.copytree(project, snapshot)
        _STATE["blocked"] = {"first": response, "again": again, "snapshot": snapshot}
    return _STATE["blocked"]  # type: ignore[no-any-return]


def _finalized() -> list[Any]:
    if "journey" not in _STATE:
        _STATE["journey"] = journey("documents_only_brief", _BASE / "journey")
    return _STATE["journey"]  # type: ignore[no-any-return]


def _block_view(response: dict[str, Any]) -> dict[str, Any]:
    return {k: response.get(k) for k in ("status", "state", "code", "blocked_reason", "recovery")}


class BlockedRunTests(unittest.TestCase):
    def test_a_blocked_run_has_a_code_and_a_recovery_the_cli_and_mcp_repeat_exactly(self) -> None:
        blocked = _blocked()
        self.assertEqual(blocked["first"]["state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(blocked["first"]["code"], "ERR-STAGE-EVIDENCE-BLOCKED")
        self.assertTrue(all(blocked["first"]["recovery"].get(k) for k in RECOVERY_KEYS), blocked["first"]["recovery"])
        snapshot: Path = blocked["snapshot"]
        mcp_step = HostDriver(shutil.copytree(snapshot, _BASE / "b-mcp")).call("architect_run_step")
        code, cli_step = cli_json(shutil.copytree(snapshot, _BASE / "b-cli"), "step")
        self.assertEqual(code, 1)
        self.assertEqual(_block_view(mcp_step), _block_view(cli_step))
        self.assertEqual(_block_view(mcp_step), _block_view(blocked["again"]))
        self.assertEqual(_block_view(mcp_step), _block_view(blocked["first"]))
        self.assertEqual(mcp_step["code"], "ERR-STAGE-EVIDENCE-BLOCKED")
        self.assertTrue(all(mcp_step["recovery"].get(k) for k in RECOVERY_KEYS))

    def test_the_blocked_state_and_stage_status_are_the_same_on_mcp_and_cli(self) -> None:
        snapshot: Path = _blocked()["snapshot"]
        mcp, (_, cli) = mcp_call(snapshot, "architect_runs_observe"), cli_json(snapshot, "observe")
        self.assertEqual(mcp, cli)
        self.assertEqual(mcp["current_state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(
            (mcp["artifacts"]["last_execution"]["stage"], mcp["artifacts"]["last_execution"]["status"]),
            ("stage1", "BLOCKED"),
        )


class CorruptStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        final = _finalized()[-1].snapshot
        cls.project = shutil.copytree(final, _BASE / "corrupt")
        (cls.project / ".aaf" / "pipeline-state.json").write_text("{not json", encoding="utf-8")

    def test_a_corrupt_state_file_gives_the_same_error_code_on_mcp_and_cli(self) -> None:
        with self.assertRaises(StateCorruptError) as raised:
            ArchitectMcpServer(self.project)
        code, cli = cli_json(self.project, "observe")
        self.assertEqual(code, 1)
        self.assertEqual((cli["status"], cli["code"]), ("ERROR", "ERR-STATE-CORRUPT"))
        self.assertEqual(raised.exception.code, cli["code"])
        self.assertTrue(all(cli["recovery"].get(k) for k in RECOVERY_KEYS), cli["recovery"])

    def test_after_repair_mcp_and_cli_agree_again(self) -> None:
        project = shutil.copytree(self.project, _BASE / "repaired")
        code, repaired = cli_json(project, "repair")
        self.assertEqual((code, repaired["status"]), (0, "SUCCESS"))
        self.assertEqual([q["kind"] for q in repaired["quarantined"]], ["run_state"])
        mcp, (_, cli) = mcp_call(project, "architect_runs_observe"), cli_json(project, "observe")
        self.assertEqual(mcp, cli)


class HonestAbsenceTests(unittest.TestCase):
    def test_a_workspace_without_a_run_is_uninitialized_for_mcp_and_cli(self) -> None:
        project = _BASE / "no-run"
        project.mkdir()
        mcp, (_, cli) = mcp_call(project, "architect_runs_observe"), cli_json(project, "observe")
        self.assertEqual(mcp, cli)
        self.assertEqual(mcp["current_state"], "UNINITIALIZED")
        self.assertFalse(any(e["exists"] for group in mcp["artifacts"]["stage_artifacts"].values() for e in group))


if __name__ == "__main__":
    unittest.main()
