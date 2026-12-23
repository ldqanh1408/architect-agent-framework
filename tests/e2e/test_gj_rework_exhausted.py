"""GJ-REWORK-01: critic fails the same page through the rework budget; round 4 raises SELECTION extra_round/stop over MCP; both answers driven to their end state (P06-27, S03.4, S06.3, SPEC_11)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.stage4_lineage import MAX_HEAL_ROUNDS
from architect_framework.application.stages.stage4_verify import REWORK_EXHAUSTED_QUESTION_ID
from tests.e2e.critic_support import finding, project_at_stage4, revising_author, run_critic
from tests.e2e.critic_worker import critic_worker
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

PAGE = "architecture/00-plan/concern-inventory.md"


def _read_aaf(project: Path, rel: str) -> dict[str, Any]:
    return json.loads((project / ".aaf" / rel).read_text(encoding="utf-8"))


def _page_bytes(project: Path) -> dict[str, bytes]:
    return {p.relative_to(project).as_posix(): p.read_bytes() for p in (project / "architecture").rglob("*.md")}


class TestGJReworkExhausted(unittest.TestCase):
    _baseline_tmp: tempfile.TemporaryDirectory[str]
    _stage4_baseline: Path
    _exhausted_baseline: Path
    _stage4_page_bytes: dict[str, bytes]
    _round4_question: dict[str, Any]
    _round4_step: dict[str, Any]
    _round4_last_critic: dict[str, Any]
    _rework_wave_pages: list[list[str]]

    @classmethod
    def setUpClass(cls) -> None:
        cls._baseline_tmp = tempfile.TemporaryDirectory()
        _, src = project_at_stage4({"review": critic_worker()}, authors=revising_author)
        cls._stage4_baseline = Path(cls._baseline_tmp.name) / "orders_stage4"
        shutil.copytree(src, cls._stage4_baseline)
        shutil.rmtree(src.parent, ignore_errors=True)
        cls._stage4_page_bytes = _page_bytes(cls._stage4_baseline)

        cls._exhausted_baseline = Path(cls._baseline_tmp.name) / "orders_exhausted"
        shutil.copytree(cls._stage4_baseline, cls._exhausted_baseline)
        workers = {**WORKERS, "wave": revising_author, "review": critic_worker((("FAIL", [finding(PAGE)]),))}
        driver = HostDriver(
            cls._exhausted_baseline,
            workers=workers,
            answers={"approve_tree": "approve", "contexts": "orders"},
        )
        cls._rework_wave_pages = []
        last: dict[str, Any] = {}
        for _ in range(MAX_HEAL_ROUNDS + 1):
            last = run_critic(driver)
            if driver.call("architect_runs_observe")["current_state"] == "STAGE3_WAVE_AUTHORING":
                wave_action = driver.call("architect_run_step")["action"]
                cls._rework_wave_pages.append(list(wave_action["details"]["input"]["pages"]))
                driver.run_worker(wave_action)
        cls._round4_last_critic = last
        cls._round4_step = driver.call("architect_run_step")
        cls._round4_question = dict(cls._round4_step["action"]["question"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls._baseline_tmp.cleanup()

    def _copy_workspace(
        self,
        source: Path,
        critic: Any,
        *,
        answers: Mapping[str, str] | None = None,
        host_shape: str | None = None,
    ) -> tuple[HostDriver, Path]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name) / "orders"
        shutil.copytree(source, project)
        workers = {**WORKERS, "wave": revising_author, "review": critic}
        merged_answers = {"approve_tree": "approve", "contexts": "orders", **dict(answers or {})}
        driver = HostDriver(project, workers=workers, answers=merged_answers, host_shape=host_shape)
        return driver, project

    def _assert_round4_exhaustion_shape(self, project: Path) -> dict[str, Any]:
        self.assertEqual(self._rework_wave_pages, [[PAGE]] * MAX_HEAL_ROUNDS)
        self.assertEqual(self._round4_last_critic["status"], "BLOCKED")
        self.assertEqual(self._round4_last_critic["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertEqual(self._round4_step["status"], "AWAITING_USER")
        self.assertEqual(self._round4_step["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertTrue(self._round4_step["recovery"]["next_command"])
        self.assertEqual(self._round4_step["action"]["action"], "ASK_USER")
        question = self._round4_question
        self.assertEqual(question["type"], "SELECTION")
        self.assertEqual(question["question_id"], REWORK_EXHAUSTED_QUESTION_ID)
        self.assertEqual([o["option_id"] for o in question["options"]], ["extra_round", "stop"])
        self.assertIn("after 3 of 3 rework rounds", question["prompt_intent"])
        self.assertNotIn("after 4 of 3", question["prompt_intent"])
        after = _page_bytes(project)
        self.assertEqual(
            {p for p in self._stage4_page_bytes if self._stage4_page_bytes[p] != after[p]} - {PAGE},
            set(),
            "only failing page may change during rework",
        )
        return question

    def test_gj_rework_01_stop_blocks_with_recovery(self) -> None:
        critic = critic_worker((("FAIL", [finding(PAGE)]),))
        driver, project = self._copy_workspace(self._exhausted_baseline, critic)
        question = self._assert_round4_exhaustion_shape(project)

        answered = driver.call("architect_ask_user", request_id=question["request_id"], option_id="stop")
        self.assertEqual(answered["status"], "ANSWER_RECORDED")
        self.assertEqual(answered["state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(answered["action"]["action"], "BLOCKED")
        self.assertEqual(answered["action"]["details"]["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertTrue(answered["action"]["details"]["recovery"]["next_command"])

        # Stepping again stays BLOCKED with recovery and does not re-ask
        again = driver.call("architect_run_step")
        self.assertEqual(again["status"], "BLOCKED")
        self.assertEqual(again["state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(again["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertTrue(again["recovery"]["next_command"])
        self.assertEqual(again["action"]["action"], "BLOCKED")

        # Finalize remains refused and person decision is recorded
        with self.assertRaises(ToolError):
            driver.call("architect_run_finalize")
        dec = _read_aaf(project, "decisions/rework-exhausted-attempt-4.json")
        self.assertEqual((dec["choice"], dec["decision_source"]), ("stop", "person"))
        self.assertEqual(len(_read_aaf(project, "reviews/critic-lineage.json")["attempts"]), MAX_HEAL_ROUNDS + 1)

    def test_gj_rework_01_extra_round_pass_reaches_finalized(self) -> None:
        critic = critic_worker((("PASS", ()),))
        driver, project = self._copy_workspace(self._exhausted_baseline, critic)
        question = self._assert_round4_exhaustion_shape(project)

        answered = driver.call("architect_ask_user", request_id=question["request_id"], option_id="extra_round")
        self.assertEqual(answered["status"], "ANSWER_RECORDED")
        self.assertEqual(answered["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(answered["action"]["details"]["reopened_pages"], [PAGE])

        # Stage 3 reopens ONLY the failing page
        wave_action = driver.call("architect_run_step")["action"]
        self.assertEqual(wave_action["details"]["input"]["pages"], [PAGE])
        driver.run_worker(wave_action)

        # Extra round critic attempt 5 PASSES -> finalize reaches FINALIZED_DONE
        run_critic(driver)
        after = _page_bytes(project)
        self.assertEqual(
            {p for p in self._stage4_page_bytes if self._stage4_page_bytes[p] != after[p]} - {PAGE},
            set(),
            "only failing page may change",
        )
        step_final = driver.call("architect_run_step")
        self.assertEqual(step_final["action"]["action"], "FINALIZE")
        finalized = driver.call("architect_run_finalize")
        self.assertEqual(finalized["state"], "FINALIZED_DONE")

        attempts = _read_aaf(project, "reviews/critic-lineage.json")["attempts"]
        self.assertEqual([a["verdict"] for a in attempts], ["FAIL", "FAIL", "FAIL", "FAIL", "PASS"])
        receipt = _read_aaf(project, "completion-receipt.json")
        self.assertTrue(
            any(
                d.get("dp") == "REWORK-EXHAUSTED"
                and d.get("choice") == "extra_round"
                and d.get("decision_source") == "person"
                for d in receipt["decisions"]
            ),
            receipt["decisions"],
        )

    def test_gj_rework_01_extra_round_allows_only_one_more_round(self) -> None:
        critic = critic_worker((("FAIL", [finding(PAGE)]),))
        driver, project = self._copy_workspace(self._exhausted_baseline, critic)
        question = self._assert_round4_exhaustion_shape(project)

        answered = driver.call("architect_ask_user", request_id=question["request_id"], option_id="extra_round")
        self.assertEqual(answered["state"], "STAGE3_WAVE_AUTHORING")
        wave_action = driver.call("architect_run_step")["action"]
        self.assertEqual(wave_action["details"]["input"]["pages"], [PAGE])
        driver.run_worker(wave_action)

        # Attempt 5 FAILS -> immediately EXHAUSTED, no second rework and no second extra_round
        fifth = run_critic(driver)
        self.assertEqual(fifth["status"], "BLOCKED")
        self.assertEqual(fifth["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertEqual(driver.call("architect_runs_observe")["current_state"], "BLOCKED_NEEDS_HUMAN")

        again = driver.call("architect_run_step")
        self.assertEqual(again["status"], "BLOCKED")
        self.assertEqual(again["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertEqual(again["action"]["action"], "BLOCKED")
        self.assertTrue(again["recovery"]["next_command"])
        self.assertEqual(InteractionService(project).open_requests(), [])
        self.assertEqual(len(_read_aaf(project, "reviews/critic-lineage.json")["attempts"]), MAX_HEAL_ROUNDS + 2)
        with self.assertRaises(ToolError):
            driver.call("architect_run_finalize")

    def test_gj_rework_01_selection_over_mcp_one_call_host(self) -> None:
        # Full end-to-end drive from Stage 4 through 3 rework rounds + round-4 SELECTION on one_call (DSH) host shape
        verdicts_pass = tuple([("FAIL", [finding(PAGE)])] * (MAX_HEAL_ROUNDS + 1) + [("PASS", ())])
        critic_extra = critic_worker(verdicts_pass)
        driver_extra, project_extra = self._copy_workspace(
            self._stage4_baseline,
            critic_extra,
            answers={REWORK_EXHAUSTED_QUESTION_ID: "extra_round"},
            host_shape="one_call",
        )
        driver_extra.drive_on(max_steps=50)
        self.assertEqual(driver_extra.call("architect_runs_observe")["current_state"], "FINALIZED_DONE")
        self.assertTrue(
            any(
                t["tool"] == "architect_ask_user" and t["arguments"].get("option_id") == "extra_round"
                for t in driver_extra.transcript
            )
        )
        self.assertEqual(len(_read_aaf(project_extra, "reviews/critic-lineage.json")["attempts"]), MAX_HEAL_ROUNDS + 2)

        # Also drive `stop` over MCP on one_call host shape from the exhausted snapshot
        critic_stop = critic_worker((("FAIL", [finding(PAGE)]),))
        driver_stop, project_stop = self._copy_workspace(
            self._exhausted_baseline,
            critic_stop,
            answers={REWORK_EXHAUSTED_QUESTION_ID: "stop"},
            host_shape="one_call",
        )
        driver_stop.drive_on(max_steps=20)
        self.assertEqual(driver_stop.call("architect_runs_observe")["current_state"], "BLOCKED_NEEDS_HUMAN")
        self.assertTrue(
            any(
                t["tool"] == "architect_ask_user" and t["arguments"].get("option_id") == "stop"
                for t in driver_stop.transcript
            )
        )
        self.assertEqual(len(_read_aaf(project_stop, "reviews/critic-lineage.json")["attempts"]), MAX_HEAL_ROUNDS + 1)


if __name__ == "__main__":
    unittest.main()
