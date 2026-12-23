"""Branch tests for secret_scanner.py refusal and boundary paths (CF-32 / P06-61)."""

from __future__ import annotations

import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from architect_framework.infrastructure.security import (
    SecretScanError,
    SecretScanner,
    scan_directory_for_secrets,
)
from architect_framework.infrastructure.security.secret_scanner import main


class TestSecretScannerBranches(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-secret-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.scanner = SecretScanner()

    def test_scan_path_missing_target_returns_empty_and_enforce_clean_passes(self) -> None:
        missing = self.root / "does-not-exist"
        self.assertEqual(self.scanner.scan_path(missing), [])
        self.scanner.enforce_clean(missing)

    def test_large_file_over_2mb_skips_content_scan_but_secret_filename_still_rejected(self) -> None:
        oversized_txt = self.root / "blob.txt"
        key_line = b"SDD_JUDGE_API_" + b"KEY = 'apikey_1234567890abcdef1234567890'\n"
        oversized_txt.write_bytes(b"a" * (2 * 1024 * 1024 + 16) + key_line)
        self.assertEqual(self.scanner.scan_path(oversized_txt), [])

        oversized_env = self.root / ".env"
        oversized_env.write_bytes(b"x" * (2 * 1024 * 1024 + 16))
        with self.assertRaises(SecretScanError) as ctx:
            self.scanner.enforce_clean(oversized_env)
        self.assertEqual(ctx.exception.error_code, "ERR-SECRET-IN-ARTIFACT")
        self.assertTrue(ctx.exception.findings)

    def test_scan_directory_for_secrets_clean_enforce_and_non_enforce(self) -> None:
        clean_dir = self.root / "clean"
        clean_dir.mkdir()
        (clean_dir / "notes.md").write_text("# Clean\n", encoding="utf-8")
        self.assertEqual(scan_directory_for_secrets(clean_dir, enforce=True), [])

        dirty_dir = self.root / "dirty"
        dirty_dir.mkdir()
        (dirty_dir / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
        findings = scan_directory_for_secrets(dirty_dir, enforce=False)
        self.assertEqual(len(findings), 1)
        self.assertIn(".env", findings[0])

        with self.assertRaises(SecretScanError) as ctx:
            scan_directory_for_secrets(dirty_dir, enforce=True)
        self.assertEqual(ctx.exception.error_code, "ERR-SECRET-IN-ARTIFACT")

    def test_main_clean_and_dirty_without_gitignore_flag(self) -> None:
        clean_dir = self.root / "cli-clean"
        clean_dir.mkdir()
        (clean_dir / "README.md").write_text("# Clean\n", encoding="utf-8")

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["secret_scanner.py", str(clean_dir)]):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main()
        self.assertEqual(rc, 0)
        self.assertIn("Secret scan PASS", out.getvalue())
        self.assertEqual(err.getvalue(), "")

        dirty_dir = self.root / "cli-dirty"
        dirty_dir.mkdir()
        (dirty_dir / ".env").write_text("SECRET=1\n", encoding="utf-8")

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["secret_scanner.py", str(dirty_dir)]):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main()
        self.assertEqual(rc, 1)
        self.assertIn("ERR-SECRET-IN-ARTIFACT", err.getvalue())

    def test_main_respect_gitignore_pass_and_fail(self) -> None:
        repo = self.root / "cli-git"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
        (repo / ".env").write_text("IGNORED=1\n", encoding="utf-8")

        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["secret_scanner.py", str(repo), "--respect-gitignore"]):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main()
        self.assertEqual(rc, 0)
        self.assertIn("Secret scan PASS", out.getvalue())

        # Unignored secret file triggers failure exit code 1 with ERR-SECRET-IN-ARTIFACT
        (repo / "id_rsa").write_text(
            "-----" + "BEGIN RSA PRIVATE KEY" + "-----\nMIIE...\n-----END RSA PRIVATE KEY-----\n",
            encoding="utf-8",
        )
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["secret_scanner.py", str(repo), "--respect-gitignore"]):
            with redirect_stdout(out), redirect_stderr(err):
                rc = main()
        self.assertEqual(rc, 1)
        self.assertIn("ERR-SECRET-IN-ARTIFACT", err.getvalue())

    def test_scan_distribution_surface_and_redact_text(self) -> None:
        surface_root = self.root / "dist-root"
        (surface_root / "exported_skills").mkdir(parents=True)
        (surface_root / "exported_skills" / ".env").write_text("SECRET=1\n", encoding="utf-8")
        (surface_root / "unlisted").mkdir(parents=True)
        (surface_root / "unlisted" / ".env").write_text("IGNORED=1\n", encoding="utf-8")

        findings = self.scanner.scan_distribution_surface(surface_root)
        self.assertEqual(len(findings), 1)
        self.assertIn("exported_skills", findings[0])

        raw = "SDD_JUDGE_API_" + "KEY = 'apikey_1234567890abcdef1234567890'"
        redacted = self.scanner.redact_text(raw, "[REDACTED]")
        self.assertIn("[REDACTED]", redacted)
        self.assertNotIn("apikey_1234567890abcdef1234567890", redacted)


if __name__ == "__main__":
    unittest.main()
