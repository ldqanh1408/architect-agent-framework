"""Stage 4 normalized findings model tests (SPEC_09 S09.4, task P07-08)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.stages.registry import StageRequest
from architect_framework.application.stages.stage4_findings import (
    FINDING_STATUSES,
    Finding,
    dag_report_to_findings,
    load_lineage_findings,
    normalize_finding,
)
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.application.stages.stage_runner_steps import Stage4Handler
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import SchemaError, StateCorruptError
from architect_framework.interfaces.mcp.tools_jobs_checks import step08_check_content
from tests.e2e.critic_support import finding, project_at_stage4, run_critic
from tests.e2e.critic_worker import critic_worker


def _read_lineage(project: Path) -> dict:
    return json.loads((project / ".aaf" / "reviews" / "critic-lineage.json").read_text(encoding="utf-8"))


class FindingsModelTests(unittest.TestCase):
    def test_statuses_are_only_open_and_resolved(self) -> None:
        self.assertEqual(FINDING_STATUSES, ("OPEN", "RESOLVED"))
        for bad in ("ACCEPTED", "IGNORED", "CLOSED", ""):
            with self.assertRaises(SchemaError) as caught:
                Finding(
                    finding_id="fnd-000000000001",
                    page="architecture/overview.md",
                    severity="major",
                    check_id="CRIT-01",
                    message="Needs more detail.",
                    status=bad,
                )
            self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_normalize_finding_accepts_canonical_and_legacy_shapes(self) -> None:
        canonical = normalize_finding(
            {
                "page": "architecture/overview.md",
                "clause": "S09.4",
                "severity": "blocker",
                "check_id": "CIT-01",
                "message": "Internal path cited.",
                "evidence": [{"kind": "quote", "line": 6, "quote": ".aaf/state/run.json"}],
                "status": "OPEN",
            },
            page_revision="rev-001",
        )
        self.assertTrue(canonical["finding_id"].startswith("fnd-"))
        self.assertEqual(canonical["page"], "architecture/overview.md")
        self.assertEqual(canonical["clause"], "S09.4")
        self.assertEqual(canonical["check_id"], "CIT-01")
        self.assertEqual(canonical["status"], "OPEN")
        self.assertEqual(canonical["opened_at_revision"], "rev-001")
        self.assertEqual(len(canonical["evidence"]), 1)

        legacy = normalize_finding(
            {
                "target_page": "architecture/a.md",
                "severity": "major",
                "error_code": "ERR-DETAIL",
                "message": "Missing boundary.",
                "evidence_quotes": ["Section 2 is empty."],
            }
        )
        self.assertEqual(legacy["page"], "architecture/a.md")
        self.assertEqual(legacy["target_page"], "architecture/a.md")
        self.assertEqual(legacy["check_id"], "ERR-DETAIL")
        self.assertEqual(legacy["error_code"], "ERR-DETAIL")
        self.assertEqual(legacy["status"], "OPEN")
        self.assertEqual(legacy["evidence"], [{"kind": "quote", "quote": "Section 2 is empty."}])

    def test_accepted_status_rejected_in_normalize_and_persisted_lineage(self) -> None:
        with self.assertRaises(SchemaError) as caught:
            normalize_finding(
                {
                    "page": "architecture/overview.md",
                    "severity": "minor",
                    "check_id": "CRIT-02",
                    "message": "Waive me.",
                    "status": "ACCEPTED",
                }
            )
        self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ensure_aaf_dir(ws)
            lineage = CriticLineage(ws)
            path = layout_for(ws).path("critic_lineage")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "schema_version": "aaf-critic-lineage/v1",
                        "attempts": [
                            {
                                "attempt": 1,
                                "parent_attempt": None,
                                "triggered_by": [],
                                "verdict": "FAIL",
                                "findings": [
                                    {
                                        "finding_id": "fnd-123456789abc",
                                        "page": "architecture/overview.md",
                                        "target_page": "architecture/overview.md",
                                        "severity": "minor",
                                        "check_id": "CRIT-02",
                                        "message": "Waived",
                                        "evidence": [],
                                        "status": "ACCEPTED",
                                    }
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(StateCorruptError):
                lineage.attempts()

    def test_critic_fail_verdict_stores_normalized_findings_in_lineage(self) -> None:
        page = "architecture/00-plan/concern-inventory.md"
        fail_item = finding(page)
        fail_item["clause"] = "S09.4"
        fail_item["evidence_quotes"] = ["Section 4 is empty."]
        dag_identity = normalize_finding(fail_item)["finding_id"]
        fail_item["finding_id"] = dag_identity
        driver, project = project_at_stage4({"review": critic_worker((("FAIL", [fail_item]),))})
        result = run_critic(driver)
        self.assertEqual(result["status"], "ACCEPTED")

        record = _read_lineage(project)
        attempt_findings = record["attempts"][0]["findings"]
        self.assertEqual(len(attempt_findings), 1)
        stored = attempt_findings[0]
        self.assertTrue(stored["finding_id"].startswith("fnd-"))
        self.assertNotEqual(stored["finding_id"], dag_identity)
        self.assertEqual(stored["page"], page)
        self.assertEqual(stored["clause"], "S09.4")
        self.assertEqual(stored["severity"], fail_item["severity"])
        self.assertEqual(stored["check_id"], fail_item["error_code"])
        self.assertEqual(stored["message"], fail_item["message"])
        self.assertTrue(isinstance(stored["evidence"], list) and len(stored["evidence"]) >= 1)
        self.assertEqual(stored["status"], "OPEN")

        top = load_lineage_findings(project)
        self.assertEqual(len(top), 1)
        self.assertEqual(top[0]["finding_id"], stored["finding_id"])
        self.assertEqual(top[0]["status"], "OPEN")

    def test_critic_rejects_accepted_finding_status_fail_closed(self) -> None:
        page = "architecture/00-plan/concern-inventory.md"
        bad = finding(page)
        bad["status"] = "ACCEPTED"
        payload = {
            "schema_version": "ReviewCriticResult/v1",
            "status": "COMPLETED",
            "verdict": "FAIL",
            "findings": [bad],
        }
        with self.assertRaises(SchemaError) as caught:
            CriticLineage._validated(payload)
        self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_critic_cannot_supply_resolved_status_or_runtime_revision(self) -> None:
        page = "architecture/00-plan/concern-inventory.md"
        tools = SimpleNamespace(_pending_reviews=lambda _job, _payload: frozenset({"critic"}))
        for fields in (
            {"status": "RESOLVED"},
            {"opened_at_revision": "previous"},
            {"resolved_at_revision": "latest"},
            {"page": "architecture/a-different-page.md"},
            {"target_path": "architecture/a-different-page.md"},
        ):
            with self.subTest(fields=fields):
                payload = {
                    "schema_version": "ReviewCriticResult/v1",
                    "status": "COMPLETED",
                    "verdict": "FAIL",
                    "findings": [{**finding(page), **fields}],
                }
                with self.assertRaises(SchemaError) as caught:
                    CriticLineage._validated(payload)
                self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
                with self.assertRaises(SchemaError) as preflight:
                    step08_check_content(tools, "review:critic", {}, {}, payload)
                self.assertEqual(preflight.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_critic_preflight_checks_all_normalized_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = "architecture/existing.md"
            (root / "architecture").mkdir()
            (root / existing).write_text("# Existing\n", encoding="utf-8")
            tools = SimpleNamespace(workspace_root=root, _pending_reviews=lambda _job, _payload: frozenset({"critic"}))
            canonical = finding(existing)
            canonical["page"] = canonical.pop("target_page")
            payload = {
                "schema_version": "ReviewCriticResult/v1",
                "status": "COMPLETED",
                "verdict": "FAIL",
                "findings": [finding(existing), canonical],
            }
            self.assertEqual(step08_check_content(tools, "review:critic", {}, {}, payload), {"critic"})
            canonical["page"] = "architecture/missing.md"
            with self.assertRaises(SchemaError) as caught:
                step08_check_content(tools, "review:critic", {}, {}, payload)
            self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
            self.assertFalse((root / ".aaf").exists())

    def test_dag_report_to_findings_maps_dtg_and_cit_checks(self) -> None:
        violations = [
            "DTG-01 Orphan page detected: architecture/orphan.md",
            "DTG-02 Cycle detected: architecture/a.md -> architecture/b.md -> architecture/a.md",
            "DTG-03 Broken internal link: architecture/a.md references missing architecture/missing.md",
            "DTG-04 Clause REQ-1 has no citing page in architecture tree",
            "DTG-05 Stub page detected: architecture/stub.md",
            "DTG-06 Generated page has no matching plan owner: architecture/rogue.md",
            "DTG-07 Source snapshot invalid: digest mismatch",
            "DTG-08 Near-duplicate pages detected: architecture/a.md and architecture/b.md (score=0.92)",
            "DTG-09 [CIT-01] architecture/overview.md:6: internal runtime path '.aaf/state/run.json' cited",
            "DTG-10 Ten-section spine incomplete: architecture/a.md has 3/10 sections",
        ]
        heads = {"architecture/overview.md": "rev-overview-1"}
        findings = dag_report_to_findings(violations, heads=heads)
        self.assertEqual(len(findings), 10)
        by_check = {f["check_id"]: f for f in findings}
        for code in ("DTG-01", "DTG-02", "DTG-03", "DTG-04", "DTG-05", "DTG-06", "DTG-07", "DTG-08", "CIT-01", "DTG-10"):
            self.assertIn(code, by_check)
            self.assertEqual(by_check[code]["status"], "OPEN")
            self.assertTrue(by_check[code]["finding_id"].startswith("fnd-"))
            self.assertTrue(len(by_check[code]["evidence"]) >= 1)
        self.assertEqual(by_check["DTG-04"]["clause"], "REQ-1")
        self.assertEqual(by_check["CIT-01"]["page"], "architecture/overview.md")
        self.assertEqual(by_check["CIT-01"]["line"], 6)
        self.assertEqual(by_check["CIT-01"]["opened_at_revision"], "rev-overview-1")

    def test_stage4_persists_dag_findings_and_read_only_verify_does_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ensure_aaf_dir(ws)
            page = ws / "architecture" / "overview.md"
            page.parent.mkdir(parents=True, exist_ok=True)
            content = "# Overview\n\n## 1. Context\nSee `.aaf/state/run.json`.\n"
            page.write_text(content, encoding="utf-8")
            store = RevisionStore(layout_for(ws))
            old_rev = store.record_runtime_rewrite("architecture/overview.md", "# Overview", reason="init", now=1.0)
            rev = store.record_runtime_rewrite(
                "architecture/overview.md", content, reason="edit", base_revision=old_rev.revision_id, now=2.0
            )

            svc = Stage4VerificationService(ws)
            lineage_path = layout_for(ws).path("critic_lineage")
            self.assertFalse(lineage_path.exists())

            report = svc.verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertTrue(len(report.findings) >= 1)
            self.assertFalse(lineage_path.exists(), "verify_dag() default must remain read-only")

            cit = [f for f in report.findings if f["check_id"] == "CIT-01"]
            self.assertEqual(len(cit), 1)
            self.assertEqual(cit[0]["page"], "architecture/overview.md")
            self.assertEqual(cit[0]["status"], "OPEN")
            self.assertEqual(cit[0]["opened_at_revision"], rev.revision_id)
            self.assertTrue(len(cit[0]["evidence"]) >= 1)

            lineage_path.parent.mkdir(parents=True, exist_ok=True)
            legacy_attempt = {
                "attempt": 1,
                "verdict": "FAIL",
                "pages_digest": "legacy-digest",
                "findings": [{
                    "target_page": "architecture/overview.md",
                    "severity": "major",
                    "error_code": "ERR-SPINE-INCOMPLETE",
                    "message": "Legacy finding",
                }],
            }
            prior_record = {
                "schema_version": "aaf-critic-lineage/v1",
                "attempts": [legacy_attempt],
                "metadata": {"kept": True},
            }
            lineage_path.write_text(json.dumps(prior_record), encoding="utf-8")
            runner = Stage4Handler(StageExecutionService(ws))
            request = StageRequest(run_id="findings-model")
            output = runner.run(request)
            self.assertEqual(output["status"], "VERIFICATION_FAILED")
            persisted = load_lineage_findings(ws)
            self.assertEqual(persisted, report.findings)
            self.assertEqual(_read_lineage(ws), {**prior_record, "findings": persisted})

            before = lineage_path.read_bytes(), lineage_path.stat().st_mtime_ns
            self.assertEqual(runner.run(request)["status"], "VERIFICATION_FAILED")
            self.assertEqual((lineage_path.read_bytes(), lineage_path.stat().st_mtime_ns), before)

            lineage_path.write_text(json.dumps({**prior_record, "findings": "corrupt"}), encoding="utf-8")
            corrupt = lineage_path.read_bytes()
            with self.assertRaises(StateCorruptError):
                runner.run(request)
            self.assertEqual(lineage_path.read_bytes(), corrupt)
