"""The Stage 0 decision stage rewrites the v3 passport when a reviewer or the person decides (task M2-03)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.infrastructure.contracts.repository import ContractRepository
from tests.e2e.host_driver import HostDriver
from tests.corpus import load_corpus, materialize, scripted_contexts
from tests.e2e.test_decision_ladder_flow import verdict_worker

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "schemas/policy.schema.json#/$defs/project-passport"


class PassportV3DecisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # ml_serving has 2 competing candidates that frame conditions cannot settle alone, so DP-05/DP-01 asks the reviewer.
        entry = next(p for p in load_corpus() if p.id == "ml_serving")
        self.project = materialize(entry, Path(self._tmp.name))
        self.contexts = scripted_contexts(entry)
        self.repo = ContractRepository(REPO_ROOT)

    def _start_to_decide(self, worker: Any) -> tuple[HostDriver, dict[str, Any]]:
        driver = HostDriver(
            self.project,
            workers={"decide": worker},
            answers={"contexts": self.contexts, "depth": "standard"},
        )
        current = driver.call("architect_run_start", goal="document the service")
        for _ in range(5):
            action = current.get("action") or {}
            if action.get("action") != "ASK_USER":
                return driver, current
            driver.respond(action)
            current = driver.call("architect_run_step")
        raise AssertionError(f"Expected DISPATCH decide action, got {current.get('action')!r}")

    def _passport(self) -> dict[str, Any]:
        return json.loads((self.project / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))

    def _assert_ranked_set(self, passport: dict[str, Any], origin: str, rail: str) -> None:
        self.assertEqual(list(self.repo.violations_against(SCHEMA, passport)), [])
        skills = passport["skills"]
        self.assertEqual(passport["primary"], skills[0]["skill_id"])
        self.assertEqual([s["rank"] for s in skills], list(range(1, len(skills) + 1)))
        self.assertEqual(skills[0]["role"], "primary")
        self.assertTrue(all(s["role"] == "supporting" and s["rank"] > 1 for s in skills[1:]))
        self.assertEqual({s["origin"] for s in skills}, {origin})
        self.assertEqual(
            passport["decision"],
            {
                "choice": "pass",
                "verified": True,
                "origin": origin,
                "confidence": passport["decision"]["confidence"],
                "rail": rail,
            },
        )

    def test_reviewer_decided_passport_is_a_ranked_v3_set_with_reviewer_origin(self) -> None:
        driver, started = self._start_to_decide(verdict_worker(ranking=2))
        driver.run_worker(started["action"])
        driver.call("architect_run_step")
        passport = self._passport()
        self._assert_ranked_set(passport, "reviewer", "rail_b")
        self.assertGreater(len(passport["skills"]), 1, "the verdict ranking supplies secondary skills")

    def test_human_decided_passport_is_a_v3_set_with_human_origin(self) -> None:
        driver, started = self._start_to_decide(verdict_worker(abstain=True))
        driver.run_worker(started["action"])
        question = driver.call("architect_run_step")["action"]["question"]
        chosen = question["options"][0]["option_id"]
        answered = driver.call("architect_ask_user", request_id=question["request_id"], option_id=chosen)
        if (
            answered.get("state") == "STAGE0_AWAITING_CLARIFICATION"
            and ((answered.get("action") or {}).get("question") or {}).get("question_id") == "DP-01-CLARIFICATION"
        ):
            leaf_q = answered["action"]["question"]
            chosen = leaf_q["options"][0]["option_id"]
            driver.call("architect_ask_user", request_id=leaf_q["request_id"], option_id=chosen)
        passport = self._passport()
        self._assert_ranked_set(passport, "human", "human_gate")
        self.assertEqual(passport["primary"], chosen)


if __name__ == "__main__":
    unittest.main()
