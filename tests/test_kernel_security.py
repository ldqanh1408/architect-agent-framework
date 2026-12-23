"""Tests for Application Kernel components (KeyProvider, LeaseManager, PathGuard, StateSeal, atomic_write).

Ensures genuine behavioral checks: zero assertTrue(True), zero shallow file.exists() without inspection.
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
import time
import unittest
from pathlib import Path

from architect_framework.application.kernel.atomic_commit import (
    append_journal,
    atomic_write,
    commit_files_idempotent,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_seal import StateSealManager
from architect_framework.domain.errors import LeaseError, PipelineError, SecurityError, StateCorruptError, TamperError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.lease_test_support import mint_lease_token
from tests.interaction_support import answer_with, raise_for

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestKernelSecurity(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.key_provider = KeyProvider.get_run_key()

    def test_key_provider_hmac_sign_and_verify(self) -> None:
        data = "hello-world"
        sig = self.key_provider.sign(data)
        self.assertEqual(self.key_provider.verify(data, sig), True)

        # Tampered data raises TamperError
        with self.assertRaises(TamperError):
            self.key_provider.verify(data + "-tampered", sig)

        # Forged signature raises TamperError
        forged = "0000000000000000000000000000000000000000000000000000000000000000"
        with self.assertRaises(TamperError):
            self.key_provider.verify(data, forged)

    def test_key_provider_assert_no_raw_key_on_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            self.key_provider.assert_no_raw_key_on_disk(tmpdir)
            # Create a raw key file on disk
            (Path(tmpdir) / "run.key").write_text("raw-key-bytes", encoding="utf-8")
            with self.assertRaises(SecurityError):
                self.key_provider.assert_no_raw_key_on_disk(tmpdir)

    def test_path_guard_within_root_and_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            inside = root / "subdir" / "file.txt"
            inside.parent.mkdir(parents=True, exist_ok=True)
            inside.write_text("content", encoding="utf-8")

            # Valid inside path
            resolved = PathGuard.assert_within_root(inside, root)
            self.assertEqual(resolved, inside.resolve())

            # Traversal escape raises SecurityError
            outside = root / ".." / "escaped.txt"
            with self.assertRaises(SecurityError):
                PathGuard.assert_within_root(outside, root)

            # Alternate data stream raises SecurityError
            ads = root / "data.txt:stream"
            with self.assertRaises(SecurityError):
                PathGuard.assert_within_root(ads, root)

    def test_path_guard_write_scopes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            allowed = root / ".aaf" / "jobs" / "probe" / "output.json"
            disallowed = root / "src" / "index.ts"

            # Allowed write scope via wildcard glob
            PathGuard.assert_write_scope(allowed, [".aaf/jobs/**"], root)

            # Disallowed write scope
            with self.assertRaises(SecurityError):
                PathGuard.assert_write_scope(disallowed, [".aaf/jobs/**"], root)

    def test_lease_manager_mint_and_verify(self) -> None:
        manager = LeaseManager(self.key_provider)
        ticket = manager.mint_lease(
            run_id="run-1",
            job_id="job-101",
            agent_id="agent-clarifier",
            charter_hash="sha256-abc",
            write_scopes=[".aaf/jobs/job-101/"],
            duration_seconds=30.0,
        )

        # Valid verification
        manager.verify_lease(ticket, claimed_agent_id="agent-clarifier", claimed_job_id="job-101", claimed_charter_hash="sha256-abc")

        # Mismatched agent raises SecurityError
        with self.assertRaises(SecurityError):
            manager.verify_lease(ticket, claimed_agent_id="wrong-agent", claimed_job_id="job-101")

        # Expired lease raises LeaseError
        expired_ticket = manager.mint_lease(
            run_id="run-1",
            job_id="job-exp",
            agent_id="agent-clarifier",
            charter_hash="sha256-abc",
            write_scopes=[],
            duration_seconds=-1.0,
        )
        with self.assertRaises(LeaseError):
            manager.verify_lease(expired_ticket, claimed_agent_id="agent-clarifier", claimed_job_id="job-exp")

        # Revoked lease raises LeaseError
        manager.revoke("job-101")
        with self.assertRaises(LeaseError):
            manager.verify_lease(ticket, claimed_agent_id="agent-clarifier", claimed_job_id="job-101")

    def test_state_seal_manager_integrity_and_tamper(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = StateSealManager(tmpdir)
            seal = mgr.create_seal("run-test", "STAGE0", "src-sha", "con-sha", 5)
            self.assertEqual(mgr.verify_seal(seal), True)
            self.assertEqual(seal.run_id, "run-test")

            # Tampered seal raises TamperError
            tampered = dataclasses.replace(seal, contracts_sha256="altered-contract-hash")
            with self.assertRaises(TamperError):
                mgr.verify_seal(tampered)

    def test_atomic_write_creates_file_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "output" / "data.json"
            atomic_write(target, '{"status": "ok"}')
            self.assertEqual(target.read_text(encoding="utf-8"), '{"status": "ok"}')


class TestG3SecurityRepairs(unittest.TestCase):
    """Negative/regression tests for Phase III Gate G3 P0 repairs (KRN-006/008/009/011/012/014/015)."""

    def setUp(self) -> None:
        KeyProvider.reset()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmpdir.name).resolve()
        self.server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", harness="dsh")

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    # --- P0-1: PathGuard at the job_complete trust boundary ---
    def test_job_complete_rejects_traversal_page_path(self) -> None:
        escape = self.ws / ".." / "evil.md"
        # C04 invariant: give the completion a REAL lease so this exercises PathGuard
        # traversal rejection, not the missing-lease fail-closed path.
        lease = mint_lease_token(self.server, job_id="j-trav", agent_id="worker", scopes=["**"])
        with self.assertRaises(SecurityError) as ctx:
            self.server.architect_job_complete(
                job_id="j-trav", agent_id="worker", pages={"../evil.md": "pwned"}, lease_token=lease
            )
        self.assertIn("ERR-UNAUTHORIZED-WRITE", str(ctx.exception))
        self.assertFalse(escape.exists())

    def test_job_complete_rejects_absolute_page_path(self) -> None:
        abs_target = self.ws.parent / "abs-evil.txt"
        lease = mint_lease_token(self.server, job_id="j-abs", agent_id="worker", scopes=["**"])
        with self.assertRaises(SecurityError) as ctx:
            self.server.architect_job_complete(
                job_id="j-abs", agent_id="worker", pages={str(abs_target): "pwned"}, lease_token=lease
            )
        self.assertIn("ERR-UNAUTHORIZED-WRITE", str(ctx.exception))
        self.assertFalse(abs_target.exists())

    def test_job_complete_allows_safe_relative_page(self) -> None:
        lease = mint_lease_token(self.server, job_id="j-ok", agent_id="worker", scopes=["architecture/**"])
        res = self.server.architect_job_complete(
            job_id="j-ok", agent_id="worker", pages={"architecture/ok.md": "hello"}, lease_token=lease
        )
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertTrue(res["lease_verified"])
        self.assertEqual((self.ws / "architecture" / "ok.md").read_text(encoding="utf-8"), "hello")

    def test_job_complete_rejects_forged_lease_token(self) -> None:
        forged = {
            "run_id": "r",
            "job_id": "j-forge",
            "agent_id": "a",
            "charter_hash": "h",
            "write_scopes": [],
            "issued_at": time.time(),
            "expires_at": time.time() + 100,
            "signature": "0" * 64,
        }
        with self.assertRaises(SecurityError):
            self.server.architect_job_complete(job_id="j-forge", agent_id="a", pages={"x.md": "y"}, lease_token=forged)

    def test_job_complete_idempotent_duplicate_returns_same_receipt(self) -> None:
        # Each completion needs its own single-use lease (C04); the idempotency key and
        # job id stay identical so the duplicate still returns the original receipt.
        lease1 = mint_lease_token(self.server, job_id="j-idem", agent_id="worker", scopes=["architecture/**"])
        r1 = self.server.architect_job_complete(
            job_id="j-idem", agent_id="worker", pages={"architecture/a.md": "AAA"}, lease_token=lease1
        )
        lease2 = mint_lease_token(self.server, job_id="j-idem", agent_id="worker", scopes=["architecture/**"])
        r2 = self.server.architect_job_complete(
            job_id="j-idem", agent_id="worker", pages={"architecture/a.md": "BBB"}, lease_token=lease2
        )
        self.assertEqual(r1["job_id"], r2["job_id"])
        self.assertEqual(r1.get("receipt_id"), r2.get("receipt_id"))
        # duplicate must NOT rewrite the file
        self.assertEqual((self.ws / "architecture" / "a.md").read_text(encoding="utf-8"), "AAA")

    # --- P0-2: role-based authorization from contracts/agent-team.yml ---
    def test_tool_roles_loaded_from_agent_team_yml(self) -> None:
        self.assertIn("orchestrator", self.server._roles)
        self.assertIn("spec-critic-agent", self.server._roles)
        # control-plane tools restricted to orchestrator/leader only
        self.assertEqual(self.server._tool_roles["architect_runs_control"], {"orchestrator"})
        self.assertEqual(self.server._tool_roles["architect_run_start"], {"orchestrator"})

    def test_runs_control_denied_for_worker_role(self) -> None:
        self.server.set_role("critic")
        with self.assertRaises(SecurityError):
            self.server.architect_runs_control(action="stop")

    def test_run_start_denied_for_worker_role(self) -> None:
        self.server.set_role("harvester")
        with self.assertRaises(SecurityError):
            self.server.architect_run_start(goal="x")

    def test_job_complete_allowed_for_worker_role(self) -> None:
        self.server.set_role("critic")
        lease = mint_lease_token(self.server, job_id="j-role", agent_id="critic", scopes=["architecture/**"])
        res = self.server.architect_job_complete(
            job_id="j-role", agent_id="critic", pages={"architecture/r.md": "ok"}, lease_token=lease
        )
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertTrue(res["lease_verified"])

    # --- P0-3: harness probe reads real descriptor, unknown -> L0 ---
    def test_harness_probe_unknown_harness_returns_unknown_limited(self) -> None:
        # KRN-012: unknown harness -> honest unknown/limited, never fabricated.
        res = self.server.architect_harness_probe(harness="no-such-harness-xyz")
        self.assertEqual(res["harness"], "no-such-harness-xyz")
        self.assertEqual(res["status"], "UNKNOWN_HARNESS")
        self.assertEqual(res["dispatch_strategy"], "unknown")
        self.assertEqual(res["attestation_ceiling"], "L0")

    def test_harness_probe_reads_real_descriptor_files(self) -> None:
        dsh = self.server.architect_harness_probe(harness="dsh")
        self.assertEqual(dsh["status"], "known")
        self.assertEqual(dsh["dispatch_strategy"], "script_parallel")  # from dsh.yml dispatch_strategy.kind
        self.assertIsNone(dsh["max_parallel"])
        gen = self.server.architect_harness_probe(harness="generic")
        self.assertEqual(gen["dispatch_strategy"], "direct")  # from generic.yml, not hardcoded

    # --- P0-4: ask_user human attestation requires session log evidence ---
    def test_ask_user_not_attested_without_log_evidence(self) -> None:
        res = answer_with(self.server, "q-no-log", "yes")
        self.assertFalse(res["human_attested"])

    def test_ask_user_attested_with_log_evidence(self) -> None:
        log = self.ws / ".aaf" / "session-log.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps({"event": "ask_user", "question_id": "q-logged", "actor": "human", "session_id": "sess-1"}) + "\n", encoding="utf-8")
        res = answer_with(self.server, "q-logged", "yes")
        self.assertFalse(res["human_attested"])

    def test_ask_user_attested_with_mapping_evidence(self) -> None:
        # The tool no longer takes a host log (P02-11): a record the caller supplies is dropped before the handler sees it.
        request = raise_for(self.server, "q-map")
        res = self.server.call_tool(
            "architect_ask_user",
            {
                "request_id": request["request_id"],
                "text": "yes",
                "host_session_log": {"actor": "human", "session_id": "s1", "question_id": "q-map"},
            },
        )
        self.assertFalse(res["human_attested"])

    def test_session_log_requires_external_signature_verifier(self) -> None:
        from architect_framework.application.kernel.session_audit import SessionLogAuditor

        with tempfile.TemporaryDirectory() as home_dir:
            log_dir = Path(home_dir) / ".dsh" / "sessions" / "lead" / "run-1"
            log_dir.mkdir(parents=True)
            log = log_dir / "session.v4.jsonl"
            event = {
                "event": "ask_user",
                "question_id": "q-signed",
                "actor": "human-operator",
                "session_id": "session-1",
                "timestamp": "2026-11-10T10:00:00+00:00",
                "command": "approve tree",
                "exit_code": 0,
                "host_signature": "valid-host-signature",
            }
            log.write_text(json.dumps(event) + "\n", encoding="utf-8")

            # Same event is not evidence without a host-held signature verifier.
            untrusted = SessionLogAuditor(REPO_ROOT / "contracts", home=home_dir)
            self.assertFalse(untrusted.has_valid_session_log(harness="dsh"))
            self.assertFalse(untrusted.attest("q-signed", "yes", harness="dsh")["human_attested"])

            # Trusted host integration validates the signature; only then may it attest.
            trusted = SessionLogAuditor(
                REPO_ROOT / "contracts",
                home=home_dir,
                signature_verifier=lambda item: item.get("host_signature") == "valid-host-signature",
            )
            self.assertTrue(trusted.has_valid_session_log(harness="dsh"))
            self.assertTrue(trusted.attest("q-signed", "yes", harness="dsh")["human_attested"])

    # --- P0-5: state seal run lock + archive + CAS ---
    def test_run_lock_acquire_archive_and_cas(self) -> None:
        mgr = StateSealManager(self.ws)
        lock1 = mgr.acquire_run_lock("run-1")
        self.assertEqual(lock1["version"], 1)
        self.assertTrue(mgr.lock_file.exists())

        # reinit with correct CAS version archives the old lock and bumps version
        lock2 = mgr.acquire_run_lock("run-1", expected_version=1)
        self.assertEqual(lock2["version"], 2)
        archived = list(mgr.lock_archive_dir.glob("run.lock.*.bak"))
        self.assertEqual(len(archived), 1)

        # wrong CAS version is rejected
        with self.assertRaises(TamperError):
            mgr.acquire_run_lock("run-1", expected_version=99)

    # --- P0-6: atomic commit idempotency key + journal ---
    def test_commit_files_idempotent_duplicate_key_no_rewrite(self) -> None:
        r1 = commit_files_idempotent(self.ws, {"out/a.txt": "AAA"}, idempotency_key="key-1")
        self.assertEqual((self.ws / "out" / "a.txt").read_text(encoding="utf-8"), "AAA")
        self.assertEqual(r1["status"], "COMMITTED")

        r2 = commit_files_idempotent(self.ws, {"out/a.txt": "BBB"}, idempotency_key="key-1")
        self.assertEqual(r1["receipt_id"], r2["receipt_id"])  # same receipt returned
        self.assertEqual((self.ws / "out" / "a.txt").read_text(encoding="utf-8"), "AAA")  # not rewritten

        journal = (self.ws / ".aaf" / ".commit_journal.jsonl").read_text(encoding="utf-8")
        self.assertIn("key-1", journal)

    def test_commit_files_idempotent_rejects_escape(self) -> None:
        with self.assertRaises(SecurityError):
            commit_files_idempotent(self.ws, {"../escape.txt": "x"}, idempotency_key="key-esc")

    # --- P0-7: stop revokes leases; finalize not unconditional ---
    def test_runs_control_stop_revokes_all_leases(self) -> None:
        self.server.architect_run_start(goal="g")  # -> STAGE0_PROBING
        ticket = self.server.lease_manager.mint_lease(
            run_id="r", job_id="job-x", agent_id="a", charter_hash="h", write_scopes=[".aaf/jobs/job-x/"]
        )
        self.server.lease_manager.verify_lease(ticket, claimed_agent_id="a", claimed_job_id="job-x")  # ok
        res = self.server.architect_runs_control(action="stop")
        self.assertEqual(res["state"], "STOPPED_BY_USER")
        self.assertGreaterEqual(res["leases_revoked"], 1)
        with self.assertRaises(LeaseError):
            self.server.lease_manager.verify_lease(ticket, claimed_agent_id="a", claimed_job_id="job-x")

    def test_run_finalize_rejected_from_invalid_state(self) -> None:
        # fresh server is UNINITIALIZED; FINALIZED_DONE not reachable -> must raise, not unconditional
        with self.assertRaises(PipelineError):
            self.server.architect_run_finalize()

    # --- KRN-006: lease is single-use; replay is rejected ---
    def test_lease_single_use_replay_rejected(self) -> None:
        mgr = LeaseManager(self.key_provider if hasattr(self, "key_provider") else KeyProvider.get_run_key())
        ticket = mgr.mint_lease("r", "job-replay", "a", "h", [".aaf/jobs/job-replay/"])
        mgr.verify_lease(ticket, claimed_agent_id="a", claimed_job_id="job-replay")  # first use OK
        with self.assertRaises(LeaseError) as ctx:
            mgr.verify_lease(ticket, claimed_agent_id="a", claimed_job_id="job-replay")  # replay
        self.assertEqual(ctx.exception.code, "ERR-LEASE-REPLAY")

    def test_job_complete_lease_replay_rejected_at_server(self) -> None:
        self.server.set_role("subagent")
        ticket = self.server.lease_manager.mint_lease(
            run_id="r", job_id="job-lease", agent_id="a", charter_hash="h",
            write_scopes=["architecture/**", ".aaf/**"],
        )
        from dataclasses import asdict
        tok = asdict(ticket)
        r1 = self.server.architect_job_complete(
            job_id="job-lease", agent_id="a", pages={"architecture/lease.md": "v1"}, lease_token=tok,
        )
        self.assertEqual(r1["status"], "ACCEPTED")
        self.assertTrue(r1["lease_verified"])
        with self.assertRaises(LeaseError):
            self.server.architect_job_complete(
                job_id="job-lease", agent_id="a", pages={"architecture/lease.md": "v2"}, lease_token=tok,
            )

    # --- KRN-003/005: FSM CAS + corrupt state blocked ---
    def test_fsm_cas_mismatch_rejected(self) -> None:
        from architect_framework.application.fsm.run_fsm import RunFSM
        fsm1 = RunFSM(REPO_ROOT / "contracts", self.ws)
        fsm2 = RunFSM(REPO_ROOT / "contracts", self.ws)
        fsm1.transition_to("STAGE0_PROBING", "step1", expected_version=1)  # bumps on-disk to 2
        with self.assertRaises(PipelineError) as ctx:
            fsm2.transition_to("STAGE0_PROBING", "stale", expected_version=1)  # stale writer
        self.assertEqual(ctx.exception.code, "ERR-CAS-MISMATCH")

    def test_fsm_corrupt_state_file_blocked(self) -> None:
        from architect_framework.application.fsm.run_fsm import RunFSM
        fsm = RunFSM(REPO_ROOT / "contracts", self.ws)
        fsm.transition_to("STAGE0_PROBING", "step", expected_version=fsm.state_version)
        fsm.state_file.write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx:
            RunFSM(REPO_ROOT / "contracts", self.ws)  # must NOT silently swallow corrupt state
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

    # --- KRN-008: journal recovery + payload digest conflict ---
    def test_journal_recovery_after_simulated_crash(self) -> None:
        import hashlib
        from architect_framework.application.kernel.atomic_commit import recover_journal
        # Simulate crash mid-commit: PREPARED journal, one file complete, one partial.
        good = "complete-content"
        bad_digest = hashlib.sha256(b"full-expected-content").hexdigest()
        append_journal(self.ws, {
            "event": "PREPARED", "idempotency_key": "crash-1",
            "files": {"out/good.txt": hashlib.sha256(good.encode()).hexdigest(), "out/bad.txt": bad_digest},
            "timestamp": time.time(),
        })
        (self.ws / "out").mkdir(parents=True, exist_ok=True)
        (self.ws / "out" / "good.txt").write_text(good, encoding="utf-8")
        (self.ws / "out" / "bad.txt").write_text("partial", encoding="utf-8")
        summary = recover_journal(self.ws)
        self.assertIn("crash-1", summary["rolled_back"])
        self.assertFalse((self.ws / "out" / "bad.txt").exists())  # partial write removed
        self.assertTrue((self.ws / "out" / "good.txt").exists())  # complete file kept

    def test_recover_journal_backfills_missing_receipt_after_committed(self) -> None:
        import hashlib
        from architect_framework.application.kernel.atomic_commit import load_receipt, recover_journal

        content = "committed-body\n"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        (self.ws / "out").mkdir(parents=True, exist_ok=True)
        (self.ws / "out" / "done.txt").write_text(content, encoding="utf-8")
        append_journal(self.ws, {
            "event": "PREPARED",
            "idempotency_key": "crash-post-commit",
            "payload_digest": "pd-1",
            "files": {"out/done.txt": digest},
            "timestamp": time.time(),
        })
        append_journal(self.ws, {
            "event": "COMMITTED",
            "idempotency_key": "crash-post-commit",
            "payload_digest": "pd-1",
            "committed_files": ["out/done.txt"],
            "receipt_id": "rcpt-post-commit",
            "timestamp": time.time(),
            "status": "COMMITTED",
            "duplicate": False,
        })
        self.assertIsNone(load_receipt(self.ws, "crash-post-commit"))
        summary = recover_journal(self.ws)
        self.assertIn("crash-post-commit", summary["completed"])
        restored = load_receipt(self.ws, "crash-post-commit")
        self.assertIsNotNone(restored)
        assert restored is not None
        self.assertEqual(restored["receipt_id"], "rcpt-post-commit")
        replay = commit_files_idempotent(self.ws, {"out/done.txt": "new"}, idempotency_key="crash-post-commit", payload_digest="pd-1")
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["receipt_id"], "rcpt-post-commit")
        with self.assertRaises(SecurityError) as ctx:
            commit_files_idempotent(self.ws, {"out/done.txt": "new"}, idempotency_key="crash-post-commit", payload_digest="pd-2")
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")

    def test_recover_journal_is_idempotent_after_rollback(self) -> None:
        from architect_framework.application.kernel.atomic_commit import recover_journal

        append_journal(self.ws, {
            "event": "PREPARED",
            "idempotency_key": "crash-rb-once",
            "files": {"out/missing.txt": "0" * 64},
            "timestamp": time.time(),
        })
        first = recover_journal(self.ws)
        self.assertIn("crash-rb-once", first["rolled_back"])
        journal_path = self.ws / ".aaf" / ".commit_journal.jsonl"
        lines_after_first = journal_path.read_text(encoding="utf-8").splitlines()
        second = recover_journal(self.ws)
        self.assertEqual(second["rolled_back"], [])
        self.assertEqual(journal_path.read_text(encoding="utf-8").splitlines(), lines_after_first)

    def test_recover_journal_ignores_non_dict_json_line(self) -> None:
        import hashlib
        from architect_framework.application.kernel.atomic_commit import recover_journal

        content = "valid-after-scalar\n"
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        (self.ws / "out").mkdir(parents=True, exist_ok=True)
        (self.ws / "out" / "ok.txt").write_text(content, encoding="utf-8")
        journal_path = self.ws / ".aaf" / ".commit_journal.jsonl"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        valid_entry = {
            "event": "PREPARED",
            "idempotency_key": "k-after-scalar",
            "payload_digest": "pd-scalar",
            "files": {"out/ok.txt": digest},
            "timestamp": time.time(),
        }
        journal_path.write_text("123\n" + json.dumps(valid_entry) + "\n", encoding="utf-8")
        summary = recover_journal(self.ws)
        self.assertIn("k-after-scalar", summary["completed"])

    def test_run_journal_corrupt_events_raises_state_corrupt(self) -> None:
        from architect_framework.application.run_identity import RunJournal
        from architect_framework.application.workspace_layout import layout_for

        events_path = layout_for(self.ws).path("events")
        events_path.parent.mkdir(parents=True, exist_ok=True)
        events_path.write_text("{truncated json\n", encoding="utf-8")
        journal = RunJournal.for_workspace(self.ws)
        with self.assertRaises(StateCorruptError) as ctx_bad:
            journal.has_event("r-corrupt", "stage_started")
        self.assertEqual(ctx_bad.exception.code, "ERR-STATE-CORRUPT")

        events_path.write_text("123\n", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx_scalar:
            journal.stage_execution_state("r-corrupt", "stage0", "STAGE0_PROBING")
        self.assertEqual(ctx_scalar.exception.code, "ERR-STATE-CORRUPT")

    def test_wave_recovery_does_not_absorb_forged_revision_without_matching_blob_and_page(self) -> None:
        from types import SimpleNamespace
        from architect_framework.application.documents.revisions import digest_of
        from architect_framework.application.stages.stage3_wave_audit import audit_active_wave, capture_wave_audit_baseline
        from architect_framework.application.stages.stage3_wave_recovery import reconcile_wave_baseline_after_recovery
        from architect_framework.application.workspace_layout import layout_for

        layout = layout_for(self.ws)
        capture_wave_audit_baseline(self.ws, run_id="r-f2", job_id="wave-j1", scopes=["architecture/allowed.md"], phase="active")
        append_journal(self.ws, {
            "event": "COMMITTED",
            "idempotency_key": "k-wave-f2",
            "committed_files": ["architecture/allowed.md"],
            "timestamp": time.time(),
        })
        rev_dir = layout.path("revisions_dir")
        blobs_dir = rev_dir / "blobs"
        blobs_dir.mkdir(parents=True, exist_ok=True)

        # Forged revision with missing blob + traversal digest + blob-without-matching-page
        (rev_dir / "rev-missing-blob.json").write_text(json.dumps({
            "revision_id": "rev-missing-blob", "path": "architecture/allowed.md", "content_digest": "a" * 64,
        }), encoding="utf-8")
        (rev_dir / "rev-traversal.json").write_text(json.dumps({
            "revision_id": "rev-traversal", "path": "architecture/allowed.md", "content_digest": "../../escape.txt",
        }), encoding="utf-8")
        orphan_body = "orphan-blob-only\n"
        orphan_digest = digest_of(orphan_body)
        (blobs_dir / orphan_digest).write_text(orphan_body, encoding="utf-8")
        (rev_dir / "rev-orphan.json").write_text(json.dumps({
            "revision_id": "rev-orphan", "path": "architecture/allowed.md", "content_digest": orphan_digest,
        }), encoding="utf-8")

        # Valid revision whose blob AND on-disk scoped page both match digest
        valid_body = "# Allowed page\nvalid content\n"
        valid_digest = digest_of(valid_body)
        page_path = self.ws / "architecture" / "allowed.md"
        page_path.parent.mkdir(parents=True, exist_ok=True)
        page_path.write_text(valid_body, encoding="utf-8")
        (blobs_dir / valid_digest).write_text(valid_body, encoding="utf-8")
        (rev_dir / "rev-valid.json").write_text(json.dumps({
            "revision_id": "rev-valid", "path": "architecture/allowed.md", "content_digest": valid_digest,
        }), encoding="utf-8")

        stub = SimpleNamespace(workspace_root=self.ws, layout=layout, fsm=SimpleNamespace(current_state="STAGE3_WAVE_AUTHORING"))
        reconcile_wave_baseline_after_recovery(stub, journal_recovered=False)
        stray = audit_active_wave(self.ws)
        self.assertIn(".aaf/records/revisions/rev-missing-blob.json", stray)
        self.assertIn(".aaf/records/revisions/rev-traversal.json", stray)
        self.assertIn(".aaf/records/revisions/rev-orphan.json", stray)
        self.assertIn(f".aaf/records/revisions/blobs/{orphan_digest}", stray)
        self.assertNotIn(".aaf/records/revisions/rev-valid.json", stray)
        self.assertNotIn(f".aaf/records/revisions/blobs/{valid_digest}", stray)

    def test_wave_recovery_corrupt_commit_journal_raises_state_corrupt(self) -> None:
        from types import SimpleNamespace
        from architect_framework.application.stages.stage3_wave_audit import capture_wave_audit_baseline
        from architect_framework.application.stages.stage3_wave_recovery import reconcile_wave_baseline_after_recovery
        from architect_framework.application.workspace_layout import layout_for

        layout = layout_for(self.ws)
        capture_wave_audit_baseline(self.ws, run_id="r-f4", job_id="wave-j4", scopes=["architecture/allowed.md"], phase="active")
        journal_path = layout.path("commit_journal")
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        stub = SimpleNamespace(workspace_root=self.ws, layout=layout, fsm=SimpleNamespace(current_state="STAGE3_WAVE_AUTHORING"))

        journal_path.write_text("{corrupt commit journal\n", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx_bad:
            reconcile_wave_baseline_after_recovery(stub, journal_recovered=False)
        self.assertEqual(ctx_bad.exception.code, "ERR-STATE-CORRUPT")

        journal_path.write_text("123\n", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx_scalar:
            reconcile_wave_baseline_after_recovery(stub, journal_recovered=False)
        self.assertEqual(ctx_scalar.exception.code, "ERR-STATE-CORRUPT")

    def test_wave_recovery_preparing_rejects_unvalidated_wave_plan(self) -> None:
        from types import SimpleNamespace
        from architect_framework.application.stages.stage3_wave_audit import audit_active_wave, capture_wave_audit_baseline
        from architect_framework.application.stages.stage3_wave_recovery import reconcile_wave_baseline_after_recovery
        from architect_framework.application.workspace_layout import layout_for

        layout = layout_for(self.ws)
        capture_wave_audit_baseline(self.ws, run_id="r-f6", job_id="wave-j6", scopes=["architecture/allowed.md"], phase="preparing")
        waves_dir = layout.path("waves_dir")
        waves_dir.mkdir(parents=True, exist_ok=True)
        (waves_dir / "rogue.json").write_text(json.dumps({"evil": True}), encoding="utf-8")
        (waves_dir / "batch_0.json").write_text(
            json.dumps({"batch_id": "batch_0", "wave": 0, "wave_name": "w0", "page_count": 0, "pages": []}),
            encoding="utf-8",
        )
        stub = SimpleNamespace(workspace_root=self.ws, layout=layout, fsm=SimpleNamespace(current_state="STAGE3_WAVE_AUTHORING"))
        reconcile_wave_baseline_after_recovery(stub, journal_recovered=False)
        stray = audit_active_wave(self.ws)
        self.assertIn(".aaf/waves/rogue.json", stray)
        self.assertNotIn(".aaf/waves/batch_0.json", stray)

    def test_commit_digest_conflict_rejected(self) -> None:
        commit_files_idempotent(self.ws, {"out/c.txt": "v1"}, idempotency_key="key-d", payload_digest="d1")
        with self.assertRaises(SecurityError) as ctx:
            commit_files_idempotent(self.ws, {"out/c.txt": "v2"}, idempotency_key="key-d", payload_digest="d2")
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        # same digest duplicate -> original receipt, no error
        r = commit_files_idempotent(self.ws, {"out/c.txt": "v2"}, idempotency_key="key-d", payload_digest="d1")
        self.assertEqual(r["status"], "COMMITTED")

    # --- KRN-015: stop blocks commits; resume revalidates and unblocks ---
    def test_stop_blocks_commits_resume_unblocks(self) -> None:
        self.server.architect_run_start(goal="g")
        self.server.set_role("leader")
        stop = self.server.architect_runs_control(action="stop")
        self.assertEqual(stop["state"], "STOPPED_BY_USER")
        self.server.set_role("subagent")
        with self.assertRaises(PipelineError):
            self.server.architect_job_complete(job_id="j-after-stop", pages={"architecture/x.md": "y"})
        self.server.set_role("leader")
        resume = self.server.architect_runs_control(action="resume")
        self.assertEqual(resume["state"], "STAGE0_PROBING")
        self.server.set_role("subagent")
        lease = mint_lease_token(self.server, job_id="j-after-resume", agent_id="worker", scopes=["architecture/**"])
        ok = self.server.architect_job_complete(
            job_id="j-after-resume", agent_id="worker", pages={"architecture/x.md": "y"}, lease_token=lease
        )
        self.assertEqual(ok["status"], "ACCEPTED")
        self.assertTrue(ok["lease_verified"])

    # --- KRN-016: context budget from context_broker constant ---
    def test_context_broker_budget_from_limits_contract(self) -> None:
        from architect_framework.application.kernel.context_broker import CONTEXT_TOKEN_BUDGET, SkillContextBroker
        expected = CONTEXT_TOKEN_BUDGET
        broker = SkillContextBroker()
        self.assertEqual(broker.default_token_budget(), expected)
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "g.md"
            src.write_text("## Overview\nhello\n", encoding="utf-8")
            pack = broker.compose_pack("j", "a", {"g": src}, ["overview"])  # no explicit budget
            self.assertEqual(pack.budget_limit, expected)

    # --- KRN-014: supplied host log without actor stays unattested ---
    def test_ask_user_log_without_actor_unattested(self) -> None:
        request = raise_for(self.server, "q-noactor")
        res = self.server.call_tool(
            "architect_ask_user",
            {
                "request_id": request["request_id"],
                "text": "yes",
                "host_session_log": {"session_id": "s-1", "question_id": "q-noactor"},  # no actor
            },
        )
        self.assertEqual(res["human_attested"], False)


if __name__ == "__main__":
    unittest.main()
