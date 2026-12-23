"""Stage 1 audit as a dispatched job through the public MCP tools (task M1-05, tier T2)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.document_language import write_document_language
from architect_framework.application.stages.stage1_audit import Stage1Audit
from architect_framework.infrastructure.contracts.repository import ContractRepository
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.e2e.test_decision_ladder_flow import verdict_worker

# M2-06: Stage 1 reads structure, not phrases, so the endpoints and the table are written as the structured blocks
# a real document would carry (an OpenAPI fragment and DDL) instead of prose lines the old keyword table guessed at.
ORDERS = (
    "# Orders\n\nThe orders service SHALL accept new orders from customers.\n"
    "The orders service MUST reject an order without a customer.\n\n"
    "## Interface\n\n```yaml\nopenapi: 3.0.0\ninfo: {title: Orders, version: 1.0.0}\npaths:\n"
    "  /orders:\n    post: {summary: Create an order}\n    get: {summary: List orders}\n```\n\n"
    "## Data\n\n```sql\nCREATE TABLE orders (id int, customer text);\n```\n"
)


def audit_worker(*, sample: bool = True, claim_no_disagreements: bool = False):
    """A scripted independent auditor: samples the units, checks each clause against its unit, reports."""

    def work(action: Mapping[str, Any], project: Path) -> WorkerResult:
        from architect_framework.domain.utils.source_encoding import read_source_file, split_normalized_lines

        job_input = action["details"]["input"]
        units = json.loads((project / job_input["source_units"]).read_text(encoding="utf-8"))
        units = units.get("units", []) if isinstance(units, dict) else units
        ledger = json.loads((project / job_input["ledger"]).read_text(encoding="utf-8"))
        by_id = {u["unit_id"]: u for u in units}
        clauses = ledger["normative_clauses"]

        def anchored(c: Mapping[str, Any]) -> bool:
            """Every anchor re-reads the real file lines and hashes to the recorded digest."""
            for a in c.get("anchors", []):
                path = project / a["file"]
                if not path.is_file():
                    return False
                decoded = read_source_file(path)
                if not decoded.ok or decoded.text is None:
                    return False
                lines = split_normalized_lines(decoded.text)[a["line_start"] - 1 : a["line_end"]]
                if hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest() != a["sha256"]:
                    return False
            return True

        bad = [
            c
            for c in clauses
            if not anchored(c)
            or not any(c["summary"] in by_id[u]["content"] for u in c["source_unit_ids"] if u in by_id)
        ]
        selected = (
            list(job_input["sample_manifest"])
            if isinstance(job_input.get("sample_manifest"), list) and job_input["sample_manifest"]
            else [u["unit_id"] for u in units]
        )
        report: dict[str, Any] = {
            "schema_version": "HarvestAuditReport/v1",
            "status": "PASS" if not bad else "REJECT",
            "audit_sample_units": selected if sample else [],
            "sampled_claims_count": len(clauses),
            "verified_claims_count": len(clauses) - len(bad),
            "disagreements": []
            if claim_no_disagreements
            else [{"claim_id": c["clause_id"], "reason": "not in unit"} for c in bad],
            "precision": 1.0,
            "recall": 1.0,
        }
        if isinstance(job_input.get("audit_seed"), int):
            report["audit_seed"] = job_input["audit_seed"]
        return WorkerResult(payload=report)

    return work


class Stage1AuditFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        (self.project / "docs").mkdir()
        (self.project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")

    def _to_stage1(self, driver: HostDriver) -> dict[str, Any]:
        write_document_language("en", self.project)
        started = driver.call("architect_run_start", goal="document the orders service", profile="standard")
        driver.run_worker(started["action"])
        driver.call("architect_run_step")
        # M2-04: Stage 0 asks for the bounded contexts after the reviewer; the ORDERS document project has "orders".
        stepped = driver.reply("contexts", "orders")
        self.assertEqual(stepped["state"], "STAGE1_HARVESTING")
        return driver.call("architect_run_step")

    def test_stage1_asks_for_an_independent_audit_instead_of_auditing_itself(self) -> None:
        driver = HostDriver(self.project, workers={"decide": verdict_worker()})
        awaiting = self._to_stage1(driver)
        action = awaiting["action"]
        self.assertEqual(
            (awaiting["state"], action["action"], action["job_id"]), ("STAGE1_HARVESTING", "DISPATCH", "audit:harvest")
        )
        self.assertTrue(action["lease"]["signature"])
        self.assertNotEqual(action["target_agent"], "harvester-analyst-agent")
        self.assertFalse((self.project / ".aaf" / "harvest-audit-report.json").exists())
        self.assertFalse((self.project / ".aaf" / "blocked" / "stage1-evidence-incomplete.json").exists())

    def test_asking_again_while_the_audit_is_absent_dispatches_it_again_and_never_blocks(self) -> None:
        driver = HostDriver(self.project, workers={"decide": verdict_worker()})
        first = self._to_stage1(driver)
        second = driver.call("architect_run_step")
        self.assertEqual(second["action"]["job_id"], first["action"]["job_id"])
        self.assertEqual(second["state"], "STAGE1_HARVESTING")

    def test_a_valid_audit_report_lets_the_run_reach_stage2(self) -> None:
        driver = HostDriver(self.project, workers={"decide": verdict_worker(), "audit": audit_worker()})
        awaiting = self._to_stage1(driver)
        completed = driver.run_worker(awaiting["action"])
        self.assertTrue(completed["audit"]["audit_passed"])
        stepped = driver.call("architect_run_step")
        self.assertEqual(stepped["state"], "STAGE2_TREE_PROPOSED")
        report = json.loads((self.project / ".aaf" / "harvest-audit-report.json").read_text(encoding="utf-8"))
        self.assertEqual((report["independent"], report["job_id"]), (True, "audit:harvest"))

    def test_a_report_that_sampled_nothing_is_refused_and_the_job_stays_open(self) -> None:
        driver = HostDriver(self.project, workers={"decide": verdict_worker(), "audit": audit_worker(sample=False)})
        awaiting = self._to_stage1(driver)
        completed = driver.run_worker(awaiting["action"])
        self.assertFalse(completed["audit"]["audit_passed"])
        self.assertIn("sampled nothing", " ".join(completed["audit"]["problems"]))
        again = driver.call("architect_run_step")
        self.assertEqual((again["state"], again["action"]["action"]), ("STAGE1_HARVESTING", "DISPATCH"))

    def test_an_audit_job_outside_stage1_is_refused(self) -> None:
        driver = HostDriver(self.project)
        lease = driver.server.lease_manager.mint_lease(
            "run-latest", "audit:harvest", "harvest-auditor-agent", "", [".aaf/jobs/**"]
        )
        with self.assertRaises(ToolError):
            driver.call(
                "architect_job_complete",
                job_id="audit:harvest",
                agent_id="harvest-auditor-agent",
                payload={"x": 1},
                lease_token=lease.__dict__,
            )

    def test_sample_manifest_is_deterministic_from_run_id(self) -> None:
        aaf = self.project / ".aaf"
        aaf.mkdir()
        units = [
            {
                "unit_id": f"su-{i:02d}",
                "content": f"Unit {i} text",
                "digest": hashlib.sha256(f"Unit {i} text".encode("utf-8")).hexdigest(),
            }
            for i in range(1, 13)
        ]
        (aaf / "source-units.json").write_text(json.dumps(units), encoding="utf-8")
        (aaf / "canonical-architecture-ledger.json").write_text(json.dumps({"normative_clauses": []}), encoding="utf-8")
        repo = ContractRepository(Path(__file__).resolve().parents[2])
        audit_a1 = Stage1Audit(self.project, aaf, contracts_repo=repo, run_id="run-alpha")
        audit_a2 = Stage1Audit(self.project, aaf, contracts_repo=repo, run_id="run-alpha")
        audit_b = Stage1Audit(self.project, aaf, contracts_repo=repo, run_id="run-beta")
        job_a1 = audit_a1.job()["input"]
        job_a2 = audit_a2.job()["input"]
        job_b = audit_b.job()["input"]
        self.assertEqual(job_a1["audit_seed"], job_a2["audit_seed"])
        self.assertEqual(job_a1["sample_manifest"], job_a2["sample_manifest"])
        self.assertNotEqual(job_a1["audit_seed"], job_b["audit_seed"])
        self.assertNotEqual(job_a1["sample_manifest"], job_b["sample_manifest"])
        self.assertTrue(0 < len(job_a1["sample_manifest"]) < len(units))


class Stage1AuditTrustTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.project = Path(cls._tmp.name)
        (cls.project / "docs").mkdir()
        (cls.project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        write_document_language("en", cls.project)
        cls.driver = HostDriver(cls.project, workers={"decide": verdict_worker()})
        started = cls.driver.call("architect_run_start", goal="document the orders service", profile="standard")
        cls.driver.run_worker(started["action"])
        cls.driver.call("architect_run_step")
        stepped = cls.driver.reply("contexts", "orders")
        assert stepped["state"] == "STAGE1_HARVESTING"
        cls.driver.call("architect_run_step")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _fresh_action(self) -> dict[str, Any]:
        report_path = self.project / ".aaf" / "harvest-audit-report.json"
        report_path.unlink(missing_ok=True)
        stepped = self.driver.call("architect_run_step")
        self.assertEqual((stepped["state"], stepped["action"]["action"]), ("STAGE1_HARVESTING", "DISPATCH"))
        return dict(stepped["action"])

    def test_forged_audit_result_is_refused(self) -> None:
        action = self._fresh_action()
        job_input = action["details"]["input"]
        self.assertIsInstance(job_input.get("audit_seed"), int)
        self.assertTrue(job_input.get("sample_manifest"))
        valid_payload = audit_worker()(action, self.project).payload
        report_path = self.project / ".aaf" / "harvest-audit-report.json"

        def mint(job_id: str = "audit:harvest", agent_id: str = "harvest-auditor-agent", **kw: Any) -> dict[str, Any]:
            return dataclasses.asdict(
                self.driver.server.lease_manager.mint_lease(
                    action["lease"]["run_id"],
                    job_id,
                    agent_id,
                    "",
                    list(action["write_scopes"]),
                    **kw,
                )
            )

        forged_cases: list[tuple[str, str, dict[str, Any] | None, str]] = [
            ("forged_signature", "harvest-auditor-agent", {**action["lease"], "signature": "0" * len(action["lease"]["signature"])}, "ERR-UNAUTHORIZED-WRITE"),
            ("widened_scope", "harvest-auditor-agent", {**action["lease"], "write_scopes": ["**"]}, "ERR-UNAUTHORIZED-WRITE"),
            ("other_agent", "someone-else", action["lease"], "ERR-UNAUTHORIZED-WRITE"),
            ("other_job_lease", "harvest-auditor-agent", mint(job_id="wave:other"), "ERR-UNAUTHORIZED-WRITE"),
            ("missing_lease", "harvest-auditor-agent", None, "ERR-UNAUTHORIZED-WRITE"),
        ]
        for label, agent_id, lease, code in forged_cases:
            with self.subTest(leg=label):
                with self.assertRaises(ToolError) as ctx:
                    self.driver.call(
                        "architect_job_complete",
                        job_id="audit:harvest",
                        agent_id=agent_id,
                        payload=valid_payload,
                        lease_token=lease,
                    )
                self.assertIn(code, ctx.exception.message)
                self.assertFalse(report_path.exists())

        with self.subTest(leg="replayed_lease"):
            try:
                accepted = self.driver.call(
                    "architect_job_complete",
                    job_id="audit:harvest",
                    agent_id="harvest-auditor-agent",
                    payload=valid_payload,
                    lease_token=action["lease"],
                )
                self.assertTrue(accepted["audit"]["audit_passed"])
                with self.assertRaises(ToolError) as ctx:
                    self.driver.call(
                        "architect_job_complete",
                        job_id="audit:harvest",
                        agent_id="harvest-auditor-agent",
                        payload=valid_payload,
                        lease_token=action["lease"],
                    )
                self.assertIn("ERR-LEASE-REPLAY", ctx.exception.message)
            finally:
                report_path.unlink(missing_ok=True)

        with self.subTest(leg="expired_lease"):
            action = self._fresh_action()
            with self.assertRaises(ToolError) as ctx:
                self.driver.call(
                    "architect_job_complete",
                    job_id="audit:harvest",
                    agent_id="harvest-auditor-agent",
                    payload=valid_payload,
                    lease_token=mint(duration_seconds=-5),
                )
            self.assertIn("ERR-LEASE-EXPIRED", ctx.exception.message)
            self.assertFalse(report_path.exists())

        with self.subTest(leg="revoked_lease"):
            action = self._fresh_action()
            revoked = mint()
            self.driver.server.lease_manager.revoke("audit:harvest")
            with self.assertRaises(ToolError) as ctx:
                self.driver.call(
                    "architect_job_complete",
                    job_id="audit:harvest",
                    agent_id="harvest-auditor-agent",
                    payload=valid_payload,
                    lease_token=revoked,
                )
            self.assertIn("ERR-LEASE-", ctx.exception.message)
            self.assertFalse(report_path.exists())

        with self.subTest(leg="foreign_agent_identity"):
            action = self._fresh_action()
            foreign_lease = mint(agent_id="foreign-auditor-agent")
            with self.assertRaises(ToolError) as ctx:
                self.driver.call(
                    "architect_job_complete",
                    job_id="audit:harvest",
                    agent_id="foreign-auditor-agent",
                    payload=valid_payload,
                    lease_token=foreign_lease,
                )
            self.assertIn("ERR-UNAUTHORIZED-WRITE", ctx.exception.message)
            self.assertFalse(report_path.exists())

        with self.subTest(leg="forged_on_disk_report_ignored"):
            digest = self.driver.server.stage_execution.audit.ledger_sha256()
            for forged_doc in (
                {
                    "independent": True,
                    "job_id": "audit:harvest",
                    "auditor": "foreign-auditor-agent",
                    "ledger_sha256": digest,
                    "audit_seed": job_input["audit_seed"],
                    "sample_manifest": job_input["sample_manifest"],
                    "audit_passed": True,
                },
                {
                    "independent": True,
                    "job_id": "audit:harvest",
                    "auditor": "harvest-auditor-agent",
                    "ledger_sha256": digest,
                    "audit_seed": job_input["audit_seed"] + 1,
                    "sample_manifest": job_input["sample_manifest"],
                    "audit_passed": True,
                },
                {
                    "independent": True,
                    "job_id": "audit:harvest",
                    "auditor": "harvest-auditor-agent",
                    "ledger_sha256": digest,
                    "audit_seed": job_input["audit_seed"],
                    "sample_manifest": ["su-forged"],
                    "audit_passed": True,
                },
            ):
                try:
                    report_path.write_text(json.dumps(forged_doc), encoding="utf-8")
                    still = self.driver.call("architect_run_step")
                    self.assertEqual((still["state"], still["action"]["action"]), ("STAGE1_HARVESTING", "DISPATCH"))
                finally:
                    report_path.unlink(missing_ok=True)

    def test_caller_supplied_counts_are_ignored_and_wrong_sample_manifest_refused(self) -> None:
        action = self._fresh_action()
        manifest = list(action["details"]["input"]["sample_manifest"])
        report_path = self.project / ".aaf" / "harvest-audit-report.json"

        with self.subTest(case="wrong_sample_manifest_refused"):
            bad_manifest_payload = dict(audit_worker()(action, self.project).payload or {})
            bad_manifest_payload["audit_sample_units"] = manifest[:-1]
            res = self.driver.call(
                "architect_job_complete",
                job_id="audit:harvest",
                agent_id="harvest-auditor-agent",
                payload=bad_manifest_payload,
                lease_token=action["lease"],
            )
            self.assertFalse(res["audit"]["audit_passed"])
            self.assertFalse(res["audit"]["saved"])
            self.assertFalse(report_path.exists())

        with self.subTest(case="caller_stage_output_counts_ignored"):
            ignored = self.driver.call(
                "architect_run_step",
                stage_output={"audit_passed": True, "sample_size": 999, "precision": 1.0, "recall": 1.0},
            )
            self.assertEqual(
                (ignored["status"], ignored["state"], ignored["action"]["action"]),
                ("BLOCKED", "STAGE1_HARVESTING", "BLOCKED"),
            )
            self.assertFalse(report_path.exists())

        with self.subTest(case="inflated_caller_counts_ignored_on_job_complete"):
            fresh_action = self._fresh_action()
            ledger_file = self.project / ".aaf" / "canonical-architecture-ledger.json"
            original_ledger = ledger_file.read_bytes()
            try:
                ledger = json.loads(original_ledger.decode("utf-8"))
                clauses = ledger["normative_clauses"]
                self.assertTrue(clauses)
                # Mark one real clause unanchored in source units so server recomputes >=1 disagreement.
                clauses[0]["summary"] = "This forged summary is absent from source units."
                ledger_file.write_text(json.dumps(ledger), encoding="utf-8")
                inflated_payload = {
                    "schema_version": "HarvestAuditReport/v1",
                    "status": "PASS",
                    "audit_seed": fresh_action["details"]["input"]["audit_seed"],
                    "audit_sample_units": manifest,
                    "sampled_claims_count": 10000,
                    "verified_claims_count": 9999,
                    "disagreements": [{"claim_id": clauses[0]["clause_id"], "reason": "mismatch"}],
                    "precision": 1.0,
                    "recall": 1.0,
                }
                res = self.driver.call(
                    "architect_job_complete",
                    job_id="audit:harvest",
                    agent_id="harvest-auditor-agent",
                    payload=inflated_payload,
                    lease_token=fresh_action["lease"],
                )
                self.assertFalse(res["audit"]["audit_passed"])
                saved = json.loads(report_path.read_text(encoding="utf-8"))
                expected_sampled = sum(
                    1 for c in clauses if set(c.get("source_unit_ids") or []) & set(manifest)
                )
                self.assertEqual(saved["sample_size"], expected_sampled)
                self.assertEqual(saved["verified_count"], max(0, expected_sampled - saved["disagreements"]))
                self.assertGreater(saved["disagreement_rate"], 0.05)
            finally:
                ledger_file.write_bytes(original_ledger)
                report_path.unlink(missing_ok=True)

    def test_auditor_equal_to_author_is_refused(self) -> None:
        action = self._fresh_action()
        harvester = Stage1Audit.harvester_agent()
        self.assertNotEqual(action["target_agent"], harvester)
        payload = audit_worker()(action, self.project).payload
        report_path = self.project / ".aaf" / "harvest-audit-report.json"

        with self.assertRaises(ToolError) as ctx:
            self.driver.call(
                "architect_job_complete",
                job_id="audit:harvest",
                agent_id=harvester,
                payload=payload,
                lease_token=action["lease"],
            )
        self.assertIn("ERR-UNAUTHORIZED-WRITE", ctx.exception.message)
        self.assertFalse(report_path.exists())

        harvester_lease = dataclasses.asdict(
            self.driver.server.lease_manager.mint_lease(
                action["lease"]["run_id"],
                "audit:harvest",
                harvester,
                "",
                list(action["write_scopes"]),
            )
        )
        with self.assertRaises(ToolError) as rubber_ctx:
            self.driver.call(
                "architect_job_complete",
                job_id="audit:harvest",
                agent_id=harvester,
                payload=payload,
                lease_token=harvester_lease,
            )
        self.assertIn("ERR-RUBBER-STAMP-DETECTED", rubber_ctx.exception.message)
        res = self.driver.server.stage_execution.audit.accept("audit:harvest", harvester, payload)
        self.assertFalse(res["audit_passed"])
        self.assertFalse(res["saved"])
        self.assertIn("author", " ".join(res["problems"]))
        self.assertFalse(report_path.exists())

        digest = self.driver.server.stage_execution.audit.ledger_sha256()
        try:
            report_path.write_text(
                json.dumps(
                    {
                        "independent": True,
                        "job_id": "audit:harvest",
                        "auditor": harvester,
                        "ledger_sha256": digest,
                        "audit_passed": True,
                    }
                ),
                encoding="utf-8",
            )
            still = self.driver.call("architect_run_step")
            self.assertEqual((still["state"], still["action"]["action"]), ("STAGE1_HARVESTING", "DISPATCH"))
        finally:
            report_path.unlink(missing_ok=True)

    def test_malformed_audit_payload_types_refused_without_type_error(self) -> None:
        action = self._fresh_action()
        manifest = list(action["details"]["input"]["sample_manifest"])
        report_path = self.project / ".aaf" / "harvest-audit-report.json"
        audit_service = self.driver.server.stage_execution.audit

        malformed_payloads: list[dict[str, Any]] = [
            {"audit_sample_units": 123},
            {"audit_sample_units": [123]},
            {"audit_sample_units": manifest, "disagreements": 123},
        ]
        for bad_payload in malformed_payloads:
            with self.subTest(payload=bad_payload):
                res = audit_service.accept("audit:harvest", "harvest-auditor-agent", bad_payload)
                self.assertFalse(res["audit_passed"])
                self.assertFalse(res["saved"])
                self.assertTrue(any(p.startswith("schema:") for p in res["problems"]))
                self.assertFalse(report_path.exists())

        with self.assertRaises(ToolError) as ctx:
            self.driver.call(
                "architect_job_complete",
                job_id="audit:harvest",
                agent_id="harvest-auditor-agent",
                payload={"audit_sample_units": 123},
                lease_token=action["lease"],
            )
        self.assertIn("ERR-JOB-RESULT-REJECTED", str(ctx.exception))
        self.assertIn("result_schema", str(ctx.exception))
        self.assertFalse(report_path.exists())


if __name__ == "__main__":
    unittest.main()
