"""Stage 2 approval (tasks M3-05, P02-12): the plan is approved by the person's recorded `approve` answer for exactly its digest.

There is no signature of the person's own: the approval is a record in `.aaf/interaction/answers.jsonl`, copied into the preview and
signed by the run key with the rest of it. Materialization needs that record to be there, to say `approve` and to name the digest of
the plan on disk.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.plan_approval import approval_error
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, TreePreview
from architect_framework.domain.errors import SecurityError
from tests.interaction_support import record_approval


class ApprovalCase(unittest.TestCase):
    """A workspace with a previewed plan."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        self.planner = Stage2TreePlannerService(self.ws)
        self.preview: TreePreview = self.planner.plan_tree("run-a", {})

    @property
    def preview_file(self) -> Path:
        return self.ws / ".aaf" / "tree-preview.json"

    def stored(self) -> dict[str, Any]:
        return json.loads(self.preview_file.read_text(encoding="utf-8"))

    def answer(self, option: str = "approve", **options: Any) -> dict[str, Any]:
        return record_approval(self.ws, self.stored(), option, **options)

    def refused(self, answer: Any) -> SecurityError:
        with self.assertRaises(SecurityError) as ctx:
            self.planner.handle_approval_action("approve", approval_answer=answer)
        self.assertIn("Recovery:", ctx.exception.message)
        self.assertFalse(self.stored().get("approved"))
        return ctx.exception


