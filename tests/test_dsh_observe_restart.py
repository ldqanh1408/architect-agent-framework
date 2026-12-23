"""P03-13: DSH observation lines and a restart in the middle of a run (SPEC_23 S23.3 #5-#6, SPEC_22 S22.5-S22.6).

`hook observe --harness dsh` appends session and agent events to the run journal with the run id, harness, session id, agent id and decision id, and decides
nothing. A DSH restart (a new server process, a new host driver) resumes from Architect's own state; no DSH session file is read or written.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.e2e.neg_support import NegativeJourney, run_state_digest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"


def journal(project: Path) -> list[dict]:
    files = sorted(project.rglob("harness-events.jsonl"))
    return [json.loads(line) for f in files for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]


def observe(project: Path, payload: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "AAF_WORKSPACE"}
    done = subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", "hook", "observe", "--harness", "dsh"],
        input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=project, env=env,
    )
    return json.loads(done.stdout)  # type: ignore[no-any-return]


class ObserveAndRestartTests(NegativeJourney):
    def test_observed_events_land_in_the_journal_with_ids_and_decide_nothing(self) -> None:
        driver, _ = self.at_approval()
        before = run_state_digest(self.project)
        for event, agent in (("session/created", None), ("agent/created", {"id": "agent-1", "origin": "subagent", "delegationDepth": 1}), ("agent/disposed", {"id": "agent-1", "origin": "subagent", "delegationDepth": 1}), ("session/disposed", None)):
            out = observe(self.project, {"event": event, "sessionId": "dsh-s1", "cwd": str(self.project), "agent": agent or {"id": None, "origin": None, "delegationDepth": None}})
            self.assertIn(out["decision"], ("none", "allow"), event)
            self.assertFalse(out["policy_id"])
        lines = [line for line in journal(self.project) if line.get("harness") == "dsh" and line.get("native_event") in ("session/created", "agent/created", "agent/disposed", "session/disposed")]
        self.assertEqual([line["native_event"] for line in lines], ["session/created", "agent/created", "agent/disposed", "session/disposed"])
        for line in lines:
            self.assertEqual(line["session_id"], "dsh-s1")
            self.assertTrue(line["run_id"], line)
            self.assertTrue(line["decision_id"], line)
        self.assertEqual([line["agent_id"] for line in lines], [None, "agent-1", "agent-1", None])
        self.assertTrue(lines[1]["is_subagent"])
        self.assertEqual(run_state_digest(self.project), before, "observation changed the run")

    def test_a_restart_in_the_middle_of_a_run_resumes_from_architects_own_state(self) -> None:
        first, request = self.at_approval()
        del first  # the host process is gone; nothing of it survives but the files Architect wrote
        before = run_state_digest(self.project)
        second = self.new_driver()
        resumed = second.call("architect_run_start", goal="document this project")
        self.assertIn(resumed["status"], ("RESUMED", "STARTED"))
        self.assertEqual(run_state_digest(self.project), before, "resuming rewrote the state")
        action = second.call("architect_run_step")["action"]
        self.assertEqual(action["question"]["request_id"], request["request_id"], "the open request was lost on restart")
        answered = second.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertEqual(answered["status"], "ANSWER_RECORDED")
        self.assertFalse(list(self.project.rglob("*session*.jsonl")), "a DSH session file appeared")


if __name__ == "__main__":
    import unittest

    unittest.main()
