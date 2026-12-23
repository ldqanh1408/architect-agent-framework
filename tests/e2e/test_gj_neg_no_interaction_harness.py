"""GJ-NEG-11: a host that cannot ask the person never approves by itself (task P03-04, SPEC_06 S06.4, S06.6).

Nobody answers the plan approval request. The run stays at the approval step however often it is stepped, the plan is not approved, no page is written,
and `observe` and `doctor` both show the same open request to the person.
"""

from __future__ import annotations

import json

from tests.e2e.neg_support import NegativeJourney


class NoInteractionTests(NegativeJourney):
    def test_stepping_never_approves_and_the_request_stays_open(self) -> None:
        driver, request = self.at_approval()
        for _ in range(4):
            again = driver.call("architect_run_step")
            self.assertEqual((again["state"], again["action"]["action"]), ("STAGE2_AWAITING_TREE_APPROVAL", "ASK_USER"))
            self.assertEqual(again["action"]["question"]["request_id"], request["request_id"])
        preview = json.loads((self.project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertFalse(preview.get("approved"), "the plan was approved without an answer")
        self.assertFalse((self.project / "architecture").exists())

    def test_observe_and_doctor_list_the_open_request(self) -> None:
        driver, request = self.at_approval()
        for tool in ("architect_runs_observe", "architect_doctor"):
            need = driver.call(tool)["user_view"]["needs_you"]
            self.assertIsNotNone(need, tool)
            self.assertEqual(need["request_id"], request["request_id"], tool)
            self.assertEqual({o["option_id"] for o in need["options"]}, {"approve", "reject", "defer"}, tool)


if __name__ == "__main__":
    import unittest

    unittest.main()
