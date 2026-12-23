"""P06-04: Required expected_version and cross-process CAS on RunFSM.transition_to (S02.1, S02.6)."""

from __future__ import annotations

import ast
import inspect
import json
import multiprocessing
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"


def _race_worker(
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
        barrier.wait(timeout=15)
        new_state = fsm.transition_to(target_state, reason, expected_version=expected)
        queue.put(("OK", new_state, fsm.state_version))
    except PipelineError as exc:
        queue.put(("ERR", exc.code, str(exc)))
    except Exception as exc:  # pragma: no cover - diagnostic path for unexpected child failure
        queue.put(("UNEXPECTED", type(exc).__name__, str(exc)))


class TestFsmCas(unittest.TestCase):
    def test_two_process_barrier_race_applies_exactly_one_transition(self) -> None:
        ctx = multiprocessing.get_context("spawn")
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # Case 1: fresh workspace race (UNINITIALIZED v1 -> STAGE0_PROBING v2)
            barrier = ctx.Barrier(2)
            queue = ctx.Queue()
            procs = [
                ctx.Process(
                    target=_race_worker,
                    args=(str(CONTRACTS), str(ws), "STAGE0_PROBING", f"worker-{i}", barrier, queue),
                )
                for i in range(2)
            ]
            for p in procs:
                p.start()
            for p in procs:
                p.join(timeout=20)
                self.assertFalse(p.is_alive(), "race worker timed out")
                self.assertEqual(p.exitcode, 0)

            outcomes = [queue.get(timeout=5) for _ in range(2)]
            ok = [o for o in outcomes if o[0] == "OK"]
            err = [o for o in outcomes if o[0] == "ERR"]
            self.assertEqual(len(ok), 1, f"expected exactly 1 winner, got {outcomes}")
            self.assertEqual(len(err), 1, f"expected exactly 1 loser, got {outcomes}")
            self.assertEqual(ok[0], ("OK", "STAGE0_PROBING", 2))
            self.assertEqual(err[0][1], "ERR-CAS-MISMATCH")

            layout = layout_for(ws)
            pipeline_doc = json.loads(layout.path("pipeline_state").read_text(encoding="utf-8"))
            self.assertEqual(pipeline_doc["state"], "STAGE0_PROBING")
            self.assertEqual(pipeline_doc["state_revision"], 2)
            self.assertEqual(len(pipeline_doc["transition_log"]), 1)

            fsm_doc = json.loads(layout.path("run_fsm_state").read_text(encoding="utf-8"))
            self.assertEqual(fsm_doc["current_state"], "STAGE0_PROBING")
            self.assertEqual(fsm_doc["state_version"], 2)

            events = [
                json.loads(line)
                for line in layout.path("events").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            transitions = [e for e in events if e.get("event") == "state_transition"]
            self.assertEqual(len(transitions), 1)
            self.assertEqual(transitions[0]["revision"], 2)

            # Case 2: persisted workspace race (STAGE0_PROBING v2 -> STAGE1_HARVESTING v3)
            barrier2 = ctx.Barrier(2)
            queue2 = ctx.Queue()
            procs2 = [
                ctx.Process(
                    target=_race_worker,
                    args=(str(CONTRACTS), str(ws), "STAGE1_HARVESTING", f"worker2-{i}", barrier2, queue2),
                )
                for i in range(2)
            ]
            for p in procs2:
                p.start()
            for p in procs2:
                p.join(timeout=20)
                self.assertFalse(p.is_alive(), "race worker2 timed out")
                self.assertEqual(p.exitcode, 0)

            outcomes2 = [queue2.get(timeout=5) for _ in range(2)]
            ok2 = [o for o in outcomes2 if o[0] == "OK"]
            err2 = [o for o in outcomes2 if o[0] == "ERR"]
            self.assertEqual(len(ok2), 1, f"expected exactly 1 winner, got {outcomes2}")
            self.assertEqual(len(err2), 1, f"expected exactly 1 loser, got {outcomes2}")
            self.assertEqual(ok2[0], ("OK", "STAGE1_HARVESTING", 3))
            self.assertEqual(err2[0][1], "ERR-CAS-MISMATCH")

            pipeline_doc2 = json.loads(layout.path("pipeline_state").read_text(encoding="utf-8"))
            self.assertEqual(pipeline_doc2["state"], "STAGE1_HARVESTING")
            self.assertEqual(pipeline_doc2["state_revision"], 3)
            self.assertEqual(len(pipeline_doc2["transition_log"]), 2)

    def test_every_caller_passes_expected_version_and_no_default(self) -> None:
        sig = inspect.signature(RunFSM.transition_to)
        self.assertIn("expected_version", sig.parameters)
        self.assertIs(
            sig.parameters["expected_version"].default,
            inspect.Parameter.empty,
            "RunFSM.transition_to expected_version must have no default",
        )

        scan_files: list[Path] = []
        scan_files.extend(
            p
            for p in (ROOT / "architect_framework").rglob("*.py")
            if "__pycache__" not in p.parts
        )
        scan_files.extend(
            p
            for p in (ROOT / "tests").rglob("*.py")
            if "__pycache__" not in p.parts and "_frozen_console" not in p.parts
        )

        total_calls = 0
        missing: list[str] = []
        for path in sorted(scan_files):
            tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                is_transition_call = (
                    (isinstance(fn, ast.Attribute) and fn.attr == "transition_to")
                    or (isinstance(fn, ast.Name) and fn.id == "transition_to")
                )
                if not is_transition_call:
                    continue
                total_calls += 1
                kw_names = {kw.arg for kw in node.keywords if kw.arg is not None}
                if "expected_version" not in kw_names:
                    rel = path.relative_to(ROOT).as_posix()
                    missing.append(f"{rel}:{node.lineno}")

        self.assertGreaterEqual(total_calls, 10)
        self.assertEqual(missing, [], f"transition_to calls missing expected_version: {missing}")

    def test_expected_version_required_and_stale_changes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            fsm = RunFSM(CONTRACTS, ws)
            layout = layout_for(ws)

            fn = fsm.transition_to
            with self.assertRaises(TypeError):
                fn("STAGE0_PROBING", "missing")  # type: ignore[call-arg]

            for bad_ver in (None, True, "1"):
                with self.assertRaises(PipelineError) as ctx:
                    fsm.transition_to("STAGE0_PROBING", "bad", expected_version=bad_ver)  # type: ignore[arg-type]
                self.assertEqual(ctx.exception.code, "ERR-CAS-MISMATCH")

            with self.assertRaises(PipelineError) as ctx_fresh:
                fsm.transition_to("STAGE0_PROBING", "wrong-initial", expected_version=2)
            self.assertEqual(ctx_fresh.exception.code, "ERR-CAS-MISMATCH")
            self.assertFalse(layout.path("pipeline_state").exists())
            self.assertFalse(layout.path("run_fsm_state").exists())
            self.assertFalse(layout.path("events").exists())

            fsm.transition_to("STAGE0_PROBING", "step1", expected_version=fsm.state_version)
            before_pipeline = layout.path("pipeline_state").read_bytes()
            before_fsm = layout.path("run_fsm_state").read_bytes()
            before_events = layout.path("events").read_bytes()

            fsm_stale = RunFSM(CONTRACTS, ws)
            with self.assertRaises(PipelineError) as ctx_stale:
                fsm_stale.transition_to("STAGE1_HARVESTING", "stale", expected_version=1)
            self.assertEqual(ctx_stale.exception.code, "ERR-CAS-MISMATCH")

            self.assertEqual(layout.path("pipeline_state").read_bytes(), before_pipeline)
            self.assertEqual(layout.path("run_fsm_state").read_bytes(), before_fsm)
            self.assertEqual(layout.path("events").read_bytes(), before_events)
