"""P07-03: Person edits become revisions (SPEC_09 S09.1, S09.2, S00 DD-07, S11.3)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

import jsonschema

from architect_framework.application.documents.disk_sync import (
    inspect_disk_vs_head,
    sync_disk_revisions,
    sync_step_disk_revisions,
)
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.kernel.atomic_commit import commit_files_idempotent
from architect_framework.application.run_service_recovery import reconcile_committed_revisions
from architect_framework.application.stages.repair_impact import record_page_lineage
from architect_framework.application.workspace_layout import layout_for
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS

REPO_ROOT = Path(__file__).resolve().parents[1]
RECORDS_SCHEMA = json.loads((REPO_ROOT / "contracts" / "schemas" / "records.schema.json").read_text(encoding="utf-8"))
REVISION_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/record_revision", "$defs": RECORDS_SCHEMA["$defs"]}
)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


class PersonEditRevisionUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0703-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name) / "ws"
        self.ws.mkdir()
        self.layout = layout_for(self.ws)
        self.layout.aaf_dir.mkdir(parents=True, exist_ok=True)

    def test_revision_to_dict_validates_against_records_schema(self) -> None:
        """records.schema.json#/$defs/record_revision accepts content_sha256, agent_id, job_id, and base_revision."""
        props = RECORDS_SCHEMA["$defs"]["record_revision"]["properties"]
        for field in ("content_sha256", "agent_id", "job_id", "base_revision"):
            self.assertIn(field, props)

        store = RevisionStore(self.layout, "run-schema")
        page = "architecture/00-plan/concern-inventory.md"
        r1 = store.record_worker_commit(
            page,
            "# Concern Inventory\n\nInitial worker prose.\n",
            agent_id="system-architect-agent",
            job_id="wave:batch_1",
            now=100.0,
        )
        r2 = store.record_person_edit(
            page,
            "# Concern Inventory\n\nPerson edited prose.\n",
            base_revision=r1.revision_id,
            now=200.0,
        )
        r3 = store.record_runtime_rewrite(
            page,
            "# Concern Inventory\n\nMerged prose.\n",
            reason="merge",
            base_revision=r1.revision_id,
            job_id="wave:batch_2",
            now=300.0,
        )
        for rev in (r1, r2, r3):
            doc = rev.to_dict()
            self.assertEqual([e.message for e in REVISION_VALIDATOR.iter_errors(doc)], [])
            persisted = json.loads((self.layout.path("revisions_dir") / f"{rev.revision_id}.json").read_text(encoding="utf-8"))
            self.assertEqual([e.message for e in REVISION_VALIDATOR.iter_errors(persisted)], [])

    def test_active_job_lease_skip_invariant_and_expired_lease(self) -> None:
        """Active unexpired lease skips person external_edit; expired lease or unleased page records it."""
        page_a = "architecture/00-plan/a.md"
        page_b = "architecture/00-plan/b.md"
        _write_json(
            self.layout.path("tree_preview"),
            {"digest": "plan-1", "nodes": [{"path": page_a}, {"path": page_b}]},
        )
        store = RevisionStore(self.layout, "run-lease")
        _write_lf(self.ws / page_a, "# A\nWorker A.\n")
        _write_lf(self.ws / page_b, "# B\nWorker B.\n")
        rev_a = store.record_worker_commit(page_a, "# A\nWorker A.\n", agent_id="backend-architect", job_id="wave:a", now=10.0)
        rev_b = store.record_worker_commit(page_b, "# B\nWorker B.\n", agent_id="backend-architect", job_id="wave:b", now=11.0)

        now = time.time()
        _write_json(
            self.layout.path("lease_store"),
            {
                "leases": {
                    "wave:a": {"status": "active", "expires_at": now + 3600, "write_scopes": [page_a]},
                    "wave:b": {"status": "active", "expires_at": now - 60, "write_scopes": [page_b]},
                }
            },
        )
        _write_json(self.layout.path("jobs_dir") / "wave-a.json", {"job_id": "wave:a", "status": "LEASED", "write_scopes": [page_a]})
        _write_json(self.layout.path("jobs_dir") / "wave-b.json", {"job_id": "wave:b", "status": "LEASED", "write_scopes": [page_b]})

        _write_lf(self.ws / page_a, "# A\nIn-flight worker write.\n")
        _write_lf(self.ws / page_b, "# B\nPerson external edit.\n")

        inspected = inspect_disk_vs_head(self.ws, layout=self.layout)
        self.assertEqual(inspected.active_job_pages, (page_a,))
        self.assertEqual([d.path for d in inspected.changed], [page_b])

        report = sync_disk_revisions(self.ws, run_id="run-lease", layout=self.layout)
        self.assertEqual(report.active_job_pages, (page_a,))
        self.assertEqual(len(report.recorded), 1)
        self.assertEqual(store.head(page_a).revision_id, rev_a.revision_id)

        head_b = store.head(page_b)
        self.assertIsNotNone(head_b)
        assert head_b is not None
        self.assertEqual((head_b.actor, head_b.reason, head_b.parent, head_b.base_revision), ("person", "external_edit", rev_b.revision_id, rev_b.revision_id))
        self.assertEqual(head_b.content_sha256, digest_of("# B\nPerson external edit.\n"))

    def test_sync_step_disk_revisions_preserves_page_lineage(self) -> None:
        """sync_step_disk_revisions records person edit without altering or wiping page-lineage.json."""
        page = "architecture/00-plan/concern-inventory.md"
        (self.ws / "docs").mkdir(parents=True)
        _write_lf(self.ws / "docs" / "orders.md", ORDERS)
        _write_json(self.layout.path("tree_preview"), {"digest": "plan-lin", "nodes": [{"path": page, "owner_skill": "backend-architect"}]})
        _write_json(self.layout.path("canonical_ledger"), {"normative_clauses": []})

        initial_text = "# Concern Inventory\n\nWorker authored content.\n"
        _write_lf(self.ws / page, initial_text)
        store = RevisionStore(self.layout, "run-lineage")
        rev0 = store.record_worker_commit(page, initial_text, agent_id="backend-architect", job_id="wave:1", now=50.0)

        record_page_lineage(self.ws)
        lineage_path = self.layout.path("page_lineage")
        before_lineage_bytes = lineage_path.read_bytes()

        edited_text = "# Concern Inventory\n\nPerson edited content.\n"
        _write_lf(self.ws / page, edited_text)

        svc = ArchitectMcpServer(self.ws, harness="dsh").run_service
        svc.fsm.run_id = "run-lineage"
        blocked = sync_step_disk_revisions(svc, "dsh")
        self.assertIsNone(blocked)
        self.assertEqual(lineage_path.read_bytes(), before_lineage_bytes)

        head = store.head(page)
        self.assertIsNotNone(head)
        assert head is not None
        self.assertEqual((head.actor, head.reason, head.parent, head.base_revision), ("person", "external_edit", rev0.revision_id, rev0.revision_id))
        self.assertEqual(head.content_sha256, hashlib.sha256((self.ws / page).read_bytes()).hexdigest())

    def test_recovery_never_overwrites_newer_person_head_with_older_worker_commit(self) -> None:
        """reconcile_committed_revisions keeps newer person/external_edit head over an older journaled worker commit."""
        page = "architecture/00-plan/concern-inventory.md"
        worker_text = "# Concern Inventory\n\nOriginal worker commit.\n"
        person_text = "# Concern Inventory\n\nPerson edit.\n"
        svc = ArchitectMcpServer(self.ws, harness="dsh").run_service
        run_id = svc.fsm.ensure_run_id()
        _write_json(self.layout.path("pipeline_state"), {"run_id": run_id, "state": "STAGE4_VERIFICATION_AND_JEV", "state_version": 1})
        _write_json(self.layout.path("jobs_dir") / "wave-1.json", {"job_id": "wave:batch_1", "agent_id": "backend-architect", "idempotency_key": "job_complete:wave:batch_1"})

        commit_files_idempotent(self.ws, {page: worker_text}, "job_complete:wave:batch_1")
        store = RevisionStore(self.layout, run_id)
        rev1 = store.record_worker_commit(page, worker_text, agent_id="backend-architect", job_id="wave:batch_1", now=100.0)
        rev2 = store.record_person_edit(page, person_text, base_revision=rev1.revision_id, now=200.0)
        _write_lf(self.ws / page, worker_text)  # Simulate disk matching older worker commit digest before recovery

        reconcile_committed_revisions(svc)
        ArchitectMcpServer(self.ws, harness="dsh")  # Full startup recovery path
        head = store.head(page)
        self.assertIsNotNone(head)
        assert head is not None
        self.assertEqual(head.revision_id, rev2.revision_id)
        self.assertEqual((head.actor, head.reason), ("person", "external_edit"))

        # Positive crash recovery: a NEW post-person rework job that crashed after commit is still recovered.
        rework_text = "# Concern Inventory\n\nPost-person worker rework.\n"
        _write_json(self.layout.path("jobs_dir") / "wave-2.json", {"job_id": "wave:batch_2", "agent_id": "backend-architect", "idempotency_key": "job_complete:wave:batch_2"})
        commit_files_idempotent(self.ws, {page: rework_text}, "job_complete:wave:batch_2")
        reconcile_committed_revisions(svc)
        head_after = store.head(page)
        self.assertIsNotNone(head_after)
        assert head_after is not None
        self.assertEqual((head_after.actor, head_after.job_id, head_after.content_digest), ("worker", "wave:batch_2", digest_of(rework_text)))


