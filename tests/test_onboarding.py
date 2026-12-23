"""Unit and integration tests for Workspace Onboarding and Legacy Migration."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from architect_framework.interfaces.cli.onboarding import WorkspaceOnboarder
from architect_framework.interfaces.cli.main import main
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestWorkspaceOnboarding(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmpdir.name)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_onboarding_fresh_workspace(self) -> None:
        onboarder = WorkspaceOnboarder(self.ws, plugin_root=REPO_ROOT)
        res = onboarder.init_v5_workspace()

        expected_version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(res.status, "SUCCESS")
        self.assertEqual(res.version, expected_version)
        self.assertTrue(res.contracts_passed)
        self.assertTrue(res.frames_passed)
        self.assertTrue(res.secrets_clean)
        self.assertTrue(res.user_data_preserved)
        self.assertFalse(res.legacy_migrated)

        # Check v5 directories created
        self.assertTrue((self.ws / ".aaf" / "locks").exists())
        self.assertTrue((self.ws / ".aaf" / "jobs").exists())
        self.assertTrue((self.ws / ".aaf" / "skills").exists())

    def test_legacy_v4_safe_migration_and_data_preservation(self) -> None:
        # Simulate legacy v4 environment with existing user architecture deliverables
        old_aaf = self.ws / ".aaf"
        old_aaf.mkdir(parents=True)
        (old_aaf / "legacy_state.json").write_text('{"v4_run": "run-001"}', encoding="utf-8")
        (old_aaf / "stale.lock").write_text("locked", encoding="utf-8")

        # Simulate existing user architecture documents
        user_arch = self.ws / "architecture" / "01-system"
        user_arch.mkdir(parents=True)
        user_spec = user_arch / "system-overview.md"
        user_content = "# My Production System\nImportant user architecture design."
        user_spec.write_text(user_content, encoding="utf-8")

        onboarder = WorkspaceOnboarder(self.ws, plugin_root=REPO_ROOT)
        res = onboarder.init_v5_workspace()

        self.assertEqual(res.status, "SUCCESS")
        self.assertTrue(res.legacy_migrated)
        self.assertIsNotNone(res.legacy_archive_path)

        # Check legacy state was safely archived
        legacy_archive = self.ws / ".aaf-legacy-v4"
        self.assertTrue((legacy_archive / "legacy_state.json").exists())

        # Check user architecture file was 100% PRESERVED untouched
        self.assertTrue(user_spec.exists())
        self.assertEqual(user_spec.read_text(encoding="utf-8"), user_content)

    def test_cli_onboard_command(self) -> None:
        # P02-21 (29212148): `onboard` is read-only - "writes nothing unless --archive-legacy is given"
        # (interfaces/cli/main.py), so the workspace's file list is the same before and after.
        def snapshot() -> list[str]:
            return sorted(path.relative_to(self.ws).as_posix() for path in self.ws.rglob("*"))

        before = snapshot()
        exit_code = main(["--workspace", str(self.ws), "onboard", "--json"])
        self.assertEqual(exit_code, 0)
        self.assertEqual(snapshot(), before)

    def test_onboard_all_harnesses(self) -> None:
        """Run the expensive workspace preflight once, then probe all harness descriptors."""
        harnesses = [
            "antigravity", "claude", "codex", "cursor", "dsh", "generic",
            "hermes", "kilocode", "omp", "openclaw", "opencode", "pi",
        ]
        onboarder = WorkspaceOnboarder(self.ws, plugin_root=REPO_ROOT)
        baseline = onboarder.init_v5_workspace(harness="generic")
        self.assertEqual(baseline.status, "SUCCESS")
        self.assertTrue(baseline.contracts_passed)
        self.assertTrue(baseline.frames_passed)
        self.assertTrue(baseline.secrets_clean)

        # Harness-specific behavior is descriptor loading/configuration and an
        # independent MCP probe. The filesystem audit is shared across hosts.
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")
        for h in harnesses:
            info = onboarder.configure_harness(h)
            self.assertEqual(info["harness_id"], h)
            self.assertIn("dispatch_strategy", info)
            self.assertNotIn("mcp_config", info)
            self.assertIn("install_command", info)
            probe = server.architect_harness_probe(h)
            self.assertEqual(probe["status"], "known", f"Harness {h} probe failed")


if __name__ == "__main__":
    unittest.main()
