"""Stage 4 person edit impact closure and re-review tests (SPEC_09 S09.2, SPEC_08 S08.5, P07-05)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.change.impact import compute_impact
from architect_framework.application.documents.disk_sync import sync_disk_revisions
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_receipt import finalize_and_sign_receipt
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.e2e_support import materialize_valid_pipeline_evidence

REPO_ROOT = Path(__file__).resolve().parent.parent


def _critic_pass_payload(**extra: object) -> dict:
    return {
        "schema_version": "ReviewCriticResult/v1",
        "status": "COMPLETED",
        "target_page": "architecture/",
        "verdict": "PASS",
        "findings": [],
        **extra,
    }


class PersonEditImpactTests(unittest.TestCase):
    def test_compute_impact_changed_pages_propagates_dependents_and_ignores_unrelated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ensure_aaf_dir(ws)
            layout = layout_for(ws)
            layout.aaf_dir.mkdir(parents=True, exist_ok=True)
            page_a = "architecture/a.md"
            page_b = "architecture/b.md"
            page_c = "architecture/c.md"
            for rel, body in (
                (page_a, "# Page A\nUpstream domain contract.\n"),
                (page_b, "# Page B\nConsumes [Page A](a.md).\n"),
                (page_c, "# Page C\nCompletely independent context.\n"),
            ):
                target = ws / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body, encoding="utf-8")

            layout.path("tree_preview").write_text(
                json.dumps(
                    {
                        "nodes": [
                            {"path": page_a, "owner_skill": "system-architect-agent"},
                            {"path": page_b, "owner_skill": "system-architect-agent", "depends_on": [page_a]},
                            {"path": page_c, "owner_skill": "system-architect-agent"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            layout.path("canonical_ledger").write_text(json.dumps({"normative_clauses": []}), encoding="utf-8")
            layout.path("page_lineage").write_text(
                json.dumps({"schema_version": "aaf-page-lineage/v1", "pages": {page_a: {}, page_b: {}, page_c: {}}}),
                encoding="utf-8",
            )

            impact = compute_impact(ws, {"changed": [], "added": [], "removed": []}, changed_pages=[page_a])
            self.assertEqual(impact["pages"], [page_a, page_b])
            self.assertEqual(impact["unaffected_pages"], [page_c])
            self.assertFalse(impact["reharvest_required"])

    def test_person_edit_requires_dependent_rereview_and_makes_finalized_receipt_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            repo = ContractRepository(REPO_ROOT)
            gateway = UnifiedJevGateway()
            fc = FrameCatalog(ws, plugin_root=REPO_ROOT)
            prev = app_ports.bind_ports(frame_catalog=fc)
            try:
                written = materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=repo,
                    jev_gateway=gateway,
                    frame_catalog=fc,
                    asset_resolver=AssetResolver(ws, plugin_root=REPO_ROOT),
                    run_id="run-person-edit",
                )
            finally:
                if prev.get("frame_catalog") is not None:
                    app_ports.bind_ports(frame_catalog=prev["frame_catalog"])

            rel_pages = sorted(p.relative_to(ws).as_posix() for p in written)
            self.assertGreaterEqual(len(rel_pages), 3)
            page_a, page_b, page_c = rel_pages[0], rel_pages[1], rel_pages[2]

            # Wire page_b -> page_a via both tree_preview depends_on and a real markdown link; leave page_c unrelated.
            rel_link = os.path.relpath(ws / page_a, (ws / page_b).parent).replace("\\", "/")
            b_path = ws / page_b
            b_text = b_path.read_text(encoding="utf-8") + f"\nSee upstream [{page_a}]({rel_link}).\n"
            b_path.write_text(b_text, encoding="utf-8")
            store = RevisionStore(layout_for(ws))
            store.record_worker_commit(page_b, b_text, agent_id="author", job_id="wave:b-link", reason="link")

            # Initial Stage 4 PASS covers all pages before the person edit.
            lineage = CriticLineage(ws, repo)
            job_id = lineage.plan.job_id("review")
            lineage.accept(job_id, "test-critic", _critic_pass_payload())
            self.assertEqual(lineage.status()["state"], "PASSED")

            svc = Stage4VerificationService(ws, contracts_repo=repo, gateway=gateway)

            # Person edits page_a between Stage 3 and Stage 4 finalization.
            a_path = ws / page_a
            a_edited = a_path.read_text(encoding="utf-8") + "\n<!-- person edited upstream -->\n"
            a_path.write_text(a_edited, encoding="utf-8")
            sync_disk_revisions(ws, run_id="run-person-edit")

            st = lineage.status()
            self.assertEqual(st["state"], "NEEDS_CRITIC")
            self.assertIn(page_a, st["impacted_pages"])
            self.assertIn(page_b, st["impacted_pages"])
            self.assertNotIn(page_c, st["impacted_pages"])
            job_spec = lineage.job()
            job_input = job_spec["details"]["input"] if "details" in job_spec else job_spec["input"]
            self.assertEqual(job_input["impacted_pages"], st["impacted_pages"])
            self.assertEqual(svc.person_edit_impact()["impacted_pages"], st["impacted_pages"])

            # Cannot finalize while person edit + dependent page_b are unreviewed.
            with self.assertRaises(PipelineError) as block_exc:
                finalize_and_sign_receipt(svc, "run-person-edit")
            self.assertEqual(block_exc.exception.code, "ERR-CRITIC-RESULT-MISSING")

            # Narrow PASS covering only page_a (omitting dependent page_b) is refused fail-closed.
            with self.assertRaises(SchemaError) as narrow_exc:
                lineage.accept(job_id, "test-critic", _critic_pass_payload(reviewed_pages=[page_a]))
            self.assertEqual(narrow_exc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

            # PASS covering both [page_a, page_b] clears re-review and allows FINALIZED_DONE.
            lineage.accept(job_id, "test-critic", _critic_pass_payload(reviewed_pages=[page_a, page_b]))
            self.assertEqual(lineage.status()["state"], "PASSED")
            receipt = finalize_and_sign_receipt(svc, "run-person-edit")
            self.assertEqual(receipt.status, "FINALIZED_DONE")
            self.assertEqual(svc.verify_completion_receipt()["status"], "VERIFIED")

            # After FINALIZED_DONE, person edits page_a -> verify_completion_receipt() returns STALE naming page_a.
            a_path.write_text(a_edited + "\n<!-- post-finalize person edit -->\n", encoding="utf-8")
            stale_verdict = svc.verify_completion_receipt()
            self.assertEqual(stale_verdict["verdict"], "STALE")
            self.assertIn(page_a, stale_verdict["changed_paths"])
            self.assertIn(page_b, stale_verdict.get("impacted_pages", []))
