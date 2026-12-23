"""Self-tests of the hermetic host driver (task M1-02). They use the real server where it can serve."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from tests.e2e.host_driver import DriverError, HostDriver, ToolError, WorkerResult

EXPECTED_TOOLS = {
    "architect_run_start",
    "architect_run_step",
    "architect_job_complete",
    "architect_ask_user",
    "architect_run_finalize",
    "architect_runs_observe",
    "architect_runs_control",
    "architect_capabilities",
    "architect_harness_probe",
    "architect_doctor",
    "architect_skill",
}


def _scribe(action: Mapping[str, Any], project: Path) -> WorkerResult:
    return WorkerResult(pages={"architecture/overview.md": "# Overview\n"}, payload={"job": action["job_id"]})


class StubServer:
    """A scripted server for the loop logic only: the envelopes are fixed, the driver is what is tested."""

    def __init__(self, envelopes: list[dict[str, Any]]) -> None:
        self.envelopes = list(envelopes)
        self.calls: list[str] = []

    def handle_message(self, message: Mapping[str, Any]) -> dict[str, Any]:
        params = message["params"]
        self.calls.append(params["name"])
        is_step = params["name"] in ("architect_run_start", "architect_run_step")
        body = self.envelopes.pop(0) if is_step else {"status": "ACCEPTED"}
        result = {"content": [{"type": "text", "text": "{}"}], "structuredContent": body, "isError": False}
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}


class HostDriverRealServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        (self.project / "README.md").write_text("# Sample\n", encoding="utf-8")
        self.driver = HostDriver(self.project, workers={"scribe": _scribe})

    def _action(self, scopes: list[str], job_id: str = "scribe:1") -> dict[str, Any]:
        lease = self.driver.server.lease_manager.mint_lease("run-latest", job_id, "writer", "", scopes)
        return {"action": "DISPATCH", "job_id": job_id, "target_agent": "writer", "lease": lease.__dict__}

    def test_lists_exactly_the_eleven_public_tools(self) -> None:
        self.assertEqual(set(self.driver.tools()), EXPECTED_TOOLS)

    def test_unknown_tool_raises_a_tool_error(self) -> None:
        with self.assertRaises(ToolError):
            self.driver.call("architect_not_a_tool")

    def test_worker_writes_inside_its_lease_and_the_commit_is_real(self) -> None:
        result = self.driver.run_worker(self._action(["architecture/**", ".aaf/jobs/**"]))
        self.assertEqual(result["status"], "ACCEPTED")
        self.assertTrue((self.project / "architecture" / "overview.md").is_file())

    def test_a_lease_cannot_be_replayed(self) -> None:
        action = self._action(["architecture/**", ".aaf/jobs/**"])
        self.driver.run_worker(action)
        with self.assertRaises(ToolError) as caught:
            self.driver.run_worker(action)
        self.assertIn("ERR-LEASE-REPLAY", caught.exception.message)

    def test_a_write_outside_the_lease_scope_is_refused(self) -> None:
        with self.assertRaises(ToolError):
            self.driver.run_worker(self._action([".aaf/jobs/**"]))
        self.assertFalse((self.project / "architecture" / "overview.md").exists())

    def test_an_envelope_without_a_lease_is_reported_as_a_product_gap(self) -> None:
        with self.assertRaises(DriverError) as caught:
            self.driver.run_worker({"action": "DISPATCH", "job_id": "scribe:1"})
        self.assertIn("no lease", str(caught.exception))


class DriveLoopTests(unittest.TestCase):
    def _driver(self, envelopes: list[dict[str, Any]], **kwargs: Any) -> tuple[HostDriver, StubServer]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stub = StubServer(envelopes)
        return HostDriver(Path(tmp.name), server=stub, **kwargs), stub

    def test_follows_dispatch_ask_and_finalize_in_order(self) -> None:
        lease = {"agent_id": "writer"}
        envelopes = [
            {"state": "STAGE3_WAVE_AUTHORING", "action": {"action": "DISPATCH", "job_id": "scribe:1", "lease": lease}},
            {"state": "STAGE4_VERIFICATION_AND_JEV", "action": {"action": "ASK_USER", "question": {"request_id": "req-x-1", "type": "CLARIFICATION", "question_id": "confirm"}}},
            {"state": "STAGE4_VERIFICATION_AND_JEV", "action": {"action": "FINALIZE"}},
            {"state": "FINALIZED_DONE", "action": {"action": "FINALIZE"}},
        ]
        driver, stub = self._driver(
            envelopes, workers={"scribe": lambda a, p: WorkerResult()}, answers={"confirm": "yes"}
        )
        steps = driver.drive(goal="x")
        self.assertEqual(
            stub.calls,
            [
                "architect_run_start",
                "architect_job_complete",
                "architect_run_step",
                "architect_ask_user",
                "architect_run_step",
                "architect_run_finalize",
                "architect_run_step",
            ],
        )
        self.assertEqual(steps[-1].state, "FINALIZED_DONE")
        self.assertEqual(len(driver.transcript), len(stub.calls))

    def test_missing_worker_and_missing_answer_are_loud(self) -> None:
        dispatch = {"state": "S", "action": {"action": "DISPATCH", "job_id": "ghost:1", "lease": {"agent_id": "w"}}}
        driver, _ = self._driver([dispatch])
        with self.assertRaises(DriverError):
            driver.drive()
        ask = {"state": "S", "action": {"action": "ASK_USER", "question": {"type": "unplanned"}}}
        driver, _ = self._driver([ask])
        with self.assertRaises(DriverError):
            driver.drive()

    def test_a_wait_or_blocked_action_ends_the_loop_without_a_tool_call(self) -> None:
        driver, stub = self._driver([{"state": "BLOCKED_NEEDS_HUMAN", "action": {"action": "BLOCKED"}}])
        self.assertEqual(driver.drive()[-1].action, "BLOCKED")
        self.assertEqual(stub.calls, ["architect_run_start"])

    def test_a_scenario_that_never_settles_fails_instead_of_looping(self) -> None:
        loop = [{"state": "S", "action": {"action": "ASK_USER", "question": {"type": "q"}}}] * 6
        driver, _ = self._driver(loop, answers={"q": "yes"})
        with self.assertRaises(DriverError):
            driver.drive(max_steps=4)

    def test_the_transcript_round_trips_as_json(self) -> None:
        driver, _ = self._driver([{"state": "FINALIZED_DONE", "action": {"action": "FINALIZE"}}])
        driver.drive()
        path = Path(tempfile.mkdtemp()) / "t.json"
        driver.write_transcript(path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["tool"], "architect_run_start")


class HostShapeTests(unittest.TestCase):
    """P03-02: the host shape decides which call the job is handed through, and a malformed call fails the driver."""

    def _driver(self, shape: str, **kwargs: Any) -> HostDriver:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return HostDriver(Path(tmp.name), server=StubServer([]), host_shape=shape, **kwargs)

    def _action(self, **host_call: Any) -> dict[str, Any]:
        details = {"host_call": host_call} if host_call else {}
        return {"action": "DISPATCH", "job_id": "wave:batch_1", "subagent_prompt": "do it", "details": details}

    def test_per_job_goes_through_one_task_call_per_job(self) -> None:
        driver = self._driver("per_job")
        driver.hand_to_host(self._action())
        self.assertEqual([tool for tool, _ in driver.host_calls], ["Task"])
        self.assertEqual(driver.host_calls[0][1]["description"], "wave:batch_1")

    def test_one_call_goes_through_one_workflow_call_carrying_the_batch(self) -> None:
        driver = self._driver("one_call")
        driver.hand_to_host(self._action())
        self.assertEqual([tool for tool, _ in driver.host_calls], ["workflow"])
        self.assertEqual([b["id"] for b in driver.host_calls[0][1]["args"]["batches"]], ["wave:batch_1"])

    def test_a_given_host_call_is_used_in_place_of_the_drivers_own_rendering(self) -> None:
        driver = self._driver("one_call")
        plan = {"harness_id": "dsh", "strategy_kind": "script_parallel", "tool": "workflow", "run_in_background": False, "max_parallel": 4, "instruction": "",
                "args": {"description": "x", "args": {"batches": [{"id": "wave:batch_1", "p": "from the envelope"}]}}}
        driver.hand_to_host(self._action(**plan))
        self.assertEqual(driver.host_calls[0][1]["args"]["batches"][0]["p"], "from the envelope")

    def test_a_wrong_tool_name_fails_the_driver(self) -> None:
        driver = self._driver("one_call")
        plan = {"harness_id": "dsh", "strategy_kind": "script_parallel", "tool": "Task", "run_in_background": False, "max_parallel": 4, "instruction": "", "args": {"args": {"batches": [{"id": "wave:batch_1"}]}}}
        with self.assertRaises(DriverError) as caught:
            driver.hand_to_host(self._action(**plan))
        self.assertIn("offers 'workflow'", str(caught.exception))

    def test_more_jobs_than_max_parallel_in_one_call_fails_the_driver(self) -> None:
        driver = self._driver("one_call")
        batches = [{"id": f"wave:batch_{n}", "p": "x"} for n in range(1, 6)]
        plan = {"harness_id": "dsh", "strategy_kind": "script_parallel", "tool": "workflow", "run_in_background": False, "max_parallel": 4, "instruction": "", "args": {"args": {"batches": batches}}}
        with self.assertRaises(DriverError) as caught:
            driver.hand_to_host(self._action(**plan))
        self.assertIn("max_parallel is 4", str(caught.exception))

    def test_more_per_job_calls_than_max_parallel_fails_the_driver(self) -> None:
        driver = self._driver("per_job")
        calls = [{"description": f"wave:batch_{n}", "prompt": "x"} for n in range(1, 7)]
        plan = {"harness_id": "claude", "strategy_kind": "native_parallel", "tool": "Task", "run_in_background": False, "max_parallel": 4, "instruction": "", "args": {"calls": calls}}
        with self.assertRaises(DriverError):
            driver.hand_to_host(self._action(**plan))

    def test_a_call_that_does_not_carry_the_job_fails_the_driver(self) -> None:
        driver = self._driver("per_job")
        plan = {"harness_id": "claude", "strategy_kind": "native_parallel", "tool": "Task", "run_in_background": False, "max_parallel": 4, "instruction": "", "args": {"calls": [{"description": "another-job", "prompt": "x"}]}}
        with self.assertRaises(DriverError) as caught:
            driver.hand_to_host(self._action(**plan))
        self.assertIn("does not carry job", str(caught.exception))

    def test_an_unknown_shape_is_refused(self) -> None:
        with self.assertRaises(DriverError):
            HostDriver(Path(tempfile.gettempdir()), server=StubServer([]), host_shape="two_calls")

    def test_per_job_codex_uses_spawn_agent_and_prompt_job_id(self) -> None:
        driver = self._driver("per_job", harness="codex")
        action = {
            "action": "DISPATCH",
            "job_id": "wave:batch_1",
            "subagent_prompt": "job_id: wave:batch_1; lease_token: tok-1; do it",
            "details": {},
        }
        driver.hand_to_host(action)
        self.assertEqual([tool for tool, _ in driver.host_calls], ["spawn_agent"])
        self.assertEqual(driver.host_calls[0][1], {"prompt": "job_id: wave:batch_1; lease_token: tok-1; do it"})

        bad_plan = {
            "harness_id": "codex",
            "strategy_kind": "native_parallel",
            "tool": "spawn_agent",
            "run_in_background": False,
            "max_parallel": 4,
            "instruction": "",
            "args": {"calls": [{"prompt": "job_id: other-job"}]},
        }
        with self.assertRaises(DriverError) as caught:
            driver.hand_to_host(self._action(**bad_plan))
        self.assertIn("does not carry job", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
