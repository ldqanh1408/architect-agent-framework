"""GJ-NEG-03: a worker cannot write outside the job's scope, at the hook and at the commit (task P03-04, SPEC_05 S05.5, S05.6).

The run is real: it is stopped with a wave job leased. Two layers answer:
- the hook, run as the DSH plugin runs it (`architect_runtime.py --bootstrap hook pre-tool-use --harness dsh`), denies a helper agent's write outside the
  scope with `POL-JOB-SCOPE` and lets the in-scope page through;
- `architect_job_complete` refuses a page outside the job's scopes with `ERR-UNAUTHORIZED-WRITE`, and writes nothing.
The shell-redirect and audit layers are G-P06 (P06-25).

Known gap (defect DF-20, fixed by P06-18/P06-20): today the runtime leases the batch job `wave:batch_1` but writes task envelopes per page job and the
hook rejects a job id with a colon, so the hook cannot read the scope of a real wave job. The hook test therefore puts the lease and the envelope on
disk the way the hook reads them (the S22.7 scenarios do the same), inside the real run's workspace, and the real wave job is used for the commit layer.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.stages.stage3_envelope import issue_job_lease, out_of_scope, snapshot
from architect_framework.application.stages.stage3_wave_audit import (
    _valid_events_tail,
    audit_active_wave,
    build_wave_baseline,
    capture_wave_audit_baseline,
    check_stage3_wave_audit,
    has_wave_baseline_entry,
    load_wave_baseline,
    wave_audit_baseline_path,
    wave_audit_baseline_rel,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SecurityError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.e2e.neg_support import NegativeJourney, run_state_digest
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker
from tests.test_hook_protocol import hook, one_json

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_dir_link(link_path: Path, target_dir: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target_dir), str(link_path))
    else:
        link_path.symlink_to(target_dir, target_is_directory=True)


def _remove_dir_link(link_path: Path) -> None:
    if not link_path.exists() and not link_path.is_symlink():
        return
    if os.name == "nt":
        os.rmdir(link_path)
    else:
        link_path.unlink()


class OutOfScopeWriteTests(NegativeJourney):
    def leased_wave_job(self) -> tuple[HostDriver, dict[str, Any]]:
        driver, request = self.at_approval()
        action = driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")["action"]
        self.assertEqual((action["action"], action["stage"]), ("DISPATCH", "stage3"))
        self.assertTrue(action["lease"] and ".aaf/jobs/wave_batch_1.json" in action["write_scopes"])
        self.assertNotIn("architecture/**", action["write_scopes"])
        return driver, action

    def dsh_call(self, path: str, *, helper: bool) -> dict[str, Any]:
        agent: dict[str, Any] = {"id": "worker-1", "origin": "subagent", "delegationDepth": 1} if helper else {"id": "leader-1"}
        payload = {"name": "write", "arguments": {"path": path}, "cwd": str(self.project), "agent": agent}
        return one_json(hook("pre-tool-use", "dsh", payload, self.project))

    def give_the_hook_its_scope(self) -> None:
        """The lease and the envelope as `hook_scope` reads them (DF-20): a job id without a colon and its own folder."""
        job = "wave-1-job-0"
        (self.project / ".aaf" / "leases.json").write_text(json.dumps({"leases": {job: {"status": "active", "expires_at": time.time() + 3600}}}), encoding="utf-8")
        folder = self.project / ".aaf" / "jobs" / job
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "task_envelope.json").write_text(json.dumps({"write_scopes": ["architecture/overview.md", f".aaf/jobs/{job}/"]}), encoding="utf-8")

    def test_the_hook_denies_a_helper_write_outside_the_scope_and_allows_the_page(self) -> None:
        self.leased_wave_job()
        self.give_the_hook_its_scope()
        outside = self.dsh_call("src/other.py", helper=True)
        self.assertEqual((outside["decision"], outside["policy_id"]), ("deny", "POL-JOB-SCOPE"), outside)
        self.assertIn("scope", outside["reason"])
        inside = self.dsh_call("architecture/overview.md", helper=True)
        self.assertEqual((inside["decision"], inside["policy_id"]), ("allow", None), inside)

    def test_the_hook_keeps_the_leader_off_the_pages(self) -> None:
        self.leased_wave_job()
        self.assertEqual(self.dsh_call("architecture/overview.md", helper=False)["policy_id"], "POL-RUN-GUARD")

    def test_the_commit_refuses_a_page_outside_the_scope_and_changes_nothing(self) -> None:
        driver, action = self.leased_wave_job()
        before = run_state_digest(self.project)
        lease = action["lease"]
        with self.assertRaises(ToolError) as caught:
            driver.call("architect_job_complete", job_id=action["job_id"], agent_id=lease["agent_id"], payload={"status": "AUTHORED"}, pages={"src/evil.py": "x = 1\n"}, lease_token=lease)
        self.assertIn("ERR-UNAUTHORIZED-WRITE", caught.exception.message)
        self.assertIn("src/evil.py", caught.exception.message)
        self.assertFalse((self.project / "src" / "evil.py").exists())
        self.assertFalse(Path(self.project / "architecture").exists())
        self.assertEqual(run_state_digest(self.project), before)

    def test_the_same_job_still_completes_with_a_page_inside_the_scope(self) -> None:
        driver, action = self.leased_wave_job()
        lease = action["lease"]
        with self.assertRaises(ToolError):
            driver.call("architect_job_complete", job_id=action["job_id"], agent_id=lease["agent_id"], payload={"status": "AUTHORED"}, pages={"src/evil.py": "x = 1\n"}, lease_token=lease)
        again = driver.call("architect_run_step")["action"]  # the refusal left the job open: the server hands it out again
        self.assertEqual((again["action"], again["job_id"]), ("DISPATCH", action["job_id"]))
        self.assertNotIn("architecture/**", again["write_scopes"])
        self.assertTrue(set(again["details"]["input"]["pages"]).issubset(set(again["write_scopes"])))
        done = driver.run_worker(again)
        self.assertEqual(done["status"], "ACCEPTED")

    def test_direct_on_disk_write_without_hook_or_commit_is_caught_after_wave(self) -> None:
        driver, _ = self.leased_wave_job()
        dispatched = driver.call("architect_run_step")
        self.assertEqual((dispatched["state"], dispatched["action"]["action"]), ("STAGE3_WAVE_AUTHORING", "DISPATCH"))
        planned = dispatched["action"]["details"]["input"]["pages"]
        self.assertTrue(planned)

        # Direct on-disk writes bypassing both pre-tool-use hook and architect_job_complete commit.
        stray_code = self.project / "src" / "stray_helper.py"
        stray_code.parent.mkdir(parents=True, exist_ok=True)
        stray_code.write_text("SECRET_BYPASS = True\n", encoding="utf-8")
        stray_aaf = self.project / ".aaf" / "stray_marker.txt"
        stray_aaf.write_text("unauthorized control write\n", encoding="utf-8")

        # Simulate stepping in a fresh process after the wave.
        fresh = self.new_driver()
        stepped = fresh.call("architect_run_step")
        self.assertEqual(stepped["status"], "BLOCKED")
        self.assertEqual(stepped["state"], "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(stepped["code"], "ERR-UNAUTHORIZED-WRITE")
        self.assertIn("src/stray_helper.py", stepped["blocked_reason"])
        self.assertIn(".aaf/stray_marker.txt", stepped["blocked_reason"])
        self.assertIn("src/stray_helper.py", stepped["action"]["details"]["reason"])

        repeated = fresh.call("architect_run_step")
        self.assertEqual((repeated["status"], repeated["state"], repeated["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-UNAUTHORIZED-WRITE"))
        self.assertIn("src/stray_helper.py", repeated["blocked_reason"])
        with self.assertRaises(ToolError) as fin_err:
            fresh.call("architect_run_finalize")
        self.assertIn("ERR-STAGE-PRECONDITION-FAILED", fin_err.exception.message)

        # Cleaning up the stray writes and re-running unblocks and resumes Stage 3 cleanly.
        stray_code.unlink()
        stray_aaf.unlink()
        resumed = fresh.call("architect_run_step", rerun=True)
        self.assertEqual((resumed["state"], resumed["action"]["action"]), ("STAGE3_WAVE_AUTHORING", "DISPATCH"))

    def test_shell_redirect_write_is_caught_by_audit_and_blocks_run(self) -> None:
        driver, request = self.at_approval()
        approved = driver.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")

        def shell_redirect_worker(action: Mapping[str, Any], project: Path) -> WorkerResult:
            (project / "architecture").mkdir(parents=True, exist_ok=True)
            subprocess.run("echo shell redirect > architecture/x.md", shell=True, cwd=project, check=True)  # noqa: S602
            return author_worker(action, project)

        routed = HostDriver(
            self.project,
            workers={**WORKERS, "wave": shell_redirect_worker},
            answers={"approve_tree": "approve", "contexts": driver.answers["contexts"]},
            host_shape="one_call",
            harness="dsh",
        )
        steps = routed.drive_on(max_steps=10, stop_states=("STAGE4_VERIFICATION_AND_JEV", "BLOCKED_NEEDS_HUMAN"))
        self.assertEqual(steps[-1].state, "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(routed.server.fsm.current_state, "BLOCKED_NEEDS_HUMAN")

        blocked = routed.call("architect_run_step")
        self.assertEqual((blocked["status"], blocked["state"], blocked["code"]), ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-UNAUTHORIZED-WRITE"))
        self.assertIn("architecture/x.md", blocked["blocked_reason"])
        self.assertIn("architecture/x.md", blocked["action"]["details"]["reason"])
        self.assertTrue((self.project / "architecture" / "x.md").is_file(), "evidence stays on disk")
        self.assertFalse((self.project / ".aaf" / "completion-receipt.json").exists())


class WaveAuditSecurityTests(unittest.TestCase):
    """Fast fail-closed regressions for F1 (deleted baseline), F2/M2 (junction/link & empty events), F3 (snapshot junctions)."""

    def setUp(self) -> None:
        self._tmp_root = Path(tempfile.mkdtemp(prefix="aaf-wave-sec-"))
        self.ws = (self._tmp_root / "workspace").resolve()
        self.ws.mkdir(parents=True, exist_ok=True)
        self._links: list[Path] = []
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        for link in reversed(self._links):
            _remove_dir_link(link)
        shutil.rmtree(self._tmp_root, ignore_errors=True)

    def _advance_to_stage3(self, server: ArchitectMcpServer) -> str:
        run_id = server.fsm.ensure_run_id()
        for nxt in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
        ):
            server.fsm.transition_to(nxt, expected_version=server.fsm.state_version)
        return run_id

    def test_snapshot_and_out_of_scope_catch_dir_junction_without_traversing(self) -> None:
        (self.ws / "src").mkdir(parents=True, exist_ok=True)
        (self.ws / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
        before = snapshot(self.ws, [])

        ext_populated = self._tmp_root / "ext_populated"
        ext_populated.mkdir()
        (ext_populated / "secret.txt").write_text("do not traverse\n", encoding="utf-8")
        ext_empty = self._tmp_root / "ext_empty"
        ext_empty.mkdir()

        evil_junc = self.ws / "src" / "evil_junc"
        empty_junc = self.ws / "src" / "empty_junc"
        loop_junc = self.ws / "src" / "loop_junc"
        _make_dir_link(evil_junc, ext_populated)
        _make_dir_link(empty_junc, ext_empty)
        _make_dir_link(loop_junc, self.ws)
        self._links.extend([evil_junc, empty_junc, loop_junc])

        after = snapshot(self.ws, [])
        self.assertIn("src/evil_junc", after)
        self.assertIn("src/empty_junc", after)
        self.assertIn("src/loop_junc", after)
        self.assertNotIn("src/evil_junc/secret.txt", after)
        self.assertFalse(any(k.startswith("src/loop_junc/") for k in after))

        violations = out_of_scope(self.ws, before, ["architecture/overview.md"], [])
        self.assertEqual(violations, ["src/empty_junc", "src/evil_junc", "src/loop_junc"])

    def test_audit_dir_link_or_junction_fails_closed(self) -> None:
        layout = layout_for(self.ws)
        # M2: absent events.jsonl records sha256(b"") so subsequent valid append passes prefix check.
        baseline = build_wave_baseline(
            self.ws, run_id="run-m2", job_id="wave:batch_1", scopes=["architecture/overview.md"]
        )
        self.assertEqual(baseline["events_size"], 0)
        self.assertEqual(baseline["events_sha256"], hashlib.sha256(b"").hexdigest())
        events_path = layout.path("events")
        events_path.parent.mkdir(parents=True, exist_ok=True)
        events_path.write_text(
            json.dumps({"run_id": "run-m2", "event": "revision"}) + "\n", encoding="utf-8"
        )
        self.assertTrue(_valid_events_tail(events_path, baseline, allowed_events={"revision"}))

        # F2: replacing .aaf/jobs/_audit with a junction/symlink to a forged inactive baseline must fail closed.
        capture_wave_audit_baseline(
            self.ws, run_id="run-f2", job_id="wave:batch_1", scopes=["architecture/overview.md"]
        )
        audit_dir = wave_audit_baseline_path(self.ws).parent
        shutil.rmtree(audit_dir)

        forged_dir = self._tmp_root / "forged_audit"
        forged_dir.mkdir()
        forged_payload = {**baseline, "active": False, "run_id": "run-f2"}
        (forged_dir / "wave_baseline.json").write_text(json.dumps(forged_payload), encoding="utf-8")
        _make_dir_link(audit_dir, forged_dir)
        self._links.append(audit_dir)

        self.assertTrue(has_wave_baseline_entry(self.ws))
        with self.assertRaises(SecurityError) as load_err:
            load_wave_baseline(self.ws)
        self.assertEqual(load_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        with self.assertRaises(SecurityError) as audit_err:
            audit_active_wave(self.ws)
        self.assertEqual(audit_err.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_deleted_wave_baseline_fails_closed_on_wave_complete_and_step(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")
        run_id = self._advance_to_stage3(server)
        layout = layout_for(self.ws)
        baseline_rel = wave_audit_baseline_rel(layout)
        page_a = "architecture/00-overview.md"

        # Clean initial Stage 3 entry before any wave lease is allowed.
        self.assertEqual(audit_active_wave(self.ws, contracts_repo=server.contracts_repo, run_id=run_id), [])

        awaited = DispatchPlan(layout, server.contracts_repo).awaited("wave", {"pages": [page_a]})
        lease = issue_job_lease(server.run_service, awaited)
        baseline_file = wave_audit_baseline_path(self.ws)
        self.assertTrue(baseline_file.is_file())

        # Worker deletes wave_baseline.json and writes an out-of-scope page via shell redirect.
        baseline_file.unlink()
        (self.ws / "architecture").mkdir(parents=True, exist_ok=True)
        subprocess.run("echo bypass > architecture/x.md", shell=True, cwd=self.ws, check=True)  # noqa: S602

        with self.assertRaises(SecurityError) as audit_err:
            audit_active_wave(self.ws, contracts_repo=server.contracts_repo, run_id=run_id)
        self.assertEqual(audit_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertIn(baseline_rel, str(audit_err.exception))

        step_blocked = check_stage3_wave_audit(
            self.ws, server.stage_execution, server.contracts_repo, step_context=True, run_id=run_id
        )
        self.assertIsNotNone(step_blocked)
        assert step_blocked is not None
        self.assertEqual((step_blocked["status"], step_blocked["code"]), ("BLOCKED", "ERR-UNAUTHORIZED-WRITE"))
        self.assertIn(baseline_rel, step_blocked["blocked_reason"])

        complete_res = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id=lease["agent_id"],
            payload={"status": "AUTHORED"},
            pages={page_a: "# Overview\n"},
            lease_token=lease,
        )
        self.assertEqual((complete_res["status"], complete_res["code"]), ("BLOCKED", "ERR-UNAUTHORIZED-WRITE"))
        self.assertIn(baseline_rel, complete_res["blocked_reason"])
        self.assertEqual(server.fsm.current_state, "BLOCKED_NEEDS_HUMAN")

        # Even if the worker also deleted wave_batch_1.json, leases.json still proves a wave job was leased.
        job_record = layout.path("jobs_dir") / "wave_batch_1.json"
        if job_record.exists():
            job_record.unlink()
        with self.assertRaises(SecurityError) as still_err:
            audit_active_wave(self.ws, contracts_repo=server.contracts_repo, run_id=run_id)
        self.assertEqual(still_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertIn(baseline_rel, str(still_err.exception))


if __name__ == "__main__":
    unittest.main()
