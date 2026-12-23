"""GJ-REC-01: Offline verification of a finalized receipt in a fresh process with network blocked (P06-29, SPEC_08 S08.3)."""

from __future__ import annotations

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

from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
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
    "        raise OSError('network blocked in GJ-REC-01 offline verify')\n"
    "def _blocked_conn(*_args, **_kwargs):\n"
    "    raise OSError('network blocked in GJ-REC-01 offline verify')\n"
    "socket.socket = _BlockedSocket\n"
    "socket.create_connection = _blocked_conn\n"
    "from architect_framework.interfaces.cli.main import main\n"
    "sys.exit(main(['verify', *sys.argv[1:]]))\n"
)


def _tree_hash(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _offline_env(key_store: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "AAF_WORKSPACE"}
    return {
        **env,
        **BLANK_JEV_ENV,
        "PYTHONUTF8": "1",
        "PYTHONPATH": str(ROOT),
        "AAF_KEY_STORE": str(key_store),
    }


def _run_offline_verify(*args: str, key_store: Path, block_network: bool = True) -> tuple[int, dict[str, Any]]:
    if block_network:
        cmd = [sys.executable, "-c", BLOCK_NETWORK_VERIFY, *args]
    else:
        cmd = [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", "verify", *args]
    proc = subprocess.run(  # noqa: S603 - fixed test invocation
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        env=_offline_env(key_store),
        timeout=120,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, payload


class GjReceiptOfflineVerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-rec-01-")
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
        KeyProvider.reset()
        cls.addClassCleanup(KeyProvider.reset)

    def test_gj_rec_01_fresh_process_offline_verify_passes_and_writes_nothing(self) -> None:
        """GJ-REC-01: finalize -> fresh process -> socket blocked -> architect-runtime verify -> exit 0 VERIFIED."""
        self.assertEqual(self.finalized["state"], "FINALIZED_DONE")
        before_project = _tree_hash(self.project)
        before_keys = _tree_hash(self.key_store)

        code, out = _run_offline_verify(str(self.project), key_store=self.key_store, block_network=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["status"], "VERIFIED")
        self.assertEqual(out["verdict"], "VERIFIED")
        self.assertTrue(out["verified"])
        self.assertEqual(out["gate"]["status"], "PASS")
        self.assertEqual(out["receipt"]["status"], "VERIFIED")
        self.assertEqual(out["receipt"]["verdict"], "VERIFIED")

        expected_catalog = pinned_digest(self.project)
        self.assertTrue(expected_catalog)
        self.assertEqual(out["receipt"]["catalog_digest"], expected_catalog)
        self.assertEqual(out["receipt"]["decision_rail"], {"effective": "b", "source": "default"})
        approval = out["receipt"]["approval"]
        self.assertEqual(approval["option_id"], "approve")

        receipt_disk = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt_disk["catalog_digest"], expected_catalog)
        self.assertEqual(receipt_disk["decision_rail"], {"effective": "b", "source": "default"})
        self.assertEqual(receipt_disk["approval"]["subject_digest"], receipt_disk["plan_digest"])
        self.assertEqual(approval["subject_digest"], receipt_disk["plan_digest"])

        self.assertEqual(_tree_hash(self.project), before_project, "verify must write zero files in workspace")
        self.assertEqual(_tree_hash(self.key_store), before_keys, "verify must write zero files in key store")

        # Also prove the shipped runtime launcher CLI works identically in a fresh process.
        launcher_code, launcher_out = _run_offline_verify(
            str(self.project), key_store=self.key_store, block_network=False
        )
        self.assertEqual((launcher_code, launcher_out["status"], launcher_out["verdict"]), (0, "VERIFIED", "VERIFIED"))
        self.assertEqual(_tree_hash(self.project), before_project)

    def test_verify_exit_codes_for_missing_key_no_receipt_and_errors(self) -> None:
        """AC2: exit 1 for UNVERIFIABLE_KEY_UNAVAILABLE and NO_RECEIPT; exit 2 for non-folder and corrupt state."""
        empty_keys = self.base / "missing-keys"
        empty_keys.mkdir(exist_ok=True)
        code, out = _run_offline_verify(str(self.project), key_store=empty_keys, block_network=True)
        self.assertEqual(code, 1, out)
        self.assertEqual(out["status"], "NOT_VERIFIED")
        self.assertEqual(out["verdict"], "UNVERIFIABLE_KEY_UNAVAILABLE")
        self.assertEqual(out["receipt"]["status"], "UNVERIFIABLE_KEY_UNAVAILABLE")
        self.assertEqual(list(empty_keys.rglob("*")), [])

        bare_dir = self.base / "no-run"
        bare_dir.mkdir(exist_ok=True)
        code_bare, out_bare = _run_offline_verify(str(bare_dir), key_store=self.key_store, block_network=True)
        self.assertEqual(code_bare, 1, out_bare)
        self.assertEqual(out_bare["status"], "NOT_VERIFIED")
        self.assertEqual(out_bare["verdict"], "NO_RECEIPT")
        self.assertEqual(list(bare_dir.rglob("*")), [])

        receipt_file = self.project / ".aaf" / "completion-receipt.json"
        original_receipt = receipt_file.read_bytes()
        try:
            receipt_file.unlink()
            code_missing, out_missing = _run_offline_verify(
                str(self.project), key_store=self.key_store, block_network=True
            )
        finally:
            receipt_file.write_bytes(original_receipt)
        self.assertEqual(code_missing, 1, out_missing)
        self.assertEqual(out_missing["status"], "NOT_VERIFIED")
        self.assertEqual(out_missing["verdict"], "NO_RECEIPT")
        self.assertEqual(out_missing["receipt"]["status"], "MISSING")

        code_err, out_err = _run_offline_verify(str(self.base / "does-not-exist"), key_store=self.key_store)
        self.assertEqual(code_err, 2, out_err)
        self.assertEqual(out_err["status"], "ERROR")

        preview_file = self.project / ".aaf" / "tree-preview.json"
        original_preview = preview_file.read_bytes()
        try:
            preview_file.write_text("{corrupt", encoding="utf-8")
            code_corrupt, out_corrupt = _run_offline_verify(
                str(self.project), key_store=self.key_store, block_network=True
            )
        finally:
            preview_file.write_bytes(original_preview)
        self.assertEqual(code_corrupt, 2, out_corrupt)
        self.assertEqual(out_corrupt["status"], "ERROR")
        self.assertTrue(out_corrupt.get("code"))


if __name__ == "__main__":
    unittest.main()
