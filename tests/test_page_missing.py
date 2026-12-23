"""P07-04: Deleted planned page blocks with ERR-PAGE-MISSING and resolves only after restore (SPEC_09 S09.2)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.fsm.blocked_resolution import active_blocked_markers
from architect_framework.application.recovery import plain_recovery_words, recovery_for, user_files_from_details
from architect_framework.application.stages.stage4_receipt import finalize_and_sign_receipt
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS

ROOT = Path(__file__).resolve().parents[1]


def _read_events(workspace: Path) -> list[dict]:
    path = layout_for(workspace).path("events")
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class PageMissingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0704-")
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "orders"
        (self.project / "docs").mkdir(parents=True)
        (self.project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8", newline="")

    def _drive_to_stage4(self) -> tuple[HostDriver, str, str]:
        driver = HostDriver(self.project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "orders"})
        steps = driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        pages = sorted(
            p.relative_to(self.project).as_posix()
            for p in (self.project / "architecture").rglob("*.md")
            if p.is_file() and p.relative_to(self.project).as_posix() != "architecture/RUN-REPORT.md"
        )
        self.assertTrue(pages)
        target_rel = pages[0]
        saved_text = (self.project / target_rel).read_text(encoding="utf-8")
        return driver, target_rel, saved_text

    def test_recovery_and_plain_words_format_missing_pages_without_aaf(self) -> None:
        """recovery_for and plain_recovery_words surface missing_pages cleanly without exposing .aaf/."""
        repo = ContractRepository(ROOT)
        missing = "architecture/00-plan/concern-inventory.md"
        rec = recovery_for(
            repo,
            "ERR-PAGE-MISSING",
            f"Planned page(s) deleted from disk: {missing}. Restore the file or reopen the page.",
            artifact=missing,
        )
        self.assertEqual(rec["artifact"], missing)
        self.assertIn("Restore the file or reopen the page", str(rec["next_action"]))
        self.assertNotIn(".aaf", json.dumps(rec))

        details = {"missing_pages": [missing, ".aaf/secret.json"], "artifact": missing}
        files = user_files_from_details(details, workspace=self.project, code="ERR-PAGE-MISSING")
        self.assertEqual(files, [missing])

        catalog = repo.load("error-catalog").get("errors") or {}
        words = plain_recovery_words(catalog, "ERR-PAGE-MISSING", user_files=files)
        self.assertIn("Restore the file or reopen the page", words["next"])
        self.assertIn(missing, words["next"])
        self.assertIn("ERR-PAGE-MISSING", words["next"])
        self.assertNotIn(".aaf", json.dumps(words))

    def test_delete_page_blocks_step_and_resolves_only_after_restore(self) -> None:
        """Delete planned page -> BLOCKED_NEEDS_HUMAN (ERR-PAGE-MISSING) -> step/rerun stay blocked -> restore -> RESOLVED."""
        driver, target_rel, saved_text = self._drive_to_stage4()
        target_file = self.project / target_rel
        layout = layout_for(self.project)

        target_file.unlink()
        self.assertFalse(target_file.exists())

        # 1. Step detects deleted page and transitions to BLOCKED_NEEDS_HUMAN with ERR-PAGE-MISSING.
        first = driver.call("architect_run_step")
        self.assertEqual((first["status"], first["state"], first["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-PAGE-MISSING"))
        self.assertFalse(target_file.exists(), "deleted planned page must never be silently re-created")
        self.assertEqual(active_blocked_markers(layout), ["page-missing"])
        self.assertIn("Restore the file or reopen the page", first["recovery"]["next_action"])
        self.assertNotIn(".aaf", json.dumps(first["user_view"]))
        self.assertIn(target_rel, first["user_view"]["files"])
        self.assertIn("Restore the file or reopen the page", first["user_view"]["next"])

        version_after_block = driver.server.fsm.state_version
        events_after_block = _read_events(self.project)

        # 2. Step without --rerun stays blocked with the same code and state_version.
        again = driver.call("architect_run_step")
        self.assertEqual((again["status"], again["state"], again["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-PAGE-MISSING"))
        self.assertEqual(driver.server.fsm.state_version, version_after_block)
        self.assertEqual(_read_events(self.project), events_after_block)
        self.assertFalse(target_file.exists())

        # 3. Step with --rerun while still missing keeps BLOCKED_NEEDS_HUMAN and leaves marker active.
        still_missing = driver.call("architect_run_step", rerun=True)
        self.assertEqual((still_missing["status"], still_missing["state"], still_missing["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-PAGE-MISSING"))
        self.assertEqual(active_blocked_markers(layout), ["page-missing"])
        self.assertFalse((layout.path("blocked_dir") / "resolved" / "page-missing.json").exists())
        self.assertFalse(target_file.exists())

        # 4. Restore file on disk -> step --rerun emits RESOLVED, archives marker, and continues run to FINALIZED_DONE.
        target_file.write_text(saved_text, encoding="utf-8", newline="")
        resumed = driver.call("architect_run_step", rerun=True)
        self.assertEqual(resumed["state"], "STAGE4_VERIFICATION_AND_JEV")
        self.assertEqual(active_blocked_markers(layout), [])
        self.assertTrue((layout.path("blocked_dir") / "resolved" / "page-missing.json").is_file())

        resolved_events = [
            e for e in _read_events(self.project) if e.get("event") == "state_transition" and e.get("fsm_event") == "RESOLVED"
        ]
        self.assertEqual(len(resolved_events), 1)
        self.assertEqual(resolved_events[0]["marker"], "page-missing")
        self.assertEqual(resolved_events[0]["from"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(resolved_events[0]["to"], "STAGE4_VERIFICATION_AND_JEV")

        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))

    def test_change_and_finalize_raise_err_page_missing_when_page_deleted(self) -> None:
        """Both change (architect_runs_control) and finalize raise ERR-PAGE-MISSING when a planned page is deleted."""
        driver, target_rel, _ = self._drive_to_stage4()
        target_file = self.project / target_rel
        target_file.unlink()

        with self.assertRaises(ToolError) as change_err:
            driver.call("architect_runs_control", action="detect")
        self.assertIn("ERR-PAGE-MISSING", change_err.exception.message)
        self.assertFalse(target_file.exists())

        with self.assertRaises(ToolError) as finalize_err:
            driver.call("architect_run_finalize")
        self.assertIn("ERR-PAGE-MISSING", finalize_err.exception.message)
        self.assertFalse(target_file.exists())

        svc = Stage4VerificationService(self.project, contracts_repo=ContractRepository(ROOT), gateway=UnifiedJevGateway(rail_a=False))
        with self.assertRaises(PipelineError) as direct_err:
            finalize_and_sign_receipt(svc, driver.server.fsm.ensure_run_id())
        self.assertEqual(direct_err.exception.code, "ERR-PAGE-MISSING")
        self.assertFalse(target_file.exists())


if __name__ == "__main__":
    unittest.main()
