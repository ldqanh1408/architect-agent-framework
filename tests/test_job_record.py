"""P06-18: S05.2 job record schema, attempt increments on re-issue, and ERR-LEASE-STALE on old attempts."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import jsonschema

from architect_framework.domain.errors import LeaseError, SchemaError, SecurityError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.test_stage1_audit_flow import ORDERS

ROOT = Path(__file__).resolve().parents[1]
SURFACE_SCHEMA_PATH = ROOT / "contracts" / "schemas" / "run-surface.schema.json"
S05_2_FIELDS = {
    "job_id",
    "kind",
    "stage",
    "run_id",
    "attempt",
    "agent_id",
    "owner_skill",
    "frame_digest",
    "inputs",
    "source_snapshot_sha256",
    "target_paths",
    "write_scopes",
    "lease",
    "status",
}
S05_2_OPTIONAL_FIELDS = {"host_dispatch_id", "result_ref", "idempotency_key"}


def _job_validator() -> jsonschema.Draft202012Validator:
    surface = json.loads(SURFACE_SCHEMA_PATH.read_text(encoding="utf-8"))
    assert "job_record" in surface.get("$defs", {}), "run-surface.schema.json must define $defs.job_record"
    return jsonschema.Draft202012Validator({"$ref": "#/$defs/job_record", "$defs": surface["$defs"]})


def _make_orders_workspace(tmp_dir: str) -> Path:
    ws = Path(tmp_dir) / "orders"
    (ws / "docs").mkdir(parents=True)
    (ws / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return ws


class JobRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-job-record-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = _make_orders_workspace(self._tmp.name)

    def test_job_file_has_all_s05_2_fields_and_validates_against_schema(self) -> None:
        from architect_framework.application.stages.stage3_envelope import validate_job_record

        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts", harness="dsh")
        started = server.architect_run_start(goal="Document orders")
        self.assertEqual(started["action"]["action"], "DISPATCH")
        self.assertEqual(started["action"]["job_id"], "decide:DP-01")

        job_file = self.ws / ".aaf" / "jobs" / "decide_DP-01.json"
        self.assertTrue(job_file.is_file(), f"missing S05.2 job file at {job_file}")
        record = json.loads(job_file.read_text(encoding="utf-8"))

        self.assertTrue(S05_2_FIELDS.issubset(record.keys()), f"missing S05.2 fields: {S05_2_FIELDS - set(record)}")
        self.assertEqual(record["job_id"], "decide:DP-01")
        self.assertEqual(record["kind"], "decide")
        self.assertEqual(record["stage"], "stage0")
        self.assertEqual(record["attempt"], 1)
        self.assertEqual(record["status"], "LEASED")
        self.assertEqual(record["agent_id"], started["action"]["target_agent"])
        self.assertTrue(record["owner_skill"])
        self.assertIsInstance(record["inputs"], list)
        self.assertTrue(record["inputs"], "expected inputs[{path, sha256}] entries")
        for item in record["inputs"]:
            self.assertIn("path", item)
            self.assertIn("sha256", item)
            self.assertEqual(len(item["sha256"]), 64)
        self.assertTrue(record["source_snapshot_sha256"])
        self.assertEqual(record["lease"]["token_id"], started["action"]["lease"]["signature"])
        self.assertEqual(record["lease"]["issued_at"], started["action"]["lease"]["issued_at"])
        self.assertEqual(record["lease"]["expires_at"], started["action"]["lease"]["expires_at"])
        for opt in S05_2_OPTIONAL_FIELDS:
            self.assertIn(opt, record)

        validator = _job_validator()
        validator.validate(record)
        validate_job_record(record, contracts_repo=server.contracts_repo)

        # Also verify a Stage 3 wave job carries non-empty target_paths and frame_digest
        wave_lease = server.run_service.lease_for_job(
            {
                "job_id": "wave:batch_1",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "write_scopes": ["architecture/overview.md", ".aaf/jobs/wave_batch_1.json"],
                "input": {"pages": ["architecture/overview.md"], "facts": ".aaf/source-facts.json"},
            }
        )
        wave_record = json.loads((self.ws / ".aaf" / "jobs" / "wave_batch_1.json").read_text(encoding="utf-8"))
        self.assertEqual(wave_record["kind"], "wave")
        self.assertEqual(wave_record["target_paths"], ["architecture/overview.md"])
        self.assertEqual(wave_record["lease"]["token_id"], wave_lease["signature"])
        self.assertTrue(wave_record["frame_digest"])
        validator.validate(wave_record)
        validate_job_record(wave_record, contracts_repo=server.contracts_repo)

    def test_schema_rejects_missing_s05_2_fields_and_invalid_status_or_attempt(self) -> None:
        from architect_framework.application.stages.stage3_envelope import validate_job_record

        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts", harness="dsh")
        server.run_service.lease_for_job(
            {
                "job_id": "wave:batch_1",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "write_scopes": ["architecture/overview.md", ".aaf/jobs/wave_batch_1.json"],
                "input": {"pages": ["architecture/overview.md"]},
            }
        )
        record = json.loads((self.ws / ".aaf" / "jobs" / "wave_batch_1.json").read_text(encoding="utf-8"))
        validator = _job_validator()
        validator.validate(record)

        for required_key in (
            "kind",
            "attempt",
            "owner_skill",
            "frame_digest",
            "inputs",
            "source_snapshot_sha256",
            "target_paths",
            "lease",
        ):
            broken = dict(record)
            del broken[required_key]
            self.assertTrue(list(validator.iter_errors(broken)), f"schema allowed missing {required_key}")
            with self.assertRaises(SchemaError):
                validate_job_record(broken, contracts_repo=server.contracts_repo)

        bad_status = {**record, "status": "RUNNING"}
        self.assertTrue(list(validator.iter_errors(bad_status)))
        with self.assertRaises(SchemaError):
            validate_job_record(bad_status, contracts_repo=server.contracts_repo)

        bad_attempt = {**record, "attempt": 0}
        self.assertTrue(list(validator.iter_errors(bad_attempt)))
        with self.assertRaises(SchemaError):
            validate_job_record(bad_attempt, contracts_repo=server.contracts_repo)

    def test_reissue_increments_attempt_and_old_attempt_refused_with_err_lease_stale(self) -> None:
        from architect_framework.application.stages.stage3_envelope import verify_job_attempt
        from tests.e2e.test_decision_ladder_flow import verdict_worker

        server1 = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts", harness="dsh")
        started = server1.architect_run_start(goal="Document orders")
        action1 = started["action"]
        lease1 = action1["lease"]
        job_file = self.ws / ".aaf" / "jobs" / "decide_DP-01.json"
        rec1 = json.loads(job_file.read_text(encoding="utf-8"))
        self.assertEqual(rec1["attempt"], 1)

        # Re-issue the same logical job after a fresh server restart before completion
        server2 = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts", harness="dsh")
        job_spec = {
            "job_id": action1["job_id"],
            "stage": action1["stage"],
            "target_agent": action1["target_agent"],
            "prompt": action1["subagent_prompt"],
            "write_scopes": action1["write_scopes"],
            "input": action1["details"]["input"],
        }
        lease2 = server2.run_service.lease_for_job(job_spec)
        rec2 = json.loads(job_file.read_text(encoding="utf-8"))
        self.assertEqual(rec2["attempt"], 2)
        self.assertNotEqual(lease2["signature"], lease1["signature"])
        self.assertEqual(rec2["lease"]["token_id"], lease2["signature"])
        _job_validator().validate(rec2)

        # Re-issue a third time in the same process
        lease3 = server2.run_service.lease_for_job(job_spec)
        rec3 = json.loads(job_file.read_text(encoding="utf-8"))
        self.assertEqual(rec3["attempt"], 3)
        self.assertEqual(rec3["lease"]["token_id"], lease3["signature"])

        # Completing an old attempt (attempt 1 or attempt 2) must be refused with ERR-LEASE-STALE
        payload = verdict_worker()(action1, self.ws).payload
        for stale_lease in (lease1, lease2):
            with self.assertRaises(LeaseError) as ctx:
                verify_job_attempt(self.ws, action1["job_id"], stale_lease)
            self.assertEqual(ctx.exception.code, "ERR-LEASE-STALE")

            with self.assertRaises(LeaseError) as ctx2:
                server2.architect_job_complete(
                    job_id=action1["job_id"],
                    agent_id=stale_lease["agent_id"],
                    payload=payload,
                    lease_token=stale_lease,
                )
            self.assertEqual(ctx2.exception.code, "ERR-LEASE-STALE")

        # Current attempt (attempt 3) succeeds
        verify_job_attempt(self.ws, action1["job_id"], lease3)
        accepted = server2.architect_job_complete(
            job_id=action1["job_id"],
            agent_id=lease3["agent_id"],
            payload=payload,
            lease_token=lease3,
        )
        self.assertEqual(accepted["status"], "ACCEPTED")

    def test_corrupt_job_file_fails_closed_and_unsafe_job_id_rejected(self) -> None:
        from architect_framework.application.stages.stage3_envelope import safe_job_name

        with self.assertRaises(SecurityError) as sec_ctx:
            safe_job_name("../escape")
        self.assertEqual(sec_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts", harness="dsh")
        job_file = self.ws / ".aaf" / "jobs" / "decide_DP-01.json"
        job_file.parent.mkdir(parents=True, exist_ok=True)
        job_file.write_text("{corrupt json", encoding="utf-8")

        with self.assertRaises(SchemaError) as err_ctx:
            server.run_service.lease_for_job(
                {
                    "job_id": "decide:DP-01",
                    "stage": "stage0",
                    "target_agent": "spec-critic-agent",
                    "write_scopes": [".aaf/jobs/decide_DP-01.json"],
                }
            )
        self.assertEqual(err_ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
