"""Stage 2 materialization (task M3-06): atomic, idempotent, and it never touches what the plan does not own."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application.stages import stage2_materialize
from architect_framework.domain.errors import SecurityError
from tests.test_stage2_approval import ApprovalCase


def snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class TestStage2Materialize(ApprovalCase):
    def approve(self) -> None:
        self.planner.handle_approval_action("approve", approval_answer=self.answer())

    def paths(self) -> list[str]:
        return [n["path"] for n in self.stored()["nodes"]]

    def test_rerun_with_the_same_digest_changes_nothing(self) -> None:
        first = self.planner.approve_and_materialize(approval_answer=self.answer())
        self.assertEqual(sorted(first["materialized_nodes"]), sorted(self.paths()))
        before = snapshot(self.ws / "architecture")
        second = self.planner.approve_and_materialize(approval_answer=self.answer())
        self.assertEqual(second["materialized_nodes"], [])
        self.assertEqual(snapshot(self.ws / "architecture"), before)
        self.assertEqual(len(before), len(self.paths()))

    def test_user_files_are_preserved_and_reported(self) -> None:
        target = self.ws / self.paths()[0]
        target.parent.mkdir(parents=True)
        target.write_text("MY OWN WORDS", encoding="utf-8")
        unplanned = self.ws / "architecture" / "notes-by-me.md"
        unplanned.write_text("mine", encoding="utf-8")
        result = self.planner.approve_and_materialize(approval_answer=self.answer())
        self.assertEqual(target.read_text(encoding="utf-8"), "MY OWN WORDS")
        self.assertEqual(unplanned.read_text(encoding="utf-8"), "mine")
        self.assertIn(self.paths()[0], result["preserved_existing"])
        self.assertNotIn(self.paths()[0], result["materialized_nodes"])

    def test_a_crash_midway_leaves_no_half_tree_and_a_retry_completes(self) -> None:
        self.approve()
        real = stage2_materialize.os.replace
        calls = {"n": 0}

        def failing(src, dst):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] == 3:
                raise OSError("disk full (injected)")
            return real(src, dst)

        with mock.patch.object(stage2_materialize.os, "replace", failing):
            with self.assertRaises(OSError):
                self.planner.materialize_approved()
        self.assertEqual([p for p in (self.ws / "architecture").rglob("*") if p.is_file()], [])
        self.assertEqual(list((self.ws / ".aaf").glob("staging*")), [])
        done = self.planner.materialize_approved()
        self.assertEqual(sorted(done["materialized_nodes"]), sorted(self.paths()))

    def test_unapproved_plan_is_not_materialized(self) -> None:
        with self.assertRaises(SecurityError) as ctx:
            self.planner.materialize_approved()
        self.assertEqual(ctx.exception.code, "ERR-TREE-NOT-APPROVED")
        self.assertFalse((self.ws / "architecture").exists())

    def test_paths_outside_the_workspace_are_refused(self) -> None:
        for bad in ("../escape.md", "/abs/escape.md", "architecture/../../escape.md"):
            with self.assertRaises(SecurityError):
                stage2_materialize.materialize_nodes(
                    self.ws, [{"path": bad, "page_class": "overview"}], self.ws / ".aaf"
                )
        self.assertFalse((self.ws.parent / "escape.md").exists())

    def test_receipt_records_digest_and_owned_files(self) -> None:
        self.planner.approve_and_materialize(approval_answer=self.answer())
        receipt = json.loads((self.ws / ".aaf" / "materialization.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["plan_digest"], self.stored()["digest"])
        self.assertEqual(sorted(receipt["owned"]), sorted(self.paths()))
        self.assertEqual(self.stored()["approval_answer"]["option_ids"], ["approve"])


if __name__ == "__main__":
    unittest.main()
