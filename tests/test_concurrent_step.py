"""P09-12: Concurrent step, run lock, and expected_version CAS tests (SPEC_12 S12.1 #8, SPEC_02 S02.6)."""

from __future__ import annotations

import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.document_language import write_document_language
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.atomic_commit import append_journal, atomic_write
from architect_framework.application.kernel.state_seal import StateSealManager, is_pid_alive
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.interfaces.cli.main import build_server
from tests.e2e.projects import materialize
from tests.interaction_support import answer_with

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"


def _step_race_worker(
    ws_dir: str,
    key_store_dir: str,
    start_barrier: Any,
    hold_event: Any,
    queue: Any,
) -> None:
    os.environ["AAF_KEY_STORE"] = key_store_dir
    try:
        server = build_server("mcp", ws_dir, harness="dsh")
        start_barrier.wait(timeout=45)
        res = server.architect_run_step()
        queue.put(("OK", os.getpid(), res.get("status"), res.get("state"), res.get("code")))
    except PipelineError as exc:
        queue.put(("ERR", os.getpid(), exc.code, exc.message, dict(exc.details)))
    except Exception as exc:
        queue.put(("UNEXPECTED", os.getpid(), type(exc).__name__, str(exc)))
    finally:
        hold_event.wait(timeout=65)


def _fsm_cas_worker(
    contracts_dir: str,
    ws_dir: str,
    target_state: str,
    reason: str,
    barrier: Any,
    queue: Any,
) -> None:
    try:
        fsm = RunFSM(contracts_dir, ws_dir)
        expected = fsm.state_version
        barrier.wait(timeout=20)
        new_state = fsm.transition_to(target_state, reason, expected_version=expected)
        queue.put(("OK", new_state, fsm.state_version))
    except PipelineError as exc:
        queue.put(("ERR", exc.code, str(exc)))
    except Exception as exc:
        queue.put(("UNEXPECTED", type(exc).__name__, str(exc)))


def _subproc_env(key_store: Path) -> dict[str, str]:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONIOENCODING": "utf-8",
        "AAF_KEY_STORE": str(key_store),
        "JEV_API_KEY": "",
        "AAF_DECISION_API_KEY": "",
        "SDD_JUDGE_API_KEY": "",
        "JEV_KEY": "",
    }
    env.pop("AAF_WORKSPACE", None)
    return env


