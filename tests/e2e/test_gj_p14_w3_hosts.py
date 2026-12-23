"""GJ-P14-W3: scripted T2 journeys and descriptor truth for `omp` and `openclaw` (P14-W3, S05.4, S06.5, S22.3)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping
from unittest import mock

import yaml
from jsonschema import Draft202012Validator

from architect_framework.application.dispatch_strategy import (
    agent_file_for,
    harness_descriptor,
    render_dispatch,
    render_dispatch_batches,
    run_scripted,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage3_pointer_prompt import MAX_SUBAGENT_PROMPT_CHARS
from architect_framework.domain.ports.harness_port import DispatchPlan
from architect_framework.infrastructure.harnesses.capability_sheet import claim_violations
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj_receipt_offline_verify import BLANK_JEV_ENV, _run_offline_verify, _tree_hash

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "harness_descriptor.schema.json").read_text(encoding="utf-8"))

WAVE3_SPECS: dict[str, dict[str, Any]] = {
    "omp": {
        "tool": "task",
        "label_key": "description",
        "prompt_key": "prompt",
        "marker_var": "OMP_SUBAGENT",
        "detect_var": "OMP_SESSION_ID",
        "runbook": "docs/operator/OWNER_RUNBOOK_OMP.md",
    },
    "openclaw": {
        "tool": "sessions_spawn",
        "label_key": "label",
        "prompt_key": "task",
        "marker_var": "OPENCLAW_IS_SUBAGENT",
        "detect_var": "OPENCLAW_SESSION_KEY",
        "runbook": "docs/operator/OWNER_RUNBOOK_OPENCLAW.md",
    },
}


class ScriptedWave3HostDriver(HostDriver):
    """HostDriver helper for W3 `per_job` harnesses (`omp`, `openclaw`) without modifying `tests/e2e/host_driver.py`."""

    def __init__(self, project: Path, *, harness: str, **kwargs: Any) -> None:
        if harness not in WAVE3_SPECS:
            raise DriverError(f"unknown W3 harness {harness!r}")
        super().__init__(project, harness=harness, host_shape=None, **kwargs)
        self.harness_id = harness
        self.spec = WAVE3_SPECS[harness]
        self.rendered_plans: list[DispatchPlan] = []

    def run_worker(self, action: Mapping[str, Any]) -> dict[str, Any]:
        job_id = str(action.get("job_id") or "")
        _, descriptor = harness_descriptor(self.harness_id, self.project)
        given = (action.get("details") or {}).get("host_call")
        if isinstance(given, Mapping):
            plan = DispatchPlan(**{k: given[k] for k in DispatchPlan.__dataclass_fields__ if k in given})
        else:
            plan = render_dispatch(
                self.harness_id,
                descriptor,
                [{"job_id": job_id, "label": job_id, "prompt": str(action.get("subagent_prompt") or "")}],
            )
        if plan.harness_id != self.harness_id:
            raise DriverError(f"host_call harness {plan.harness_id!r} != {self.harness_id!r}")
        if plan.tool != self.spec["tool"]:
            raise DriverError(f"host_call tool {plan.tool!r} != {self.spec['tool']!r}")
        if plan.strategy_kind != "native_parallel" or plan.run_in_background is not False or plan.max_parallel is not None:
            raise DriverError(f"unexpected DispatchPlan shape on {self.harness_id!r}: {plan}")
        calls = plan.args.get("calls")
        if not isinstance(calls, list) or not calls:
            raise DriverError(f"invalid per_job calls for {self.harness_id!r}: {calls!r}")
        self.rendered_plans.append(plan)

        labels: list[str] = []

        def host_call(tool: str, arguments: dict[str, Any]) -> str:
            if tool != self.spec["tool"]:
                raise DriverError(f"scripted host_call tool {tool!r} != {self.spec['tool']!r}")
            self.host_calls.append((tool, arguments))
            label = str(arguments.get(self.spec["label_key"]) or "")
            prompt = str(arguments.get(self.spec["prompt_key"]) or "")
            if not prompt:
                raise DriverError(f"empty prompt for {job_id!r}")
            if isinstance(given, Mapping):
                if len(prompt) > MAX_SUBAGENT_PROMPT_CHARS:
                    raise DriverError(f"pointer brief exceeds {MAX_SUBAGENT_PROMPT_CHARS} chars ({len(prompt)}) for {job_id!r}")
                expected_agent_file = agent_file_for(str(action.get("target_agent") or ""), plugin_root=ROOT)
                if expected_agent_file and expected_agent_file not in prompt:
                    raise DriverError(f"pointer brief for {self.harness_id!r} missing agent file {expected_agent_file!r}: {prompt}")
            labels.append(label)
            return "scripted-w3-host-ok"

        run_scripted(plan, host_call)
        if job_id not in labels:
            raise DriverError(f"host_call for {self.harness_id!r} did not carry {job_id!r}; got {labels}")
        return super().run_worker(action)


class P14W3HostJourneyTests(unittest.TestCase):
    def test_descriptors_honest_and_valid(self) -> None:
        validator = Draft202012Validator(SCHEMA)
        registry = HarnessRegistry(ROOT)
        for harness_id, spec in WAVE3_SPECS.items():
            raw = yaml.safe_load((ROOT / "contracts" / "harnesses" / f"{harness_id}.yml").read_text(encoding="utf-8"))
            self.assertEqual([e.message for e in validator.iter_errors(raw)], [], harness_id)
            self.assertIs(raw["host_verified"], False, harness_id)
            self.assertIsNone(raw["evidence_ref"], harness_id)
            self.assertNotIn("capabilities", raw, harness_id)
            self.assertEqual(claim_violations(raw, ROOT), [], harness_id)

            dispatch = raw["dispatch_strategy"]
            self.assertEqual(dispatch["conformance"], "supported_unverified", harness_id)
            self.assertEqual(dispatch["kind"], "native_parallel", harness_id)
            self.assertEqual(dispatch["tool_name"], spec["tool"], harness_id)
            self.assertEqual(dispatch["call_shape"], "per_job", harness_id)
            self.assertIsNone(dispatch["max_parallel"], harness_id)
            self.assertIs(dispatch["run_in_background"], False, harness_id)

            subagents = raw["subagents"]
            self.assertEqual(subagents["dispatch"], "native_parallel", harness_id)
            self.assertIs(subagents["named_agents"], False, harness_id)
            self.assertEqual(subagents["marker"], {"kind": "env", "name": spec["marker_var"]}, harness_id)
            self.assertIsNone(subagents["max_parallel"], harness_id)

            self.assertEqual(
                raw["hook_events"],
                {"PreToolUse": "none", "Stop": "none", "SessionStart": "none", "UserPromptSubmit": "none"},
                harness_id,
            )
            self.assertEqual(raw["enforcement_tier"], "server", harness_id)

            interaction = raw.get("interaction")
            self.assertIsInstance(interaction, dict, f"{harness_id}: missing interaction block")
            self.assertEqual(interaction["mode"], "chat_turn", harness_id)
            self.assertNotIn("tool_name", interaction, harness_id)

            # Unbounded by default (all 5 jobs together); explicit cap still splits deterministically.
            _, loaded = harness_descriptor(harness_id, registry=registry)
            jobs = [
                {
                    "job_id": f"wave--w1--job-{i}",
                    "label": f"wave--w1--job-{i}",
                    "prompt": f"job_file: .aaf/jobs/wave--w1--job-{i}.json",
                    "target_agent": "system-architect-agent",
                }
                for i in range(5)
            ]
            batches = render_dispatch_batches(harness_id, loaded, jobs)
            self.assertEqual([len(b.args["calls"]) for b in batches], [5], harness_id)
            capped = {**loaded, "subagents": {**loaded["subagents"], "max_parallel": 2}}
            self.assertEqual([len(b.args["calls"]) for b in render_dispatch_batches(harness_id, capped, jobs)], [2, 2, 1], harness_id)
            plan_one = render_dispatch(harness_id, loaded, jobs[:1])
            self.assertEqual(plan_one.tool, spec["tool"], harness_id)
            rendered_prompt = str(plan_one.args["calls"][0][spec["prompt_key"]])
            self.assertIn("agents/system-architect-agent.md", rendered_prompt, harness_id)
            self.assertLess(
                rendered_prompt.find("agents/system-architect-agent.md"),
                rendered_prompt.find(".aaf/jobs/wave--w1--job-0.json"),
                harness_id,
            )

            # Verify optional owner runbook if present in the checkout.
            runbook_path = ROOT / spec["runbook"]
            if runbook_path.is_file():
                runbook_text = runbook_path.read_text(encoding="utf-8")
                self.assertIn("experimental", runbook_text, harness_id)
                self.assertIn(f"--harness {harness_id}", runbook_text, harness_id)
                self.assertIn("verify", runbook_text, harness_id)

    def _assert_t2_journey_for_harness(self, harness_id: str) -> None:
        spec = WAVE3_SPECS[harness_id]
        with tempfile.TemporaryDirectory(prefix=f"aaf-p14-w3-{harness_id}-") as tmp:
            base = Path(tmp)
            project = materialize("rest_backend", base)
            key_store = base / "key-store"

            # Env detection & probe agree on descriptor truth.
            detected_id, detected_src, signals = HarnessRegistry(ROOT, project).detect_with_details(
                environ={spec["detect_var"]: f"{harness_id}-sess-1"}, workspace_root=project
            )
            self.assertEqual((detected_id, detected_src, signals), (harness_id, "detected", [spec["detect_var"]]))

            KeyProvider.reset()
            self.addCleanup(KeyProvider.reset)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(key_store)}):
                KeyProvider.install(RunKeyStore(project).durable_run_key())
                driver = ScriptedWave3HostDriver(
                    project,
                    harness=harness_id,
                    workers=WORKERS,
                    answers={"approve_tree": "approve", "contexts": CONTEXTS},
                )
                probe = driver.call("architect_harness_probe", harness=harness_id)
                self.assertEqual(
                    (probe["harness"], probe["status"], probe["dispatch_tool"], probe["dispatch_conformance"]),
                    (harness_id, "known", spec["tool"], "experimental"),
                )

                # Phase 1: start through Stage 2 approval gate; nothing written to architecture/ before approval.
                steps = driver.drive(goal="document rest_backend", max_steps=25, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
                self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL", harness_id)
                self.assertFalse((project / "architecture").exists(), harness_id)

                # Phase 2: approve plan with option_id, run Stage 3 waves to Stage 4.
                asked = driver.call("architect_run_step")["action"]
                self.assertEqual(asked["action"], "ASK_USER", harness_id)
                request = asked["question"]
                approved = driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
                self.assertTrue(approved["approval_verified"], harness_id)

                for _ in range(15):
                    response = driver.call("architect_run_step")
                    if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                        break
                    driver.respond(response["action"])
                else:
                    self.fail(f"{harness_id}: did not reach STAGE4_VERIFICATION_AND_JEV")

                # Phase 3: critic review and finalize.
                finalized = finalize_after_critic(driver)
                self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"), harness_id)

            # Assert scripted host calls used the exact descriptor tool and carried every completed worker job.
            completed_jobs = [
                t["arguments"]["job_id"]
                for t in driver.transcript
                if t["tool"] == "architect_job_complete" and not t["is_error"]
            ]
            self.assertTrue(completed_jobs, harness_id)
            self.assertEqual({tool for tool, _ in driver.host_calls}, {spec["tool"]}, harness_id)
            carried = [args[spec["label_key"]] for _, args in driver.host_calls]
            self.assertEqual(carried, completed_jobs, harness_id)
            self.assertTrue(list((project / "architecture").rglob("*.md")), harness_id)

            # Phase 4: fresh-process offline verification with network blocked writes nothing and returns VERIFIED.
            receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "FINALIZED_DONE", harness_id)
            before_project = _tree_hash(project)
            before_keys = _tree_hash(key_store)
            code, verified = _run_offline_verify(str(project), key_store=key_store, block_network=True)
            self.assertEqual(code, 0, (harness_id, verified))
            self.assertEqual((verified["status"], verified["verdict"], verified["verified"]), ("VERIFIED", "VERIFIED", True))
            self.assertEqual(_tree_hash(project), before_project, harness_id)
            self.assertEqual(_tree_hash(key_store), before_keys, harness_id)

            # Confirm the server is runnable via ArchitectMcpServer directly too.
            self.assertIsInstance(driver.server, ArchitectMcpServer)

    def test_omp_scripted_t2_journey_and_offline_verify(self) -> None:
        self._assert_t2_journey_for_harness("omp")

    def test_openclaw_scripted_t2_journey_and_offline_verify(self) -> None:
        self._assert_t2_journey_for_harness("openclaw")


if __name__ == "__main__":
    unittest.main()
