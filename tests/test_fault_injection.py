"""P09-12: Fault injection across every runtime store (SPEC_12 S12.1 #9, SPEC_08 S08.7)."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

from architect_framework.application import ports as app_ports
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel import atomic_commit
from architect_framework.application.kernel.atomic_commit import (
    append_journal,
    atomic_write,
    commit_files_idempotent,
    load_receipt,
    recover_journal,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.kernel.lease_store import LeaseStore
from architect_framework.application.kernel.state_repair import read_state_json, repair_runtime_state
from architect_framework.application.kernel.state_seal import StateSealManager, is_pid_alive
from architect_framework.application.run_identity import RunIndex, RunJournal
from architect_framework.application.stages.stage1_audit import Stage1Audit
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import AafError, PipelineError, SecurityError, StateCorruptError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.cli.main import build_server, main

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
TRUNCATED = b'{"broken": '


class _SimulatedCrash(BaseException):
    """Unrecoverable simulated process kill for crash-consistency injection."""


@contextmanager
def _inject_write_fault(target: Path, exc_factory: Any) -> Iterator[None]:
    """Fail the final replace or stream open targeting ``target`` without breaking unrelated reads."""
    resolved = target.resolve()
    orig_replace = os.replace
    orig_open = Path.open

    def guarded_replace(src: Any, dst: Any) -> None:
        dst_str = str(dst).removeprefix("\\\\?\\")
        if Path(dst_str).resolve() == resolved:
            raise exc_factory()
        orig_replace(src, dst)

    def guarded_open(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        self_str = str(self).removeprefix("\\\\?\\")
        if any(ch in mode for ch in ("w", "a", "x", "+")) and Path(self_str).resolve() == resolved:
            raise exc_factory()
        return orig_open(self, mode, *args, **kwargs)

    with mock.patch("os.replace", side_effect=guarded_replace), mock.patch.object(Path, "open", guarded_open):
        yield


@contextmanager
def _inject_read_fault(target: Path, exc_factory: Any) -> Iterator[None]:
    """Fail reads on ``target`` with ``exc_factory()`` while keeping contract/layout reads intact."""
    resolved = target.resolve()
    orig_read_text = Path.read_text

    def guarded_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        self_str = str(self).removeprefix("\\\\?\\")
        if Path(self_str).resolve() == resolved:
            raise exc_factory()
        return orig_read_text(self, *args, **kwargs)

    with mock.patch.object(Path, "read_text", guarded_read_text):
        yield


def _enospc() -> OSError:
    return OSError(errno.ENOSPC, "No space left on device")


def _eacces() -> PermissionError:
    return PermissionError(errno.EACCES, "Permission denied")


class TestFaultInjection(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name) / "ws"
        self.ws.mkdir(parents=True, exist_ok=True)
        self.layout = layout_for(self.ws)
        app_ports.bind_ports(contract_repo=ContractRepository(ROOT))
        KeyProvider.reset()

    def _run_cli(self, *argv: str) -> tuple[int, dict[str, Any]]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--workspace", str(self.ws), *argv])
        return code, json.loads(out.getvalue())

    def test_disk_full_write_faults_raise_typed_error_with_no_partial_or_leaked_tmp(self) -> None:
        # Seed existing state so we also verify intact bytes are preserved on ENOSPC.
        fsm = RunFSM(CONTRACTS, self.ws)
        run_id = fsm.ensure_run_id()
        fsm.transition_to("STAGE0_PROBING", "seed", expected_version=fsm.state_version)
        before_pipeline = self.layout.path("pipeline_state").read_bytes()

        page = self.ws / "architecture" / "overview.md"
        atomic_write(page, "# Original\nintact\n")
        before_page = page.read_bytes()

        stores: list[tuple[str, Path, Any]] = [
            ("page", page, lambda: atomic_write(page, "# Half-written")),
            ("pipeline_state", self.layout.path("pipeline_state"), lambda: fsm.transition_to("STAGE1_HARVESTING", "enospc", expected_version=fsm.state_version)),
            ("lease_store", self.layout.path("lease_store"), lambda: LeaseStore(self.ws).record_issue(LeaseManager(KeyProvider.get_run_key()).mint_lease(run_id, "job-1", "worker", "h", ["architecture/**"]))),
            ("run_index", self.layout.path("run_index"), lambda: RunIndex.for_layout(self.layout).upsert(run_id, "STAGE1_HARVESTING")),
            ("events", self.layout.path("events"), lambda: RunJournal.for_layout(self.layout).append("stage_started", run_id, stage="stage1")),
            ("run_lock", self.layout.path("run_lock"), lambda: StateSealManager(self.ws).acquire_run_lock(run_id)),
            ("interaction_requests", self.layout.path("interaction_requests"), lambda: InteractionService(self.ws).raise_request(run_id=run_id, workspace_id="ws-1", state_version=2, subject_digest="d", type="CLARIFICATION", question_id="q1", prompt_intent="Why?", subject_kind="question", options=[])),
        ]

        for label, target, op in stores:
            with self.subTest(store=label):
                with _inject_write_fault(target, _enospc):
                    with self.assertRaises(PipelineError) as caught:
                        op()
                    self.assertEqual(caught.exception.code, "ERR-RUN-BLOCKED")
                leftover_tmps = list(target.parent.glob(f".tmp_{target.name}_*")) if target.parent.is_dir() else []
                self.assertEqual(leftover_tmps, [], f"leaked temp files for {label}: {leftover_tmps}")

        self.assertEqual(page.read_bytes(), before_page)
        self.assertEqual(self.layout.path("pipeline_state").read_bytes(), before_pipeline)

    def test_disk_full_mid_multifile_commit_leaves_no_partial_page_after_recovery(self) -> None:
        page_b = self.ws / "architecture" / "b.md"
        with _inject_write_fault(page_b, _enospc):
            with self.assertRaises(PipelineError) as caught:
                commit_files_idempotent(
                    self.ws,
                    {"architecture/a.md": "complete-a", "architecture/b.md": "never-written"},
                    idempotency_key="enospc-multi-1",
                    payload_digest="pd-enospc",
                )
            self.assertEqual(caught.exception.code, "ERR-RUN-BLOCKED")

        self.assertFalse(page_b.exists())
        summary = recover_journal(self.ws)
        self.assertIn("enospc-multi-1", summary["rolled_back"])
        self.assertIsNone(load_receipt(self.ws, "enospc-multi-1"))
        self.assertFalse(page_b.exists())

    def test_permission_denied_read_and_write_faults_raise_typed_errors_per_store(self) -> None:
        fsm = RunFSM(CONTRACTS, self.ws)
        run_id = fsm.ensure_run_id()
        fsm.transition_to("STAGE0_PROBING", "seed", expected_version=fsm.state_version)
        LeaseStore(self.ws).record_issue(LeaseManager(KeyProvider.get_run_key()).mint_lease(run_id, "j-perm", "worker", "h", ["architecture/**"]))
        StateSealManager(self.ws).acquire_run_lock(run_id)
        InteractionService(self.ws).raise_request(
            run_id=run_id,
            workspace_id="ws-1",
            state_version=2,
            subject_digest="d",
            type="CLARIFICATION",
            question_id="q1",
            prompt_intent="Why?",
            subject_kind="question",
            options=[],
        )
        rev = RevisionStore(self.layout, run_id).record("architecture/p.md", "body", "worker", "init")
        audit_report = self.layout.path("harvest_audit_report")
        atomic_write(audit_report, json.dumps({"job_id": "audit:harvest"}))
        stage_exec = self.layout.path("stage_execution")
        atomic_write(stage_exec, json.dumps({"stage": "stage0"}))

        write_targets: list[tuple[str, Path, Any]] = [
            ("page", self.ws / "architecture" / "perm.md", lambda: atomic_write(self.ws / "architecture" / "perm.md", "denied")),
            ("pipeline_state", self.layout.path("pipeline_state"), lambda: fsm.transition_to("STAGE1_HARVESTING", "perm", expected_version=fsm.state_version)),
            ("lease_store", self.layout.path("lease_store"), lambda: LeaseStore(self.ws).revoke("j-perm")),
            ("run_index", self.layout.path("run_index"), lambda: RunIndex.for_layout(self.layout).upsert(run_id, "STAGE1_HARVESTING")),
            ("events", self.layout.path("events"), lambda: RunJournal.for_layout(self.layout).append("stage_started", run_id, stage="stage1")),
            ("interaction_requests", self.layout.path("interaction_requests"), lambda: InteractionService(self.ws).raise_request(run_id=run_id, workspace_id="ws-1", state_version=2, subject_digest="d2", type="CLARIFICATION", question_id="q2", prompt_intent="Why2?", subject_kind="question", options=[])),
        ]
        for label, target, op in write_targets:
            with self.subTest(write_store=label):
                with _inject_write_fault(target, _eacces):
                    with self.assertRaises(SecurityError) as caught:
                        op()
                    self.assertEqual(caught.exception.code, "ERR-UNAUTHORIZED-WRITE")

        read_targets: list[tuple[str, Path, Any]] = [
            ("pipeline_state", self.layout.path("pipeline_state"), lambda: RunFSM(CONTRACTS, self.ws)),
            ("run_fsm_state", self.layout.path("run_fsm_state"), lambda: RunFSM(CONTRACTS, self.ws)),
            ("lease_store", self.layout.path("lease_store"), lambda: LeaseStore(self.ws).active_count()),
            ("run_index", self.layout.path("run_index"), lambda: RunIndex.for_layout(self.layout).runs()),
            ("events", self.layout.path("events"), lambda: RunJournal.for_layout(self.layout).has_event(run_id, "state_transition")),
            ("run_lock", self.layout.path("run_lock"), lambda: StateSealManager(self.ws).load_run_lock()),
            ("stage_execution", stage_exec, lambda: read_state_json(stage_exec, "execution_record")),
            ("revision", self.layout.path("revisions_dir") / f"{rev.revision_id}.json", lambda: RevisionStore(self.layout, run_id).get(rev.revision_id)),
            ("harvest_audit_report", audit_report, lambda: Stage1Audit(self.ws, self.layout.aaf_dir, contracts_repo=ContractRepository(ROOT)).state()),
            ("interaction_requests", self.layout.path("interaction_requests"), lambda: InteractionService(self.ws).open_requests()),
        ]
        for label, target, op in read_targets:
            with self.subTest(read_store=label):
                with _inject_read_fault(target, _eacces):
                    with self.assertRaises(StateCorruptError) as caught:
                        op()
                    self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")

    def test_killed_process_and_mid_persist_crash_recover_consistently(self) -> None:
        # 1. Real subprocess killed mid-session leaves dead run.lock; recovery in restarted process succeeds.
        key_store = Path(self._tmp.name) / "keys"
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "AAF_KEY_STORE": str(key_store)}
        proc = subprocess.Popen(
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(self.ws), "mcp", "--harness", "dsh"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=env,
        )
        try:
            assert proc.stdin is not None and proc.stdout is not None
            msg = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "architect_run_start", "arguments": {"goal": "kill test"}}})
            proc.stdin.write(msg + "\n")
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline())
            self.assertFalse(resp["result"]["isError"])
            proc.kill()
            proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)

        killed_lock = StateSealManager(self.ws).load_run_lock()
        self.assertIsNotNone(killed_lock)
        assert killed_lock is not None
        self.assertFalse(is_pid_alive(int(killed_lock["pid"])))

        # 2. Simulate mid-_persist crash right after canonical pipeline-state.json write (projection/index/events stale).
        orig_atomic = atomic_commit.atomic_write

        def crash_on_projection(target_path: Path | str, content: str | bytes, sync: bool = True) -> Path:
            if Path(target_path).name == "run_fsm_state.json":
                raise _SimulatedCrash("SIGKILL before projection")
            return orig_atomic(target_path, content, sync=sync)

        os.environ["AAF_KEY_STORE"] = str(key_store)
        srv = build_server("mcp", self.ws, harness="dsh")
        with mock.patch("architect_framework.application.fsm.run_fsm.atomic_write", side_effect=crash_on_projection):
            with self.assertRaises(_SimulatedCrash):
                srv.fsm.transition_to("STAGE1_HARVESTING", "mid-persist crash", expected_version=srv.fsm.state_version)

        restarted = build_server("mcp", self.ws)
        self.assertEqual(restarted.fsm.current_state, "STAGE1_HARVESTING")
        restarted.run_service.recover_workspace()
        proj = read_state_json(self.layout.path("run_fsm_state"), "run_state")
        self.assertIsNotNone(proj)
        assert proj is not None
        self.assertEqual(proj["current_state"], "STAGE1_HARVESTING")
        events = RunJournal.for_layout(self.layout)._read_events()
        rev_events = [e for e in events if e.get("event") == "state_transition" and e.get("to") == "STAGE1_HARVESTING"]
        self.assertEqual(len(rev_events), 1)

        # 3. Simulated mid-commit kill after writing 1 of 2 files -> rollback cleans partial commit.
        partial_path = self.ws / "architecture" / "kill_partial.md"
        good_body = "complete-body\n"
        good_digest = hashlib.sha256(good_body.encode("utf-8")).hexdigest()
        with mock.patch.object(atomic_commit, "atomic_write", side_effect=[self.ws / "architecture" / "kill_a.md", _SimulatedCrash("killed mid-commit")]):
            with self.assertRaises(_SimulatedCrash):
                commit_files_idempotent(
                    self.ws,
                    {"architecture/kill_a.md": good_body, "architecture/kill_partial.md": "never"},
                    idempotency_key="kill-commit-1",
                    payload_digest="pd-kill",
                )
        partial_path.parent.mkdir(parents=True, exist_ok=True)
        partial_path.write_text("half", encoding="utf-8")
        append_journal(self.ws, {"event": "PREPARED", "idempotency_key": "kill-commit-2", "files": {"architecture/kill_partial.md": good_digest}, "timestamp": time.time()})
        rb = recover_journal(self.ws)
        self.assertIn("kill-commit-2", rb["rolled_back"])
        self.assertFalse(partial_path.exists())

    def test_corrupt_json_at_each_store_raises_typed_error_and_repair_quarantines_and_rebuilds(self) -> None:
        fsm = RunFSM(CONTRACTS, self.ws)
        run_id = fsm.ensure_run_id()
        fsm.transition_to("STAGE0_PROBING", "s0", expected_version=fsm.state_version)
        fsm.transition_to("STAGE1_HARVESTING", "s1", expected_version=fsm.state_version)

        # Preserve user architecture page across repair.
        arch_page = self.ws / "architecture" / "system.md"
        atomic_write(arch_page, "# System Architecture\nDo not delete.\n")

        # Valid job file so repair_runtime_state can rebuild lease_store from jobs_dir.
        job_path = self.layout.path("job_file", name="audit_harvest")
        atomic_write(
            job_path,
            json.dumps(
                {
                    "schema_version": "aaf-job-record/v1",
                    "job_id": "audit:harvest",
                    "run_id": run_id,
                    "status": "LEASED",
                    "attempt": 1,
                    "agent_id": "harvester-auditor",
                    "lease": {"token_id": "sig-1", "issued_at": 100.0, "expires_at": 700.0, "heartbeat_at": 100.0},
                }
            ),
        )
        corrupt_job = self.layout.path("job_file", name="corrupt_job")
        atomic_write(corrupt_job, "{corrupt job")

        repairable_stores: list[tuple[str, Path, Any]] = [
            ("run_state", self.layout.path("run_fsm_state"), lambda: RunFSM(CONTRACTS, self.ws)),
            ("execution_record", self.layout.path("stage_execution"), lambda: read_state_json(self.layout.path("stage_execution"), "execution_record")),
            ("checkpoint", self.layout.path("checkpoint"), lambda: read_state_json(self.layout.path("checkpoint"), "checkpoint")),
            ("traceability_graph", self.layout.path("traceability_graph"), lambda: read_state_json(self.layout.path("traceability_graph"), "traceability_graph")),
            ("lease_store", self.layout.path("lease_store"), lambda: LeaseStore(self.ws).active_count()),
            ("blocked_marker", self.layout.path("blocked_marker", name="broken"), lambda: read_state_json(self.layout.path("blocked_marker", name="broken"), "blocked_marker")),
            ("receipt", self.layout.path("receipts_dir") / "0123456789abcdef.json", lambda: read_state_json(self.layout.path("receipts_dir") / "0123456789abcdef.json", "receipt")),
        ]
        for kind, path, reader in repairable_stores:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(TRUNCATED)
            with self.subTest(corrupt_store=kind):
                with self.assertRaises(StateCorruptError) as caught:
                    reader()
                self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")
                self.assertIn(path.name, caught.exception.message)

        with self.assertRaises(StateCorruptError) as job_err:
            read_state_json(corrupt_job, "job_file")
        self.assertEqual(job_err.exception.code, "ERR-STATE-CORRUPT")

        code, repair_out = self._run_cli("repair")
        self.assertEqual(code, 0)
        self.assertEqual(repair_out["status"], "SUCCESS")
        quarantined_kinds = {item["kind"] for item in repair_out["quarantined"]}
        self.assertEqual(quarantined_kinds, {kind for kind, _, _ in repairable_stores} | {"job_file"})

        for kind, path, _ in repairable_stores:
            moved = sorted((self.layout.aaf_dir / "quarantine").rglob(path.name))
            self.assertEqual(len(moved), 1, kind)
            self.assertEqual(moved[0].read_bytes(), TRUNCATED, kind)

        # Canonical state survived, so projection + lease_store rebuilt cleanly and user page is untouched.
        rebuilt_kinds = {item["kind"] for item in repair_out["rebuilt"]}
        self.assertIn("run_fsm_state", rebuilt_kinds)
        self.assertIn("lease_store", rebuilt_kinds)
        self.assertEqual(RunFSM(CONTRACTS, self.ws).current_state, "STAGE1_HARVESTING")
        self.assertEqual(LeaseStore(self.ws).active_count(), 1)
        self.assertEqual(arch_page.read_text(encoding="utf-8"), "# System Architecture\nDo not delete.\n")

        # Additional stores outside repair_runtime_state target list still fail closed with ERR-STATE-CORRUPT.
        extra_corrupt: list[tuple[str, Path, Any]] = [
            ("run_lock", self.layout.path("run_lock"), lambda: StateSealManager(self.ws).load_run_lock()),
            ("run_index", self.layout.path("run_index"), lambda: RunIndex.for_layout(self.layout).runs()),
            ("events", self.layout.path("events"), lambda: RunJournal.for_layout(self.layout)._read_events()),
            ("revision", self.layout.path("revisions_dir") / "rev-bad.json", lambda: RevisionStore(self.layout, run_id).get("rev-bad")),
            ("harvest_audit_report", self.layout.path("harvest_audit_report"), lambda: Stage1Audit(self.ws, self.layout.aaf_dir, contracts_repo=ContractRepository(ROOT)).state()),
        ]
        for label, path, reader in extra_corrupt:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(TRUNCATED)
            with self.subTest(extra_store=label):
                with self.assertRaises(AafError) as caught:
                    reader()
                self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")

        # Canonical pipeline-state.json corruption -> ERR-STATE-CORRUPT; repair quarantines & blocks (no silent reset).
        canon = self.layout.path("pipeline_state")
        canon.write_bytes(TRUNCATED)
        with self.assertRaises(StateCorruptError) as canon_err:
            RunFSM(CONTRACTS, self.ws)
        self.assertEqual(canon_err.exception.code, "ERR-STATE-CORRUPT")

        report_lost = repair_runtime_state(self.ws)
        self.assertTrue(report_lost.get("blocked"))
        self.assertEqual(RunFSM(CONTRACTS, self.ws).current_state, RunFSM.RECONCILIATION_STATE)
        self.assertEqual(arch_page.read_text(encoding="utf-8"), "# System Architecture\nDo not delete.\n")
