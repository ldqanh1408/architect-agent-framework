"""GJ-NEG-06: Single-field receipt tamper and post-finalize stale cases (P06-29, SPEC_08 S08.3)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.state_seal import sign_receipt_ed25519
from architect_framework.application.run_identity import RunIndex
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.identity import canonical_json
from architect_framework.interfaces.bootstrap import install_run_key_if_present
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}
BLOCK_NETWORK_VERIFY = (
    "import socket, sys\n"
    "class _BlockedSocket(socket.socket):\n"
    "    def __init__(self, *args, **kwargs):\n"
    "        raise OSError('network blocked in GJ-NEG-06 offline verify')\n"
    "def _blocked_conn(*_args, **_kwargs):\n"
    "    raise OSError('network blocked in GJ-NEG-06 offline verify')\n"
    "socket.socket = _BlockedSocket\n"
    "socket.create_connection = _blocked_conn\n"
    "from architect_framework.interfaces.cli.main import main\n"
    "sys.exit(main(['verify', *sys.argv[1:]]))\n"
)


def _offline_env(key_store: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "AAF_WORKSPACE"}
    return {
        **env,
        **BLANK_JEV_ENV,
        "PYTHONUTF8": "1",
        "PYTHONPATH": str(ROOT),
        "AAF_KEY_STORE": str(key_store),
    }


def _run_offline_verify(workspace: Path, key_store: Path) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(  # noqa: S603 - fixed test invocation
        [sys.executable, "-c", BLOCK_NETWORK_VERIFY, str(workspace)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=_offline_env(key_store),
        timeout=120,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload


class GjNegReceiptTamperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-neg-06-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.base = Path(cls._tmp.name)
        cls.key_store = cls.base / "key-store"
        cls.project = materialize("rest_backend", cls.base)
        KeyProvider.reset()
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(cls.key_store)}):
            KeyProvider.install(RunKeyStore(cls.project).durable_run_key())
            driver = HostDriver(
                cls.project,
                workers=WORKERS,
                answers={"approve_tree": "approve", "contexts": CONTEXTS},
                host_shape="one_call",
            )
            driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
            cls.finalized = finalize_after_critic(driver)
        cls.receipt_path = cls.project / ".aaf" / "completion-receipt.json"
        cls.original_receipt_bytes = cls.receipt_path.read_bytes()
        cls.original_receipt = json.loads(cls.original_receipt_bytes.decode("utf-8"))
        KeyProvider.reset()
        cls.addClassCleanup(KeyProvider.reset)

    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self.receipt_path.write_bytes(self.original_receipt_bytes)

    def _verify_in_process(self) -> dict[str, Any]:
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.key_store)}):
            self.assertTrue(install_run_key_if_present(RunKeyStore(self.project)))
            return Stage4VerificationService(self.project).verify_completion_receipt()

    def test_cli_tampered_field_returns_exit_1_and_names_field(self) -> None:
        """GJ-NEG-06 CLI: editing one receipt field reports TAMPERED naming that field with exit 1."""
        for field, mutator in (
            ("catalog_digest", lambda r: {**r, "catalog_digest": "0" * 64}),
            ("plan_digest", lambda r: {**r, "plan_digest": "0" * 64}),
            ("ledger_digest", lambda r: {**r, "ledger_digest": "0" * 64}),
            (
                "approval.subject_digest",
                lambda r: {**r, "approval": {**r["approval"], "subject_digest": "0" * 64}},
            ),
        ):
            tampered = mutator(copy.deepcopy(self.original_receipt))
            self.receipt_path.write_text(json.dumps(tampered), encoding="utf-8")
            code, out = _run_offline_verify(self.project, self.key_store)
            self.assertEqual(code, 1, f"{field}: {out}")
            self.assertEqual(out["status"], "NOT_VERIFIED", f"{field}: {out}")
            self.assertEqual(out["verdict"], "TAMPERED", f"{field}: {out}")
            self.assertEqual(out["field"], field, f"{field}: {out}")
            self.assertEqual(out["receipt"]["verdict"], "TAMPERED", f"{field}: {out}")
            self.assertEqual(out["receipt"]["field"], field, f"{field}: {out}")

    def test_every_single_field_tamper_names_expected_field(self) -> None:
        """S08.3: every single-field edit inside the receipt names that tampered field."""
        first_page = next(iter(self.original_receipt["page_digests"]))
        cases: list[tuple[str, Any]] = [
            ("workspace_id", lambda r: {**r, "workspace_id": "ws-0000000000000000"}),
            ("actor", lambda r: {**r, "actor": "human:tampered"}),
            ("verified_pages", lambda r: {**r, "verified_pages": 999}),
            ("run_id", lambda r: {**r, "run_id": "run-tampered"}),
            ("receipt_id", lambda r: {**r, "receipt_id": "receipt-tampered"}),
            ("status", lambda r: {**r, "status": "BROKEN"}),
            ("dag_status", lambda r: {**r, "dag_status": "FAIL"}),
            ("specialist_assurance", lambda r: {**r, "specialist_assurance": "PASS"}),
            ("page_digests", lambda r: {**r, "page_digests": {**r["page_digests"], first_page: "0" * 64}}),
            ("hmac_signature", lambda r: {**r, "hmac_signature": "ed25519:deadbeef:" + ("A" * 86) + "=="}),
            ("schema_version", lambda r: {**r, "schema_version": "aaf-completion-receipt/v1"}),
            ("signature_kind", lambda r: {**r, "signature_kind": ["ed25519"]}),
        ]
        for field, mutator in cases:
            tampered = mutator(copy.deepcopy(self.original_receipt))
            self.receipt_path.write_text(json.dumps(tampered), encoding="utf-8")
            verdict = self._verify_in_process()
            self.assertEqual(verdict["verdict"], "TAMPERED", f"{field}: {verdict}")
            self.assertEqual(verdict["field"], field, f"{field}: {verdict}")
            self.assertIn(field, verdict["tampered_fields"], f"{field}: {verdict}")

    def test_schema_missing_field_and_malformed_json_are_tampered(self) -> None:
        """S08.3 Check 1 & P06-28 M1: deleted required field and malformed JSON fail cleanly without TypeError."""
        missing_cat = copy.deepcopy(self.original_receipt)
        del missing_cat["catalog_digest"]
        self.receipt_path.write_text(json.dumps(missing_cat), encoding="utf-8")
        verdict = self._verify_in_process()
        self.assertEqual((verdict["status"], verdict["verdict"], verdict["field"]), ("INVALID", "TAMPERED", "catalog_digest"))

        self.receipt_path.write_text("{not valid json", encoding="utf-8")
        bad_json = self._verify_in_process()
        self.assertEqual((bad_json["status"], bad_json["verdict"], bad_json["field"]), ("INVALID", "TAMPERED", "completion_receipt"))

    def test_signed_approval_subject_digest_mismatch_and_report_sha256_tamper(self) -> None:
        """S08.3 Check 5 & S08.1 report_sha256: even a re-signed mismatch or edited RUN-REPORT.md names the field."""
        report_file = self.project / "architecture" / "RUN-REPORT.md"
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.key_store)}):
            store = RunKeyStore(self.project)
            trust_root = store.trust_root()
            self.assertTrue(install_run_key_if_present(store))

            # Check 5: signed receipt where approval.subject_digest != plan_digest
            bad_approval = copy.deepcopy(self.original_receipt)
            bad_approval.pop("hmac_signature", None)
            bad_approval["approval"]["subject_digest"] = "f" * 64
            bad_approval["hmac_signature"] = sign_receipt_ed25519(trust_root, canonical_json(bad_approval))
            self.receipt_path.write_text(json.dumps(bad_approval), encoding="utf-8")
            verdict_app = Stage4VerificationService(self.project).verify_completion_receipt()
            self.assertEqual(verdict_app["verdict"], "TAMPERED", verdict_app)
            self.assertEqual(verdict_app["field"], "approval.subject_digest")

            # report_sha256: signed receipt with RUN-REPORT.md edited by 1 byte -> TAMPERED{report_sha256}
            orig_report = report_file.read_bytes() if report_file.is_file() else None
            report_bytes = b"# Run Report\n\nSummary.\n"
            try:
                report_file.write_bytes(report_bytes)
                with_report = copy.deepcopy(self.original_receipt)
                with_report.pop("hmac_signature", None)
                with_report["report_sha256"] = hashlib.sha256(report_bytes).hexdigest()
                with_report["hmac_signature"] = sign_receipt_ed25519(trust_root, canonical_json(with_report))
                self.receipt_path.write_text(json.dumps(with_report), encoding="utf-8")
                report_file.write_bytes(report_bytes + b"!")
                verdict_rep = Stage4VerificationService(self.project).verify_completion_receipt()
                self.assertEqual(verdict_rep["verdict"], "TAMPERED", verdict_rep)
                self.assertEqual(verdict_rep["field"], "report_sha256")
            finally:
                if orig_report is not None:
                    report_file.write_bytes(orig_report)
                else:
                    report_file.unlink(missing_ok=True)

    def test_stale_cases_name_changed_paths_and_exit_1(self) -> None:
        """S08.3 Checks 3, 4, 6: edited page, moved catalog pin, or drifted source -> STALE."""
        # 1. Edited architecture page via CLI offline verify
        target_rel = sorted(self.original_receipt["page_digests"])[0]
        target = self.project / target_rel
        orig_page = target.read_bytes()
        try:
            target.write_bytes(orig_page + b"\nEdited post-finalize.\n")
            code, out = _run_offline_verify(self.project, self.key_store)
        finally:
            target.write_bytes(orig_page)
        self.assertEqual(code, 1, out)
        self.assertEqual(out["status"], "NOT_VERIFIED")
        self.assertEqual(out["verdict"], "STALE")
        self.assertEqual(out["changed_paths"], [target_rel])
        self.assertEqual(out["receipt"]["status"], "STALE_GATE")
        self.assertEqual(out["receipt"]["changed_paths"], [target_rel])

        # 2. Moved catalog pin in RunIndex (must not write to .aaf/derived/)
        layout = layout_for(self.project)
        index_path = layout.path("run_index")
        orig_index = index_path.read_bytes()
        derived_before = sorted(p.name for p in (self.project / ".aaf" / "derived").iterdir())
        try:
            run_index = RunIndex(index_path)
            runs = run_index.runs()
            run_index.upsert(runs[-1]["run_id"], runs[-1]["state"], catalog_digest="different_catalog_digest_000")
            code_cat, out_cat = _run_offline_verify(self.project, self.key_store)
        finally:
            index_path.write_bytes(orig_index)
        self.assertEqual(code_cat, 1, out_cat)
        self.assertEqual(out_cat["verdict"], "STALE")
        self.assertIn(layout.rel("run_index"), out_cat["changed_paths"])
        self.assertEqual(sorted(p.name for p in (self.project / ".aaf" / "derived").iterdir()), derived_before)

        # 3. Added page, deleted page, and altered ledger / preview -> STALE naming exact paths
        extra_page = self.project / "architecture" / "extra-after-finalize.md"
        try:
            extra_page.write_text("# Extra\n", encoding="utf-8")
            verdict_added = self._verify_in_process()
        finally:
            extra_page.unlink(missing_ok=True)
        self.assertEqual((verdict_added["verdict"], verdict_added["changed_paths"]), ("STALE", ["architecture/extra-after-finalize.md"]))

        try:
            target.unlink()
            verdict_del = self._verify_in_process()
        finally:
            target.write_bytes(orig_page)
        self.assertEqual((verdict_del["verdict"], verdict_del["changed_paths"]), ("STALE", [target_rel]))

        for key in ("canonical_ledger", "tree_preview"):
            artifact = layout.path(key)
            orig_bytes = artifact.read_bytes()
            try:
                artifact.write_bytes(orig_bytes.replace(b"{", b'{"tamper": 1,', 1))
                verdict_art = self._verify_in_process()
            finally:
                artifact.write_bytes(orig_bytes)
            self.assertEqual(verdict_art["verdict"], "STALE", verdict_art)
            self.assertIn(layout.rel(key), verdict_art["changed_paths"], verdict_art)

        # 4. Drifted source file (DAG check 6 DTG-07 fails even though pages/receipt untouched)
        src_file = self.project / "app" / "models.py"
        orig_src = src_file.read_bytes()
        try:
            src_file.write_bytes(orig_src + b"\n# drifted source\n")
            code_src, out_src = _run_offline_verify(self.project, self.key_store)
        finally:
            src_file.write_bytes(orig_src)
        self.assertEqual(code_src, 1, out_src)
        self.assertEqual(out_src["verdict"], "STALE")
        self.assertIn("app/models.py", out_src["changed_paths"])


if __name__ == "__main__":
    unittest.main()
