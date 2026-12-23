"""GJ-4 across real processes: start, kill, resume, approve, finalize and verify, each in its own process (task M12-08).

The server is the shipped ``architect-cli mcp`` entry point in a subprocess with a key store outside the project. The person's
approval is the ``approve`` option of the plan approval request, answered in a later process than the one that raised it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

import pytest

from architect_framework.application.document_language import write_document_language
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel import atomic_commit
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_identity import RunJournal
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills import catalog_deriver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.cli.main import build_server
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS, IDLE, make_project

ROOT = Path(__file__).resolve().parents[2]


class _SimulatedKill(BaseException):
    """Unrecoverable mid-process kill signal for persist-point testing (bypasses `except Exception`)."""


def _page_digests(project: Path) -> dict[str, str]:
    arch = project / "architecture"
    if not arch.is_dir():
        return {}
    return {
        p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(arch.rglob("*.md"))
        if p.is_file() and p.relative_to(project).as_posix() != "architecture/RUN-REPORT.md"
    }


def _read_events(project: Path) -> list[dict[str, Any]]:
    path = project / ".aaf" / "events.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _event_signature(events: list[dict[str, Any]]) -> Counter[tuple[Any, ...]]:
    return Counter(
        (e.get("event"), e.get("stage"), e.get("outcome"), e.get("from"), e.get("to"), e.get("path"))
        for e in events
    )


def _copy_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        shutil.copytree(src, dst)


@contextmanager
def _with_env(key_store: Path) -> Iterator[None]:
    prev = os.environ.get("AAF_KEY_STORE")
    os.environ["AAF_KEY_STORE"] = str(key_store)
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("AAF_KEY_STORE", None)
        else:
            os.environ["AAF_KEY_STORE"] = prev


@contextmanager
def _intercept_persists(kill_after: int | None = None) -> Iterator[list[str]]:
    """Intercept every persist write across all loaded product modules and optionally crash after step `kill_after`."""
    recorded: list[str] = []
    targets = [
        (atomic_commit, "atomic_write", lambda args, _kw: f"atomic_write:{Path(args[0]).name}"),
        (atomic_commit, "append_journal", lambda args, _kw: f"journal:{args[1].get('event')}"),
        (RunJournal, "append", lambda args, _kw: f"event:{args[1]}"),
        (InteractionService, "_append", lambda args, _kw: f"interaction:{Path(args[0]).name}"),
        (StageExecutionService, "_append_jsonl", lambda args, _kw: f"jsonl:{Path(args[0]).name}"),
    ]
    originals: list[tuple[Any, str, Any]] = []
    module_bindings: list[tuple[Any, str, Any]] = []

    def _make_wrapper(orig_fn: Any, label_fn: Any) -> Any:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            res = orig_fn(*args, **kwargs)
            recorded.append(label_fn(args, kwargs))
            if kill_after is not None and len(recorded) == kill_after:
                raise _SimulatedKill(f"killed after persist #{kill_after}: {recorded[-1]}")
            return res

        return wrapped

    for owner, attr, label_fn in targets:
        raw_desc = owner.__dict__.get(attr) if isinstance(owner, type) else None
        orig_fn = getattr(owner, attr)
        originals.append((owner, attr, raw_desc if isinstance(raw_desc, staticmethod) else orig_fn))
        wrapper = _make_wrapper(orig_fn, label_fn)
        setattr(owner, attr, staticmethod(wrapper) if isinstance(raw_desc, staticmethod) else wrapper)
        if isinstance(owner, type(atomic_commit)):
            for mod in list(sys.modules.values()):
                if mod is not None and getattr(mod, "__name__", "").startswith("architect_framework."):
                    if getattr(mod, attr, None) is orig_fn:
                        module_bindings.append((mod, attr, orig_fn))
                        setattr(mod, attr, wrapper)
    try:
        yield recorded
    finally:
        for mod, attr, orig_fn in module_bindings:
            setattr(mod, attr, orig_fn)
        for owner, attr, orig_fn in originals:
            setattr(owner, attr, orig_fn)


class ProcessServer:
    """``handle_message`` over the stdio of a real ``architect-cli mcp`` process."""

    def __init__(self, project: Path, key_store: Path) -> None:
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT), "AAF_KEY_STORE": str(key_store)}
        self.process = subprocess.Popen(  # noqa: S603 - a fixed command of this repository
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(project), "mcp", "--harness", "dsh"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=env,
        )

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise DriverError("the server process died")
        return json.loads(line)  # type: ignore[no-any-return]

    def kill(self) -> None:
        self.process.kill()  # no stop, no close: the disk is all that is left
        self.process.wait(timeout=30)


@contextmanager
def _share_bundled_skill_metadata() -> Iterator[None]:
    """Share immutable read-only bundled skill derivation/inspection across the persist loop so it completes well within timeout."""
    orig_derive = catalog_deriver.derive
    orig_inspect = FrameCatalog.inspect_frames
    orig_repo_init = ContractRepository.__init__
    d_cache: dict[tuple[Any, ...], dict[str, Any]] = {}
    i_cache: dict[tuple[Any, ...], dict[str, Any]] = {}
    repo_cache: dict[Path, tuple[threading.Lock, dict[str, Any], list[Any], dict[str, Any], dict[str, Any]]] = {}

    def _cached_repo_init(self: ContractRepository, root: Path | str) -> None:
        resolved = Path(root).resolve()
        if resolved not in repo_cache:
            orig_repo_init(self, resolved)
            repo_cache[resolved] = (threading.Lock(), dict(self._entries), list(self._families), self._cache, self._validators)
        lock, entries, families, cache, validators = repo_cache[resolved]
        self.root = resolved
        self._lock = lock
        self._entries = entries
        self._families = families
        self._cache = cache
        self._validators = validators

    def _cached_derive(roots: Any, plugin_root: Any, tree_path: Any = None, page_classes_path: Any = None) -> dict[str, Any]:
        key = (
            tuple((r.origin, str(Path(r.path).resolve())) for r in roots),
            str(Path(plugin_root).resolve()),
            str(tree_path or ""),
            str(page_classes_path or ""),
        )
        if key not in d_cache:
            d_cache[key] = orig_derive(roots, plugin_root, tree_path=tree_path, page_classes_path=page_classes_path)
        return d_cache[key]

    def _cached_inspect(self: FrameCatalog) -> dict[str, Any]:
        key = (
            str(Path(self.plugin_root).resolve()),
            str(getattr(self, "domain_root", "")),
            str(getattr(self, "task_root", "")),
        )
        if key not in i_cache:
            i_cache[key] = orig_inspect(self)
        return copy.deepcopy(i_cache[key])

    with (
        mock.patch.object(catalog_deriver, "derive", side_effect=_cached_derive),
        mock.patch.object(FrameCatalog, "inspect_frames", _cached_inspect),
        mock.patch.object(ContractRepository, "__init__", _cached_repo_init),
    ):
        yield


def _select_persist_points(tool: str, persists: list[str], covered_cats: set[str]) -> list[tuple[int, str]]:
    """Select every journaled/state/interaction/receipt/lineage persist point across the lifecycle without 37x loop clones."""
    always_names = {
        "run.lock",
        "stage-execution.json",
        "completion-receipt.json",
        "COMPLETION-STATUS.md",
        "critic-lineage.json",
        "page-lineage.json",
    }
    job_targets = {"decide_DP-01.json", "audit_harvest.json", "wave_batch_1.json", "review_critic.json"}
    selected: list[int] = []
    seen_cats: set[str] = set()
    leases_idxs: list[int] = []
    index_idxs: list[int] = []
    for idx, lbl in enumerate(persists, start=1):
        name = lbl.split(":", 1)[1]
        if lbl.startswith(("journal:", "interaction:")) or lbl == "event:state_transition":
            selected.append(idx)
        elif lbl in {"event:stage_started", "event:stage_ended"}:
            cat = f"{tool}:{lbl}"
            if tool in {"architect_run_start", "architect_run_finalize"} or cat not in covered_cats or "journal:PREPARED" in persists:
                covered_cats.add(cat)
                selected.append(idx)
        elif re.fullmatch(r"atomic_write:[0-9a-f]{16}\.json", lbl):
            selected.append(idx)
        elif name in always_names or (
            tool in {"architect_run_start", "architect_ask_user", "architect_run_finalize"}
            and name in {"pipeline-state.json", "run_fsm_state.json"}
        ):
            if f"file:{name}" not in seen_cats or tool == "architect_run_finalize":
                seen_cats.add(f"file:{name}")
                selected.append(idx)
        elif name == "pipeline-state.json":
            if "file:pipeline-state.json" not in seen_cats:
                seen_cats.add("file:pipeline-state.json")
                selected.append(idx)
        elif name == "index.json":
            index_idxs.append(idx)
        elif name == "leases.json":
            leases_idxs.append(idx)
        elif name in job_targets and f"job:{name}" not in seen_cats:
            seen_cats.add(f"job:{name}")
            selected.append(idx)
        elif lbl == "event:revision" and "event:revision" not in seen_cats:
            seen_cats.add("event:revision")
            selected.append(idx)
        elif name.endswith(".md") and name != "COMPLETION-STATUS.md" and "first_md" not in seen_cats:
            seen_cats.add("first_md")
            selected.append(idx)
        elif name.startswith("rev-") and "first_rev" not in seen_cats:
            seen_cats.add("first_rev")
            selected.append(idx)
        elif name == "batch_0.json" and "first_batch" not in seen_cats:
            seen_cats.add("first_batch")
            selected.append(idx)
    if index_idxs and tool in {"architect_run_start", "architect_ask_user", "architect_run_finalize"}:
        if tool == "architect_run_finalize":
            selected.extend(index_idxs)
        else:
            selected.append(index_idxs[-1])
    if leases_idxs and tool in {"architect_run_start", "architect_job_complete", "architect_ask_user"}:
        selected.append(leases_idxs[-1])
    return [(i, persists[i - 1]) for i in sorted(set(selected))]


class ProductDriver(HostDriver):
    """A host driver whose server is a real `architect-cli mcp` process."""

    def __init__(self, project: Path, key_dir: Path, **options: Any) -> None:
        self.server_process = ProcessServer(project, key_dir)
        super().__init__(project, server=self.server_process, **options)


# Checkpoint replay exceeded 240s on Windows. Allow headroom while retaining a hang limit.
@pytest.mark.timeout(1200)
class ProcessRestartTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = make_project(self._tmp.name)
        self.keys = Path(self._tmp.name) / "key-store"
        self.drivers: list[ProductDriver] = []
        self.addCleanup(lambda: [d.server_process.process.kill() for d in self.drivers])

    def process(self, **options: Any) -> ProductDriver:
        driver = ProductDriver(self.project, self.keys, **options)
        self.drivers.append(driver)
        return driver

    def test_start_kill_resume_approve_finalize_and_verify_in_five_processes(self) -> None:
        # 1. start, and run until the plan waits for the person; then the process dies
        first = self.process(workers=WORKERS, answers={"contexts": "orders"})
        steps = first.drive(goal="document this project", max_steps=14, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        first.server_process.kill()

        # 2. a new process resumes at the same state with no approval on disk; the person approves here
        second = self.process(workers=IDLE, answers=ANSWERS)
        again = second.call("architect_run_step")
        self.assertEqual(again["action"]["action"], "ASK_USER")
        request = again["action"]["question"]
        deferred = second.call("architect_ask_user", request_id=request["request_id"], option_id="defer")
        self.assertEqual((deferred["status"], deferred["state"]), ("DEFERRED", "STAGE2_AWAITING_TREE_APPROVAL"))
        approved = second.answer(request)  # a deferral leaves the request open, so the person can still answer it
        self.assertTrue(approved["approval_verified"])
        self.assertFalse(list(self.project.rglob("ed25519.key")), "no private key in the project")

        # 3. into Stage 3, then the process is killed while a wave job is leased
        try:
            for _ in range(8):
                action = second.call("architect_run_step")["action"]
                if action["action"] == "DISPATCH" and action.get("lease"):
                    break
        finally:
            second.server_process.kill()
        self.assertEqual(action["action"], "DISPATCH")
        dead_lease = action["lease"]

        # 4. a third process resumes: the dead worker's lease is stale, the work is done by a new lease
        third = self.process(workers=WORKERS, answers=ANSWERS)
        resumed = third.call("architect_run_step")["action"]
        self.assertEqual(resumed["action"], "DISPATCH")
        self.assertNotEqual(resumed["lease"]["signature"], dead_lease["signature"])
        for _ in range(8):
            response = third.call("architect_run_step")
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            third.respond(response["action"])
        else:
            self.fail("the resumed run did not reach Stage 4")
        finalized = finalize_after_critic(third)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        third.server_process.kill()

        # 5. a fourth process verifies the finished run from disk alone
        fourth = self.process()
        observed = fourth.call("architect_runs_observe")
        self.assertEqual(observed["current_state"], "FINALIZED_DONE")
        receipt = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FINALIZED_DONE")
        verify = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "architect_framework.interfaces.cli.main",
                "--workspace",
                str(self.project),
                "verify",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT), "AAF_KEY_STORE": str(self.keys)},
        )
        self.assertEqual(verify.returncode, 0, verify.stderr)
        verdict = json.loads(verify.stdout)
        self.assertEqual(
            verdict["gate"]["status"], "PASS", "a fresh process verifies the run from disk and the key store"
        )
        self.assertEqual(verdict["receipt"]["status"], "VERIFIED")

    _persist_cache: dict[str, Any] | None = None

    @classmethod
    def _ensure_persist_baseline(cls) -> dict[str, Any]:
        if cls._persist_cache is not None:
            return cls._persist_cache
        started_at = time.time()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        proj = make_project(tmp.name)
        write_document_language("en", proj)
        keys = Path(tmp.name) / "key-store"
        snap_root = Path(tmp.name) / "snapshots"
        snap_root.mkdir(parents=True, exist_ok=True)
        recorded_calls: list[tuple[str, dict[str, Any], list[str], Path, Path]] = []
        with _with_env(keys), _share_bundled_skill_metadata():
            KeyProvider.reset()
            atomic_commit._IDEMPOTENCY_REGISTRY.clear()
            server = build_server("mcp", proj, harness="dsh")
            driver = HostDriver(proj, server=server, workers=WORKERS, answers=ANSWERS)
            orig_call = driver.call

            def recording_call(tool: str, **arguments: Any) -> dict[str, Any]:
                idx = len(recorded_calls)
                proj_snap = snap_root / f"call_{idx:02d}_proj"
                keys_snap = snap_root / f"call_{idx:02d}_keys"
                _copy_tree(proj, proj_snap)
                _copy_tree(keys, keys_snap)
                with _intercept_persists(kill_after=None) as persists:
                    res = orig_call(tool, **arguments)
                recorded_calls.append((tool, dict(arguments), list(persists), proj_snap, keys_snap))
                return res

            driver.call = recording_call  # type: ignore[method-assign]
            driver.drive(goal="document this project", max_steps=30, stop_states=("FINALIZED_DONE",))
            KeyProvider.reset()
            atomic_commit._IDEMPOTENCY_REGISTRY.clear()
            baseline_pages = _page_digests(proj)
            baseline_events = _read_events(proj)
        assert baseline_pages and baseline_events
        covered_cats: set[str] = set()
        selected_calls: list[tuple[int, str, dict[str, Any], list[tuple[int, str]], Path, Path]] = []
        for call_idx, (tool, arguments, persists, proj_snap, keys_snap) in enumerate(recorded_calls):
            if tool == "architect_runs_observe" or not persists:
                continue
            pts = _select_persist_points(tool, persists, covered_cats)
            selected_calls.append((call_idx, tool, arguments, pts, proj_snap, keys_snap))
        cls._persist_cache = {
            "_tmp": tmp,
            "started_at": started_at,
            "created_at": time.time(),
            "proj_path": proj,
            "keys_path": keys,
            "selected_calls": selected_calls,
            "calls_by_idx": {c[0]: c for c in selected_calls},
            "baseline_pages": baseline_pages,
            "baseline_events": baseline_events,
            "baseline_sig": _event_signature(baseline_events),
        }
        return cls._persist_cache

    def _assert_persist_slice(self, start_call: int, end_call: int | None) -> tuple[set[str], int]:
        """AC1 & AC2: kill at every selected persist point in `[start_call, end_call)` and assert full baseline parity."""
        exercised_points = 0
        covered_tools: set[str] = set()
        with _share_bundled_skill_metadata():
            data = self._ensure_persist_baseline()
            if time.time() - float(data.get("started_at") or 0.0) > 240.0:
                type(self)._persist_cache = None
                data = self._ensure_persist_baseline()
            slice_entries = [
                (call_idx, tool, list(points))
                for call_idx, tool, _args, points, _ps, _ks in data["selected_calls"]
                if call_idx >= start_call and (end_call is None or call_idx < end_call)
            ]
            for call_idx, tool, points in slice_entries:
                covered_tools.add(tool)
                for kill_idx, label in points:
                    _, _, arguments, _, proj_snap, keys_snap = data["calls_by_idx"][call_idx]
                    proj: Path = data["proj_path"]
                    keys: Path = data["keys_path"]
                    baseline_pages = data["baseline_pages"]
                    baseline_events = data["baseline_events"]
                    baseline_sig = data["baseline_sig"]
                    exercised_points += 1
                    with _with_env(keys):
                        _copy_tree(proj_snap, proj)
                        _copy_tree(keys_snap, keys)
                        KeyProvider.reset()
                        atomic_commit._IDEMPOTENCY_REGISTRY.clear()
                        dead_server = build_server("mcp", proj, harness="dsh")
                        dead_driver = HostDriver(proj, server=dead_server, workers=WORKERS, answers=ANSWERS)
                        with _intercept_persists(kill_after=kill_idx):
                            with self.assertRaises(_SimulatedKill):
                                dead_driver.call(tool, **arguments)
                        del dead_driver, dead_server
                        KeyProvider.reset()
                        atomic_commit._IDEMPOTENCY_REGISTRY.clear()

                        resumed_server = build_server("mcp", proj, harness="dsh")
                        resumed_driver = HostDriver(proj, server=resumed_server, workers=WORKERS, answers=ANSWERS)
                        observed = resumed_driver.call("architect_runs_observe")
                        state_now = observed["current_state"]
                        if state_now == "UNINITIALIZED":
                            resumed_driver.drive(goal="document this project", max_steps=30, stop_states=("FINALIZED_DONE",))
                        elif state_now == "FINALIZED_DONE":
                            resumed_driver.call("architect_run_finalize")
                        else:
                            resumed_driver.drive_on(max_steps=30, stop_states=("FINALIZED_DONE",))
                        final_obs = resumed_driver.call("architect_runs_observe")
                        self.assertEqual(
                            final_obs["current_state"],
                            "FINALIZED_DONE",
                            f"failed to reach FINALIZED_DONE after kill at call #{call_idx} ({tool}) persist #{kill_idx} ({label})",
                        )
                        verdict = Stage4VerificationService(proj).verify_completion_receipt()
                        self.assertEqual(
                            verdict["status"],
                            "VERIFIED",
                            f"receipt unverified after kill at call #{call_idx} ({tool}) persist #{kill_idx} ({label}): {verdict}",
                        )
                        self.assertEqual(
                            _page_digests(proj),
                            baseline_pages,
                            f"pages mismatch after kill at call #{call_idx} ({tool}) persist #{kill_idx} ({label})",
                        )
                        resumed_events = _read_events(proj)
                        self.assertEqual(
                            len(resumed_events),
                            len(baseline_events),
                            f"event count mismatch after kill at call #{call_idx} ({tool}) persist #{kill_idx} ({label}): "
                            f"{_event_signature(resumed_events) - baseline_sig} vs extra {baseline_sig - _event_signature(resumed_events)}",
                        )
                        self.assertEqual(
                            _event_signature(resumed_events),
                            baseline_sig,
                            f"event signature mismatch after kill at call #{call_idx} ({tool}) persist #{kill_idx} ({label})",
                        )
                        index_doc = json.loads((proj / ".aaf" / "runs" / "index.json").read_text(encoding="utf-8"))
                        self.assertEqual(len(index_doc["runs"]), 1)
                        self.assertEqual(index_doc["runs"][0]["state"], "FINALIZED_DONE")
                        self.assertTrue(index_doc["runs"][0]["receipt_id"])
                        del resumed_driver, resumed_server
                        KeyProvider.reset()
                        atomic_commit._IDEMPOTENCY_REGISTRY.clear()
        return covered_tools, exercised_points

    def test_kill_at_persist_points_start(self) -> None:
        tools, pts = self._assert_persist_slice(0, 1)
        self.assertEqual(tools, {"architect_run_start"})
        self.assertGreaterEqual(pts, 8)

    def test_kill_at_persist_points_stage0_job(self) -> None:
        tools, pts = self._assert_persist_slice(1, 2)
        self.assertEqual(tools, {"architect_job_complete"})
        self.assertGreaterEqual(pts, 5)

    def test_kill_at_persist_points_clarification(self) -> None:
        tools, pts = self._assert_persist_slice(2, 3)
        self.assertEqual(tools, {"architect_run_step"})
        self.assertGreaterEqual(pts, 5)

    def test_kill_at_persist_points_clarification_answer(self) -> None:
        tools, pts = self._assert_persist_slice(3, 4)
        self.assertEqual(tools, {"architect_ask_user"})
        self.assertGreaterEqual(pts, 4)

    def test_kill_at_persist_points_stage1(self) -> None:
        tools, pts = self._assert_persist_slice(4, 6)
        self.assertEqual(tools, {"architect_run_step", "architect_job_complete"})
        self.assertGreaterEqual(pts, 6)

    def test_kill_at_persist_points_stage2_and_approval(self) -> None:
        tools, pts = self._assert_persist_slice(6, 8)
        self.assertEqual(tools, {"architect_run_step"})
        self.assertGreaterEqual(pts, 6)

    def test_kill_at_persist_points_stage2_approval_answer(self) -> None:
        tools, pts = self._assert_persist_slice(8, 9)
        self.assertEqual(tools, {"architect_ask_user"})
        self.assertGreaterEqual(pts, 6)

    def test_kill_at_persist_points_stage3_wave(self) -> None:
        tools, pts = self._assert_persist_slice(9, 11)
        self.assertEqual(tools, {"architect_run_step", "architect_job_complete"})
        self.assertGreaterEqual(pts, 10)

    def test_kill_at_persist_points_stage3_wave_step(self) -> None:
        tools, pts = self._assert_persist_slice(11, 12)
        self.assertEqual(tools, {"architect_run_step"})
        self.assertGreaterEqual(pts, 3)

    def test_kill_at_persist_points_stage4_critic_and_finalize(self) -> None:
        tools, pts = self._assert_persist_slice(12, 15)
        self.assertEqual(tools, {"architect_run_step", "architect_job_complete"})
        self.assertGreaterEqual(pts, 9)

    def test_kill_at_persist_points_finalize(self) -> None:
        tools, pts = self._assert_persist_slice(15, None)
        self.assertEqual(tools, {"architect_run_finalize"})
        self.assertGreaterEqual(pts, 8)

    def test_subprocess_kill_across_start_step_job_complete_and_finalize_matches_baseline(self) -> None:
        """Real subprocess kills across start/step/job_complete/finalize resume cleanly with equal page and event counts."""
        base_proj = make_project(self._tmp.name + "_base")
        base_keys = Path(self._tmp.name) / "base-keys"
        with _with_env(base_keys):
            KeyProvider.reset()
            base_drv = HostDriver(base_proj, server=build_server("mcp", base_proj, harness="dsh"), workers=WORKERS, answers=ANSWERS)
            base_drv.drive(goal="document this project", max_steps=30, stop_states=("FINALIZED_DONE",))
            KeyProvider.reset()
        baseline_pages = _page_digests(base_proj)
        baseline_events = _read_events(base_proj)

        # 1. Start in subprocess 1, kill right after start (at STAGE0_PROBING).
        p1 = self.process(workers=WORKERS, answers=ANSWERS)
        s0 = p1.call("architect_run_start", goal="document this project", profile="standard")
        self.assertEqual(s0["state"], "STAGE0_PROBING")
        p1.server_process.kill()

        # 2. Subprocess 2 resumes through Stage 2, gets Stage 3 dispatch, then gets killed before job_complete.
        p2 = self.process(workers=WORKERS, answers=ANSWERS)
        p2.drive_on(max_steps=15, stop_states=("STAGE3_WAVE_AUTHORING",))
        step_s3 = p2.call("architect_run_step")
        self.assertEqual(step_s3["action"]["action"], "DISPATCH")
        p2.server_process.kill()

        # 3. Subprocess 3 resumes, re-leases Stage 3 job, executes worker + job_complete, then gets killed right after job_complete.
        p3 = self.process(workers=WORKERS, answers=ANSWERS)
        resumed_s3 = p3.call("architect_run_step")
        self.assertEqual(resumed_s3["action"]["action"], "DISPATCH")
        p3.respond(resumed_s3["action"])
        p3.server_process.kill()

        # 4. Subprocess 4 resumes after job_complete, reaches Stage 4, finishes critic + finalize, and gets killed right after finalize.
        p4 = self.process(workers=WORKERS, answers=ANSWERS)
        p4.drive_on(max_steps=15, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        finalized = finalize_after_critic(p4)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        p4.server_process.kill()

        # 5. Subprocess 5 verifies offline from disk and compares page & event counts with baseline.
        verify = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(self.project), "verify"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT), "AAF_KEY_STORE": str(self.keys)},
        )
        self.assertEqual(verify.returncode, 0, verify.stderr)
        self.assertEqual(json.loads(verify.stdout)["receipt"]["status"], "VERIFIED")
        self.assertEqual(_page_digests(self.project), baseline_pages)
        resumed_events = _read_events(self.project)
        self.assertEqual(len(resumed_events), len(baseline_events))
        self.assertEqual(_event_signature(resumed_events), _event_signature(baseline_events))


if __name__ == "__main__":
    unittest.main()