class Stage3ToStage4PersonEditTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0703-e2e-")
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "orders"
        (self.project / "docs").mkdir(parents=True)
        _write_lf(self.project / "docs" / "orders.md", ORDERS)

    def test_gj_doc_01_person_edit_between_stage3_and_stage4_records_external_edit(self) -> None:
        """Stage 3 -> edit page -> step records (actor='person', reason='external_edit', parent=base_rev_id)."""
        driver = HostDriver(self.project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "orders"})
        steps = driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")

        layout = layout_for(self.project)
        store = RevisionStore(layout)
        target_page = "architecture/00-plan/concern-inventory.md"
        page_path = self.project / target_page
        self.assertTrue(page_path.is_file(), f"missing {target_page}")

        prior_head = store.head(target_page)
        self.assertIsNotNone(prior_head)
        assert prior_head is not None
        original_text = page_path.read_text(encoding="utf-8")

        edited_text = original_text + "\n<!-- person edit between stage 3 and stage 4 -->\n"
        _write_lf(page_path, edited_text)

        driver.call("architect_run_step")

        head = store.head(target_page)
        self.assertIsNotNone(head)
        assert head is not None
        self.assertEqual((head.actor, head.reason, head.parent, head.base_revision), ("person", "external_edit", prior_head.revision_id, prior_head.revision_id))
        self.assertEqual(head.content_sha256, hashlib.sha256(page_path.read_bytes()).hexdigest())
        self.assertEqual([e.message for e in REVISION_VALIDATOR.iter_errors(head.to_dict())], [])

        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        lineage = json.loads(layout.path("page_lineage").read_text(encoding="utf-8"))
        self.assertEqual(lineage["pages"][target_page]["digest"], head.content_digest)


if __name__ == "__main__":
    unittest.main()
