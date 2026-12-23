"""P07-06: Three-way merge on worker commit (SPEC_09 S09.3)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application.documents.commands import merge3
from architect_framework.application.documents.disk_sync import sync_disk_revisions
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parents[1]
PAGE_REL = "architecture/01-global-strategy/overview.md"
BASE_DOC = (
    "# System Overview\n"
    "\n"
    "## 1. Purpose\n"
    "Base purpose line 1.\n"
    "Base purpose line 2.\n"
    "\n"
    "## 2. Scope\n"
    "Base scope line 1.\n"
    "\n"
    "## 3. Risks\n"
    "Base risk line 1.\n"
    "Base risk line 2.\n"
)


def _init_workspace_with_base(ws: Path, *, content: str = BASE_DOC) -> tuple[ArchitectMcpServer, str]:
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "spec.md").write_text("# Spec\n\nOverview.\n", encoding="utf-8", newline="")
    server = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts")
    run_id = server.fsm.ensure_run_id()
    target = ws / PAGE_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8", newline="")
    rev = RevisionStore(layout_for(ws), run_id).record_worker_commit(
        PAGE_REL, content, agent_id="system-architect-agent", job_id="wave:seed", now=100.0
    )
    return server, rev.revision_id


def _lease_normal_wave(server: ArchitectMcpServer, *, job_id: str = "wave:w2:0", agent_id: str = "system-architect-agent") -> dict:
    safe = job_id.replace(":", "_")
    return server.run_service.lease_for_job(
        {
            "job_id": job_id,
            "kind": "wave",
            "stage": "stage3",
            "target_agent": agent_id,
            "target_paths": [PAGE_REL],
            "write_scopes": [PAGE_REL, f".aaf/jobs/{safe}.json"],
            "input": {"pages": [PAGE_REL]},
        }
    )


class DocumentMergeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0706-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name) / "ws"
        self.ws.mkdir()

    def test_prepare_wave_and_lease_capture_base_revision(self) -> None:
        """prepare_wave and lease_for_job store RevisionStore head as base_revision in WaveJob, job_envelope, and job_record.inputs."""
        server, base_rev = _init_workspace_with_base(self.ws)
        run_id = server.fsm.ensure_run_id()
        layout = layout_for(self.ws)
        layout.path("canonical_ledger").write_text(json.dumps({"normative_clauses": []}), encoding="utf-8")

        svc = Stage3WaveAuthoringService(
            self.ws,
            lease_mgr=server.lease_manager,
            contracts_repo=ContractRepository(REPO_ROOT),
            asset_resolver=AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT),
        )
        node = {
            "path": PAGE_REL,
            "owner_skill": "system-architect-agent",
            "page_class": "system_overview",
            "template": "output-template-system-overview.md",
        }
        with (
            mock.patch.object(svc, "resolve_template_identity", return_value="output-template-system-overview.md"),
            mock.patch.object(svc.context_broker, "resolve_leaf_context", return_value={"sources": []}),
        ):
            jobs = svc.prepare_wave(run_id, "w2", [node])

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].base_revision, base_rev)
        env_doc = json.loads((svc.jobs_dir / jobs[0].job_id / "job_envelope.json").read_text(encoding="utf-8"))
        self.assertEqual(env_doc["base_revision"], base_rev)

        _lease_normal_wave(server, job_id="wave:w2:0")
        job_doc = json.loads((layout.path("job_file", name="wave_w2_0")).read_text(encoding="utf-8"))
        self.assertEqual(job_doc["inputs"][0]["path"], PAGE_REL)
        self.assertEqual(job_doc["inputs"][0]["base_revision"], base_rev)

    def test_commit_job_output_three_way_merge_and_conflict(self) -> None:
        """commit_job_output merges disjoint edits (recording unrecorded person edit first) and protects disk on conflict."""
        # A. Unrecorded person edit on disk while job is in flight -> person edit recorded, then runtime merge
        ws_a = self.ws / "a"
        ws_a.mkdir()
        server_a, base_rev_a = _init_workspace_with_base(ws_a)
        run_a = server_a.fsm.ensure_run_id()
        svc_a = Stage3WaveAuthoringService(
            ws_a,
            lease_mgr=server_a.lease_manager,
            contracts_repo=ContractRepository(REPO_ROOT),
            asset_resolver=AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT),
        )
        layout_a = layout_for(ws_a)
        layout_a.path("canonical_ledger").write_text(json.dumps({"normative_clauses": []}), encoding="utf-8")
        node = {"path": PAGE_REL, "owner_skill": "system-architect-agent", "page_class": "system_overview"}
        with (
            mock.patch.object(svc_a, "resolve_template_identity", return_value="output-template-system-overview.md"),
            mock.patch.object(svc_a.context_broker, "resolve_leaf_context", return_value={"sources": []}),
        ):
            job_a = svc_a.prepare_wave(run_a, "w2", [node])[0]

        person_text = BASE_DOC.replace("Base purpose line 1.\n", "Person updated purpose line 1.\n")
        (ws_a / PAGE_REL).write_text(person_text, encoding="utf-8", newline="")

        worker_text = BASE_DOC.replace("Base risk line 2.\n", "Worker updated risk line 2.\n")
        expected = merge3(BASE_DOC, worker_text, person_text, preserve_eol=True)
        self.assertIsNotNone(expected)

        with mock.patch.object(svc_a, "validate_page_blueprint", return_value={"valid": True, "violations": []}):
            svc_a.commit_job_output(job_a, worker_text)

        on_disk = (ws_a / PAGE_REL).read_text(encoding="utf-8")
        self.assertEqual(on_disk, expected)
        self.assertIn("Person updated purpose line 1.\n", on_disk)
        self.assertIn("Worker updated risk line 2.\n", on_disk)

        history = RevisionStore(layout_a, run_a).history(PAGE_REL)
        self.assertEqual([r.actor for r in history], ["worker", "person", "runtime"])
        self.assertEqual((history[1].reason, history[1].base_revision), ("external_edit", base_rev_a))
        self.assertEqual((history[2].reason, history[2].base_revision, history[2].job_id), ("merge", base_rev_a, job_a.job_id))
        self.assertEqual(history[2].content_digest, digest_of(on_disk))

        # B. Conflicting edit on same line -> refuses and leaves person's text untouched on disk
        ws_c = self.ws / "c"
        ws_c.mkdir()
        server_c, base_rev_c = _init_workspace_with_base(ws_c)
        svc_c = Stage3WaveAuthoringService(
            ws_c,
            lease_mgr=server_c.lease_manager,
            contracts_repo=ContractRepository(REPO_ROOT),
            asset_resolver=AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT),
        )
        layout_c = layout_for(ws_c)
        layout_c.path("canonical_ledger").write_text(json.dumps({"normative_clauses": []}), encoding="utf-8")
        with (
            mock.patch.object(svc_c, "resolve_template_identity", return_value="output-template-system-overview.md"),
            mock.patch.object(svc_c.context_broker, "resolve_leaf_context", return_value={"sources": []}),
        ):
            job_c = svc_c.prepare_wave(server_c.fsm.ensure_run_id(), "w3", [node])[0]

        conflict_person = BASE_DOC.replace("Base purpose line 1.\n", "Person conflicting line 1.\n")
        conflict_worker = BASE_DOC.replace("Base purpose line 1.\n", "Worker conflicting line 1.\n")
        (ws_c / PAGE_REL).write_text(conflict_person, encoding="utf-8", newline="")
        with self.assertRaises(PipelineError):
            svc_c.commit_job_output(job_c, conflict_worker)
        self.assertEqual((ws_c / PAGE_REL).read_text(encoding="utf-8"), conflict_person)
        self.assertEqual(RevisionStore(layout_c).head(PAGE_REL).actor, "person")
        self.assertEqual(RevisionStore(layout_c).head(PAGE_REL).base_revision, base_rev_c)

    def test_architect_job_complete_three_way_merge_preserves_person_and_worker_edits(self) -> None:
        """architect_job_complete on normal wave (target_sections=None) merges disjoint edits and records person+merge revisions."""
        # Case 1: unrecorded disk_external_edit during in-flight job
        ws1 = self.ws / "mcp_unrecorded"
        ws1.mkdir()
        srv1, base1 = _init_workspace_with_base(ws1)
        lease1 = _lease_normal_wave(srv1, job_id="wave:m1")
        person1 = BASE_DOC.replace("Base purpose line 1.\n", "Person edited purpose.\n")
        (ws1 / PAGE_REL).write_text(person1, encoding="utf-8", newline="")
        worker1 = BASE_DOC.replace("Base risk line 2.\n", "Worker edited risk.\n")
        expected1 = merge3(BASE_DOC, worker1, person1, preserve_eol=True)
        self.assertIsNotNone(expected1)

        res1 = srv1.architect_job_complete(
            job_id="wave:m1",
            agent_id="system-architect-agent",
            pages={PAGE_REL: worker1},
            lease_token=lease1,
        )
        self.assertEqual(res1["status"], "ACCEPTED")
        self.assertEqual((ws1 / PAGE_REL).read_text(encoding="utf-8"), expected1)
        hist1 = RevisionStore(layout_for(ws1)).history(PAGE_REL)
        self.assertEqual([r.actor for r in hist1], ["worker", "person", "runtime"])
        self.assertEqual((hist1[1].reason, hist1[1].base_revision), ("external_edit", base1))
        self.assertEqual((hist1[2].reason, hist1[2].base_revision, hist1[2].job_id), ("merge", base1, "wave:m1"))

        # Case 2: head_moved (person edit already recorded via sync_disk_revisions before architect_job_complete)
        ws2 = self.ws / "mcp_recorded"
        ws2.mkdir()
        srv2, base2 = _init_workspace_with_base(ws2)
        lease2 = _lease_normal_wave(srv2, job_id="wave:m2")
        person2 = BASE_DOC.replace("Base purpose line 2.\n", "Person recorded purpose.\n")
        (ws2 / PAGE_REL).write_text(person2, encoding="utf-8", newline="")
        sync_disk_revisions(ws2, run_id=srv2.fsm.ensure_run_id(), layout=layout_for(ws2))
        worker2 = BASE_DOC.replace("Base risk line 1.\n", "Worker recorded risk.\n")
        expected2 = merge3(BASE_DOC, worker2, person2, preserve_eol=True)
        self.assertIsNotNone(expected2)

        res2 = srv2.architect_job_complete(
            job_id="wave:m2",
            agent_id="system-architect-agent",
            pages={PAGE_REL: worker2},
            lease_token=lease2,
        )
        self.assertEqual(res2["status"], "ACCEPTED")
        self.assertEqual((ws2 / PAGE_REL).read_text(encoding="utf-8"), expected2)
        hist2 = RevisionStore(layout_for(ws2)).history(PAGE_REL)
        self.assertEqual([r.actor for r in hist2], ["worker", "person", "runtime"])
        self.assertEqual((hist2[2].reason, hist2[2].base_revision, hist2[2].job_id), ("merge", base2, "wave:m2"))


if __name__ == "__main__":
    unittest.main()
