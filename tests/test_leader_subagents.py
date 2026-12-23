"""P06-46: Leader and subagents in every harness (SPEC_05 S05.7, S05.4, SPEC_19 S19.3, SPEC_23 S23.3)."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml
from jsonschema import Draft202012Validator

from architect_framework.application.dispatch_strategy import (
    has_subagents,
    render_dispatch,
    require_subagents,
    supported_subagent_tools,
)
from architect_framework.application.stages.stage3_pointer_prompt import (
    MAX_SUBAGENT_PROMPT_CHARS,
    build_pointer_prompt,
)
from architect_framework.application.stages.stage4_receipt import (
    finalize_and_sign_receipt,
    helper_agents_report_line,
    verify_completion_receipt,
)
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces import hooks
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic

ROOT = Path(__file__).resolve().parents[1]
HARNESS_DIR = ROOT / "contracts" / "harnesses"
SCHEMA_PATH = ROOT / "contracts" / "schemas" / "harness_descriptor.schema.json"
JOB_COMPLETE_CLAUDE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"
JOB_COMPLETE_DSH = "architect_job_complete"


def _load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _load_descriptors() -> dict[str, dict[str, Any]]:
    return {p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted(HARNESS_DIR.glob("*.yml"))}


class TestHarnessDescriptorsSubagents(unittest.TestCase):
    """AC5: every shipped subagent-capable descriptor declares the full S05.7 subagents block and schema enforces it."""

    def test_all_shipped_parallel_descriptors_have_full_subagents_and_schema_enforces(self) -> None:
        schema = _load_schema()
        validator = Draft202012Validator(schema)
        descriptors = _load_descriptors()
        self.assertEqual(len(descriptors), 12)

        parallel_ids: list[str] = []
        direct_ids: list[str] = []
        for harness_id, desc in descriptors.items():
            errors = [e.message for e in validator.iter_errors(desc)]
            self.assertEqual(errors, [], f"{harness_id} schema errors: {errors}")
            self.assertIs(desc.get("host_verified"), False, f"{harness_id} must remain host_verified: false (S22.3)")
            ds_kind = (desc.get("dispatch_strategy") or {}).get("kind")
            if ds_kind in ("native_parallel", "script_parallel"):
                parallel_ids.append(harness_id)
                sub = desc.get("subagents")
                self.assertIsInstance(sub, dict, f"{harness_id} lacks subagents block")
                self.assertEqual(set(sub.keys()), {"dispatch", "named_agents", "marker", "max_parallel"}, harness_id)
                self.assertEqual(sub["dispatch"], ds_kind, harness_id)
                self.assertIsInstance(sub["named_agents"], bool, harness_id)
                self.assertEqual(sub["max_parallel"], desc["dispatch_strategy"]["max_parallel"], harness_id)
                self.assertIsInstance(sub["marker"], dict, harness_id)
                self.assertIn(sub["marker"]["kind"], ("env", "hook_field", "plugin_agent_identity", "none"), harness_id)
                if sub["marker"]["kind"] != "none":
                    self.assertTrue(sub["marker"].get("name"), harness_id)
                self.assertTrue(has_subagents(desc), harness_id)
            else:
                direct_ids.append(harness_id)
                self.assertNotIn("subagents", desc, f"direct descriptor {harness_id} must not declare subagents")
                self.assertFalse(has_subagents(desc), harness_id)

        self.assertEqual(
            sorted(parallel_ids),
            ["antigravity", "claude", "codex", "cursor", "dsh", "hermes", "kilocode", "omp", "openclaw", "pi"],
        )
        self.assertEqual(sorted(direct_ids), ["generic", "opencode"])

        self.assertEqual(
            descriptors["antigravity"]["subagents"],
            {"dispatch": "native_parallel", "named_agents": False, "marker": {"kind": "none"}, "max_parallel": None},
        )
        # Specific S05.7 / S23.3 checks for claude and dsh.
        self.assertIs(descriptors["claude"]["subagents"]["named_agents"], True)
        self.assertEqual(descriptors["claude"]["subagents"]["marker"], {"kind": "hook_field", "name": "agent_id"})
        self.assertIs(descriptors["dsh"]["subagents"]["named_agents"], False)
        self.assertEqual(
            descriptors["dsh"]["subagents"]["marker"],
            {"kind": "plugin_agent_identity", "name": "agent.session.header.origin"},
        )

        # Schema rejects a parallel descriptor missing subagents or any required subagent field.
        missing_sub = copy.deepcopy(descriptors["dsh"])
        del missing_sub["subagents"]
        self.assertTrue(list(validator.iter_errors(missing_sub)))

        missing_named = copy.deepcopy(descriptors["claude"])
        del missing_named["subagents"]["named_agents"]
        self.assertTrue(list(validator.iter_errors(missing_named)))

        missing_marker_name = copy.deepcopy(descriptors["dsh"])
        del missing_marker_name["subagents"]["marker"]["name"]
        self.assertTrue(list(validator.iter_errors(missing_marker_name)))

        # Schema rejects a direct descriptor declaring subagents.
        bad_direct = copy.deepcopy(descriptors["generic"])
        bad_direct["subagents"] = {
            "dispatch": "native_parallel",
            "named_agents": False,
            "marker": {"kind": "none"},
            "max_parallel": 1,
        }
        self.assertTrue(list(validator.iter_errors(bad_direct)))


class TestRunStartSubagentRefusal(unittest.TestCase):
    """AC2: generic.yml and direct descriptors are refused at run_start with ERR-HARNESS-NO-SUBAGENTS."""

    def test_generic_and_direct_descriptors_refused_with_plain_user_view(self) -> None:
        registry = HarnessRegistry(ROOT)
        supported = supported_subagent_tools(registry)
        self.assertIn("Google Antigravity", supported)
        self.assertIn("Claude Code", supported)
        self.assertIn("DeepSeek Harness (dsh)", supported)
        self.assertNotIn("Generic Host Harness", supported)
        self.assertNotIn("OpenCode Host", supported)

        # Error catalog carries both new codes.
        catalog = ContractRepository(ROOT).load("error-catalog")["errors"]
        self.assertIn("ERR-HARNESS-NO-SUBAGENTS", catalog)
        self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", catalog)

        for harness_id in ("generic", "opencode"):
            with tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                (ws / "README.md").write_text("# Sample\n", encoding="utf-8")
                server = ArchitectMcpServer(ws, harness=harness_id)
                result = server.call_tool("architect_run_start", {"goal": "design system"})
                self.assertEqual(result["status"], "BLOCKED", harness_id)
                self.assertEqual(result["code"], "ERR-HARNESS-NO-SUBAGENTS", harness_id)
                view = result["user_view"]
                expected_prefix = "This tool cannot start helper agents, so the architect cannot run here. Supported tools:"
                self.assertIn(expected_prefix, view["headline"], harness_id)
                for tool_name in supported:
                    self.assertIn(tool_name, view["headline"], (harness_id, tool_name))
                combined_view = " ".join(str(view.get(k) or "") for k in ("headline", "progress", "next"))
                self.assertNotIn(".aaf", combined_view)
                self.assertNotIn("UNINITIALIZED", combined_view)
                self.assertNotIn("STAGE0", combined_view)
                self.assertFalse((ws / ".aaf" / "pipeline-state.json").exists(), harness_id)

            # dispatch_strategy refuses descriptors lacking subagents.
            with self.assertRaises(SchemaError) as ctx:
                require_subagents(harness_id, registry.get(harness_id))
            self.assertEqual(ctx.exception.code, "ERR-HARNESS-NO-SUBAGENTS")
            with self.assertRaises(SchemaError) as ctx2:
                render_dispatch(harness_id, registry.get(harness_id), [{"job_id": "j1", "label": "j1", "prompt": "p"}])
            self.assertEqual(ctx2.exception.code, "ERR-HARNESS-NO-SUBAGENTS")


class TestHookSubagentEnforcement(unittest.TestCase):
    """AC3 & AC4: DSH plugin_agent_identity enforced, no DSH_HOOK_* env var, leader job_complete denied."""

    def _setup_workspace(self, tmp: Path) -> Path:
        (tmp / "architecture").mkdir(parents=True, exist_ok=True)
        (tmp / ".aaf" / "jobs" / "wave-1-job-0").mkdir(parents=True, exist_ok=True)
        (tmp / ".aaf" / "pipeline-state.json").write_text(
            json.dumps({"run_id": "run-lead-test", "state": "STAGE3_WAVE_AUTHORING", "current_state": "STAGE3_WAVE_AUTHORING"}),
            encoding="utf-8",
        )
        (tmp / ".aaf" / "leases.json").write_text(
            json.dumps({"leases": {"wave-1-job-0": {"status": "active", "expires_at": time.time() + 3600}}}),
            encoding="utf-8",
        )
        (tmp / ".aaf" / "jobs" / "wave-1-job-0" / "task_envelope.json").write_text(
            json.dumps({"write_scopes": ["architecture/overview.md", ".aaf/jobs/wave-1-job-0/"]}),
            encoding="utf-8",
        )
        return tmp

    def _read_harness_events(self, ws: Path) -> list[dict[str, Any]]:
        path = ws / ".aaf" / "harness-events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def test_dsh_plugin_agent_identity_enforced_and_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = self._setup_workspace(Path(tmp))

            # 1. DSH subagent via nested agent.session.header.origin (exact dsh.yml marker path) completing a job.
            sub_complete = {
                "name": JOB_COMPLETE_DSH,
                "arguments": {"job_id": "wave-1-job-0", "agent_id": "system-architect-agent", "lease_token": {"token_id": "tok-1"}},
                "sessionId": "ds-1",
                "cwd": str(ws),
                "agent": {"id": "dsh-worker-1", "session": {"header": {"origin": "subagent"}}, "delegationDepth": 1},
            }
            out = hooks.run_hook("pre-tool-use", "dsh", json.dumps(sub_complete), workspace=ws, root=ROOT)
            self.assertEqual(out.code, 0)
            body = json.loads(out.stdout)
            self.assertEqual(body["decision"], "allow")

            # 2. DSH subagent file write inside scope also records the subagent marker in harness_events.
            sub_write = {
                "name": "write",
                "arguments": {"path": "architecture/overview.md"},
                "sessionId": "ds-1",
                "cwd": str(ws),
                "agent": {"id": "dsh-worker-1", "origin": "subagent", "delegationDepth": 1},
            }
            out_write = hooks.run_hook("pre-tool-use", "dsh", json.dumps(sub_write), workspace=ws, root=ROOT)
            self.assertEqual(out_write.code, 0)
            self.assertEqual(json.loads(out_write.stdout)["decision"], "allow")

            # 3. DSH Cordis adapter passing is_subagent: true directly (SPEC_23 S23.3 #4).
            cordis_sub = {
                "name": JOB_COMPLETE_DSH,
                "arguments": {"job_id": "wave-1-job-1", "agent_id": "spec-critic-agent"},
                "sessionId": "ds-1",
                "cwd": str(ws),
                "is_subagent": True,
                "agent": {"id": "dsh-critic-1"},
            }
            out_cordis = hooks.run_hook("pre-tool-use", "dsh", json.dumps(cordis_sub), workspace=ws, root=ROOT)
            self.assertEqual(json.loads(out_cordis.stdout)["decision"], "allow")

            events = self._read_harness_events(ws)
            self.assertEqual(len(events), 3)
            self.assertTrue(all(e["is_subagent"] is True for e in events))
            self.assertTrue(
                all(e.get("subagent_marker") == "plugin_agent_identity:agent.session.header.origin" for e in events),
                events,
            )
            self.assertEqual(events[0].get("completed_job_id"), "wave-1-job-0")
            self.assertEqual(events[1].get("tool_name"), "write")
            self.assertEqual(events[2].get("completed_job_id"), "wave-1-job-1")

    def test_no_dsh_hook_env_and_leader_job_complete_denied_pol_leader_no_job(self) -> None:
        # AC4: zero DSH_HOOK_* env variables exist in dsh.yml structured keys or product Python code.
        dsh_desc = yaml.safe_load((HARNESS_DIR / "dsh.yml").read_text(encoding="utf-8"))
        dsh_without_rationale = {k: v for k, v in dsh_desc.items() if k != "rationale"}
        self.assertNotIn("DSH_HOOK_", json.dumps(dsh_without_rationale))
        for py in sorted((ROOT / "architect_framework").rglob("*.py")):
            if "console" in py.parts:
                continue
            self.assertNotRegex(py.read_text(encoding="utf-8"), r"DSH_HOOK_[A-Z0-9_]+", str(py))

        with tempfile.TemporaryDirectory() as tmp:
            ws = self._setup_workspace(Path(tmp))

            # Even if someone exports a bogus DSH_HOOK_SUBAGENT env var, DSH ignores it and denies the leader!
            leader_dsh = {
                "name": JOB_COMPLETE_DSH,
                "arguments": {"job_id": "wave-1-job-0", "agent_id": "system-architect-agent", "lease_token": {"token_id": "tok-1"}},
                "sessionId": "ds-root",
                "cwd": str(ws),
                "agent": {"id": "root-agent", "origin": "root", "delegationDepth": 0},
            }
            with mock.patch.dict(os.environ, {"DSH_HOOK_SUBAGENT": "1"}, clear=False):
                out_dsh = hooks.run_hook("pre-tool-use", "dsh", json.dumps(leader_dsh), workspace=ws, root=ROOT)
            self.assertEqual(out_dsh.code, 0)
            body_dsh = json.loads(out_dsh.stdout)
            self.assertEqual(body_dsh["decision"], "deny")
            self.assertEqual(body_dsh["policy_id"], "POL-LEADER-NO-JOB")
            self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", body_dsh["reason"])

            # Claude leader (no agent_id) calling architect_job_complete with lease -> denied exit 2.
            leader_claude = {
                "session_id": "cc-root",
                "cwd": str(ws),
                "hook_event_name": "PreToolUse",
                "tool_name": JOB_COMPLETE_CLAUDE,
                "tool_input": {"job_id": "wave-1-job-0", "lease_token": {"token_id": "tok-1"}},
            }
            out_cc = hooks.run_hook("pre-tool-use", "claude", json.dumps(leader_claude), workspace=ws, root=ROOT)
            self.assertEqual(out_cc.code, 2)
            reason_cc = json.loads(out_cc.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
            self.assertIn("POL-LEADER-NO-JOB", reason_cc)
            self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", reason_cc)

            # Claude subagent (with agent_id) calling architect_job_complete -> allowed & marker recorded.
            sub_claude = {**leader_claude, "agent_id": "cc-sub-1", "agent_type": "system-architect-agent"}
            out_cc_sub = hooks.run_hook("pre-tool-use", "claude", json.dumps(sub_claude), workspace=ws, root=ROOT)
            self.assertEqual(out_cc_sub.code, 0)
            self.assertEqual(json.loads(out_cc_sub.stdout), {})

            # Env-marker harness (hermes: HERMES_SUBAGENT): denied without env, allowed with env.
            hermes_call = {
                "session_id": "h-1",
                "cwd": str(ws),
                "tool_name": JOB_COMPLETE_DSH,
                "tool_input": {"job_id": "wave-1-job-0"},
            }
            with mock.patch.dict(os.environ, {"HERMES_SUBAGENT": ""}, clear=False):
                out_h_deny = hooks.run_hook("pre-tool-use", "hermes", json.dumps(hermes_call), workspace=ws, root=ROOT)
            self.assertEqual(out_h_deny.code, 2)
            self.assertIn("POL-LEADER-NO-JOB", out_h_deny.stdout)
            self.assertIn("ERR-JOB-NOT-FROM-SUBAGENT", out_h_deny.stdout)
            with mock.patch.dict(os.environ, {"HERMES_SUBAGENT": "1"}, clear=False):
                out_h_allow = hooks.run_hook("pre-tool-use", "hermes", json.dumps(hermes_call), workspace=ws, root=ROOT)
            self.assertEqual(out_h_allow.code, 0)

            # Marker kind == "none" (codex): POL-LEADER-NO-JOB is off, and doctor shows "helper identity: lease only".
            codex_call = {
                "session_id": "cx-1",
                "cwd": str(ws),
                "tool_name": JOB_COMPLETE_DSH,
                "tool_input": {"job_id": "wave-1-job-0"},
            }
            out_cx = hooks.run_hook("pre-tool-use", "codex", json.dumps(codex_call), workspace=ws, root=ROOT)
            self.assertEqual(out_cx.code, 0)
            self.assertNotIn("POL-LEADER-NO-JOB", out_cx.stdout)

            doctor = ArchitectMcpServer(ws, harness="codex").architect_doctor()
            self.assertTrue(
                any("helper identity: lease only" in line for line in doctor["lines"]),
                f"Expected 'helper identity: lease only' in doctor lines: {doctor['lines']}",
            )
            events = self._read_harness_events(ws)
            self.assertTrue(
                any(
                    e.get("harness") == "claude"
                    and e.get("is_subagent") is True
                    and e.get("subagent_marker") == "hook_field:agent_id"
                    and e.get("completed_job_id") == "wave-1-job-0"
                    for e in events
                ),
                events,
            )


class TestNamedAgentsAndBriefOrder(unittest.TestCase):
    """S05.7 #2: named agents used when named_agents: true; else pointer brief points to agent file first."""

    def test_named_agents_used_on_claude_and_agent_file_first_on_dsh(self) -> None:
        registry = HarnessRegistry(ROOT)
        base_prompt = build_pointer_prompt("wave-1-job-0", "tok-abc123", ".aaf/jobs/wave-1-job-0.json")
        job = {
            "job_id": "wave-1-job-0",
            "label": "wave-1-job-0",
            "prompt": base_prompt,
            "target_agent": "system-architect-agent",
        }

        claude_plan = render_dispatch("claude", registry.get("claude"), [job])
        claude_call = claude_plan.args["calls"][0]
        self.assertEqual(claude_call["subagent_type"], "system-architect-agent")
        self.assertLessEqual(len(claude_call["prompt"]), MAX_SUBAGENT_PROMPT_CHARS)

        dsh_plan = render_dispatch("dsh", registry.get("dsh"), [job])
        dsh_prompt = dsh_plan.args["args"]["batches"][0]["p"]
        self.assertLessEqual(len(dsh_prompt), MAX_SUBAGENT_PROMPT_CHARS)
        agent_pos = dsh_prompt.find("agents/system-architect-agent.md")
        job_pos = dsh_prompt.find(".aaf/jobs/wave-1-job-0.json")
        self.assertGreaterEqual(agent_pos, 0, dsh_prompt)
        self.assertGreater(job_pos, agent_pos, f"agent file must appear before job file: {dsh_prompt}")


