"""Hermetic tests for SecretScanner (SEC-005, E2E-12)."""

import sys
import tempfile
import unittest
from pathlib import Path

# Add repo root to sys.path so scripts can be imported cleanly
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from architect_framework.infrastructure.security.secret_scanner import SecretScanError, SecretScanner


class TestSecretScanner(unittest.TestCase):
    def setUp(self) -> None:
        self.scanner = SecretScanner()

    def test_clean_directory_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            (p / "README.md").write_text("# Clean project", encoding="utf-8")
            (p / ".env.example").write_text("API_KEY=\nJEV_KEY=", encoding="utf-8")
            findings = self.scanner.scan_path(p)
            self.assertEqual(len(findings), 0)
            # Must not raise
            self.scanner.enforce_clean(p)

    def test_forbidden_env_file_fails_with_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            (p / ".env").write_text("FOO=BAR", encoding="utf-8")
            with self.assertRaises(SecretScanError) as ctx:
                self.scanner.enforce_clean(p)
            self.assertEqual(ctx.exception.error_code, "ERR-SECRET-IN-ARTIFACT")
            self.assertIn("ERR-SECRET-IN-ARTIFACT", str(ctx.exception))

    def test_forbidden_private_key_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            pem = "-----" + "BEGIN RSA PRIVATE KEY" + "-----\nMIIE...\n-----END RSA PRIVATE KEY-----"
            (p / "id_rsa").write_text(pem, encoding="utf-8")
            with self.assertRaises(SecretScanError) as ctx:
                self.scanner.enforce_clean(p)
            self.assertEqual(ctx.exception.error_code, "ERR-SECRET-IN-ARTIFACT")

    def test_populated_api_key_content_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            key_line = "SDD_" + "JUDGE_API_KEY" + " = 'apikey_1234567890abcdef1234567890'"
            (p / "config.py").write_text(key_line, encoding="utf-8")
            with self.assertRaises(SecretScanError) as ctx:
                self.scanner.enforce_clean(p)
            self.assertEqual(ctx.exception.error_code, "ERR-SECRET-IN-ARTIFACT")

    def _git_repo(self, p: Path) -> None:
        import subprocess

        subprocess.run(["git", "init", "-q"], cwd=p, check=True)

    def test_respect_gitignore_skips_ignored_env_but_default_does_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            self._git_repo(p)
            (p / ".gitignore").write_text(".env\n", encoding="utf-8")
            (p / ".env").write_text("FOO=BAR", encoding="utf-8")
            self.assertTrue(self.scanner.scan_path(p))
            self.assertEqual(self.scanner.scan_path_respecting_gitignore(p), [])

    def test_respect_gitignore_still_flags_unignored_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            self._git_repo(p)
            (p / ".env").write_text("FOO=BAR", encoding="utf-8")
            self.assertTrue(self.scanner.scan_path_respecting_gitignore(p))

    def test_respect_gitignore_outside_git_repo_falls_back_to_full_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir)
            (p / ".env").write_text("FOO=BAR", encoding="utf-8")
            self.assertTrue(self.scanner.scan_path_respecting_gitignore(p))


if __name__ == "__main__":
    unittest.main()
