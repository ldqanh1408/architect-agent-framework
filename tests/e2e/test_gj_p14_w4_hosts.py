"""GJ-P14-W4: Scripted T2 journeys and descriptor truth for W4 hosts (cursor, opencode, kilocode, hermes, pi, generic).

Exercises:
- Schema, label, interaction, subagents, hook_events, and capability-honesty truth (SPEC_22 S22.3, SPEC_06 S06.5, SPEC_05 S05.7)
- Full scripted T2 E2E journeys to FINALIZED_DONE + offline `architect-runtime verify` for `cursor`, `kilocode`, `hermes`, `pi`
- Subagent dispatch call rendering (`render_dispatch` / `run_scripted`) and hook `POL-LEADER-NO-JOB` / `ERR-JOB-NOT-FROM-SUBAGENT` for env-marker hosts
- Negative `ERR-HARNESS-NO-SUBAGENTS` refusal for `generic` and direct `opencode` (keeping `generic.yml` without `subagents`)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping
from unittest import mock

import yaml
from jsonschema import Draft202012Validator

from architect_framework.application.dispatch_strategy import (
    has_subagents,
    render_dispatch,
    require_subagents,
    run_scripted,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage4_receipt import helper_agents_report_line
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.ports.harness_port import DispatchPlan
from architect_framework.infrastructure.harnesses.capability_sheet import claim_violations
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from architect_framework.interfaces import hooks
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
HARNESS_DIR = ROOT / "contracts" / "harnesses"
SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "harness_descriptor.schema.json").read_text(encoding="utf-8"))
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}

W4_PARALLEL_HOSTS = {
    "cursor": {
        "tool": "Task",
        "call_shape": "per_job",
        "max_parallel": None,
        "marker_kind": "none",
        "marker_name": "",
        "expected_receipt_marker": "none",
        "detect_env": "CURSOR_PLUGIN_ROOT",
        "config_dir": ".cursor",
    },
    "kilocode": {
        "tool": "new_task",
        "call_shape": "per_job",
        "max_parallel": None,
        "marker_kind": "env",
        "marker_name": "KILOCODE_SUBTASK",
        "expected_receipt_marker": "env:KILOCODE_SUBTASK",
        "detect_env": "KILOCODE_PLUGIN_ROOT",
        "config_dir": ".kilocode",
    },
    "hermes": {
        "tool": "delegate_task",
        "call_shape": "one_call",
        "max_parallel": None,
        "marker_kind": "env",
        "marker_name": "HERMES_SUBAGENT",
        "expected_receipt_marker": "env:HERMES_SUBAGENT",
        "detect_env": "HERMES_PLUGIN_ROOT",
        "config_dir": ".hermes",
    },
    "pi": {
        "tool": "subagent",
        "call_shape": "one_call",
        "max_parallel": None,
        "marker_kind": "env",
        "marker_name": "PI_SUBAGENT",
        "expected_receipt_marker": "env:PI_SUBAGENT",
        "detect_env": "PI_PLUGIN_ROOT",
        "config_dir": ".pi",
    },
}


class Wave4HostDriver(HostDriver):
    """HostDriver subclass verifying W4 `details.host_call` dispatch and optional env subagent hooks."""

    def __init__(self, project: Path, *, harness: str, descriptor: Mapping[str, Any], **kwargs: Any) -> None:
        super().__init__(project, harness=harness, host_shape=None, **kwargs)
        self.harness = harness
        self.descriptor = dict(descriptor)
        self.wave4_host_calls: list[tuple[str, dict[str, Any]]] = []
        self.envelope_host_calls: list[str] = []
        self.leader_denials: list[dict[str, Any]] = []
        self.worker_allows: list[dict[str, Any]] = []

    def _verify_host_call(self, action: Mapping[str, Any]) -> None:
        job_id = str(action.get("job_id") or "")
        given = (action.get("details") or {}).get("host_call")
        if isinstance(given, Mapping):
            self.envelope_host_calls.append(job_id)
            plan = DispatchPlan(**{k: given[k] for k in DispatchPlan.__dataclass_fields__ if k in given})
        else:
            plan = render_dispatch(
                self.harness,
                self.descriptor,
                [{"job_id": job_id, "label": job_id, "prompt": str(action.get("subagent_prompt") or "")}],
            )
        spec = self.descriptor["dispatch_strategy"]
        if plan.harness_id != self.harness:
            raise DriverError(f"host_call harness_id={plan.harness_id!r}, expected {self.harness!r}")
        if plan.tool != spec["tool_name"]:
            raise DriverError(f"host_call tool={plan.tool!r}, expected {spec['tool_name']!r}")
        if plan.strategy_kind != spec["kind"]:
            raise DriverError(f"host_call strategy_kind={plan.strategy_kind!r}, expected {spec['kind']!r}")
        if plan.max_parallel != spec["max_parallel"]:
            raise DriverError(f"host_call max_parallel={plan.max_parallel!r}, expected {spec['max_parallel']!r}")
        if plan.run_in_background is not False:
            raise DriverError(f"host_call run_in_background={plan.run_in_background!r}, expected False")

        seen_ids: list[str] = []

        def host_call(tool: str, arguments: dict[str, Any]) -> str:
            if tool != spec["tool_name"]:
                raise DriverError(f"unexpected tool {tool!r} for {self.harness!r}")
            self.wave4_host_calls.append((tool, arguments))
            if self.harness == "cursor":
                if arguments.get("subagent_type") != "general-purpose":
                    raise DriverError(f"cursor expected subagent_type='general-purpose', got {arguments!r}")
                seen_ids.append(str(arguments.get("description") or ""))
            elif self.harness == "kilocode":
                if arguments.get("mode") != "architect" or not arguments.get("message"):
                    raise DriverError(f"kilocode expected mode='architect' and message, got {arguments!r}")
                if job_id in str(arguments["message"]):
                    seen_ids.append(job_id)
            elif self.harness == "hermes":
                tasks = arguments.get("tasks") or []
                if not isinstance(tasks, list) or not tasks or (plan.max_parallel is not None and len(tasks) > plan.max_parallel):
                    raise DriverError(f"hermes invalid tasks payload: {arguments!r}")
                for item in tasks:
                    if not item.get("goal"):
                        raise DriverError(f"hermes task missing goal: {item!r}")
                    seen_ids.append(str(item.get("context") or ""))
            elif self.harness == "pi":
                tasks = arguments.get("tasks") or []
                if not isinstance(tasks, list) or not tasks or (plan.max_parallel is not None and len(tasks) > plan.max_parallel):
                    raise DriverError(f"pi invalid tasks payload: {arguments!r}")
                for item in tasks:
                    if item.get("agent") != "system-architect-agent" or not item.get("task"):
                        raise DriverError(f"pi invalid task entry: {item!r}")
                    if not (ROOT / "agents" / f"{item['agent']}.md").is_file():
                        raise DriverError(f"pi agent file missing: agents/{item['agent']}.md")
                    if job_id in str(item["task"]):
                        seen_ids.append(job_id)
            return "scripted-host-ok"

        run_scripted(plan, host_call)
        if job_id not in seen_ids:
            raise DriverError(f"{self.harness}: host_call did not carry job {job_id!r}: {seen_ids!r}")

    def _exercise_env_marker_hook(self, action: Mapping[str, Any]) -> None:
        sub = self.descriptor.get("subagents") or {}
        marker = sub.get("marker") or {}
        if marker.get("kind") != "env":
            return
        marker_var = str(marker["name"])
        job_id = str(action.get("job_id") or "")
        lease = dict(action.get("lease") or {})
        agent = str(lease.get("agent_id") or action.get("target_agent") or "worker")
        payload = {
            "session_id": f"gj-w4-{self.harness}",
            "cwd": str(self.project),
            "hook_event_name": "PreToolUse",
            "tool_name": "architect_job_complete",
            "tool_input": {"job_id": job_id, "agent_id": agent, "lease_token": lease},
        }
        with mock.patch.dict(os.environ, {marker_var: ""}, clear=False):
            deny_out = hooks.run_hook(
                "pre-tool-use", self.harness, json.dumps(payload), workspace=self.project, root=ROOT
            )
        self.leader_denials.append({"job_id": job_id, "code": deny_out.code, "stdout": deny_out.stdout})
        with mock.patch.dict(os.environ, {marker_var: "1"}, clear=False):
            allow_out = hooks.run_hook(
                "pre-tool-use", self.harness, json.dumps(payload), workspace=self.project, root=ROOT
            )
        self.worker_allows.append({"job_id": job_id, "code": allow_out.code, "stdout": allow_out.stdout})

    def run_worker(self, action: Mapping[str, Any]) -> dict[str, Any]:
        self._verify_host_call(action)
        self._exercise_env_marker_hook(action)
        return super().run_worker(action)


def _offline_verify(project: Path, key_store: Path) -> tuple[int, dict[str, Any]]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "AAF_WORKSPACE"}
    env.update(
        {
            **BLANK_JEV_ENV,
            "PYTHONUTF8": "1",
            "PYTHONPATH": str(ROOT),
            "AAF_KEY_STORE": str(key_store),
        }
    )
    proc = subprocess.run(  # noqa: S603 - fixed test invocation
        [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", "verify", str(project)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=env,
        timeout=120,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload


class GjP14W4HostsTests(unittest.TestCase):
    """T2 journeys and contract truth for P14-W4 hosts: cursor, opencode, kilocode, hermes, pi, generic."""

    def _assert_common_descriptor_truth(self, harness_id: str) -> dict[str, Any]:
        desc = yaml.safe_load((HARNESS_DIR / f"{harness_id}.yml").read_text(encoding="utf-8"))
        errors = [e.message for e in Draft202012Validator(SCHEMA).iter_errors(desc)]
        self.assertEqual(errors, [], f"{harness_id} schema errors: {errors}")
        self.assertIs(desc["host_verified"], False, harness_id)
        self.assertIsNone(desc["evidence_ref"], harness_id)
        self.assertEqual(desc["dispatch_strategy"]["conformance"], "supported_unverified", harness_id)
        self.assertNotIn("capabilities", desc, harness_id)
        self.assertEqual(claim_violations(desc, ROOT), [], harness_id)
        for event_status in (desc.get("hook_events") or {}).values():
            self.assertEqual(event_status, "none", harness_id)
        return desc

    def _assert_w4_parallel_journey(self, harness_id: str) -> None:
        spec = W4_PARALLEL_HOSTS[harness_id]
        desc = self._assert_common_descriptor_truth(harness_id)
        self.assertEqual(desc["interaction"]["mode"], "chat_turn", harness_id)
        self.assertTrue(has_subagents(desc), harness_id)
        self.assertEqual(desc["subagents"]["marker"]["kind"], spec["marker_kind"], harness_id)
        if spec["marker_kind"] == "env":
            self.assertEqual(desc["subagents"]["marker"]["name"], spec["marker_name"], harness_id)

        with tempfile.TemporaryDirectory(prefix=f"aaf-w4-{harness_id}-") as tmp:
            base = Path(tmp)
            key_store = base / "key-store"
            project = materialize("rest_backend", base)

            # Detection by descriptor signal & explicit probe.
            registry = HarnessRegistry(ROOT, project)
            found, source, _ = registry.detect_with_details(environ={spec["detect_env"]: "1"}, workspace_root=project)
            self.assertEqual((found, source), (harness_id, "detected"))

            KeyProvider.reset()
            try:
                with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(key_store)}):
                    KeyProvider.install(RunKeyStore(project).durable_run_key())
                    driver = Wave4HostDriver(
                        project,
                        harness=harness_id,
                        descriptor=desc,
                        workers=WORKERS,
                        answers={"approve_tree": "approve", "contexts": CONTEXTS},
                    )
                    probe = driver.call("architect_harness_probe", harness=harness_id)
                    self.assertEqual(probe["status"], "known")
                    self.assertEqual(probe["dispatch_conformance"], "supported_unverified")
                    self.assertEqual(probe["dispatch_tool"], spec["tool"])

                    if spec["marker_kind"] == "none":
                        doctor = driver.call("architect_doctor")
                        self.assertTrue(
                            any("helper identity: lease only" in line for line in doctor["lines"]),
                            doctor["lines"],
                        )

                    steps = driver.drive(
                        goal="document rest_backend", max_steps=35, stop_states=("STAGE4_VERIFICATION_AND_JEV",)
                    )
                    self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV", harness_id)

                    finalized = finalize_after_critic(driver)
                    self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
                    probe_leader = UltraThinLeader(driver.server.fsm, harness_id=harness_id)
                    probe_leader.lease_factory = lambda job: {"token_id": "tok-dispatch-check", "job_id": job["job_id"]}
                    driver._verify_host_call(probe_leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL").to_dict())
            finally:
                KeyProvider.reset()

            # Dispatch calls rendered and executed through the descriptor's tool.
            self.assertTrue(driver.envelope_host_calls, harness_id)
            self.assertTrue(driver.wave4_host_calls, harness_id)
            self.assertEqual({tool for tool, _ in driver.wave4_host_calls}, {spec["tool"]}, harness_id)

            # Env-marker hosts enforced POL-LEADER-NO-JOB / ERR-JOB-NOT-FROM-SUBAGENT.
            if spec["marker_kind"] == "env":
                self.assertTrue(driver.leader_denials, harness_id)
                for denial in driver.leader_denials:
                    self.assertEqual(denial["code"], 2, denial)
                    self.assertIn("POL-LEADER-NO-JOB", denial["stdout"], denial)
                    self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", denial["stdout"], denial)
                for allow in driver.worker_allows:
                    self.assertEqual(allow["code"], 0, allow)
                    self.assertEqual(json.loads(allow["stdout"]), {}, allow)

            # Signed receipt and run report record dispatch + marker + N of N helper jobs.
            receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "FINALIZED_DONE", harness_id)
            jobs = receipt.get("jobs") or []
            self.assertGreaterEqual(len(jobs), 2, harness_id)
            for row in jobs:
                self.assertEqual(row["dispatch"], "native_parallel", (harness_id, row))
                self.assertEqual(row["marker"], spec["expected_receipt_marker"], (harness_id, row))
                self.assertTrue(row["agent"], (harness_id, row))

            expected_line = f"jobs run by helper agents: {len(jobs)} of {len(jobs)}"
            self.assertEqual(helper_agents_report_line(receipt), expected_line, harness_id)
            self.assertIn(expected_line, (project / "COMPLETION-STATUS.md").read_text(encoding="utf-8"), harness_id)
            self.assertIn(
                f"| Jobs run by helper agents | {len(jobs)} of {len(jobs)} |",
                (project / "architecture" / "RUN-REPORT.md").read_text(encoding="utf-8"),
                harness_id,
            )

            # Offline `architect-runtime verify` succeeds in a fresh process.
            code, verified = _offline_verify(project, key_store)
            self.assertEqual(code, 0, verified)
            self.assertEqual(verified["status"], "VERIFIED", verified)
            self.assertEqual(verified["verdict"], "VERIFIED", verified)

    def test_cursor_scripted_t2_journey_to_finalized_and_verified(self) -> None:
        self._assert_w4_parallel_journey("cursor")

    def test_kilocode_scripted_t2_journey_to_finalized_and_verified(self) -> None:
        self._assert_w4_parallel_journey("kilocode")

    def test_hermes_scripted_t2_journey_to_finalized_and_verified(self) -> None:
        self._assert_w4_parallel_journey("hermes")

    def test_pi_scripted_t2_journey_to_finalized_and_verified(self) -> None:
        self._assert_w4_parallel_journey("pi")

    def test_opencode_descriptor_truth_and_s05_7_no_subagents_refusal(self) -> None:
        desc = self._assert_common_descriptor_truth("opencode")
        self.assertEqual(desc["interaction"]["mode"], "chat_turn")
        self.assertEqual(desc["dispatch_strategy"]["kind"], "direct")
        self.assertNotIn("subagents", desc)
        self.assertFalse(has_subagents(desc))

        with tempfile.TemporaryDirectory(prefix="aaf-w4-opencode-") as tmp:
            project = materialize("rest_backend", Path(tmp))
            found, source, _ = HarnessRegistry(ROOT, project).detect_with_details(
                environ={"OPENCODE_PLUGIN_ROOT": "/opt/opencode"}, workspace_root=project
            )
            self.assertEqual((found, source), ("opencode", "detected"))

            server = ArchitectMcpServer(project, harness="opencode")
            probe = server.architect_harness_probe("opencode")
            self.assertEqual(probe["status"], "known")
            self.assertEqual(probe["dispatch_strategy"], "direct")
            self.assertEqual(probe["dispatch_conformance"], "supported_unverified")

            res = server.call_tool("architect_run_start", {"goal": "document rest_backend"})
            self.assertEqual(res["status"], "BLOCKED")
            self.assertEqual(res["code"], "ERR-HARNESS-NO-SUBAGENTS")
            self.assertFalse((project / ".aaf" / "pipeline-state.json").exists())

            with self.assertRaises(SchemaError) as caught:
                render_dispatch("opencode", desc, [{"job_id": "j1", "label": "j1", "prompt": "p"}])
            self.assertEqual(caught.exception.code, "ERR-HARNESS-NO-SUBAGENTS")

    def test_generic_remains_without_subagents_and_refused_with_err_harness_no_subagents(self) -> None:
        desc = self._assert_common_descriptor_truth("generic")
        self.assertEqual(desc["dispatch_strategy"]["kind"], "direct")
        self.assertNotIn("subagents", desc)
        self.assertFalse(has_subagents(desc))

        with tempfile.TemporaryDirectory(prefix="aaf-w4-generic-") as tmp:
            project = materialize("rest_backend", Path(tmp))
            server = ArchitectMcpServer(project, harness="generic")
            res = server.call_tool("architect_run_start", {"goal": "document rest_backend"})
            self.assertEqual(res["status"], "BLOCKED")
            self.assertEqual(res["code"], "ERR-HARNESS-NO-SUBAGENTS")
            headline = res["user_view"]["headline"]
            self.assertIn("This tool cannot start helper agents, so the architect cannot run here.", headline)
            self.assertIn("Claude Code", headline)
            self.assertIn("DeepSeek Harness (dsh)", headline)
            self.assertFalse((project / ".aaf" / "pipeline-state.json").exists())

            with self.assertRaises(SchemaError) as caught:
                require_subagents("generic", desc)
            self.assertEqual(caught.exception.code, "ERR-HARNESS-NO-SUBAGENTS")


if __name__ == "__main__":
    unittest.main()
