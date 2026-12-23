"""AAF-RG-005..013 — `.aaf` lifecycle continuity, integrity and interface parity.

All workspaces are EMPTY temporary projects created by the test. No fixture injection,
no pre-built `.aaf` copy, no mocked producers. Positive filesystem evidence is read from
the generated artifacts and downstream services only.

Tests are tests-first for IMPLEMENT AAF-P1/P2 (connect producers, persisted resume,
state mapping, CLI/MCP parity). RED is recorded honestly, never converted to PASS.
"""

from __future__ import annotations

import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from architect_framework.domain.errors import LeaseError, PipelineError, SecurityError
from tests.aaf_lifecycle_support import (
    ACCEPTED_START_STATES,
    host_answers_clarification,
    host_runs_waiting_job,
    aaf_dir,
    assert_no_preexisting_aaf,
    file_snapshot,
    make_empty_project,
    make_lifecycle_project,
    read_json,
    run_cli_json,
)


PHASES = {
    "test_AAF_RG_005_repeat_initialization_is_idempotent": "AAF-P1/P4",
    "test_AAF_RG_006_interrupted_workflow_resumes_from_persisted_state": "AAF-P4",
    "test_AAF_RG_007_source_change_invalidates_dependent_artifacts": "AAF-P4",
    "test_AAF_RG_008_old_workspace_normalization": "AAF-P4/DEFERRED",
    "test_AAF_RG_009_corrupt_or_incomplete_aaf_is_detected": "AAF-P1/P4",
    "test_AAF_RG_010_concurrent_activities_no_lost_updates": "AAF-P2/P3",
    "test_AAF_RG_011_permission_boundary_rejects_outside_writes": "AAF-P2/P3",
    "test_AAF_RG_012_failed_producer_reports_no_success": "AAF-P2/P3",
    "test_AAF_RG_013_cli_and_mcp_observe_same_persisted_state": "AAF-P2/P3",
}


