"""GJ-LEAD-01: Leader and subagents on DSH, Claude Code, and generic descriptors (SPEC_05 S05.7, SPEC_11 S11.3, P06-46)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.stages.stage4_receipt import helper_agents_report_line
from architect_framework.interfaces import hooks
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
CLAUDE_JOB_COMPLETE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"
DSH_JOB_COMPLETE = "architect_job_complete"


class SubagentHookDriver(HostDriver):
    """HostDriver that enforces the real pre-tool-use hook on every job completion (leader denied, worker allowed)."""

    def __init__(self, project: Path, *, harness: str, host_shape: str, **kwargs: Any) -> None:
        super().__init__(project, host_shape=host_shape, harness=harness, **kwargs)
        self.harness = harness
        self.leader_denials: list[dict[str, Any]] = []
        self.worker_allows: list[dict[str, Any]] = []

    def _hook_payload(self, action: Mapping[str, Any], *, as_subagent: bool) -> dict[str, Any]:
        job_id = str(action.get("job_id") or "")
        lease = dict(action.get("lease") or {})
        agent = str(lease.get("agent_id") or action.get("target_agent") or "worker")
        tool_input = {"job_id": job_id, "agent_id": agent, "lease_token": lease}
        if self.harness == "dsh":
            agent_obj: dict[str, Any] = (
                {"id": f"dsh-{agent}", "session": {"header": {"origin": "subagent"}}, "delegationDepth": 1}
                if as_subagent
                else {"id": "dsh-leader", "origin": "root", "delegationDepth": 0}
            )
            return {
                "name": DSH_JOB_COMPLETE,
                "arguments": tool_input,
                "sessionId": "gj-lead-dsh",
                "cwd": str(self.project),
                "agent": agent_obj,
            }
        payload: dict[str, Any] = {
            "session_id": "gj-lead-claude",
            "cwd": str(self.project),
            "hook_event_name": "PreToolUse",
            "tool_name": CLAUDE_JOB_COMPLETE,
            "tool_input": tool_input,
        }
        if as_subagent:
            payload["agent_id"] = f"cc-{agent}"
            payload["agent_type"] = agent
        return payload

    def run_worker(self, action: Mapping[str, Any]) -> dict[str, Any]:
        # 1. Leader session trying to complete the job WITH the job's real lease MUST be denied by the hook.
        leader_out = hooks.run_hook(
            "pre-tool-use",
            self.harness,
            json.dumps(self._hook_payload(action, as_subagent=False)),
            workspace=self.project,
            root=ROOT,
        )
        self.leader_denials.append({"job_id": action.get("job_id"), "code": leader_out.code, "stdout": leader_out.stdout})

        # 2. Subagent session carrying the harness's declared marker is allowed and journalled by the hook.
        worker_out = hooks.run_hook(
            "pre-tool-use",
            self.harness,
            json.dumps(self._hook_payload(action, as_subagent=True)),
            workspace=self.project,
            root=ROOT,
        )
        self.worker_allows.append({"job_id": action.get("job_id"), "code": worker_out.code, "stdout": worker_out.stdout})
        return super().run_worker(action)


class GjLeaderSubagentsTests(unittest.TestCase):
    """AC1: GJ-LEAD-01 on DSH (one_call), Claude Code (per_job), and generic descriptor."""

    def _run_harness_journey(self, harness: str, host_shape: str, expected_dispatch: str, expected_marker: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = materialize("rest_backend", Path(tmp))
            driver = SubagentHookDriver(
                project,
                harness=harness,
                host_shape=host_shape,
                workers=WORKERS,
                answers={"approve_tree": "approve", "contexts": CONTEXTS},
            )
            steps = driver.drive(goal="document rest_backend", max_steps=35, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
            self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV", harness)

            # Finalize through the scripted critic worker (which also goes through run_worker hook checks).
            finalized = finalize_after_critic(driver)
            self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"), harness)

            # Every worker job was denied when attempted from the leader with the real lease.
            self.assertTrue(driver.leader_denials, harness)
            for denial in driver.leader_denials:
                if harness == "dsh":
                    parsed = json.loads(denial["stdout"])
                    self.assertEqual(parsed["decision"], "deny", denial)
                    self.assertEqual(parsed["policy_id"], "POL-LEADER-NO-JOB", denial)
                    self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", parsed["reason"], denial)
                else:
                    self.assertEqual(denial["code"], 2, denial)
                    reason = json.loads(denial["stdout"])["hookSpecificOutput"]["permissionDecisionReason"]
                    self.assertIn("POL-LEADER-NO-JOB", reason, denial)
                    self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", reason, denial)

            # Every worker job was allowed when carrying the harness's subagent marker.
            self.assertEqual(len(driver.worker_allows), len(driver.leader_denials), harness)
            for allow in driver.worker_allows:
                self.assertEqual(allow["code"], 0, allow)
                if harness == "dsh":
                    self.assertEqual(json.loads(allow["stdout"])["decision"], "allow", allow)
                else:
                    self.assertEqual(json.loads(allow["stdout"]), {}, allow)

            # Signed completion receipt records dispatch kind, subagent marker seen, and agent per job.
            receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["status"], "FINALIZED_DONE", harness)
            jobs = receipt.get("jobs") or []
            self.assertGreaterEqual(len(jobs), 2, f"{harness}: expected completed jobs in receipt: {jobs}")
            for row in jobs:
                self.assertEqual(row["dispatch"], expected_dispatch, (harness, row))
                self.assertEqual(row["marker"], expected_marker, (harness, row))
                self.assertTrue(row["agent"], (harness, row))

            # Run report counts "jobs run by helper agents: N of N" in both COMPLETION-STATUS.md and RUN-REPORT.md.
            expected_line = f"jobs run by helper agents: {len(jobs)} of {len(jobs)}"
            self.assertEqual(helper_agents_report_line(receipt), expected_line, harness)
            status_md = (project / "COMPLETION-STATUS.md").read_text(encoding="utf-8")
            self.assertIn(expected_line, status_md, harness)
            run_report_md = (project / "architecture" / "RUN-REPORT.md").read_text(encoding="utf-8")
            self.assertIn(f"| Jobs run by helper agents | {len(jobs)} of {len(jobs)} |", run_report_md, harness)

    def test_gj_lead_01_dsh_claude_and_generic(self) -> None:
        # 1. DSH (one_call, plugin_agent_identity)
        self._run_harness_journey(
            "dsh",
            "one_call",
            "script_parallel",
            "plugin_agent_identity:agent.session.header.origin",
        )
        # 2. Claude Code (per_job, hook_field:agent_id)
        self._run_harness_journey(
            "claude",
            "per_job",
            "native_parallel",
            "hook_field:agent_id",
        )
        # 3. Generic descriptor -> ERR-HARNESS-NO-SUBAGENTS with plain user_view
        with tempfile.TemporaryDirectory() as tmp:
            project = materialize("rest_backend", Path(tmp))
            server = ArchitectMcpServer(project, harness="generic")
            res = server.call_tool("architect_run_start", {"goal": "document rest_backend"})
            self.assertEqual(res["status"], "BLOCKED")
            self.assertEqual(res["code"], "ERR-HARNESS-NO-SUBAGENTS")
            headline = res["user_view"]["headline"]
            self.assertIn("This tool cannot start helper agents, so the architect cannot run here. Supported tools:", headline)
            self.assertIn("Claude Code", headline)
            self.assertIn("DeepSeek Harness (dsh)", headline)
            self.assertFalse((project / ".aaf" / "pipeline-state.json").exists())


if __name__ == "__main__":
    unittest.main()
