"""P07-01: Revision recorded on every runtime commit (SPEC_09 S09.1)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

import jsonschema

from architect_framework.application.documents.commands import NO_BASE, DocumentCommands
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.read_models.run_report import RUN_REPORT_REL
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService, WaveJob
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_receipt import _write_run_report
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.test_gj1_fresh_project_to_finalized import Gj1Base
from tests.e2e.test_stage1_audit_flow import ORDERS
from tests.test_job_complete_order import _setup_leased_wave
from tests.test_stage2_approval import ApprovalCase

REPO_ROOT = Path(__file__).resolve().parents[1]
RECORDS_SCHEMA = json.loads((REPO_ROOT / "contracts" / "schemas" / "records.schema.json").read_text(encoding="utf-8"))
SURFACE_SCHEMA = json.loads(
    (REPO_ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8")
)
RECORDS_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/record_revision", "$defs": RECORDS_SCHEMA["$defs"]}
)
SURFACE_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/record_revision", "$defs": SURFACE_SCHEMA["$defs"]}
)


def _disk_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def _render_domain_page(headings: list[str], title: str, extra: str = "") -> str:
    sections = [f"# {title}\n"]
    for heading in headings:
        sections.append(f"## {heading}\n\nDetails for {heading}. {extra}\n")
    return "\n".join(sections)


class TestRevisionsAllCommits(unittest.TestCase):
    resolver: AssetResolver
    domain_headings: list[str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.resolver = AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT)
        cls.domain_headings = cls.resolver.headings_for_slot({"template": "output-template-domain.md"})

    def test_revision_record_schema_and_s091_fields(self) -> None:
        """S09.1: revision stores actor, agent_id, job_id, base_revision, content_sha256, and reason."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0701-rec-") as tmp:
            layout = layout_for(tmp)
            store = RevisionStore(layout, "run-s091")
            page = "architecture/00-plan/overview.md"

            rev1 = store.record_worker_commit(
                page,
                "# Overview\n\nInitial version.\n",
                agent_id="system-architect-agent",
                job_id="wave:batch_1",
                now=100.0,
            )
            rev2 = store.record_worker_commit(
                page,
                "# Overview\n\nReworked version.\n",
                agent_id="system-architect-agent",
                job_id="wave:batch_2",
                now=200.0,
            )
            rev3 = store.record_runtime_rewrite(
                page,
                "# Overview\n\nMerged version.\n",
                reason="merge",
                base_revision=rev1.revision_id,
                now=300.0,
            )

            self.assertEqual(rev1.actor, "worker")
            self.assertEqual(rev1.agent_id, "system-architect-agent")
            self.assertEqual(rev1.job_id, "wave:batch_1")
            self.assertIsNone(rev1.parent)
            self.assertIsNone(rev1.base_revision)
            self.assertEqual(rev1.reason, "job wave:batch_1")
            self.assertEqual(rev1.content_sha256, digest_of("# Overview\n\nInitial version.\n"))

            self.assertEqual(rev2.actor, "worker")
            self.assertEqual(rev2.parent, rev1.revision_id)
            self.assertEqual(rev2.base_revision, rev1.revision_id)
            self.assertEqual(rev2.reason, "rework")
            self.assertEqual(rev2.job_id, "wave:batch_2")

            self.assertEqual(rev3.actor, "runtime")
            self.assertIsNone(rev3.agent_id)
            self.assertEqual(rev3.parent, rev2.revision_id)
            self.assertEqual(rev3.base_revision, rev1.revision_id)
            self.assertEqual(rev3.reason, "merge")

            reloaded = RevisionStore(layout, "run-s091").history(page)
            self.assertEqual([r.revision_id for r in reloaded], [rev1.revision_id, rev2.revision_id, rev3.revision_id])
            self.assertEqual(reloaded[0].agent_id, "system-architect-agent")
            self.assertEqual(reloaded[1].base_revision, rev1.revision_id)
            self.assertEqual(reloaded[2].base_revision, rev1.revision_id)
            for rev in reloaded:
                payload = rev.to_dict()
                RECORDS_VALIDATOR.validate(payload)
                SURFACE_VALIDATOR.validate(payload)
                self.assertEqual(payload["content_sha256"], rev.content_digest)
                on_disk = json.loads((layout.path("revisions_dir") / f"{rev.revision_id}.json").read_text("utf-8"))
                RECORDS_VALIDATOR.validate(on_disk)

    def test_stage3_commit_job_output_records_initial_and_rework_revisions(self) -> None:
        """S09.1: Stage3WaveAuthoringService.commit_job_output records worker initial and rework revisions."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0701-s3-") as tmp:
            ws = Path(tmp)
            svc = Stage3WaveAuthoringService(
                workspace_root=ws,
                contracts_repo=ContractRepository(REPO_ROOT),
                asset_resolver=self.resolver,
            )
            rel_path = "architecture/02-domains/orders/overview.md"

            def _make_job(job_id: str) -> WaveJob:
                ticket = svc.lease_mgr.mint_lease(
                    run_id="run-p0701",
                    job_id=job_id,
                    agent_id="orders-architect",
                    charter_hash="charter-p0701",
                    write_scopes=[rel_path],
                    duration_seconds=3600.0,
                )
                return WaveJob(
                    job_id=job_id,
                    wave_id="W1",
                    target_path=rel_path,
                    agent_id="orders-architect",
                    page_class="overview",
                    template_identity="output-template-domain.md",
                    write_scopes=[rel_path],
                    lease_ticket=ticket,
                )

            v1 = _render_domain_page(self.domain_headings, "Orders Overview", extra="v1")
            target = svc.commit_job_output(_make_job("wave:w1-orders"), v1)
            store = RevisionStore(layout_for(ws), "run-p0701")
            head1 = store.head(rel_path)
            self.assertIsNotNone(head1)
            assert head1 is not None
            self.assertEqual(head1.actor, "worker")
            self.assertEqual(head1.agent_id, "orders-architect")
            self.assertEqual(head1.job_id, "wave:w1-orders")
            self.assertIsNone(head1.base_revision)
            self.assertEqual(head1.reason, "job wave:w1-orders")
            self.assertEqual(head1.content_sha256, _disk_sha256(target))

            v2 = _render_domain_page(self.domain_headings, "Orders Overview", extra="v2 rework")
            svc.commit_job_output(_make_job("wave:w2-orders-rework"), v2)
            history = store.history(rel_path)
            self.assertEqual(len(history), 2)
            head2 = history[-1]
            self.assertEqual(head2.actor, "worker")
            self.assertEqual(head2.agent_id, "orders-architect")
            self.assertEqual(head2.job_id, "wave:w2-orders-rework")
            self.assertEqual(head2.parent, head1.revision_id)
            self.assertEqual(head2.base_revision, head1.revision_id)
            self.assertEqual(head2.reason, "rework")
            self.assertEqual(head2.content_sha256, _disk_sha256(target))

    def test_mcp_worker_commit_rework_and_reviewer_independence(self) -> None:
        """S09.1 + S03.4: MCP worker commit records actor=worker + agent_id/job_id and preserves author detection."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0701-mcp-") as tmp:
            ws = Path(tmp)
            server, lease1 = _setup_leased_wave(ws)
            page = "architecture/overview.md"
            res1 = server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={page: "# Overview\n\nFirst draft.\n"},
                lease_token=lease1,
                idempotency_key="p0701-k1",
            )
            self.assertEqual(res1["status"], "ACCEPTED")

            # Re-lease for rework of the same page.
            layout = layout_for(ws)
            run_id = str(lease1["run_id"])
            ticket2 = server.lease_manager.mint_lease(
                run_id,
                "wave:batch_2",
                "system-architect-agent",
                "",
                [page, layout.rel("job_file", name="wave_batch_2")],
            )
            res2 = server.architect_job_complete(
                job_id="wave:batch_2",
                agent_id="system-architect-agent",
                pages={page: "# Overview\n\nReworked draft.\n"},
                lease_token=asdict(ticket2),
                idempotency_key="p0701-k2",
            )
            self.assertEqual(res2["status"], "ACCEPTED")

            store = RevisionStore(layout, run_id)
            history = store.history(page)
            self.assertEqual(len(history), 2)
            r1, r2 = history
            self.assertEqual((r1.actor, r1.agent_id, r1.job_id, r1.base_revision), ("worker", "system-architect-agent", "wave:batch_1", None))
            self.assertEqual((r2.actor, r2.agent_id, r2.job_id, r2.base_revision, r2.reason), ("worker", "system-architect-agent", "wave:batch_2", r1.revision_id, "rework"))
            self.assertEqual(r2.content_sha256, _disk_sha256(ws / page))

            authors = CriticLineage(ws, server.contracts_repo).author_agent_ids([page])
            self.assertIn("system-architect-agent", authors)
            self.assertNotIn("worker", authors)
            self.assertNotIn("runtime", authors)

    def test_runtime_rewrites_record_run_report_and_merge_revisions(self) -> None:
        """S09.1: runtime rewrites (index/run report and clean three-way merge) record actor=runtime with base_revision."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0701-rt-") as tmp:
            ws = Path(tmp)
            layout = layout_for(ws)
            page = "architecture/index.md"
            cmd = DocumentCommands(ws, layout, actor="person", run_id="run-merge")
            base = str(cmd.save(page, "one\ntwo\nthree\nfour\n", NO_BASE)["revision_id"])
            head_after_edit = str(cmd.save(page, "ONE\ntwo\nthree\nfour\n", base)["revision_id"])
            merged = DocumentCommands(ws, layout, actor="worker", run_id="run-merge").save(
                page, "one\ntwo\nthree\nFOUR\n", base
            )
            self.assertEqual(merged["status"], "MERGED")
            store = RevisionStore(layout, "run-merge")
            head = store.head(page)
            self.assertIsNotNone(head)
            assert head is not None
            self.assertEqual(head.actor, "runtime")
            self.assertEqual(head.reason, "merge")
            self.assertEqual(head.parent, head_after_edit)
            self.assertEqual(head.base_revision, base)
            self.assertEqual(head.content_sha256, _disk_sha256(ws / page))

            # Runtime rewrite of architecture/RUN-REPORT.md twice builds a 2-revision chain matching disk.
            svc = Stage4VerificationService(ws, contracts_repo=ContractRepository(REPO_ROOT))
            report_path, sha1 = _write_run_report(
                svc, receipt=None, verified=False, failure_reason="pending critic", run_id="run-merge"
            )
            r1 = store.head(RUN_REPORT_REL)
            self.assertIsNotNone(r1)
            assert r1 is not None
            self.assertEqual((r1.actor, r1.reason, r1.base_revision), ("runtime", "run_report", None))
            self.assertEqual(r1.content_sha256, sha1)
            self.assertEqual(r1.content_sha256, _disk_sha256(report_path))

            report_path2, sha2 = _write_run_report(
                svc,
                receipt={"receipt_id": "rcpt-1", "run_id": "run-merge", "status": "FINALIZED_DONE"},
                verified=True,
                run_id="run-merge",
            )
            hist = store.history(RUN_REPORT_REL)
            self.assertEqual(len(hist), 2)
            self.assertEqual((hist[-1].actor, hist[-1].reason, hist[-1].parent, hist[-1].base_revision), ("runtime", "run_report", r1.revision_id, r1.revision_id))
            self.assertEqual(hist[-1].content_sha256, sha2)
            self.assertEqual(hist[-1].content_sha256, _disk_sha256(report_path2))


class TestMaterializeRevisions(ApprovalCase):
    def test_materialize_approved_records_runtime_revisions_matching_disk(self) -> None:
        """S09.1: Stage 2 materialization records actor=runtime revisions whose head matches every created page."""
        result = self.planner.approve_and_materialize(approval_answer=self.answer())
        created = list(result["materialized_nodes"])
        self.assertTrue(created)
        store = RevisionStore(layout_for(self.ws))
        for rel in created:
            head = store.head(rel)
            self.assertIsNotNone(head, rel)
            assert head is not None
            self.assertEqual(head.actor, "runtime")
            self.assertEqual(head.reason, "materialize")
            self.assertIsNone(head.base_revision)
            self.assertEqual(head.content_sha256, _disk_sha256(self.ws / rel))


class TestGj1RevisionChains(Gj1Base):
    def make_project(self) -> Path:
        root = Path(self._tmp.name) / "orders"
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        return root

    def test_gj1_every_written_page_has_revision_chain_matching_disk(self) -> None:
        """AC1: Every page written in GJ-1 has a revision chain whose head digest equals the file."""
        driver, _ = self.run_journey()
        finalized = finalize_after_critic(driver)
        self.assertEqual(finalized["state"], "FINALIZED_DONE")

        layout = layout_for(self.project)
        store = RevisionStore(layout)
        pages = sorted(p.relative_to(self.project).as_posix() for p in (self.project / "architecture").rglob("*.md"))
        self.assertTrue(pages)
        self.assertIn(RUN_REPORT_REL, pages)

        for page in pages:
            history = store.history(page)
            self.assertTrue(history, f"missing revision history for {page}")
            self.assertIsNone(history[0].parent, f"first revision of {page} should have parent=None")
            for idx in range(1, len(history)):
                self.assertEqual(history[idx].parent, history[idx - 1].revision_id)

            head = store.head(page)
            self.assertIsNotNone(head, page)
            assert head is not None
            disk_digest = _disk_sha256(self.project / page)
            self.assertEqual(head.content_sha256, disk_digest, f"head digest mismatch on {page}")
            self.assertEqual(store.content(head.revision_id), (self.project / page).read_text(encoding="utf-8"))
            RECORDS_VALIDATOR.validate(head.to_dict())
            SURFACE_VALIDATOR.validate(head.to_dict())

            if page == RUN_REPORT_REL:
                self.assertEqual(head.actor, "runtime")
                self.assertEqual(head.reason, "run_report")
            else:
                self.assertEqual(head.actor, "worker")
                self.assertTrue(head.agent_id, f"missing agent_id on {page}")
                self.assertTrue(head.job_id, f"missing job_id on {page}")


if __name__ == "__main__":
    unittest.main()
