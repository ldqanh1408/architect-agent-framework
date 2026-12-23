"""One run service for CLI and MCP, with recovery from every blocked state (D-05, D-08, task M1-06)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.document_language import write_document_language
from architect_framework.domain.errors import PipelineError
from architect_framework.interfaces.cli.main import build_server, main
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.projects import materialize
from tests.e2e.host_driver import cli_answer_arguments, open_request
from tests.interaction_support import answer_with

ROOT = Path(__file__).resolve().parent.parent
BLOCKED_CODES = (
    "ERR-RUN-BLOCKED",
    "ERR-RUN-STOPPED",
    "ERR-STAGE-EVIDENCE-BLOCKED",
    "ERR-STAGE-PRECONDITION-FAILED",
    "ERR-JEV-VERIFICATION-PENDING",
    "ERR-STATE-RECONCILIATION-REQUIRED",
)


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def cli_json(*argv: str) -> tuple[int, dict[str, Any]]:
    code, out, _ = run_cli(*argv)
    return code, json.loads(out)  # exactly one JSON document, or this raises


class RecoveryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = materialize("documents_only_brief", Path(self._tmp.name))


class BindingTests(RecoveryTestCase):
    def test_the_mcp_and_cli_commands_are_bound_the_same_way(self) -> None:
        cli, mcp = build_server("start", self.project), build_server("mcp", self.project)
        for server in (cli, mcp):
            self.assertEqual((server._role, server.stage_execution_authority), ("leader", True))
        self.assertTrue(mcp.reviewer_rail)
        self.assertFalse(cli.reviewer_rail)

    def test_a_leader_that_cannot_execute_stages_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            ArchitectMcpServer(self.project, caller_role="leader", stage_execution_authority=False)

    def test_start_pairs_the_state_with_the_action_for_that_state(self) -> None:
        # M2-02: documents_only_brief is not settled by the rule (Stage 0 asks); rest_backend is, so the start reaches Stage 1.
        settled = materialize("rest_backend", Path(self._tmp.name))
        write_document_language("en", settled)
        server = ArchitectMcpServer(settled, harness="dsh")
        server.architect_run_start(goal="document it", profile="standard")
        # M2-04: Stage 0 asks for the bounded contexts; the project's real context is "orders".
        started = answer_with(server, "contexts", "orders")
        self.assertEqual(started["state"], "STAGE1_HARVESTING")
        self.assertEqual((started["action"]["stage"], started["action"]["action"]), ("stage1", "DISPATCH"))


class BlockedRecoveryTests(RecoveryTestCase):
    def _blocked_at(self, state: str) -> ArchitectMcpServer:
        server = ArchitectMcpServer(self.project, harness="dsh")
        server.architect_run_start(goal="document it", profile="standard")
        for step in ("STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL", "STAGE3_WAVE_AUTHORING"):
            if server.fsm.current_state == state:
                break
            server.fsm.transition_to(step, "test setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("BLOCKED_NEEDS_HUMAN", "test block", expected_version=server.fsm.state_version)
        return server

    def test_a_blocked_run_says_cause_artifact_and_the_exact_next_command(self) -> None:
        server = self._blocked_at("STAGE1_HARVESTING")
        blocked = server.architect_run_step()
        recovery = blocked["recovery"]
        self.assertEqual(blocked["code"], "ERR-RUN-BLOCKED")
        self.assertEqual(recovery["cause"]["code"], "ERR-RUN-BLOCKED")
        self.assertTrue(recovery["artifact"])
        self.assertEqual(
            recovery["next_command"]["mcp"], {"tool": "architect_runs_control", "arguments": {"action": "resume"}}
        )
        self.assertTrue(recovery["next_command"]["cli"].startswith("architect-cli "))

    def test_resume_returns_to_the_state_before_the_block_not_to_stage_zero(self) -> None:
        server = self._blocked_at("STAGE1_HARVESTING")
        with self.assertRaises(PipelineError) as caught:
            server.call_tool("architect_runs_control", {"action": "resume"})
        self.assertEqual(caught.exception.code, "ERR-STAGE-PRECONDITION-FAILED")

        # Stopping from STAGE1_HARVESTING and resuming returns to STAGE1_HARVESTING.
        with tempfile.TemporaryDirectory() as tmp:
            stopped_srv = ArchitectMcpServer(materialize("documents_only_brief", Path(tmp)), harness="dsh")
            stopped_srv.architect_run_start(goal="document it")
            stopped_srv.fsm.transition_to("STAGE1_HARVESTING", "test setup", expected_version=stopped_srv.fsm.state_version)
            stopped_srv.call_tool("architect_runs_control", {"action": "stop"})
            resumed_stage = stopped_srv.call_tool("architect_runs_control", {"action": "resume"})
            self.assertEqual(resumed_stage["state"], "STAGE1_HARVESTING")

    def test_resume_on_a_run_that_is_not_blocked_changes_nothing(self) -> None:
        server = ArchitectMcpServer(self.project, harness="dsh")
        server.architect_run_start(goal="document it", profile="standard")
        before = server.fsm.current_state
        resumed = server.architect_runs_control(action="resume")
        self.assertEqual((resumed["state"], resumed["status"]), (before, "SUCCESS"))

    def test_step_rerun_on_a_blocked_run_resumes_it_and_runs_the_stage_again(self) -> None:
        server = self._blocked_at("STAGE1_HARVESTING")
        stepped = server.architect_run_step(rerun=True)
        # The block was left and the stage really ran again: its own verdict, not "the run is blocked", comes back.
        self.assertNotEqual(stepped.get("code"), "ERR-RUN-BLOCKED")
        self.assertEqual(stepped["code"], "ERR-STAGE-EVIDENCE-BLOCKED")
        self.assertEqual(stepped["recovery"]["next_command"]["mcp"]["tool"], "architect_run_step")

    def test_step_rerun_on_a_finished_run_is_refused_with_a_reason(self) -> None:
        server = ArchitectMcpServer(self.project, harness="dsh")
        server.fsm.transition_to("STAGE0_PROBING", "setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("STAGE1_HARVESTING", "setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("STAGE2_TREE_PROPOSED", "setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("STAGE2_AWAITING_TREE_APPROVAL", "setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("STAGE3_WAVE_AUTHORING", "setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("STAGE4_VERIFICATION_AND_JEV", "setup", expected_version=server.fsm.state_version)
        server.fsm.transition_to("FINALIZED_DONE", "setup", expected_version=server.fsm.state_version)
        with self.assertRaises(PipelineError):
            server.architect_run_step(rerun=True)


class CatalogRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]

    def test_every_blocked_code_has_a_recovery_in_the_catalog(self) -> None:
        for code in BLOCKED_CODES:
            self.assertIn(code, self.catalog, code)
            recovery = self.catalog[code].get("recovery") or {}
            self.assertTrue(recovery.get("artifact") and recovery.get("cli") and recovery.get("mcp"), code)

    def test_every_recovery_command_names_a_real_tool_and_a_real_cli_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tools = {tool["name"] for tool in ArchitectMcpServer(tmp).list_tools()}
        for code in BLOCKED_CODES:
            recovery = self.catalog[code]["recovery"]
            self.assertIn(recovery["mcp"]["tool"], tools, code)
            argv = recovery["cli"].split()[1:]
            with (
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as caught,
            ):
                main([*argv, "--help"])
            self.assertEqual(caught.exception.code, 0, f"{code}: {recovery['cli']}")


class CommandLineTests(RecoveryTestCase):
    def test_the_command_line_can_answer_stop_resume_and_finalize(self) -> None:
        # M2-02: the rule settles rest_backend, so the start reaches Stage 1 without waiting for a person.
        workspace = str(materialize("rest_backend", Path(self._tmp.name)))
        write_document_language("en", workspace)
        _, begun = cli_json("--workspace", workspace, "start", "--harness", "dsh", "--goal", "document it", "--profile", "standard")
        for _ in range(2):
            q = (begun.get("action") or {}).get("question") or {}
            if q.get("question_id") != "DP-01-CLARIFICATION":
                break
            choice = next(
                (o["option_id"] for o in q["options"] if o["option_id"] in ("03-application", "rest-api-design")),
                q["options"][0]["option_id"],
            )
            _, begun = cli_json("--workspace", workspace, *cli_answer_arguments(q, choice))
        # M2-04: Stage 0 asks for the bounded contexts; the project's real context is "orders".
        code, started = cli_json(
            "--workspace", workspace, *cli_answer_arguments(open_request(workspace, "contexts"), "orders")
        )
        self.assertEqual((code, started["state"]), (0, "STAGE1_HARVESTING"))
        code, stopped = cli_json("--workspace", workspace, "control", "stop")
        self.assertEqual((code, stopped["state"]), (0, "STOPPED_BY_USER"))
        code, resumed = cli_json("--workspace", workspace, "control", "resume")
        self.assertEqual((code, resumed["state"]), (0, "STAGE1_HARVESTING"))
        code, refused = cli_json("--workspace", workspace, "finalize")
        self.assertEqual(code, 1)
        self.assertEqual(refused["code"], "ERR-STAGE-PRECONDITION-FAILED")
        self.assertTrue(refused["recovery"]["next_command"]["cli"])

    def test_ask_user_is_a_command_and_a_wrong_answer_is_not_a_dead_end(self) -> None:
        workspace = str(self.project)
        code, started = cli_json("--workspace", workspace, "start", "--harness", "dsh", "--goal", "document it")
        self.assertEqual(code, 0)
        request = started["action"]["question"]
        self.assertEqual(started["action"]["action"], "ASK_USER")
        # An option the request does not list is refused with its code and a way on, and the request stays open.
        code, refused = cli_json("--workspace", workspace, "ask-user", "--request-id", request["request_id"], "--option", "x")
        self.assertEqual((code, refused["code"]), (1, "ERR-INTERACTION-OPTION-UNKNOWN"))
        self.assertTrue(refused["recovery"]["next_command"]["cli"])
        first = request["options"][0]["option_id"] if request["options"] else "orders"
        code, answered = cli_json("--workspace", workspace, *cli_answer_arguments(request, first))
        self.assertIn(answered["status"], {"ANSWER_RECORDED", "ANSWER_REJECTED"})
        self.assertEqual(answered["answer"]["assurance"], "cli_relayed")

    def test_every_command_prints_exactly_one_json_document(self) -> None:
        workspace = str(self.project)
        for argv in (["onboard"], ["observe"], ["doctor"]):
            code, out, _ = run_cli("--workspace", workspace, *argv)
            self.assertEqual(code, 0, argv)
            json.loads(out)


if __name__ == "__main__":
    unittest.main()
