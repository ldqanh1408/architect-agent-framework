"""P08-21: progress struct and single progress line across run tools, observe, CLI, and user_view (SPEC_14 S14.7, SPEC_18 S18.3, S18.5-1)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.interfaces.cli.main import main as cli_main

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker
from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS
from tests.e2e.test_stage1_audit_flow import ORDERS
from tests.test_error_words import s185_violations
from tests.test_user_view import forbidden

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
PROGRESS_KEYS = {
    "stage",
    "state",
    "pages_authored",
    "pages_total",
    "waves_done",
    "waves_total",
    "waiting_on",
}
FORBIDDEN_BANNER_KEYS = ("_aaf_capability_hud", "active_subsystem", "active_gates")


def _run_cli(workspace: Path, *args: str, via_subprocess: bool = False) -> tuple[int, dict[str, Any], str]:
    if not via_subprocess:
        out_buf, err_buf = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            code = cli_main(["--workspace", str(workspace), *args])
        return code, json.loads(out_buf.getvalue()), err_buf.getvalue()
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env["PYTHONIOENCODING"] = "utf-8"
    env["AAF_WORKSPACE"] = str(workspace)
    proc = subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", "--workspace", str(workspace), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        cwd=str(ROOT),
        env=env,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout), proc.stderr


def _orders_project(base: Path) -> Path:
    root = base / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return root


def _assert_no_banner(payload: dict[str, Any]) -> None:
    dumped = json.dumps(payload)
    for bad in FORBIDDEN_BANNER_KEYS:
        assert bad not in payload and bad not in dumped, f"forbidden v4 banner/capability string {bad!r} present"
    assert "AAF Control-Plane Runtime Tool" not in dumped


class ProgressLineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p08-21-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _assert_surface_parity(
        self, driver: HostDriver, tool_result: dict[str, Any], project: Path, *, via_subprocess: bool = False
    ) -> None:
        from architect_framework.application.read_models.progress import build_progress

        expected = build_progress(project, plugin_root=ROOT)
        observed = driver.call("architect_runs_observe")
        cli_code, cli_doc, cli_err = _run_cli(project, "observe", via_subprocess=via_subprocess)
        self.assertEqual(cli_code, 0, cli_err)

        for surface_name, doc in (("tool", tool_result), ("observe", observed), ("cli", cli_doc)):
            self.assertIn("progress", doc, f"{surface_name} missing progress dict")
            self.assertIn("progress_line", doc, f"{surface_name} missing progress_line")
            self.assertEqual(set(doc["progress"]), PROGRESS_KEYS, surface_name)
            self.assertEqual(doc["progress"], expected["progress"], surface_name)
            self.assertEqual(doc["progress_line"], expected["line"], surface_name)
            self.assertEqual(s185_violations(doc["progress_line"]), [], (surface_name, doc["progress_line"]))
            self.assertEqual(forbidden(doc["progress_line"]), [], (surface_name, doc["progress_line"]))
            _assert_no_banner(doc)

        self.assertIn(expected["line"], cli_err)
        self.assertEqual(observed["user_view"]["progress"], cli_doc["user_view"]["progress"])
        if tool_result.get("progress", {}).get("state") in ("STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV"):
            self.assertEqual(tool_result["user_view"]["progress"], expected["line"])
            self.assertEqual(observed["user_view"]["progress"], expected["line"])
        else:
            self.assertIn(expected["line"], observed["user_view"]["progress"])

    def test_same_state_produces_same_line_across_run_step_job_complete_observe_and_cli(self) -> None:
        project = _orders_project(self.base)
        driver = HostDriver(project, workers=WORKERS, answers=ANSWERS)

        started = driver.call("architect_run_start", goal="document this project", profile="standard")
        self.assertIn("progress", started)
        self.assertIn("progress_line", started)
        self._assert_surface_parity(driver, started, project, via_subprocess=True)

        last_step = started
        last_job: dict[str, Any] | None = None
        checked_states: set[str] = set()
        for _ in range(30):
            if last_step["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            action = last_step["action"]
            if action["action"] == "DISPATCH" and str(action.get("job_id") or "").startswith("wave:"):
                planned = list(action["details"]["input"]["pages"])
                if len(planned) >= 2 and last_job is None:
                    authored = author_worker(action, project).pages
                    half = dict(list(authored.items())[: len(planned) // 2])
                    lease = action["lease"]
                    last_job = driver.call(
                        "architect_job_complete",
                        job_id=action["job_id"],
                        agent_id=lease["agent_id"],
                        payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(half)},
                        pages=half,
                        lease_token=lease,
                    )
                    self._assert_surface_parity(driver, last_job, project)
                    last_step = driver.call("architect_run_step")
                    self._assert_surface_parity(driver, last_step, project)
                    continue
            driver.respond(action)
            last_step = driver.call("architect_run_step")
            if last_step["state"] not in checked_states:
                checked_states.add(last_step["state"])
                self._assert_surface_parity(driver, last_step, project)

        self.assertIsNotNone(last_job)
        self.assertEqual(last_step["state"], "STAGE4_VERIFICATION_AND_JEV")
        finalized = finalize_after_critic(driver)
        self._assert_surface_parity(driver, finalized, project, via_subprocess=True)

    def test_counts_equal_plan_waves_and_files_on_disk(self) -> None:
        from architect_framework.application.read_models.progress import build_progress

        project = materialize("rest_backend", self.base / "rest")
        (project / "docs").mkdir(parents=True, exist_ok=True)
        (project / "docs" / "orders-contract.md").write_text(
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
        contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
        driver = HostDriver(
            project,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": contexts},
            harness="claude",
        )
        steps = driver.drive(goal="document this project", max_steps=20, stop_states=("STAGE3_WAVE_AUTHORING",))
        self.assertEqual(steps[-1].state, "STAGE3_WAVE_AUTHORING")

        # Step once inside Stage 3 to prepare wave files and lease the wave job.
        step = driver.call("architect_run_step")
        preview = json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        planned_paths = [str(n["path"]) for n in preview["nodes"]]
        wave_files = sorted((project / ".aaf" / "waves").glob("*.json"))
        wave_batches = [
            [str(n["path"]) for n in batch.get("pages") or [] if n.get("path")]
            for wf in wave_files
            for batch in [json.loads(wf.read_text(encoding="utf-8"))]
            if batch.get("pages")
        ]
        self.assertGreaterEqual(len(wave_batches), 2, "expected multi-wave plan under claude max_parallel")

        p0 = step["progress"]
        self.assertEqual(p0["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(p0["stage"], "stage3")
        self.assertEqual(p0["pages_total"], len(planned_paths))
        self.assertEqual(p0["waves_total"], len(wave_batches))
        self.assertEqual(p0["pages_authored"], 0)
        self.assertEqual(p0["waves_done"], 0)
        self.assertIn("job", p0["waiting_on"])
        self.assertIn(f"0/{len(planned_paths)} pages", step["progress_line"])
        self.assertIn(f"wave 0/{len(wave_batches)}", step["progress_line"])

        # Complete wave 0 pages only -> waves_done becomes 1, pages_authored == len(wave_batches[0]).
        action = step["action"]
        all_pages = author_worker(action, project).pages
        wave0_pages = {p: all_pages[p] for p in wave_batches[0]}
        lease = action["lease"]
        job_done = driver.call(
            "architect_job_complete",
            job_id=action["job_id"],
            agent_id=lease["agent_id"],
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(wave0_pages)},
            pages=wave0_pages,
            lease_token=lease,
        )
        p1 = job_done["progress"]
        on_disk = sum(1 for rel in planned_paths if (project / rel).is_file())
        self.assertEqual(p1["pages_authored"], on_disk)
        self.assertEqual(p1["pages_authored"], len(wave0_pages))
        self.assertEqual(p1["waves_done"], 1)
        self.assertEqual(p1["pages_total"], len(planned_paths))
        self.assertEqual(p1["waves_total"], len(wave_batches))
        self.assertIn(f"{on_disk}/{len(planned_paths)} pages", job_done["progress_line"])
        self.assertIn(f"wave 1/{len(wave_batches)}", job_done["progress_line"])

        # Delete one committed page from disk -> count drops immediately to match disk.
        removed = project / wave_batches[0][0]
        removed.unlink()
        after_unlink = build_progress(project, plugin_root=ROOT)
        self.assertEqual(after_unlink["progress"]["pages_authored"], len(wave0_pages) - 1)
        self.assertEqual(after_unlink["progress"]["waves_done"], 0)

    def test_wave_end_sentence_reports_written_and_sent_back_passing_s185(self) -> None:
        from tests.e2e.host_driver import WorkerResult

        rework_project = _orders_project(self.base / "rework")
        failing_pages: list[str] = []

        def failing_then_pass_critic(action: dict[str, Any], project: Path) -> WorkerResult:
            pages = sorted(action["details"]["input"]["pages"])
            failing_page = pages[0]
            failing_pages.append(failing_page)
            return WorkerResult(
                payload={
                    "schema_version": "ReviewCriticResult/v1",
                    "status": "COMPLETED",
                    "target_page": "architecture/",
                    "verdict": "FAIL",
                    "findings": [
                        {
                            "target_page": failing_page,
                            "severity": "major",
                            "error_code": "ERR-PAGE-STRUCTURE",
                            "message": (
                                "missing transitions between states in .aaf/jobs/wave--batch_0--job-00.json "
                                "during STAGE3_WAVE_AUTHORING for DP-01 deadbeef123456"
                            ),
                        }
                    ],
                }
            )

        rw_driver = HostDriver(rework_project, workers={**WORKERS, "review": failing_then_pass_critic}, answers=ANSWERS)
        rw_driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))

        # 1) Clean wave end at entry to Stage 4
        critic_dispatch = rw_driver.call("architect_run_step")
        clean_line = critic_dispatch["progress_line"]
        self.assertIn("written", clean_line.lower())
        self.assertIn("sent back", clean_line.lower())
        self.assertEqual(s185_violations(clean_line), [], clean_line)
        self.assertEqual(forbidden(clean_line), [], clean_line)
        self.assertEqual(critic_dispatch["user_view"]["progress"], clean_line)

        # 2) Sent back with finding message + internal noise that must be sanitized per S18.5-1
        critic_done = rw_driver.run_worker(critic_dispatch["action"])
        self.assertTrue(failing_pages)
        self.assertEqual(critic_done["progress"]["state"], "STAGE3_WAVE_AUTHORING")
        rework_line = critic_done["progress_line"]
        self.assertIn("written", rework_line.lower())
        self.assertIn("sent back", rework_line.lower())
        self.assertIn(failing_pages[0], rework_line)
        self.assertIn("missing transitions between states", rework_line)
        self.assertEqual(s185_violations(rework_line), [], rework_line)
        self.assertEqual(forbidden(rework_line), [], rework_line)
        self._assert_surface_parity(rw_driver, critic_done, rework_project)

    def test_build_progress_is_readonly_and_fail_closed_on_corrupt_state(self) -> None:
        from architect_framework.application.read_models.progress import build_progress
        from architect_framework.application.read_models import user_view as uv
        from architect_framework.domain.errors import StateCorruptError

        ws = self.base / "readonly"
        ws.mkdir()
        initial = build_progress(ws, plugin_root=ROOT)
        self.assertEqual(initial["progress"]["state"], "UNINITIALIZED")
        self.assertEqual(initial["progress"]["pages_authored"], 0)
        self.assertEqual(initial["progress"]["pages_total"], 0)
        self.assertFalse((ws / ".aaf").exists())
        self.assertEqual(s185_violations(initial["line"]), [])

        (ws / ".aaf").mkdir()
        (ws / ".aaf" / "pipeline-state.json").write_text("{corrupt-json", encoding="utf-8")
        with self.assertRaises(StateCorruptError) as ctx:
            build_progress(ws, plugin_root=ROOT)
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

        damaged = uv.build_user_view(ws, ROOT)
        self.assertIn("not touched", damaged["progress"].lower())


if __name__ == "__main__":
    unittest.main()
