"""GJ-CC-01: GJ-1 and negative journeys on the Claude Code host shape (`per_job`, harness `claude`, task P11-02, tier T2).

The server runs as shipped `architect-cli mcp` subprocesses whose environment signals Claude Code (`CLAUDE_PROJECT_DIR`,
no DSH variables). Every worker dispatch goes through one `Task` call per job (`max_parallel <= 4`), approvals carry
`<= 4` options, the finished receipt verifies in a fresh offline process, and core negative journeys fail closed on the
`claude` / `per_job` shape.
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.dispatch_strategy import harness_descriptor, render_dispatch_batches
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.workspace_layout import layout_for
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, ToolError
from tests.e2e.neg_support import run_state_digest
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj_neg_reviewer_is_author import PASS_PAYLOAD
from tests.test_hook_protocol import JOB_COMPLETE, claude_call, denial, hook, one_json

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
STATE_ORDER = [
    "STAGE0_AWAITING_CLARIFICATION",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "STAGE3_WAVE_AUTHORING",
    "STAGE4_VERIFICATION_AND_JEV",
]
_BLANK_JEV_VARS = ("JEV_API_KEY", "AAF_DECISION_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY")


def claude_environment(key_store: Path, project: Path) -> dict[str, str]:
    """Environment of an MCP/verify process started by Claude Code: `CLAUDE_PROJECT_DIR`, no DSH variables."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("DSH")
        and not k.startswith("CLAUDE")
        and k not in ("AAF_WORKSPACE", *_BLANK_JEV_VARS)
    }
    return {
        **env,
        "CLAUDE_PROJECT_DIR": str(project),
        "PYTHONUTF8": "1",
        "PYTHONPATH": str(ROOT),
        "AAF_KEY_STORE": str(key_store),
    }


class ClaudeServerProcess:
    """`handle_message` over stdio of a real `architect-cli mcp` subprocess in a Claude Code environment."""

    def __init__(self, project: Path, key_store: Path) -> None:
        self.process = subprocess.Popen(  # noqa: S603 - fixed repository entrypoint
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(project), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=claude_environment(key_store, project),
        )
        self._stopped = False

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise DriverError("the Claude MCP server subprocess died")
        return json.loads(line)  # type: ignore[no-any-return]

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=30)
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                stream.close()


