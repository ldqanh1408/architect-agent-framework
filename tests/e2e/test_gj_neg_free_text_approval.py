"""GJ-NEG-01: free text is never an approval (task P03-04, SPEC_06 S06.4).

The plan approval request takes the `approve` option and nothing else. "yes", "ok", "đồng ý" and "approve" typed as words are each refused with
`ERR-INTERACTION-TEXT-NOT-ALLOWED`, the run's state is untouched and the request stays open for a real answer.
"""

from __future__ import annotations

from tests.e2e.host_driver import ToolError
from tests.e2e.neg_support import NegativeJourney, run_state_digest


class FreeTextApprovalTests(NegativeJourney):
    def test_each_phrase_is_refused_and_nothing_moves(self) -> None:
        driver, request = self.at_approval()
        before = run_state_digest(self.project)
        for phrase in ("yes", "ok", "đồng ý", "approve"):
            with self.assertRaises(ToolError) as caught:
                driver.call("architect_ask_user", request_id=request["request_id"], text=phrase)
            self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", caught.exception.message, phrase)
            self.assertEqual(run_state_digest(self.project), before, f"{phrase!r} changed the run's state")
        self.assertFalse((self.project / "architecture").exists())

    def test_the_request_is_still_open_and_the_option_still_works(self) -> None:
        driver, request = self.at_approval()
        with self.assertRaises(ToolError):
            driver.call("architect_ask_user", request_id=request["request_id"], text="yes")
        answered = driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertEqual((answered["status"], answered["state"]), ("ANSWER_RECORDED", "STAGE3_WAVE_AUTHORING"))
        self.assertTrue(answered["approval_verified"])


if __name__ == "__main__":
    import unittest

    unittest.main()
