"""P06-17: Stage 2 plan rejection loop and approval deferral behavioral tests (SPEC_02 S02.4, SPEC_03 S03.2, SPEC_06 S06.2)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.read_models.state_projections import rebuild_projections
from architect_framework.application.workspace_layout import layout_for
from tests.e2e.host_driver import HostDriver, ToolError, open_request
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS

NO_APPROVAL = {"contexts": "orders"}


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _make_project(parent: Path) -> Path:
    root = parent / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return root


def _drive_to_approval(project: Path) -> tuple[HostDriver, dict[str, Any]]:
    driver = HostDriver(project, workers=WORKERS, answers=NO_APPROVAL)
    response = driver.call("architect_run_start", goal="document this project", profile="standard")
    for _ in range(30):
        action = response.get("action") or {}
        question = action.get("question") or {}
        if action.get("action") == "ASK_USER" and question.get("question_id") == "approve_tree":
            return driver, question
        if driver.respond(action) is None:
            break
        response = driver.call("architect_run_step")
    raise AssertionError(f"never reached STAGE2_AWAITING_TREE_APPROVAL; last state {response.get('state')}")


_TEMPLATE_HOLDER: tempfile.TemporaryDirectory[str] | None = None
_TEMPLATE_PROJECT: Path | None = None
_TEMPLATE_KEY: KeyProvider | None = None


def tearDownModule() -> None:
    global _TEMPLATE_HOLDER, _TEMPLATE_PROJECT, _TEMPLATE_KEY
    if _TEMPLATE_HOLDER is not None:
        _TEMPLATE_HOLDER.cleanup()
        _TEMPLATE_HOLDER = None
    _TEMPLATE_PROJECT = None
    _TEMPLATE_KEY = None


class RejectLoopCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        global _TEMPLATE_HOLDER, _TEMPLATE_PROJECT, _TEMPLATE_KEY
        if _TEMPLATE_PROJECT is None:
            _TEMPLATE_HOLDER = tempfile.TemporaryDirectory(prefix="aaf-p0617-tpl-")
            KeyProvider.reset()
            project = _make_project(Path(_TEMPLATE_HOLDER.name))
            _drive_to_approval(project)
            _TEMPLATE_PROJECT = project
            _TEMPLATE_KEY = KeyProvider.active_run_key()

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="aaf-p0617-run-")
        self.addCleanup(holder.cleanup)
        KeyProvider._instance = _TEMPLATE_KEY
        assert _TEMPLATE_PROJECT is not None
        self.project = Path(shutil.copytree(_TEMPLATE_PROJECT, Path(holder.name) / "orders"))
        self.driver = HostDriver(self.project, workers=WORKERS, answers=NO_APPROVAL)
        self.layout = layout_for(self.project)

    def preview(self) -> dict[str, Any]:
        return _read_json(self.layout.path("tree_preview"))

    def pipeline_state(self) -> dict[str, Any]:
        return _read_json(self.layout.path("pipeline_state"))

    def events(self) -> list[dict[str, Any]]:
        return _read_jsonl(self.layout.path("events"))

    def clarifications(self) -> list[dict[str, Any]]:
        return _read_jsonl(self.layout.path("clarifications"))

    def open_approval(self) -> dict[str, Any]:
        return open_request(self.project, "approve_tree")


class RejectLoopTests(RejectLoopCase):
    def test_reject_emits_rejected_passes_reason_replans_and_opens_new_request_for_new_digest(self) -> None:
        r1 = self.open_approval()
        d1 = self.preview()["digest"]
        v1 = int(self.pipeline_state()["state_revision"])
        self.assertEqual((r1["type"], r1["subject_digest"], r1["status"]), ("APPROVAL", d1, "OPEN"))

        reason = "split billing context and add security notes"
        rejected = self.driver.call(
            "architect_ask_user",
            request_id=r1["request_id"],
            option_id="reject",
            text=reason,
        )
        self.assertEqual((rejected["status"], rejected["state"]), ("PLAN_REJECTED", "STAGE2_TREE_PROPOSED"))
        self.assertEqual(rejected["action"]["action"], "WAIT")
        self.assertEqual(rejected["action"]["details"]["rejection"], reason)
        self.assertFalse(self.preview().get("approved"))

        events_after_reject = self.events()
        last_ev = events_after_reject[-1]
        self.assertEqual(last_ev["fsm_event"], "REJECTED")
        self.assertEqual(last_ev["from"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(last_ev["to"], "STAGE2_TREE_PROPOSED")
        self.assertEqual(last_ev["actor"], "user")
        self.assertEqual(last_ev["plan_digest"], d1)
        self.assertEqual(last_ev["request_id"], r1["request_id"])
        self.assertEqual(last_ev["state_version"], v1 + 1)

        interactions = InteractionService(self.project)
        self.assertEqual(interactions.open_requests(), [])
        self.assertEqual(interactions.get(r1["request_id"])["status"], "ANSWERED")
        self.assertEqual(interactions.answer_of(r1["request_id"])["text"], reason)
        self.assertEqual(
            [(r["request_id"], r["rejected_digest"], r["reason"]) for r in interactions.plan_rejections()],
            [(r1["request_id"], d1, reason)],
        )

        stepped = self.driver.call("architect_run_step")
        self.assertEqual((stepped["status"], stepped["state"]), ("STEPPED", "STAGE2_AWAITING_TREE_APPROVAL"))
        self.assertEqual(stepped["action"]["action"], "ASK_USER")

        r2 = stepped["action"]["question"]
        d2 = self.preview()["digest"]
        self.assertNotEqual(d2, d1)
        self.assertNotEqual(r2["request_id"], r1["request_id"])
        self.assertEqual((r2["type"], r2["question_id"], r2["status"], r2["subject_digest"]), ("APPROVAL", "approve_tree", "OPEN", d2))

        preview2 = self.preview()
        self.assertFalse(preview2["approved"])
        self.assertTrue(
            any(
                isinstance(a, dict)
                and a.get("recorded_by") == "person"
                and a.get("value") == reason
                and a.get("request_id") == r1["request_id"]
                and a.get("rejected_digest") == d1
                for a in preview2.get("assumptions") or []
            ),
            f"rejection assumption missing from preview: {preview2.get('assumptions')}",
        )
        self.assertTrue(
            any(
                c.get("request_id") == r1["request_id"] and c.get("reason") == reason
                for c in (preview2.get("inputs") or {}).get("clarifications") or []
            ),
            f"rejection clarification missing from preview inputs: {preview2.get('inputs')}",
        )
        self.assertTrue(
            any(
                row.get("record") == "answer"
                and row.get("question_id") == "approve_tree"
                and row.get("answer") == reason
                and row.get("subject_sha256") == d1
                for row in self.clarifications()
            ),
            f"clarification answer missing from clarifications.jsonl: {self.clarifications()}",
        )
        self.assertFalse((self.project / "architecture").exists() and any((self.project / "architecture").rglob("*.md")))

        with self.assertRaises(ToolError) as stale_err:
            self.driver.call("architect_ask_user", request_id=r1["request_id"], option_id="approve")
        self.assertIn("ERR-INTERACTION-ALREADY-ANSWERED", str(stale_err.exception))

        approved = self.driver.call("architect_ask_user", request_id=r2["request_id"], option_id="approve")
        self.assertTrue(approved["approval_verified"])
        self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(self.preview()["digest"], d2)
        self.assertEqual(self.preview()["approval_request_id"], r2["request_id"])

    def test_repeated_rejections_chain_clarifications_and_distinct_digests(self) -> None:
        r1 = self.open_approval()
        d1 = self.preview()["digest"]

        self.driver.call("architect_ask_user", request_id=r1["request_id"], option_id="reject", text="first: clarify billing")
        step2 = self.driver.call("architect_run_step")
        self.assertEqual(step2["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        r2 = step2["action"]["question"]
        d2 = self.preview()["digest"]
        self.assertNotEqual(d2, d1)
        self.assertNotEqual(r2["request_id"], r1["request_id"])

        self.driver.call("architect_ask_user", request_id=r2["request_id"], option_id="reject", text="second: add ops runbook")
        step3 = self.driver.call("architect_run_step")
        self.assertEqual(step3["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        r3 = step3["action"]["question"]
        d3 = self.preview()["digest"]
        self.assertEqual(len({d1, d2, d3}), 3)
        self.assertEqual(len({r1["request_id"], r2["request_id"], r3["request_id"]}), 3)
        self.assertEqual(r3["subject_digest"], d3)

        rejected_events = [e for e in self.events() if e.get("fsm_event") == "REJECTED"]
        self.assertEqual([(e.get("plan_digest"), e.get("request_id")) for e in rejected_events], [
            (d1, r1["request_id"]),
            (d2, r2["request_id"]),
        ])
        clar_reasons = [c.get("reason") for c in (self.preview().get("inputs") or {}).get("clarifications") or []]
        self.assertEqual(clar_reasons, ["first: clarify billing", "second: add ops runbook"])
        self.assertEqual([r["request_id"] for r in InteractionService(self.project).open_requests()], [r3["request_id"]])

        approved = self.driver.call("architect_ask_user", request_id=r3["request_id"], option_id="approve")
        self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")
        self.assertTrue(approved["approval_verified"])

    def test_reject_without_optional_reason_still_replans_with_new_request(self) -> None:
        r1 = self.open_approval()
        d1 = self.preview()["digest"]

        rejected = self.driver.call("architect_ask_user", request_id=r1["request_id"], option_id="reject", text="   ")
        self.assertEqual((rejected["status"], rejected["state"]), ("PLAN_REJECTED", "STAGE2_TREE_PROPOSED"))
        self.assertNotIn("text", rejected["answer"])

        stepped = self.driver.call("architect_run_step")
        self.assertEqual(stepped["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        r2 = stepped["action"]["question"]
        d2 = self.preview()["digest"]
        self.assertNotEqual(d2, d1)
        self.assertNotEqual(r2["request_id"], r1["request_id"])
        self.assertEqual(r2["subject_digest"], d2)

        approved = self.driver.call("architect_ask_user", request_id=r2["request_id"], option_id="approve")
        self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")
        self.assertTrue(approved["approval_verified"])

    def test_defer_leaves_state_and_open_request_unchanged_for_later_approve_or_reject(self) -> None:
        r1 = self.open_approval()
        d1 = self.preview()["digest"]
        v1 = int(self.pipeline_state()["state_revision"])
        events_before = self.events()

        deferred = self.driver.call("architect_ask_user", request_id=r1["request_id"], option_id="defer")
        self.assertEqual((deferred["status"], deferred["state"]), ("DEFERRED", "STAGE2_AWAITING_TREE_APPROVAL"))
        self.assertEqual(deferred["action"]["action"], "ASK_USER")
        self.assertEqual(deferred["action"]["question"]["request_id"], r1["request_id"])
        self.assertEqual(int(self.pipeline_state()["state_revision"]), v1)
        self.assertEqual(self.events(), events_before)
        self.assertEqual([r["request_id"] for r in InteractionService(self.project).open_requests()], [r1["request_id"]])
        self.assertIsNone(InteractionService(self.project).answer_of(r1["request_id"]))

        step_after_defer = self.driver.call("architect_run_step")
        self.assertEqual(step_after_defer["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(step_after_defer["action"]["action"], "ASK_USER")
        self.assertEqual(step_after_defer["action"]["question"]["request_id"], r1["request_id"])

        rejected = self.driver.call(
            "architect_ask_user",
            request_id=r1["request_id"],
            option_id="reject",
            text="defer then reject with reason",
        )
        self.assertEqual((rejected["status"], rejected["state"]), ("PLAN_REJECTED", "STAGE2_TREE_PROPOSED"))
        step2 = self.driver.call("architect_run_step")
        r2 = step2["action"]["question"]
        self.assertNotEqual(r2["request_id"], r1["request_id"])
        self.assertNotEqual(self.preview()["digest"], d1)

        deferred2 = self.driver.call("architect_ask_user", request_id=r2["request_id"], option_id="defer")
        self.assertEqual((deferred2["status"], deferred2["state"]), ("DEFERRED", "STAGE2_AWAITING_TREE_APPROVAL"))
        approved = self.driver.call("architect_ask_user", request_id=r2["request_id"], option_id="approve")
        self.assertTrue(approved["approval_verified"])
        self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(self.preview()["approval_request_id"], r2["request_id"])

    def test_empty_missing_and_disallowed_text_cases_are_refused(self) -> None:
        r1 = self.open_approval()
        v1 = int(self.pipeline_state()["state_revision"])
        cases = (
            ({}, "ERR-INTERACTION-OPTION-UNKNOWN"),
            ({"text": ""}, "ERR-INTERACTION-OPTION-UNKNOWN"),
            ({"text": "   "}, "ERR-INTERACTION-OPTION-UNKNOWN"),
            ({"text": "yes"}, "ERR-INTERACTION-TEXT-NOT-ALLOWED"),
            ({"text": "approve"}, "ERR-INTERACTION-TEXT-NOT-ALLOWED"),
            ({"option_id": "approve", "text": "looks fine"}, "ERR-INTERACTION-TEXT-NOT-ALLOWED"),
            ({"option_id": "defer", "text": "deciding later"}, "ERR-INTERACTION-TEXT-NOT-ALLOWED"),
        )
        for kwargs, code in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ToolError) as caught:
                    self.driver.call("architect_ask_user", request_id=r1["request_id"], **kwargs)
                self.assertIn(code, str(caught.exception))
        self.assertEqual(self.pipeline_state()["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(int(self.pipeline_state()["state_revision"]), v1)
        self.assertEqual([r["request_id"] for r in InteractionService(self.project).open_requests()], [r1["request_id"]])
        self.assertFalse(self.preview().get("approved"))
        self.assertEqual(InteractionService(self.project).plan_rejections(), [])


class Stage2RejectDecisionUnitTests(RejectLoopCase):
    def test_rebuilt_stage_execution_still_replans_after_rejected_event(self) -> None:
        r1 = self.open_approval()
        d1 = self.preview()["digest"]
        self.driver.call(
            "architect_ask_user",
            request_id=r1["request_id"],
            option_id="reject",
            text="rebuild projections must not freeze stale plan",
        )
        rebuild_projections(self.project)
        self.assertTrue(self.layout.path("stage_execution").is_file())

        stepped = self.driver.call("architect_run_step")
        self.assertEqual((stepped["status"], stepped["state"]), ("STEPPED", "STAGE2_AWAITING_TREE_APPROVAL"))
        r2 = stepped["action"]["question"]
        self.assertNotEqual(r2["request_id"], r1["request_id"])
        self.assertNotEqual(self.preview()["digest"], d1)

    def test_identical_replay_of_reject_answer_is_idempotent_without_second_event(self) -> None:
        r1 = self.open_approval()
        first = self.driver.call(
            "architect_ask_user",
            request_id=r1["request_id"],
            option_id="reject",
            text="split orders",
            idempotency_key="rej-1",
        )
        events_before = self.events()
        replay = self.driver.call(
            "architect_ask_user",
            request_id=r1["request_id"],
            option_id="reject",
            text="split orders",
            idempotency_key="rej-1",
        )
        self.assertFalse(first["replayed"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["state"], "STAGE2_TREE_PROPOSED")
        self.assertEqual(self.events(), events_before)
        self.assertEqual(len(InteractionService(self.project).plan_rejections()), 1)


if __name__ == "__main__":
    unittest.main()
