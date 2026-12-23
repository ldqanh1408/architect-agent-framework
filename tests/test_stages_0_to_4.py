"""Tests verifying Stage 0..4 services (PROBE, HARV, TREE, AUTH, VER).

Ensures genuine behavioral checks: zero assertTrue(True), zero shallow file.exists() without inspection.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage0_probe import SourceInventoryScanner
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage2_tree import Stage2TreePlanner
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoring
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestStages0To4(unittest.TestCase):
    def test_stage0_probe_source_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "app.py").write_text("print('hello')", encoding="utf-8")
            scanner = SourceInventoryScanner(workspace_root=ws, contracts_repo=None)
            res = scanner.scan()
            files = res.get("files", [])
            self.assertGreaterEqual(len(files), 1)
            self.assertEqual(files[0]["rel_path"], "app.py")
            self.assertEqual(files[0]["tier_role"], "tier2_implementation")

    def test_stage1_harvest_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            doc = ws / "spec.md"
            doc.write_text("The system SHALL verify tokens.\n```python\nx = 1\n```", encoding="utf-8")

            harvest = Stage1HarvestService(workspace_root=ws)
            res = harvest.execute_harvest(
                candidate_contexts=["spec"],
                run_id="run-test",
                source_inventory=[{"rel_path": "spec.md"}],
            )
            self.assertEqual(res["status"], "HARVESTED")
            self.assertGreaterEqual(res["source_unit_count"], 1)

            # Audit
            audit = harvest.audit_harvest()
            self.assertEqual(audit["status"], "PASS")
            self.assertIsInstance(audit["audited_clauses"], int)

    def test_stage2_tree_two_phase_planning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            fc = FrameCatalog(ws, plugin_root=REPO_ROOT)
            tree_service = Stage2TreePlanner(workspace_root=ws, frame_catalog=fc)
            preview = tree_service.plan_tree("run-test", {})
            self.assertGreater(len(preview.nodes), 0)

            # Assert no files written to architecture/ yet
            arch_dir = ws / "architecture"
            self.assertFalse(arch_dir.exists())

            # No host verifier is installed in the free runtime: caller intent alone
            # must not approve or materialize the plan.
            from architect_framework.domain.errors import SecurityError
            with self.assertRaises(SecurityError):
                tree_service.approve_and_materialize()
            self.assertFalse(arch_dir.exists())

            # An isolated test host adapter can prove the exact immutable preview.
            from tests.interaction_support import record_approval
            trusted_tree_service = Stage2TreePlanner(workspace_root=ws, frame_catalog=fc)
            trusted_preview = trusted_tree_service.plan_tree("run-test", {})
            answer = record_approval(ws, trusted_preview.to_dict())
            res = trusted_tree_service.approve_and_materialize(approval_answer=answer)
            self.assertEqual(res["status"], "MATERIALIZED")
            arch_files = list(arch_dir.rglob("*.md"))
            self.assertGreater(len(arch_files), 0)

    def test_stage2_does_not_fabricate_dp05_pass_from_nonempty_preview(self) -> None:
        class RecordingGateway:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def evaluate_decision(self, dp_id, subject, deterministic_check=None, **kwargs):  # type: ignore[no-untyped-def]
                self.calls.append(dp_id)
                raise AssertionError(f"Stage 2 must not synthesize a verdict for {dp_id}")

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            gateway = RecordingGateway()
            planner = Stage2TreePlanner(
                workspace_root=ws,
                frame_catalog=FrameCatalog(ws, plugin_root=REPO_ROOT),
                jev_gateway=gateway,
            )
            preview = planner.plan_tree("run-test", {})
            self.assertGreater(len(preview.nodes), 0)
            self.assertFalse(preview.approved)
            self.assertEqual(gateway.calls, [])

    def test_stage3_wave_authoring_and_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            wave_service = Stage3WaveAuthoring(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=REPO_ROOT))
            jobs = wave_service.prepare_wave(
                run_id="run-test",
                wave_id="W0",
                nodes=[{"path": "architecture/index.md", "owner_skill": "system-architect-agent", "page_class": "overview", "source": "skeleton"}],
            )
            self.assertEqual(len(jobs), 1)

            # Commit valid page with template H2 headings for overview
            headings = wave_service.asset_resolver.headings_for_slot({"page_class": "overview"})
            valid_page = "\n".join([
                "# 01 Overview",
                "",
                *[f"## {h}\nDetailed architectural description for {h}." for h in headings],
            ])
            committed = wave_service.commit_job_output(jobs[0], valid_page)
            self.assertEqual(committed.read_text(encoding="utf-8"), valid_page)

    def test_stage4_verify_and_completion_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            from architect_framework.infrastructure.contracts.repository import ContractRepository
            from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
            from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
            from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
            from tests.e2e_support import materialize_valid_pipeline_evidence

            contracts_repo = ContractRepository(REPO_ROOT)
            gateway = UnifiedJevGateway()
            fc = FrameCatalog(ws, plugin_root=REPO_ROOT)
            prev = app_ports.bind_ports(frame_catalog=fc)
            try:
                written = materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=contracts_repo,
                    jev_gateway=gateway,
                    frame_catalog=fc,
                    asset_resolver=AssetResolver(ws, plugin_root=REPO_ROOT),
                    run_id="run-final",
                )
            finally:
                if prev.get("frame_catalog") is not None:
                    app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
            self.assertGreater(len(written), 0)
            verify_service = Stage4VerificationService(
                workspace_root=ws,
                contracts_repo=contracts_repo,
                gateway=gateway,
            )
            self.assertEqual(verify_service.verify_dag().status, "PASS")
            from tests.e2e_support import pass_critic
            pass_critic(ws, contracts_repo)
            # Without a verifier-backed host session event, attestation stays at the contract minimum (L1).
            receipt = verify_service.finalize_and_sign_receipt("run-final")
            self.assertEqual(receipt.status, "FINALIZED_DONE")
            from architect_framework.application.kernel.session_audit import SESSION_LOG_ATTESTATION_CEILING

            self.assertEqual(receipt.attestation_level, "L1")
            self.assertEqual(receipt.attestation_ceiling, SESSION_LOG_ATTESTATION_CEILING)
            self.assertEqual(receipt.specialist_assurance, "NOT_CONFIGURED")
            self.assertEqual(verify_service.verify_completion_receipt()["status"], "VERIFIED")

            status_text = (ws / "COMPLETION-STATUS.md").read_text(encoding="utf-8")
            self.assertIn("FINALIZED_DONE", status_text)
            self.assertIn("run-final", status_text)
            self.assertIn(receipt.hmac_signature, status_text)
            self.assertIn("informational", status_text)

            receipt_path = ws / ".aaf" / "completion-receipt.json"
            receipt_json = json.loads(receipt_path.read_text(encoding="utf-8"))
            self.assertEqual(receipt_json["status"], "FINALIZED_DONE")
            # Mutate a field not covered by the old partial receipt HMAC: it must fail now.
            receipt_json["specialist_assurance"] = "PASS"
            receipt_path.write_text(json.dumps(receipt_json), encoding="utf-8")
            tampered = verify_service.verify_completion_receipt()
            self.assertEqual(tampered["status"], "INVALID_SIGNATURE")
            self.assertEqual(receipt_json["receipt_id"], receipt.receipt_id)

    def _materialize_verified_workspace(self, ws: Path):
        from architect_framework.infrastructure.contracts.repository import ContractRepository
        from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
        from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
        from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
        from tests.e2e_support import materialize_valid_pipeline_evidence

        repo = ContractRepository(REPO_ROOT)
        gateway = UnifiedJevGateway()
        fc = FrameCatalog(ws, plugin_root=REPO_ROOT)
        prev = app_ports.bind_ports(frame_catalog=fc)
        try:
            materialize_valid_pipeline_evidence(
                ws,
                contracts_repo=repo,
                jev_gateway=gateway,
                frame_catalog=fc,
                asset_resolver=AssetResolver(ws, plugin_root=REPO_ROOT),
                run_id="anti-forgery",
            )
        finally:
            if prev.get("frame_catalog") is not None:
                app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
        return Stage4VerificationService(
            workspace_root=ws,
            contracts_repo=repo,
            gateway=gateway,
        )

    def test_stage4_rejects_fabricated_source_unit_even_with_updated_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            verifier = self._materialize_verified_workspace(ws)
            units_path = ws / ".aaf" / "source-units.json"
            units = json.loads(units_path.read_text(encoding="utf-8"))
            units[0]["content"] = "A fabricated paragraph created to satisfy the gate."
            import hashlib
            units[0]["digest"] = hashlib.sha256(units[0]["content"].encode("utf-8")).hexdigest()
            units_path.write_text(json.dumps(units), encoding="utf-8")
            report = verifier.verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertTrue(any("source-line reconstruction" in item for item in report.violations))

    def test_stage4_rejects_clause_without_anchor_even_when_ledger_is_resigned(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            verifier = self._materialize_verified_workspace(ws)
            ledger_path = ws / ".aaf" / "canonical-architecture-ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger["clauses"][0]["source_unit_ids"] = []
            ledger["normative_clauses"] = ledger["clauses"]
            unsigned = dict(ledger)
            unsigned.pop("ledger_signature", None)
            unsigned.pop("ledger_sha256", None)
            canonical = json.dumps(unsigned, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            import hashlib
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            ledger["ledger_sha256"] = digest
            ledger["ledger_signature"] = KeyProvider.get_run_key().sign(f"aaf-canonical-ledger/v1|{digest}")
            ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
            report = verifier.verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertTrue(any("no source-unit anchor" in item for item in report.violations))

    def test_stage4_rejects_architecture_page_without_its_own_source_citation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            verifier = self._materialize_verified_workspace(ws)
            page_path = sorted((ws / "architecture").rglob("*.md"))[-1]
            page = page_path.read_text(encoding="utf-8")
            page = "\n".join(
                line for line in page.splitlines()
                if not line.startswith("Source clause ")
            )
            page_path.write_text(page + "\n", encoding="utf-8")
            report = verifier.verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertTrue(any("Page has no exact source-clause citation" in item for item in report.violations))

    def test_stage4_rejects_modified_tree_after_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            verifier = self._materialize_verified_workspace(ws)
            tree_path = ws / ".aaf" / "tree-preview.json"
            tree = json.loads(tree_path.read_text(encoding="utf-8"))
            tree["nodes"][0]["owner_skill"] = "forged-owner"
            tree_path.write_text(json.dumps(tree), encoding="utf-8")
            report = verifier.verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertTrue(any("tree evidence" in item for item in report.violations))


if __name__ == "__main__":
    unittest.main()
