"""The decision ladder (D-17, task M1-04): deterministic rule, Rail A, Rail B reviewer, human gate."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy

CANDIDATES = [
    {"key": "alpha", "label": "Alpha", "score": 3, "matched_signals": ["skill:alpha"]},
    {"key": "beta", "label": "Beta", "score": 2, "matched_signals": ["role:beta"]},
]
SUBJECT = "sha-1"


def _verdict(choice: str = "alpha", **overrides: Any) -> dict[str, Any]:
    entry = {
        "question_id": "DP-X",
        "choice": choice,
        "confidence": 0.9,
        "probabilities": {choice: 0.9},
        "abstained": False,
        "low_confidence": False,
        "evidence_quotes": [{"doc_path": "README.md", "quote": "text"}],
    }
    entry.update(overrides)
    return {"dp_id": "DP-X", "contract_hash": "hash-1", "verdicts": {"DP-X": entry}}


class LadderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.errors: list[str] = []
        self.policy = DecisionPolicy(
            "DP-X", contract_hash="hash-1", min_confidence=0.6, author_agent="author", job_prefix="decide"
        )
        self.ladder = self._ladder(reviewer_rail=True)

    def _ladder(self, *, reviewer_rail: bool) -> DecisionLadder:
        return DecisionLadder(
            self.dir, self.policy, reviewer_rail=reviewer_rail, validate_verdict=lambda payload: list(self.errors)
        )

    def _record(self) -> dict[str, Any]:
        return json.loads((self.dir / "DP-X.json").read_text(encoding="utf-8"))

    # -- rungs 1 and 2 ----------------------------------------------------------------------
    def test_a_verified_deterministic_or_rail_a_decision_is_recorded_with_its_rail(self) -> None:
        for rail in ("deterministic", "rail_a"):
            outcome = self.ladder.resolve(f"s-{rail}", CANDIDATES, verified={"choice": "alpha", "rail": rail})
            self.assertEqual((outcome.status, outcome.choice, outcome.rail), ("DECIDED", "alpha", rail))
        self.assertEqual(self._record()["rail"], "rail_a")

    # -- rung 3 -----------------------------------------------------------------------------
    def test_an_unsettled_decision_asks_for_a_reviewer_job_and_asks_only_once(self) -> None:
        first = self.ladder.resolve(SUBJECT, CANDIDATES)
        again = self.ladder.resolve(SUBJECT, CANDIDATES)
        self.assertEqual((first.status, first.job_id), ("NEEDS_REVIEWER", "decide:DP-X"))
        self.assertEqual((again.status, again.job_id), ("NEEDS_REVIEWER", "decide:DP-X"))
        self.assertEqual(self._record()["status"], "REVIEW_REQUESTED")

    def test_a_valid_reviewer_verdict_decides_and_records_the_rail_and_job(self) -> None:
        self.ladder.resolve(SUBJECT, CANDIDATES)
        outcome = self.ladder.accept_verdict("decide:DP-X", "reviewer", _verdict("beta"))
        self.assertEqual((outcome.status, outcome.choice, outcome.rail), ("DECIDED", "beta", "rail_b"))
        record = self._record()
        self.assertEqual((record["job_id"], record["decision_source"]), ("decide:DP-X", "rail_b"))
        self.assertEqual(self.ladder.resolve(SUBJECT, CANDIDATES).choice, "beta")

    def test_every_invalid_reviewer_verdict_escalates_to_the_human_and_never_passes(self) -> None:
        cases = {
            "author reviewing itself": ("author", _verdict(), None),
            "abstention": ("reviewer", _verdict(abstained=True), None),
            "low confidence": ("reviewer", _verdict(confidence=0.4), None),
            "low_confidence flag": ("reviewer", _verdict(low_confidence=True), None),
            "choice outside the candidates": ("reviewer", _verdict("gamma"), None),
            "no evidence quote": ("reviewer", _verdict(evidence_quotes=[]), None),
            "wrong contract hash": ("reviewer", {**_verdict(), "contract_hash": "other"}, None),
            "wrong decision point": ("reviewer", {**_verdict(), "dp_id": "DP-Y"}, None),
            "no verdict for the point": ("reviewer", {**_verdict(), "verdicts": {}}, None),
            "schema errors": ("reviewer", _verdict(), ["missing model_id"]),
        }
        for name, (agent, payload, errors) in cases.items():
            with self.subTest(name):
                self.errors = errors or []
                self.setUp()
                self.errors = errors or []
                self.ladder.resolve(SUBJECT, CANDIDATES)
                outcome = self.ladder.accept_verdict("decide:DP-X", agent, payload)
                self.assertEqual(outcome.status, "NEEDS_HUMAN")
                self.assertTrue(outcome.reasons)
                self.assertNotEqual(self._record()["status"], "DECIDED")

    def test_a_verdict_for_a_job_nobody_asked_for_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.ladder.accept_verdict("decide:DP-X", "reviewer", _verdict())
        self.ladder.resolve(SUBJECT, CANDIDATES)
        with self.assertRaises(ValueError):
            self.ladder.accept_verdict("decide:other", "reviewer", _verdict())

    # -- rung 4 -----------------------------------------------------------------------------
    def test_without_a_reviewer_rail_or_candidates_the_human_gate_is_next(self) -> None:
        self.assertEqual(self._ladder(reviewer_rail=False).resolve(SUBJECT, CANDIDATES).status, "NEEDS_HUMAN")
        self.setUp()
        outcome = self.ladder.resolve(SUBJECT, [])
        self.assertEqual(outcome.status, "NEEDS_HUMAN")

    def test_the_human_question_lists_every_candidate_with_its_evidence(self) -> None:
        question = self._ladder(reviewer_rail=False).resolve(SUBJECT, CANDIDATES).question
        self.assertEqual([o["key"] for o in question["options"]], ["alpha", "beta"])
        self.assertEqual(question["options"][0]["matched_signals"], ["skill:alpha"])

    def test_a_human_answer_decides_with_source_person(self) -> None:
        ladder = self._ladder(reviewer_rail=False)
        ladder.resolve(SUBJECT, CANDIDATES)
        outcome = ladder.accept_human("beta")
        self.assertEqual((outcome.status, outcome.choice, outcome.rail), ("DECIDED", "beta", "human_gate"))
        self.assertEqual(self._record()["decision_source"], "person")

    def test_an_answer_that_is_not_a_candidate_leaves_the_question_open_and_names_the_valid_keys(self) -> None:
        ladder = self._ladder(reviewer_rail=False)
        ladder.resolve(SUBJECT, CANDIDATES)
        outcome = ladder.accept_human("nonsense")
        self.assertEqual(outcome.status, "NEEDS_HUMAN")
        self.assertIn("alpha", " ".join(outcome.reasons))
        self.assertNotEqual(self._record()["status"], "DECIDED")

    def test_the_human_can_also_settle_a_decision_the_reviewer_failed(self) -> None:
        self.ladder.resolve(SUBJECT, CANDIDATES)
        self.ladder.accept_verdict("decide:DP-X", "reviewer", _verdict(abstained=True))
        self.assertEqual(self.ladder.accept_human("alpha").status, "DECIDED")

    # -- staleness --------------------------------------------------------------------------
    def test_a_changed_subject_discards_the_old_record(self) -> None:
        self.ladder.resolve(SUBJECT, CANDIDATES)
        self.ladder.accept_verdict("decide:DP-X", "reviewer", _verdict("alpha"))
        fresh = self.ladder.resolve("sha-2", CANDIDATES)
        self.assertEqual(fresh.status, "NEEDS_REVIEWER")

    def test_a_corrupt_record_is_not_trusted(self) -> None:
        (self.dir / "DP-X.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.ladder.resolve(SUBJECT, CANDIDATES).status, "NEEDS_REVIEWER")


if __name__ == "__main__":
    unittest.main()
