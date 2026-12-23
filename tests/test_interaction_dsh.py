"""P03-12: asking the person on DSH (SPEC_23 S23.4, SPEC_06 S06.4; P02-15 measured `interaction.mode: chat_turn`).

DSH's ask tool answers with option LABELS and a free-text `custom` field. Neither is an approval: the model passes the chosen option id to
`architect_ask_user`, and only an id from the request is taken. The same text the Claude SessionStart hook adds is what the DSH section carries.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

from architect_framework.interfaces.hook_protocol import MAX_CONTEXT_CHARS
from tests.e2e.host_driver import ToolError
from tests.e2e.neg_support import NegativeJourney, run_state_digest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"


class DshAskTests(NegativeJourney):
    def test_the_descriptor_asks_in_a_chat_turn_and_the_request_lists_option_ids(self) -> None:
        descriptor = yaml.safe_load((ROOT / "contracts" / "harnesses" / "dsh.yml").read_text(encoding="utf-8"))
        self.assertEqual(descriptor["interaction"]["mode"], "chat_turn")
        _, request = self.at_approval()
        self.assertEqual(request["type"], "APPROVAL")
        self.assertIn("approve", [o.get("option_id") or o.get("id") for o in request["options"]], request["options"])

    def test_a_label_or_custom_text_from_the_host_ask_tool_never_answers(self) -> None:
        driver, request = self.at_approval()
        before = run_state_digest(self.project)
        labels = [o.get("label", "") for o in request["options"]] + ["Approve", "Approve and start writing"]
        for label in labels:
            with self.assertRaises(ToolError, msg=label):
                driver.call("architect_ask_user", request_id=request["request_id"], option_id=label)
        with self.assertRaises(ToolError) as caught:
            driver.call("architect_ask_user", request_id=request["request_id"], text="approve")
        self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", caught.exception.message)
        self.assertEqual(run_state_digest(self.project), before)

    def test_the_chosen_option_id_passed_by_the_model_answers(self) -> None:
        driver, request = self.at_approval()
        answered = driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertEqual(answered["status"], "ANSWER_RECORDED")
        self.assertTrue(answered["approval_verified"])


def hook(harness: str, cwd: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "AAF_WORKSPACE"}
    done = subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", "hook", "session-start", "--harness", harness],
        input=json.dumps({"cwd": str(cwd), "session_id": "s"}), capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=cwd, env=env,
    )
    return json.loads(done.stdout)  # type: ignore[no-any-return]


class SectionTextTests(NegativeJourney):
    def test_the_dsh_section_text_is_the_claude_context_for_the_same_state_and_is_bounded(self) -> None:
        dsh = hook("dsh", self.project)
        self.assertTrue(dsh["context"])
        self.assertLessEqual(len(dsh["context"]), MAX_CONTEXT_CHARS)
        claude = hook("claude", self.project)
        claude_text = claude.get("context") or claude.get("hookSpecificOutput", {}).get("additionalContext")
        self.assertEqual(dsh["context"], claude_text)


if __name__ == "__main__":
    import unittest

    unittest.main()
