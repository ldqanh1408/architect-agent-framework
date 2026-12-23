"""GJ-UX-01: the person never opens the runtime's own folder (task P03-08, SPEC_18 S18.5, S18.6).

GJ-1 on rest_backend with `HostDriver(person_view_only=True)`: the scripted person sees only each result's `user_view`, answers by the label of an option
it was shown (or in words), and is never handed an envelope, a detail field or a runtime path. One forced block, a file containing a secret in the folder, is
fixed by the person from `user_view` alone: the file it names and the sentence after it.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.neg_support import CONTEXTS, NegativeJourney
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.test_user_view import FIELDS, forbidden, user_texts


def _strings_in(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings_in(v)]
    if isinstance(value, list):
        return [s for item in value for s in _strings_in(item)]
    return []


class PersonViewJourney(NegativeJourney):
    host_shape = "one_call"
    harness = "dsh"

    def setUp(self) -> None:
        super().setUp()
        # Attach structured OpenAPI + SQL matching rest_backend so Stage 1 passes when AAF_CODEGRAPH_BIN is unset.
        (self.project / "docs").mkdir(parents=True, exist_ok=True)
        (self.project / "docs" / "orders-contract.md").write_text(
            "# Orders Contract\n\n"
            "The orders service SHALL accept new orders and mark them paid.\n\n"
            "## Interface\n\n"
            "```yaml\n"
            "openapi: 3.0.0\n"
            "info: {title: Orders, version: 1.0.0}\n"
            "paths:\n"
            "  /orders:\n"
            "    get: {summary: List orders}\n"
            "    post: {summary: Create an order}\n"
            "  /orders/{order_id}/pay:\n"
            "    post: {summary: Pay an order}\n"
            "components:\n"
            "  schemas:\n"
            "    Order:\n"
            "      type: object\n"
            "      properties:\n"
            "        id: {type: integer}\n"
            "        customer: {type: string}\n"
            "        total: {type: number}\n"
            "        status: {type: string}\n"
            "```\n\n"
            "## Data\n\n"
            "```sql\n"
            "CREATE TABLE orders (id int, customer text, total float, status text);\n"
            "```\n",
            encoding="utf-8",
        )

    def person_driver(self) -> HostDriver:
        # the scripted person: approves a plan, picks English for document language, and names the bounded contexts
        return HostDriver(
            self.project,
            workers=WORKERS,
            host_shape=self.host_shape,
            harness=self.harness,
            person_view_only=True,
            person={"approval": "approve", "choice": "English", "question": CONTEXTS},
        )

    def assert_clean(self, driver: HostDriver) -> None:
        self.assertTrue(driver.person_saw)
        for view in driver.person_saw:
            expected_fields = FIELDS | {"plan"} if (view.get("needs_you") or {}).get("kind") == "approval" and "plan" in view else FIELDS
            self.assertEqual(set(view), expected_fields)
            for text in user_texts(view):
                self.assertEqual(forbidden(text), [], text)
            if "plan" in view:
                for text in _strings_in(view["plan"]):
                    self.assertEqual(forbidden(text), [], text)
        self.assertNotIn(".aaf", json.dumps(driver.person_saw))

    def test_a_run_reaches_a_verified_finish_and_the_person_only_read_user_view(self) -> None:
        driver = self.person_driver()
        steps = driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self.assert_clean(driver)
        asked = [v["needs_you"] for v in driver.person_saw if v["needs_you"]]
        self.assertTrue(asked and all(n["options"] or n["allow_text"] for n in asked))
        self.assertTrue(all(len(n["options"]) <= 4 for n in asked))
        self.assertIn("approval", {n["kind"] for n in asked})
        self.assertIn("choice", {n["kind"] for n in asked})
        expected_tool = "Task" if self.host_shape == "per_job" else "workflow"
        self.assertTrue(driver.host_calls and {tool for tool, _ in driver.host_calls} == {expected_tool})
        approval_views = [v for v in driver.person_saw if (v.get("needs_you") or {}).get("kind") == "approval"]
        self.assertTrue(approval_views and "plan" in approval_views[-1])
        if self.host_shape == "per_job":
            self.assertTrue(driver.ask_calls and {tool for tool, _ in driver.ask_calls} == {"AskUserQuestion"})
            need_labels = [o["label"] for o in approval_views[-1]["needs_you"]["options"]]
            ask_option_lists = [[o["label"] for o in q["options"]] for _, a in driver.ask_calls for q in a["questions"]]
            self.assertIn(need_labels, ask_option_lists)
        plan = approval_views[-1]["plan"]
        self.assertEqual(len(plan["pages"]), plan["totals"]["pages"])
        self.assertGreater(plan["totals"]["sections"], 0)
        answers = [t for t in driver.transcript if t["tool"] == "architect_ask_user"]
        self.assertTrue(answers and all("option_id" in t["arguments"] or "text" in t["arguments"] for t in answers))
        final_view = finalized["user_view"]
        self.assertIn("architecture/RUN-REPORT.md", final_view["files"])
        final_text = " ".join(user_texts(final_view))
        self.assertIn("architecture/RUN-REPORT.md", final_text)
        self.assertIn("VERIFIED", final_text)
        report_path = self.project / "architecture" / "RUN-REPORT.md"
        self.assertTrue(report_path.is_file())
        self.assertEqual(forbidden(report_path.read_text(encoding="utf-8")), [])

    def test_a_forced_block_is_fixed_from_the_view_alone(self) -> None:
        (self.project / "config.yml").write_text("pass" + 'word="super_secret_token_for_testing_1234567890"\n', encoding="utf-8")
        driver = self.person_driver()
        with self.assertRaises(ToolError):
            driver.call("architect_run_start", goal="document this project", profile="standard")
        view = driver.person_saw[-1]
        self.assertEqual(view["files"], ["config.yml"])
        self.assertIn("Move config.yml out of this folder or rename it, then say continue.", view["next"])
        self.assertEqual(forbidden(view["headline"] + view["next"]), [])
        (self.project / view["files"][0]).unlink()  # the person does what the sentence says, with the file it names
        steps = driver.drive_on(max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))  # "continue"
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        self.assert_clean(driver)
        self.assertFalse(Path(self.project / "config.yml").exists())


class PersonViewPerJobJourney(PersonViewJourney):
    """GJ-UX-01 parameterized for Claude Code `per_job` host shape (P11-02, SPEC_18 S18.6)."""

    host_shape = "per_job"
    harness = "claude"


if __name__ == "__main__":
    unittest.main()
