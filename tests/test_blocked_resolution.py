"""P06-08: Leaving BLOCKED_NEEDS_HUMAN requires RESOLVED naming the marker and passing the gate (S02.4, S07.1)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS
from tests.test_run_recovery import cli_json

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
WEAK = "Notes for later: lunch is at noon.\n"


def _read_events(workspace: Path) -> list[dict]:
    path = layout_for(workspace).path("events")
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class BlockedResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        (self.project / "docs").mkdir(parents=True)
        self.source = self.project / "docs" / "notes.md"
        self.source.write_text(WEAK, encoding="utf-8")

    def _drive_to_stage1_block(self) -> tuple[HostDriver, dict]:
        driver = HostDriver(self.project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "orders", "UNK-STAGE0-STRUCTURE": "single notes document"})
        steps = driver.drive(goal="document this project", max_steps=14, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "BLOCKED_NEEDS_HUMAN")
        return driver, driver.transcript[-1]["response"]

    def test_step_on_blocked_run_without_resolved_returns_identical_recovery(self) -> None:
        driver, first_block = self._drive_to_stage1_block()
        self.assertEqual(first_block["code"], "ERR-STAGE-EVIDENCE-BLOCKED")
        self.assertEqual(first_block["action"]["details"]["recovery"], first_block["recovery"])

        events_before = _read_events(self.project)
        version_before = driver.server.fsm.state_version

        # Plain step via MCP without RESOLVED returns identical recovery and leaves state/version unchanged.
        second_block = driver.call("architect_run_step")
        self.assertEqual(second_block["status"], "BLOCKED")
        self.assertEqual(second_block["state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(second_block["code"], first_block["code"])
        self.assertEqual(second_block["blocked_reason"], first_block["blocked_reason"])
        self.assertEqual(second_block["recovery"], first_block["recovery"])
        self.assertEqual(second_block["action"]["details"]["recovery"], first_block["recovery"])
        self.assertEqual(driver.server.fsm.state_version, version_before)
        self.assertEqual(_read_events(self.project), events_before)

        # Plain step via CLI also returns identical recovery.
        code, cli_block = cli_json("--workspace", str(self.project), "step")
        self.assertEqual(code, 1)
        self.assertEqual(cli_block["code"], first_block["code"])
        self.assertEqual(cli_block["blocked_reason"], first_block["blocked_reason"])
        self.assertEqual(cli_block["recovery"], first_block["recovery"])
        self.assertEqual(cli_block["action"]["details"]["recovery"], first_block["recovery"])

    def test_gj3_blocked_and_resolved_flow(self) -> None:
        driver, first_block = self._drive_to_stage1_block()
        layout = layout_for(self.project)
        active_marker = layout.path("blocked_marker", name="stage1-evidence-incomplete")
        resolved_marker = layout.path("blocked_dir") / "resolved" / "stage1-evidence-incomplete.json"
        self.assertTrue(active_marker.is_file())
        self.assertFalse(resolved_marker.exists())
        self.assertEqual(first_block["action"]["details"]["recovery"], first_block["recovery"])

        # Rerun before fixing keeps BLOCKED_NEEDS_HUMAN and does not move the marker.
        still_blocked = driver.call("architect_run_step", rerun=True)
        self.assertEqual((still_blocked["status"], still_blocked["state"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN"))
        self.assertEqual(still_blocked["code"], "ERR-STAGE-EVIDENCE-BLOCKED")
        self.assertTrue(active_marker.is_file())
        self.assertFalse(resolved_marker.exists())

        # Fix the source and rerun: gate passes/dispatches audit:harvest, marker is archived, RESOLVED is logged.
        self.source.write_text(ORDERS, encoding="utf-8")
        resumed = driver.call("architect_run_step", rerun=True)
        self.assertEqual(resumed["state"], "STAGE1_HARVESTING")
        self.assertEqual(resumed["action"]["job_id"], "audit:harvest")
        self.assertFalse(active_marker.exists())
        self.assertTrue(resolved_marker.is_file())

        transitions = [e for e in _read_events(self.project) if e.get("event") == "state_transition"]
        resolved_events = [e for e in transitions if e.get("fsm_event") == "RESOLVED"]
        self.assertEqual(len(resolved_events), 1)
        self.assertEqual(resolved_events[0]["marker"], "stage1-evidence-incomplete")
        self.assertIn("stage1-evidence-incomplete", resolved_events[0]["reason"])
        self.assertEqual(resolved_events[0]["from"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(resolved_events[0]["to"], "STAGE1_HARVESTING")

    def test_leaving_blocked_requires_resolved_event_naming_marker(self) -> None:
        ws = Path(self._tmp.name) / "fsm_guard"
        ws.mkdir()
        fsm = RunFSM(CONTRACTS, ws)
        fsm.apply_event("COMPLETED", "start", expected_version=fsm.state_version, actor="runtime", stage="stage0")
        fsm.apply_event("COMPLETED", "probed", expected_version=fsm.state_version, actor="runtime", stage="stage0")
        fsm.apply_event(
            "BLOCKED",
            "stage1 blocked",
            expected_version=fsm.state_version,
            actor="stage1",
            code="ERR-STAGE-EVIDENCE-BLOCKED",
            marker="stage1-evidence-incomplete",
        )
        ver = fsm.state_version

        # Generic transition_to without RESOLVED is refused.
        with self.assertRaises(PipelineError) as exc1:
            fsm.transition_to("STAGE1_HARVESTING", "bypass", expected_version=ver)
        self.assertEqual(exc1.exception.code, "ERR-STAGE-PRECONDITION-FAILED")
        self.assertEqual(fsm.current_state, "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(fsm.state_version, ver)

        # RESOLVED without marker named in reason is refused.
        with self.assertRaises(PipelineError) as exc2:
            fsm.transition_to(
                "STAGE1_HARVESTING",
                "fixed it",
                expected_version=ver,
                fsm_event="RESOLVED",
                marker="stage1-evidence-incomplete",
            )
        self.assertEqual(exc2.exception.code, "ERR-STAGE-PRECONDITION-FAILED")

        # control resume from BLOCKED_NEEDS_HUMAN cannot bypass RESOLVED.
        server = ArchitectMcpServer(ws, contracts_dir=CONTRACTS)
        with self.assertRaises(PipelineError) as exc3:
            server.architect_runs_control(action="resume")
        self.assertEqual(exc3.exception.code, "ERR-STAGE-PRECONDITION-FAILED")
        self.assertEqual(server.fsm.current_state, "BLOCKED_NEEDS_HUMAN")

        # STOPPED is still legal from BLOCKED_NEEDS_HUMAN, and RESOLVED naming marker works.
        out = fsm.apply_event(
            "RESOLVED",
            "resolved stage1-evidence-incomplete",
            expected_version=ver,
            actor="runtime",
            marker="stage1-evidence-incomplete",
        )
        self.assertEqual(out, "STAGE1_HARVESTING")
        self.assertEqual(fsm.state_version, ver + 1)

    def test_rerun_on_precondition_block_stays_blocked_until_gate_passes(self) -> None:
        ws = Path(self._tmp.name) / "precond"
        ws.mkdir()
        server = ArchitectMcpServer(ws, contracts_dir=CONTRACTS)
        server.fsm.ensure_run_id()
        server.fsm.transition_to("STAGE0_PROBING", "start", expected_version=server.fsm.state_version)
        server.fsm.transition_to("STAGE1_HARVESTING", "stage1", expected_version=server.fsm.state_version)
        first = server.run_service.step()
        self.assertEqual((first["status"], first["state"], first["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-STAGE-PRECONDITION-FAILED"))
        self.assertEqual(first["action"]["details"]["recovery"], first["recovery"])

        layout = layout_for(ws)
        marker = layout.path("blocked_marker", name="stage1-precondition")
        self.assertTrue(marker.is_file())

        # Plain step repeats identical recovery.
        plain = server.run_service.step()
        self.assertEqual(plain["code"], first["code"])
        self.assertEqual(plain["recovery"], first["recovery"])

        # Rerun before fixing precondition stays BLOCKED_NEEDS_HUMAN.
        again = server.run_service.step(rerun=True)
        self.assertEqual((again["status"], again["state"], again["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-STAGE-PRECONDITION-FAILED"))
        self.assertTrue(marker.is_file())


if __name__ == "__main__":
    unittest.main()
