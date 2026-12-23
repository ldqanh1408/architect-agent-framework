"""GJ-4: a process killed during Stage 3 is resumed by a new process without lost or duplicated work (task M4-08, tier T2).

The "kill" drops the driver and the server objects mid-wave with no graceful close; the workspace on disk is all
that is left. A NEW server instance (a new driver on the same workspace, same trust root) resumes. Each test
asserts the final state and the files on disk, never only a returned flag.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, ToolError, WorkerResult
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker
from tests.e2e.test_stage1_audit_flow import ORDERS

ANSWERS = {"approve_tree": "approve", "contexts": "orders"}
IDLE = {**WORKERS, "wave": lambda action, project: WorkerResult()}


def make_project(tmp: str) -> Path:
    root = Path(tmp) / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return root


def drive_to_wave(project: Path) -> tuple[HostDriver, dict[str, Any]]:
    """Run to the first Stage 3 dispatch; the worker is idle, so the wave job is leased and nothing is authored."""
    driver = HostDriver(project, workers=IDLE, answers=ANSWERS)
    try:
        driver.drive(goal="document this project", max_steps=14, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
    except DriverError:
        pass  # the idle author never advances Stage 3
    action = driver.call("architect_run_step")["action"]
    assert action["action"] == "DISPATCH" and action["lease"], action
    return driver, action


def complete(driver: HostDriver, action: dict[str, Any], pages: dict[str, str]) -> dict[str, Any]:
    lease = action["lease"]
    return driver.call(
        "architect_job_complete",
        job_id=action["job_id"],
        agent_id=lease["agent_id"],
        payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(pages)},
        pages=pages or None,
        lease_token=lease,
    )


def digests(project: Path) -> dict[str, str]:
    return {
        p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((project / "architecture").rglob("*.md"))
        if p.is_file() and p.relative_to(project).as_posix() != "architecture/RUN-REPORT.md"
    }


class KillDuringStage3Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = make_project(self._tmp.name)

    def resume(self) -> HostDriver:
        return HostDriver(self.project, workers=WORKERS, answers=ANSWERS)

    def finish(self, driver: HostDriver) -> dict[str, Any]:
        """From a resumed Stage 3: follow the server's envelopes to Stage 4, then critic, then finalize."""
        for _ in range(8):
            response = driver.call("architect_run_step")
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                return finalize_after_critic(driver)
            driver.respond(response["action"])
        self.fail("the resumed run did not reach Stage 4")

    def test_gj4_kill_before_any_page_is_committed_resumes_and_the_dead_workers_lease_is_stale(self) -> None:
        dead, action = drive_to_wave(self.project)
        planned = action["details"]["input"]["pages"]
        stray = self.project / "architecture" / "00-plan" / "half-written.md.tmp"
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_text("# half written by the dead worker", encoding="utf-8")
        dead_lease, dead_pages = action["lease"], author_worker(action, self.project).pages
        del dead, action  # hard kill: no stop, no close

        fresh = self.resume()
        # v1 post-wave scope audit catches the stray out-of-scope .tmp file left on disk before re-dispatching.
        blocked = fresh.call("architect_run_step")
        self.assertEqual(
            (blocked["status"], blocked["state"], blocked["code"]),
            ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-UNAUTHORIZED-WRITE"),
        )
        self.assertIn("half-written.md.tmp", blocked["blocked_reason"])
        self.assertEqual(blocked["action"]["details"]["recovery"]["cause"]["code"], "ERR-UNAUTHORIZED-WRITE")

        stray.unlink()
        again = fresh.call("architect_run_step", rerun=True)
        self.assertEqual((again["state"], again["action"]["action"]), ("STAGE3_WAVE_AUTHORING", "DISPATCH"))
        self.assertEqual(again["action"]["details"]["input"]["pages"], planned, "nothing was lost, nothing skipped")
        new_lease = again["action"]["lease"]
        self.assertEqual(new_lease["run_id"], dead_lease["run_id"])
        self.assertEqual(new_lease["attempt"], dead_lease["attempt"] + 1)
        self.assertNotEqual(new_lease["signature"], dead_lease["signature"])
        self.assertFalse(any("*" in scope for scope in new_lease["write_scopes"]), new_lease["write_scopes"])
        for page in planned:
            self.assertIn(page, new_lease["write_scopes"])

        with self.assertRaises(ToolError) as refused:
            fresh.call(
                "architect_job_complete",
                job_id=again["action"]["job_id"],
                agent_id=dead_lease["agent_id"],
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(dead_pages)},
                pages=dead_pages,
                lease_token=dead_lease,
            )
        self.assertIn("ERR-LEASE-STALE", refused.exception.message)
        self.assertIn("superseded", refused.exception.message)
        self.assertEqual(digests(self.project), {}, "the stale worker wrote nothing")
        self.assertEqual(fresh.server.fsm.current_state, "STAGE3_WAVE_AUTHORING")

        finalized = self.finish(fresh)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self.assertEqual(sorted(digests(self.project)), sorted(planned))
        self.assertTrue((self.project / "architecture" / "RUN-REPORT.md").is_file())
        receipt = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FINALIZED_DONE")
        self.assertEqual(receipt["verified_pages"], len(planned))

    def test_gj4_kill_with_some_pages_authored_keeps_them_and_redispatches_only_the_missing(self) -> None:
        dead, action = drive_to_wave(self.project)
        planned = action["details"]["input"]["pages"]
        authored = dict(list(author_worker(action, self.project).pages.items())[: len(planned) // 2])
        complete(dead, action, authored)
        kept = digests(self.project)
        self.assertEqual(sorted(kept), sorted(authored))
        second = dead.call("architect_run_step")["action"]  # the worker that holds this lease dies with it
        missing = [p for p in planned if p not in authored]
        self.assertEqual(second["details"]["input"]["pages"], missing)
        dead_lease = second["lease"]
        del dead, action, second  # hard kill

        fresh = self.resume()
        resumed = fresh.call("architect_run_step")["action"]
        self.assertEqual(resumed["details"]["input"]["pages"], missing, "only the missing pages are re-dispatched")
        self.assertEqual(resumed["lease"]["attempt"], dead_lease["attempt"] + 1)
        self.assertEqual(resumed["lease"]["run_id"], dead_lease["run_id"])
        with self.assertRaises(ToolError) as refused:
            fresh.call(
                "architect_job_complete",
                job_id=resumed["job_id"],
                agent_id=dead_lease["agent_id"],
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [missing[0]]},
                pages={missing[0]: "# stale worker output"},
                lease_token=dead_lease,
            )
        self.assertIn("ERR-LEASE-STALE", refused.exception.message)
        self.assertFalse((self.project / missing[0]).exists())
        self.assertEqual({p: digests(self.project)[p] for p in kept}, kept, "finished pages are untouched")

        missing_pages = {p: author_worker(resumed, self.project).pages[p] for p in missing}
        done = complete(fresh, resumed, missing_pages)
        self.assertEqual(done["status"], "ACCEPTED")
        # On-disk fact of the commit: every missing page now exists. (An idempotency key derived only from the job id
        # would answer ACCEPTED with the first commit's receipt and write nothing.)
        after_complete = digests(self.project)
        self.assertEqual(sorted(after_complete), sorted(planned), "the re-dispatched pages were written")
        self.assertEqual({p: after_complete[p] for p in kept}, kept)
        # Replaying the already-consumed v1 lease is refused with ERR-LEASE-REPLAY and mutates no pages.
        with self.assertRaises(ToolError) as replayed:
            complete(fresh, resumed, {missing[0]: "# replayed lease output\n"})
        self.assertIn("ERR-LEASE-REPLAY", replayed.exception.message)
        self.assertEqual(digests(self.project), after_complete)
        finalized = self.finish(fresh)
        self.assertEqual(finalized["state"], "FINALIZED_DONE")
        self.assertEqual(sorted(digests(self.project)), sorted(planned))
        self.assertTrue((self.project / "architecture" / "RUN-REPORT.md").is_file())

    def test_gj4_a_truncated_page_left_by_the_kill_does_not_reach_a_final_receipt(self) -> None:
        dead, action = drive_to_wave(self.project)
        planned = action["details"]["input"]["pages"]
        truncated = self.project / planned[0]
        truncated.parent.mkdir(parents=True, exist_ok=True)
        truncated.write_text("# Page\n\n## 1. Purpose\n\ntrunc", encoding="utf-8")
        del dead, action  # hard kill mid-write

        fresh = self.resume()
        resumed = fresh.call("architect_run_step")["action"]
        pages = author_worker(resumed, self.project).pages
        complete(fresh, resumed, {p: c for p, c in pages.items() if p != planned[0]})
        ended = None
        try:
            ended = self.finish(fresh)
        except (ToolError, AssertionError):
            pass  # refused or never reached Stage 4: both keep the truncated page out of a receipt
        # Q-13 (M4-08 defect fix): a truncated page is now re-dispatched and healed, so a run may legitimately finalize,
        # but only with the complete page. The intent is unchanged: a truncated page is never what a receipt certifies.
        if ended is not None and ended.get("state") == "FINALIZED_DONE":
            written = truncated.read_text(encoding="utf-8").replace(chr(13) + chr(10), chr(10))
            self.assertEqual(
                written, pages[planned[0]].replace(chr(13) + chr(10), chr(10)), "a truncated page was certified"
            )
        else:
            self.assertFalse((self.project / ".aaf" / "completion-receipt.json").exists())


if __name__ == "__main__":
    unittest.main()
