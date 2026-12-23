"""Branch tests for state_seal.py refusal and verification paths (CF-32 / P06-61)."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.state_seal import (
    SEAL_TAMPER_ERROR_CODE,
    StateSeal,
    StateSealManager,
    is_pid_alive,
    sign_receipt_ed25519,
    verify_receipt_ed25519,
)
from architect_framework.application.kernel.trust_root import ERR_KEY, KeyPolicy, TrustRoot
from architect_framework.domain.errors import PipelineError, SecurityError, StateCorruptError, TamperError


class TestStateSealManagerBranches(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-seal-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve() / "workspace"
        self.ws.mkdir(parents=True, exist_ok=True)
        self.mgr = StateSealManager(self.ws)

    def test_load_run_lock_fails_closed_on_malformed_json_and_blocks_cas(self) -> None:
        self.mgr.lock_file.parent.mkdir(parents=True, exist_ok=True)
        raw_corrupt = "{broken-json"
        self.mgr.lock_file.write_text(raw_corrupt, encoding="utf-8")

        with self.assertRaises(StateCorruptError) as load_ctx:
            self.mgr.load_run_lock()
        self.assertEqual(load_ctx.exception.code, "ERR-STATE-CORRUPT")

        with self.assertRaises(StateCorruptError) as ctx:
            self.mgr.acquire_run_lock("run-2", expected_version=1)
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")
        self.assertEqual(self.mgr.lock_file.read_text(encoding="utf-8"), raw_corrupt)

    def test_load_run_lock_fails_closed_for_non_dict_json(self) -> None:
        self.mgr.lock_file.parent.mkdir(parents=True, exist_ok=True)
        raw_list = '["not", "a", "dict"]'
        self.mgr.lock_file.write_text(raw_list, encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx:
            self.mgr.load_run_lock()
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")
        self.assertEqual(self.mgr.lock_file.read_text(encoding="utf-8"), raw_list)

    def test_verify_seal_rejects_missing_signature(self) -> None:
        unsigned = StateSeal(
            run_id="run-1",
            stage="STAGE0",
            source_sha256="a" * 64,
            contracts_sha256="b" * 64,
            artifact_count=1,
            timestamp=1000.0,
            signature="",
        )
        with self.assertRaises(TamperError) as ctx:
            self.mgr.verify_seal(unsigned)
        self.assertEqual(ctx.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_load_persisted_seal_missing_file_raises_tamper_error(self) -> None:
        self.assertFalse(self.mgr.seal_file.exists())
        with self.assertRaises(TamperError) as ctx:
            self.mgr.load_persisted_seal()
        self.assertEqual(ctx.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_load_persisted_seal_roundtrip_and_refusals(self) -> None:
        created = self.mgr.create_seal("run-ok", "STAGE1", "s" * 64, "c" * 64, 3)
        loaded = self.mgr.load_persisted_seal()
        self.assertEqual(loaded, created)

        # Corrupt JSON
        self.mgr.seal_file.write_text("{corrupt", encoding="utf-8")
        with self.assertRaises(TamperError) as bad_json:
            self.mgr.load_persisted_seal()
        self.assertEqual(bad_json.exception.code, SEAL_TAMPER_ERROR_CODE)

        # Unexpected schema field (TypeError -> TamperError)
        self.mgr.seal_file.write_text(json.dumps({"unexpected": True}), encoding="utf-8")
        with self.assertRaises(TamperError) as bad_schema:
            self.mgr.load_persisted_seal()
        self.assertEqual(bad_schema.exception.code, SEAL_TAMPER_ERROR_CODE)

        # Tampered artifact_count with original signature
        valid_seal = self.mgr.create_seal("run-ok", "STAGE1", "s" * 64, "c" * 64, 3)
        data = json.loads(self.mgr.seal_file.read_text(encoding="utf-8"))
        data["artifact_count"] = 999
        self.mgr.seal_file.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(TamperError) as tampered:
            self.mgr.load_persisted_seal()
        self.assertEqual(tampered.exception.code, SEAL_TAMPER_ERROR_CODE)
        self.assertEqual(valid_seal.artifact_count, 3)

        # Missing signature field in persisted JSON
        data["artifact_count"] = 3
        data["signature"] = ""
        self.mgr.seal_file.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(TamperError) as unsigned:
            self.mgr.load_persisted_seal()
        self.assertEqual(unsigned.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_is_pid_alive_rejects_non_positive_and_bool_pids(self) -> None:
        self.assertFalse(is_pid_alive(0))
        self.assertFalse(is_pid_alive(-42))
        self.assertFalse(is_pid_alive(True))
        self.assertTrue(is_pid_alive(os.getpid()))

    def test_acquire_run_lock_formats_ts_fallback_and_unknown_started_at(self) -> None:
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            live_other = holder.pid
            self.assertTrue(is_pid_alive(live_other))
            self.mgr.lock_file.parent.mkdir(parents=True, exist_ok=True)

            # Numeric ts fallback when started_at is absent
            self.mgr.lock_file.write_text(
                json.dumps({"run_id": "run-live", "version": 1, "pid": live_other, "ts": 1700000000.0}),
                encoding="utf-8",
            )
            with self.assertRaises(PipelineError) as ts_ctx:
                self.mgr.acquire_run_lock("run-next")
            self.assertEqual(ts_ctx.exception.code, "ERR-RUN-BLOCKED")
            self.assertIn("2023-11-14T22:13:20+00:00", str(ts_ctx.exception))

            # Unknown fallback when both started_at and ts are missing
            self.mgr.lock_file.write_text(
                json.dumps({"run_id": "run-live", "version": 1, "pid": live_other}),
                encoding="utf-8",
            )
            with self.assertRaises(PipelineError) as unk_ctx:
                self.mgr.acquire_run_lock("run-next")
            self.assertEqual(unk_ctx.exception.code, "ERR-RUN-BLOCKED")
            self.assertIn("started_at=unknown", str(unk_ctx.exception))
        finally:
            holder.terminate()
            holder.wait(timeout=10)

    def test_compute_source_digest_hashes_files_and_directories_deterministically(self) -> None:
        src_dir = self.ws / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "a.py").write_text("x = 1\n", encoding="utf-8")
        standalone = self.ws / "README.md"
        standalone.write_text("# Demo\n", encoding="utf-8")

        first = self.mgr.compute_source_digest([src_dir, standalone])
        second = self.mgr.compute_source_digest([standalone, src_dir])
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)

        (src_dir / "a.py").write_text("x = 2\n", encoding="utf-8")
        changed = self.mgr.compute_source_digest([src_dir, standalone])
        self.assertNotEqual(changed, first)

    def test_load_run_lock_rejects_lock_path_escaping_workspace(self) -> None:
        outside = self.ws.parent / "escaped-run.lock"
        outside.write_text(json.dumps({"run_id": "r1", "version": 1, "pid": os.getpid()}), encoding="utf-8")
        self.mgr.lock_file = outside
        with self.assertRaises(StateCorruptError) as ctx:
            self.mgr.load_run_lock()
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")


class TestEd25519ReceiptBranches(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-ed25519-")
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.ws = base / "workspace"
        self.ws.mkdir(parents=True, exist_ok=True)
        self.key_dir = base / "keys-outside"
        self.pub_dir = self.ws / ".aaf" / "keys"
        self.trust_root = TrustRoot(self.key_dir, KeyPolicy(), workspace_root=self.ws)
        self.key_id = self.trust_root.ensure()
        self.trust_root.export_public(self.pub_dir)

    def test_sign_and_verify_ed25519_happy_path(self) -> None:
        sig = sign_receipt_ed25519(self.trust_root, '{"ok":true}')
        self.assertTrue(sig.startswith(f"ed25519:{self.key_id}:"))
        self.assertTrue(verify_receipt_ed25519(self.trust_root, self.pub_dir, '{"ok":true}', sig))

    def test_sign_rejects_non_ed25519_key_file_swap(self) -> None:
        # TrustRoot caches its initial Ed25519 key in memory; replacing the PEM file on disk with
        # an RSA key exercises sign_receipt_ed25519's re-read type guard without mocking internals.
        rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        rsa_pem = rsa_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        self.trust_root.private_path.write_bytes(rsa_pem)
        with self.assertRaises(SecurityError) as ctx:
            sign_receipt_ed25519(self.trust_root, b"payload")
        self.assertEqual(ctx.exception.code, ERR_KEY)

    def test_verify_rejects_malformed_signature_formats(self) -> None:
        for bad_sig in ("", "not-a-signature", "hmac:abc:def", "ed25519::abc", f"ed25519:{self.key_id}:"):
            with self.subTest(bad_sig=bad_sig):
                with self.assertRaises(TamperError) as ctx:
                    verify_receipt_ed25519(self.trust_root, self.pub_dir, b"data", bad_sig)
                self.assertEqual(ctx.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_verify_rejects_wrong_key_id(self) -> None:
        sig = sign_receipt_ed25519(self.trust_root, b"data")
        _, _, sig_b64 = sig.split(":", 2)
        wrong_kid = f"ed25519:{'0' * len(self.key_id)}:{sig_b64}"
        with self.assertRaises(TamperError) as ctx:
            verify_receipt_ed25519(self.trust_root, self.pub_dir, b"data", wrong_kid)
        self.assertEqual(ctx.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_verify_rejects_corrupt_exported_public_key(self) -> None:
        sig = sign_receipt_ed25519(self.trust_root, b"data")
        pub_file = self.pub_dir / f"{self.key_id}.pub"
        pub_file.write_text("!!!not-valid-base64!!!\n", encoding="utf-8")
        with self.assertRaises(TamperError) as ctx:
            verify_receipt_ed25519(self.trust_root, self.pub_dir, b"data", sig)
        self.assertEqual(ctx.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_verify_rejects_mismatched_exported_public_key(self) -> None:
        sig = sign_receipt_ed25519(self.trust_root, b"data")
        other_pub = Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        pub_file = self.pub_dir / f"{self.key_id}.pub"
        pub_file.write_text(base64.b64encode(other_pub).decode("ascii") + "\n", encoding="utf-8")
        with self.assertRaises(TamperError) as ctx:
            verify_receipt_ed25519(self.trust_root, self.pub_dir, b"data", sig)
        self.assertEqual(ctx.exception.code, SEAL_TAMPER_ERROR_CODE)

    def test_verify_rejects_invalid_base64_and_tampered_payload(self) -> None:
        bad_b64_sig = f"ed25519:{self.key_id}:!!!bad-base64!!!"
        with self.assertRaises(TamperError) as bad_b64:
            verify_receipt_ed25519(self.trust_root, self.pub_dir, b"data", bad_b64_sig)
        self.assertEqual(bad_b64.exception.code, SEAL_TAMPER_ERROR_CODE)

        sig = sign_receipt_ed25519(self.trust_root, b"original-data")
        with self.assertRaises(TamperError) as mismatch:
            verify_receipt_ed25519(self.trust_root, self.pub_dir, b"tampered-data", sig)
        self.assertEqual(mismatch.exception.code, SEAL_TAMPER_ERROR_CODE)


if __name__ == "__main__":
    unittest.main()
