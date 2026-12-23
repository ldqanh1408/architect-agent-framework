"""S12.1 #6: Worker identity and lease fencing behavioral tests (P09-05).

Proves every identity and lease fencing invariant at the kernel boundary and MCP surface:
- Stale attempt (same-tick re-issue, explicit lower/mismatched attempt, across restart) -> ERR-LEASE-STALE
- Replayed token, expired token (including past LEASE_MAX_TOTAL_S=3600s), revoked lease -> ERR-LEASE-REPLAY / ERR-LEASE-EXPIRED
- Blank/missing/foreign agent_id, shell PID never identifies or overrides a worker -> ERR-UNAUTHORIZED-WRITE
- Reviewer == author refused (single & multi-author, case-insensitive, with RoleAuthorizer) -> ERR-RUBBER-STAMP-DETECTED
- Malformed/NaN/cross-run/unissued tokens and corrupt/tampered lease stores fail closed with typed AafError subclasses
"""

from __future__ import annotations

import dataclasses
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import (
    LEASE_MAX_TOTAL_S,
    LEASE_TTL_S,
    LeaseManager,
    LeaseTicket,
)
from architect_framework.application.kernel.lease_store import LeaseStore
from architect_framework.application.kernel.role_authz import RoleAuthorizer
from architect_framework.domain.errors import AafError, LeaseError, SecurityError, StateCorruptError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.lease_test_support import mint_lease_token

REPO_ROOT = Path(__file__).resolve().parents[1]


