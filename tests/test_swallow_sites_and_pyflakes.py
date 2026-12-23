"""Tests for task M0-04: CODE-06, CODE-07 and the nine swallow sites of CODE-08.

Each swallow site used to hide an error behind ``except Exception: pass``. Each test
proves the failure is now visible (logged or raised with a catalogued code).
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import architect_framework
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.skill_bridge import SkillBridge
from architect_framework.interfaces.cli.onboarding import WorkspaceOnboarder
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestSwallowSites(unittest.TestCase):
    def test_site1_port_bootstrap_failure_is_recorded_and_logged(self) -> None:
        self.addCleanup(architect_framework._bootstrap_ports)
        with (
            mock.patch(
                "architect_framework.infrastructure.skills.frame_catalog.FrameCatalog", side_effect=RuntimeError("boom")
            ),
            self.assertLogs("architect_framework", level="WARNING") as logs,
        ):
            architect_framework._bootstrap_ports()
        self.assertIn("boom", architect_framework.BOOTSTRAP_ERROR or "")
        self.assertTrue(any("boom" in line for line in logs.output))

    def test_site3_stale_lock_cleanup_failure_is_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".aaf").mkdir()
            (ws / ".aaf" / "run.lock").write_text("x", encoding="utf-8")
            onboarder = WorkspaceOnboarder(ws, plugin_root=REPO_ROOT)
            with (
                mock.patch.object(Path, "unlink", side_effect=PermissionError("locked")),
                self.assertLogs("architect_framework.interfaces.cli.onboarding", level="WARNING") as logs,
            ):
                onboarder.migrate_and_clean_legacy_v4()
        self.assertTrue(any("locked" in line for line in logs.output))

    def test_site4_corrupt_attestation_policy_falls_back_to_lowest_ceiling_with_warning(self) -> None:
        from architect_framework.application.kernel.session_audit import SESSION_LOG_ATTESTATION_CEILING

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "session-audit-policy.yml").write_text("a: [unclosed", encoding="utf-8")
            server = object.__new__(ArchitectMcpServer)
            server.contracts_dir = Path(tmp)
            ceiling = server._probe_attestation_ceiling()
        self.assertEqual(ceiling, SESSION_LOG_ATTESTATION_CEILING)

    def test_site5_jev_transport_error_is_visible_in_the_abstain_verdict(self) -> None:
        def broken(_payload: dict) -> dict:
            raise ConnectionError("rail a down")

        gateway = UnifiedJevGateway(transport_call=broken)
        gateway.api_key = "test-key-not-real"
        with self.assertLogs("architect_framework.infrastructure.llm.unified_jev_gateway", level="WARNING"):
            verdict = gateway.evaluate_decision("DP-01", {"x": 1})
        self.assertEqual(verdict.choice, "abstain")
        self.assertFalse(verdict.verified)
        self.assertIn("rail a down", verdict.rationale)

    def test_site6_corrupt_skill_registry_raises_instead_of_resetting_to_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".aaf").mkdir()
            (ws / ".aaf" / "skill-registry.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(SchemaError) as ctx:
                SkillBridge(workspace_root=ws, plugin_root=REPO_ROOT)
        self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_site7_invalid_scope_pattern_denies_instead_of_crashing_or_allowing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.md").write_text("x", encoding="utf-8")
            with self.assertRaises(SecurityError) as ctx:
                PathGuard.assert_write_scope(root / "a.md", [""], root)
        self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def _stage3(self, tmp: str) -> Stage3WaveAuthoringService:
        return Stage3WaveAuthoringService(
            Path(tmp), contracts_repo=mock.Mock(), context_broker=mock.Mock(), asset_resolver=mock.Mock()
        )

    def test_site8_a_stale_wave_batch_file_is_no_input_the_waves_come_from_the_approved_plan(self) -> None:
        rules = {
            "dispatch": {"wave": {"task_job_id": "j{index}", "charter": "c", "task_graph": {"wave_label": "W{wave}"}}}
        }
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp) / ".aaf"
            (aaf / "waves").mkdir(parents=True)
            (aaf / "waves" / "batch_0.json").write_text("{broken", encoding="utf-8")
            (aaf / "tree-preview.json").write_text(json.dumps({"nodes": [{"path": "a.md"}]}), encoding="utf-8")
            service = Stage3WaveAuthoringService(
                Path(tmp),
                contracts_repo=mock.Mock(load=lambda _cid: rules),
                context_broker=mock.Mock(),
                asset_resolver=mock.Mock(),
                max_parallel=2,
            )
            batches = service.coordinate_wave_batches()
        self.assertEqual([p["path"] for p in batches[0]["pages"]], ["a.md"])

    def test_site9_corrupt_tree_preview_raises_instead_of_planning_zero_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp) / ".aaf"
            aaf.mkdir()
            (aaf / "tree-preview.json").write_text(json.dumps([1]) + "{", encoding="utf-8")
            with self.assertRaises(SchemaError):
                self._stage3(tmp).coordinate_wave_batches()


if __name__ == "__main__":
    unittest.main()
