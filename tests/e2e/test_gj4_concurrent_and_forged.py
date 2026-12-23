"""Concurrent workers and forged completions at the job_complete boundary (task M4-08, tier T2).

Every refusal must name an error code and a recovery, and must leave the pages and the run state as they were.
"""

from __future__ import annotations

import dataclasses
import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS, complete, drive_to_wave, make_project

SCOPE_A, SCOPE_B = "architecture/par-a/**", "architecture/par-b/**"
PAGES_A = {"architecture/par-a/one.md": "# A one\n", "architecture/par-a/two.md": "# A two\n"}
PAGES_B = {"architecture/par-b/one.md": "# B one\n"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def disk_state(project: Path) -> dict[str, Any]:
    """Pages and run state: what a refused call must not change."""
    pages = {
        p.relative_to(project).as_posix(): sha(p) for p in sorted((project / "architecture").rglob("*")) if p.is_file()
    }
    return {"pages": pages, "fsm": sha(project / ".aaf" / "run_fsm_state.json")}


def lease_for(driver: HostDriver, job: str, scope: str, agent: str = "worker-x", **kw: Any) -> dict[str, Any]:
    scopes = [scope, f".aaf/jobs/{job.replace(':', '_')}.json"]
    return dataclasses.asdict(driver.server.lease_manager.mint_lease("run-latest", job, agent, "", scopes, **kw))


def send(
    driver: HostDriver, job: str, lease: dict[str, Any], pages: dict[str, str] | None, **kw: Any
) -> dict[str, Any]:
    return driver.call(
        "architect_job_complete",
        job_id=job,
        agent_id=kw.pop("agent_id", lease["agent_id"]),
        payload=kw.pop("payload", {"status": "DONE"}),
        pages=pages,
        lease_token=lease,
        **kw,
    )


class ConcurrentWorkersTests(unittest.TestCase):
    def started(self) -> tuple[HostDriver, Path]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = make_project(tmp.name)
        driver = HostDriver(project, workers=WORKERS, answers=ANSWERS)
        driver.call("architect_run_start", goal="document this project")
        return driver, project

    def run_order(self, order: str) -> tuple[dict[str, Any], dict[str, str]]:
        driver, project = self.started()
        leases = {
            "wave:par_a": lease_for(driver, "wave:par_a", SCOPE_A, "worker-a"),
            "wave:par_b": lease_for(driver, "wave:par_b", SCOPE_B, "worker-b"),
        }
        pages = {"wave:par_a": PAGES_A, "wave:par_b": PAGES_B}
        receipts = {}
        for job in ("wave:par_a", "wave:par_b") if order == "ab" else ("wave:par_b", "wave:par_a"):
            receipts[job] = send(driver, job, leases[job], pages[job])
        for job, result in receipts.items():
            self.assertEqual((result["status"], result["lease_verified"]), ("ACCEPTED", True), job)
        return receipts, disk_state(project)["pages"]

    def test_two_workers_finishing_different_jobs_in_either_order_give_the_same_pages(self) -> None:
        receipts_ab, pages_ab = self.run_order("ab")
        receipts_ba, pages_ba = self.run_order("ba")
        self.assertEqual(pages_ab, pages_ba, "the result does not depend on the completion order")
        self.assertEqual(sorted(p for p in pages_ab if "/par-" in p), sorted([*PAGES_A, *PAGES_B]))
        self.assertEqual(receipts_ab["wave:par_a"]["pages_committed"], len(PAGES_A))
        self.assertEqual(receipts_ba["wave:par_b"]["pages_committed"], len(PAGES_B))

    def test_a_worker_cannot_write_into_the_page_scope_of_the_other_job(self) -> None:
        driver, project = self.started()
        lease_a = lease_for(driver, "wave:par_a", SCOPE_A, "worker-a")
        lease_for(driver, "wave:par_b", SCOPE_B, "worker-b")
        before = disk_state(project)
        with self.assertRaises(ToolError) as refused:
            send(driver, "wave:par_a", lease_a, {**PAGES_A, **PAGES_B})
        self.assertIn("ERR-UNAUTHORIZED-WRITE", refused.exception.message)
        self.assertEqual(
            disk_state(project), before, "nothing of the refused batch was written, not even the in-scope pages"
        )

    def test_the_same_job_completed_twice_is_refused_as_a_replay_and_changes_nothing(self) -> None:
        driver, project = self.started()
        lease = lease_for(driver, "wave:par_a", SCOPE_A, "worker-a")
        send(driver, "wave:par_a", lease, PAGES_A)
        after_first = disk_state(project)
        with self.assertRaises(ToolError) as refused:
            send(driver, "wave:par_a", lease, {"architecture/par-a/one.md": "# rewritten by the second completion\n"})
        self.assertIn("ERR-LEASE-REPLAY", refused.exception.message)
        self.assertEqual(disk_state(project), after_first)
        self.assertEqual(
            (project / "architecture/par-a/one.md").read_text(encoding="utf-8"), PAGES_A["architecture/par-a/one.md"]
        )

    def test_the_real_wave_job_completed_twice_keeps_the_first_commit(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        driver, action = drive_to_wave(make_project(tmp.name))
        page = action["details"]["input"]["pages"][0]
        complete(driver, action, {page: "# first\n"})
        first = (driver.project / page).read_text(encoding="utf-8")
        with self.assertRaises(ToolError) as refused:
            complete(driver, action, {page: "# second\n"})
        self.assertIn("ERR-LEASE-REPLAY", refused.exception.message)
        self.assertEqual((driver.project / page).read_text(encoding="utf-8"), first)


class ForgedCompletionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._seed_tmp = tempfile.TemporaryDirectory()
        seed_driver, cls.action = drive_to_wave(make_project(cls._seed_tmp.name))
        cls._seed_project = seed_driver.project
        cls.job = cls.action["job_id"]
        cls.page = cls.action["details"]["input"]["pages"][0]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._seed_tmp.cleanup()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "orders"
        shutil.copytree(self._seed_project, self.project)
        self.driver = HostDriver(self.project, workers=WORKERS, answers=ANSWERS)

    def refused(self, expected: str, job: str, lease: dict[str, Any], pages: dict[str, str] | None, **kw: Any) -> str:
        before = disk_state(self.project)
        with self.assertRaises(ToolError) as ctx:
            send(self.driver, job, lease, pages, **kw)
        message = ctx.exception.message
        self.assertIn(expected, message)
        self.assertTrue(message.split("]", 1)[-1].strip(), "an error code alone is not a recovery message")
        self.assertEqual(disk_state(self.project), before, "a refused completion changes no page and no run state")
        self.assertFalse((self.project / self.page).exists())
        return message

    def forged(self, **changes: Any) -> dict[str, Any]:
        return {**lease_for(self.driver, self.job, "architecture/**", "system-architect-agent"), **changes}

    def test_a_forged_ticket_signature_is_refused(self) -> None:
        lease = self.forged()
        lease["signature"] = "0" * len(lease["signature"])
        self.refused("ERR-UNAUTHORIZED-WRITE", self.job, lease, {self.page: "# forged\n"})

    def test_a_ticket_whose_scope_was_widened_is_refused(self) -> None:
        lease = self.forged()
        lease["write_scopes"] = ["**"]
        self.refused("ERR-UNAUTHORIZED-WRITE", self.job, lease, {"outside.txt": "x"})
        self.assertFalse((self.project / "outside.txt").exists())

    def test_an_expired_lease_is_refused(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/**", "system-architect-agent", duration_seconds=-5)
        self.refused("ERR-LEASE-EXPIRED", self.job, lease, {self.page: "# late\n"})

    def test_a_revoked_lease_is_refused(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/**", "system-architect-agent")
        self.driver.server.lease_manager.revoke(self.job)
        self.refused("ERR-LEASE-", self.job, lease, {self.page: "# revoked\n"})

    def test_a_lease_of_another_job_is_refused(self) -> None:
        other = lease_for(self.driver, "wave:other", "architecture/**", "system-architect-agent")
        self.refused("ERR-UNAUTHORIZED-WRITE", self.job, other, {self.page: "# wrong job\n"})

    def test_a_lease_of_another_agent_is_refused(self) -> None:
        lease = lease_for(self.driver, self.job, "architecture/**", "system-architect-agent")
        self.refused("ERR-UNAUTHORIZED-WRITE", self.job, lease, {self.page: "# wrong agent\n"}, agent_id="someone-else")

    def test_a_completion_without_any_lease_is_refused(self) -> None:
        before = disk_state(self.project)
        with self.assertRaises(ToolError) as ctx:
            self.driver.call(
                "architect_job_complete",
                job_id=self.job,
                agent_id="a",
                payload={"status": "AUTHORED"},
                pages={self.page: "# no lease\n"},
            )
        self.assertIn("ERR-", ctx.exception.message)
        self.assertEqual(disk_state(self.project), before)

    def test_a_result_claiming_authored_pages_that_were_not_written_does_not_advance_the_run(self) -> None:
        planned = self.action["details"]["input"]["pages"]
        lease = self.driver.call("architect_run_step")["action"]["lease"]
        send(
            self.driver,
            self.job,
            lease,
            None,
            agent_id=lease["agent_id"],
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": planned},
        )
        self.assertEqual([p for p in planned if (self.project / p).exists()], [], "the claim wrote no page")
        again = self.driver.call("architect_run_step")
        self.assertEqual(again["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(again["action"]["details"]["input"]["pages"], planned, "every page is still owed")
        with self.assertRaises(ToolError):
            self.driver.call("architect_run_finalize")

    def test_a_critic_pass_sent_during_stage3_is_refused(self) -> None:
        job = self.driver.server.stage_execution.critic.plan.job_id("review")
        lease = lease_for(self.driver, job, ".aaf/jobs/**", "reviewer")
        verdict = {
            "schema_version": "ReviewCriticResult/v1",
            "status": "COMPLETED",
            "target_page": "architecture/",
            "verdict": "PASS",
            "findings": [],
        }
        before = disk_state(self.project)
        with self.assertRaises(ToolError) as ctx:
            send(self.driver, job, lease, None, payload=verdict)
        self.assertIn("ERR-STAGE-PRECONDITION-FAILED", ctx.exception.message)
        self.assertEqual(disk_state(self.project), before)
        self.assertEqual(self.driver.server.stage_execution.critic.attempts(), [])


if __name__ == "__main__":
    unittest.main()