class _FrozenClock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class TestLeaseFencing(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-lease-fencing-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()
        app_ports.bind_ports(contract_repo=ContractRepository(REPO_ROOT))
        self.key = KeyProvider.get_run_key()
        self.clock = _FrozenClock()

    def _durable(self) -> LeaseManager:
        return LeaseManager(self.key, store=LeaseStore(self.ws, clock=self.clock), clock=self.clock)

    def test_stale_attempt_refused_same_tick_and_across_restart(self) -> None:
        # Same frozen clock tick: re-issue increments attempt and fences prior attempt both durably and in memory.
        durable = self._durable()
        t1 = durable.mint_lease("run-1", "job-attempt", "system-architect-agent", "", ["architecture/**"])
        t2 = durable.mint_lease("run-1", "job-attempt", "system-architect-agent", "", ["architecture/**"])
        self.assertEqual(t1.attempt, 1)
        self.assertEqual(t2.attempt, 2)

        restarted = self._durable()
        with self.assertRaises(LeaseError) as stale_ctx:
            restarted.verify_lease(t1, "system-architect-agent", "job-attempt")
        self.assertIsInstance(stale_ctx.exception, AafError)
        self.assertEqual(stale_ctx.exception.code, "ERR-LEASE-STALE")

        with self.assertRaises(LeaseError) as downgrade_mint_ctx:
            restarted.mint_lease("run-1", "job-attempt", "system-architect-agent", "", ["architecture/**"], attempt=1)
        self.assertEqual(downgrade_mint_ctx.exception.code, "ERR-LEASE-STALE")

        with self.assertRaises(LeaseError) as claimed_stale_ctx:
            restarted.verify_lease(t2, "system-architect-agent", "job-attempt", claimed_attempt=1)
        self.assertEqual(claimed_stale_ctx.exception.code, "ERR-LEASE-STALE")

        # Current attempt succeeds once after failed checks.
        restarted.verify_lease(t2, "system-architect-agent", "job-attempt", claimed_attempt=2)

        # In-memory manager also fences same-tick re-issue by attempt.
        mem = LeaseManager(self.key, clock=self.clock)
        m1 = mem.mint_lease("run-1", "job-mem-att", "system-architect-agent", "", [])
        m2 = mem.mint_lease("run-1", "job-mem-att", "system-architect-agent", "", [])
        self.assertEqual((m1.attempt, m2.attempt), (1, 2))
        with self.assertRaises(LeaseError) as mem_stale_ctx:
            mem.verify_lease(m1, "system-architect-agent", "job-mem-att")
        self.assertEqual(mem_stale_ctx.exception.code, "ERR-LEASE-STALE")
        mem.verify_lease(m2, "system-architect-agent", "job-mem-att")

    def test_replayed_expired_and_revoked_leases_fail_closed_past_max_total_cap(self) -> None:
        self.assertEqual(LEASE_TTL_S, 600)
        self.assertEqual(LEASE_MAX_TOTAL_S, 3600)
        mgr = self._durable()

        # Oversized duration cannot bypass the 3600s lease_max_total_s ceiling on verify or heartbeat.
        oversized = mgr.mint_lease(
            "run-1",
            "job-cap",
            "system-architect-agent",
            "",
            ["architecture/**"],
            duration_seconds=float(LEASE_MAX_TOTAL_S) + 1800.0,
        )
        self.clock.now = oversized.issued_at + float(LEASE_MAX_TOTAL_S) + 1.0
        with self.assertRaises(LeaseError) as hb_cap_ctx:
            self._durable().heartbeat(oversized)
        self.assertEqual(hb_cap_ctx.exception.code, "ERR-LEASE-EXPIRED")
        with self.assertRaises(LeaseError) as ver_cap_ctx:
            self._durable().verify_lease(oversized, "system-architect-agent", "job-cap")
        self.assertEqual(ver_cap_ctx.exception.code, "ERR-LEASE-EXPIRED")

        # Consumed token cannot replay on verify or heartbeat.
        fresh = self._durable().mint_lease("run-1", "job-rep", "system-architect-agent", "", ["architecture/**"])
        self._durable().verify_lease(fresh, "system-architect-agent", "job-rep")
        with self.assertRaises(LeaseError) as rep_ctx:
            self._durable().verify_lease(fresh, "system-architect-agent", "job-rep")
        self.assertEqual(rep_ctx.exception.code, "ERR-LEASE-REPLAY")
        with self.assertRaises(LeaseError) as hb_rep_ctx:
            self._durable().heartbeat(fresh)
        self.assertEqual(hb_rep_ctx.exception.code, "ERR-LEASE-REPLAY")

        # Revoked lease refuses both heartbeat and verify.
        rev_ticket = self._durable().mint_lease("run-1", "job-rev", "system-architect-agent", "", ["architecture/**"])
        self._durable().revoke("job-rev")
        with self.assertRaises(LeaseError) as hb_rev_ctx:
            self._durable().heartbeat(rev_ticket)
        self.assertEqual(hb_rev_ctx.exception.code, "ERR-LEASE-EXPIRED")
        with self.assertRaises(LeaseError) as ver_rev_ctx:
            self._durable().verify_lease(rev_ticket, "system-architect-agent", "job-rev")
        self.assertEqual(ver_rev_ctx.exception.code, "ERR-LEASE-EXPIRED")

    def test_blank_missing_and_foreign_agent_id_refused(self) -> None:
        mgr = self._durable()
        for bad_agent in ("", "   ", "\t\n", None):
            with self.assertRaises(SecurityError, msg=f"bad_agent={bad_agent!r}") as ctx:
                mgr.mint_lease("run-1", "job-blank", bad_agent, "", [])  # type: ignore[arg-type]
            self.assertIsInstance(ctx.exception, AafError)
            self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Even if a blank-agent ticket was signed directly with the run key, verify_lease refuses it (no silent success).
        unsigned_blank = LeaseTicket(
            run_id="run-1",
            job_id="job-forged-blank",
            agent_id="",
            charter_hash="",
            write_scopes=[],
            issued_at=self.clock(),
            expires_at=self.clock() + 60.0,
        )
        blank_sig = self.key.sign(unsigned_blank.payload_bytes())
        signed_blank = dataclasses.replace(unsigned_blank, signature=blank_sig)
        with self.assertRaises(SecurityError) as blank_ver_ctx:
            LeaseManager(self.key, clock=self.clock).verify_lease(signed_blank, "", "job-forged-blank")
        self.assertEqual(blank_ver_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Foreign agent or whitespace variation is refused on verify & heartbeat without consuming the valid lease.
        valid = mgr.mint_lease("run-1", "job-id", "system-architect-agent", "", ["architecture/**"])
        for intruder in ("", "   ", "foreign-agent", "system-architect-agent "):
            with self.assertRaises(SecurityError, msg=f"intruder={intruder!r}") as id_ctx:
                self._durable().verify_lease(valid, intruder, "job-id")
            self.assertEqual(id_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
            with self.assertRaises(SecurityError, msg=f"intruder={intruder!r}") as hb_id_ctx:
                self._durable().heartbeat(valid, claimed_agent_id=intruder)
            self.assertEqual(hb_id_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        self._durable().verify_lease(valid, "system-architect-agent", "job-id")

    def test_shell_pid_never_identifies_or_overrides_worker(self) -> None:
        mgr = self._durable()
        pid = os.getpid()
        pid_candidates: list[object] = [
            pid,
            str(pid),
            f"pid:{pid}",
            f"PID={pid}",
            f"shell_pid:{pid}",
            f"shell-pid-{pid}",
            f"ppid:{pid}",
        ]
        for candidate in pid_candidates:
            with self.assertRaises(SecurityError, msg=f"candidate={candidate!r}") as mint_ctx:
                mgr.mint_lease("run-1", "job-pid", candidate, "", [])  # type: ignore[arg-type]
            self.assertEqual(mint_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

            if isinstance(candidate, str):
                forged_pid_ticket = LeaseTicket(
                    run_id="run-1",
                    job_id="job-pid-verify",
                    agent_id=candidate,
                    charter_hash="",
                    write_scopes=[],
                    issued_at=self.clock(),
                    expires_at=self.clock() + 120.0,
                )
                forged_pid_ticket = dataclasses.replace(
                    forged_pid_ticket, signature=self.key.sign(forged_pid_ticket.payload_bytes())
                )
                with self.assertRaises(SecurityError, msg=f"candidate={candidate!r}") as ver_ctx:
                    mgr.verify_lease(forged_pid_ticket, candidate, "job-pid-verify")
                self.assertEqual(ver_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # RoleAuthorizer also denies shell PIDs as caller role.
        authz = RoleAuthorizer(REPO_ROOT / "contracts")
        with self.assertRaises(SecurityError) as role_ctx:
            authz.authorize("architect_job_complete", str(pid))
        self.assertEqual(role_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Legitimate worker identity succeeds across changing OS process PIDs.
        with mock.patch("os.getpid", return_value=11111):
            ticket = mgr.mint_lease("run-1", "job-cross-pid", "system-architect-agent", "", ["architecture/**"])
        with mock.patch("os.getpid", return_value=22222):
            self._durable().verify_lease(ticket, "system-architect-agent", "job-cross-pid")

    def test_reviewer_equals_author_refused_with_role_authz(self) -> None:
        from architect_framework.application.kernel.lease_manager import assert_independent_reviewer

        authz = RoleAuthorizer(REPO_ROOT / "contracts")
        # Both are subagents at the role layer, so lease fencing must enforce reviewer != author.
        self.assertEqual(authz.authorize("architect_job_complete", "system-architect-agent"), "subagent")
        self.assertEqual(authz.authorize("architect_job_complete", "spec-critic-agent"), "subagent")
        with self.assertRaises(SecurityError):
            authz.authorize("architect_runs_control", "spec-critic-agent")

        mgr = self._durable()
        with self.assertRaises(SecurityError) as helper_ctx:
            assert_independent_reviewer("system-architect-agent", ["other-author", "System-Architect-Agent"])
        self.assertEqual(helper_ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        with self.assertRaises(SecurityError) as mint_self_ctx:
            mgr.mint_lease(
                "run-1",
                "review:critic",
                "system-architect-agent",
                "",
                [".aaf/reviews/**"],
                author_agent_id="system-architect-agent",
            )
        self.assertEqual(mint_self_ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        # Even if minted without author metadata, verify_lease refuses when reviewer == author (exact or casefold).
        review_ticket = mgr.mint_lease("run-1", "review:critic", "system-architect-agent", "", [".aaf/reviews/**"])
        with self.assertRaises(SecurityError) as ver_self_ctx:
            self._durable().verify_lease(
                review_ticket,
                "system-architect-agent",
                "review:critic",
                author_agent_ids=["domain-architect-agent", "System-Architect-Agent"],
            )
        self.assertEqual(ver_self_ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        # Independent reviewer succeeds with the same author list.
        critic_ticket = self._durable().mint_lease(
            "run-1",
            "review:critic-2",
            "spec-critic-agent",
            "",
            [".aaf/reviews/**"],
            author_agent_ids=["domain-architect-agent", "system-architect-agent"],
        )
        self._durable().verify_lease(
            critic_ticket,
            "spec-critic-agent",
            "review:critic-2",
            author_agent_ids=["domain-architect-agent", "system-architect-agent"],
        )

    def test_malformed_nan_cross_run_and_unissued_tokens_fail_closed(self) -> None:
        mgr = self._durable()

        with self.assertRaises(LeaseError) as none_ctx:
            mgr.verify_lease(None, "system-architect-agent", "job-1")
        self.assertEqual(none_ctx.exception.code, "ERR-LEASE-REQUIRED")

        for bad_ticket in ({"job_id": "job-1"}, "not-a-ticket", 12345):
            with self.assertRaises(SecurityError, msg=f"bad_ticket={bad_ticket!r}") as mal_ctx:
                mgr.verify_lease(bad_ticket, "system-architect-agent", "job-1")  # type: ignore[arg-type]
            self.assertEqual(mal_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
            with self.assertRaises(SecurityError, msg=f"bad_ticket={bad_ticket!r}") as hb_mal_ctx:
                mgr.heartbeat(bad_ticket)  # type: ignore[arg-type]
            self.assertEqual(hb_mal_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # NaN / Inf timestamps and non-list write_scopes must fail closed, never bypass expiry.
        nan_ticket = LeaseTicket(
            run_id="run-1",
            job_id="job-nan",
            agent_id="system-architect-agent",
            charter_hash="",
            write_scopes=[],
            issued_at=self.clock(),
            expires_at=float("nan"),
            signature="0" * 64,
        )
        with self.assertRaises(SecurityError) as nan_ctx:
            mgr.verify_lease(nan_ticket, "system-architect-agent", "job-nan")
        self.assertEqual(nan_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        str_scope_ticket = LeaseTicket(
            run_id="run-1",
            job_id="job-str-scope",
            agent_id="system-architect-agent",
            charter_hash="",
            write_scopes="architecture/**",  # type: ignore[arg-type]
            issued_at=self.clock(),
            expires_at=self.clock() + 60.0,
            signature="0" * 64,
        )
        with self.assertRaises(SecurityError) as scope_ctx:
            mgr.verify_lease(str_scope_ticket, "system-architect-agent", "job-str-scope")
        self.assertEqual(scope_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Empty claimed_charter_hash must NOT silently skip charter verification when ticket has a charter_hash.
        chartered = mgr.mint_lease("run-1", "job-charter", "system-architect-agent", "sha256-real", [])
        with self.assertRaises(SecurityError) as ch_ctx:
            mgr.verify_lease(chartered, "system-architect-agent", "job-charter", claimed_charter_hash="")
        self.assertEqual(ch_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Cross-run mismatch refused.
        with self.assertRaises(SecurityError) as run_ctx:
            mgr.verify_lease(chartered, "system-architect-agent", "job-charter", claimed_run_id="run-other")
        self.assertEqual(run_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Mismatched job_id refused.
        with self.assertRaises(SecurityError) as job_ctx:
            mgr.verify_lease(chartered, "system-architect-agent", "job-wrong")
        self.assertEqual(job_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Unissued manually signed ticket in an in-memory LeaseManager fails closed with ERR-LEASE-STALE.
        mem_mgr = LeaseManager(self.key, clock=self.clock)
        ghost = LeaseTicket(
            run_id="run-1",
            job_id="ghost-job",
            agent_id="system-architect-agent",
            charter_hash="",
            write_scopes=[],
            issued_at=self.clock(),
            expires_at=self.clock() + 60.0,
        )
        ghost = dataclasses.replace(ghost, signature=self.key.sign(ghost.payload_bytes()))
        with self.assertRaises(LeaseError) as ghost_ctx:
            mem_mgr.verify_lease(ghost, "system-architect-agent", "ghost-job")
        self.assertEqual(ghost_ctx.exception.code, "ERR-LEASE-STALE")

    def test_corrupt_and_tampered_lease_store_fails_closed(self) -> None:
        mgr = self._durable()
        ticket = mgr.mint_lease("run-1", "job-store", "system-architect-agent", "", ["architecture/**"])
        store = LeaseStore(self.ws, clock=self.clock)
        store_path = store.path

        corrupt_payloads = [
            '{"other": 1}',
            '{"leases": "not-a-dict"}',
            '{"leases": {"job-store": "not-a-dict"}}',
            json.dumps({"leases": {"job-store": {"status": "bypass", "signature": ticket.signature, "run_id": "run-1", "agent_id": "system-architect-agent", "issued_at": 1.0, "expires_at": 9e12}}}),
            json.dumps({"leases": {"job-store": {"status": "active", "signature": ticket.signature, "run_id": "run-1", "agent_id": "system-architect-agent", "issued_at": 1.0, "expires_at": "never"}}}),
            '{"leases": {"job-store": {"status": "active", "signature": "sig", "run_id": "run-1", "agent_id": "system-architect-agent", "issued_at": 1.0, "expires_at": NaN}}}',
            json.dumps({"leases": {"job-store": {"status": "active", "signature": ticket.signature, "run_id": "run-1", "agent_id": "", "issued_at": 1.0, "expires_at": 9e12}}}),
        ]
        for raw in corrupt_payloads:
            store_path.write_text(raw, encoding="utf-8")
            with self.assertRaises(StateCorruptError, msg=f"raw={raw[:80]}") as corrupt_ctx:
                store.consume(ticket)
            self.assertIsInstance(corrupt_ctx.exception, AafError)
            self.assertEqual(corrupt_ctx.exception.code, "ERR-STATE-CORRUPT")

        # Tampered agent_id or run_id in store entry vs ticket raises SecurityError (never silent success).
        for field, tampered_val in (("agent_id", "other-agent"), ("run_id", "other-run")):
            doc = {
                "schema_version": "aaf-lease-store/v1",
                "leases": {
                    "job-store": {
                        "signature": ticket.signature,
                        "run_id": ticket.run_id,
                        "agent_id": ticket.agent_id,
                        "attempt": 1,
                        "issued_at": ticket.issued_at,
                        "expires_at": ticket.expires_at,
                        "heartbeat_at": ticket.issued_at,
                        "status": "active",
                        field: tampered_val,
                    }
                },
            }
            store_path.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(SecurityError, msg=f"tampered={field}") as tamper_ctx:
                store.consume(ticket)
            self.assertEqual(tamper_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_mcp_job_complete_fences_foreign_pid_stale_replay_and_author(self) -> None:
        server = ArchitectMcpServer(str(self.ws), contracts_dir=REPO_ROOT / "contracts")
        server.set_role("subagent")
        page = "architecture/fencing.md"

        # 1. Missing lease -> typed SecurityError naming ERR-LEASE-REQUIRED, nothing written.
        with self.assertRaises(SecurityError) as missing_ctx:
            server.architect_job_complete(job_id="wave:fencing", agent_id="system-architect-agent", pages={page: "# bad\n"})
        self.assertIn("ERR-LEASE-REQUIRED", str(missing_ctx.exception))
        self.assertFalse((self.ws / page).exists())

        # 2. Shell PID cannot be minted as a worker identity via server.lease_manager.
        with self.assertRaises(SecurityError) as pid_ctx:
            server.lease_manager.mint_lease("run-latest", "wave:pid", f"pid:{os.getpid()}", "", ["architecture/**"])
        self.assertEqual(pid_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # 3. Re-issue via run_service.lease_for_job increments attempt; attempt 1 refused with ERR-LEASE-STALE.
        job_spec = {
            "job_id": "wave:fencing",
            "stage": "stage3",
            "target_agent": "system-architect-agent",
            "target_paths": [page],
            "write_scopes": [page, ".aaf/jobs/wave_fencing.json"],
        }
        lease1 = server.run_service.lease_for_job(job_spec)
        lease2 = server.run_service.lease_for_job(job_spec)
        with self.assertRaises(LeaseError) as stale_ctx:
            server.architect_job_complete(
                job_id="wave:fencing",
                agent_id="system-architect-agent",
                pages={page: "# stale\n"},
                lease_token=lease1,
            )
        self.assertEqual(stale_ctx.exception.code, "ERR-LEASE-STALE")
        self.assertFalse((self.ws / page).exists())

        # 4. Foreign agent_id and mismatched job_id refused with SecurityError without consuming lease2.
        with self.assertRaises(SecurityError) as foreign_ctx:
            server.architect_job_complete(
                job_id="wave:fencing",
                agent_id="foreign-worker",
                pages={page: "# foreign\n"},
                lease_token=lease2,
            )
        self.assertEqual(foreign_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        other_job_lease = mint_lease_token(server, job_id="wave:other", agent_id="system-architect-agent", scopes=["architecture/**"])
        with self.assertRaises(SecurityError) as mismatch_ctx:
            server.architect_job_complete(
                job_id="wave:fencing",
                agent_id="system-architect-agent",
                pages={page: "# wrong job\n"},
                lease_token=other_job_lease,
            )
        self.assertEqual(mismatch_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # 5. Legitimate completion with lease2 succeeds once; replay is refused with ERR-LEASE-REPLAY.
        accepted = server.architect_job_complete(
            job_id="wave:fencing",
            agent_id="system-architect-agent",
            pages={page: "# fenced\n"},
            lease_token=lease2,
        )
        self.assertEqual(accepted["status"], "ACCEPTED")
        with self.assertRaises(LeaseError) as replay_ctx:
            server.architect_job_complete(
                job_id="wave:fencing",
                agent_id="system-architect-agent",
                pages={page: "# replayed\n"},
                lease_token=lease2,
            )
        self.assertEqual(replay_ctx.exception.code, "ERR-LEASE-REPLAY")
