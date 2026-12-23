"""P06-03: Rebuild projections from canonical pipeline-state + events + stage artifacts (S02.1, S08.7)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.state_repair import repair_runtime_state
from architect_framework.application.read_models.state_projections import (
    derive_blockers,
    derive_envelopes,
    derive_journal,
    rebuild_projections,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import StateCorruptError
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"


def _projection_bytes(workspace: Path) -> dict[str, bytes]:
    layout = layout_for(workspace)
    out: dict[str, bytes] = {}
    for key in ("run_fsm_state", "stage_execution", "checkpoint", "traceability_graph"):
        path = layout.path(key)
        if path.is_file():
            out[key] = path.read_bytes()
    blocked_dir = layout.path("blocked_dir")
    if blocked_dir.is_dir():
        for path in sorted(blocked_dir.glob("*.json")):
            out[f"blocked/{path.name}"] = path.read_bytes()
    return out


class TestStateProjections(unittest.TestCase):
    def _assert_rebuilt_matches_stored_byte_for_byte(self, project: Path, step_label: str) -> None:
        stored = _projection_bytes(project)
        self.assertIn("run_fsm_state", stored, f"{step_label}: run_fsm_state must exist")
        layout = layout_for(project)
        for key in stored:
            if key.startswith("blocked/"):
                (layout.path("blocked_dir") / key.split("/", 1)[1]).unlink()
            else:
                layout.path(key).unlink()

        rebuilt_report = rebuild_projections(project)
        rebuilt = _projection_bytes(project)
        self.assertEqual(
            sorted(rebuilt),
            sorted(stored),
            f"{step_label}: rebuilt projection keys {sorted(rebuilt)} != stored {sorted(stored)}",
        )
        for key, before_bytes in stored.items():
            self.assertEqual(
                rebuilt[key],
                before_bytes,
                f"{step_label}: rebuilt {key} differs from stored byte-for-byte",
            )
        self.assertEqual(rebuilt_report["read_models"]["journal"], derive_journal(layout))
        self.assertEqual(rebuilt_report["read_models"]["blockers"], derive_blockers(layout))
        self.assertEqual(rebuilt_report["read_models"]["envelopes"], derive_envelopes(layout))

    def test_rebuilt_projections_match_stored_byte_for_byte_after_every_gj1_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "orders"
            (project / "docs").mkdir(parents=True)
            (project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
            driver = HostDriver(
                project,
                workers=WORKERS,
                answers={"approve_tree": "approve", "contexts": "orders"},
            )
            response = driver.call("architect_run_start", goal="document this project", profile="standard")
            self._assert_rebuilt_matches_stored_byte_for_byte(project, f"start:{response.get('state')}")

            for idx in range(30):
                action = response.get("action") or {}
                if response.get("state") == "STAGE4_VERIFICATION_AND_JEV" or driver.respond(action) is None:
                    break
                response = driver.call("architect_run_step")
                self._assert_rebuilt_matches_stored_byte_for_byte(
                    project, f"step-{idx}:{response.get('state')}"
                )

            self.assertEqual(response.get("state"), "STAGE4_VERIFICATION_AND_JEV")
            finalized = finalize_after_critic(driver)
            self.assertEqual(finalized.get("state"), "FINALIZED_DONE")
            self._assert_rebuilt_matches_stored_byte_for_byte(project, "finalized:FINALIZED_DONE")

    def test_repair_rebuilds_projections_when_canonical_intact_and_blocks_when_lost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_intact = Path(tmp) / "intact"
            fsm = RunFSM(CONTRACTS, ws_intact)
            fsm.ensure_run_id()
            fsm.transition_to("STAGE0_PROBING", "start", expected_version=fsm.state_version)
            fsm.transition_to("STAGE1_HARVESTING", "probed", expected_version=fsm.state_version)

            layout = layout_for(ws_intact)
            expected_bytes = layout.path("run_fsm_state").read_bytes()
            layout.path("run_fsm_state").write_text("{corrupt", encoding="utf-8")

            report = repair_runtime_state(ws_intact, clock=lambda: 1700000000.0)
            self.assertEqual([q["kind"] for q in report["quarantined"]], ["run_state"])
            self.assertIn("run_fsm_state", {item["kind"] for item in report["rebuilt"]})
            self.assertEqual(report["left_to_do"], [])
            self.assertEqual(layout.path("run_fsm_state").read_bytes(), expected_bytes)

            ws_lost = Path(tmp) / "lost"
            fsm_lost = RunFSM(CONTRACTS, ws_lost)
            fsm_lost.ensure_run_id()
            fsm_lost.transition_to("STAGE0_PROBING", "start", expected_version=fsm_lost.state_version)
            lost_layout = layout_for(ws_lost)
            lost_layout.path("run_fsm_state").unlink()
            lost_layout.path("pipeline_state").write_text("{corrupt", encoding="utf-8")

            lost_report = repair_runtime_state(ws_lost, clock=lambda: 1700000001.0)
            self.assertEqual([q["kind"] for q in lost_report["quarantined"]], ["run_state"])
            self.assertFalse(lost_layout.path("run_fsm_state").exists())
            self.assertTrue(lost_report["left_to_do"])
            self.assertTrue(lost_report.get("blocked"))

    def test_rebuild_projections_fails_closed_on_corrupt_canonical_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            layout = layout_for(ws)
            layout.path("pipeline_state").parent.mkdir(parents=True, exist_ok=True)
            layout.path("pipeline_state").write_text("{broken", encoding="utf-8")
            with self.assertRaises(StateCorruptError) as caught:
                rebuild_projections(ws)
            self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")

            # Absent canonical state does not invent a projection file.
            layout.path("pipeline_state").unlink()
            result = rebuild_projections(ws)
            self.assertFalse(result["canonical_present"])
            self.assertEqual(result["rebuilt"], [])
            self.assertFalse(layout.path("run_fsm_state").exists())

    def test_blocked_markers_and_stage_execution_rebuilt_byte_for_byte(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        with tempfile.TemporaryDirectory() as tmp:
            ws_pre = Path(tmp) / "precondition"
            ws_pre.mkdir()
            server_pre = ArchitectMcpServer(ws_pre, contracts_dir=CONTRACTS)
            run_id = server_pre.fsm.ensure_run_id()
            for st in ("STAGE0_PROBING", "STAGE1_HARVESTING"):
                server_pre.fsm.transition_to(st, "advance", expected_version=server_pre.fsm.state_version)
            res_pre = server_pre.run_service.step()
            self.assertEqual(res_pre["state"], "BLOCKED_NEEDS_HUMAN")
            self.assertTrue(
                layout_for(ws_pre).path("blocked_marker", name="stage1-precondition").is_file()
            )
            self._assert_rebuilt_matches_stored_byte_for_byte(ws_pre, "stage1-precondition")

            # Stale blocked marker is cleared once state is not blocked.
            ws_stale = Path(tmp) / "stale"
            ws_stale.mkdir()
            server_stale = ArchitectMcpServer(ws_stale, contracts_dir=CONTRACTS)
            server_stale.fsm.ensure_run_id()
            server_stale.fsm.transition_to("STAGE0_PROBING", "start", expected_version=server_stale.fsm.state_version)
            stale = layout_for(ws_stale).path("blocked_marker", name="stale-block")
            stale.parent.mkdir(parents=True, exist_ok=True)
            stale.write_text('{"status": "BLOCKED"}', encoding="utf-8")
            rebuild_projections(ws_stale)
            self.assertFalse(stale.exists())

            # Stage 2 no-bounded-context block via RunService.step
            ws_s2 = Path(tmp) / "stage2-block"
            ws_s2.mkdir()
            server_s2 = ArchitectMcpServer(ws_s2, contracts_dir=CONTRACTS)
            server_s2.fsm.ensure_run_id()
            for st in ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED"):
                server_s2.fsm.transition_to(st, "advance", expected_version=server_s2.fsm.state_version)
            ledger_path = layout_for(ws_s2).path("canonical_ledger")
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            ledger_path.write_text(
                json.dumps({"schema_version": "aaf-canonical-ledger/v1", "ledger_sha256": "abc", "normative_clauses": []}),
                encoding="utf-8",
            )
            res_s2 = server_s2.run_service.step()
            self.assertEqual(res_s2["state"], "BLOCKED_NEEDS_HUMAN")
            self.assertTrue(
                layout_for(ws_s2).path("blocked_marker", name="stage2-no-bounded-context").is_file()
            )
            self._assert_rebuilt_matches_stored_byte_for_byte(ws_s2, f"stage2-block:{run_id}")

            # Stage 1 incomplete-evidence block via RunService.step (no second catalog derivation)
            from architect_framework.application.run_identity import bind_handshake
            from architect_framework.application.stages.stage0_probe import (
                Stage0ProbeService,
                write_project_passport,
            )

            ws_s1 = Path(tmp) / "stage1-block"
            (ws_s1 / "docs").mkdir(parents=True)
            (ws_s1 / "docs" / "notes.md").write_text("Plain prose with no architecture clauses.\n", encoding="utf-8")
            server_s1 = ArchitectMcpServer(ws_s1, contracts_dir=CONTRACTS)
            run_id_s1 = server_s1.fsm.ensure_run_id()
            layout_s1 = layout_for(ws_s1)
            bind_handshake(
                ws_s1, ROOT, run_id_s1, goal="document notes", layout=layout_s1, contracts_repo=server_s1.contracts_repo
            )
            server_s1.fsm.transition_to("STAGE0_PROBING", "start", expected_version=server_s1.fsm.state_version)
            server_s1.fsm.transition_to("STAGE1_HARVESTING", "probed", expected_version=server_s1.fsm.state_version)
            Stage0ProbeService(ws_s1, contracts_repo=server_s1.contracts_repo).refresh_inventory()
            write_project_passport(
                ws_s1,
                {
                    "schema": "aaf-project-passport/v3",
                    "workspace": str(ws_s1),
                    "primary": "notes",
                    "candidate_contexts": ["notes"],
                    "catalog": {},
                    "decision": {"rail": "deterministic", "verified": True, "confidence": 0.9, "choice": "notes"},
                },
            )
            res_s1 = server_s1.run_service.step()
            self.assertEqual(res_s1["state"], "BLOCKED_NEEDS_HUMAN")
            self.assertTrue(
                layout_s1.path("blocked_marker", name="stage1-evidence-incomplete").is_file()
            )
            self._assert_rebuilt_matches_stored_byte_for_byte(ws_s1, "stage1-evidence-incomplete")

    def test_repair_quarantines_and_rebuilds_checkpoint_and_traceability_graph(self) -> None:
        from architect_framework.application.stages.display_projections import project_display_artifacts
        from tests.test_repair_impact import synthetic_workspace

        ws = synthetic_workspace()
        self.addCleanup(lambda: __import__("shutil").rmtree(ws, ignore_errors=True))
        fsm = RunFSM(CONTRACTS, ws)
        fsm.ensure_run_id()
        for st in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
            "STAGE4_VERIFICATION_AND_JEV",
            "FINALIZED_DONE",
        ):
            fsm.transition_to(st, "advance", expected_version=fsm.state_version)
        waves_dir = layout_for(ws).path("waves_dir")
        waves_dir.mkdir(parents=True, exist_ok=True)
        (waves_dir / "batch_0.json").write_text(
            json.dumps({"batch_id": "batch_0", "wave": 0, "wave_name": "Wave 0", "pages": [{"path": "architecture/a.md"}]}),
            encoding="utf-8",
        )
        project_display_artifacts(ws)
        layout = layout_for(ws)
        expected_cp = layout.path("checkpoint").read_bytes()
        expected_tg = layout.path("traceability_graph").read_bytes()

        layout.path("checkpoint").write_text("{corrupt", encoding="utf-8")
        report_cp = repair_runtime_state(ws, clock=lambda: 1700000010.0)
        self.assertEqual([q["kind"] for q in report_cp["quarantined"]], ["checkpoint"])
        self.assertIn("checkpoint", {item["kind"] for item in report_cp["rebuilt"]})
        self.assertEqual(layout.path("checkpoint").read_bytes(), expected_cp)

        layout.path("traceability_graph").write_text("{corrupt", encoding="utf-8")
        report_tg = repair_runtime_state(ws, clock=lambda: 1700000011.0)
        self.assertEqual([q["kind"] for q in report_tg["quarantined"]], ["traceability_graph"])
        self.assertIn("traceability_graph", {item["kind"] for item in report_tg["rebuilt"]})
        self.assertEqual(layout.path("traceability_graph").read_bytes(), expected_tg)

        # Missing checkpoint with intact run_fsm_state still triggers rebuild.
        layout.path("checkpoint").unlink()
        report_missing = repair_runtime_state(ws, clock=lambda: 1700000012.0)
        self.assertEqual(report_missing["quarantined"], [])
        self.assertIn("checkpoint", {item["kind"] for item in report_missing["rebuilt"]})
        self.assertEqual(layout.path("checkpoint").read_bytes(), expected_cp)

        # Foreign V14 schema checkpoint is preserved byte-for-byte.
        foreign_bytes = json.dumps({"schema_version": "aaf-subagent-checkpoint/v1", "done_pages": ["x.md"]}).encode("utf-8")
        layout.path("checkpoint").write_bytes(foreign_bytes)
        report_foreign = repair_runtime_state(ws, clock=lambda: 1700000013.0)
        self.assertEqual(report_foreign["quarantined"], [])
        self.assertEqual(layout.path("checkpoint").read_bytes(), foreign_bytes)

    def test_display_projection_timestamp_stable_after_stop(self) -> None:
        from architect_framework.application.stages.display_projections import project_display_artifacts
        from tests.test_repair_impact import synthetic_workspace

        ws = synthetic_workspace()
        self.addCleanup(lambda: __import__("shutil").rmtree(ws, ignore_errors=True))
        fsm = RunFSM(CONTRACTS, ws)
        fsm.ensure_run_id()
        for st in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
        ):
            fsm.transition_to(st, "advance", expected_version=fsm.state_version)
        waves_dir = layout_for(ws).path("waves_dir")
        waves_dir.mkdir(parents=True, exist_ok=True)
        (waves_dir / "batch_0.json").write_text(
            json.dumps({"batch_id": "batch_0", "wave": 0, "wave_name": "Wave 0", "pages": [{"path": "architecture/a.md"}]}),
            encoding="utf-8",
        )
        project_display_artifacts(ws)
        layout = layout_for(ws)
        expected_cp = layout.path("checkpoint").read_bytes()
        expected_tg = layout.path("traceability_graph").read_bytes()

        fsm.transition_to("STOPPED_BY_USER", "user stopped", expected_version=fsm.state_version)
        layout.path("checkpoint").unlink()
        layout.path("traceability_graph").unlink()
        rebuild_projections(ws)
        self.assertEqual(layout.path("checkpoint").read_bytes(), expected_cp)
        self.assertEqual(layout.path("traceability_graph").read_bytes(), expected_tg)


if __name__ == "__main__":
    unittest.main()