class TestReceiptAndReportHelperJobs(unittest.TestCase):
    """AC6 & S05.7 #6: signed receipt records dispatch/marker/agent per job; report counts helper-agent jobs."""

    def _prepare_finalizable_workspace(self, ws: Path) -> list[str]:
        repo = ContractRepository(ROOT)
        materialize_valid_pipeline_evidence(
            ws,
            contracts_repo=repo,
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(ws, ROOT),
            asset_resolver=AssetResolver(ws, ROOT),
            run_id="run-r1",
        )
        pass_critic(ws, repo)
        aaf = ws / ".aaf"
        (aaf / "pipeline-state.json").write_text(
            json.dumps(
                {
                    "run_id": "run-r1",
                    "state": "STAGE4_VERIFICATION_AND_JEV",
                    "current_state": "STAGE4_VERIFICATION_AND_JEV",
                }
            ),
            encoding="utf-8",
        )
        # Collect the real job ids produced by Stage 3 + Stage 4 critic.
        job_ids = [
            json.loads(p.read_text(encoding="utf-8"))["job_id"]
            for p in sorted((aaf / "jobs").glob("*/job_envelope.json"))
        ]
        lineage_path = layout_for(ws).path("critic_lineage")
        lineage = json.loads(lineage_path.read_text(encoding="utf-8"))
        for attempt in lineage.get("attempts") or []:
            jid = attempt.get("job_id")
            if jid and jid not in job_ids:
                job_ids.append(jid)
        # Record DSH plugin_agent_identity hook marker events for every completed job except the last (tests 'none' too).
        events = [
            {
                "ts": float(idx + 1),
                "run_id": "run-r1",
                "harness": "dsh",
                "event": "tool_pre",
                "is_subagent": True,
                "agent_id": f"dsh-worker-{idx}",
                "tool_name": JOB_COMPLETE_DSH,
                "completed_job_id": jid,
                "subagent_marker": "plugin_agent_identity:agent.session.header.origin",
            }
            for idx, jid in enumerate(job_ids)
        ]
        (aaf / "harness-events.jsonl").write_text(
            "\n".join(json.dumps(e) for e in events) + "\n",
            encoding="utf-8",
        )
        return sorted(job_ids)

    def test_receipt_and_run_report_count_jobs_run_by_helper_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            expected_ids = self._prepare_finalizable_workspace(ws)
            self.assertGreaterEqual(len(expected_ids), 2)
            svc = Stage4VerificationService(ws, contracts_repo=ContractRepository(ROOT), harness_id="dsh")
            receipt = finalize_and_sign_receipt(svc, "run-r1")
            data = receipt.to_dict()

            self.assertIn("jobs", data)
            by_id = {row["job_id"]: row for row in data["jobs"]}
            self.assertEqual(sorted(by_id.keys()), expected_ids)
            for jid in expected_ids:
                self.assertEqual(by_id[jid]["dispatch"], "script_parallel", jid)
                self.assertTrue(by_id[jid]["agent"], jid)
                self.assertEqual(by_id[jid]["marker"], "plugin_agent_identity:agent.session.header.origin", jid)

            # Report line matches S05.7 #6 wording and is rendered into COMPLETION-STATUS.md and RUN-REPORT.md.
            expected_line = f"jobs run by helper agents: {len(expected_ids)} of {len(expected_ids)}"
            self.assertEqual(helper_agents_report_line(data), expected_line)
            status_md = (ws / "COMPLETION-STATUS.md").read_text(encoding="utf-8")
            self.assertIn(expected_line, status_md)
            run_report_md = (ws / "architecture" / "RUN-REPORT.md").read_text(encoding="utf-8")
            self.assertIn(f"| Jobs run by helper agents | {len(expected_ids)} of {len(expected_ids)} |", run_report_md)

            # Receipt verifies cleanly, and tampering receipt["jobs"] is caught.
            verified = verify_completion_receipt(svc)
            self.assertEqual(verified["verdict"], "VERIFIED")
            receipt_path = ws / ".aaf" / "completion-receipt.json"
            tampered = json.loads(receipt_path.read_text(encoding="utf-8"))
            tampered["jobs"][0]["agent"] = "leader-forged"
            receipt_path.write_text(json.dumps(tampered, indent=2), encoding="utf-8")
            bad = verify_completion_receipt(svc)
            self.assertEqual(bad["status"], "INVALID_SIGNATURE")
            self.assertIn("jobs", bad["tampered_fields"])


if __name__ == "__main__":
    unittest.main()
