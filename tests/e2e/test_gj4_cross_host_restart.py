"""GJ-4 cross-host interruption and recovery across real MCP server processes (task P11-05, tier T2).

Starts in one host shape (`dsh`/`one_call` or `claude`/`per_job`), simulates hard OS process kill mid-run,
resumes in the opposite host shape (`claude`/`per_job` or `dsh`/`one_call`), verifies lease staleness/replay
(`ERR-LEASE-STALE`, `ERR-LEASE-REPLAY`) and S02.6 `ERR-RUN-BLOCKED` lock behavior, and verifies offline via CLI.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HOST_SHAPES, HostDriver, ToolError, open_request
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker
from tests.e2e.test_gj4_process_restart import ProcessServer, _page_digests
from tests.e2e.test_gj_receipt_offline_verify import BLOCK_NETWORK_VERIFY

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
ANSWERS = {"approve_tree": "approve", "contexts": CONTEXTS}
HOST_PREFIXES = ("CLAUDE", "DSH_", "CODEX", "HERMES", "OPENCODE", "CURSOR", "GEMINI", "AGY_", "ANTIGRAVITY_", "OPENAI_")
HOST_DROP_KEYS = frozenset({"AAF_WORKSPACE", "PLUGIN_ROOT", "PLUGIN_DATA"})
BLANK_KEYS = ("JEV_API_KEY", "AAF_DECISION_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY", "AAF_DECISION_RAIL")


def host_env(harness: str, project: Path, key_store: Path) -> dict[str, str]:
    """Build a clean subprocess environment exposing only the named host's session signals."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(HOST_PREFIXES) and k.upper() not in HOST_DROP_KEYS
    }
    for key in BLANK_KEYS:
        env[key] = ""
    env.update({"PYTHONUTF8": "1", "PYTHONPATH": str(ROOT), "AAF_KEY_STORE": str(key_store)})
    if harness == "dsh":
        env["DSH_SESSION_ID"] = "gj4-cross-host-dsh"
    elif harness == "claude":
        env["CLAUDE_PROJECT_DIR"] = str(project)
        env["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
    else:
        raise ValueError(f"unsupported cross-host harness {harness!r}")
    return env


class CrossHostServerProcess(ProcessServer):
    """Real `architect-cli mcp --harness <host>` subprocess bound to a single host environment."""

    def __init__(self, project: Path, key_store: Path, harness: str) -> None:
        self.harness = harness
        self.process = subprocess.Popen(  # noqa: S603 - fixed repository CLI entrypoint
            [
                sys.executable,
                "-m",
                "architect_framework.interfaces.cli.main",
                "--workspace",
                str(project),
                "mcp",
                "--harness",
                harness,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=host_env(harness, project, key_store),
        )


class CrossHostDriver(HostDriver):
    """HostDriver bound to a real MCP subprocess of the specified host shape."""

    def __init__(self, project: Path, key_store: Path, host_shape: str, **options: Any) -> None:
        harness = HOST_SHAPES[host_shape]
        self.server_process = CrossHostServerProcess(project, key_store, harness)
        super().__init__(project, server=self.server_process, host_shape=host_shape, **options)


def _offline_verify(project: Path, key_store: Path) -> tuple[int, dict[str, Any], str]:
    """Run CLI `verify` in a fresh process with sockets blocked against external key store."""
    proc = subprocess.run(  # noqa: S603 - fixed test invocation
        [sys.executable, "-c", BLOCK_NETWORK_VERIFY, str(project)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=host_env("dsh", project, key_store),
        timeout=120,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {}
    return proc.returncode, payload, proc.stderr


class CrossHostRestartTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj4-xh-")
        self.addCleanup(self._tmp.cleanup)
        self.project = materialize("rest_backend", Path(self._tmp.name))
        self.keys = Path(self._tmp.name) / "key-store"
        self.drivers: list[CrossHostDriver] = []
        self.addCleanup(self._cleanup_drivers)

    def _cleanup_drivers(self) -> None:
        for drv in self.drivers:
            proc = drv.server_process.process
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=15)

    def spawn(self, host_shape: str) -> CrossHostDriver:
        driver = CrossHostDriver(self.project, self.keys, host_shape, workers=WORKERS, answers=ANSWERS)
        self.drivers.append(driver)
        return driver

    def _expected_tool(self, host_shape: str) -> str:
        return {"one_call": "workflow", "per_job": "Task"}[host_shape]

    def _assert_host_calls(self, driver: CrossHostDriver, host_shape: str) -> None:
        tool = self._expected_tool(host_shape)
        self.assertTrue(driver.host_calls, f"expected {tool} calls for {host_shape}")
        self.assertEqual({name for name, _ in driver.host_calls}, {tool})
        for _, args in driver.host_calls:
            if tool == "workflow":
                batches = args["args"]["batches"]
                self.assertGreaterEqual(len(batches), 1)
                self.assertLessEqual(len(batches), 4)
                self.assertEqual(args["code"].count("parallel("), 1)
            else:
                self.assertEqual(args.get("subagent_type"), "general-purpose")
                self.assertTrue(args.get("description"))

    def _drive_to_partial_stage3(
        self, host_shape: str
    ) -> tuple[list[str], dict[str, str], dict[str, Any], dict[str, Any]]:
        """Start in `host_shape`, commit half of Stage 3 pages, lease the rest, then hard-kill."""
        p1 = self.spawn(host_shape)
        p1.drive(goal="document this project", max_steps=20, stop_states=("STAGE3_WAVE_AUTHORING",))
        first_wave = p1.call("architect_run_step")
        self.assertEqual((first_wave["state"], first_wave["action"]["action"]), ("STAGE3_WAVE_AUTHORING", "DISPATCH"))
        planned = list(first_wave["action"]["details"]["input"]["pages"])
        self.assertGreaterEqual(len(planned), 2, f"expected >=2 planned pages, got {planned}")

        half = max(1, len(planned) // 2)
        first_half = planned[:half]
        full_pages = author_worker(first_wave["action"], self.project).pages
        partial_pages = {p: full_pages[p] for p in first_half}
        p1.hand_to_host(first_wave["action"])
        first_lease = first_wave["action"]["lease"]
        accepted = p1.call(
            "architect_job_complete",
            job_id=first_wave["action"]["job_id"],
            agent_id=str(first_lease["agent_id"]),
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(partial_pages)},
            pages=partial_pages,
            lease_token=first_lease,
        )
        self.assertEqual(accepted["status"], "ACCEPTED")
        kept = _page_digests(self.project)
        self.assertEqual(sorted(kept), sorted(first_half))

        second_wave = p1.call("architect_run_step")
        self.assertEqual((second_wave["state"], second_wave["action"]["action"]), ("STAGE3_WAVE_AUTHORING", "DISPATCH"))
        missing = [p for p in planned if p not in kept]
        self.assertEqual(second_wave["action"]["details"]["input"]["pages"], missing)
        self.assertEqual(p1.call("architect_runs_observe")["harness"], HOST_SHAPES[host_shape])
        self._assert_host_calls(p1, host_shape)
        dead_lease = second_wave["action"]["lease"]
        p1.server_process.kill()
        return planned, kept, second_wave["action"], dead_lease

    def _assert_stale_and_complete(
        self,
        driver: CrossHostDriver,
        resumed_action: dict[str, Any],
        dead_lease: dict[str, Any],
        kept: dict[str, str],
        planned: list[str],
    ) -> dict[str, Any]:
        """Assert dead lease fails with ERR-LEASE-STALE, complete missing pages, and return new consumed lease."""
        missing = [p for p in planned if p not in kept]
        self.assertEqual(resumed_action["action"], "DISPATCH")
        self.assertEqual(resumed_action["details"]["input"]["pages"], missing)
        new_lease = resumed_action["lease"]
        self.assertEqual(new_lease["run_id"], dead_lease["run_id"])
        self.assertEqual(new_lease["attempt"], dead_lease["attempt"] + 1)
        self.assertNotEqual(new_lease["signature"], dead_lease["signature"])

        with self.assertRaises(ToolError) as stale_err:
            driver.call(
                "architect_job_complete",
                job_id=resumed_action["job_id"],
                agent_id=str(dead_lease["agent_id"]),
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [missing[0]]},
                pages={missing[0]: "# stale lease from dead host\n"},
                lease_token=dead_lease,
            )
        self.assertIn("ERR-LEASE-STALE", stale_err.exception.message)
        self.assertEqual(_page_digests(self.project), kept)

        driver.respond(resumed_action)
        after_complete = _page_digests(self.project)
        self.assertEqual(sorted(after_complete), sorted(planned))
        self.assertEqual({p: after_complete[p] for p in kept}, kept)

        with self.assertRaises(ToolError) as replay_err:
            driver.call(
                "architect_job_complete",
                job_id=resumed_action["job_id"],
                agent_id=str(new_lease["agent_id"]),
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [missing[0]]},
                pages={missing[0]: "# replayed lease output\n"},
                lease_token=new_lease,
            )
        self.assertIn("ERR-LEASE-REPLAY", replay_err.exception.message)
        self.assertEqual(_page_digests(self.project), after_complete)
        return new_lease

    def _assert_offline_verified(self, expected_pages: int) -> None:
        code, verdict, stderr = _offline_verify(self.project, self.keys)
        self.assertEqual(code, 0, stderr + json.dumps(verdict))
        self.assertEqual((verdict["status"], verdict["verdict"]), ("VERIFIED", "VERIFIED"))
        self.assertEqual(verdict["gate"]["status"], "PASS")
        self.assertEqual(verdict["receipt"]["status"], "VERIFIED")
        receipt = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FINALIZED_DONE")
        self.assertEqual(receipt["verified_pages"], expected_pages)
        self.assertTrue(receipt["catalog_digest"])
        self.assertEqual(receipt["approval"]["option_id"], "approve")

    def test_dsh_one_call_killed_mid_stage3_resumes_in_claude_per_job_and_verifies(self) -> None:
        planned, kept, _dead_action, dead_lease = self._drive_to_partial_stage3("one_call")

        p2 = self.spawn("per_job")
        self.assertEqual(p2.call("architect_runs_observe")["harness"], "claude")
        resumed_step = p2.call("architect_run_step")
        self.assertEqual(resumed_step["harness"], "claude")
        self._assert_stale_and_complete(p2, resumed_step["action"], dead_lease, kept, planned)

        for _ in range(8):
            step = p2.call("architect_run_step")
            if step["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            p2.respond(step["action"])
        else:
            self.fail("resumed claude/per_job process did not reach Stage 4")
        finalized = finalize_after_critic(p2)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self._assert_host_calls(p2, "per_job")
        p2.server_process.kill()

        self._assert_offline_verified(len(planned))

    def test_claude_per_job_killed_mid_stage3_resumes_in_dsh_one_call_and_cross_host_finalize(self) -> None:
        planned, kept, _dead_action, dead_lease = self._drive_to_partial_stage3("per_job")

        p2 = self.spawn("one_call")
        resumed_start = p2.call("architect_run_start", goal="document this project", profile="standard")
        self.assertEqual((resumed_start["status"], resumed_start["state"]), ("RESUMED", "STAGE3_WAVE_AUTHORING"))
        self.assertEqual(p2.call("architect_runs_observe")["harness"], "dsh")
        self.assertTrue(list((self.project / ".aaf" / "locks").glob("run.lock.*.bak")))
        profile_doc = json.loads((self.project / ".aaf" / "harness-profile.json").read_text(encoding="utf-8"))
        self.assertEqual(profile_doc["harness"], "claude")

        resumed_step = p2.call("architect_run_step")
        self.assertEqual(resumed_step["harness"], "dsh")
        resumed = resumed_step["action"]
        consumed_lease = self._assert_stale_and_complete(p2, resumed, dead_lease, kept, planned)

        for _ in range(8):
            step = p2.call("architect_run_step")
            if step["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            p2.respond(step["action"])
        else:
            self.fail("resumed dsh/one_call process did not reach Stage 4")
        self._assert_host_calls(p2, "one_call")
        p2.server_process.kill()

        # Third process switches back to claude/per_job before Stage 4 critic + finalize; replay remains blocked.
        p3 = self.spawn("per_job")
        self.assertEqual(p3.call("architect_runs_observe")["harness"], "claude")
        with self.assertRaises(ToolError) as replay_err:
            p3.call(
                "architect_job_complete",
                job_id=resumed["job_id"],
                agent_id=str(consumed_lease["agent_id"]),
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [planned[-1]]},
                pages={planned[-1]: "# replayed after second restart\n"},
                lease_token=consumed_lease,
            )
        self.assertIn("ERR-LEASE-REPLAY", replay_err.exception.message)
        finalized = finalize_after_critic(p3)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self._assert_host_calls(p3, "per_job")
        p3.server_process.kill()

        self._assert_offline_verified(len(planned))

    def test_cross_host_live_run_lock_blocked_and_approval_recovery(self) -> None:
        p1 = self.spawn("one_call")
        steps = p1.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        self._assert_host_calls(p1, "one_call")
        open_req = open_request(self.project, "approve_tree")
        self.assertEqual(open_req["status"], "OPEN")

        lock_doc = json.loads((self.project / ".aaf" / "run.lock").read_text(encoding="utf-8"))
        holder_pid = int(lock_doc["pid"])
        holder_started = str(lock_doc["started_at"])
        self.assertEqual(holder_pid, p1.server_process.process.pid)
        before_state = (self.project / ".aaf" / "pipeline-state.json").read_bytes()

        # While DSH process is alive, a competing Claude process calling CLI `start` fails fast with ERR-RUN-BLOCKED.
        t0 = time.monotonic()
        competing = subprocess.run(  # noqa: S603 - fixed CLI invocation
            [
                sys.executable,
                "-m",
                "architect_framework.interfaces.cli.main",
                "--workspace",
                str(self.project),
                "start",
                "--goal",
                "competing",
                "--harness",
                "claude",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=host_env("claude", self.project, self.keys),
            timeout=30,
        )
        self.assertLess(time.monotonic() - t0, 20.0, "competing start waited instead of failing fast")
        self.assertNotEqual(competing.returncode, 0)
        cli_err = json.loads(competing.stdout)
        self.assertEqual((cli_err["status"], cli_err["code"]), ("ERROR", "ERR-RUN-BLOCKED"))
        self.assertIn(str(holder_pid), cli_err["reason"])
        self.assertIn(holder_started, cli_err["reason"])
        self.assertEqual((self.project / ".aaf" / "pipeline-state.json").read_bytes(), before_state)

        p1.server_process.kill()

        p2 = self.spawn("per_job")
        resumed = p2.call("architect_run_start", goal="document this project", profile="standard")
        self.assertEqual((resumed["status"], resumed["state"]), ("RESUMED", "STAGE2_AWAITING_TREE_APPROVAL"))
        new_lock = json.loads((self.project / ".aaf" / "run.lock").read_text(encoding="utf-8"))
        self.assertEqual(int(new_lock["pid"]), p2.server_process.process.pid)

        asked = p2.call("architect_run_step")["action"]
        self.assertEqual(asked["action"], "ASK_USER")
        self.assertEqual(asked["question"]["request_id"], open_req["request_id"])
        approved = p2.answer(asked["question"])
        self.assertTrue(approved["approval_verified"])

        p2.drive_on(max_steps=20, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        finalized = finalize_after_critic(p2)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self._assert_host_calls(p2, "per_job")
        p2.server_process.kill()

        self._assert_offline_verified(len(_page_digests(self.project)))

    def test_stage3_wave_audit_still_rejects_rogue_run_lock_write(self) -> None:
        from types import SimpleNamespace
        from architect_framework.application.stages.stage3_wave_audit import (
            audit_active_wave,
            capture_wave_audit_baseline,
        )
        from architect_framework.application.stages.stage3_wave_recovery import reconcile_wave_baseline_after_recovery
        from architect_framework.application.workspace_layout import layout_for

        layout = layout_for(self.project)
        lock_file = layout.path("run_lock")
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_file.write_text(json.dumps({"run_id": "r-lock-sec", "version": 1, "pid": os.getpid()}), encoding="utf-8")
        capture_wave_audit_baseline(
            self.project, run_id="r-lock-sec", job_id="wave:batch_1", scopes=["architecture/overview.md"], phase="active"
        )
        lock_file.write_text(json.dumps({"run_id": "r-lock-sec", "version": 9, "pid": 999999}), encoding="utf-8")

        stub = SimpleNamespace(
            workspace_root=self.project,
            layout=layout,
            fsm=SimpleNamespace(current_state="STAGE3_WAVE_AUTHORING"),
            state_seal=SimpleNamespace(last_lock_rotation={"pre_lock_stat": [999, 999], "lock_file": lock_file}),
        )
        reconcile_wave_baseline_after_recovery(stub, journal_recovered=False)
        stray = audit_active_wave(self.project)
        self.assertIn(".aaf/run.lock", stray)


if __name__ == "__main__":
    unittest.main()