def _prepare_stage1_workspace(ws: Path, key_store: Path) -> str:
    """Initialize a workspace at STAGE1_HARVESTING, then stamp run.lock with an exited subprocess PID."""
    prev_key_store = os.environ.get("AAF_KEY_STORE")
    os.environ["AAF_KEY_STORE"] = str(key_store)
    try:
        write_document_language("en", ws)
        srv = build_server("mcp", ws, harness="dsh")
        srv.architect_run_start(goal="concurrent step test", profile="standard")
        res = answer_with(srv, "contexts", "orders")
        assert res["state"] == "STAGE1_HARVESTING", res
        run_id = srv.fsm.ensure_run_id()
        StateSealManager(ws).release_run_lock()
    finally:
        if prev_key_store is None:
            os.environ.pop("AAF_KEY_STORE", None)
        else:
            os.environ["AAF_KEY_STORE"] = prev_key_store

    stamp_code = (
        "import os, sys; "
        "from architect_framework.application.kernel.state_seal import StateSealManager; "
        "os.environ['AAF_KEY_STORE'] = sys.argv[3]; "
        "StateSealManager(sys.argv[1]).acquire_run_lock(sys.argv[2])"
    )
    subprocess.run(
        [sys.executable, "-c", stamp_code, str(ws), run_id, str(key_store)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=_subproc_env(key_store),
        timeout=60,
        check=True,
    )
    return run_id


class TestConcurrentStep(unittest.TestCase):
    def test_two_processes_stepping_same_run_one_wins_other_gets_typed_conflict(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = materialize("rest_backend", tmp_path / "ws")
            key_store = tmp_path / "keys"
            run_id = _prepare_stage1_workspace(ws, key_store)

            lock_before = StateSealManager(ws).load_run_lock()
            self.assertIsNotNone(lock_before)
            assert lock_before is not None
            self.assertFalse(is_pid_alive(int(lock_before["pid"])))

            barrier = ctx.Barrier(2)
            hold = ctx.Event()
            queue = ctx.Queue()
            procs = [
                ctx.Process(
                    target=_step_race_worker,
                    args=(str(ws), str(key_store), barrier, hold, queue),
                )
                for _ in range(2)
            ]
            for p in procs:
                p.start()
            try:
                outcomes = [queue.get(timeout=60) for _ in range(2)]
            finally:
                hold.set()
                for p in procs:
                    p.join(timeout=30)
            for p in procs:
                self.assertFalse(p.is_alive())
                self.assertEqual(p.exitcode, 0)

            winners = [o for o in outcomes if o[0] == "OK"]
            blocked = [o for o in outcomes if o[0] == "ERR"]
            self.assertEqual(len(winners), 1, f"expected 1 winner, got {outcomes}")
            self.assertEqual(len(blocked), 1, f"expected 1 ERR-RUN-BLOCKED loser, got {outcomes}")
            self.assertIn(winners[0][2], {"STEPPED", "STEP_NOOP", "AWAITING_USER", "BLOCKED"})
            self.assertNotEqual(winners[0][4], "ERR-RUN-BLOCKED")
            self.assertEqual(blocked[0][2], "ERR-RUN-BLOCKED")
            winner_pid = winners[0][1]
            self.assertEqual(blocked[0][4].get("holder_pid"), winner_pid)
            self.assertIn(str(winner_pid), blocked[0][3])

            lock_after = StateSealManager(ws).load_run_lock()
            self.assertIsNotNone(lock_after)
            assert lock_after is not None
            self.assertEqual(lock_after["run_id"], run_id)
            self.assertEqual(lock_after["pid"], winner_pid)
            self.assertGreaterEqual(int(lock_after["version"]), 2)

            pipeline_doc = json.loads(layout_for(ws).path("pipeline_state").read_text(encoding="utf-8"))
            self.assertEqual(pipeline_doc["run_id"], run_id)

    def test_live_run_lock_blocks_second_process_step_immediately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = materialize("rest_backend", tmp_path / "ws")
            key_store = tmp_path / "keys"
            run_id = _prepare_stage1_workspace(ws, key_store)

            holder_code = (
                "import json, os, sys; "
                "from architect_framework.application.kernel.state_seal import StateSealManager; "
                "os.environ['AAF_KEY_STORE'] = sys.argv[3]; "
                "lock = StateSealManager(sys.argv[1]).acquire_run_lock(sys.argv[2]); "
                "print(json.dumps(lock), flush=True); "
                "sys.stdin.read()"
            )
            env = _subproc_env(key_store)
            holder = subprocess.Popen(
                [sys.executable, "-c", holder_code, str(ws), run_id, str(key_store)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                cwd=ROOT,
                env=env,
            )
            try:
                assert holder.stdout is not None
                ready = holder.stdout.readline().strip()
                if not ready:
                    self.fail(holder.stderr.read() if holder.stderr else "holder failed")
                lock_doc = json.loads(ready)
                holder_pid = int(lock_doc["pid"])
                started_at = str(lock_doc["started_at"])
                self.assertEqual(holder_pid, holder.pid)
                self.assertTrue(is_pid_alive(holder_pid))

                before_state = layout_for(ws).path("pipeline_state").read_bytes()
                before_events = layout_for(ws).path("events").read_bytes()

                step_code = (
                    "import json, os, sys; "
                    "from architect_framework.interfaces.cli.main import main; "
                    "os.environ['AAF_KEY_STORE'] = sys.argv[2]; "
                    "raise SystemExit(main(['--workspace', sys.argv[1], 'step']))"
                )
                t0 = time.monotonic()
                competing = subprocess.run(
                    [sys.executable, "-c", step_code, str(ws), str(key_store)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    cwd=ROOT,
                    env=env,
                    timeout=60,
                )
                self.assertLess(time.monotonic() - t0, 45.0)
                self.assertNotEqual(competing.returncode, 0)
                payload = json.loads(competing.stdout)
                self.assertEqual(payload["status"], "ERROR")
                self.assertEqual(payload["code"], "ERR-RUN-BLOCKED")
                self.assertIn(str(holder_pid), payload["reason"])
                self.assertIn(started_at, payload["reason"])

                self.assertEqual(layout_for(ws).path("pipeline_state").read_bytes(), before_state)
                self.assertEqual(layout_for(ws).path("events").read_bytes(), before_events)
            finally:
                if holder.stdin:
                    holder.stdin.close()
                try:
                    holder.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    holder.kill()
                    holder.wait(timeout=5)

    def test_two_processes_expected_version_cas_race_on_fsm_transition(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            fsm_init = RunFSM(CONTRACTS, ws)
            fsm_init.transition_to("STAGE0_PROBING", "init", expected_version=fsm_init.state_version)

            barrier = ctx.Barrier(2)
            queue = ctx.Queue()
            procs = [
                ctx.Process(
                    target=_fsm_cas_worker,
                    args=(str(CONTRACTS), str(ws), "STAGE1_HARVESTING", f"cas-worker-{i}", barrier, queue),
                )
                for i in range(2)
            ]
            for p in procs:
                p.start()
            for p in procs:
                p.join(timeout=20)
                self.assertFalse(p.is_alive())
                self.assertEqual(p.exitcode, 0)

            outcomes = [queue.get(timeout=5) for _ in range(2)]
            ok = [o for o in outcomes if o[0] == "OK"]
            err = [o for o in outcomes if o[0] == "ERR"]
            self.assertEqual(len(ok), 1, f"expected 1 CAS winner, got {outcomes}")
            self.assertEqual(len(err), 1, f"expected 1 CAS loser, got {outcomes}")
            self.assertEqual(ok[0], ("OK", "STAGE1_HARVESTING", 3))
            self.assertEqual(err[0][1], "ERR-CAS-MISMATCH")

            layout = layout_for(ws)
            pipeline_doc = json.loads(layout.path("pipeline_state").read_text(encoding="utf-8"))
            self.assertEqual(pipeline_doc["state"], "STAGE1_HARVESTING")
            self.assertEqual(pipeline_doc["state_revision"], 3)
            self.assertEqual(len(pipeline_doc["transition_log"]), 2)
            events = [json.loads(line) for line in layout.path("events").read_text(encoding="utf-8").splitlines() if line.strip()]
            transitions = [e for e in events if e.get("event") == "state_transition"]
            self.assertEqual([t["revision"] for t in transitions], [2, 3])

    def test_step_with_stale_in_memory_state_version_raises_cas_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = materialize("rest_backend", tmp_path / "ws")
            prev_key_store = os.environ.get("AAF_KEY_STORE")
            os.environ["AAF_KEY_STORE"] = str(tmp_path / "keys")
            try:
                write_document_language("en", ws)
                srv_a = build_server("mcp", ws, harness="dsh")
                srv_a.architect_run_start(goal="cas check", profile="standard")
                answer_with(srv_a, "contexts", "orders")
                self.assertEqual(srv_a.fsm.current_state, "STAGE1_HARVESTING")

                srv_b = build_server("mcp", ws, harness="dsh")
                stale_version = srv_b.fsm.state_version
                srv_a.fsm.transition_to("STAGE2_TREE_PROPOSED", "srv_a advanced", expected_version=srv_a.fsm.state_version)

                before_bytes = layout_for(ws).path("pipeline_state").read_bytes()
                with self.assertRaises(PipelineError) as caught:
                    srv_b.fsm.transition_to("STAGE2_TREE_PROPOSED", "srv_b stale", expected_version=stale_version)
                self.assertEqual(caught.exception.code, "ERR-CAS-MISMATCH")
                self.assertEqual(layout_for(ws).path("pipeline_state").read_bytes(), before_bytes)
            finally:
                if prev_key_store is None:
                    os.environ.pop("AAF_KEY_STORE", None)
                else:
                    os.environ["AAF_KEY_STORE"] = prev_key_store

    def test_dead_pid_lock_and_pending_journal_recovered_on_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = materialize("rest_backend", tmp_path / "ws")
            key_store = tmp_path / "keys"
            run_id = _prepare_stage1_workspace(ws, key_store)

            lock_doc = StateSealManager(ws).load_run_lock()
            self.assertIsNotNone(lock_doc)
            assert lock_doc is not None
            dead_pid = int(lock_doc["pid"])
            self.assertFalse(is_pid_alive(dead_pid))

            partial_page = ws / "architecture" / "partial.md"
            atomic_write(partial_page, "partial-uncommitted")
            append_journal(
                ws,
                {
                    "event": "PREPARED",
                    "idempotency_key": "crashed-commit-1",
                    "files": {"architecture/partial.md": "0" * 64},
                    "timestamp": time.time(),
                },
            )

            prev_key_store = os.environ.get("AAF_KEY_STORE")
            os.environ["AAF_KEY_STORE"] = str(key_store)
            try:
                srv = build_server("mcp", ws, harness="dsh")
                step_res = srv.architect_run_step()
            finally:
                if prev_key_store is None:
                    os.environ.pop("AAF_KEY_STORE", None)
                else:
                    os.environ["AAF_KEY_STORE"] = prev_key_store

            self.assertIn(step_res["status"], {"STEPPED", "STEP_NOOP", "AWAITING_USER", "BLOCKED"})
            self.assertNotEqual(step_res.get("code"), "ERR-RUN-BLOCKED")
            self.assertFalse(partial_page.exists())
            archived = list(layout_for(ws).path("locks_dir").glob("run.lock.*.bak"))
            self.assertGreaterEqual(len(archived), 1)
            new_lock = StateSealManager(ws).load_run_lock()
            self.assertIsNotNone(new_lock)
            assert new_lock is not None
            self.assertEqual(new_lock["run_id"], run_id)
            self.assertEqual(new_lock["pid"], os.getpid())
