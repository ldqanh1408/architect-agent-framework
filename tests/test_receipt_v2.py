"""Tests for P06-28: Receipt v2 fields and Ed25519/HMAC signing (SPEC_08 S08.1, S08.2)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.identity import canonical_json, workspace_id_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.bootstrap import install_run_key_if_present
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic

ROOT = Path(__file__).resolve().parent.parent
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


def _make_orders_project(base: Path) -> Path:
    root = base / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return root


def _read_receipt(project: Path) -> dict:
    return json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))


class ReceiptV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="aaf-rec-v2-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.base = Path(cls._tmp.name)
        cls.key_store = cls.base / "key-store"
        cls.project = _make_orders_project(cls.base)
        KeyProvider.reset()
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(cls.key_store)}):
            KeyProvider.install(RunKeyStore(cls.project).durable_run_key())
            driver = HostDriver(
                cls.project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "orders"}
            )
            driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
            cls.finalized = finalize_after_critic(driver)
        cls.original_receipt_bytes = (cls.project / ".aaf" / "completion-receipt.json").read_bytes()

    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        (self.project / ".aaf" / "completion-receipt.json").write_bytes(self.original_receipt_bytes)

    def test_gj1_receipt_has_all_v2_fields(self) -> None:
        """AC1: Receipt from GJ-1 carries every S08.1 v2 field and signature_kind."""
        self.assertEqual(self.finalized["state"], "FINALIZED_DONE")
        receipt = _read_receipt(self.project)

        self.assertEqual(receipt.get("schema_version"), "aaf-completion-receipt/v2")
        self.assertEqual(receipt.get("workspace_id"), workspace_id_for(self.project))
        expected_catalog = pinned_digest(self.project)
        self.assertTrue(expected_catalog)
        self.assertEqual(receipt.get("catalog_digest"), expected_catalog)

        leaf_origins = receipt.get("leaf_origins")
        self.assertIsInstance(leaf_origins, dict)
        self.assertTrue(leaf_origins)
        first_origin = next(iter(leaf_origins.values()))
        self.assertIn("root", first_origin)
        self.assertIn("digest", first_origin)

        self.assertEqual(receipt.get("decision_rail"), {"effective": "b", "source": "default"})
        decisions = receipt.get("decisions")
        self.assertIsInstance(decisions, list)
        self.assertTrue(any(d.get("dp") == "DP-01" for d in decisions))
        for item in decisions:
            self.assertEqual(set(item.keys()), {"dp", "choice", "decision_source"})
            self.assertTrue(item["choice"] and item["decision_source"])

        approval = receipt.get("approval")
        self.assertIsInstance(approval, dict)
        self.assertTrue(approval.get("request_id"))
        self.assertEqual(approval.get("option_id"), "approve")
        self.assertEqual(approval.get("subject_digest"), receipt["plan_digest"])
        self.assertEqual(approval.get("assurance"), "model_relayed")

        self.assertIn("artifact", receipt)
        self.assertIsNone(receipt["artifact"])
        self.assertIn("supersedes", receipt)
        self.assertIsNone(receipt["supersedes"])
        self.assertEqual(receipt.get("signature_kind"), "ed25519")

    def test_ed25519_and_hmac_signatures_verify(self) -> None:
        """AC2: Ed25519 signs when trust root exists, HMAC otherwise; both verify canonical JSON without signature."""
        # Leg 1: Ed25519 from GJ-1
        receipt_ed = _read_receipt(self.project)
        self.assertEqual(receipt_ed.get("signature_kind"), "ed25519")
        sig = receipt_ed["hmac_signature"]
        self.assertTrue(sig.startswith("ed25519:"), sig)
        _, key_id, sig_b64 = sig.split(":", 2)

        pub_path = self.project / ".aaf" / "keys" / f"{key_id}.pub"
        self.assertTrue(pub_path.is_file())
        pub_raw = base64.b64decode(pub_path.read_text(encoding="utf-8").strip())
        payload = {k: v for k, v in receipt_ed.items() if k != "hmac_signature"}
        Ed25519PublicKey.from_public_bytes(pub_raw).verify(
            base64.b64decode(sig_b64),
            canonical_json(payload).encode("utf-8"),
        )

        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.key_store)}):
            self.assertTrue(install_run_key_if_present(RunKeyStore(self.project)))
            verdict = Stage4VerificationService(self.project).verify_completion_receipt()
            self.assertEqual(verdict["status"], "VERIFIED")
            self.assertEqual(verdict.get("signature_kind"), "ed25519")

            tampered = dict(receipt_ed, workspace_id="ws-0000000000000000")
            (self.project / ".aaf" / "completion-receipt.json").write_text(json.dumps(tampered), encoding="utf-8")
            self.assertEqual(Stage4VerificationService(self.project).verify_completion_receipt()["status"], "INVALID_SIGNATURE")

        # Leg 2: HMAC fallback when no trust-root key store exists
        ws_hmac = self.base / "ws-hmac"
        ws_hmac.mkdir()
        repo = ContractRepository(ROOT)
        gateway = UnifiedJevGateway(rail_a=False)
        KeyProvider.reset()
        materialize_valid_pipeline_evidence(
            ws_hmac,
            contracts_repo=repo,
            jev_gateway=gateway,
            frame_catalog=FrameCatalog(ws_hmac, ROOT),
            asset_resolver=AssetResolver(ws_hmac, ROOT),
        )
        pass_critic(ws_hmac, repo)
        kp = KeyProvider.get_run_key()
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.base / "no-ks")}):
            svc_hmac = Stage4VerificationService(ws_hmac, contracts_repo=repo, gateway=gateway, key_provider=kp)
            receipt_hmac = svc_hmac.finalize_and_sign_receipt("run-hmac").to_dict()
            self.assertEqual(receipt_hmac.get("signature_kind"), "hmac")
            self.assertFalse(receipt_hmac["hmac_signature"].startswith("ed25519:"))
            verdict_hmac = svc_hmac.verify_completion_receipt()
            self.assertEqual(verdict_hmac["status"], "VERIFIED")
            self.assertEqual(verdict_hmac.get("signature_kind"), "hmac")

    def test_removed_key_store_returns_unverifiable_key_unavailable(self) -> None:
        """AC3: Removing key store yields UNVERIFIABLE_KEY_UNAVAILABLE (never VERIFIED or TAMPERED)."""
        receipt = _read_receipt(self.project)
        self.assertEqual(receipt.get("signature_kind"), "ed25519")

        removed_ks = self.base / "removed-keys"
        shutil.copytree(self.key_store, removed_ks)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(removed_ks)}):
            self.assertTrue(install_run_key_if_present(RunKeyStore(self.project)))
            self.assertEqual(Stage4VerificationService(self.project).verify_completion_receipt()["status"], "VERIFIED")

        shutil.rmtree(removed_ks)
        KeyProvider.reset()

        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(removed_ks)}):
            self.assertFalse(install_run_key_if_present(RunKeyStore(self.project)))
            verdict = Stage4VerificationService(self.project).verify_completion_receipt()
            self.assertEqual(verdict["status"], "UNVERIFIABLE_KEY_UNAVAILABLE")
            self.assertFalse(removed_ks.exists(), "verify must never recreate a removed key store")

    def test_supersedes_and_installed_artifact_fields(self) -> None:
        """Optional S08.1 fields: supersedes chains prior receipt_id; artifact records bundle metadata when present."""
        plugin_root = self.base / "bundle-plugin"
        shutil.copytree(ROOT / "contracts", plugin_root / "contracts")
        shutil.copytree(ROOT / "exported_skills", plugin_root / "exported_skills")
        manifest = {
            "schema_version": "aaf-bundle-manifest/v1",
            "name": "architect-agent-framework",
            "version": "5.0.0",
            "files": {},
        }
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")
        (plugin_root / "BUNDLE-MANIFEST.json").write_bytes(manifest_bytes)
        expected_sha = hashlib.sha256(manifest_bytes).hexdigest()

        ws = self.base / "ws-art"
        ws.mkdir()
        repo = ContractRepository(plugin_root)
        gateway = UnifiedJevGateway(rail_a=False)
        materialize_valid_pipeline_evidence(
            ws,
            contracts_repo=repo,
            jev_gateway=gateway,
            frame_catalog=FrameCatalog(ws, plugin_root),
            asset_resolver=AssetResolver(ws, plugin_root),
        )
        pass_critic(ws, repo)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.base / "no-ks-art")}):
            svc = Stage4VerificationService(ws, contracts_repo=repo, gateway=gateway)
            first = svc.finalize_and_sign_receipt("run-1")
            self.assertEqual(
                first.artifact, {"name": "architect-agent-framework", "version": "5.0.0", "sha256": expected_sha}
            )
            self.assertIsNone(first.supersedes)
            self.assertEqual(svc.verify_completion_receipt()["status"], "VERIFIED")

            second = svc.finalize_and_sign_receipt("run-1")
            self.assertEqual(second.supersedes, first.receipt_id)
            self.assertEqual(svc.verify_completion_receipt()["status"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
