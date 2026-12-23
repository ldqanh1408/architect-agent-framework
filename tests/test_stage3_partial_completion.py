"""Stage 3 partial completion: the idempotency identity of a completion follows the work it covers (M4-08 defect).

A partial completion of a wave job followed by the completion of the missing pages is a new commit, an identical
completion is a replay, and a page counts as authored only when it matches the digest its committed receipt recorded.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.repair_impact import reopen_pages
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker
from tests.lease_test_support import mint_lease_token
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS, complete, digests, drive_to_wave, make_project

REPO_ROOT = Path(__file__).resolve().parents[1]


class PartialCompletionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project: Path = make_project(self._tmp.name)

    def _partial(self) -> tuple[HostDriver, dict[str, Any], dict[str, str], dict[str, Any], list[str]]:
        driver, action = drive_to_wave(self.project)
        planned = action["details"]["input"]["pages"]
        everything = author_worker(action, self.project).pages
        first = dict(list(everything.items())[: len(planned) // 2])
        receipt = complete(driver, action, first)
        return driver, receipt, everything, first, planned

    def test_the_rest_of_a_partially_completed_job_is_a_new_commit_that_writes_the_rest(self) -> None:
        driver, first_receipt, everything, first, planned = self._partial()
        missing = [p for p in planned if p not in first]
        second = driver.call("architect_run_step")["action"]
        self.assertEqual(second["job_id"], first_receipt["job_id"], "the same job id is re-dispatched")
        done = complete(driver, second, {p: everything[p] for p in missing})
        self.assertEqual(done["status"], "ACCEPTED")
        self.assertNotEqual(done["receipt_id"], first_receipt["receipt_id"])
        self.assertNotEqual(done["idempotency_key"], first_receipt["idempotency_key"])
        self.assertEqual(sorted(digests(self.project)), sorted(planned))

    def test_an_identical_completion_is_a_replay_and_a_consumed_lease_is_refused(self) -> None:
        driver, first_receipt, everything, first, planned = self._partial()
        before = digests(self.project)
        second = driver.call("architect_run_step")["action"]
        replay = complete(driver, second, dict(first))  # the same content again, under a fresh valid lease
        self.assertEqual(replay["receipt_id"], first_receipt["receipt_id"], "same content, same receipt")
        self.assertEqual(replay["idempotency_key"], first_receipt["idempotency_key"])
        self.assertEqual(digests(self.project), before, "a replay writes nothing")
        with self.assertRaises(ToolError) as refused:
            complete(driver, second, dict(first))
        self.assertIn("ERR-LEASE-REPLAY", refused.exception.message)

    def test_a_truncated_planned_page_is_redispatched_and_overwritten(self) -> None:
        driver, action = drive_to_wave(self.project)
        planned = action["details"]["input"]["pages"]
        everything = author_worker(action, self.project).pages
        stray = self.project / planned[0]
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_text("# Page\n\n## 1. Purpose\n\ntrunc", encoding="utf-8")
        user_file = self.project / "docs" / "orders.md"
        user_before = user_file.read_bytes()
        del driver, action  # hard kill

        fresh = HostDriver(self.project, workers=WORKERS, answers=ANSWERS)
        resumed = fresh.call("architect_run_step")["action"]
        self.assertEqual(resumed["details"]["input"]["pages"], planned, "the truncated page is not authored")
        done = complete(fresh, resumed, everything)
        self.assertEqual(done["status"], "ACCEPTED")
        self.assertEqual((self.project / planned[0]).read_text(encoding="utf-8"), everything[planned[0]])
        self.assertEqual(user_file.read_bytes(), user_before, "files outside the plan are never touched")


class CommittedPagesAreNeverOverwrittenTests(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()
        self.server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")

    def _complete(self, pages: dict[str, str]) -> dict[str, Any]:
        lease = mint_lease_token(self.server, job_id="j-1", agent_id="worker", scopes=["architecture/**"])
        return self.server.architect_job_complete(job_id="j-1", agent_id="worker", pages=pages, lease_token=lease)

    def _text(self, rel: str) -> str:
        return (self.ws / rel).read_text(encoding="utf-8")

    def test_same_path_with_other_content_after_commit_is_a_replay_of_the_original(self) -> None:
        first = self._complete({"architecture/a.md": "AAA"})
        again = self._complete({"architecture/a.md": "BBB"})
        self.assertEqual(again["receipt_id"], first["receipt_id"])
        self.assertEqual(again["idempotency_key"], first["idempotency_key"])
        self.assertEqual(self._text("architecture/a.md"), "AAA")

    def test_overlap_commits_the_new_pages_and_leaves_the_old_ones_untouched(self) -> None:
        first = self._complete({"architecture/a.md": "AAA"})
        both = self._complete({"architecture/a.md": "CHANGED", "architecture/b.md": "BBB"})
        self.assertNotEqual(both["receipt_id"], first["receipt_id"])
        self.assertEqual(self._text("architecture/a.md"), "AAA")
        self.assertEqual(self._text("architecture/b.md"), "BBB")
        self.assertEqual(both["pages_committed"], 1)

    def test_a_committed_page_that_no_longer_matches_its_receipt_is_written_again(self) -> None:
        self._complete({"architecture/a.md": "AAA"})
        (self.ws / "architecture" / "a.md").write_text("tr", encoding="utf-8")
        healed = self._complete({"architecture/a.md": "AAA"})
        self.assertEqual(healed["pages_committed"], 1)
        self.assertEqual(self._text("architecture/a.md"), "AAA")

    def test_a_reopened_page_is_rewritten_and_the_others_stay_untouched(self) -> None:
        first = self._complete({"architecture/a.md": "AAA", "architecture/b.md": "BBB"})
        reopen_pages(self.ws, {"architecture/a.md": ["critic_finding"]})
        redone = self._complete({"architecture/a.md": "AAA2", "architecture/b.md": "OTHER"})
        self.assertNotEqual(redone["receipt_id"], first["receipt_id"])
        self.assertEqual(self._text("architecture/a.md"), "AAA2")
        self.assertEqual(self._text("architecture/b.md"), "BBB")

    def test_replaying_an_old_completion_after_a_reopen_is_not_a_silent_no_op(self) -> None:
        self._complete({"architecture/a.md": "AAA"})
        reopen_pages(self.ws, {"architecture/a.md": ["critic_finding"]})
        again = self._complete({"architecture/a.md": "AAA"})
        self.assertEqual(again["pages_committed"], 1)
        self.assertTrue(again["writes_performed"] >= 1)


if __name__ == "__main__":
    unittest.main()
