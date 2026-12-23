"""GJ-NEG-02: an approval of a plan that has changed is refused (task P03-04, SPEC_06 S06.4).

The request was raised over one plan digest. When the plan on disk has another digest, answering the old request is `ERR-INTERACTION-STALE`, nothing is
recorded, and the next step asks again over the new digest.
"""

from __future__ import annotations

import json

from tests.e2e.host_driver import ToolError
from tests.e2e.neg_support import NegativeJourney, run_state_digest


class StaleApprovalTests(NegativeJourney):
    def change_the_plan(self) -> str:
        preview = self.project / ".aaf" / "tree-preview.json"
        data = json.loads(preview.read_text(encoding="utf-8"))
        data["digest"] = "f" * 64
        preview.write_text(json.dumps(data), encoding="utf-8")
        return str(data["digest"])

    def test_the_old_request_is_stale_and_nothing_is_recorded(self) -> None:
        driver, request = self.at_approval()
        self.change_the_plan()
        before = run_state_digest(self.project)
        with self.assertRaises(ToolError) as caught:
            driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertIn("ERR-INTERACTION-STALE", caught.exception.message)
        self.assertEqual(run_state_digest(self.project), before)
        self.assertFalse((self.project / "architecture").exists())

    def test_the_run_asks_again_over_the_new_digest(self) -> None:
        driver, request = self.at_approval()
        new_digest = self.change_the_plan()
        again = driver.call("architect_run_step")
        self.assertEqual((again["state"], again["action"]["action"]), ("STAGE2_AWAITING_TREE_APPROVAL", "ASK_USER"))
        fresh = again["action"]["question"]
        self.assertNotEqual(fresh["request_id"], request["request_id"])
        self.assertEqual(fresh["subject_digest"], new_digest)
        self.assertEqual(fresh["type"], "APPROVAL")


if __name__ == "__main__":
    import unittest

    unittest.main()