class TestAafContinuity(unittest.TestCase):
    """AAF-RG-005/006/007/009/010/011/012/013 (+RG-008 explicit NOT_COVERED when absent)."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, {"DSH_SESSION_ID": "aaf-test-session"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _project(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="aaf-rg-cont-")
        self.addCleanup(tmp.cleanup)
        return make_empty_project(Path(tmp.name) / f"continuity-{uuid.uuid4().hex[:8]}")

    def _lifecycle_project(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="aaf-rg-cont-lifecycle-")
        self.addCleanup(tmp.cleanup)
        root = make_lifecycle_project(Path(tmp.name) / f"billing-{uuid.uuid4().hex[:8]}")

        # M2-06: Stage 1 reads structure only, so the endpoints and lifecycle states are stated in fenced blocks.
        billing = root / "src" / "billing"
        # M2-05: a bounded context is a module boundary (a package marker), not a file name.
        (billing / "__init__.py").write_text("# Billing package\n", encoding="utf-8")
        (billing / "api.md").write_text(
            "# Billing API\n\nThe billing service MUST expose invoice endpoints.\n\n```yaml\n"
            "openapi: 3.0.0\ninfo: {title: Billing, version: 1.0.0}\npaths:\n"
            "  /invoices:\n    get: {summary: List invoices}\n    post: {summary: Create an invoice}\n"
            "  /invoices/{id}:\n    get: {summary: Read an invoice}\n```\n",
            encoding="utf-8",
        )
        (billing / "lifecycle.md").write_text(
            "# Invoice lifecycle\n\nThe invoice aggregate MUST transition through its lifecycle states.\n\n"
            "```yaml\nstates: [draft, issued, paid, void]\n```\n",
            encoding="utf-8",
        )
        return root

    # ------------------------------------------------------------------ RG-005
    def test_AAF_RG_005_repeat_initialization_is_idempotent(self) -> None:
        workspace = self._project()
        assert_no_preexisting_aaf(self, workspace)
        first, first_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(first_payload.get("state"), ACCEPTED_START_STATES, first_payload)
        inventory_before = read_json(aaf_dir(workspace) / "source-inventory.json")
        passport_before = read_json(aaf_dir(workspace) / "project-passport.json")
        snapshot_before = file_snapshot(workspace)

        second, second_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(second.returncode, 0, f"repeat initialization must not fail: {second.stderr}")
        self.assertIn(second_payload.get("status"), {"STARTED", "STEPPED", "RESUMED"}, second_payload)
        self.assertNotEqual(second_payload.get("status"), "FAILED", second_payload)

        inventory_after = read_json(aaf_dir(workspace) / "source-inventory.json")
        passport_after = read_json(aaf_dir(workspace) / "project-passport.json")
        self.assertEqual(
            inventory_after.get("source_snapshot_sha256"),
            inventory_before.get("source_snapshot_sha256"),
            "repeat initialization changed the source snapshot digest (non-idempotent reset)",
        )
        self.assertEqual(
            [entry.get("rel_path") for entry in inventory_after.get("files", [])],
            [entry.get("rel_path") for entry in inventory_before.get("files", [])],
            "repeat initialization duplicated or dropped source records",
        )
        self.assertEqual(passport_after.get("project_slug"), passport_before.get("project_slug"))
        self.assertEqual(passport_after.get("primary"), passport_before.get("primary"))
        for required in inventory_before.get("files", []):
            rel = str(required.get("rel_path", ""))
            self.assertIn(rel, {entry.get("rel_path") for entry in inventory_after.get("files", [])})
        # No destructive reset: previously valid artifacts still exist and the run lock is intact.
        for rel in ("source-inventory.json", "project-passport.json", "source-snapshot.json"):
            self.assertTrue((aaf_dir(workspace) / rel).is_file(), f"repeat initialization removed .aaf/{rel}")
        self.assertTrue(
            snapshot_before.keys() & file_snapshot(workspace).keys(),
            "repeat initialization removed every previous .aaf artifact",
        )

    # ------------------------------------------------------------------ RG-006
    def test_AAF_RG_006_interrupted_workflow_resumes_from_persisted_state(self) -> None:
        workspace = self._lifecycle_project()
        lang_result, _ = run_cli_json(workspace, "config", "set", "document-language", "en")
        self.assertEqual(lang_result.returncode, 0, lang_result.stderr)
        first, first_payload = run_cli_json(
            workspace, "start", "--goal", "Document this project", "--profile", "standard"
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(first_payload.get("state"), ACCEPTED_START_STATES, first_payload)
        state_file = aaf_dir(workspace) / "run_fsm_state.json"
        persisted_before = read_json(state_file)
        start_state = str(first_payload.get("state"))
        self.assertEqual(persisted_before.get("current_state"), start_state)

        # Simulated interruption + fresh process: a new CLI process must resume the
        # persisted state instead of silently resetting to UNINITIALIZED.
        observed, observe_payload = run_cli_json(workspace, "observe")
        self.assertEqual(observed.returncode, 0, observed.stderr)
        self.assertEqual(observe_payload.get("current_state"), start_state, observe_payload)

        if start_state == "STAGE0_AWAITING_CLARIFICATION":
            resumed, resumed_payload = host_answers_clarification(workspace, first_payload) or (observed, first_payload)
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            while resumed_payload.get("state") == "STAGE0_AWAITING_CLARIFICATION":
                next_ans = host_answers_clarification(workspace, resumed_payload)
                if next_ans is None:
                    break
                resumed, resumed_payload = next_ans
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
            next_state = "STAGE1_HARVESTING"
        else:
            next_state = {
                "STAGE0_PROBING": "STAGE1_HARVESTING",
                "STAGE1_HARVESTING": "STAGE2_TREE_PROPOSED",
            }[start_state]
            resumed, resumed_payload = run_cli_json(workspace, "step")
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            if host_runs_waiting_job(workspace, resumed_payload):
                # M1-10 (D-07): Stage 1 waits for the independent audit, a job a host runs. The fresh process
                # resumed from the persisted state (not UNINITIALIZED); the host completes the job and the run moves on.
                self.assertEqual(resumed_payload.get("state"), start_state, resumed_payload)
                resumed, resumed_payload = run_cli_json(workspace, "step")
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(
            resumed_payload.get("state"),
            next_state,
            f"resume did not continue from persisted {start_state}: {resumed_payload}",
        )
        persisted_after = read_json(state_file)
        self.assertEqual(persisted_after.get("previous_state"), start_state)
        self.assertGreater(
            int(persisted_after.get("state_version") or 0),
            int(persisted_before.get("state_version") or 0),
        )
        self.assertEqual(persisted_after.get("current_state"), next_state)

    # ------------------------------------------------------------------ RG-007
    def test_AAF_RG_007_source_change_invalidates_dependent_artifacts(self) -> None:
        workspace = self._project()
        first, first_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(first_payload.get("state"), ACCEPTED_START_STATES, first_payload)
        inventory_before = read_json(aaf_dir(workspace) / "source-inventory.json")
        snapshot_before = read_json(aaf_dir(workspace) / "source-snapshot.json")

        (workspace / "src" / "added_module.py").write_text(
            '"""New module added after the first run."""\n\n\ndef added():\n    return "new"\n',
            encoding="utf-8",
        )
        rerun, rerun_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        inventory_after = read_json(aaf_dir(workspace) / "source-inventory.json")
        snapshot_after = read_json(aaf_dir(workspace) / "source-snapshot.json")

        rel_paths_after = {entry.get("rel_path") for entry in inventory_after.get("files", [])}
        self.assertIn(
            "src/added_module.py",
            rel_paths_after,
            "incremental source change was not re-inventoried; dependent artifacts are stale",
        )
        self.assertNotEqual(
            inventory_after.get("source_snapshot_sha256"),
            inventory_before.get("source_snapshot_sha256"),
            "source snapshot digest did not change after a real source change",
        )
        self.assertNotEqual(snapshot_after.get("snapshot_sha256"), snapshot_before.get("snapshot_sha256"))
        self.assertTrue((aaf_dir(workspace) / "run.lock").is_file(), "unrelated run-lock state was dropped")

    # ------------------------------------------------------------------ RG-008
    def test_AAF_RG_008_old_workspace_normalization(self) -> None:
        """Explicit NOT_COVERED unless a documented old-`.aaf` normalization entry exists."""
        from architect_framework.interfaces.mcp import server as server_module

        has_normalization = any(
            hasattr(server_module.ArchitectMcpServer, name)
            for name in ("architect_archive_legacy", "architect_normalize_legacy_workspace")
        )
        if not has_normalization:
            self.skipTest(
                "NOT_COVERED: no documented old-.aaf workspace normalization/import entry point exists in the "
                "current product surface (only architect_runs_control action='archive_legacy', which archives "
                "state rather than normalizing it). This is a capability gap, NOT a pass."
            )
        # If a normalization entry point is added, assert it on a synthetic legacy workspace here.
        self.fail("normalization entry point detected; extend this test with real normalization assertions")

    # ------------------------------------------------------------------ RG-009
    def test_AAF_RG_009_corrupt_or_incomplete_aaf_is_detected(self) -> None:
        workspace = self._project()
        first, first_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(first_payload.get("state"), ACCEPTED_START_STATES, first_payload)
        state_file = aaf_dir(workspace) / "run_fsm_state.json"
        self.assertTrue(state_file.is_file())

        original = state_file.read_text(encoding="utf-8")
        state_file.write_text("{ this is not valid json", encoding="utf-8")
        corrupt, corrupt_payload = run_cli_json(workspace, "observe")
        self.assertNotEqual(
            corrupt.returncode,
            0,
            "corrupt .aaf/run_fsm_state.json was silently accepted; expected an explicit detection/block",
        )
        self.assertNotEqual(corrupt_payload.get("current_state"), "STAGE1_HARVESTING")
        self.assertNotIn("HEALTHY", corrupt.stdout, "corrupt persisted state must not be reported healthy")
        self.assertIn(
            "ERR-STATE-CORRUPT",
            corrupt.stderr + corrupt.stdout,
            "corrupt persisted state must surface the explicit corrupt/block error code",
        )
        state_file.write_text(original, encoding="utf-8")

        # Incomplete evidence: required inventory removed -> explicit block, never fake ready.
        inventory = aaf_dir(workspace) / "source-inventory.json"
        inventory.unlink()
        incomplete, incomplete_payload = run_cli_json(workspace, "step")
        incomplete_status = str(incomplete_payload.get("status") or "")
        # M1-10 (D-06): a run waiting for the person's answer reports AWAITING_USER with the question; it
        # does not advance, which is the honest alternative to a success shape.
        honest_block_states = {
            "BLOCKED",
            "FAILED",
            "PARTIAL",
            "NEEDS_CLARIFICATION",
            "BLOCKED_WAITING_FOR_JEV",
            "AWAITING_USER",
        }
        if incomplete.returncode == 0:
            self.assertIn(
                incomplete_status,
                honest_block_states,
                "step reported a success-shaped status with a missing generated source-inventory.json; "
                "incomplete .aaf must block explicitly",
            )
        else:
            self.assertIn(
                "ERR-",
                incomplete.stderr + incomplete.stdout,
                "incomplete .aaf failed without a stable error code",
            )
        self.assertFalse(
            (aaf_dir(workspace) / "completion-receipt.json").exists(),
            "incomplete .aaf cannot produce a completion receipt",
        )

    # ------------------------------------------------------------------ RG-010
    @staticmethod
    def _mint_lease(server, *, job_id: str, agent_id: str, scopes: list[str]) -> dict:
        ticket = server.lease_manager.mint_lease(
            run_id="run-latest",
            job_id=job_id,
            agent_id=agent_id,
            charter_hash="sha256-aaf-concurrency-test",
            write_scopes=scopes,
            duration_seconds=120.0,
        )
        return {
            "run_id": ticket.run_id,
            "job_id": ticket.job_id,
            "agent_id": ticket.agent_id,
            "charter_hash": ticket.charter_hash,
            "write_scopes": list(ticket.write_scopes),
            "issued_at": ticket.issued_at,
            "expires_at": ticket.expires_at,
            "signature": ticket.signature,
        }

    def test_AAF_RG_010_concurrent_activities_no_lost_updates(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        workspace = self._project()
        server = ArchitectMcpServer(str(workspace))
        server.set_role("leader")
        scopes = ["architecture/**", ".aaf/**"]
        lease_a = self._mint_lease(server, job_id="probe:worker-a", agent_id="worker-a", scopes=scopes)
        lease_b = self._mint_lease(server, job_id="probe:worker-b", agent_id="worker-b", scopes=scopes)

        first = server.architect_job_complete(
            job_id="probe:worker-a",
            agent_id="worker-a",
            payload={"task": "a"},
            pages={"architecture/a.md": "A"},
            lease_token=lease_a,
            idempotency_key="idem-concurrent-a",
        )
        second = server.architect_job_complete(
            job_id="probe:worker-b",
            agent_id="worker-b",
            payload={"task": "b"},
            pages={"architecture/b.md": "B"},
            lease_token=lease_b,
            idempotency_key="idem-concurrent-b",
        )
        self.assertEqual(first.get("status"), "ACCEPTED", first)
        self.assertEqual(second.get("status"), "ACCEPTED", second)
        self.assertTrue(first.get("lease_verified"), first)
        self.assertTrue(second.get("lease_verified"), second)
        self.assertNotEqual(
            first.get("receipt_id"),
            second.get("receipt_id"),
            "distinct leased completions must not collapse into one receipt",
        )
        self.assertEqual((workspace / "architecture" / "a.md").read_text(encoding="utf-8"), "A")
        self.assertEqual((workspace / "architecture" / "b.md").read_text(encoding="utf-8"), "B")
        jobs_dir = aaf_dir(workspace) / "jobs"
        job_files = {path.stem for path in jobs_dir.glob("*.json")}
        self.assertIn("probe_worker-a", job_files, "worker-a job record was lost or overwritten")
        self.assertIn("probe_worker-b", job_files, "worker-b job record was lost or overwritten")
        record_a = read_json(jobs_dir / "probe_worker-a.json")
        record_b = read_json(jobs_dir / "probe_worker-b.json")
        self.assertNotEqual(record_a, record_b, "worker job records were cross-contaminated")
        self.assertEqual(record_a.get("task"), "a")
        self.assertEqual(record_b.get("task"), "b")

        # C04 explicit negative: an unleased mutating completion is rejected and inert.
        target = workspace / "architecture" / "unleased.md"
        with self.assertRaises(SecurityError) as ctx:
            server.architect_job_complete(
                job_id="probe:unleased",
                agent_id="worker-c",
                pages={"architecture/unleased.md": "must not be written"},
            )
        self.assertIn("ERR-LEASE-REQUIRED", str(ctx.exception))
        self.assertFalse(target.exists(), "unleased completion wrote a file")

        # A single-use lease cannot be replayed (stale/duplicate commit rejected).
        with self.assertRaises((SecurityError, PipelineError, LeaseError)):
            server.architect_job_complete(
                job_id="probe:worker-a",
                agent_id="worker-a",
                pages={"architecture/a.md": "A2"},
                lease_token=lease_a,
                idempotency_key="idem-concurrent-a2",
            )
        self.assertEqual(
            (workspace / "architecture" / "a.md").read_text(encoding="utf-8"),
            "A",
            "replayed stale lease rewrote an already-committed page",
        )

    # ------------------------------------------------------------------ RG-011
    def test_AAF_RG_011_permission_boundary_rejects_outside_writes(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        workspace = self._project()
        server = ArchitectMcpServer(str(workspace))
        server.set_role("leader")
        lease_token = self._mint_lease(
            server,
            job_id="escape:trav",
            agent_id="worker-escape",
            scopes=["**"],
        )
        escape_target = workspace.parent / f"aaf-escape-{uuid.uuid4().hex[:8]}.md"
        with self.assertRaises(SecurityError):
            server.architect_job_complete(
                job_id="escape:trav",
                agent_id="worker-escape",
                pages={"../" + escape_target.name: "pwned"},
                lease_token=lease_token,
            )
        self.assertFalse(escape_target.exists(), "unauthorized write escaped the workspace root")

        abs_lease = self._mint_lease(
            server,
            job_id="escape:abs",
            agent_id="worker-escape",
            scopes=["workspace/**"],
        )
        with self.assertRaises(SecurityError):
            server.architect_job_complete(
                job_id="escape:abs",
                agent_id="worker-escape",
                pages={str(escape_target): "pwned"},
                lease_token=abs_lease,
            )
        self.assertFalse(escape_target.exists(), "absolute-path completion escaped the workspace root")

    # ------------------------------------------------------------------ RG-012
    def test_AAF_RG_012_failed_producer_reports_no_success(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        # Part A: a corrupt pre-existing generated input must block explicitly OR be
        # reported as a safe repair; it may never be silently certified as success.
        workspace = self._project()
        corrupt_inputs = aaf_dir(workspace) / "source-inventory.json"
        corrupt_inputs.parent.mkdir(parents=True, exist_ok=True)
        corrupt_inputs.write_text("{ not valid json", encoding="utf-8")
        result, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertFalse(
            (aaf_dir(workspace) / "completion-receipt.json").exists(),
            "failed/repair start must not produce a completion receipt",
        )
        if result.returncode == 0:
            # If the product claims success it must have regenerated a valid artifact
            # (explicit safe repair), not left the corrupt input in place.
            repaired = aaf_dir(workspace) / "source-inventory.json"
            self.assertTrue(repaired.is_file(), "start reported success but did not repair the corrupt inventory")
            inventory = read_json(repaired)
            self.assertEqual(inventory.get("schema_version"), "aaf-source-inventory/v1")
            self.assertIn(payload.get("status"), {"STARTED", "STEPPED"}, payload)
        else:
            self.assertIn(
                "ERR-",
                result.stderr + result.stdout,
                "failed producer did not surface a stable error code",
            )

        # Part B: verification unavailable (required evidence removed) -> finalize must
        # not produce a PASS/receipt, only an explicit blocked/failed outcome.
        workspace = self._project()
        started, start_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertIn(start_payload.get("state"), ACCEPTED_START_STATES, start_payload)
        for name in ("source-inventory.json", "source-snapshot.json", "project-passport.json"):
            path = aaf_dir(workspace) / name
            if path.exists():
                path.unlink()
        server = ArchitectMcpServer(str(workspace))
        try:
            final = server.architect_run_finalize()
        except Exception as exc:  # explicit fail-closed is acceptable for missing evidence
            text = str(exc)
            self.assertTrue(
                "ERR-" in text or "blocked" in text.lower() or "missing" in text.lower(),
                f"finalize failed without an explicit error/block signal: {text[:300]}",
            )
        else:
            status = str(final.get("status") or "").upper()
            self.assertNotIn(
                status,
                {"PASS", "SUCCESS", "FINALIZED", "FINALIZED_DONE", "COMPLETE"},
                f"finalize reported success without required evidence: {final}",
            )
        self.assertFalse(
            (aaf_dir(workspace) / "completion-receipt.json").exists(),
            "verification-unavailable finalize must not produce a completion receipt",
        )

    # ------------------------------------------------------------------ RG-013
    def test_AAF_RG_013_cli_and_mcp_observe_same_persisted_state(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        workspace = self._project()
        started, start_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        cli_observed, cli_payload = run_cli_json(workspace, "observe")
        self.assertEqual(cli_observed.returncode, 0, cli_observed.stderr)
        self.assertEqual(cli_payload.get("current_state"), start_payload.get("state"))

        server = ArchitectMcpServer(str(workspace))
        mcp_payload = server.architect_runs_observe()
        self.assertEqual(
            mcp_payload.get("current_state"),
            cli_payload.get("current_state"),
            "CLI and MCP observe report different persisted run state",
        )
        self.assertEqual(mcp_payload.get("leaf_frames"), cli_payload.get("leaf_frames"))
        state_on_disk = read_json(aaf_dir(workspace) / "run_fsm_state.json")
        self.assertEqual(state_on_disk.get("current_state"), cli_payload.get("current_state"))


if __name__ == "__main__":
    unittest.main()
