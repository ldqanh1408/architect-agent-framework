"""GJ-NEG-07: corrupt runtime state is ERR-STATE-CORRUPT; repair quarantines and rebuilds derivable state without silent reset (P06-32, SPEC_08 S08.7, SPEC_11 S11.3)."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.lease_store import LeaseStore
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.recovery import recovery_for
from architect_framework.domain.errors import StateCorruptError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.cli.main import main as cli_main
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))


def _cli_json(workspace: Path, *argv: str) -> tuple[int, dict[str, Any]]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli_main(["--workspace", str(workspace), *argv])
    return code, json.loads(out.getvalue())


class CorruptStateJourneyTests(unittest.TestCase):
    """GJ-NEG-07 on a real DSH one_call rest_backend run."""

    _base_tmp: tempfile.TemporaryDirectory[str]
    _approval_snapshot: Path
    _approval_request_id: str
    _stage3_snapshot: Path
    _stage3_job_id: str

    @classmethod
    def setUpClass(cls) -> None:
        cls._base_tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-neg-07-base-")
        base = materialize("rest_backend", Path(cls._base_tmp.name) / "project")
        driver = HostDriver(
            base,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="one_call",
            harness="dsh",
        )
        steps = driver.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        if steps[-1].state != "STAGE2_AWAITING_TREE_APPROVAL":
            raise AssertionError(f"expected STAGE2_AWAITING_TREE_APPROVAL, got {steps[-1].state!r}")
        action = driver.call("architect_run_step")["action"]
        if action.get("action") != "ASK_USER":
            raise AssertionError(f"expected ASK_USER action, got {action!r}")
        cls._approval_snapshot = base
        cls._approval_request_id = str(action["question"]["request_id"])

        stage3_ws = Path(cls._base_tmp.name) / "stage3"
        shutil.copytree(base, stage3_ws)
        s3_driver = HostDriver(
            stage3_ws,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="one_call",
            harness="dsh",
        )
        s3_driver.call("architect_ask_user", request_id=cls._approval_request_id, option_id="approve")
        s3_step = s3_driver.call("architect_run_step")
        cls._stage3_snapshot = stage3_ws
        cls._stage3_job_id = str(s3_step["action"]["job_id"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._base_tmp.cleanup()

    def _copy_ws(self, src: Path, label: str) -> Path:
        dest = Path(tempfile.mkdtemp(prefix=f"aaf-gj-neg-07-{label}-"))
        self.addCleanup(lambda: shutil.rmtree(dest, ignore_errors=True))
        shutil.copytree(src, dest, dirs_exist_ok=True)
        return dest

    def _at_stage3_wave(self, label: str) -> tuple[Path, HostDriver, dict[str, Any]]:
        ws = self._copy_ws(self._approval_snapshot, label)
        driver = HostDriver(
            ws,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="one_call",
            harness="dsh",
        )
        approved = driver.call("architect_ask_user", request_id=self._approval_request_id, option_id="approve")
        self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")
        stepped = driver.call("architect_run_step")
        action = stepped["action"]
        self.assertEqual((stepped["state"], action["action"], action["stage"]), ("STAGE3_WAVE_AUTHORING", "DISPATCH", "stage3"))
        return ws, driver, action

    def test_corrupt_runtime_json_reports_err_state_corrupt_naming_file(self) -> None:
        repo = ContractRepository(ROOT)

        # 1. Corrupt stage-execution.json -> ERR-STATE-CORRUPT on MCP and CLI, naming the file in error + recovery.artifact.
        ws_exec = self._copy_ws(self._stage3_snapshot, "exec")
        (ws_exec / ".aaf" / "stage-execution.json").write_text("{corrupt-exec", encoding="utf-8")
        driver_exec = HostDriver(ws_exec, host_shape="one_call", harness="dsh")
        with self.assertRaises(ToolError) as mcp_caught:
            driver_exec.call("architect_runs_observe")
        self.assertIn("ERR-STATE-CORRUPT", mcp_caught.exception.message)
        self.assertIn("stage-execution.json", mcp_caught.exception.message)

        code, cli_obs = _cli_json(ws_exec, "observe")
        self.assertEqual(code, 1)
        self.assertEqual(cli_obs["code"], "ERR-STATE-CORRUPT")
        self.assertIn("stage-execution.json", cli_obs["reason"])
        self.assertEqual(cli_obs["recovery"]["artifact"], ".aaf/stage-execution.json")
        self.assertEqual(cli_obs["recovery"]["next_command"]["cli"], "architect-cli repair")
        self.assertEqual(cli_obs["recovery"]["next_command"]["mcp"]["tool"], "architect_runs_control")

        # 2. Corrupt leases.json -> ERR-STATE-CORRUPT naming leases.json in error details and recovery_for.
        ws_lease = self._copy_ws(self._stage3_snapshot, "lease")
        (ws_lease / ".aaf" / "leases.json").write_text("{corrupt-lease", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as lease_caught:
            LeaseStore(ws_lease).active_count()
        self.assertEqual(lease_caught.exception.code, "ERR-STATE-CORRUPT")
        self.assertEqual(lease_caught.exception.details.get("file"), "leases.json")
        self.assertIn("leases.json", lease_caught.exception.message)
        rec = recovery_for(repo, lease_caught.exception.code, lease_caught.exception.message)
        self.assertEqual(rec["artifact"], ".aaf/leases.json")

        driver_lease = HostDriver(ws_lease, host_shape="one_call", harness="dsh")
        with self.assertRaises(ToolError) as stop_caught:
            driver_lease.call("architect_runs_control", action="stop")
        self.assertIn("ERR-STATE-CORRUPT", stop_caught.exception.message)
        self.assertIn("leases.json", stop_caught.exception.message)

        # 3. Corrupt pipeline-state.json -> ERR-STATE-CORRUPT on CLI and MCP, naming file in error + recovery.artifact.
        ws_canon = self._copy_ws(self._stage3_snapshot, "canon")
        bad_canon = "{corrupt-canonical"
        canon_path = ws_canon / ".aaf" / "pipeline-state.json"
        canon_path.write_text(bad_canon, encoding="utf-8")
        with self.assertRaises(StateCorruptError) as canon_caught:
            read_state_json(canon_path, "run_state")
        self.assertEqual(canon_caught.exception.code, "ERR-STATE-CORRUPT")
        self.assertEqual(canon_caught.exception.details.get("file"), "pipeline-state.json")
        code, cli_canon = _cli_json(ws_canon, "observe")
        self.assertEqual(code, 1)
        self.assertEqual(cli_canon["code"], "ERR-STATE-CORRUPT")
        self.assertIn("pipeline-state.json", cli_canon["reason"])
        self.assertEqual(cli_canon["recovery"]["artifact"], ".aaf/pipeline-state.json")
        self.assertEqual(canon_path.read_text(encoding="utf-8"), bad_canon)
        with self.assertRaises(StateCorruptError) as mcp_canon_caught:
            HostDriver(ws_canon, host_shape="one_call", harness="dsh")
        self.assertEqual(mcp_canon_caught.exception.code, "ERR-STATE-CORRUPT")
        self.assertIn("pipeline-state.json", mcp_canon_caught.exception.message)

        # 4. Corrupt subdirectory file (.aaf/receipts/<id>.json) -> ERR-STATE-CORRUPT + recovery_for without details preserves subdir.
        ws_receipt = self._copy_ws(self._stage3_snapshot, "receipt")
        receipt_path = ws_receipt / ".aaf" / "receipts" / "0123456789abcdef.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text("{corrupt-receipt", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as receipt_caught:
            read_state_json(receipt_path, "receipt")
        self.assertEqual(receipt_caught.exception.code, "ERR-STATE-CORRUPT")
        self.assertNotIn(ws_receipt.name, receipt_caught.exception.message)
        self.assertIn(".aaf/receipts/0123456789abcdef.json", receipt_caught.exception.message)
        receipt_rec = recovery_for(repo, receipt_caught.exception.code, receipt_caught.exception.message)
        self.assertEqual(receipt_rec["artifact"], ".aaf/receipts/0123456789abcdef.json")

    def test_repair_quarantines_under_timestamp_dir_and_rebuilds_projections_and_leases(self) -> None:
        ws, driver, action = self._at_stage3_wave("rebuild")
        aaf = ws / ".aaf"
        fsm_path = aaf / "run_fsm_state.json"
        exec_path = aaf / "stage-execution.json"
        lease_path = aaf / "leases.json"
        expected_fsm = fsm_path.read_bytes()
        expected_exec = exec_path.read_bytes()
        expected_leases = json.loads(lease_path.read_text(encoding="utf-8"))["leases"]
        self.assertTrue(expected_leases, "Stage 3 wave dispatch must persist a lease before corruption")

        bad_fsm = b"{bad-fsm"
        bad_exec = b"{bad-exec"
        bad_lease = b"{bad-lease"
        fsm_path.write_bytes(bad_fsm)
        exec_path.write_bytes(bad_exec)
        lease_path.write_bytes(bad_lease)

        repaired = driver.call("architect_runs_control", action="repair")
        self.assertEqual(repaired["status"], "SUCCESS")
        self.assertEqual(repaired["left_to_do"], [])
        self.assertEqual(len(repaired["quarantined"]), 3)
        self.assertEqual(list(aaf.glob("*.corrupt-*")), [])

        moved_paths = [ws / row["moved_to"] for row in repaired["quarantined"]]
        for moved in moved_paths:
            self.assertTrue(moved.is_file(), moved)
            self.assertEqual(moved.parent.parent, aaf / "quarantine", moved)
            self.assertIn(".aaf/quarantine/", moved.relative_to(ws).as_posix())
        by_name = {p.name: p.read_bytes() for p in moved_paths}
        self.assertEqual(by_name, {"run_fsm_state.json": bad_fsm, "stage-execution.json": bad_exec, "leases.json": bad_lease})

        self.assertEqual(fsm_path.read_bytes(), expected_fsm)
        self.assertEqual(exec_path.read_bytes(), expected_exec)
        rebuilt_leases = json.loads(lease_path.read_text(encoding="utf-8"))["leases"]
        self.assertIn(action["job_id"], rebuilt_leases)
        self.assertEqual(rebuilt_leases[action["job_id"]]["signature"], expected_leases[action["job_id"]]["signature"])
        self.assertEqual(rebuilt_leases[action["job_id"]]["status"], "active")

        rebuilt_kinds = {item["kind"] for item in repaired["rebuilt"]}
        self.assertTrue({"run_fsm_state", "stage_execution", "lease_store", "journal", "blockers", "envelopes"} <= rebuilt_kinds, rebuilt_kinds)

        observed = driver.call("architect_runs_observe")
        self.assertEqual(observed["current_state"], "STAGE3_WAVE_AUTHORING")

        # Rebuilt lease from .aaf/jobs/*.json still authorises the legitimate worker once and rejects replay.
        done = driver.run_worker(action)
        self.assertEqual(done["status"], "ACCEPTED")
        with self.assertRaises(ToolError) as replay_caught:
            driver.call(
                "architect_job_complete",
                job_id=action["job_id"],
                agent_id=action["lease"]["agent_id"],
                pages=None,
                payload={"status": "AUTHORED"},
                lease_token=action["lease"],
            )
        self.assertIn("ERR-LEASE-REPLAY", replay_caught.exception.message)

    def test_repair_cli_and_canonical_loss_leaves_blocked_without_silent_reset(self) -> None:
        ws_cli = self._copy_ws(self._stage3_snapshot, "cli-repair")

        # Leg A: CLI repair on derivable files rebuilds and unblocks CLI observe.
        expected_exec = (ws_cli / ".aaf" / "stage-execution.json").read_bytes()
        expected_leases = json.loads((ws_cli / ".aaf" / "leases.json").read_text(encoding="utf-8"))["leases"]
        (ws_cli / ".aaf" / "stage-execution.json").write_bytes(b"{corrupt-cli-exec")
        (ws_cli / ".aaf" / "leases.json").write_bytes(b"{corrupt-cli-lease")

        code, cli_rep = _cli_json(ws_cli, "repair")
        self.assertEqual((code, cli_rep["status"]), (0, "SUCCESS"))
        self.assertTrue(all(item["moved_to"].startswith(".aaf/quarantine/") for item in cli_rep["quarantined"]))
        self.assertEqual((ws_cli / ".aaf" / "stage-execution.json").read_bytes(), expected_exec)
        rebuilt_cli_leases = json.loads((ws_cli / ".aaf" / "leases.json").read_text(encoding="utf-8"))["leases"]
        self.assertIn(self._stage3_job_id, rebuilt_cli_leases)
        self.assertEqual(rebuilt_cli_leases[self._stage3_job_id]["signature"], expected_leases[self._stage3_job_id]["signature"])
        obs_code, obs_payload = _cli_json(ws_cli, "observe")
        self.assertEqual((obs_code, obs_payload["current_state"]), (0, "STAGE3_WAVE_AUTHORING"))

        # Leg B1: Corrupt canonical pipeline-state.json with run_fsm_state.json left on disk -> quarantined, BLOCKED, no silent reset.
        ws_orphan = self._copy_ws(self._stage3_snapshot, "orphan-canon")
        aaf_orphan = ws_orphan / ".aaf"
        (aaf_orphan / "pipeline-state.json").write_bytes(b"{corrupt-canon")

        code, orphan_rep = _cli_json(ws_orphan, "repair")
        self.assertEqual((code, orphan_rep["status"]), (0, "SUCCESS"))
        self.assertTrue(orphan_rep.get("blocked"))
        self.assertTrue(orphan_rep["left_to_do"])
        self.assertFalse((aaf_orphan / "pipeline-state.json").exists())
        self.assertTrue((aaf_orphan / "run_fsm_state.json").exists())
        self.assertEqual([Path(item["moved_to"]).name for item in orphan_rep["quarantined"]], ["pipeline-state.json"])

        for surface_check in (ws_orphan,):
            obs_code, obs_orphan = _cli_json(surface_check, "observe")
            self.assertEqual(obs_code, 0)
            self.assertEqual(obs_orphan["current_state"], "BLOCKED_NEEDS_RECONCILIATION")
            self.assertTrue(obs_orphan["reconciliation_required"])
            step_code, step_orphan = _cli_json(surface_check, "step")
            self.assertEqual(step_code, 1)
            self.assertEqual(
                (step_orphan["status"], step_orphan["code"], step_orphan["state"]),
                ("BLOCKED_NEEDS_RECONCILIATION", "ERR-STATE-RECONCILIATION-REQUIRED", "BLOCKED_NEEDS_RECONCILIATION"),
            )
            start_code, start_orphan = _cli_json(surface_check, "start", "--goal", "document this project", "--harness", "dsh")
            self.assertEqual(start_code, 1)
            self.assertEqual(
                (start_orphan["status"], start_orphan["code"], start_orphan["state"]),
                ("BLOCKED_NEEDS_RECONCILIATION", "ERR-STATE-RECONCILIATION-REQUIRED", "BLOCKED_NEEDS_RECONCILIATION"),
            )
        self.assertFalse((aaf_orphan / "pipeline-state.json").exists())

        mcp_orphan = HostDriver(ws_orphan, host_shape="one_call", harness="dsh")
        self.assertEqual(mcp_orphan.call("architect_runs_observe")["current_state"], "BLOCKED_NEEDS_RECONCILIATION")
        self.assertEqual(mcp_orphan.call("architect_run_step")["code"], "ERR-STATE-RECONCILIATION-REQUIRED")
        self.assertEqual(
            mcp_orphan.call("architect_run_start", goal="document this project")["code"],
            "ERR-STATE-RECONCILIATION-REQUIRED",
        )
        self.assertFalse((aaf_orphan / "pipeline-state.json").exists())

        # Leg B2: Corrupt canonical pipeline-state.json + corrupt run_fsm_state.json -> both quarantined, BLOCKED, no silent reset.
        ws_lost = self._copy_ws(self._stage3_snapshot, "lost-canon")
        aaf_lost = ws_lost / ".aaf"
        (aaf_lost / "run_fsm_state.json").write_bytes(b"{corrupt-fsm-too")
        (aaf_lost / "pipeline-state.json").write_bytes(b"{corrupt-canon")
        (aaf_lost / "stage-execution.json").write_bytes(b"{corrupt-exec-too")

        code, lost_rep = _cli_json(ws_lost, "repair")
        self.assertEqual((code, lost_rep["status"]), (0, "SUCCESS"))
        self.assertTrue(lost_rep.get("blocked"))
        self.assertTrue(lost_rep["left_to_do"])
        self.assertFalse((aaf_lost / "pipeline-state.json").exists())
        self.assertFalse((aaf_lost / "run_fsm_state.json").exists())
        self.assertFalse((aaf_lost / "stage-execution.json").exists())
        rebuilt_kinds = {item["kind"] for item in lost_rep["rebuilt"]}
        self.assertFalse({"run_fsm_state", "stage_execution", "execution_record", "checkpoint", "traceability_graph"} & rebuilt_kinds, rebuilt_kinds)
        q_files = {Path(item["moved_to"]).name: (ws_lost / item["moved_to"]).read_bytes() for item in lost_rep["quarantined"]}
        self.assertEqual(
            q_files,
            {
                "pipeline-state.json": b"{corrupt-canon",
                "run_fsm_state.json": b"{corrupt-fsm-too",
                "stage-execution.json": b"{corrupt-exec-too",
            },
        )
        self.assertTrue(all(item["moved_to"].startswith(".aaf/quarantine/") for item in lost_rep["quarantined"]))

        # Repeat repair + observe/step/start keep blocked=True and never invent canonical state.
        code2, lost_rep2 = _cli_json(ws_lost, "repair")
        self.assertEqual((code2, lost_rep2["status"]), (0, "SUCCESS"))
        self.assertTrue(lost_rep2.get("blocked"))
        obs_lost_code, obs_lost = _cli_json(ws_lost, "observe")
        self.assertEqual(obs_lost_code, 0)
        self.assertEqual(obs_lost["current_state"], "BLOCKED_NEEDS_RECONCILIATION")
        step_lost_code, step_lost = _cli_json(ws_lost, "step")
        self.assertEqual((step_lost_code, step_lost["code"]), (1, "ERR-STATE-RECONCILIATION-REQUIRED"))
        start_lost_code, start_lost = _cli_json(ws_lost, "start", "--goal", "document this project", "--harness", "dsh")
        self.assertEqual((start_lost_code, start_lost["code"]), (1, "ERR-STATE-RECONCILIATION-REQUIRED"))
        self.assertFalse((aaf_lost / "pipeline-state.json").exists())
        self.assertFalse((aaf_lost / "run_fsm_state.json").exists())


if __name__ == "__main__":
    unittest.main()