class GjCcPerJobTests(unittest.TestCase):
    """AC1: GJ-1 on `rest_backend` with `harness='claude'`, `host_shape='per_job'` across fresh subprocesses."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-cc-01-")
        self.addCleanup(self._tmp.cleanup)
        self.project = seed_rest_backend_contract(materialize("rest_backend", Path(self._tmp.name)))
        self.keys = Path(self._tmp.name) / "key-store"
        self.servers: list[ClaudeServerProcess] = []
        self.addCleanup(lambda: [s.stop() for s in self.servers])

    def driver(self) -> HostDriver:
        server = ClaudeServerProcess(self.project, self.keys)
        self.servers.append(server)
        return HostDriver(
            self.project,
            server=server,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="per_job",
        )

    def test_gj1_claude_per_job_reaches_verified_receipt(self) -> None:
        self.assertFalse((self.project / ".aaf").exists())
        states: list[str] = []
        transcript: list[dict[str, Any]] = []
        host_calls: list[tuple[str, dict[str, Any]]] = []

        # Process 1: probe harness, start, clarify, harvest, and plan up to tree approval.
        first = self.driver()
        probe = first.call("architect_harness_probe")
        self.assertEqual((probe["harness"], probe["dispatch_tool"], probe["call_shape"]), ("claude", "Task", "per_job"))
        self.assertIsNone(probe["max_parallel"])
        self.assertEqual(probe["interaction"]["mode"], "ask_tool")
        self.assertEqual(probe["interaction"]["tool_name"], "AskUserQuestion")
        self.assertLessEqual(int(probe["interaction"]["max_options"]), 4)
        steps = first.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        states += [s.state for s in steps]
        for needed in (".aaf/pipeline-state.json", ".aaf/project-passport.json", ".aaf/source-inventory.json", ".aaf/tree-preview.json"):
            self.assertTrue((self.project / needed).is_file(), f"{needed} is missing at approval")
        self.assertFalse((self.project / "architecture").exists())
        transcript += first.transcript
        host_calls += first.host_calls
        first.server.stop()

        # Process 2: APPROVAL has <= 4 options; approving dispatches waves via `Task` calls.
        second = self.driver()
        stepped = second.call("architect_run_step")
        asked = stepped["action"]
        self.assertEqual(asked["action"], "ASK_USER")
        request = asked["question"]
        self.assertEqual({o["option_id"] for o in request["options"]}, {"approve", "reject", "defer"})
        self.assertLessEqual(len(request["options"]), 4)
        need = stepped["user_view"]["needs_you"]
        self.assertIsNotNone(need)
        self.assertLessEqual(len(need["options"]), 4)
        self.assertEqual(asked["details"]["how"]["tool_name"], "AskUserQuestion")
        ask_hc = asked["details"]["host_call"]
        self.assertEqual((ask_hc["harness_id"], ask_hc["mode"], ask_hc["tool"]), ("claude", "ask_tool", "AskUserQuestion"))
        self.assertLessEqual(int(ask_hc["max_options"]), 4)
        ask_qs = ask_hc["args"]["questions"]
        self.assertEqual(len(ask_qs), 1)
        self.assertLessEqual(len(ask_qs[0]["options"]), 4)
        self.assertEqual([o["label"] for o in ask_qs[0]["options"]], [o["label"] for o in need["options"]])
        second.hand_ask_to_host(asked)
        approved = second.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertTrue(approved["approval_verified"])
        states.append(approved["state"])
        for _ in range(12):
            response = second.call("architect_run_step")
            states.append(response["state"])
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            second.respond(response["action"])
        else:
            self.fail(f"the run did not reach Stage 4 verification: {states[-4:]}")
        transcript += second.transcript
        host_calls += second.host_calls
        second.server.stop()

        # Process 3: scripted critic + finalize.
        third = self.driver()
        finalized = finalize_after_critic(third)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        transcript += third.transcript
        host_calls += third.host_calls
        third.server.stop()

        visited = list(dict.fromkeys(states))
        self.assertIn(visited, (STATE_ORDER, ["STAGE0_PROBING", *STATE_ORDER]))

        completed = [t["arguments"]["job_id"] for t in transcript if t["tool"] == "architect_job_complete" and not t["is_error"]]
        self.assertTrue(completed)
        self.assertTrue(first.ask_calls and second.ask_calls)
        self.assertEqual({tool for tool, _ in first.ask_calls + second.ask_calls}, {"AskUserQuestion"})
        self.assertEqual({tool for tool, _ in host_calls}, {"Task"})
        self.assertEqual([args["description"] for _, args in host_calls], completed)
        for _, args in host_calls:
            self.assertEqual(args["subagent_type"], "general-purpose")
            self.assertTrue(args["prompt"].strip())

        worker_host_calls = [
            t["response"]["action"]["details"]["host_call"]
            for t in transcript
            if t["tool"] in ("architect_run_start", "architect_run_step", "architect_ask_user")
            and not t["is_error"]
            and isinstance(t["response"], dict)
            and (t["response"].get("action") or {}).get("action") == "DISPATCH"
            and "host_call" in ((t["response"].get("action") or {}).get("details") or {})
        ]
        self.assertTrue(worker_host_calls)
        for hc in worker_host_calls:
            self.assertEqual((hc["harness_id"], hc["tool"], hc["strategy_kind"]), ("claude", "Task", "native_parallel"))
            self.assertIsNone(hc["max_parallel"])

        # Unbounded by default: all 6 jobs dispatch together without an artificial 4-worker cap.
        _, claude_desc = harness_descriptor("claude", self.project)
        sample_jobs = [{"job_id": f"wave--w1--j{i}", "label": f"wave--w1--j{i}", "prompt": f"p{i}"} for i in range(6)]
        batches = render_dispatch_batches("claude", claude_desc, sample_jobs)
        self.assertEqual([len(b.args["calls"]) for b in batches], [6])
        self.assertTrue(all(b.max_parallel is None and b.tool == "Task" for b in batches))
        # Explicit cap still splits deterministically when configured.
        capped_desc = {**claude_desc, "subagents": {**claude_desc["subagents"], "max_parallel": 2}}
        capped_batches = render_dispatch_batches("claude", capped_desc, sample_jobs)
        self.assertEqual([len(b.args["calls"]) for b in capped_batches], [2, 2, 2])

        pages = [p for p in (self.project / "architecture").rglob("*.md")]
        self.assertTrue(pages)
        self.assertTrue((self.project / "architecture" / "RUN-REPORT.md").is_file())

        # Process 4: offline verification in a fresh process.
        receipt = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FINALIZED_DONE")
        verify = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(self.project), "verify"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=claude_environment(self.keys, self.project),
        )
        self.assertEqual(verify.returncode, 0, verify.stderr + verify.stdout[:600])
        self.assertIn("VERIFIED", verify.stdout)


class GjCcPerJobNegativeTests(unittest.TestCase):
    """AC2: Reused negative scenarios exercised on `harness='claude'`, `host_shape='per_job'`."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-cc-neg-")
        self.addCleanup(self._tmp.cleanup)
        self.project = seed_rest_backend_contract(materialize("rest_backend", Path(self._tmp.name)))

    def new_driver(self) -> HostDriver:
        return HostDriver(
            self.project,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="per_job",
            harness="claude",
        )

    def _to_approval(self) -> tuple[HostDriver, dict[str, Any]]:
        driver = self.new_driver()
        steps = driver.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        action = driver.call("architect_run_step")["action"]
        self.assertEqual(action["action"], "ASK_USER")
        return driver, action["question"]

    def _to_wave(self) -> tuple[HostDriver, dict[str, Any]]:
        driver, request = self._to_approval()
        self.assertEqual(driver.server.active_harness_id, "claude")
        approved = driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertTrue(approved["approval_verified"])
        action = driver.call("architect_run_step")["action"]
        self.assertEqual((action["action"], action["stage"]), ("DISPATCH", "stage3"))
        return driver, action

    def test_free_text_and_stale_approval_refused_on_claude_per_job(self) -> None:
        driver, request = self._to_approval()
        before = run_state_digest(self.project)
        for phrase in ("yes", "ok", "đồng ý", "approve"):
            with self.assertRaises(ToolError) as caught:
                driver.call("architect_ask_user", request_id=request["request_id"], text=phrase)
            self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", caught.exception.message)
            self.assertEqual(run_state_digest(self.project), before)

        preview_path = self.project / ".aaf" / "tree-preview.json"
        preview = json.loads(preview_path.read_text(encoding="utf-8"))
        preview["digest"] = "f" * 64
        preview_path.write_text(json.dumps(preview), encoding="utf-8")
        with self.assertRaises(ToolError) as stale_err:
            driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertIn("ERR-INTERACTION-STALE", stale_err.exception.message)
        self.assertEqual(run_state_digest(self.project), before)
        again = driver.call("architect_run_step")["action"]
        self.assertEqual(again["action"], "ASK_USER")
        self.assertEqual(again["question"]["subject_digest"], "f" * 64)

    def test_out_of_scope_write_hooks_and_commit_and_leader_no_job_on_claude(self) -> None:
        driver, action = self._to_wave()
        planned = list(action["details"]["input"]["pages"])
        self.assertTrue(planned)

        # Claude PreToolUse hooks on the real leased wave job:
        outside = hook("pre-tool-use", "claude", claude_call(self.project, "Write", {"file_path": "src/other.py"}, worker=True), self.project)
        self.assertEqual(outside.returncode, 2)
        self.assertEqual(one_json(outside)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("POL-JOB-SCOPE", denial(outside))

        shell_out = hook("pre-tool-use", "claude", claude_call(self.project, "Bash", {"command": "echo hijack > src/out.py"}, worker=True), self.project)
        self.assertEqual(shell_out.returncode, 2)
        self.assertIn("POL-JOB-SCOPE", denial(shell_out))

        inside = hook("pre-tool-use", "claude", claude_call(self.project, "Write", {"file_path": planned[0]}, worker=True), self.project)
        self.assertEqual(inside.returncode, 0, inside.stderr)

        leader_write = hook("pre-tool-use", "claude", claude_call(self.project, "Write", {"file_path": planned[0]}, worker=False), self.project)
        self.assertEqual(leader_write.returncode, 2)
        self.assertIn("POL-RUN-GUARD", denial(leader_write))

        leader_job = hook("pre-tool-use", "claude", claude_call(self.project, JOB_COMPLETE, {"job_id": action["job_id"]}, worker=False), self.project)
        self.assertEqual(leader_job.returncode, 2)
        self.assertIn("POL-LEADER-NO-JOB", denial(leader_job))

        # Commit boundary refuses out-of-scope page without mutating state, then valid completion succeeds.
        before = run_state_digest(self.project)
        lease = action["lease"]
        with self.assertRaises(ToolError) as commit_err:
            driver.call(
                "architect_job_complete",
                job_id=action["job_id"],
                agent_id=lease["agent_id"],
                payload={"status": "AUTHORED"},
                pages={"src/evil.py": "x = 1\n"},
                lease_token=lease,
            )
        self.assertIn("ERR-UNAUTHORIZED-WRITE", commit_err.exception.message)
        self.assertFalse((self.project / "src" / "evil.py").exists())
        self.assertEqual(run_state_digest(self.project), before)

        again = driver.call("architect_run_step")["action"]
        done = driver.run_worker(again)
        self.assertEqual(done["status"], "ACCEPTED")
        self.assertEqual(driver.host_calls[-1][0], "Task")

    def test_secret_in_page_lease_replay_and_author_reviewer_refused_on_claude_per_job(self) -> None:
        driver, action = self._to_wave()
        planned = list(action["details"]["input"]["pages"])
        lease = action["lease"]
        fake_secret = "sk-" + "ant-" + "testkey00001111222233334444"

        with self.assertRaises(ToolError) as secret_err:
            driver.call(
                "architect_job_complete",
                job_id=action["job_id"],
                agent_id=lease["agent_id"],
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [planned[0]]},
                pages={planned[0]: f"# Secret\n\ntoken={fake_secret}\n"},
                lease_token=lease,
            )
        self.assertIn("ERR-SECRET-IN-ARTIFACT", secret_err.exception.message)
        self.assertFalse((self.project / planned[0]).exists())
        self.assertNotIn(fake_secret, json.dumps([t["response"] for t in driver.transcript]))
        for log_file in (self.project / ".aaf").rglob("*"):
            if log_file.is_file():
                self.assertNotIn(fake_secret, log_file.read_text(encoding="utf-8", errors="replace"))

        # Complete wave, refuse replay of the consumed lease, and drive to Stage 4.
        again = driver.call("architect_run_step")["action"]
        consumed_lease = again["lease"]
        accepted = driver.run_worker(again)
        self.assertEqual((accepted["status"], driver.host_calls[-1][0]), ("ACCEPTED", "Task"))
        with self.assertRaises(ToolError) as replay_err:
            driver.call(
                "architect_job_complete",
                job_id=again["job_id"],
                agent_id=consumed_lease["agent_id"],
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [planned[0]]},
                pages={planned[0]: "# replay\n"},
                lease_token=consumed_lease,
            )
        self.assertIn("ERR-LEASE-REPLAY", replay_err.exception.message)

        steps = driver.drive_on(max_steps=12, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")

        # Stage 4 reviewer-is-author refusal with author-minted lease, then real critic finishes.
        wave_author = CriticLineage(self.project).author_agent_id()
        layout = layout_for(self.project)
        scopes = [layout.rel("reviews_dir") + "/", layout.rel("job_file", name="review_critic")]
        author_lease = dataclasses.asdict(
            driver.server.lease_manager.mint_lease(driver.server.fsm.ensure_run_id(), "review:critic", wave_author, "", scopes)
        )
        with self.assertRaises(ToolError) as rubber_err:
            driver.call("architect_job_complete", job_id="review:critic", agent_id=wave_author, payload=PASS_PAYLOAD, lease_token=author_lease)
        self.assertIn("ERR-RUBBER-STAMP-DETECTED", rubber_err.exception.message)

        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))


if __name__ == "__main__":
    unittest.main()
