"""Tests for ArchitectMcpServer 12 standard tools.

Ensures genuine behavioral checks: zero assertTrue(True), zero shallow file.exists() without inspection.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from architect_framework.application.document_language import write_document_language
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.interaction_support import answer_with, raise_for

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestArchitectMcpServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmpdir.name)
        self.server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", harness="dsh")

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_capabilities_tool(self) -> None:
        res = self.server.architect_capabilities()
        expected_version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(res["version"], expected_version)
        self.assertEqual(res["tool_count"], 11)
        self.assertIn("stage0", res["stages"])
        self.assertIn("deterministic", res["jev_rails"])

    def test_harness_probe_tool(self) -> None:
        res = self.server.architect_harness_probe(harness="dsh")
        self.assertEqual(res["harness"], "dsh")
        # Must reflect the real contract descriptor, not a hardcoded value.
        import yaml

        desc = REPO_ROOT / "contracts" / "harnesses" / "dsh.yml"
        if not desc.exists():
            desc = REPO_ROOT / "contracts" / "harnesses" / "dsh.yaml"
        data = yaml.safe_load(desc.read_text(encoding="utf-8")) or {}
        dispatch = data.get("dispatch_strategy") or {}
        expected_kind = dispatch.get("kind", "direct") if isinstance(dispatch, dict) else str(dispatch)
        self.assertEqual(res["dispatch_strategy"], expected_kind)
        from architect_framework.application.kernel.session_audit import SESSION_LOG_ATTESTATION_CEILING

        self.assertEqual(res["attestation_ceiling"], SESSION_LOG_ATTESTATION_CEILING)

    def test_harness_probe_unknown_harness_is_honest(self) -> None:
        # KRN-012: unknown harness -> honest unknown/limited, never fabricated capabilities.
        res = self.server.architect_harness_probe(harness="nonexistent-harness-xyz")
        self.assertEqual(res["status"], "UNKNOWN_HARNESS")
        self.assertEqual(res["attestation_ceiling"], "L0")
        self.assertEqual(res["dispatch_strategy"], "unknown")
        self.assertEqual(res["hook_support"], False)
        self.assertEqual(res["session_log_attestation"], False)

    def test_role_authorization_denies_wrong_role(self) -> None:
        from architect_framework.domain.errors import SecurityError

        self.server.set_role("subagent")
        with self.assertRaises(SecurityError):
            self.server.architect_run_finalize()
        with self.assertRaises(SecurityError):
            self.server.architect_runs_control(action="stop")
        self.server.set_role("orchestrator")
        res = self.server.architect_runs_observe()
        self.assertIn("current_state", res)

    def test_job_complete_rejects_path_traversal(self) -> None:
        from architect_framework.domain.errors import SecurityError
        from tests.lease_test_support import mint_lease_token

        # C04: provide a real lease so the assertion exercises PathGuard traversal
        # rejection rather than the missing-lease fail-closed path.
        trav_lease = mint_lease_token(self.server, job_id="evil:job", agent_id="worker", scopes=["**"])
        with self.assertRaises(SecurityError) as ctx:
            self.server.architect_job_complete(
                job_id="evil:job", agent_id="worker", pages={"../escape.md": "pwned"}, lease_token=trav_lease
            )
        self.assertIn("ERR-UNAUTHORIZED-WRITE", str(ctx.exception))
        abs_lease = mint_lease_token(self.server, job_id="evil:abs", agent_id="worker", scopes=["**"])
        with self.assertRaises(SecurityError):
            self.server.architect_job_complete(
                job_id="evil:abs", agent_id="worker", pages={"/abs/path.md": "pwned"}, lease_token=abs_lease
            )
        # Nothing written outside workspace
        self.assertFalse((self.ws / "escape.md").exists())

    def test_job_complete_idempotent_duplicate_returns_same_receipt(self) -> None:
        r1 = self.server.architect_job_complete(job_id="probe:idem", pages={})
        r2 = self.server.architect_job_complete(job_id="probe:idem", pages={})
        self.assertEqual(r1, r2)

    def test_ask_user_attestation_requires_host_log(self) -> None:
        r1 = answer_with(self.server, "q1", "yes")
        self.assertEqual(r1["human_attested"], False)
        # The tool takes no host log (P02-11): one the caller supplies is dropped, so it cannot attest.
        request = raise_for(self.server, "q2")
        r2 = self.server.call_tool(
            "architect_ask_user",
            {
                "request_id": request["request_id"],
                "text": "yes",
                "host_session_log": {"actor": "human-op", "session_id": "s-1", "question_id": "q2"},
            },
        )
        self.assertEqual(r2["human_attested"], False)

    def test_doctor_tool(self) -> None:
        # Doctor inspects contracts repo and secret hygiene
        res = self.server.architect_doctor()
        self.assertEqual(res["status"], "HEALTHY")
        self.assertEqual(res["contracts"]["passed"], True)
        # One per contracts/index.yml entry (D-29; tools_observe.py counts the contracts repo ids), not a remembered floor.
        index = yaml.safe_load((Path(__file__).resolve().parent.parent / "contracts" / "index.yml").read_text(encoding="utf-8"))
        self.assertEqual(res["contracts"]["validated_count"], len(index["contracts"]))
        self.assertEqual(res["frames"]["status"], "PASS")
        self.assertEqual(res["secret_hygiene"]["clean"], True)
        self.assertEqual(res["secret_hygiene"]["findings"], [])

    def test_skill_tools(self) -> None:
        res = self.server.architect_skill(action="list")
        self.assertEqual(res["total_frames"], 344)

    def test_the_console_url_tool_is_not_registered(self) -> None:
        """P02-09: the Console is not part of 1.0.0, so its tool is neither listed nor callable."""
        self.assertNotIn("architect_console_url", {tool["name"] for tool in self.server.list_tools()})
        self.assertFalse(hasattr(self.server, "architect_console_url"))

    def test_tree_approval_is_persisted_only_after_the_approve_option(self) -> None:
        from architect_framework.domain.errors import PipelineError
        from architect_framework.application.kernel.key_provider import KeyProvider
        from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer
        import json

        KeyProvider.reset()
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", harness="dsh")
        planner = Stage2TreePlannerService(
            self.ws,
            contracts_repo=server.contracts_repo,
            frame_catalog=server.frame_catalog,
            jev_gateway=server.jev_gateway,
        )
        planner.plan_tree("run-approval-gate", {})
        for state in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
        ):
            server.fsm.transition_to(state, "test drives the corresponding completed stage", expected_version=server.fsm.state_version)

        approval = raise_for(server, "approve_tree")
        for text in ("yes", "approve"):
            with self.assertRaises(PipelineError) as refused:  # free text is never an approval
                server.architect_ask_user(request_id=approval["request_id"], text=text)
            self.assertEqual(refused.exception.code, "ERR-INTERACTION-TEXT-NOT-ALLOWED")
        after_text = json.loads((self.ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertFalse(after_text["approved"])
        self.assertEqual(server.fsm.current_state, "STAGE2_AWAITING_TREE_APPROVAL")

        accepted = server.architect_ask_user(request_id=approval["request_id"], option_id="approve")
        self.assertTrue(accepted["approval_verified"])
        self.assertEqual(accepted["state"], "STAGE3_WAVE_AUTHORING")
        approved_tree = json.loads((self.ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertTrue(approved_tree["approved"])
        self.assertEqual(approved_tree["approval_method"], "interaction_answer")
        self.assertTrue(approved_tree["approval_signature"])

    def test_the_approve_option_unlocks_the_real_tree_and_the_stage4_receipt_path(self) -> None:
        """The person's approve option passes the exact tree; Stage 4 still signs only after live checks."""
        from architect_framework.application.kernel.key_provider import KeyProvider
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer
        from architect_framework.application.stages.stage4_verify import Stage4VerificationService
        from tests.e2e_support import materialize_valid_pipeline_evidence

        KeyProvider.reset()
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", harness="dsh")
        written = materialize_valid_pipeline_evidence(
            self.ws,
            contracts_repo=server.contracts_repo,
            jev_gateway=server.jev_gateway,
            frame_catalog=server.frame_catalog,
            asset_resolver=server.asset_resolver,
            run_id="run-host-attested",
        )
        self.assertGreater(len(written), 0)

        # Enter the approval gate through legal FSM transitions.
        for state in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
        ):
            server.fsm.transition_to(state, "test drives the corresponding completed stage", expected_version=server.fsm.state_version)

        ask = server.architect_ask_user(request_id=raise_for(server, "approve_tree")["request_id"], option_id="approve")
        self.assertTrue(ask["approval_verified"])
        self.assertEqual(ask["state"], "STAGE3_WAVE_AUTHORING")

        step = server.architect_run_step()
        self.assertEqual(step["state"], "STAGE4_VERIFICATION_AND_JEV")
        self.assertEqual(step["action"]["action"], "DISPATCH")

        from tests.e2e_support import pass_critic

        pass_critic(self.ws, server.contracts_repo)
        finalized = server.architect_run_finalize()
        self.assertEqual(finalized["status"], "FINALIZED")
        self.assertEqual(finalized["state"], "FINALIZED_DONE")
        verifier = Stage4VerificationService(
            self.ws,
            contracts_repo=server.contracts_repo,
            gateway=server.jev_gateway,
        )
        self.assertEqual(verifier.verify_completion_receipt()["status"], "VERIFIED")

    def test_run_lifecycle_tools(self) -> None:
        # M1-09 (Q-08): Stage 2 plans only contexts the harvest found, so the project needs a real source.
        from tests.e2e.test_stage1_audit_flow import ORDERS, audit_worker

        (self.ws / "docs").mkdir()
        (self.ws / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        write_document_language("en", self.ws)
        start_res = self.server.architect_run_start(goal="Test goal", profile="standard")
        self.assertEqual(start_res["status"], "STARTED")
        self.assertEqual(start_res["action"]["action"], "DISPATCH")

        # M1-10 (D-17): the start asks an independent reviewer to settle the classification; the host runs
        # that job under the lease the server hands out, then the run moves on as before.
        from tests.e2e.test_decision_ladder_flow import verdict_worker

        decide = start_res["action"]
        self.assertEqual(decide["job_id"], "decide:DP-01")
        self.server.set_role("subagent")
        self.server.architect_job_complete(
            job_id=decide["job_id"],
            agent_id=decide["lease"]["agent_id"],
            payload=verdict_worker()(decide, self.ws).payload,
            lease_token=decide["lease"],
        )
        self.server.set_role("leader")

        # Advance through stages
        self.server.architect_run_step()  # STAGE0_AWAITING_CLARIFICATION
        # M2-04: Stage 0 asks for the bounded contexts; the ORDERS document project has "orders".
        answer_with(self.server, "contexts", "orders")  # STAGE1_HARVESTING
        # M1-10 (D-07): Stage 1 asks for an independent audit job before it can advance.
        audit = self.server.architect_run_step()["action"]
        self.assertEqual((audit["action"], audit["job_id"]), ("DISPATCH", "audit:harvest"))
        self.server.set_role("subagent")
        self.server.architect_job_complete(
            job_id=audit["job_id"],
            agent_id=audit["lease"]["agent_id"],
            payload=audit_worker()(audit, self.ws).payload,
            lease_token=audit["lease"],
        )
        self.server.set_role("leader")
        self.server.architect_run_step()  # STAGE2_TREE_PROPOSED
        self.server.architect_run_step()  # STAGE2_AWAITING_TREE_APPROVAL
        ask_res = answer_with(self.server, "approve_tree", "approve")
        # The person's approve option approves the plan (P02-12); human_attested stays false: no host session log corroborates it.
        self.assertFalse(ask_res["human_attested"])
        self.assertEqual(ask_res["state"], "STAGE3_WAVE_AUTHORING")

        # job_complete requires subagent/leader role (KRN-011): plain user must be denied.
        from architect_framework.domain.errors import SecurityError

        self.server.set_role("user")
        with self.assertRaises(SecurityError):
            self.server.architect_job_complete(job_id="probe:initial", pages={})
        self.server.set_role("subagent")
        complete_res = self.server.architect_job_complete(job_id="probe:initial", pages={})
        self.assertEqual(complete_res["status"], "ACCEPTED")
        self.server.set_role("leader")

        observe_res = self.server.architect_runs_observe()
        self.assertIn("current_state", observe_res)

        # Finalization requires genuine Stage 0..3 evidence; the lifecycle itself
        # does not get a green gate merely because its FSM reached Stage 4.
        from tests.e2e_support import materialize_valid_pipeline_evidence

        materialize_valid_pipeline_evidence(
            self.ws,
            contracts_repo=self.server.contracts_repo,
            jev_gateway=self.server.jev_gateway,
            frame_catalog=self.server.frame_catalog,
            asset_resolver=self.server.asset_resolver,
            run_id="run-latest",
        )
        from architect_framework.domain.errors import PipelineError

        with self.assertRaises(PipelineError):
            self.server.architect_run_finalize()
        self.assertEqual(self.server.fsm.current_state, "STAGE3_WAVE_AUTHORING")  # approved above; finalize still needs Stage 4
        self.assertFalse((self.ws / ".aaf" / "completion-receipt.json").exists())

    def test_s07_error_recovery_and_run_envelope_fields(self) -> None:
        """S07.1 / S07.6: unknown tool & AafError structuredContent carry `recovery`; run-driving tools carry `state`, `state_version`, `run_id`, `action`."""
        unknown = self.server.call_tool("architect_no_such_tool", {})
        self.assertEqual((unknown["status"], unknown["code"]), ("ERROR", "ERR-UNKNOWN-ACTION"))
        self.assertIn("recovery", unknown)
        self.assertIn("next_command", unknown["recovery"])

        rpc = self.server.handle_message(
            {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": "architect_run_finalize", "arguments": {}}}
        )
        assert rpc is not None
        sc = rpc["result"]["structuredContent"]
        self.assertEqual(sc["status"], "ERROR")
        self.assertIn("recovery", sc)
        self.assertIn("next_command", sc["recovery"])

        ctrl = self.server.architect_runs_control(action="archive_legacy")
        self.assertEqual(ctrl["control_action"], "archive_legacy")
        self.assertIn("state_version", ctrl)
        self.assertIn("run_id", ctrl)
        self.assertEqual(ctrl["action"]["action"], "WAIT")


class McpEntryFormsTests(unittest.TestCase):
    """DF-03: `python -m ...mcp.server` built the server without `build_server`, so it had no operator key and no approval verifier."""

    LAUNCHER = [sys.executable, str(REPO_ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", "mcp"]
    MODULE = [sys.executable, "-m", "architect_framework.interfaces.mcp.server"]

    def _talk(self, command: list[str]) -> tuple[list[str], dict, list[str], list[str]]:
        """Spawn the real process in a fresh folder; check read-only startup creates no key, then a mutating call exports `.pub`."""
        with tempfile.TemporaryDirectory() as ws_name, tempfile.TemporaryDirectory() as key_store:
            ws = Path(ws_name)
            # the harness project variables are removed: this test is about the folder the process starts in (P02-20 binds a variable first)
            env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "AAF_WORKSPACE")} | {"PYTHONUTF8": "1", "PYTHONPATH": str(REPO_ROOT), "AAF_KEY_STORE": key_store}
            process = subprocess.Popen(  # noqa: S603 - a fixed command of this repository
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                cwd=ws,
                env=env,
            )
            try:
                answers = []
                for number, (method, params) in enumerate(
                    [
                        ("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}),
                        ("tools/list", {}),
                        ("tools/call", {"name": "architect_capabilities", "arguments": {}}),
                    ],
                    start=1,
                ):
                    assert process.stdin is not None and process.stdout is not None
                    process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}) + chr(10))
                    process.stdin.flush()
                    answers.append(json.loads(process.stdout.readline()))
                before_mutation = sorted(path.suffix for path in (ws / ".aaf" / "keys").glob("*")) if (ws / ".aaf" / "keys").is_dir() else []
                assert process.stdin is not None and process.stdout is not None
                process.stdin.write(
                    json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "architect_runs_control", "arguments": {"action": "repair"}}}) + chr(10)
                )
                process.stdin.flush()
                answers.append(json.loads(process.stdout.readline()))
            finally:
                process.kill()
                process.wait(timeout=30)
            tools = sorted(tool["name"] for tool in answers[1]["result"]["tools"])
            capabilities = json.loads(answers[2]["result"]["content"][0]["text"])
            capabilities.pop("user_view", None)  # it names the folder the process ran in, which differs between the two runs
            self.assertFalse(answers[3]["result"].get("isError"), answers[3])
            exported = sorted(path.suffix for path in (ws / ".aaf" / "keys").glob("*")) if (ws / ".aaf" / "keys").is_dir() else []
            return tools, capabilities, before_mutation, exported

    def test_both_entry_forms_serve_the_same_tools_from_the_same_composition(self) -> None:
        via_launcher = self._talk(self.LAUNCHER)
        via_module = self._talk(self.MODULE + ["--workspace", "."])
        self.assertEqual(via_launcher[0], via_module[0])
        self.assertEqual(via_launcher[1], via_module[1])
        self.assertEqual(via_launcher[0].count("architect_run_start"), 1)
        # S05.7 #4: read-only startup/listing creates no durable key; first mutating call binds via build_server and exports `.pub`.
        self.assertEqual(via_launcher[2], [])
        self.assertEqual(via_module[2], [])
        self.assertEqual(via_launcher[3], [".pub"])
        self.assertEqual(via_module[3], via_launcher[3])


    def test_the_manifests_and_the_dsh_install_name_the_launcher_form(self) -> None:
        """.mcp.json, codex.mcp.json and the block `install --harness dsh` writes all start `scripts/architect_runtime.py --bootstrap mcp`."""
        import yaml

        from architect_framework.interfaces import harness_install

        forms = {}
        for name in (".mcp.json", "codex.mcp.json"):
            server = json.loads((REPO_ROOT / name).read_text(encoding="utf-8"))["mcpServers"]["architect-runtime"]
            forms[name] = (Path(server["args"][0]).name, server["args"][1:])
        block = harness_install._block(REPO_ROOT).splitlines()[1:-1]
        snippet = yaml.safe_load(chr(10).join(block))[0]["insert"][0]["config"]
        forms["install"] = (Path(snippet["args"][0]).name, snippet["args"][1:])
        self.assertEqual(forms.pop("install"), ("architect_runtime.py", ["--bootstrap", "mcp", "--harness", "dsh"]), "DSH sets no session signal: the entry names the host")
        self.assertEqual(list(forms.values()), [("architect_runtime.py", ["--bootstrap", "mcp"])] * 2, forms)
        self.assertNotIn("--workspace", snippet["args"])

if __name__ == "__main__":
    unittest.main()
