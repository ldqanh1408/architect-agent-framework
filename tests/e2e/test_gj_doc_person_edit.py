"""GJ-DOC-01: person edits a page between Stage 3 and Stage 4; worker rewrite conflicts -> proposal + SELECTION across processes (P07-14, S09.2, S09.3, S11.3)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Mapping

from architect_framework.application.change.section_patch import PROPOSAL_RESOLUTION_OPTIONS
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.workspace_layout import layout_for
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, WorkerResult
from tests.e2e.test_gj1_fresh_project_to_finalized import SECTIONS, WORKERS, author_worker
from tests.e2e.test_stage1_audit_flow import ORDERS

ROOT = Path(__file__).resolve().parents[2]
TARGET_PAGE = "architecture/00-plan/concern-inventory.md"
TARGET_SECTION_HEADING = "## 4. Responsibilities"


def _clean_subprocess_env(key_store: Path, harness: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CLAUDE", "DSH_")) and k != "AAF_WORKSPACE"
    }
    env.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONPATH": str(ROOT),
            "AAF_KEY_STORE": str(key_store),
            "JEV_API_KEY": "",
            "AAF_DECISION_API_KEY": "",
            "SDD_JUDGE_API_KEY": "",
            "JEV_KEY": "",
        }
    )
    if harness == "dsh":
        env["DSH_SESSION_ID"] = "gj-doc-01"
    return env


class McpSubprocessServer:
    """Real ``architect-cli mcp`` server running in its own OS process."""

    def __init__(self, project: Path, key_store: Path, harness: str) -> None:
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "architect_framework.interfaces.cli.main",
                "--workspace",
                str(project),
                "mcp",
                "--harness",
                harness,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=_clean_subprocess_env(key_store, harness),
        )

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise DriverError("the server process died")
        parsed: dict[str, Any] = json.loads(line)
        return parsed

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=30)


def _line_of_section_body(page_text: str, heading: str) -> int:
    lines = page_text.splitlines()
    for idx, line in enumerate(lines, start=1):
        if line.strip() == heading:
            for offset in range(1, 5):
                cand = idx + offset
                if cand <= len(lines) and lines[cand - 1].strip():
                    return cand
            return idx
    raise AssertionError(f"Section heading {heading!r} not found")


def _replace_section_first_body_line(page_text: str, heading: str, replacement: str) -> str:
    lines = page_text.splitlines(keepends=True)
    for idx, line in enumerate(lines):
        if line.strip() == heading:
            for j in range(idx + 1, len(lines)):
                if lines[j].strip():
                    eol = "\r\n" if lines[j].endswith("\r\n") else "\n"
                    lines[j] = replacement + eol
                    return "".join(lines)
    raise AssertionError(f"Body line under {heading!r} not found")


def _section_edited_wave_worker(
    target_page: str, heading: str, worker_line: str
) -> Callable[[Mapping[str, Any], Path], WorkerResult]:
    def _run(action: Mapping[str, Any], project: Path) -> WorkerResult:
        result = author_worker(action, project)
        if target_page in result.pages:
            base_text = result.pages[target_page]
            result.pages[target_page] = _replace_section_first_body_line(base_text, heading, worker_line)
        return result

    return _run


class GjDocPersonEditTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-doc-01-")
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "orders"
        (self.project / "docs").mkdir(parents=True)
        (self.project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        self.keys = Path(self._tmp.name) / "key-store"
        self._servers: list[McpSubprocessServer] = []
        self.addCleanup(self._cleanup_servers)

    def _cleanup_servers(self) -> None:
        for srv in self._servers:
            srv.stop()

    def _driver(
        self,
        *,
        host_shape: str,
        workers: Mapping[str, Any] | None = None,
    ) -> HostDriver:
        harness = {"per_job": "claude", "one_call": "dsh"}[host_shape]
        server = McpSubprocessServer(self.project, self.keys, harness)
        self._servers.append(server)
        return HostDriver(
            self.project,
            server=server,
            workers=workers or WORKERS,
            answers={"approve_tree": "approve", "contexts": "orders"},
            host_shape=host_shape,
        )

    def _reach_stage4_in_process1(self, host_shape: str) -> tuple[str, str]:
        drv1 = self._driver(host_shape=host_shape)
        steps = drv1.drive(
            goal="document this project",
            profile="standard",
            max_steps=30,
            stop_states=("STAGE4_VERIFICATION_AND_JEV",),
        )
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        drv1.server.stop()
        page_file = self.project / TARGET_PAGE
        self.assertTrue(page_file.is_file(), f"missing target page {TARGET_PAGE}")
        head = RevisionStore(layout_for(self.project)).head(TARGET_PAGE)
        self.assertIsNotNone(head)
        assert head is not None
        original_text = page_file.read_text(encoding="utf-8")
        self.assertEqual(RevisionStore(layout_for(self.project)).content(head.revision_id), original_text)
        return head.revision_id, original_text

    def _assert_verified_offline(self, host_shape: str) -> None:
        harness = {"per_job": "claude", "one_call": "dsh"}[host_shape]
        verify = subprocess.run(
            [
                sys.executable,
                "-m",
                "architect_framework.interfaces.cli.main",
                "--workspace",
                str(self.project),
                "verify",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=_clean_subprocess_env(self.keys, harness),
        )
        self.assertEqual(verify.returncode, 0, verify.stderr + verify.stdout[:600])
        self.assertIn("VERIFIED", verify.stdout)

    def _drive_conflict_to_selection(
        self,
        host_shape: str,
    ) -> tuple[str, str, str, str, dict[str, Any], HostDriver]:
        base_rev_id, original_text = self._reach_stage4_in_process1(host_shape)
        finding_line = _line_of_section_body(original_text, TARGET_SECTION_HEADING)

        # Process 2: critic fails section -> reopens page to Stage 3 against base_rev_id.
        fail_critic = critic_worker(
            (
                (
                    "FAIL",
                    [
                        {
                            "severity": "major",
                            "error_code": "ERR-SPINE-INCOMPLETE",
                            "message": "Responsibilities section needs rework",
                            "target_page": TARGET_PAGE,
                            "line": finding_line,
                        }
                    ],
                ),
            )
        )
        drv2 = self._driver(host_shape=host_shape, workers={**WORKERS, "review": fail_critic})
        step_s4 = drv2.call("architect_run_step")
        critic_action = step_s4["action"]
        if critic_action.get("action") != "DISPATCH" or not critic_action.get("lease"):
            step_s4 = drv2.call("architect_run_step")
            critic_action = step_s4["action"]
        self.assertEqual(critic_action.get("action"), "DISPATCH", step_s4)
        critic_res = drv2.run_worker(critic_action)
        self.assertEqual(critic_res["status"], "ACCEPTED")
        drv2.server.stop()

        # Process 3: person edits while rework wave job is in-flight -> conflict -> proposal + SELECTION.
        worker_line = "Worker conflicting responsibility rewrite from Stage 3 rework."
        conflict_worker = _section_edited_wave_worker(TARGET_PAGE, TARGET_SECTION_HEADING, worker_line)
        drv3 = self._driver(host_shape=host_shape, workers={**WORKERS, "wave": conflict_worker})
        wave_step = drv3.call("architect_run_step")
        self.assertEqual(wave_step["state"], "STAGE3_WAVE_AUTHORING")
        person_line = "Person-edited responsibility clause between Stage 3 and Stage 4."
        person_text = _replace_section_first_body_line(original_text, TARGET_SECTION_HEADING, person_line)
        (self.project / TARGET_PAGE).write_text(person_text, encoding="utf-8", newline="")
        wave_res = drv3.run_worker(wave_step["action"])
        self.assertEqual(wave_res["status"], "ACCEPTED")
        self.assertEqual((self.project / TARGET_PAGE).read_text(encoding="utf-8"), person_text)

        rev_head = RevisionStore(layout_for(self.project)).head(TARGET_PAGE)
        self.assertIsNotNone(rev_head)
        assert rev_head is not None
        self.assertEqual((rev_head.actor, rev_head.reason), ("person", "external_edit"))
        self.assertEqual(rev_head.parent, base_rev_id)

        proposals = wave_res.get("proposals") or []
        self.assertEqual(len(proposals), 1, wave_res)
        proposal_id = str(proposals[0]["proposal_id"])
        prop_file = layout_for(self.project).path("proposals_dir") / f"{proposal_id}.json"
        self.assertTrue(prop_file.is_file())
        self.assertEqual(json.loads(prop_file.read_text(encoding="utf-8"))["state"], "open")

        open_reqs = InteractionService(self.project).open_requests()
        self.assertEqual(len(open_reqs), 1)
        req = open_reqs[0]
        self.assertEqual(req["type"], "SELECTION")
        self.assertEqual(req["question_id"], f"proposal_conflict:{proposal_id}")
        self.assertEqual(tuple(o["option_id"] for o in req["options"]), PROPOSAL_RESOLUTION_OPTIONS)
        drv3.server.stop()
        return person_line, person_text, worker_line, proposal_id, req, drv3

    def _run_conflict_and_resolution(self, host_shape: str, *, resolution: str) -> tuple[dict[str, Any], dict[str, Any], str]:
        person_line, person_text, worker_line, proposal_id, req, drv3 = self._drive_conflict_to_selection(host_shape)
        prop_file = layout_for(self.project).path("proposals_dir") / f"{proposal_id}.json"
        expected_tool = {"per_job": "Task", "one_call": "workflow"}[host_shape]
        self.assertIn(expected_tool, {name for name, _ in drv3.host_calls})

        # Process 4: resolve SELECTION over MCP, then complete Stage 4 & verify.
        pass_worker = _section_edited_wave_worker(TARGET_PAGE, TARGET_SECTION_HEADING, worker_line)
        drv4 = self._driver(
            host_shape=host_shape,
            workers={**WORKERS, "wave": pass_worker, "review": critic_worker((("PASS", ()),))},
        )
        answered = drv4.call("architect_ask_user", request_id=req["request_id"], option_id=resolution)
        self.assertEqual(answered["status"], "ANSWER_RECORDED")
        prop_after = json.loads(prop_file.read_text(encoding="utf-8"))
        disk_after = (self.project / TARGET_PAGE).read_text(encoding="utf-8")
        if resolution == "apply_proposal":
            self.assertEqual(prop_after["state"], "applied")
            self.assertIn(worker_line, disk_after)
            self.assertNotIn(person_line, disk_after)
        elif resolution == "keep_mine":
            self.assertEqual(prop_after["state"], "rejected")
            self.assertEqual(disk_after, person_text)
        else:
            self.assertEqual(prop_after["state"], "rejected")
            self.assertEqual(drv4.call("architect_runs_observe")["current_state"], "STAGE3_WAVE_AUTHORING")
            rework_step = drv4.call("architect_run_step")
            self.assertEqual(rework_step["action"]["action"], "DISPATCH")
            drv4.run_worker(rework_step["action"])
            self.assertIn(worker_line, (self.project / TARGET_PAGE).read_text(encoding="utf-8"))

        finalized = finalize_after_critic(drv4)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        drv4.server.stop()
        self._assert_verified_offline(host_shape)
        self.assertEqual(len(SECTIONS), 10)
        return finalized, prop_after, disk_after

    def test_gj_doc_01_person_edit_between_stage3_and_stage4_records_external_edit(self) -> None:
        """S09.2: person edit between Stage 3 and Stage 4 is recorded as actor=person, reason=external_edit on step."""
        base_rev_id, original_text = self._reach_stage4_in_process1("per_job")
        edited = _replace_section_first_body_line(
            original_text, TARGET_SECTION_HEADING, "Person-edited responsibility clause before step."
        )
        (self.project / TARGET_PAGE).write_text(edited, encoding="utf-8", newline="")

        drv2 = self._driver(host_shape="per_job")
        drv2.call("architect_run_step")
        new_head = RevisionStore(layout_for(self.project)).head(TARGET_PAGE)
        self.assertIsNotNone(new_head)
        assert new_head is not None
        self.assertEqual((new_head.actor, new_head.reason, new_head.parent), ("person", "external_edit", base_rev_id))
        drv2.server.stop()

    def test_gj_doc_01_deleted_planned_page_blocks_err_page_missing(self) -> None:
        """S09.2 #3: deleting a planned page blocks with ERR-PAGE-MISSING and never silently re-creates it."""
        self._reach_stage4_in_process1("one_call")
        target = self.project / TARGET_PAGE
        target.unlink()
        drv2 = self._driver(host_shape="one_call")
        blocked = drv2.call("architect_run_step")
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertEqual(blocked["code"], "ERR-PAGE-MISSING")
        self.assertFalse(target.exists())
        drv2.server.stop()

    def test_gj_doc_01_conflict_proposal_apply_proposal_per_job(self) -> None:
        """GJ-DOC-01 on per_job (claude) host shape: conflict -> proposal + SELECTION -> apply_proposal -> FINALIZED_DONE."""
        finalized, prop_after, disk_after = self._run_conflict_and_resolution("per_job", resolution="apply_proposal")
        self.assertEqual(prop_after["state"], "applied")
        self.assertEqual(finalized["state"], "FINALIZED_DONE")
        self.assertIn("Worker conflicting responsibility rewrite", disk_after)

    def test_gj_doc_01_conflict_proposal_keep_mine_one_call(self) -> None:
        """GJ-DOC-01 on one_call (dsh) host shape: conflict -> proposal + SELECTION -> keep_mine -> FINALIZED_DONE."""
        finalized, prop_after, disk_after = self._run_conflict_and_resolution("one_call", resolution="keep_mine")
        self.assertEqual(prop_after["state"], "rejected")
        self.assertEqual(finalized["state"], "FINALIZED_DONE")
        self.assertIn("Person-edited responsibility clause", disk_after)


if __name__ == "__main__":
    unittest.main()
