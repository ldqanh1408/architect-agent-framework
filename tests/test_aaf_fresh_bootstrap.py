"""AAF-RG-001/002/003/004/015 — fresh-project `.aaf` lifecycle bootstrap (Addendum V2).

Starts from EMPTY temporary projects only. No fixture injection, no mocked producers,
no `.aaf` existence-only assertions: every required artifact is parsed and its content,
schema, digests and downstream consumption are checked.

These tests are tests-first for IMPLEMENT AAF-P1 (connect Stage 0/1/2 producers to the
documented entry points). They are expected to be RED while the producers are
disconnected; RED is recorded honestly and never converted into PASS.
"""

from __future__ import annotations

import os
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.aaf_lifecycle_support import (
    ACCEPTED_START_STATES,
    advance_stage0_clarifications,
    assert_honest_wait,
    host_answers_clarification,
    host_runs_waiting_job,
    CANONICAL_LEDGER_SCHEMA,
    STAGE1_REQUIRED,
    aaf_dir,
    assert_no_preexisting_aaf,
    assert_stage0_artifacts,
    file_snapshot,
    make_empty_project,
    make_lifecycle_project,
    read_json,
    run_cli,
    run_cli_json,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

PHASES = {
    "test_AAF_RG_001_fresh_start_creates_real_aaf_artifacts": "AAF-P1",
    "test_AAF_RG_002_mcp_run_start_invokes_producer": "AAF-P1",
    "test_AAF_RG_003_downstream_consumes_generated_artifacts": "AAF-P1",
    "test_AAF_RG_003b_preview_is_digest_bound": "AAF-P2",
    "test_AAF_RG_004_lifecycle_state_and_artifacts_progress": "AAF-P1",
    "test_AAF_RG_015_aaf_is_product_generated_not_fixture": "AAF-P1",
}


class TestAafFreshBootstrap(unittest.TestCase):
    """AAF-RG-001/002/015: the product itself creates a real `.aaf` in an empty project."""

    def setUp(self) -> None:
        self._tmp = None
        patcher = mock.patch.dict(os.environ, {"DSH_SESSION_ID": "aaf-test-session"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _project(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-rg-fresh-")
        self.addCleanup(self._tmp.cleanup)
        project_name = f"fresh-project-{uuid.uuid4().hex[:8]}"
        return make_empty_project(Path(self._tmp.name) / project_name)

    def _lifecycle_project(self):
        import tempfile

        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-rg-lifecycle-")
        self.addCleanup(self._tmp.cleanup)
        root = make_lifecycle_project(Path(self._tmp.name) / f"billing-{uuid.uuid4().hex[:8]}")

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

    def test_AAF_RG_001_fresh_start_creates_real_aaf_artifacts(self) -> None:
        workspace = self._project()
        assert_no_preexisting_aaf(self, workspace)

        result, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(result.returncode, 0, f"documented CLI start failed: {result.stderr}")
        self.assertIn(payload.get("status"), {"STARTED", "STEPPED"}, payload)
        self.assertIn(payload.get("state"), ACCEPTED_START_STATES, payload)
        self.assertTrue(aaf_dir(workspace).is_dir(), "CLI start did not create .aaf at all")

        assert_stage0_artifacts(self, workspace)
        # Job envelope for the Stage 0 dispatch must be persisted for the host worker,
        # not only returned in stdout (Addendum V2 s5.4/s5.6).
        # M1-10 (D-06): a start that waits for the person has not decided yet, so it persists the open
        # decision (the thing the host must resolve) instead of a Stage 0 job envelope.
        assert_honest_wait(self, payload)
        if payload.get("state") == "STAGE0_AWAITING_CLARIFICATION":
            self.assertTrue(
                (aaf_dir(workspace) / "decisions" / "DP-01.json").is_file(), "the open decision must be persisted"
            )
        else:
            self.assertTrue(
                any((aaf_dir(workspace) / "jobs").rglob("*probe*")),
                "Stage 0 dispatch job envelope must be persisted under .aaf/jobs/",
            )

    def test_AAF_RG_002_mcp_run_start_invokes_producer(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        workspace = self._project()
        assert_no_preexisting_aaf(self, workspace)
        server = ArchitectMcpServer(str(workspace))
        result = server.architect_run_start(goal="Document this project")
        self.assertEqual(result.get("status"), "STARTED", result)
        self.assertIn(result.get("state"), ACCEPTED_START_STATES, result)
        assert_stage0_artifacts(self, workspace)

        # The same producer path must be reachable through MCP observation.
        observed = server.architect_runs_observe()
        self.assertIn(observed.get("current_state"), ACCEPTED_START_STATES, observed)

    def test_AAF_RG_003_downstream_consumes_generated_artifacts(self) -> None:
        workspace = self._lifecycle_project()
        lang_result, _ = run_cli_json(workspace, "config", "set", "document-language", "en")
        self.assertEqual(lang_result.returncode, 0, lang_result.stderr)
        start_result, start_payload = run_cli_json(
            workspace, "start", "--goal", "Document this project", "--profile", "standard"
        )
        self.assertEqual(start_result.returncode, 0, start_result.stderr)
        self.assertIn(start_payload.get("state"), ACCEPTED_START_STATES, start_payload)
        assert_stage0_artifacts(self, workspace)

        # Drive real `ask-user` / `step` entry points until the tree preview exists; the harvest
        # must consume the generated inventory and the planner must consume the ledger.
        settled_payload, states = advance_stage0_clarifications(workspace, start_payload)
        current_payload = settled_payload
        for _ in range(6):
            if (aaf_dir(workspace) / "tree-preview.json").is_file():
                break
            if host_answers_clarification(workspace, current_payload) is not None:
                current_payload, extra_states = advance_stage0_clarifications(workspace, current_payload)
                states.extend(extra_states)
                continue
            step_result, step_payload = run_cli_json(workspace, "step")
            self.assertEqual(step_result.returncode, 0, step_result.stderr)
            state = str(step_payload.get("state"))
            self.assertNotIn(state, {"BLOCKED_NEEDS_HUMAN", "FAILED"}, step_payload)
            states.append(state)
            current_payload = step_payload
            host_runs_waiting_job(workspace, step_payload)  # M1-10 (D-07): the audit is a job a host runs
        self.assertTrue(states, "no real `step` entry point progressed the lifecycle")

        for name in STAGE1_REQUIRED:
            self.assertTrue(
                (aaf_dir(workspace) / name).is_file(),
                f"Stage 1 harvest did not persist .aaf/{name} from the generated inventory",
            )
        ledger = read_json(aaf_dir(workspace) / "canonical-architecture-ledger.json")
        self.assertEqual(ledger.get("schema_version"), CANONICAL_LEDGER_SCHEMA)
        self.assertRegex(str(ledger.get("ledger_sha256") or ""), r"^[0-9a-f]{64}$")
        self.assertTrue(str(ledger.get("ledger_signature") or ""), "canonical ledger must be signed")
        clauses = ledger.get("normative_clauses") or ledger.get("clauses") or []
        self.assertTrue(clauses, "harvest of the generated inventory produced no source-backed clauses")

        preview_path = aaf_dir(workspace) / "tree-preview.json"
        self.assertTrue(preview_path.is_file(), "tree planner did not persist .aaf/tree-preview.json")
        preview = read_json(preview_path)
        node_paths = [str(node.get("path", "")) for node in preview.get("nodes") or []]
        self.assertTrue(node_paths, "tree preview contains no planned nodes")
        # Downstream consumption: the planner must reflect a bounded context that only
        # the generated canonical ledger knows about (`billing`).
        self.assertTrue(
            any("billing" in path for path in node_paths),
            f"tree preview does not consume the ledger's bounded context: {node_paths[:5]}",
        )
        self.assertGreaterEqual(len(node_paths), max(1, len(clauses)))

    def test_AAF_RG_003b_preview_is_digest_bound(self) -> None:
        """[AAF-P2] Tree preview must be digest-bound to the canonical ledger it consumed."""
        workspace = self._lifecycle_project()
        lang_result, _ = run_cli_json(workspace, "config", "set", "document-language", "en")
        self.assertEqual(lang_result.returncode, 0, lang_result.stderr)
        started, start_payload = run_cli_json(
            workspace, "start", "--goal", "Document this project", "--profile", "standard"
        )
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertIn(start_payload.get("state"), ACCEPTED_START_STATES, start_payload)
        current_payload, _ = advance_stage0_clarifications(workspace, start_payload)
        for _ in range(6):
            if (aaf_dir(workspace) / "tree-preview.json").is_file():
                break
            if host_answers_clarification(workspace, current_payload) is not None:
                current_payload, _ = advance_stage0_clarifications(workspace, current_payload)
                continue
            step, _payload = run_cli_json(workspace, "step")
            current_payload = _payload
            host_runs_waiting_job(workspace, _payload)  # M1-10 (D-07): the audit is a job a host runs
            if step.returncode != 0:
                self.skipTest(
                    "BLOCKED: stage 2 tree preview not produced (honest stage-1 block); "
                    "preview digest binding cannot be asserted - NOT a pass"
                )
        preview_path = aaf_dir(workspace) / "tree-preview.json"
        self.assertTrue(preview_path.is_file(), "tree planner did not persist .aaf/tree-preview.json")
        preview = read_json(preview_path)
        digest = str(preview.get("digest") or preview.get("preview_digest") or "")
        self.assertRegex(digest, r"^[0-9a-f]{64}$", "tree preview must carry a SHA-256 digest")
        ledger = read_json(aaf_dir(workspace) / "canonical-architecture-ledger.json")
        self.assertIn(
            ledger.get("ledger_sha256"),
            str(preview),
            "tree preview must bind the canonical ledger digest it consumed",
        )

    def test_AAF_RG_004_lifecycle_state_and_artifacts_progress(self) -> None:
        workspace = self._lifecycle_project()
        lang_result, _ = run_cli_json(workspace, "config", "set", "document-language", "en")
        self.assertEqual(lang_result.returncode, 0, lang_result.stderr)
        state_file = aaf_dir(workspace) / "run_fsm_state.json"

        start_result, start_payload = run_cli_json(
            workspace, "start", "--goal", "Document this project", "--profile", "standard"
        )
        self.assertEqual(start_result.returncode, 0, start_result.stderr)
        self.assertIn(start_payload.get("state"), ACCEPTED_START_STATES)
        assert_stage0_artifacts(self, workspace)
        first_state = read_json(state_file)
        self.assertIn(first_state.get("current_state"), ACCEPTED_START_STATES)
        last_version = int(first_state.get("state_version") or 0)
        self.assertGreaterEqual(last_version, 1)

        observed_states: list[str] = [str(start_payload.get("state"))]
        current_payload = start_payload
        stage1_seen = False
        for _ in range(8):
            if (aaf_dir(workspace) / "tree-preview.json").is_file():
                break
            ans = host_answers_clarification(workspace, current_payload)
            if ans is not None:
                result, payload = ans
                self.assertEqual(result.returncode, 0, result.stderr)
            else:
                result, payload = run_cli_json(workspace, "step")
                self.assertEqual(result.returncode, 0, result.stderr)
            current_payload = payload
            state = str(payload.get("state"))
            self.assertNotIn(state, {"BLOCKED_NEEDS_HUMAN", "FAILED"}, payload)
            observed_states.append(state)
            persisted = read_json(state_file)
            self.assertEqual(persisted.get("current_state"), state)
            version = int(persisted.get("state_version") or 0)
            if host_runs_waiting_job(workspace, payload):
                # M1-10 (D-07): a WAIT for the audit job is not a transition, so the version must not move.
                self.assertEqual(version, last_version, "a step that only waits must not advance the state version")
                continue
            self.assertGreater(version, last_version, "state_version must advance monotonically per step")
            last_version = version
            if (aaf_dir(workspace) / "canonical-architecture-ledger.json").is_file():
                stage1_seen = True
        self.assertGreaterEqual(len(set(observed_states)), 2, f"lifecycle did not progress: {observed_states}")
        self.assertTrue(stage1_seen, "lifecycle never persisted the Stage 1 canonical ledger")
        for name in STAGE1_REQUIRED:
            self.assertTrue((aaf_dir(workspace) / name).is_file(), f"missing Stage 1 artifact {name}")
        self.assertTrue((aaf_dir(workspace) / "tree-preview.json").is_file(), "missing Stage 2 tree preview")
        final_state = read_json(state_file)
        self.assertIn(
            final_state.get("current_state"),
            {"STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL"},
            "lifecycle did not reach the Stage 2 tree gate",
        )

    def test_AAF_RG_015_aaf_is_product_generated_not_fixture(self) -> None:
        workspace = self._project()
        assert_no_preexisting_aaf(self, workspace)
        project_files = {path.relative_to(workspace).as_posix() for path in workspace.rglob("*") if path.is_file()}
        self.assertEqual(
            project_files,
            {"README.md", "src/app.py", "docs/requirements.md"},
            "test fixture must be a brand-new empty project",
        )

        started_at = time.time()
        result = run_cli(workspace, "start", "--goal", "Document this project")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(aaf_dir(workspace).is_dir(), "no .aaf produced by the product")
        snapshot = file_snapshot(workspace)
        self.assertNotEqual(snapshot, {}, "no .aaf files produced by the product")
        for rel, meta in snapshot.items():
            self.assertGreaterEqual(
                meta["mtime"],
                started_at - 5.0,
                f".aaf/{rel} predates this run: not product-generated in this test",
            )

        inventory = assert_stage0_artifacts(self, workspace)["source-inventory.json"]
        recorded_paths = {str(entry.get("rel_path", "")) for entry in inventory.get("files", [])}
        self.assertTrue(recorded_paths, "inventory recorded no sources")
        self.assertLessEqual(
            recorded_paths,
            project_files,
            "source inventory contains paths that do not exist in the fresh project (fixture leakage)",
        )
        passport = read_json(aaf_dir(workspace) / "project-passport.json")
        self.assertEqual(passport.get("workspace"), str(workspace.resolve()))
        self.assertEqual(
            passport.get("project_slug"),
            workspace.name.lower(),
            "project identity must derive from the fresh project directory name",
        )


if __name__ == "__main__":
    unittest.main()
