"""Stage 4 findings lifecycle tests: revision gate, no ACCEPTED, receipt unresolved_items (SPEC_09 S09.4, P07-09)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService, spec_for_question
from architect_framework.application.stages.stage4_findings import (
    dag_report_to_findings,
    load_lineage_findings,
    normalize_finding,
    read_page_heads,
)
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_receipt import finalize_and_sign_receipt
from architect_framework.application.stages.stage4_verify import Stage4VerificationService, rework_exhausted_question
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.e2e_support import materialize_valid_pipeline_evidence

REPO_ROOT = Path(__file__).resolve().parent.parent


def _build_stage3_workspace(ws: Path, *, run_id: str = "run-lifecycle") -> tuple[ContractRepository, Stage4VerificationService, list[str]]:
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
            run_id=run_id,
        )
    finally:
        if prev.get("frame_catalog") is not None:
            app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
    svc = Stage4VerificationService(ws, contracts_repo=repo, gateway=gateway)
    rel_pages = sorted(p.relative_to(ws).as_posix() for p in written)
    return repo, svc, rel_pages


def _critic_payload(verdict: str, findings: list[dict] | None = None) -> dict:
    return {
        "schema_version": "ReviewCriticResult/v1",
        "status": "COMPLETED",
        "target_page": "architecture/",
        "verdict": verdict,
        "findings": list(findings or []),
    }


class FindingsLifecycleTests(unittest.TestCase):
    def test_finding_cannot_close_without_new_revision_or_by_disk_edit_alone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            repo, _, pages = _build_stage3_workspace(ws)
            page = pages[0]
            store = RevisionStore(layout_for(ws))
            rev1 = store.head(page)
            self.assertIsNotNone(rev1)
            assert rev1 is not None

            lineage = CriticLineage(ws, repo)
            job_id = lineage.plan.job_id("review")
            fail_finding = {
                "page": page,
                "severity": "major",
                "check_id": "CIT-01",  # The provenance is the critic job, even with a shared check code.
                "message": "Boundary details are incomplete.",
                "evidence_quotes": ["Section 4 lacks interface boundaries."],
            }
            res1 = lineage.accept(job_id, "test-critic", _critic_payload("FAIL", [fail_finding]))
            self.assertEqual(res1["status"], "REWORK")
            opened = load_lineage_findings(ws)
            self.assertEqual(len(opened), 1)
            self.assertEqual(opened[0]["status"], "OPEN")
            self.assertEqual(opened[0]["opened_at_revision"], rev1.revision_id)

            # 1. Re-running critic with PASS without any new revision keeps finding OPEN.
            lineage.accept(job_id, "test-critic", _critic_payload("PASS", []))
            after_same_rev = load_lineage_findings(ws)
            self.assertEqual(after_same_rev[0]["status"], "OPEN")
            self.assertNotIn("resolved_at_revision", after_same_rev[0])

            # 2. Editing page text on disk WITHOUT committing a new revision + re-running PASS keeps finding OPEN.
            target = ws / page
            updated_text = target.read_text(encoding="utf-8") + "\n<!-- unrevisioned edit -->\n"
            target.write_text(updated_text, encoding="utf-8")
            self.assertEqual(store.head(page).revision_id, rev1.revision_id)  # type: ignore[union-attr]
            lineage.accept(job_id, "test-critic", _critic_payload("PASS", []))
            after_disk_edit = load_lineage_findings(ws)
            self.assertEqual(after_disk_edit[0]["status"], "OPEN")
            self.assertNotIn("resolved_at_revision", after_disk_edit[0])

            # 3. Committing a new revision AND re-reviewing with PASS closes OPEN -> RESOLVED.
            rework_text = updated_text + "\n<!-- committed rework -->\n"
            target.write_text(rework_text, encoding="utf-8")
            rev2 = store.record_worker_commit(
                page,
                rework_text,
                agent_id="author-rework",
                job_id="wave:rework",
                base_revision=rev1.revision_id,
                reason="rework",
            )
            self.assertNotEqual(rev2.revision_id, rev1.revision_id)
            lineage.accept(job_id, "test-critic", _critic_payload("PASS", []))
            after_rev2 = load_lineage_findings(ws)
            self.assertEqual(after_rev2[0]["status"], "RESOLVED")
            self.assertEqual(after_rev2[0]["opened_at_revision"], rev1.revision_id)
            self.assertEqual(after_rev2[0]["resolved_at_revision"], rev2.revision_id)

    def test_dag_finding_closes_only_after_new_committed_revision_and_passing_recheck(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _, svc, pages = _build_stage3_workspace(ws)
            page = pages[0]
            store = RevisionStore(layout_for(ws))
            target = ws / page
            original = target.read_text(encoding="utf-8")
            broken = original + "\nRuntime internals live in `.aaf/state/run.json`.\n"
            target.write_text(broken, encoding="utf-8")
            rev_broken = store.record_runtime_rewrite(page, broken, reason="inject_cit")

            rep_fail = svc.verify_dag(record_findings=True)
            self.assertEqual(rep_fail.status, "FAIL")
            cit = [f for f in load_lineage_findings(ws) if f["check_id"] == "CIT-01"]
            self.assertEqual(len(cit), 1)
            self.assertEqual(cit[0]["status"], "OPEN")
            self.assertEqual(cit[0]["opened_at_revision"], rev_broken.revision_id)

            # Fix disk WITHOUT committing a new revision -> DAG check passes on disk,
            # but CIT-01 MUST stay OPEN because disk != head / no new revision committed.
            target.write_text(original, encoding="utf-8")
            rep_uncommitted = svc.verify_dag(record_findings=True)
            self.assertEqual(rep_uncommitted.status, "PASS")
            still_open = [f for f in load_lineage_findings(ws) if f["check_id"] == "CIT-01"]
            self.assertEqual(still_open[0]["status"], "OPEN")

            # Commit new revision matching disk and re-run verify_dag(record_findings=True) -> RESOLVED.
            rev_fixed = store.record_runtime_rewrite(page, original, base_revision=rev_broken.revision_id, reason="fix_cit")
            rep_committed = svc.verify_dag(record_findings=True)
            self.assertEqual(rep_committed.status, "PASS")
            closed = [f for f in load_lineage_findings(ws) if f["check_id"] == "CIT-01"]
            self.assertEqual(closed[0]["status"], "RESOLVED")
            self.assertEqual(closed[0]["resolved_at_revision"], rev_fixed.revision_id)

    def test_workspace_dag_finding_requires_a_new_checked_page_revision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ensure_aaf_dir(ws)
            page = "architecture/overview.md"
            target = ws / page
            target.parent.mkdir()
            target.write_text("# First", encoding="utf-8")
            store = RevisionStore(layout_for(ws))
            first = store.record_runtime_rewrite(page, "# First", reason="first", now=1.0)
            lineage = CriticLineage(ws)
            findings = dag_report_to_findings(["DTG-07 Source drift"], heads=read_page_heads(ws))
            lineage.record_dag_findings(findings, {"DTG-07_no_source_drift": {"passed": False}})
            passed = {"DTG-07_no_source_drift": {"passed": True}}
            lineage.record_dag_findings([], passed)
            self.assertEqual(load_lineage_findings(ws)[0]["status"], "OPEN")

            target.write_text("# Revised", encoding="utf-8")
            lineage.record_dag_findings([], passed)
            self.assertEqual(load_lineage_findings(ws)[0]["status"], "OPEN")

            store.record_runtime_rewrite(page, "# Revised", base_revision=first.revision_id, reason="revision", now=2.0)
            lineage.record_dag_findings([], passed)
            resolved = load_lineage_findings(ws)[0]
            self.assertEqual(resolved["status"], "RESOLVED")
            self.assertNotEqual(resolved["resolved_at_revision"], resolved["opened_at_revision"])

    def test_accepted_status_and_accept_findings_interactions_rejected(self) -> None:
        with self.assertRaises(SchemaError) as caught:
            normalize_finding({"page": "architecture/a.md", "severity": "minor", "check_id": "C-1", "message": "m", "status": "ACCEPTED"})
        self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ensure_aaf_dir(ws)
            svc = InteractionService(ws)
            for bad_q in (
                {"id": "accept_findings", "type": "SELECTION", "prompt": "Accept open findings?", "options": [{"option_id": "accept", "label": "Accept"}]},
                {"id": "review_choice", "type": "SELECTION", "subject_kind": "finding_acceptance", "prompt": "Proceed?"},
                {"id": "review_choice", "type": "SELECTION", "prompt": "Choose", "options": [{"option_id": "accept_open_findings", "label": "Waive"}]},
                {"id": "review_choice", "type": "CLARIFICATION", "status": "ACCEPTED", "prompt": "Waive?"},
            ):
                with self.assertRaises(SchemaError) as err:
                    spec_for_question(bad_q, run_id="run-1")
                self.assertEqual(err.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
                with self.assertRaises(SchemaError) as err2:
                    svc.raise_for_question(bad_q, run_id="run-1", workspace_id="ws-1", state_version=1)
                self.assertEqual(err2.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        q = rework_exhausted_question(["architecture/a.md"], attempt=4, rounds_used=3)
        self.assertEqual([o["option_id"] for o in q["options"]], ["extra_round", "stop"])

    def test_open_blocker_blocks_finalize_and_open_non_blocker_appears_in_unresolved_items(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            repo, svc, pages = _build_stage3_workspace(ws, run_id="run-blocker")
            page = pages[0]
            lineage = CriticLineage(ws, repo)
            job_id = lineage.plan.job_id("review")
            blocker = {
                "page": page,
                "severity": "blocker",
                "check_id": "CRIT-BLOCK",
                "message": "Critical omission blocks release.",
                "evidence_quotes": ["Missing auth control."],
            }
            lineage.accept(job_id, "test-critic", _critic_payload("FAIL", [blocker]))
            # Critic PASS without a new revision keeps blocker OPEN.
            lineage.accept(job_id, "test-critic", _critic_payload("PASS", []))
            self.assertEqual(lineage.status()["state"], "PASSED")
            self.assertEqual(load_lineage_findings(ws)[0]["status"], "OPEN")

            with self.assertRaises(PipelineError) as caught:
                finalize_and_sign_receipt(svc, "run-blocker")
            self.assertEqual(caught.exception.code, "ERR-STAGE-EVIDENCE-BLOCKED")
            self.assertFalse(layout_for(ws).path("completion_receipt").exists())

        with tempfile.TemporaryDirectory() as tmp2:
            ws2 = Path(tmp2)
            repo2, svc2, pages2 = _build_stage3_workspace(ws2, run_id="run-nonblocker")
            page2 = pages2[0]
            lineage2 = CriticLineage(ws2, repo2)
            job_id2 = lineage2.plan.job_id("review")
            major = {
                "page": page2,
                "severity": "major",
                "check_id": "CRIT-MAJOR",
                "message": "Clarify sequence ordering.",
                "evidence_quotes": ["Diagram could note retries."],
            }
            lineage2.accept(job_id2, "test-critic", _critic_payload("FAIL", [major]))
            # Critic PASS without a new revision leaves major finding OPEN.
            lineage2.accept(job_id2, "test-critic", _critic_payload("PASS", []))
            open_items = load_lineage_findings(ws2)
            self.assertEqual(len(open_items), 1)
            self.assertEqual(open_items[0]["status"], "OPEN")

            receipt = finalize_and_sign_receipt(svc2, "run-nonblocker")
            self.assertEqual(receipt.status, "FINALIZED_DONE")
            self.assertEqual(len(receipt.unresolved_items), 1)
            self.assertEqual(receipt.unresolved_items[0]["finding_id"], open_items[0]["finding_id"])
            self.assertEqual(receipt.unresolved_items[0]["status"], "OPEN")
            self.assertEqual(svc2.verify_completion_receipt()["status"], "VERIFIED")

            # Tampering unresolved_items to [] must be diagnosed as tampered on unresolved_items.
            rpath = layout_for(ws2).path("completion_receipt")
            raw = json.loads(rpath.read_text(encoding="utf-8"))
            raw["unresolved_items"] = []
            rpath.write_text(json.dumps(raw), encoding="utf-8")
            verdict = svc2.verify_completion_receipt()
            self.assertEqual(verdict["status"], "INVALID_SIGNATURE")
            self.assertIn("unresolved_items", verdict["tampered_fields"])
