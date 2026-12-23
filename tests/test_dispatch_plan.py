"""The leader takes every job from contracts, and Stage 2 invents no contexts (CON-04, task M1-09)."""

from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

import yaml

import architect_framework  # noqa: F401  (binds the contract repository)
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService
from architect_framework.application.workspace_layout import layout_for

ROOT = Path(__file__).resolve().parent.parent
FSM = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
JOB_IDS = {entry["job_id"] for entry in FSM["dispatch"].values()}
CODE = (
    "application/orchestrator.py",
    "application/stages/stage0_probe.py",
    "application/stages/stage1_harvest.py",
    "application/stages/stage4_verify.py",
    "application/stages/stage_runner.py",
    "application/stages/stage_runner_steps.py",
    "application/stages/stage_runner_preflight.py",
    "application/stages/stage4_models.py",
    "application/stages/stage4_attestations.py",
    "application/stages/stage4_dag.py",
    "application/stages/stage4_receipt.py",
)


class PlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.plan = DispatchPlan(layout_for(self.root))

    def test_every_state_that_hands_out_a_job_names_a_declared_job(self) -> None:
        for state, name in FSM["state_dispatch"].items():
            self.assertIn(state, FSM["states"], state)
            self.assertIn(name, FSM["dispatch"], state)

    def test_a_task_job_carries_the_prompt_and_schema_of_its_task_contract(self) -> None:
        for name, entry in FSM["dispatch"].items():
            if not entry.get("task_kind"):
                continue
            task = yaml.safe_load(
                (ROOT / "contracts" / "tasks" / entry["task_kind"] / "task.yml").read_text(encoding="utf-8")
            )
            job = self.plan.job(name)
            self.assertEqual(job["subagent_prompt"], (ROOT / task["prompt_ref"]).read_text(encoding="utf-8"), name)
            self.assertEqual(job["output_schema_ref"], task["output_schema_ref"], name)
            self.assertTrue((ROOT / task["output_schema_ref"]).is_file(), name)

    def test_a_job_the_runtime_does_itself_says_so_and_names_no_schema(self) -> None:
        job = self.plan.job("tree")
        self.assertIsNone(job["task_kind"])
        self.assertIsNone(job["output_schema_ref"])
        self.assertIn("no worker result is expected", job["subagent_prompt"])

    def test_changing_the_contract_changes_the_job_with_no_code_edit(self) -> None:
        class Mutated:
            def __init__(self, inner: object) -> None:
                self.inner, self.root = inner, inner.root  # type: ignore[attr-defined]

            def load(self, name: str) -> dict:
                data = self.inner.load(name)  # type: ignore[attr-defined]
                if name == "pipeline-fsm":
                    data = {
                        **data,
                        "dispatch": {
                            **data["dispatch"],
                            "probe": {**data["dispatch"]["probe"], "job_id": "probe:other"},
                        },
                    }
                return data

            def load_file(self, rel: str) -> dict:
                return self.inner.load_file(rel)  # type: ignore[attr-defined]

        mutated = DispatchPlan(layout_for(self.root), Mutated(self.plan.repo))
        self.assertEqual(mutated.job("probe")["job_id"], "probe:other")
        self.assertEqual(mutated.job("probe")["write_scopes"], [".aaf/jobs/probe--other/"])
        self.assertEqual(self.plan.job("probe")["job_id"], "probe:initial")

    def test_every_job_says_who_does_it_and_only_worker_jobs_get_a_lease(self) -> None:
        self.assertEqual({e["executed_by"] for e in FSM["dispatch"].values()}, {"runtime", "worker"})
        self.assertEqual(self.plan.job("wave")["executed_by"], "worker")
        fsm = RunFSM(ROOT / "contracts", self.root)
        leader = UltraThinLeader(fsm, harness_id="dsh")
        leader.lease_factory = lambda job: {"job_id": job["job_id"], "token_id": f"tok-{job['job_id']}"}
        self.assertIsNone(leader._dispatch("UNINITIALIZED").lease)
        self.assertEqual(
            leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL").lease,
            {"job_id": "wave:batch_1", "token_id": "tok-wave:batch_1"},
        )

    def test_an_awaited_job_carries_its_input_and_the_schema_of_its_task(self) -> None:
        awaited = self.plan.awaited("wave", {"pages": ["architecture/a.md"]})
        self.assertEqual(awaited["input"], {"pages": ["architecture/a.md"]})
        self.assertEqual(awaited["output_schema"], self.plan.job("wave")["output_schema_ref"])
        self.assertIn(".aaf/jobs/wave_batch_1.json", awaited["write_scopes"])
        self.assertIn("architecture/a.md", awaited["write_scopes"])
        self.assertNotIn("architecture/**", awaited["write_scopes"])

    def test_write_scopes_follow_the_layout(self) -> None:
        self.assertEqual(self.plan.job("probe")["write_scopes"], [".aaf/jobs/probe--initial/"])
        self.assertEqual(self.plan.job("tree")["write_scopes"], [".aaf/tree-preview.json"])

    def test_the_leader_hands_out_the_job_of_its_state(self) -> None:
        fsm = RunFSM(ROOT / "contracts", self.root)
        envelope = UltraThinLeader(fsm, harness_id="dsh").step()
        job = self.plan.job("probe")
        self.assertEqual(
            (envelope.job_id, envelope.subagent_prompt, envelope.write_scopes, envelope.target_agent),
            (job["job_id"], job["subagent_prompt"], job["write_scopes"], job["target_agent"]),
        )
        self.assertEqual(envelope.details["output_schema_ref"], job["output_schema_ref"])

    def test_no_job_id_is_spelled_in_the_code_that_hands_out_or_records_jobs(self) -> None:
        for rel in CODE:
            tree = ast.parse((ROOT / "architect_framework" / rel).read_text(encoding="utf-8"))
            spelled = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value in JOB_IDS}
            self.assertEqual(spelled, set(), rel)


class Stage2Tests(unittest.TestCase):
    def test_no_candidate_context_means_no_domain_nodes_not_invented_ones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            preview = Stage2TreePlannerService(Path(tmp)).plan_tree(
                run_id="r", candidate_contexts=[], profile="minimal"
            )
            paths = [node.path for node in preview.nodes]
            # M3-02: the skeleton's context-free overview page is legitimate; no page may belong to a context.
            self.assertFalse([n.path for n in preview.nodes if n.context or n.source == "frame"], paths)
            for invented in ("core", "auth", "integration"):
                self.assertFalse([p for p in paths if invented in p], invented)

    def test_the_stage_blocks_with_a_cause_when_the_harvest_found_no_context(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        with tempfile.TemporaryDirectory() as tmp:
            service = ArchitectMcpServer(tmp).stage_execution
            output = service._stage2(run_id="r", profile="minimal")
            self.assertEqual((output["status"], output["code"]), ("BLOCKED", "ERR-STAGE-EVIDENCE-BLOCKED"))
            self.assertFalse(output["advance_allowed"])
            self.assertTrue(service.layout.path("blocked_marker", name="stage2-no-bounded-context").is_file())
            self.assertFalse(service.layout.path("tree_preview").exists())


if __name__ == "__main__":
    unittest.main()
