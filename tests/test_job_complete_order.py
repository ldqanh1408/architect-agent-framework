"""P06-24: SPEC_05 S05.5 10-step validation order and idempotency for architect_job_complete."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

import jsonschema

from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LEASE_MAX_TOTAL_S, LeaseManager
from architect_framework.application.kernel.lease_store import LeaseStore
from architect_framework.application.stages.repair_impact import reopen_pages
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, PipelineError, SecurityError, StateCorruptError
from architect_framework.interfaces.mcp.http_limits import MAX_CALL_BYTES, MAX_PAGE_BYTES, MAX_PAGES_PER_CALL
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.critic_support import project_at_stage4
from tests.e2e.critic_worker import critic_worker
from tests.e2e.host_driver import ToolError
from tests.lease_test_support import mint_lease_token

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC_KEY = "api_key='" + ("ab12cd34" * 5) + "'"
SURFACE_SCHEMA = json.loads((REPO_ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
ENVELOPE_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/action_envelope", "$defs": SURFACE_SCHEMA["$defs"]}
)


def _snapshot(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if "/__pycache__/" in rel or rel.endswith(".pyc"):
            continue
        out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _setup_leased_wave(
    ws: Path,
    *,
    job_id: str = "wave:batch_1",
    agent_id: str = "system-architect-agent",
    targets: tuple[str, ...] = ("architecture/overview.md",),
) -> tuple[ArchitectMcpServer, dict[str, Any]]:
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "spec.md").write_text("# Spec\n\nSystem context.\n", encoding="utf-8")
    server = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts")
    safe = job_id.replace(":", "_")
    lease = server.run_service.lease_for_job(
        {
            "job_id": job_id,
            "kind": "wave",
            "stage": "stage3",
            "target_agent": agent_id,
            "target_paths": list(targets),
            "write_scopes": [*targets, f".aaf/jobs/{safe}.json"],
            "input": {"pages": list(targets)},
        }
    )
    return server, lease


class TestJobCompleteValidationOrder(unittest.TestCase):
    """AC1: Steps 1..10 stop at the first failing step with zero workspace/state/lease/revision/job writes."""

    def setUp(self) -> None:
        KeyProvider.reset()
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p06-24-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()

    def _leases(self) -> dict[str, Any]:
        return _read_json(layout_for(self.ws).path("lease_store"))["leases"]

    def _job(self, safe_name: str = "wave_batch_1") -> dict[str, Any]:
        return _read_json(layout_for(self.ws).path("job_file", name=safe_name))

    def test_step01_role_checked_first_before_job_lease_path_size_secret(self) -> None:
        server, _ = _setup_leased_wave(self.ws)
        before = _snapshot(self.ws)
        untrusted = ArchitectMcpServer(
            self.ws,
            contracts_dir=REPO_ROOT / "contracts",
            stage_execution_authority=False,
            caller_role="user",
        )
        with self.assertRaises(SecurityError) as ctx:
            untrusted.architect_job_complete(
                job_id="missing:job",
                agent_id="wrong-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=None,
                idempotency_key="step1-key",
            )
        self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertIn("role", str(ctx.exception).lower())
        self.assertEqual(_snapshot(self.ws), before)

    def test_step02_job_exists_current_run_and_leased_before_idempotency_or_lease(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        layout = layout_for(self.ws)

        # (a) Missing job during active run fails Step 2 before Step 4 (lease=None) / Step 6 / Step 7 / Step 8.
        before_missing = _snapshot(self.ws)
        with self.assertRaises(PipelineError) as missing_ctx:
            server.architect_job_complete(
                job_id="wave:nonexistent",
                agent_id="wrong-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=None,
            )
        self.assertEqual(missing_ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")
        self.assertEqual(_snapshot(self.ws), before_missing)

        # (b) Wrong run_id in job record fails Step 2 before Step 4 / Step 6 / Step 7 / Step 8.
        job_path = layout.path("job_file", name="wave_batch_1")
        record = self._job()
        wrong_run = {**record, "run_id": "run-other-workspace"}
        job_path.write_text(json.dumps(wrong_run, indent=2), encoding="utf-8")
        before_run = _snapshot(self.ws)
        with self.assertRaises(PipelineError) as run_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=None,
            )
        self.assertEqual(run_ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")
        self.assertEqual(_snapshot(self.ws), before_run)

        # (c) Non-LEASED job status (ISSUED or COMPLETED with new key) fails Step 2 before Step 4..8.
        issued = {**record, "status": "ISSUED"}
        job_path.write_text(json.dumps(issued, indent=2), encoding="utf-8")
        before_status = _snapshot(self.ws)
        with self.assertRaises(PipelineError) as status_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Valid\n"},
                lease_token=lease,
                idempotency_key="step2-issued-key",
            )
        self.assertEqual(status_ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")
        self.assertEqual(_snapshot(self.ws), before_status)

    def test_step03_idempotency_before_lease_agent_path_size_secret(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        first = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nClean page.\n"},
            lease_token=lease,
            idempotency_key="idem-step03",
        )
        before = _snapshot(self.ws)

        # Replay with the same idempotency_key AFTER lease consumption & COMPLETED status returns first receipt unchanged.
        replay = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nClean page.\n"},
            lease_token=lease,  # now consumed; Step 3 must succeed BEFORE Step 4 ERR-LEASE-REPLAY
            idempotency_key="idem-step03",
        )
        self.assertEqual(replay, first)
        self.assertEqual(_snapshot(self.ws), before)

        # Conflict: same idempotency_key with different content triggers ERR-IDEMPOTENCY-CONFLICT BEFORE Step 4..8.
        with self.assertRaises(SecurityError) as conflict_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="wrong-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=None,
                idempotency_key="idem-step03",
            )
        self.assertEqual(conflict_ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(self.ws), before)

    def test_step04_lease_checked_before_identity_path_size_secret(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        before = _snapshot(self.ws)

        # (a) Missing lease on mutating call raises ERR-LEASE-REQUIRED before Step 5..8.
        with self.assertRaises(SecurityError) as missing_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="wrong-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=None,
            )
        self.assertIn("ERR-LEASE-REQUIRED", str(missing_ctx.exception))
        self.assertEqual(_snapshot(self.ws), before)

        # (b) Forged signature triggers Step 4 before Step 5..8.
        forged = {**lease, "signature": "0" * len(lease["signature"])}
        with self.assertRaises(SecurityError) as forged_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=forged,
            )
        self.assertEqual(forged_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before)

        # (c) Expired lease triggers ERR-LEASE-EXPIRED before Step 6..8.
        expired = mint_lease_token(
            server,
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            scopes=["architecture/overview.md"],
            duration_seconds=-10,
            run_id=lease["run_id"],
        )
        # Keep job record pointing to expired token so attempt check matches token_id and hits expiry.
        job_path = layout_for(self.ws).path("job_file", name="wave_batch_1")
        job_doc = self._job()
        job_doc["attempt"] = expired["attempt"]
        job_doc["lease"] = {
            "token_id": expired["signature"],
            "issued_at": expired["issued_at"],
            "expires_at": expired["expires_at"],
        }
        job_path.write_text(json.dumps(job_doc, indent=2), encoding="utf-8")
        before_exp = _snapshot(self.ws)
        with self.assertRaises(LeaseError) as exp_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=expired,
            )
        self.assertEqual(exp_ctx.exception.code, "ERR-LEASE-EXPIRED")
        self.assertEqual(_snapshot(self.ws), before_exp)

        # (d) Stale attempt triggers ERR-LEASE-STALE before Step 6..8.
        server2, lease_attempt1 = _setup_leased_wave(self.ws / "stale_ws")
        _lease_attempt2 = server2.run_service.lease_for_job(
            {
                "job_id": "wave:batch_1",
                "kind": "wave",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "target_paths": ["architecture/overview.md"],
                "write_scopes": ["architecture/overview.md", ".aaf/jobs/wave_batch_1.json"],
            }
        )
        before_stale = _snapshot(self.ws / "stale_ws")
        with self.assertRaises(LeaseError) as stale_ctx:
            server2.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=lease_attempt1,
            )
        self.assertEqual(stale_ctx.exception.code, "ERR-LEASE-STALE")
        self.assertEqual(_snapshot(self.ws / "stale_ws"), before_stale)

    def test_step05_identity_and_review_author_before_paths_sizes_secrets(self) -> None:
        # (a) Job expects system-architect-agent; mint a valid lease for impostor-agent and update job's token_id only
        # so Step 4 lease validation succeeds and Step 5 catches agent_id != job_record.agent_id BEFORE Step 6..8.
        server, lease = _setup_leased_wave(self.ws)
        impostor_lease = mint_lease_token(
            server,
            job_id="wave:batch_1",
            agent_id="impostor-agent",
            scopes=["architecture/overview.md", ".aaf/jobs/wave_batch_1.json"],
            run_id=lease["run_id"],
            charter_hash=lease["charter_hash"],
        )
        job_path = layout_for(self.ws).path("job_file", name="wave_batch_1")
        job_doc = self._job()
        job_doc["attempt"] = impostor_lease["attempt"]
        job_doc["lease"] = {
            "token_id": impostor_lease["signature"],
            "issued_at": impostor_lease["issued_at"],
            "expires_at": impostor_lease["expires_at"],
        }
        job_path.write_text(json.dumps(job_doc, indent=2), encoding="utf-8")
        before = _snapshot(self.ws)
        with self.assertRaises(SecurityError) as id_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="impostor-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=impostor_lease,
            )
        self.assertEqual(id_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertIn("agent", str(id_ctx.exception).lower())
        self.assertEqual(self._leases()["wave:batch_1"]["status"], "active")
        self.assertEqual(_snapshot(self.ws), before)

        # (b) Review job: author agent cannot review its own authored pages (ERR-RUBBER-STAMP-DETECTED) before Step 6..8.
        driver, stage4_ws = project_at_stage4({"review": critic_worker()})
        action = driver.call("architect_run_step")["action"]
        wave_author = driver.server.stage_execution.critic.author_agent_id()
        critic_job_path = layout_for(stage4_ws).path("job_file", name="review_critic")
        critic_job = _read_json(critic_job_path)
        author_critic_lease = mint_lease_token(
            driver.server,
            job_id="review:critic",
            agent_id=wave_author,
            scopes=list(action["write_scopes"]),
            run_id=action["lease"]["run_id"],
            charter_hash=action["lease"]["charter_hash"],
        )
        critic_job["attempt"] = author_critic_lease["attempt"]
        critic_job["agent_id"] = wave_author
        critic_job["lease"]["token_id"] = author_critic_lease["signature"]
        critic_job_path.write_text(json.dumps(critic_job, indent=2), encoding="utf-8")
        before_stage4 = _snapshot(stage4_ws)
        with self.assertRaises(ToolError) as rubber_ctx:
            driver.call(
                "architect_job_complete",
                job_id="review:critic",
                agent_id=wave_author,
                payload={
                    "schema_version": "ReviewCriticResult/v1",
                    "status": "COMPLETED",
                    "verdict": "PASS",
                    "findings": [],
                    "secret": SYNTHETIC_KEY,
                    "padding": "x" * MAX_PAGE_BYTES,
                },
                lease_token=author_critic_lease,
            )
        self.assertIn("ERR-RUBBER-STAMP-DETECTED", rubber_ctx.exception.message)
        self.assertEqual(_snapshot(stage4_ws), before_stage4)

    def test_step06_paths_and_aaf_control_before_sizes_and_secrets(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        before = _snapshot(self.ws)
        oversized_secret = SYNTHETIC_KEY + ("x" * (MAX_PAGE_BYTES + 100))

        # (a) Traversal outside workspace fails assert_within_root before Step 7/8.
        with self.assertRaises(SecurityError) as esc_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"../escape.md": oversized_secret},
                lease_token=lease,
            )
        self.assertEqual(esc_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(self._leases()["wave:batch_1"]["status"], "active")
        self.assertEqual(_snapshot(self.ws), before)

        # (b) Path outside exact target_paths fails before Step 7/8 even if lease write_scopes were broader.
        broad_lease = mint_lease_token(
            server,
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            scopes=["architecture/**", ".aaf/jobs/wave_batch_1.json"],
            run_id=lease["run_id"],
            charter_hash=lease["charter_hash"],
        )
        job_path = layout_for(self.ws).path("job_file", name="wave_batch_1")
        job_doc = self._job()
        job_doc["attempt"] = broad_lease["attempt"]
        job_doc["lease"]["token_id"] = broad_lease["signature"]
        job_path.write_text(json.dumps(job_doc, indent=2), encoding="utf-8")
        before_broad = _snapshot(self.ws)
        with self.assertRaises(SecurityError) as scope_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/other.md": oversized_secret},
                lease_token=broad_lease,
            )
        self.assertEqual(scope_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before_broad)

        # (c) .aaf/ control files other than job's own result file refused even with broad write_scopes.
        aaf_lease = mint_lease_token(
            server,
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            scopes=["architecture/overview.md", ".aaf/**"],
            run_id=lease["run_id"],
            charter_hash=lease["charter_hash"],
        )
        job_doc["attempt"] = aaf_lease["attempt"]
        job_doc["target_paths"] = ["architecture/overview.md", ".aaf/leases.json"]
        job_doc["lease"]["token_id"] = aaf_lease["signature"]
        job_path.write_text(json.dumps(job_doc, indent=2), encoding="utf-8")
        before_aaf = _snapshot(self.ws)
        with self.assertRaises(SecurityError) as aaf_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={".aaf/leases.json": oversized_secret},
                lease_token=aaf_lease,
            )
        self.assertEqual(aaf_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before_aaf)

    def test_step07_sizes_checked_before_secret_scan_and_commit(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        before = _snapshot(self.ws)

        # (a) Oversized page containing a secret triggers ERR-CONTENT-TOO-LARGE (Step 7) before ERR-SECRET-IN-ARTIFACT (Step 8).
        oversized_with_secret = SYNTHETIC_KEY + ("a" * (MAX_PAGE_BYTES + 64))
        with self.assertRaises(SecurityError) as size_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": oversized_with_secret},
                lease_token=lease,
            )
        self.assertEqual(size_ctx.exception.code, "ERR-CONTENT-TOO-LARGE")
        self.assertEqual(self._leases()["wave:batch_1"]["status"], "active")
        self.assertEqual(_snapshot(self.ws), before)

        # (b) Total call bytes > MAX_CALL_BYTES triggers ERR-CONTENT-TOO-LARGE before Step 8 secret scan.
        many_targets = tuple(f"architecture/p{i}.md" for i in range(10))
        server_big, big_lease = _setup_leased_wave(self.ws / "call_bytes_ws", targets=many_targets)
        chunk = ("b" * (MAX_PAGE_BYTES - 64)) + "\n"
        pages_big = {path: chunk for path in many_targets}
        pages_big[many_targets[0]] = SYNTHETIC_KEY + chunk[:-len(SYNTHETIC_KEY)]
        self.assertGreater(sum(len(v.encode("utf-8")) for v in pages_big.values()), MAX_CALL_BYTES)
        before_big = _snapshot(self.ws / "call_bytes_ws")
        with self.assertRaises(SecurityError) as call_ctx:
            server_big.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages=pages_big,
                lease_token=big_lease,
            )
        self.assertEqual(call_ctx.exception.code, "ERR-CONTENT-TOO-LARGE")
        self.assertEqual(_snapshot(self.ws / "call_bytes_ws"), before_big)

        # (c) Page count > MAX_PAGES_PER_CALL triggers ERR-CONTENT-TOO-LARGE before Step 8.
        too_many_targets = tuple(f"architecture/n{i}.md" for i in range(MAX_PAGES_PER_CALL + 1))
        server_cnt, cnt_lease = _setup_leased_wave(self.ws / "count_ws", targets=too_many_targets)
        before_cnt = _snapshot(self.ws / "count_ws")
        with self.assertRaises(SecurityError) as cnt_ctx:
            server_cnt.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={path: SYNTHETIC_KEY for path in too_many_targets},
                lease_token=cnt_lease,
            )
        self.assertEqual(cnt_ctx.exception.code, "ERR-CONTENT-TOO-LARGE")
        self.assertEqual(_snapshot(self.ws / "count_ws"), before_cnt)

    def test_step08_secret_and_content_checks_keep_lease_and_zero_writes(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        before = _snapshot(self.ws)

        # Secret scan fails Step 8 with ERR-SECRET-IN-ARTIFACT, keeps lease active, writes nothing.
        with self.assertRaises(SecurityError) as sec_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": f"# Overview\n\nToken: {SYNTHETIC_KEY}\n"},
                lease_token=lease,
            )
        self.assertEqual(sec_ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")
        self.assertEqual(self._leases()["wave:batch_1"]["status"], "active")
        self.assertEqual(_snapshot(self.ws), before)

        # Same lease STILL works on the corrected retry (Step 8 did not burn the lease).
        ok = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nSanitized content.\n"},
            lease_token=lease,
        )
        self.assertEqual(ok["status"], "ACCEPTED")

        # Review job malformed payload also leaves lease active and writes nothing at Step 8.
        driver, stage4_ws = project_at_stage4({"review": critic_worker()})
        action = driver.call("architect_run_step")["action"]
        before_critic = _snapshot(stage4_ws)
        with self.assertRaises(ToolError):
            driver.call(
                "architect_job_complete",
                job_id="review:critic",
                agent_id=action["target_agent"],
                payload={"verdict": "MAYBE"},
                lease_token=action["lease"],
            )
        leases_stage4 = _read_json(layout_for(stage4_ws).path("lease_store"))["leases"]
        self.assertEqual(leases_stage4["review:critic"]["status"], "active")
        self.assertEqual(_snapshot(stage4_ws), before_critic)

    def test_step09_commit_revision_lease_and_job_completed(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        res = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nCommitted content.\n"},
            lease_token=lease,
            idempotency_key="step09-key",
        )
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertEqual((self.ws / "architecture" / "overview.md").read_text(encoding="utf-8"), "# Overview\n\nCommitted content.\n")

        # Revision recorded for committed page (S09.1: actor='worker' with concrete agent_id and job_id).
        revs = RevisionStore(layout_for(self.ws), lease["run_id"]).history("architecture/overview.md")
        self.assertEqual(len(revs), 1)
        self.assertEqual(revs[0].actor, "worker")
        self.assertEqual(revs[0].agent_id, "system-architect-agent")
        self.assertEqual(revs[0].job_id, "wave:batch_1")

        # Lease consumed and job marked COMPLETED while keeping valid S05.2 fields.
        self.assertEqual(self._leases()["wave:batch_1"]["status"], "used")
        job_after = self._job()
        self.assertEqual(job_after["status"], "COMPLETED")
        self.assertEqual(job_after["idempotency_key"], "step09-key")

        # Stage 4 critic PASS also records page-lineage baseline and marks review_critic COMPLETED.
        driver, stage4_ws = project_at_stage4({"review": critic_worker()})
        action = driver.call("architect_run_step")["action"]
        critic_res = driver.call(
            "architect_job_complete",
            job_id="review:critic",
            agent_id=action["target_agent"],
            payload={"schema_version": "ReviewCriticResult/v1", "status": "COMPLETED", "target_page": "architecture/", "verdict": "PASS", "findings": []},
            lease_token=action["lease"],
            idempotency_key="step09-critic-key",
        )
        self.assertEqual(critic_res["status"], "ACCEPTED")
        lineage = _read_json(layout_for(stage4_ws).path("page_lineage"))
        self.assertTrue(lineage["pages"])
        critic_job = _read_json(layout_for(stage4_ws).path("job_file", name="review_critic"))
        self.assertEqual(critic_job["status"], "COMPLETED")

    def test_step10_returns_action_envelope_with_committed_details(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        res = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nBody.\n"},
            lease_token=lease,
            idempotency_key="step10-key",
        )
        self.assertIn("envelope", res)
        envelope = res["envelope"]
        ENVELOPE_VALIDATOR.validate(envelope)
        self.assertEqual(envelope["details"]["job_id"], "wave:batch_1")
        self.assertIn("architecture/overview.md", envelope["details"]["committed_files"])
        self.assertEqual(envelope["details"]["commit_receipt_id"], res["receipt_id"])
        self.assertEqual(res["details"], envelope["details"])

    def test_step04_p09_05_worker_identity_and_max_total_s_fencing(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        before = _snapshot(self.ws)

        # Blank, whitespace, and shell-PID agent_id refused at Step 4 without touching workspace or consuming lease.
        for bad_agent in ("", "   ", f"pid:{os.getpid()}", str(os.getpid())):
            with self.subTest(bad_agent=bad_agent), self.assertRaises(SecurityError) as ctx:
                server.architect_job_complete(
                    job_id="wave:batch_1",
                    agent_id=bad_agent,
                    pages={"../escape.md": SYNTHETIC_KEY},
                    lease_token=lease,
                )
            self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
            self.assertEqual(self._leases()["wave:batch_1"]["status"], "active")
            self.assertEqual(_snapshot(self.ws), before)

        # Non-finite timestamp and bool attempt fail closed at Step 4.
        with self.assertRaises(SecurityError) as nan_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Body\n"},
                lease_token={**lease, "expires_at": float("nan")},
            )
        self.assertEqual(nan_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        with self.assertRaises(LeaseError) as bool_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Body\n"},
                lease_token={**lease, "attempt": True},
            )
        self.assertEqual(bool_ctx.exception.code, "ERR-LEASE-STALE")
        self.assertEqual(_snapshot(self.ws), before)

        # Hard cap (issued_at + LEASE_MAX_TOTAL_S) enforced in Step 4 even if expires_at exceeds cap.
        cap_ws = self.ws / "cap_ws"
        cap_server, _ = _setup_leased_wave(cap_ws)
        now_box = [1_000_000.0]
        cap_store = LeaseStore(cap_ws, clock=lambda: now_box[0])
        cap_server.lease_manager = LeaseManager(cap_server.key_provider, store=cap_store, clock=lambda: now_box[0])
        oversized = cap_server.lease_manager.mint_lease(
            cap_server.fsm.ensure_run_id(),
            "wave:batch_1",
            "system-architect-agent",
            "",
            ["architecture/overview.md", ".aaf/jobs/wave_batch_1.json"],
            duration_seconds=float(LEASE_MAX_TOTAL_S) + 1800.0,
        )
        cap_job_path = layout_for(cap_ws).path("job_file", name="wave_batch_1")
        cap_job = _read_json(cap_job_path)
        cap_job["attempt"] = oversized.attempt
        cap_job["lease"] = {
            "token_id": oversized.signature,
            "issued_at": oversized.issued_at,
            "expires_at": oversized.expires_at,
        }
        cap_job_path.write_text(json.dumps(cap_job, indent=2), encoding="utf-8")
        now_box[0] = oversized.issued_at + float(LEASE_MAX_TOTAL_S) + 1.0
        before_cap = _snapshot(cap_ws)
        with self.assertRaises(LeaseError) as cap_ctx:
            cap_server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"../escape.md": SYNTHETIC_KEY},
                lease_token=vars(oversized),
            )
        self.assertEqual(cap_ctx.exception.code, "ERR-LEASE-EXPIRED")
        self.assertEqual(_snapshot(cap_ws), before_cap)

    def test_step05_case_insensitive_review_author_refused(self) -> None:
        server, _ = _setup_leased_wave(self.ws, agent_id="system-architect-agent")
        review_lease = server.run_service.lease_for_job(
            {
                "job_id": "review:critic",
                "kind": "review",
                "stage": "stage4",
                "owner_skill": "spec-critic-agent",
                "target_agent": "System-Architect-Agent",
                "target_paths": [".aaf/reviews/critic.json"],
                "write_scopes": [".aaf/reviews/**", ".aaf/jobs/review_critic.json"],
            }
        )
        before = _snapshot(self.ws)
        with self.assertRaises(SecurityError) as ctx:
            server.architect_job_complete(
                job_id="review:critic",
                agent_id="System-Architect-Agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=review_lease,
            )
        self.assertEqual(ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        self.assertEqual(_snapshot(self.ws), before)

    def test_step04_corrupt_lease_store_raises_state_corrupt_before_steps5_to_8(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        lease_path = layout_for(self.ws).path("lease_store")
        valid_store = _read_json(lease_path)
        valid_entry = dict(valid_store["leases"]["wave:batch_1"])

        bad_missing_issued = {k: v for k, v in valid_entry.items() if k != "issued_at"}
        corrupt_cases: list[tuple[str, str]] = [
            ("missing_leases_key", json.dumps({"other": 1})),
            ("leases_not_dict", json.dumps({"leases": "bad"})),
            ("entry_not_dict", json.dumps({"leases": {"wave:batch_1": "bad"}})),
            ("missing_issued_at", json.dumps({"leases": {"wave:batch_1": bad_missing_issued}})),
            ("expires_at_str", json.dumps({"leases": {"wave:batch_1": {**valid_entry, "expires_at": "never"}}})),
            ("status_bypass", json.dumps({"leases": {"wave:batch_1": {**valid_entry, "status": "bypass"}}})),
            ("expires_at_nan", json.dumps({"leases": {"wave:batch_1": {**valid_entry, "expires_at": float("nan")}}})),
            ("blank_agent_id", json.dumps({"leases": {"wave:batch_1": {**valid_entry, "agent_id": ""}}})),
        ]
        for label, raw_json in corrupt_cases:
            lease_path.write_text(raw_json, encoding="utf-8")
            before = _snapshot(self.ws)
            with self.assertRaises(StateCorruptError, msg=f"case={label}") as ctx:
                server.architect_job_complete(
                    job_id="wave:batch_1",
                    agent_id="system-architect-agent",
                    pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                    lease_token=lease,
                )
            self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT", msg=f"case={label}")
            self.assertEqual(_snapshot(self.ws), before, msg=f"case={label}")

        # Non-mutating completion with a lease_token also fails closed at Step 4 on corrupt store.
        lease_path.write_text('{"other": 1}', encoding="utf-8")
        before_inert = _snapshot(self.ws)
        with self.assertRaises(StateCorruptError) as inert_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                lease_token=lease,
            )
        self.assertEqual(inert_ctx.exception.code, "ERR-STATE-CORRUPT")
        self.assertEqual(_snapshot(self.ws), before_inert)

        # Steps 2 & 3 keep strict precedence ahead of Step 4 even when leases.json is corrupt.
        prec_ws = self.ws / "prec_ws"
        prec_srv, prec_lease = _setup_leased_wave(prec_ws)
        first = prec_srv.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nValid.\n"},
            lease_token=prec_lease,
            idempotency_key="prec-idem-key",
        )
        layout_for(prec_ws).path("lease_store").write_text('{"other": 1}', encoding="utf-8")
        before_prec = _snapshot(prec_ws)
        replay = prec_srv.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nValid.\n"},
            lease_token=prec_lease,
            idempotency_key="prec-idem-key",
        )
        self.assertEqual(replay, first)
        self.assertEqual(_snapshot(prec_ws), before_prec)
        with self.assertRaises(SecurityError) as conflict_ctx:
            prec_srv.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Overview\n\nDifferent.\n"},
                lease_token=prec_lease,
                idempotency_key="prec-idem-key",
            )
        self.assertEqual(conflict_ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(prec_ws), before_prec)

        with self.assertRaises(PipelineError) as step2_completed_ctx:
            prec_srv.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Overview\n\nValid.\n"},
                lease_token=prec_lease,
                idempotency_key="brand-new-key",
            )
        self.assertEqual(step2_completed_ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")

        # Non-LEASED job fails Step 2 before Step 4 reads corrupt leases.json.
        issued_ws = self.ws / "issued_ws"
        issued_srv, issued_lease = _setup_leased_wave(issued_ws)
        job_path = layout_for(issued_ws).path("job_file", name="wave_batch_1")
        job_doc = _read_json(job_path)
        job_path.write_text(json.dumps({**job_doc, "status": "ISSUED"}, indent=2), encoding="utf-8")
        layout_for(issued_ws).path("lease_store").write_text('{"other": 1}', encoding="utf-8")
        before_issued = _snapshot(issued_ws)
        with self.assertRaises(PipelineError) as step2_issued_ctx:
            issued_srv.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Valid\n"},
                lease_token=issued_lease,
            )
        self.assertEqual(step2_issued_ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")
        self.assertEqual(_snapshot(issued_ws), before_issued)

    def test_step05_review_kind_without_review_prefix_refuses_wave_author(self) -> None:
        server, _ = _setup_leased_wave(self.ws, agent_id="system-architect-agent")
        custom_lease = server.run_service.lease_for_job(
            {
                "job_id": "custom:critic_job",
                "kind": "review",
                "stage": "stage4",
                "owner_skill": "spec-critic-agent",
                "target_agent": "system-architect-agent",
                "target_paths": [".aaf/reviews/critic.json"],
                "write_scopes": [".aaf/reviews/**", ".aaf/jobs/custom_critic_job.json"],
            }
        )
        before = _snapshot(self.ws)
        with self.assertRaises(SecurityError) as ctx:
            server.architect_job_complete(
                job_id="custom:critic_job",
                agent_id="system-architect-agent",
                pages={"../escape.md": SYNTHETIC_KEY + ("x" * MAX_PAGE_BYTES)},
                lease_token=custom_lease,
            )
        self.assertEqual(ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        self.assertEqual(_snapshot(self.ws), before)

    def test_step06_string_target_paths_not_iterated_as_chars(self) -> None:
        server, lease = _setup_leased_wave(self.ws, targets=("architecture/overview.md",))
        job_path = layout_for(self.ws).path("job_file", name="wave_batch_1")
        job_doc = self._job()
        job_doc["target_paths"] = "architecture/overview.md"
        job_path.write_text(json.dumps(job_doc, indent=2), encoding="utf-8")
        res = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nString target_paths guard.\n"},
            lease_token=lease,
        )
        self.assertEqual(res["status"], "ACCEPTED")
        self.assertIn("envelope", res)
        self.assertEqual(self._job()["status"], "COMPLETED")

    def test_step09_result_ref_points_to_existing_receipt(self) -> None:
        server, lease1 = _setup_leased_wave(self.ws, job_id="wave:batch_1", targets=("architecture/a.md",))
        server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/a.md": "# A\n\nNo key pages.\n"},
            lease_token=lease1,
        )
        ref1 = self._job("wave_batch_1")["result_ref"]
        self.assertTrue((self.ws / ref1).is_file(), f"missing receipt at {ref1}")

        lease2 = server.run_service.lease_for_job(
            {
                "job_id": "wave:batch_2",
                "kind": "wave",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "target_paths": ["architecture/b.md"],
                "write_scopes": ["architecture/b.md", ".aaf/jobs/wave_batch_2.json"],
                "input": {"pages": ["architecture/b.md"]},
            }
        )
        server.architect_job_complete(
            job_id="wave:batch_2",
            agent_id="system-architect-agent",
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": ["architecture/b.md"]},
            pages={"architecture/b.md": "# B\n\nNo key payload.\n"},
            lease_token=lease2,
        )
        ref2 = self._job("wave_batch_2")["result_ref"]
        self.assertTrue((self.ws / ref2).is_file(), f"missing receipt at {ref2}")

        lease3 = server.run_service.lease_for_job(
            {
                "job_id": "wave:batch_3",
                "kind": "wave",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "target_paths": ["architecture/c.md"],
                "write_scopes": ["architecture/c.md", ".aaf/jobs/wave_batch_3.json"],
                "input": {"pages": ["architecture/c.md"]},
            }
        )
        server.architect_job_complete(
            job_id="wave:batch_3",
            agent_id="system-architect-agent",
            pages={"architecture/c.md": "# C\n\nExplicit key.\n"},
            lease_token=lease3,
            idempotency_key="explicit-ref-key",
        )
        ref3 = self._job("wave_batch_3")["result_ref"]
        expected_hash = hashlib.sha256(b"explicit-ref-key").hexdigest()[:16]
        self.assertTrue(ref3.endswith(f"job-complete-{expected_hash}.json"))
        self.assertTrue((self.ws / ref3).is_file(), f"missing receipt at {ref3}")


class TestJobCompleteIdempotency(unittest.TestCase):
    """AC2: Idempotent replay returns first result unchanged (0 writes); mismatch raises ERR-IDEMPOTENCY-CONFLICT."""

    def setUp(self) -> None:
        KeyProvider.reset()
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p06-24-idem-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()

    def test_idempotent_replay_returns_first_receipt_without_writes(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        first = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nV1.\n"},
            lease_token=lease,
            idempotency_key="ac2-replay-key",
        )
        before = _snapshot(self.ws)

        # Replay on a fresh server instance (post-restart) with same key and payload returns exact first response.
        restarted = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")
        replay = restarted.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nV1.\n"},
            lease_token=lease,
            idempotency_key="ac2-replay-key",
        )
        self.assertEqual(replay, first)
        self.assertEqual(_snapshot(self.ws), before)

    def test_idempotency_conflict_raises_before_lease_or_writes(self) -> None:
        server, lease = _setup_leased_wave(self.ws)
        server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nV1.\n"},
            lease_token=lease,
            idempotency_key="ac2-conflict-key",
        )
        before = _snapshot(self.ws)

        with self.assertRaises(SecurityError) as ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Overview\n\nV2-modified.\n"},
                lease_token=lease,
                idempotency_key="ac2-conflict-key",
            )
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(self.ws), before)

    def test_out_of_scope_partial_replay_negative_cases_raise_unauthorized_write(self) -> None:
        server, lease1 = _setup_leased_wave(
            self.ws,
            job_id="wave:batch_1",
            targets=("architecture/a.md", "architecture/b.md"),
        )
        page_a = "# Page A\n\nCommitted once.\n"
        other_page = "# Other\n\nOwned by another job.\n"
        first = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": ["architecture/a.md"]},
            pages={"architecture/a.md": page_a},
            lease_token=lease1,
        )
        self.assertEqual(first["status"], "ACCEPTED")

        other_lease = server.run_service.lease_for_job(
            {
                "job_id": "wave:other",
                "kind": "wave",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "target_paths": ["architecture/other.md"],
                "write_scopes": ["architecture/other.md", ".aaf/jobs/wave_other.json"],
                "input": {"pages": ["architecture/other.md"]},
            }
        )
        other_res = server.architect_job_complete(
            job_id="wave:other",
            agent_id="system-architect-agent",
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": ["architecture/other.md"]},
            pages={"architecture/other.md": other_page},
            lease_token=other_lease,
        )
        self.assertEqual(other_res["status"], "ACCEPTED")

        # Re-issue wave:batch_1 scoped only to missing page b.md.
        lease2 = server.run_service.lease_for_job(
            {
                "job_id": "wave:batch_1",
                "kind": "wave",
                "stage": "stage3",
                "target_agent": "system-architect-agent",
                "target_paths": ["architecture/b.md"],
                "write_scopes": ["architecture/b.md", ".aaf/jobs/wave_batch_1.json"],
                "input": {"pages": ["architecture/b.md"]},
            }
        )
        before = _snapshot(self.ws)

        # (a) Out-of-scope page with modified content refuses with ERR-UNAUTHORIZED-WRITE and zero writes.
        with self.assertRaises(SecurityError) as mod_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/a.md": "# Page A\n\nTAMPERED.\n"},
                lease_token=lease2,
            )
        self.assertEqual(mod_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before)

        # (b) Out-of-scope already-committed page with explicit new idempotency_key refuses.
        with self.assertRaises(SecurityError) as key_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/a.md": page_a},
                lease_token=lease2,
                idempotency_key="explicit-new-key",
            )
        self.assertEqual(key_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before)

        # (c) Out-of-scope page committed by another job refuses even with identical content and no key.
        with self.assertRaises(SecurityError) as job_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/other.md": other_page},
                lease_token=lease2,
            )
        self.assertEqual(job_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before)

        # (d) Out-of-scope reopened page refuses even with identical content and no key.
        reopen_pages(self.ws, {"architecture/a.md": ["critic_finding"]})
        before_reopen = _snapshot(self.ws)
        with self.assertRaises(SecurityError) as reopen_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/a.md": page_a},
                lease_token=lease2,
            )
        self.assertEqual(reopen_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertEqual(_snapshot(self.ws), before_reopen)
