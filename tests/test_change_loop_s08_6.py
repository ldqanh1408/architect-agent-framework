"""Unit and fast CLI tests for S08.6 change loop, assert_recomputed re-review gating, and superseded receipt verify."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

import architect_framework.application.stages  # noqa: F401
from architect_framework.application.change.recompute import (
    assert_recomputed,
    close_change,
    open_change,
    record_change,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.repair_impact import pending_pages, record_page_lineage, reopen_pages
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.cli.main import main as cli_main
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic

ROOT = Path(__file__).resolve().parent.parent
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


def _run_cli(*argv: str) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli_main(list(argv))
    payload = json.loads(out.getvalue()) if out.getvalue().strip() else {}
    return code, payload, err.getvalue()


def _synthetic_change_ws(root: Path) -> tuple[ContractRepository, list[Path]]:
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "architecture").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "a.md").write_text("source a v1\n", encoding="utf-8")
    (root / "docs" / "b.md").write_text("source b v1\n", encoding="utf-8")
    p_a = root / "architecture" / "a.md"
    p_b = root / "architecture" / "b.md"
    p_a.write_text("# a\nFR-A\n", encoding="utf-8")
    p_b.write_text("# b\nFR-B\n", encoding="utf-8")
    layout = layout_for(root)
    layout.path("source_inventory").parent.mkdir(parents=True, exist_ok=True)
    layout.path("source_inventory").write_text(json.dumps(SourceInventoryScanner(root).scan()), encoding="utf-8")
    nodes = [{"path": "architecture/a.md", "context": "a"}, {"path": "architecture/b.md", "context": "b"}]
    layout.path("tree_preview").write_text(json.dumps({"digest": "plan-1", "nodes": nodes}), encoding="utf-8")
    ledger = {
        "normative_clauses": [
            {"clause_id": "FR-A", "context_slug": "a", "summary": "FR-A", "anchors": [{"file": "docs/a.md"}]},
            {"clause_id": "FR-B", "context_slug": "b", "summary": "FR-B", "anchors": [{"file": "docs/b.md"}]},
        ]
    }
    layout.path("canonical_ledger").write_text(json.dumps(ledger), encoding="utf-8")
    record_page_lineage(root)
    repo = ContractRepository(ROOT)
    pass_critic(root, repo)
    return repo, [p_a, p_b]


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class ChangeLoopS086Tests(unittest.TestCase):
    def test_assert_recomputed_blocks_until_reauthored_and_rereviewed(self) -> None:
        """S08.6 step 3: assert_recomputed blocks on drift, pending pages, AND missing post-change critic PASS."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo, (p_a, _p_b) = _synthetic_change_ws(root)
            layout = layout_for(root)

            # 1. Source drifts -> assert_recomputed blocks before reopen
            (root / "docs" / "a.md").write_text("source a v2\n", encoding="utf-8")
            with self.assertRaises(PipelineError) as err_drift:
                assert_recomputed(root)
            self.assertEqual(err_drift.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

            # 2. Reopen page & refresh inventory (drift cleared), but page not yet re-authored -> still blocked
            reopen_pages(root, {"architecture/a.md": ["source_changed:docs/a.md"]})
            record_change(
                root,
                {"changed": [{"path": "docs/a.md", "before": "b", "after": "a"}], "added": [], "removed": []},
                {"obligations": ["FR-A"], "pages": ["architecture/a.md"], "tasks": ["architecture/a.md"], "unmapped": []},
                ["architecture/a.md"],
            )
            layout.path("source_inventory").write_text(json.dumps(SourceInventoryScanner(root).scan()), encoding="utf-8")
            with self.assertRaises(PipelineError) as err_pending:
                assert_recomputed(root)
            self.assertEqual(err_pending.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

            # 3. Re-author page with updated text -> pending_pages cleared, STILL blocked until critic re-reviews new bytes!
            time.sleep(0.02)
            p_a.write_text("# a\nFR-A updated\n", encoding="utf-8")
            self.assertEqual(pending_pages(root), [])
            with self.assertRaises(PipelineError) as err_no_review:
                assert_recomputed(root)
            self.assertEqual(err_no_review.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

            # 4. Critic FAIL does not unblock assert_recomputed
            critic = CriticLineage(root, repo)
            attempts = critic.attempts()
            attempts.append(
                {
                    "attempt": 2,
                    "parent_attempt": 1,
                    "triggered_by": [],
                    "verdict": "FAIL",
                    "findings": [{"severity": "major", "error_code": "ERR-FINDING", "message": "fix", "target_page": "architecture/a.md"}],
                    "agent_id": "spec-critic-agent",
                    "pages_digest": critic.pages_digest(),
                    "recorded_at": "2099-01-01T00:00:00+00:00",
                }
            )
            layout.path("critic_lineage").write_text(
                json.dumps({"schema_version": "aaf-critic-lineage/v1", "attempts": attempts}), encoding="utf-8"
            )
            with self.assertRaises(PipelineError) as err_fail:
                assert_recomputed(root)
            self.assertEqual(err_fail.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

            # 5. Critic PASS after rework -> assert_recomputed succeeds, close_change marks RECOMPUTED
            p_a.write_text("# a\nFR-A updated\n", encoding="utf-8")
            attempts.append(
                {
                    "attempt": 3,
                    "parent_attempt": 2,
                    "triggered_by": attempts[-1]["findings"],
                    "verdict": "PASS",
                    "findings": [],
                    "agent_id": "spec-critic-agent",
                    "pages_digest": critic.pages_digest(),
                    "recorded_at": "2099-01-01T00:01:00+00:00",
                }
            )
            layout.path("critic_lineage").write_text(
                json.dumps({"schema_version": "aaf-critic-lineage/v1", "attempts": attempts}), encoding="utf-8"
            )
            assert_recomputed(root)
            close_change(root, "receipt-2")
            self.assertIsNone(open_change(root))

    def test_verify_receipt_reports_superseded_receipt_stale_with_changed_paths(self) -> None:
        """S08.6 step 4 & AC2: superseded receipt verifies STALE with changed_paths, never VERIFIED, and writes nothing."""
        from architect_framework.application.change.recompute import verify_receipt

        with tempfile.TemporaryDirectory(prefix="aaf-s086-") as tmp:
            base = Path(tmp)
            ws = base / "ws"
            key_store = base / "keys"
            ws.mkdir()
            repo = ContractRepository(ROOT)
            gateway = UnifiedJevGateway(rail_a=False)
            KeyProvider.reset()
            self.addCleanup(KeyProvider.reset)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(key_store)}):
                KeyProvider.install(RunKeyStore(ws).durable_run_key())
                materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=repo,
                    jev_gateway=gateway,
                    frame_catalog=FrameCatalog(ws, ROOT),
                    asset_resolver=AssetResolver(ws, ROOT),
                )
                pass_critic(ws, repo)
                svc = Stage4VerificationService(ws, contracts_repo=repo, gateway=gateway)
                first = svc.finalize_and_sign_receipt("run-e2e")
                self.assertEqual(verify_receipt(ws)["verdict"], "VERIFIED")

                # Re-sign a second receipt directly (zero page diff case) -> first MUST still verify STALE!
                second = svc.finalize_and_sign_receipt("run-e2e")
                self.assertEqual(second.supersedes, first.receipt_id)
                before_ws = _tree_hashes(ws)
                before_keys = _tree_hashes(key_store)
                verdict_old = verify_receipt(ws, receipt_id=first.receipt_id)
                self.assertEqual(verdict_old["verdict"], "STALE")
                self.assertEqual(verdict_old["status"], "STALE_GATE")
                self.assertEqual(verdict_old["superseded_by"], second.receipt_id)
                self.assertTrue(verdict_old["changed_paths"])
                self.assertEqual(_tree_hashes(ws), before_ws, "verify_receipt must write nothing")
                self.assertEqual(_tree_hashes(key_store), before_keys)

                # Missing receipt id -> MISSING / NO_RECEIPT
                missing = verify_receipt(ws, receipt_id="receipt-does-not-exist")
                self.assertEqual((missing["status"], missing["verdict"]), ("MISSING", "NO_RECEIPT"))

                # Unsafe receipt_id -> SecurityError
                with self.assertRaises(SecurityError):
                    verify_receipt(ws, receipt_id="../escape")

                # Tampered superseded receipt -> INVALID_SIGNATURE / TAMPERED
                kept_path = layout_for(ws).path("receipts_dir") / f"{first.receipt_id}.json"
                kept = json.loads(kept_path.read_text(encoding="utf-8"))
                kept["receipt"]["workspace_id"] = "ws-tampered"
                kept_path.write_text(json.dumps(kept), encoding="utf-8")
                tampered = verify_receipt(ws, receipt_id=first.receipt_id)
                self.assertEqual((tampered["status"], tampered["verdict"]), ("INVALID_SIGNATURE", "TAMPERED"))

            # Missing key store -> UNVERIFIABLE_KEY_UNAVAILABLE
            KeyProvider.reset()
            empty_keys = base / "no-keys"
            empty_keys.mkdir()
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(empty_keys)}):
                unverifiable = verify_receipt(ws, receipt_id=second.receipt_id)
                self.assertEqual(unverifiable["status"], "UNVERIFIABLE_KEY_UNAVAILABLE")
                self.assertEqual(list(empty_keys.rglob("*")), [])

    def test_cli_change_reopen_exits_zero_and_verify_receipt_id_exits_one_stale(self) -> None:
        """CLI `change reopen` exits 0 on NO_DRIFT/CHANGE_OPEN and `verify --receipt-id` reports STALE exit 1."""
        with tempfile.TemporaryDirectory(prefix="aaf-s086-cli-") as tmp:
            base = Path(tmp)
            ws = base / "ws"
            key_store = base / "keys"
            ws.mkdir()
            repo = ContractRepository(ROOT)
            gateway = UnifiedJevGateway(rail_a=False)
            KeyProvider.reset()
            self.addCleanup(KeyProvider.reset)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(key_store)}):
                KeyProvider.install(RunKeyStore(ws).durable_run_key())
                materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=repo,
                    jev_gateway=gateway,
                    frame_catalog=FrameCatalog(ws, ROOT),
                    asset_resolver=AssetResolver(ws, ROOT),
                )
                pass_critic(ws, repo)
                svc = Stage4VerificationService(ws, contracts_repo=repo, gateway=gateway)
                first = svc.finalize_and_sign_receipt("run-e2e")
                # Clean workspace: `change reopen` returns NO_DRIFT with exit code 0
                code_clean, out_clean, err_clean = _run_cli("--workspace", str(ws), "change", "reopen", "--json")
                self.assertEqual(code_clean, 0, (out_clean, err_clean))
                self.assertEqual(out_clean["status"], "NO_DRIFT")

                # Supersede with second receipt and verify old receipt via CLI --receipt-id
                second = svc.finalize_and_sign_receipt("run-e2e")
                KeyProvider.reset()
                before_ws = _tree_hashes(ws)
                code_old, out_old, _ = _run_cli("verify", str(ws), "--receipt-id", first.receipt_id)
                self.assertEqual(code_old, 1, out_old)
                self.assertEqual((out_old["status"], out_old["verdict"]), ("NOT_VERIFIED", "STALE"))
                self.assertEqual(out_old["receipt"]["status"], "STALE_GATE")
                self.assertEqual(out_old["receipt"]["superseded_by"], second.receipt_id)
                self.assertTrue(out_old["changed_paths"])
                self.assertEqual(_tree_hashes(ws), before_ws)

    def test_reopen_pages_prunes_resolved_pending_and_reopen_change_updates_unaffected(self) -> None:
        """repair_impact.reopen_pages prunes completed entries; rework.reopen_change keeps unaffected_pages disjoint."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _repo, (p_a, _p_b) = _synthetic_change_ws(root)
            layout = layout_for(root)
            reopen_pages(root, {"architecture/a.md": ["source_changed:docs/a.md"]})
            time.sleep(0.02)
            p_a.write_text("# a\nFR-A fixed\n", encoding="utf-8")
            self.assertEqual(pending_pages(root), [])
            reopen_pages(root, {"architecture/b.md": ["source_changed:docs/b.md"]})
            repair = json.loads(layout.path("repair_state").read_text(encoding="utf-8"))
            self.assertEqual(sorted(repair["pending"]), ["architecture/b.md"])
            self.assertEqual(repair["reopened"], ["architecture/b.md"])

            # Verify reopen_change updates unaffected_pages when _context_pages adds a page
            from architect_framework.application.change import rework as rework_mod

            runner = mock.MagicMock()
            runner.workspace_root = root
            runner.layout = layout
            runner.current_run_id.return_value = "run-1"
            (root / "docs" / "a.md").write_text("source a changed again\n", encoding="utf-8")
            with (
                mock.patch.object(rework_mod, "Stage1Handler") as mock_s1,
                mock.patch.object(rework_mod, "_context_pages", return_value=["architecture/b.md"]),
            ):
                mock_s1.return_value.run.return_value = {"status": "AWAITING_AUDIT", "advance_allowed": True}
                res = rework_mod.reopen_change(runner)
            self.assertEqual(res["status"], "CHANGE_OPEN")
            self.assertEqual(res["impact"]["pages"], ["architecture/a.md", "architecture/b.md"])
            self.assertEqual(res["impact"]["unaffected_pages"], [])

    def test_record_page_lineage_preserves_untouched_pages_lineage(self) -> None:
        """AC1 / S08.6 MUST: record_page_lineage preserves untouched global/unrelated pages' lineage entries."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            _repo, (p_a, _p_b) = _synthetic_change_ws(root)
            layout = layout_for(root)
            global_page = root / "architecture" / "global.md"
            global_page.write_text("# global\nOverview.\n", encoding="utf-8")
            preview = json.loads(layout.path("tree_preview").read_text(encoding="utf-8"))
            preview["nodes"].append({"path": "architecture/global.md", "context": ""})
            layout.path("tree_preview").write_text(json.dumps(preview), encoding="utf-8")
            before = record_page_lineage(root)["pages"]

            (root / "docs" / "a.md").write_text("source a v2\n", encoding="utf-8")
            reopen_pages(root, {"architecture/a.md": ["source_changed:docs/a.md"]})
            p_a.write_text("# a\nFR-A updated\n", encoding="utf-8")
            after = record_page_lineage(root)["pages"]
            self.assertNotEqual(after["architecture/a.md"], before["architecture/a.md"])
            self.assertEqual(after["architecture/b.md"], before["architecture/b.md"])
            self.assertEqual(after["architecture/global.md"], before["architecture/global.md"])


if __name__ == "__main__":
    unittest.main()
