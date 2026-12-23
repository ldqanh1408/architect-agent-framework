"""Stage 4: the critic is a dispatched reviewer job with attempt lineage, and the receipt covers the evidence (task M4-05, tier T2)."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from architect_framework.application.stages.stage4_lineage import MAX_HEAL_ROUNDS as BUDGET
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from tests.e2e.critic_support import finding, finalized_project, project_at_stage4, run_critic
from tests.e2e.critic_worker import critic_worker
from tests.e2e.host_driver import ToolError


def read(project: Path, name: str) -> dict:
    return json.loads((project / ".aaf" / name).read_text(encoding="utf-8"))


PAGE = "architecture/00-plan/concern-inventory.md"  # a page every plan has


def first_page(project: Path) -> str:
    return sorted(p.relative_to(project).as_posix() for p in (project / "architecture").rglob("*.md"))[0]


class CriticJobTests(unittest.TestCase):
    def test_finalize_without_a_critic_result_is_refused_and_signs_nothing(self) -> None:
        driver, project = project_at_stage4({"review": critic_worker()})
        with self.assertRaises(ToolError) as caught:
            driver.call("architect_run_finalize")
        self.assertIn("ERR-CRITIC-RESULT-MISSING", str(caught.exception))
        self.assertFalse((project / ".aaf" / "completion-receipt.json").exists())
        self.assertEqual(driver.call("architect_runs_observe")["current_state"], "STAGE4_VERIFICATION_AND_JEV")

    def test_the_critic_is_dispatched_under_a_lease_through_the_job_path(self) -> None:
        driver, project = project_at_stage4({"review": critic_worker()})
        action = driver.call("architect_run_step")["action"]
        self.assertEqual((action["action"], action["job_id"]), ("DISPATCH", "review:critic"))
        self.assertTrue(action["lease"] and action["subagent_prompt"])
        job_input = action["details"]["input"]
        self.assertEqual((job_input["attempt"], job_input["parent_attempt"]), (1, None))
        self.assertIn(first_page(project), job_input["pages"])

    def test_a_pass_lets_the_run_finalize_with_one_recorded_attempt(self) -> None:
        driver, project = finalized_project()
        attempts = read(project, "reviews/critic-lineage.json")["attempts"]
        self.assertEqual([(a["attempt"], a["parent_attempt"], a["verdict"]) for a in attempts], [(1, None, "PASS")])
        self.assertEqual(driver.call("architect_runs_observe")["current_state"], "FINALIZED_DONE")

    def test_a_critic_that_is_the_author_is_refused(self) -> None:
        driver, _ = project_at_stage4({"review": critic_worker()})
        action = driver.call("architect_run_step")["action"]
        wave_author = driver.server.stage_execution.critic.author_agent_id()
        self.assertNotEqual(action["target_agent"], wave_author)
        with self.assertRaises(Exception) as caught:
            driver.server.stage_execution.critic.accept("review:critic", wave_author, {})
        self.assertIn("ERR-RUBBER-STAMP-DETECTED", str(caught.exception))

    def test_a_malformed_verdict_is_not_recorded(self) -> None:
        driver, project = project_at_stage4({"review": critic_worker((("MAYBE", ()),))})
        with self.assertRaises(Exception):
            run_critic(driver)
        self.assertFalse((project / ".aaf" / "reviews" / "critic-lineage.json").exists())

    def test_a_fail_without_a_page_to_rework_is_not_accepted(self) -> None:
        driver, _ = project_at_stage4({"review": critic_worker((("FAIL", ()),))})
        with self.assertRaises(Exception):
            run_critic(driver)


class ReworkLineageTests(unittest.TestCase):
    def test_rework_records_parent_findings_and_verdict_and_reopens_only_the_named_page(self) -> None:
        page = PAGE
        critic = critic_worker((("FAIL", [finding(page)]), ("PASS", ())))
        driver, project = project_at_stage4({"review": critic})
        before = {p.relative_to(project).as_posix(): p.read_bytes() for p in (project / "architecture").rglob("*.md")}
        result = run_critic(driver)
        self.assertEqual(result["status"], "ACCEPTED")
        self.assertEqual(driver.call("architect_runs_observe")["current_state"], "STAGE3_WAVE_AUTHORING")
        again = driver.call("architect_run_step")["action"]
        self.assertEqual((again["job_id"], again["details"]["input"]["pages"]), ("wave:batch_1", [page]))
        driver.run_worker(again)
        run_critic(driver)
        attempts = read(project, "reviews/critic-lineage.json")["attempts"]
        self.assertEqual([a["verdict"] for a in attempts], ["FAIL", "PASS"])
        self.assertEqual((attempts[1]["attempt"], attempts[1]["parent_attempt"]), (2, 1))
        self.assertEqual(attempts[1]["triggered_by"], attempts[0]["findings"])
        self.assertEqual(attempts[0]["findings"][0]["target_page"], page)
        self.assertEqual([c["attempt"] for c in critic.calls], [1, 2])
        self.assertEqual(critic.calls[1]["prior_findings"], attempts[0]["findings"])
        after = {p.relative_to(project).as_posix(): p.read_bytes() for p in (project / "architecture").rglob("*.md")}
        self.assertEqual({p for p in before if before[p] != after[p]} - {page}, set(), "only the named page may change")
        driver.call("architect_run_step")
        done = driver.call("architect_run_finalize")
        self.assertEqual(done["state"], "FINALIZED_DONE")
        receipt = read(project, "completion-receipt.json")
        self.assertEqual([a["attempt"] for a in receipt["attempt_lineage"]], [1, 2])

    def test_an_exhausted_retry_budget_blocks_the_run_with_a_recovery(self) -> None:
        critic = critic_worker((("FAIL", [finding(PAGE)]),))
        driver, project = project_at_stage4({"review": critic})
        last = {}
        for _ in range(BUDGET + 1):
            last = run_critic(driver)
            if driver.call("architect_runs_observe")["current_state"] == "STAGE3_WAVE_AUTHORING":
                driver.run_worker(driver.call("architect_run_step")["action"])
        attempts = read(project, "reviews/critic-lineage.json")["attempts"]
        self.assertEqual(len(attempts), BUDGET + 1)
        self.assertEqual(driver.call("architect_runs_observe")["current_state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(last["status"], "BLOCKED", last)
        self.assertEqual(last["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertTrue(last["recovery"]["next_command"])
        with self.assertRaises(ToolError):
            driver.call("architect_run_finalize")


class ReceiptCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.driver, cls.project = finalized_project()

    def service(self) -> Stage4VerificationService:
        return Stage4VerificationService(
            self.project, key_provider=self.driver.server.key_provider
        )

    def test_the_receipt_covers_plan_ledger_pages_lineage_and_actor(self) -> None:
        receipt = read(self.project, "completion-receipt.json")
        self.assertEqual(receipt["plan_digest"], read(self.project, "tree-preview.json")["digest"])
        self.assertTrue(receipt["ledger_digest"] and receipt["lineage_digest"])
        self.assertEqual(
            set(receipt["page_digests"]),
            {
                p.relative_to(self.project).as_posix()
                for p in (self.project / "architecture").rglob("*.md")
                if p.relative_to(self.project).as_posix() != "architecture/RUN-REPORT.md"
            },
        )
        self.assertEqual(
            receipt["report_sha256"],
            hashlib.sha256((self.project / "architecture" / "RUN-REPORT.md").read_bytes()).hexdigest(),
        )
        self.assertEqual(receipt["actor"], "dsh:model_relayed")  # harness:assurance of the recorded approve answer (P02-12)
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")

    def test_changing_a_covered_file_invalidates_the_receipt(self) -> None:
        page = self.project / first_page(self.project)
        original = page.read_bytes()
        page.write_bytes(original + b"\nedited after signing\n")
        self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")
        page.write_bytes(original)
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")
        for name in ("canonical-architecture-ledger.json", "tree-preview.json", "reviews/critic-lineage.json"):
            target = self.project / ".aaf" / name
            raw = target.read_bytes()
            target.write_bytes(raw.replace(b"{", b'{"tamper": 1,', 1))
            self.assertNotEqual(self.service().verify_completion_receipt()["status"], "VERIFIED", name)
            target.write_bytes(raw)
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")

    def test_changing_the_receipt_invalidates_it(self) -> None:
        path = self.project / ".aaf" / "completion-receipt.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        original = path.read_bytes()
        data["actor"] = "human:someone-else"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.service().verify_completion_receipt()["status"], "INVALID_SIGNATURE")
        path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