class TestStage2Approval(ApprovalCase):
    def test_digest_covers_skipped_and_every_plan_input(self) -> None:
        from architect_framework.application.stages.stage2_tree import plan_digest

        base = self.stored()
        self.assertEqual(base["digest"], plan_digest(base))
        changes = (
            ("skipped", [{"source": "x", "reason": "r"}]),
            ("profile", "other"),
            ("decisions", [{"dp_id": "DP-05"}]),
            ("inputs", {"skills": ["z"], "contexts": []}),
            ("ledger_sha256", "other"),
        )
        for key, value in changes:
            self.assertNotEqual(plan_digest({**base, key: value}), base["digest"], key)

    def test_an_approval_without_a_recorded_answer_is_refused(self) -> None:
        self.assertEqual(self.refused(None).code, "ERR-TREE-NOT-APPROVED")

    def test_a_flag_is_not_an_answer(self) -> None:
        for fake in (True, {"approved": True}, {"request_id": "req-run-a-1", "option_ids": ["approve"]}, {}):
            self.assertEqual(self.refused(fake).code, "ERR-TREE-NOT-APPROVED", fake)

    def test_an_answer_that_is_not_approve_does_not_approve(self) -> None:
        for option in ("reject", "defer"):
            self.assertEqual(self.refused(self.answer(option)).code, "ERR-TREE-NOT-APPROVED")

    def test_an_answer_for_another_plan_digest_is_refused(self) -> None:
        other = {**self.stored(), "digest": "0" * 64}
        self.assertEqual(self.refused(record_approval(self.ws, other)).code, "ERR-TREE-NOT-APPROVED")

    def test_an_answer_to_another_kind_of_request_is_refused(self) -> None:
        service = InteractionService(self.ws)
        request = service.raise_request(
            run_id="run-a", workspace_id="ws", state_version=1, subject_digest=self.stored()["digest"], type="SELECTION",
            question_id="DP-01", prompt_intent="Pick.", subject_kind="decision",
            options=[{"option_id": "approve", "label": "approve"}],
        )
        answer = service.answer(request["request_id"], option_ids=["approve"], state_version=1)["answer"]
        self.assertEqual(self.refused(answer).code, "ERR-TREE-NOT-APPROVED")

    def test_a_valid_answer_approves_and_records_how_it_was_given(self) -> None:
        answer = self.answer(assurance="cli_relayed", harness="dsh")
        result = self.planner.handle_approval_action("approve", approval_answer=answer)
        self.assertEqual(result["status"], "APPROVED")
        data = self.stored()
        self.assertEqual((data["approved"], data["approval_method"]), (True, "interaction_answer"))
        self.assertEqual(data["approval_request_id"], answer["request_id"])
        self.assertEqual((data["approval_answer"]["assurance"], data["approval_answer"]["harness"]), ("cli_relayed", "dsh"))
        self.assertIsNone(approval_error(self.ws, data))
        self.assertNotIn("approval_attestation", data)

    def test_approving_twice_with_the_same_answer_changes_nothing(self) -> None:
        answer = self.answer()
        self.planner.handle_approval_action("approve", approval_answer=answer)
        before = self.preview_file.read_bytes()
        self.assertEqual(self.planner.handle_approval_action("approve", approval_answer=answer)["status"], "APPROVED")
        self.assertEqual(self.preview_file.read_bytes(), before)

    def test_materialization_needs_the_approval(self) -> None:
        with self.assertRaises(SecurityError) as ctx:
            self.planner.materialize_approved()
        self.assertEqual(ctx.exception.code, "ERR-TREE-NOT-APPROVED")
        self.assertFalse((self.ws / "architecture").exists() and any((self.ws / "architecture").rglob("*.md")))

    def test_plan_edited_after_approval_is_refused_at_materialization(self) -> None:
        self.planner.handle_approval_action("approve", approval_answer=self.answer())
        data = self.stored()
        data["nodes"].append({**data["nodes"][0], "path": "architecture/injected.md"})
        self.preview_file.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityError) as ctx:
            self.planner.materialize_approved()
        self.assertEqual(ctx.exception.code, "ERR-TREE-DIGEST-MISMATCH")
        self.assertIn("Recovery:", ctx.exception.message)
        self.assertFalse((self.ws / "architecture" / "injected.md").exists())

    def test_an_approval_copied_onto_a_changed_plan_is_refused_at_materialization(self) -> None:
        """The old approval is for the old digest: pasting it into a re-planned preview must not approve the new plan."""
        self.planner.handle_approval_action("approve", approval_answer=self.answer())
        approved = self.stored()
        replanned = self.planner.plan_tree("run-a", {}, profile="maximal")
        self.assertNotEqual(replanned.digest, approved["digest"])
        data = {**self.stored(), **{k: approved[k] for k in ("approved", "approval_method", "approval_request_id", "approval_answer")}}
        self.preview_file.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(SecurityError) as ctx:
            self.planner.materialize_approved()
        self.assertEqual(ctx.exception.code, "ERR-TREE-NOT-APPROVED")
        self.assertFalse((self.ws / "architecture").exists() and any((self.ws / "architecture").rglob("*.md")))

    def test_an_approval_whose_answer_was_edited_is_refused(self) -> None:
        self.planner.handle_approval_action("approve", approval_answer=self.answer())
        data = self.stored()
        data["approval_answer"]["harness"] = "someone-else"
        self.preview_file.write_text(json.dumps(data), encoding="utf-8")
        self.assertIsNotNone(approval_error(self.ws, data))
        with self.assertRaises(SecurityError):
            self.planner.materialize_approved()

    def test_an_approval_with_the_answer_removed_from_the_record_is_refused(self) -> None:
        self.planner.handle_approval_action("approve", approval_answer=self.answer())
        (self.ws / ".aaf" / "interaction" / "answers.jsonl").write_text("", encoding="utf-8")
        with self.assertRaises(SecurityError) as ctx:
            self.planner.materialize_approved()
        self.assertEqual(ctx.exception.code, "ERR-TREE-NOT-APPROVED")

    def test_the_approved_plan_materializes_and_the_receipt_names_the_digest(self) -> None:
        self.planner.handle_approval_action("approve", approval_answer=self.answer())
        result = self.planner.materialize_approved()
        self.assertEqual(result["status"], "MATERIALIZED")
        receipt = json.loads((self.ws / ".aaf" / "materialization.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["plan_digest"], self.stored()["digest"])


if __name__ == "__main__":
    unittest.main()
