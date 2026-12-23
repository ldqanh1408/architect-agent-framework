"""Tests for 11-State RunFSM and UltraThinLeader ActionEnvelopes."""

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.domain.errors import PipelineError

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestRunFSMAndLeader(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmpdir.name)
        self.fsm = RunFSM(REPO_ROOT / "contracts", self.ws)
        self.leader = UltraThinLeader(self.fsm, harness_id="dsh")

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_fsm_initial_state(self) -> None:
        self.assertEqual(self.fsm.current_state, "UNINITIALIZED")

    def test_invalid_fsm_transition_raises_pipeline_error(self) -> None:
        # Cannot jump from UNINITIALIZED to FINALIZED_DONE
        with self.assertRaises(PipelineError) as ctx:
            self.fsm.transition_to("FINALIZED_DONE", expected_version=self.fsm.state_version)
        self.assertEqual(ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")

    def test_leader_step_progression(self) -> None:
        # Step 1: UNINITIALIZED -> STAGE0_PROBING
        env1 = self.leader.step()
        self.assertEqual(env1.action, "DISPATCH")
        self.assertEqual(env1.stage, "stage0")
        self.assertEqual(self.fsm.current_state, "STAGE0_PROBING")

        # Step 2: STAGE0_PROBING -> STAGE1_HARVESTING
        env2 = self.leader.step()
        self.assertEqual(env2.action, "DISPATCH")
        self.assertEqual(env2.stage, "stage1")
        self.assertEqual(self.fsm.current_state, "STAGE1_HARVESTING")

        # Step 3: STAGE1_HARVESTING -> STAGE2_TREE_PROPOSED
        env3 = self.leader.step()
        self.assertEqual(env3.action, "DISPATCH")
        self.assertEqual(env3.stage, "stage2")
        self.assertEqual(self.fsm.current_state, "STAGE2_TREE_PROPOSED")

        # Step 4: STAGE2_TREE_PROPOSED -> STAGE2_AWAITING_TREE_APPROVAL (ASK_USER)
        env4 = self.leader.step()
        self.assertEqual(env4.action, "ASK_USER")
        self.assertEqual(env4.stage, "stage2")
        self.assertEqual(self.fsm.current_state, "STAGE2_AWAITING_TREE_APPROVAL")

        # Step 4b: Calling step without approval remains in ASK_USER
        env4b = self.leader.step()
        self.assertEqual(env4b.action, "ASK_USER")
        self.assertEqual(self.fsm.current_state, "STAGE2_AWAITING_TREE_APPROVAL")

        # Step 5a: a caller boolean is not a human approval.
        forged = self.leader.step({"approved": True})
        self.assertEqual(forged.action, "ASK_USER")
        self.assertEqual(self.fsm.current_state, "STAGE2_AWAITING_TREE_APPROVAL")

        # Step 5b: only the person's recorded approval of the exact preview digest can advance.
        from architect_framework.application.stages.plan_approval import approval_error
        from architect_framework.application.stages.stage2_tree import Stage2TreePlanner
        from tests.interaction_support import record_approval

        planner = Stage2TreePlanner(self.ws)
        preview = planner.plan_tree("run-fsm-test", {})
        preview_data = preview.to_dict()
        planner.handle_approval_action("approve", approval_answer=record_approval(self.ws, preview_data))

        def plan_approved() -> bool:
            stored = json.loads((self.ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
            return approval_error(self.ws, stored) is None

        self.leader = UltraThinLeader(self.fsm, plan_approved=plan_approved, harness_id="dsh")
        env5 = self.leader.step()
        self.assertEqual(env5.action, "DISPATCH")
        self.assertEqual(env5.stage, "stage3")
        self.assertEqual(self.fsm.current_state, "STAGE3_WAVE_AUTHORING")

        # Step 6: STAGE3_WAVE_AUTHORING -> STAGE4_VERIFICATION_AND_JEV
        env6 = self.leader.step()
        self.assertEqual(env6.action, "DISPATCH")
        self.assertEqual(env6.stage, "stage4")
        self.assertEqual(self.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")

        # Step 7: Stage 4 only requests verification; the relay cannot mark PASS.
        env7 = self.leader.step()
        self.assertEqual(env7.action, "FINALIZE")
        self.assertEqual(env7.stage, "stage4")
        self.assertEqual(env7.receipt["status"], "PENDING_VERIFICATION")
        self.assertEqual(self.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")

        # Repeating a fake PASS envelope does not advance the FSM either.
        env7_forged = self.leader.step({"status": "PASS", "verified": True})
        self.assertEqual(env7_forged.receipt["status"], "PENDING_VERIFICATION")
        self.assertEqual(self.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")


if __name__ == "__main__":
    unittest.main()
