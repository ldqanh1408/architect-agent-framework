"""GJ-DSH-01: the GJ-1 journey on the DSH host shape (`one_call`, harness `dsh`), each phase in its own server process (task P03-03, tier T2).

The server is the shipped `architect-cli mcp` in a subprocess whose environment says it runs inside DSH. The scripted host takes every worker job
through one `workflow` call, rendered from the descriptor and handed to `dispatch_strategy.run_scripted`. The person approves the plan by choosing the
`approve` option; the finished run is verified from disk in a process that never saw it being built.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
STATE_ORDER = [
    "STAGE0_AWAITING_CLARIFICATION",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "STAGE3_WAVE_AUTHORING",
    "STAGE4_VERIFICATION_AND_JEV",
]


def dsh_environment(key_store: Path) -> dict[str, str]:
    """The environment of a process started by DSH: its session variable, none of Claude Code's."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k not in ("AAF_WORKSPACE", "DSH_SESSION_ID")}
    return {**env, "DSH_SESSION_ID": "gj-dsh-01", "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT), "AAF_KEY_STORE": str(key_store)}


class DshServerProcess:
    """`handle_message` over the stdio of a real `architect-cli mcp` process started the way DSH starts it."""

    def __init__(self, project: Path, key_store: Path) -> None:
        self.process = subprocess.Popen(  # noqa: S603 - a fixed command of this repository
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(project), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=dsh_environment(key_store),
        )

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise DriverError("the server process died")
        return json.loads(line)  # type: ignore[no-any-return]

    def stop(self) -> None:
        self.process.kill()
        self.process.wait(timeout=30)


class GjDshOneCallTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = materialize("rest_backend", Path(self._tmp.name))
        self.keys = Path(self._tmp.name) / "key-store"
        self.servers: list[DshServerProcess] = []
        self.addCleanup(lambda: [s.stop() for s in self.servers])

    def driver(self) -> HostDriver:
        server = DshServerProcess(self.project, self.keys)
        self.servers.append(server)
        return HostDriver(self.project, server=server, workers=WORKERS, answers={"approve_tree": "approve", "contexts": CONTEXTS}, host_shape="one_call")

    def test_the_run_goes_from_a_fresh_project_to_a_receipt_that_verifies_in_a_new_process(self) -> None:
        self.assertFalse((self.project / ".aaf").exists())
        states: list[str] = []
        transcript: list[dict[str, Any]] = []
        host_calls: list[tuple[str, dict[str, Any]]] = []

        # process 1: start, questions, harvest, plan; the run stops where the person has to approve
        first = self.driver()
        steps = first.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        states += [s.state for s in steps]
        for needed in (".aaf/pipeline-state.json", ".aaf/project-passport.json", ".aaf/source-inventory.json", ".aaf/tree-preview.json"):
            self.assertTrue((self.project / needed).is_file(), f"{needed} is missing at the approval step")
        self.assertFalse((self.project / "architecture").exists(), "nothing is written to the documents before the plan is approved")
        transcript += first.transcript
        host_calls += first.host_calls
        first.server.stop()

        # process 2: a new process sees the open approval request, the person chooses `approve`, the waves are written
        second = self.driver()
        asked = second.call("architect_run_step")["action"]
        self.assertEqual(asked["action"], "ASK_USER")
        request = asked["question"]
        self.assertEqual({o["option_id"] for o in request["options"]}, {"approve", "reject", "defer"})
        self.assertLessEqual(len(request["options"]), 4)
        approved = second.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertTrue(approved["approval_verified"])
        states.append(approved["state"])
        for _ in range(12):
            response = second.call("architect_run_step")
            states.append(response["state"])
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            second.respond(response["action"])
        else:
            self.fail(f"the run did not reach verification: {states[-4:]}")
        transcript += second.transcript
        host_calls += second.host_calls
        second.server.stop()

        # process 3: the reviewer job is done by the scripted critic and the run is finalized
        third = self.driver()
        finalized = finalize_after_critic(third)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        transcript += third.transcript
        host_calls += third.host_calls
        third.server.stop()

        visited = list(dict.fromkeys(states))
        self.assertEqual(visited, STATE_ORDER)

        # one `workflow` call per job, at most four jobs in it, each id the id of a job that was completed
        completed = [t["arguments"]["job_id"] for t in transcript if t["tool"] == "architect_job_complete" and not t["is_error"]]
        self.assertTrue(completed)
        self.assertEqual({tool for tool, _ in host_calls}, {"workflow"})
        carried = [batch["id"] for _, call in host_calls for batch in call["args"]["batches"]]
        self.assertEqual(carried, [job for job in completed if job in carried])
        self.assertEqual(sorted(set(carried)), sorted(set(c for c in completed if c in carried)))
        for _, call in host_calls:
            self.assertLessEqual(len(call["args"]["batches"]), 4)
            self.assertEqual(call["code"].count("parallel("), 1, "one script per call")
        pages = [p for p in (self.project / "architecture").rglob("*.md")]
        self.assertTrue(pages)

        # process 4: the finished run is verified from disk, with the run key store outside the project
        receipt = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FINALIZED_DONE")
        verify = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(self.project), "verify"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=dsh_environment(self.keys),
        )
        self.assertEqual(verify.returncode, 0, verify.stderr + verify.stdout[:600])
        self.assertIn("VERIFIED", verify.stdout)


if __name__ == "__main__":
    unittest.main()
