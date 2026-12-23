"""GJ-3: a blocked run names its cause, the artifact and the next command, and continues after the fix (task M1-10, tier T2).

The block is real: a project whose only source says nothing a specification can be built from stops at Stage 1.
The person fixes the source; the run continues from the command line and from the MCP tools, and Stage 1 is
never passed without the independent audit.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import PROJECT_NAMES, materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS
from tests.test_error_words import s185_violations
from tests.test_run_recovery import cli_json

WEAK = "Notes for later: lunch is at noon.\n"
BLOCK_CODE = "ERR-STAGE-EVIDENCE-BLOCKED"


def new_driver(project: Path, contexts: str = "orders") -> HostDriver:
    # M2-04: the person confirms the bounded contexts; the project being documented is the ORDERS one.
    return HostDriver(project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": contexts, "UNK-STAGE0-STRUCTURE": "single notes document"})


class BlockedRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "notes"
        (self.project / "docs").mkdir(parents=True)
        self.source = self.project / "docs" / "notes.md"
        self.source.write_text(WEAK, encoding="utf-8")

    def block(self) -> tuple[HostDriver, dict[str, Any]]:
        driver = new_driver(self.project)
        steps = driver.drive(goal="document this project", max_steps=14, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "BLOCKED_NEEDS_HUMAN")
        return driver, driver.transcript[-1]["response"]

    def fix(self) -> None:
        self.source.write_text(ORDERS, encoding="utf-8")

    def finish(self, driver: HostDriver, response: dict[str, Any]) -> list[str]:
        """Follow the envelopes to Stage 4 and finalize; return the states visited."""
        visited: list[str] = []
        for _ in range(14):
            visited.append(response["state"])
            action = response["action"]
            if action["action"] == "FINALIZE":
                self.assertEqual(driver.call("architect_run_finalize")["state"], "FINALIZED_DONE")
                return visited
            driver.respond(action)
            response = driver.call("architect_run_step")
        self.fail(f"the run did not finish: {visited}")

    def _assert_s071_recovery(
        self, payload: dict[str, Any], project: Path, expected_code: str = BLOCK_CODE
    ) -> dict[str, Any]:
        action = payload["action"]
        self.assertEqual(action["action"], "BLOCKED")
        recovery = payload["recovery"]
        details_recovery = action["details"]["recovery"]
        self.assertEqual(details_recovery, recovery)
        self.assertEqual(set(recovery), {"cause", "artifact", "next_command", "next_action"})
        self.assertEqual((payload["code"], recovery["cause"]["code"]), (expected_code, expected_code))
        self.assertTrue(isinstance(recovery["cause"]["reason"], str) and recovery["cause"]["reason"])
        self.assertTrue(isinstance(recovery["cause"]["category"], str) and recovery["cause"]["category"])
        self.assertTrue((project / recovery["artifact"]).is_file(), recovery["artifact"])
        self.assertEqual(set(recovery["next_command"]), {"cli", "mcp"})
        self.assertTrue(recovery["next_command"]["cli"].startswith("architect-cli "))
        self.assertEqual(set(recovery["next_command"]["mcp"]), {"tool", "arguments"})
        self.assertTrue(isinstance(recovery["next_action"], str) and recovery["next_action"])
        self.assertIsInstance(payload.get("user_view"), dict)
        view = payload["user_view"]
        self.assertTrue(view.get("headline"))
        self.assertTrue(view.get("progress"))
        self.assertTrue(view.get("next"))
        self.assertTrue(view["next"].endswith(f" (code: {expected_code})"), view["next"])
        self.assertNotIn(".aaf", json.dumps(view))
        self.assertEqual(s185_violations(view["headline"]), [])
        self.assertEqual(s185_violations(view["progress"]), [])
        self.assertEqual(s185_violations(view["next"], allow_trailing_code=expected_code), [])
        return recovery

    def test_the_block_names_the_cause_the_artifact_and_the_exact_next_command(self) -> None:
        _, blocked = self.block()
        recovery = self._assert_s071_recovery(blocked, self.project)
        self.assertIn("coverage", recovery["cause"]["reason"])
        self.assertTrue(recovery["artifact"].startswith(".aaf/"))
        self.assertEqual(recovery["next_command"]["cli"], "architect-cli step --rerun")
        self.assertEqual(recovery["next_command"]["mcp"], {"tool": "architect_run_step", "arguments": {"rerun": True}})
        view = blocked["user_view"]
        self.assertEqual(view["files"], ["docs/notes.md"])
        self.assertIn("docs/notes.md", view["next"])
        self.assertEqual(view["command"], "/architect-design")
        self.assertIn("not touched", view["progress"].lower())

    def test_a_blocked_run_does_nothing_until_the_person_says_the_cause_is_fixed(self) -> None:
        driver, _ = self.block()
        self.fix()
        plain = driver.call("architect_run_step")
        self.assertEqual((plain["status"], plain["state"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN"))
        self._assert_s071_recovery(plain, self.project)
        self.assertFalse((self.project / ".aaf" / "harvest-audit-report.json").exists())

    def test_rerun_without_fixing_the_cause_blocks_again_with_the_same_cause(self) -> None:
        driver, _ = self.block()
        again = driver.call("architect_run_step", rerun=True)
        self.assertEqual((again["status"], again["code"]), ("BLOCKED", BLOCK_CODE))
        self._assert_s071_recovery(again, self.project)

    def test_after_the_fix_the_run_continues_through_the_mcp_tools_to_finalized(self) -> None:
        driver, _ = self.block()
        self.fix()
        resumed = driver.call("architect_run_step", rerun=True)
        self.assertEqual(resumed["state"], "STAGE1_HARVESTING")
        self.assertEqual(resumed["action"]["job_id"], "audit:harvest")
        self.assertIsInstance(resumed.get("user_view"), dict)
        visited = self.finish(driver, resumed)
        self.assertIn("STAGE3_WAVE_AUTHORING", visited)

    def test_after_the_fix_the_command_line_continues_and_a_host_finishes_the_run(self) -> None:
        self.block()
        self.fix()
        code, resumed = cli_json("--workspace", str(self.project), "step", "--rerun")
        self.assertEqual((code, resumed["state"], resumed["action"]["action"]), (0, "STAGE1_HARVESTING", "WAIT"))
        self.assertEqual(resumed["action"]["job_id"], "audit:harvest")
        self.assertIsInstance(resumed.get("user_view"), dict)
        host = new_driver(self.project)
        self.finish(host, host.call("architect_run_step"))

    def test_stage1_is_not_passed_without_the_independent_audit_after_a_resume(self) -> None:
        self.block()
        self.fix()
        cli_json("--workspace", str(self.project), "step", "--rerun")
        host = new_driver(self.project)
        stepped = host.call("architect_run_step")
        self.assertEqual((stepped["state"], stepped["action"]["job_id"]), ("STAGE1_HARVESTING", "audit:harvest"))
        self.finish(host, stepped)
        report = json.loads((self.project / ".aaf" / "harvest-audit-report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["independent"])
        self.assertIn(
            "audit:harvest",
            [t["arguments"].get("job_id") for t in host.transcript if t["tool"] == "architect_job_complete"],
        )


class SampleBlockTests(unittest.TestCase):
    def test_every_sample_that_blocks_says_how_to_recover(self) -> None:
        for name in PROJECT_NAMES:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                project = materialize(name, Path(tmp))
                driver = new_driver(project, scripted_contexts(next(p for p in load_corpus() if p.id == name)))
                driver.drive(goal="document this project", max_steps=14, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
                last = driver.transcript[-1]["response"]
                if last.get("status") != "BLOCKED":
                    continue
                self.assertEqual(last["action"]["action"], "BLOCKED")
                recovery = last["recovery"]
                self.assertEqual(last["action"]["details"]["recovery"], recovery)
                self.assertEqual(set(recovery), {"cause", "artifact", "next_command", "next_action"})
                self.assertEqual(recovery["cause"]["code"], BLOCK_CODE)
                self.assertTrue(recovery["cause"]["reason"] and recovery["cause"]["category"])
                self.assertTrue((project / recovery["artifact"]).is_file())
                self.assertTrue(recovery["next_command"]["cli"].startswith("architect-cli "))
                self.assertEqual(set(recovery["next_command"]["mcp"]), {"tool", "arguments"})
                self.assertTrue(recovery["next_action"])
                self.assertIsInstance(last.get("user_view"), dict)


if __name__ == "__main__":
    unittest.main()
