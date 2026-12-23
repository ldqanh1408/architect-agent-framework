"""Clarification loop of Stage 0 (task M2-04): ordering, the K4 cap, persistence, replay, stale answers."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.document_language import write_document_language
from architect_framework.application.stages.stage0_clarification import (
    Question,
    Stage0Clarification,
    contexts_question,
    order_and_cap,
    skill_question,
)
from architect_framework.application.stages.stage0_contexts import ContextCandidate, ContextEvidence
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.contracts.repository import ContractRepository

SKILL = {
    "type": "DP-01-CLARIFICATION",
    "decision_point": "DP-01",
    "prompt": "p",
    "options": [{"key": "a"}, {"key": "b"}],
    "why_asked": ["r"],
}


class FakeRepo:
    def __init__(self, max_questions: int) -> None:
        self.max_questions = max_questions

    def load_file(self, name: str) -> dict[str, Any]:
        return {"clarification_policy": {"max_questions": self.max_questions}}


def candidate(name: str, needs: bool) -> ContextCandidate:
    return ContextCandidate(name, (ContextEvidence("f1", "module", f"src/{name}/__init__.py", 1),), needs)


def question(qid: str, ambiguity: int) -> Question:
    return Question(qid, "skill", "?", [{"key": "a"}], ["why"], ambiguity)


class OrderAndCapTests(unittest.TestCase):
    def test_largest_ambiguity_first_and_stable_on_ties(self) -> None:
        plan = order_and_cap([question("a", 2), question("b", 9), question("c", 2)], 5)
        self.assertEqual([q.id for q in plan.questions], ["b", "a", "c"])
        self.assertEqual(plan.deferred, [])

    def test_cap_defers_the_smallest_with_a_reason(self) -> None:
        plan = order_and_cap([question(f"q{i}", i) for i in range(1, 8)], 5)
        self.assertEqual([q.id for q in plan.questions], ["q7", "q6", "q5", "q4", "q3"])
        self.assertEqual([d["id"] for d in plan.deferred], ["q2", "q1"])
        self.assertIn("max_questions", plan.deferred[0]["reason"])

    def test_question_shape_is_one_for_every_kind(self) -> None:
        skill = skill_question(SKILL)
        ctx = contexts_question([candidate("billing", True), candidate("orders", True)])
        assert ctx is not None
        self.assertEqual(set(skill.to_dict()), set(ctx.to_dict()))
        self.assertEqual((skill.kind, skill.id, skill.ambiguity), ("skill", "DP-01-CLARIFICATION", 2))
        self.assertEqual((ctx.kind, ctx.id, ctx.ambiguity, ctx.options), ("contexts", "contexts", 2, None))
        self.assertTrue(any("src/billing/__init__.py:1" in line for line in ctx.why_asked))

    def test_contexts_asked_when_any_unconfirmed_or_none_found_only(self) -> None:
        self.assertIsNone(contexts_question([candidate("billing", False)]))
        self.assertIsNotNone(contexts_question([candidate("billing", False), candidate("x", True)]))
        none_found = contexts_question([])
        assert none_found is not None
        self.assertIn("no bounded context", " ".join(none_found.why_asked))


class LoopTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        write_document_language("en", self.root)
        self.loop = Stage0Clarification(self.root, FakeRepo(5))
        self.cands = [candidate("billing", True), candidate("orders", False)]
        self.log = layout_for(self.root).path("clarifications")

    def _rows(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_real_contract_declares_five(self) -> None:
        self.assertEqual(
            Stage0Clarification(self.root, ContractRepository(Path(__file__).resolve().parent.parent)).max_questions(),
            5,
        )

    def test_cap_comes_from_the_contract_with_no_code_edit(self) -> None:
        for cap in (1, 2):
            plan = Stage0Clarification(self.root, FakeRepo(cap)).pending(SKILL, candidates=self.cands)
            self.assertEqual(len(plan.questions), cap)
            self.assertEqual(len(plan.deferred), 2 - cap)

    def test_questions_and_answers_are_appended_with_subject_and_time(self) -> None:
        self.loop.pending(None, candidates=self.cands)
        subject = self.loop.contexts_subject(self.cands)
        self.loop.record_answer("contexts", "billing, orders", subject, value=["billing", "orders"])
        rows = self._rows()
        self.assertEqual([r["record"] for r in rows], ["question", "answer"])
        self.assertEqual((rows[1]["question_id"], rows[1]["subject_sha256"]), ("contexts", subject))
        self.assertEqual(rows[1]["answer"], "billing, orders")
        self.assertTrue(rows[1]["recorded_at"].endswith("+00:00"))

    def test_replay_on_unchanged_subject_asks_nothing(self) -> None:
        subject = self.loop.contexts_subject(self.cands)
        self.loop.record_answer("contexts", "billing", subject, value=["billing"])
        again = Stage0Clarification(self.root, FakeRepo(5)).pending(None, candidates=self.cands)
        self.assertEqual((again.questions, again.deferred), ([], []))
        self.assertEqual(self.loop.confirmed_contexts(), ["billing"])

    def test_changed_subject_marks_the_old_answer_stale_and_asks_again(self) -> None:
        subject = self.loop.contexts_subject(self.cands)
        self.loop.record_answer("contexts", "billing", subject, value=["billing"])
        changed = [candidate("billing", True), candidate("shipping", True)]
        plan = self.loop.pending(None, candidates=changed)
        self.assertEqual([q.id for q in plan.questions], ["contexts"])
        self.loop.pending(None, candidates=changed)
        kinds = [r["record"] for r in self._rows()]
        self.assertEqual(kinds.count("answer"), 1)  # the old answer is kept
        self.assertEqual(kinds.count("stale"), 1)  # and marked once
        self.assertEqual(self._rows()[kinds.index("stale")]["subject_sha256"], subject)
        self.assertIsNone(self.loop.confirmed_contexts())

    def test_unconfirmed_candidates_never_feed_stage_two(self) -> None:
        self.assertEqual(self.loop.usable_contexts(candidates=self.cands), ["orders"])
        self.loop.record_answer("contexts", "billing", self.loop.contexts_subject(self.cands), value=["billing"])
        self.assertEqual(self.loop.usable_contexts(candidates=self.cands), ["billing"])

    def test_parse_names(self) -> None:
        self.assertEqual(Stage0Clarification.parse_names("Billing, Order Intake ,billing"), ["billing", "order-intake"])
        self.assertEqual(Stage0Clarification.parse_names("none"), [])
        self.assertIsNone(Stage0Clarification.parse_names(" , "))


if __name__ == "__main__":
    unittest.main()
