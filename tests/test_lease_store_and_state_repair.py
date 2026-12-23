"""Durable leases and explicit repair of corrupt runtime state (tasks M4-01, M4-07; CON-06, CODE-02)."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.atomic_commit import load_receipt
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager, LeaseTicket
from architect_framework.application.kernel.lease_store import LEASE_MAX_TOTAL_S, LEASE_TTL_S, LeaseStore
from architect_framework.application.kernel.state_repair import read_state_json, repair_runtime_state
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import AafError, LeaseError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.cli.main import main
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parent.parent
POLICY = {"lease_ttl_s": LEASE_TTL_S, "lease_max_total_s": LEASE_MAX_TOTAL_S}
TRUNCATED = b'{"truncated": '


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class LeaseBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        app_ports.bind_ports(contract_repo=ContractRepository(ROOT))
        self.key = KeyProvider.get_run_key()
        self.clock = Clock()

    def manager(self) -> LeaseManager:
        """A fresh manager and store over the same workspace file: what a restarted process has."""
        return LeaseManager(self.key, store=LeaseStore(self.ws, clock=self.clock), clock=self.clock)

    def mint(self, mgr: LeaseManager, job: str = "job-1") -> LeaseTicket:
        return mgr.mint_lease("run-1", job, "worker", "", ["architecture/**"])

    def verify(self, mgr: LeaseManager, ticket: LeaseTicket) -> None:
        mgr.verify_lease(ticket, ticket.agent_id, ticket.job_id)


class DurableLeaseTests(LeaseBase):
    def test_lease_is_persisted_under_the_layout_path_and_survives_restart(self) -> None:
        ticket = self.mint(self.manager())
        self.assertTrue(layout_for(self.ws).path("lease_store").is_file())
        self.verify(self.manager(), ticket)

    def test_consumed_lease_cannot_replay_after_restart(self) -> None:
        ticket = self.mint(self.manager())
        self.verify(self.manager(), ticket)
        with self.assertRaises(LeaseError) as caught:
            self.verify(self.manager(), ticket)
        self.assertEqual(caught.exception.code, "ERR-LEASE-REPLAY")

    def test_lifetime_comes_from_the_pipeline_policy(self) -> None:
        ticket = self.mint(self.manager())
        self.assertEqual(ticket.expires_at - ticket.issued_at, float(POLICY["lease_ttl_s"]))

    def test_expired_lease_is_refused_with_a_recovery_message(self) -> None:
        ticket = self.mint(self.manager())
        self.clock.now += POLICY["lease_ttl_s"] + 1
        with self.assertRaises(LeaseError) as caught:
            self.verify(self.manager(), ticket)
        self.assertEqual(caught.exception.code, "ERR-LEASE-EXPIRED")
        self.assertIn("request a new lease", caught.exception.message.lower())

    def test_heartbeat_extends_expiry_across_restart_up_to_the_cap(self) -> None:
        ticket = self.mint(self.manager())
        self.clock.now += POLICY["lease_ttl_s"] - 10
        self.manager().heartbeat(ticket)
        self.clock.now += 20  # past the original expiry, inside the extended one
        self.verify(self.manager(), ticket)
        other = self.mint(self.manager(), "job-2")
        self.clock.now = other.issued_at + POLICY["lease_max_total_s"] + 1
        with self.assertRaises(LeaseError):
            self.manager().heartbeat(other)

    def test_revocation_survives_restart(self) -> None:
        first = self.manager()
        ticket = self.mint(first)
        first.revoke("job-1")
        with self.assertRaises(LeaseError) as caught:
            self.verify(self.manager(), ticket)
        self.assertEqual(caught.exception.code, "ERR-LEASE-EXPIRED")
        self.assertIn("revoked", caught.exception.message)

    def test_revoke_all_survives_restart(self) -> None:
        first = self.manager()
        tickets = [self.mint(first, f"job-{n}") for n in range(3)]
        self.assertEqual(first.revoke_all(), 3)
        restarted = self.manager()
        self.assertEqual(restarted.active_lease_count(), 0)
        for ticket in tickets:
            with self.assertRaises(LeaseError):
                self.verify(restarted, ticket)

    def test_superseded_lease_from_a_stale_worker_is_refused(self) -> None:
        stale = self.mint(self.manager())
        self.clock.now += 5
        self.mint(self.manager())  # the job was dispatched again
        with self.assertRaises(LeaseError) as caught:
            self.verify(self.manager(), stale)
        self.assertEqual(caught.exception.code, "ERR-LEASE-STALE")
        self.assertIn("request a new lease", caught.exception.message.lower())

    def test_unknown_lease_is_refused_when_a_store_is_attached(self) -> None:
        ticket = self.mint(self.manager())
        layout_for(self.ws).path("lease_store").unlink()
        with self.assertRaises(LeaseError) as caught:
            self.verify(self.manager(), ticket)
        self.assertEqual(caught.exception.code, "ERR-LEASE-STALE")

    def test_a_manager_without_a_store_keeps_the_in_memory_behaviour(self) -> None:
        mgr = LeaseManager(self.key)
        ticket = self.mint(mgr)
        self.verify(mgr, ticket)
        self.assertFalse(layout_for(self.ws).path("lease_store").exists())

    def test_the_server_persists_its_leases_in_the_workspace(self) -> None:
        server = ArchitectMcpServer(str(self.ws))
        server.lease_manager.mint_lease("run-1", "job-1", "worker", "", [])
        self.assertTrue(layout_for(self.ws).path("lease_store").is_file())
        restarted = ArchitectMcpServer(str(self.ws))
        self.assertEqual(restarted.lease_manager.active_lease_count(), 1)
        server.lease_manager.revoke_all()
        self.assertEqual(ArchitectMcpServer(str(self.ws)).lease_manager.active_lease_count(), 0)


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CorruptStateTests(LeaseBase):
    def aaf(self, key: str) -> Path:
        return layout_for(self.ws).path(key)

    def corrupt(self, path: Path) -> bytes:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(TRUNCATED)
        return TRUNCATED

    def quarantined(self, path: Path) -> list[Path]:
        q_root = layout_for(self.ws).aaf_dir / "quarantine"
        return sorted(q_root.rglob(path.name)) if q_root.is_dir() else []

    def test_corrupt_lease_file_is_a_typed_error_with_a_recovery_command(self) -> None:
        self.mint(self.manager())
        self.corrupt(self.aaf("lease_store"))
        with self.assertRaises(AafError) as caught:
            LeaseStore(self.ws, clock=self.clock).active_count()
        self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")
        self.assertIn("repair", caught.exception.message)

    def test_corrupt_execution_record_is_a_typed_error(self) -> None:
        self.corrupt(self.aaf("stage_execution"))
        with self.assertRaises(AafError) as caught:
            read_state_json(self.aaf("stage_execution"), "execution_record")
        self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")
        self.assertEqual(caught.exception.details["kind"], "execution_record")

    def test_corrupt_receipt_is_a_typed_error_not_a_missing_receipt(self) -> None:
        digest = hashlib.sha256(b"k1").hexdigest()[:16]
        self.corrupt(self.aaf("receipts_dir") / f"{digest}.json")
        with self.assertRaises(AafError) as caught:
            load_receipt(self.ws, "k1")
        self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")

    def test_a_missing_file_is_not_corruption(self) -> None:
        self.assertIsNone(read_state_json(self.aaf("stage_execution"), "execution_record"))

    def test_repair_quarantines_every_kind_and_never_deletes(self) -> None:
        paths = {
            "run_state": self.aaf("run_fsm_state"),
            "execution_record": self.aaf("stage_execution"),
            "lease_store": self.aaf("lease_store"),
            "receipt": self.aaf("receipts_dir") / "0123456789abcdef.json",
        }
        before = {kind: self.corrupt(path) for kind, path in paths.items()}
        report = repair_runtime_state(self.ws, clock=self.clock)
        self.assertEqual(sorted(item["kind"] for item in report["quarantined"]), sorted(paths))
        for kind, path in paths.items():
            self.assertFalse(path.exists(), kind)
            copies = self.quarantined(path)
            self.assertEqual(len(copies), 1, kind)
            self.assertEqual(copies[0].read_bytes(), before[kind], kind)
        self.assertIn("lease_store", {item["kind"] for item in report["rebuilt"]})

    def test_repair_leaves_healthy_state_alone(self) -> None:
        ticket = self.mint(self.manager())
        report = repair_runtime_state(self.ws, clock=self.clock)
        self.assertEqual((report["quarantined"], report["rebuilt"]), ([], []))
        self.verify(self.manager(), ticket)

    def test_after_repair_the_old_leases_are_stale_and_new_ones_work(self) -> None:
        ticket = self.mint(self.manager())
        self.corrupt(self.aaf("lease_store"))
        repair_runtime_state(self.ws, clock=self.clock)
        with self.assertRaises(LeaseError) as caught:
            self.verify(self.manager(), ticket)
        self.assertEqual(caught.exception.code, "ERR-LEASE-STALE")
        fresh = self.mint(self.manager())
        self.verify(self.manager(), fresh)

    def test_repair_twice_keeps_both_quarantined_copies(self) -> None:
        path = self.aaf("stage_execution")
        self.corrupt(path)
        repair_runtime_state(self.ws, clock=self.clock)
        self.corrupt(path)
        repair_runtime_state(self.ws, clock=self.clock)
        self.assertEqual(len(self.quarantined(path)), 2)

    def test_the_command_line_blocks_on_corrupt_run_state_and_repair_unblocks_it(self) -> None:
        code, _, _ = run_cli("--workspace", str(self.ws), "start", "--harness", "dsh", "--goal", "document it")
        self.assertEqual(code, 0)
        self.corrupt(self.aaf("run_fsm_state"))
        code, out, _ = run_cli("--workspace", str(self.ws), "observe")
        failure = json.loads(out)
        self.assertEqual((code, failure["code"]), (1, "ERR-STATE-CORRUPT"))
        self.assertEqual(failure["recovery"]["next_command"]["cli"], "architect-cli repair")
        code, out, _ = run_cli("--workspace", str(self.ws), "repair")
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([item["kind"] for item in report["quarantined"]], ["run_state"])
        code, _, _ = run_cli("--workspace", str(self.ws), "observe")
        self.assertEqual(code, 0)

    def test_the_catalog_names_the_repair_command_for_the_new_code(self) -> None:
        catalog = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]
        for code in ("ERR-STATE-CORRUPT", "ERR-STATE-TAMPERED", "ERR-LEASE-STALE", "ERR-LEASE-EXPIRED"):
            self.assertTrue(catalog[code].get("recovery", {}).get("cli"), code)
        self.assertEqual(catalog["ERR-STATE-CORRUPT"]["recovery"]["cli"], "architect-cli repair")


if __name__ == "__main__":
    unittest.main()
