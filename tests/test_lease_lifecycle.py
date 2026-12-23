"""Lease lifecycle tests covering S05.3 and P06-19 acceptance criteria."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel import lease_manager
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.kernel.lease_store import LEASE_MAX_TOTAL_S, LEASE_TTL_S, LeaseStore
from architect_framework.application.stages.repair_impact import record_page_lineage
from architect_framework.domain.errors import LeaseError, SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parents[1]


class _Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class LeaseLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()
        app_ports.bind_ports(contract_repo=ContractRepository(REPO_ROOT))
        self.key = KeyProvider.get_run_key()
        self.clock = _Clock()

    def _durable_manager(self) -> LeaseManager:
        store = LeaseStore(self.ws, clock=self.clock)
        return LeaseManager(self.key, store=store, clock=self.clock)

    def test_err_lease_required_on_missing_ticket(self) -> None:
        mgr = self._durable_manager()
        with self.assertRaises(LeaseError) as verify_ctx:
            mgr.verify_lease(None, claimed_agent_id="worker-1", claimed_job_id="job-1")
        self.assertEqual(verify_ctx.exception.code, "ERR-LEASE-REQUIRED")

        with self.assertRaises(LeaseError) as hb_ctx:
            mgr.heartbeat(None)
        self.assertEqual(hb_ctx.exception.code, "ERR-LEASE-REQUIRED")

        store = LeaseStore(self.ws, clock=self.clock)
        with self.assertRaises(LeaseError) as store_ctx:
            store.consume(None)
        self.assertEqual(store_ctx.exception.code, "ERR-LEASE-REQUIRED")

        # Worker identity mismatch refuses without consuming the valid lease (S05.3).
        valid = mgr.mint_lease("run-1", "job-id-check", "worker-expected", "", ["architecture/**"])
        with self.assertRaises(SecurityError) as id_ctx:
            mgr.verify_lease(valid, claimed_agent_id="worker-impostor", claimed_job_id="job-id-check")
        self.assertEqual(id_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        mgr.verify_lease(valid, claimed_agent_id="worker-expected", claimed_job_id="job-id-check")

        server = ArchitectMcpServer(str(self.ws), contracts_dir=REPO_ROOT / "contracts")
        server.set_role("subagent")
        with self.assertRaises(SecurityError) as mcp_ctx:
            server.architect_job_complete(
                job_id="job-unleased",
                agent_id="worker-1",
                pages={"architecture/unleased.md": "# Missing lease\n"},
            )
        self.assertIn("ERR-LEASE-REQUIRED", str(mcp_ctx.exception))
        self.assertFalse((self.ws / "architecture" / "unleased.md").exists())

    def test_err_lease_expired_on_ttl_and_revoke(self) -> None:
        # In-memory manager uses LEASE_TTL_S (600s) by default, not legacy 240s.
        mem_mgr = LeaseManager(self.key, clock=self.clock)
        mem_ticket = mem_mgr.mint_lease("run-1", "job-mem", "worker-1", "", ["architecture/**"])
        self.clock.now += float(LEASE_TTL_S) - 10.0
        mem_mgr.verify_lease(mem_ticket, claimed_agent_id="worker-1", claimed_job_id="job-mem")

        mem_expiring = mem_mgr.mint_lease("run-1", "job-mem-exp", "worker-1", "", ["architecture/**"])
        self.clock.now += float(LEASE_TTL_S) + 1.0
        with self.assertRaises(LeaseError) as mem_ctx:
            mem_mgr.verify_lease(mem_expiring, claimed_agent_id="worker-1", claimed_job_id="job-mem-exp")
        self.assertEqual(mem_ctx.exception.code, "ERR-LEASE-EXPIRED")

        # Re-issuing a previously revoked job clears the old revocation in memory.
        mem_mgr.revoke("job-reissue")
        reissued = mem_mgr.mint_lease("run-1", "job-reissue", "worker-1", "", ["architecture/**"])
        mem_mgr.verify_lease(reissued, claimed_agent_id="worker-1", claimed_job_id="job-reissue")

        # Durable store expiry and revocation raise ERR-LEASE-EXPIRED.
        durable = self._durable_manager()
        revoked_ticket = durable.mint_lease("run-1", "job-rev", "worker-1", "", ["architecture/**"])
        durable.revoke("job-rev")
        with self.assertRaises(LeaseError) as rev_ctx:
            self._durable_manager().verify_lease(revoked_ticket, claimed_agent_id="worker-1", claimed_job_id="job-rev")
        self.assertEqual(rev_ctx.exception.code, "ERR-LEASE-EXPIRED")

    def test_err_lease_stale_on_supersession_and_missing_store_record(self) -> None:
        # Durable supersession
        durable = self._durable_manager()
        first = durable.mint_lease("run-1", "job-1", "worker-1", "", ["architecture/**"])
        self.clock.now += 5.0
        second = durable.mint_lease("run-1", "job-1", "worker-1", "", ["architecture/**"])
        with self.assertRaises(LeaseError) as stale_ctx:
            self._durable_manager().verify_lease(first, claimed_agent_id="worker-1", claimed_job_id="job-1")
        self.assertEqual(stale_ctx.exception.code, "ERR-LEASE-STALE")
        self._durable_manager().verify_lease(second, claimed_agent_id="worker-1", claimed_job_id="job-1")

        # In-memory supersession
        mem_mgr = LeaseManager(self.key, clock=self.clock)
        old_mem = mem_mgr.mint_lease("run-1", "job-mem-stale", "worker-1", "", ["architecture/**"])
        self.clock.now += 1.0
        new_mem = mem_mgr.mint_lease("run-1", "job-mem-stale", "worker-1", "", ["architecture/**"])
        with self.assertRaises(LeaseError) as mem_stale_ctx:
            mem_mgr.verify_lease(old_mem, claimed_agent_id="worker-1", claimed_job_id="job-mem-stale")
        self.assertEqual(mem_stale_ctx.exception.code, "ERR-LEASE-STALE")
        mem_mgr.verify_lease(new_mem, claimed_agent_id="worker-1", claimed_job_id="job-mem-stale")

        # Unknown job in durable store
        unknown = durable.mint_lease("run-1", "job-gone", "worker-1", "", ["architecture/**"])
        LeaseStore(self.ws, clock=self.clock).path.unlink()
        with self.assertRaises(LeaseError) as gone_ctx:
            self._durable_manager().verify_lease(unknown, claimed_agent_id="worker-1", claimed_job_id="job-gone")
        self.assertEqual(gone_ctx.exception.code, "ERR-LEASE-STALE")

    def test_err_lease_replay_on_reused_ticket(self) -> None:
        # In-memory single-use within LEASE_TTL_S (> 240s)
        mem_mgr = LeaseManager(self.key, clock=self.clock)
        mem_ticket = mem_mgr.mint_lease("run-1", "job-mem-rep", "worker-1", "", ["architecture/**"])
        self.clock.now += 300.0
        mem_mgr.verify_lease(mem_ticket, claimed_agent_id="worker-1", claimed_job_id="job-mem-rep")
        with self.assertRaises(LeaseError) as mem_rep_ctx:
            mem_mgr.verify_lease(mem_ticket, claimed_agent_id="worker-1", claimed_job_id="job-mem-rep")
        self.assertEqual(mem_rep_ctx.exception.code, "ERR-LEASE-REPLAY")

        # Durable single-use across manager instances
        durable = self._durable_manager()
        ticket = durable.mint_lease("run-1", "job-rep", "worker-1", "", ["architecture/**"])
        self._durable_manager().verify_lease(ticket, claimed_agent_id="worker-1", claimed_job_id="job-rep")
        with self.assertRaises(LeaseError) as dur_rep_ctx:
            self._durable_manager().verify_lease(ticket, claimed_agent_id="worker-1", claimed_job_id="job-rep")
        self.assertEqual(dur_rep_ctx.exception.code, "ERR-LEASE-REPLAY")

    def test_heartbeat_extends_by_ttl_and_never_passes_lease_max_total_s(self) -> None:
        mgr = self._durable_manager()
        self.assertEqual(mgr.ttl_s, float(lease_manager.LEASE_TTL_S))
        self.assertEqual(mgr.max_total_s, float(lease_manager.LEASE_MAX_TOTAL_S))
        ticket = mgr.mint_lease("run-1", "job-hb", "worker-1", "", ["architecture/**"])
        cap = ticket.issued_at + float(LEASE_MAX_TOTAL_S)

        # Repeated heartbeats advance expiry via min(now + ttl, issued + max_total).
        for step in range(1, 8):
            self.clock.now = ticket.issued_at + step * (float(LEASE_TTL_S) - 100.0)
            new_expiry = self._durable_manager().heartbeat(ticket)
            expected = min(self.clock.now + float(LEASE_TTL_S), cap)
            self.assertEqual(new_expiry, expected)
            self.assertLessEqual(new_expiry, cap)

        # Even at the cap boundary, heartbeat never exceeds issued + LEASE_MAX_TOTAL_S.
        self.clock.now = cap
        at_cap = self._durable_manager().heartbeat(ticket)
        self.assertEqual(at_cap, cap)

        # Past the hard cap, heartbeat and verify fail with ERR-LEASE-EXPIRED.
        self.clock.now = cap + 1.0
        with self.assertRaises(LeaseError) as hb_exp_ctx:
            self._durable_manager().heartbeat(ticket)
        self.assertEqual(hb_exp_ctx.exception.code, "ERR-LEASE-EXPIRED")
        with self.assertRaises(LeaseError) as ver_exp_ctx:
            self._durable_manager().verify_lease(ticket, claimed_agent_id="worker-1", claimed_job_id="job-hb")
        self.assertEqual(ver_exp_ctx.exception.code, "ERR-LEASE-EXPIRED")

        # Even if minted with a duration above LEASE_MAX_TOTAL_S, heartbeat clamps to the hard cap.
        oversized = self._durable_manager().mint_lease(
            "run-1",
            "job-oversized",
            "worker-1",
            "",
            ["architecture/**"],
            duration_seconds=float(LEASE_MAX_TOTAL_S) + 1200.0,
        )
        clamped = self._durable_manager().heartbeat(oversized)
        self.assertLessEqual(clamped, oversized.issued_at + float(LEASE_MAX_TOTAL_S))

    def test_revoke_on_stop_abort_and_reopen(self) -> None:
        for action in ("stop", "abort"):
            with tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp).resolve()
                server = ArchitectMcpServer(str(ws), contracts_dir=REPO_ROOT / "contracts", harness="dsh")
                server.architect_run_start(goal="lease lifecycle test")
                ticket = server.lease_manager.mint_lease(
                    "run-1", f"job-{action}", "worker-1", "", ["architecture/**"]
                )
                res = server.architect_runs_control(action=action)
                self.assertEqual(res["state"], "STOPPED_BY_USER")
                self.assertGreaterEqual(res["leases_revoked"], 1)
                with self.assertRaises(LeaseError) as ctx:
                    server.lease_manager.verify_lease(ticket, claimed_agent_id="worker-1", claimed_job_id=f"job-{action}")
                self.assertEqual(ctx.exception.code, "ERR-LEASE-EXPIRED")

        # Reopen revokes active leases too.
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            (ws / ".aaf" / "reviews").mkdir(parents=True)
            (ws / "docs").mkdir()
            (ws / "architecture").mkdir()
            (ws / "docs" / "a.md").write_text("source a\n", encoding="utf-8")
            (ws / "architecture" / "a.md").write_text("# a\n", encoding="utf-8")
            (ws / ".aaf" / "tree-preview.json").write_text(
                json.dumps({"digest": "plan-1", "nodes": [{"path": "architecture/a.md", "context": "a"}]}),
                encoding="utf-8",
            )
            digest = hashlib.sha256(b"must").hexdigest()
            (ws / ".aaf" / "canonical-architecture-ledger.json").write_text(
                json.dumps(
                    {
                        "normative_clauses": [
                            {
                                "clause_id": "FR-A",
                                "context_slug": "a",
                                "summary": "FR-A must",
                                "anchors": [{"file": "docs/a.md", "sha256": digest}],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            record_page_lineage(ws)
            (ws / "architecture" / "a.md").write_text("# a edited\n", encoding="utf-8")

            server = ArchitectMcpServer(str(ws), contracts_dir=REPO_ROOT / "contracts")
            ticket = server.lease_manager.mint_lease("run-1", "job-reopen", "worker-1", "", ["architecture/**"])
            res = server.architect_runs_control(action="reopen")
            self.assertEqual(res["reopened"], ["architecture/a.md"])
            self.assertGreaterEqual(res["leases_revoked"], 1)
            with self.assertRaises(LeaseError) as ctx:
                server.lease_manager.verify_lease(ticket, claimed_agent_id="worker-1", claimed_job_id="job-reopen")
            self.assertEqual(ctx.exception.code, "ERR-LEASE-EXPIRED")
