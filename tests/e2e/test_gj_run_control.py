"""GJ-CTRL-01: run control (stop/resume/reopen/unknown action), run lock, and CLI/MCP parity (P06-34, tier T2)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.atomic_commit import _IDEMPOTENCY_REGISTRY
from architect_framework.application.kernel.state_seal import StateSealManager
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, PipelineError, StateCorruptError
from architect_framework.interfaces.bootstrap import run_key_store_for
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from architect_framework.application.kernel.key_provider import KeyProvider
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult, open_request
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import SECTIONS, WORKERS, _section_prose
from tests.test_run_recovery import cli_json

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = "rest_backend"
VALID_CONTROL_ACTIONS = (
    "stop",
    "abort",
    "resume",
    "repair",
    "reopen",
    "detect",
    "impact",
    "reopen_change",
    "archive_legacy",
)


def _page_digests(root: Path) -> dict[str, str]:
    arch = root / "architecture"
    if not arch.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(arch.rglob("*.md"))
        if p.is_file() and p.relative_to(root).as_posix() != "architecture/RUN-REPORT.md"
    }


def _aaf_snapshot(root: Path) -> dict[str, bytes]:
    aaf = root / ".aaf"
    if not aaf.is_dir():
        return {}
    return {
        p.relative_to(aaf).as_posix(): p.read_bytes()
        for p in sorted(aaf.rglob("*"))
        if p.is_file()
    }


def _read_json(root: Path, rel: str) -> dict[str, Any]:
    return json.loads((root / ".aaf" / rel).read_text(encoding="utf-8"))


def _read_events(root: Path) -> list[dict[str, Any]]:
    path = root / ".aaf" / "events.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _revising_author(action: Mapping[str, Any], project: Path) -> WorkerResult:
    """Deterministic author citing primary-owned allocated clauses with fresh content on reopen."""
    job_input = action["details"]["input"]
    ledger = json.loads((project / job_input["ledger"]).read_text(encoding="utf-8"))
    clauses = ledger["normative_clauses"]
    clause_by_id = {str(c["clause_id"]): c for c in clauses if c.get("clause_id")}
    plan = json.loads((project / job_input["tree_preview"]).read_text(encoding="utf-8"))
    order = sorted(str(n["path"]).replace("\\", "/") for n in plan["nodes"])

    by_clause = (plan.get("plan_allocation") or {}).get("by_clause")
    if not isinstance(by_clause, Mapping) or not by_clause:
        alloc_path = project / ".aaf" / "plan-allocation.json"
        if alloc_path.is_file():
            by_clause = json.loads(alloc_path.read_text(encoding="utf-8")).get("by_clause")
    if not isinstance(by_clause, Mapping) or not by_clause:
        inv: dict[str, list[str]] = {}
        for node in plan.get("nodes") or ():
            rel = str(node.get("path") or "").replace("\\", "/")
            if not rel:
                continue
            for cid in node.get("clause_ids") or ():
                inv.setdefault(str(cid), []).append(rel)
        by_clause = inv

    clauses_for_page: dict[str, list[Mapping[str, Any]]] = {}
    for cid in sorted(clause_by_id):
        owners = [str(o).replace("\\", "/") for o in (by_clause.get(cid) or ()) if o]
        if owners:
            clauses_for_page.setdefault(owners[0], []).append(clause_by_id[cid])

    gen_path = project / ".aaf" / "repair-state.json"
    gen = json.loads(gen_path.read_text(encoding="utf-8")).get("generation", 0) if gen_path.is_file() else 0
    tag = f"\nRevision pass: {gen}.\n" if gen else ""
    pages: dict[str, str] = {}
    for path in job_input["pages"]:
        norm_path = str(path).replace("\\", "/")
        owned = clauses_for_page.get(norm_path) or [clauses[order.index(norm_path) % len(clauses)]]
        sections = [f"## {n}. {t}\n\n{_section_prose(path, t)}\n" for n, t in enumerate(SECTIONS, 1)]
        evidence = "\n".join(f"- {c['clause_id']}: {c['summary']}" for c in owned)
        pages[path] = f"# {path}\n\n" + "\n".join(sections) + f"\n### Evidence\n\n{evidence}\n{tag}"
    return WorkerResult(
        pages=pages,
        payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(pages)},
    )


def _copy_workspace(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


_MODULE_CACHE: dict[str, Any] = {}


def setUpModule() -> None:
    if _MODULE_CACHE:
        return
    tmp = tempfile.TemporaryDirectory()
    base = Path(tmp.name).resolve()
    work_ws = base / "ws"
    snap_stage2 = base / "snap_stage2"
    snap_stage3 = base / "snap_stage3"
    snap_finalized = base / "snap_finalized"

    materialize(SAMPLE, work_ws)
    KeyProvider.install(run_key_store_for(work_ws).durable_run_key())
    contexts = scripted_contexts(next(p for p in load_corpus() if p.id == SAMPLE))
    workers = {**WORKERS, "wave": _revising_author, "review": critic_worker()}

    driver = HostDriver(
        work_ws,
        workers=workers,
        answers={"approve_tree": "approve", "contexts": contexts},
    )
    # 1) Drive to Stage 2 open APPROVAL request.
    driver.drive(goal="document this project", max_steps=25, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
    step2 = driver.call("architect_run_step")
    assert step2["state"] == "STAGE2_AWAITING_TREE_APPROVAL"
    assert open_request(work_ws, "approve_tree")["status"] == "OPEN"
    _copy_workspace(work_ws, snap_stage2)

    # 2) Approve the plan and enter Stage 3. Author the first half of the planned pages in Wave 1 so
    #    already-authored pages exist, then step to dispatch Wave 2 with an active open lease for the rest.
    driver.respond(step2["action"])
    first_wave = driver.call("architect_run_step")
    assert first_wave["state"] == "STAGE3_WAVE_AUTHORING"
    assert first_wave["action"]["action"] == "DISPATCH"
    first_pages = list(first_wave["action"]["details"]["input"]["pages"])
    assert len(first_pages) >= 2, f"expected >=2 Stage 3 pages, got {first_pages}"
    half = max(1, len(first_pages) // 2)
    stage3_wave1_pages = first_pages[:half]
    full_wave1 = _revising_author(first_wave["action"], work_ws)
    partial_pages = {p: full_wave1.pages[p] for p in stage3_wave1_pages}
    driver.call(
        "architect_job_complete",
        job_id=first_wave["action"]["job_id"],
        agent_id=first_wave["action"]["target_agent"],
        pages=partial_pages,
        payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(partial_pages)},
        lease_token=first_wave["action"]["lease"],
    )

    second_wave = driver.call("architect_run_step")
    assert second_wave["state"] == "STAGE3_WAVE_AUTHORING"
    assert second_wave["action"]["action"] == "DISPATCH"
    stage3_open_action = dict(second_wave["action"])
    _copy_workspace(work_ws, snap_stage3)

    # 3) Complete the remaining Stage 3 waves, run Stage 4 critic, and finalize.
    driver.run_worker(second_wave["action"])
    for _ in range(25):
        st = driver.call("architect_run_step")
        if st["state"] == "STAGE4_VERIFICATION_AND_JEV":
            break
        driver.respond(st["action"])
    final = finalize_after_critic(driver)
    assert final["state"] == "FINALIZED_DONE"
    _copy_workspace(work_ws, snap_finalized)

    _MODULE_CACHE.update(
        {
            "tmp": tmp,
            "work_ws": work_ws,
            "snap_stage2": snap_stage2,
            "snap_stage3": snap_stage3,
            "snap_finalized": snap_finalized,
            "stage3_open_action": stage3_open_action,
            "stage3_wave1_pages": stage3_wave1_pages,
            "workers": workers,
            "contexts": contexts,
        }
    )


def tearDownModule() -> None:
    KeyProvider.reset()
    tmp = _MODULE_CACHE.pop("tmp", None)
    _MODULE_CACHE.clear()
    if tmp is not None:
        tmp.cleanup()


class _RunControlBase(unittest.TestCase):
    """Shared snapshots for Stage 2 approval, mid-Stage 3 (with active open lease), and Finalized."""

    work_ws: Path
    snap_stage2: Path
    snap_stage3: Path
    snap_finalized: Path
    stage3_open_action: dict[str, Any]
    stage3_wave1_pages: list[str]
    workers: dict[str, Any]
    contexts: str

    @classmethod
    def setUpClass(cls) -> None:
        setUpModule()
        cls.work_ws = _MODULE_CACHE["work_ws"]
        cls.snap_stage2 = _MODULE_CACHE["snap_stage2"]
        cls.snap_stage3 = _MODULE_CACHE["snap_stage3"]
        cls.snap_finalized = _MODULE_CACHE["snap_finalized"]
        cls.stage3_open_action = _MODULE_CACHE["stage3_open_action"]
        cls.stage3_wave1_pages = _MODULE_CACHE["stage3_wave1_pages"]
        cls.workers = _MODULE_CACHE["workers"]
        cls.contexts = _MODULE_CACHE["contexts"]

    def restore(self, snap: Path) -> HostDriver:
        _copy_workspace(snap, self.work_ws)
        ws_key = str(self.work_ws.resolve())
        for key in [k for k in _IDEMPOTENCY_REGISTRY if k[0] == ws_key]:
            _IDEMPOTENCY_REGISTRY.pop(key, None)
        KeyProvider.install(run_key_store_for(self.work_ws).durable_run_key())
        return HostDriver(
            self.work_ws,
            workers=self.workers,
            answers={"approve_tree": "approve", "contexts": self.contexts},
        )


class RunControlJourneyTests(_RunControlBase):
    def test_stage3_stop_revokes_leases_and_resume_writes_no_page_twice(self) -> None:
        driver = self.restore(self.snap_stage3)
        open_action = self.stage3_open_action
        open_job_id = str(open_action["job_id"])
        open_lease = dict(open_action["lease"])
        open_agent = str(open_action["target_agent"])

        state_before = _read_json(self.work_ws, "pipeline-state.json")
        events_before = _read_events(self.work_ws)
        leases_before = _read_json(self.work_ws, "leases.json")["leases"]
        self.assertEqual(leases_before[open_job_id]["status"], "active")

        wave1_digests = {p: _page_digests(self.work_ws)[p] for p in self.stage3_wave1_pages}
        wave1_mtimes = {p: (self.work_ws / p).stat().st_mtime_ns for p in self.stage3_wave1_pages}
        run_id = str(state_before["run_id"])
        rev_store = RevisionStore(layout_for(self.work_ws), run_id)
        wave1_rev_counts = {p: len(rev_store.history(p)) for p in self.stage3_wave1_pages}
        for p, cnt in wave1_rev_counts.items():
            self.assertEqual(cnt, 1, f"expected 1 revision for wave 1 page {p} before stop")

        # Stop during Stage 3 -> STOPPED_BY_USER, open leases revoked, STOPPED event logged.
        stopped = driver.call("architect_runs_control", action="stop")
        self.assertEqual(stopped["status"], "SUCCESS")
        self.assertEqual(stopped["control_action"], "stop")
        self.assertEqual(stopped["action"]["action"], "WAIT")
        self.assertEqual(stopped["state"], "STOPPED_BY_USER")
        self.assertEqual(stopped["run_id"], run_id)
        self.assertGreaterEqual(stopped["leases_revoked"], 1)

        state_stopped = _read_json(self.work_ws, "pipeline-state.json")
        self.assertEqual(state_stopped["current_state"], "STOPPED_BY_USER")
        self.assertEqual(state_stopped["state_revision"], state_before["state_revision"] + 1)

        events_stopped = _read_events(self.work_ws)
        self.assertEqual(len(events_stopped), len(events_before) + 1)
        self.assertEqual(events_stopped[-1]["fsm_event"], "STOPPED")
        self.assertEqual(events_stopped[-1]["resume_state"], "STAGE3_WAVE_AUTHORING")
        self.assertGreaterEqual(events_stopped[-1]["leases_revoked"], 1)

        leases_stopped = _read_json(self.work_ws, "leases.json")["leases"]
        self.assertEqual(leases_stopped[open_job_id]["status"], "revoked")

        # Late job_complete for the revoked lease is refused with typed LeaseError (ERR-LEASE-EXPIRED) and writes nothing.
        late_result = _revising_author(open_action, self.work_ws)
        pages_before_late = _page_digests(self.work_ws)
        with self.assertRaises(ToolError) as late_err:
            driver.call(
                "architect_job_complete",
                job_id=open_job_id,
                agent_id=open_agent,
                pages=late_result.pages,
                payload=late_result.payload,
                lease_token=open_lease,
            )
        self.assertIn("ERR-LEASE-EXPIRED", late_err.exception.message)
        # Also verify the direct exception type is LeaseError.
        driver.server.set_role(open_agent)
        with self.assertRaises(LeaseError) as typed_err:
            driver.server.architect_job_complete(
                job_id=open_job_id,
                agent_id=open_agent,
                pages=late_result.pages,
                payload=late_result.payload,
                lease_token=open_lease,
            )
        self.assertEqual(typed_err.exception.code, "ERR-LEASE-EXPIRED")
        driver.server.set_role("leader")
        self.assertEqual(_page_digests(self.work_ws), pages_before_late)

        # Resume -> back to STAGE3_WAVE_AUTHORING, RESUMED event logged, no page written twice.
        resumed = driver.call("architect_runs_control", action="resume")
        self.assertEqual(resumed["status"], "SUCCESS")
        self.assertEqual(resumed["control_action"], "resume")
        self.assertEqual(resumed["action"]["action"], "WAIT")
        self.assertEqual(resumed["state"], "STAGE3_WAVE_AUTHORING")

        state_resumed = _read_json(self.work_ws, "pipeline-state.json")
        self.assertEqual(state_resumed["current_state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(state_resumed["state_revision"], state_stopped["state_revision"] + 1)

        events_resumed = _read_events(self.work_ws)
        self.assertEqual(len(events_resumed), len(events_stopped) + 1)
        self.assertEqual(events_resumed[-1]["fsm_event"], "RESUMED")
        self.assertEqual(events_resumed[-1]["resume_state"], "STAGE3_WAVE_AUTHORING")

        # Complete Stage 3 after resume and verify no page is dispatched or written twice.
        dispatched_pages: list[str] = list(self.stage3_wave1_pages)
        for _ in range(25):
            st = driver.call("architect_run_step")
            if st["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            act = st["action"]
            self.assertEqual(act["action"], "DISPATCH")
            batch_pages = list(act["details"]["input"]["pages"])
            for p in batch_pages:
                self.assertNotIn(p, dispatched_pages, f"page {p} dispatched twice after resume")
            dispatched_pages.extend(batch_pages)
            driver.run_worker(act)

        self.assertEqual(_read_json(self.work_ws, "pipeline-state.json")["current_state"], "STAGE4_VERIFICATION_AND_JEV")
        # Wave 1 pages kept exact bytes, mtime_ns, and single revision.
        final_digests = _page_digests(self.work_ws)
        for p in self.stage3_wave1_pages:
            self.assertEqual(final_digests[p], wave1_digests[p])
            self.assertEqual((self.work_ws / p).stat().st_mtime_ns, wave1_mtimes[p])
            self.assertEqual(len(rev_store.history(p)), 1, f"wave 1 page {p} was written twice")

    def test_stage2_approval_stop_and_resume_keeps_same_request_open(self) -> None:
        driver = self.restore(self.snap_stage2)
        req_before = open_request(self.work_ws, "approve_tree")
        state_before = _read_json(self.work_ws, "pipeline-state.json")
        events_before = _read_events(self.work_ws)

        stopped = driver.call("architect_runs_control", action="stop")
        self.assertEqual(stopped["status"], "SUCCESS")
        self.assertEqual(stopped["state"], "STOPPED_BY_USER")
        self.assertEqual(_read_json(self.work_ws, "pipeline-state.json")["current_state"], "STOPPED_BY_USER")
        events_after_stop = _read_events(self.work_ws)
        self.assertEqual(len(events_after_stop), len(events_before) + 1)
        self.assertEqual(events_after_stop[-1]["fsm_event"], "STOPPED")
        self.assertEqual(events_after_stop[-1]["resume_state"], "STAGE2_AWAITING_TREE_APPROVAL")

        resumed = driver.call("architect_runs_control", action="resume")
        self.assertEqual(resumed["status"], "SUCCESS")
        self.assertEqual(resumed["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        state_resumed = _read_json(self.work_ws, "pipeline-state.json")
        self.assertEqual(state_resumed["current_state"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(state_resumed["state_revision"], state_before["state_revision"] + 2)
        events_after_resume = _read_events(self.work_ws)
        self.assertEqual(len(events_after_resume), len(events_after_stop) + 1)
        self.assertEqual(events_after_resume[-1]["fsm_event"], "RESUMED")
        self.assertEqual(events_after_resume[-1]["resume_state"], "STAGE2_AWAITING_TREE_APPROVAL")

        # Same APPROVAL request remains OPEN with identical request_id and subject_digest.
        req_after = open_request(self.work_ws, "approve_tree")
        self.assertEqual(req_after["request_id"], req_before["request_id"])
        self.assertEqual(req_after["status"], "OPEN")
        self.assertEqual(req_after["type"], "APPROVAL")
        self.assertEqual(req_after["subject_digest"], req_before["subject_digest"])
        open_all = InteractionService(self.work_ws).open_requests()
        self.assertEqual([r["request_id"] for r in open_all], [req_before["request_id"]])

        # Answering that exact same request_id advances cleanly to STAGE3_WAVE_AUTHORING.
        ans = driver.call("architect_ask_user", request_id=req_before["request_id"], option_id="approve")
        self.assertEqual(ans["status"], "ANSWER_RECORDED")
        self.assertTrue(ans["approval_verified"])
        self.assertEqual(ans["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(_read_json(self.work_ws, "pipeline-state.json")["current_state"], "STAGE3_WAVE_AUTHORING")

    def test_reopen_one_finalized_page_reopens_only_that_page(self) -> None:
        driver = self.restore(self.snap_finalized)
        first_receipt = _read_json(self.work_ws, "completion-receipt.json")
        baseline_digests = _page_digests(self.work_ws)
        baseline_lineage = _read_json(self.work_ws, "page-lineage.json")["pages"]
        run_id = str(_read_json(self.work_ws, "pipeline-state.json")["run_id"])
        rev_store = RevisionStore(layout_for(self.work_ws), run_id)
        baseline_rev_counts = {p: len(rev_store.history(p)) for p in baseline_digests}

        all_pages = sorted(baseline_digests)
        target_rel, others = all_pages[0], all_pages[1:]
        self.assertTrue(others, "fixture must contain multiple finalized pages")

        # Edit one finalized page on disk.
        target_path = self.work_ws / target_rel
        target_path.write_bytes(target_path.read_bytes() + b"\n<!-- operator tweak -->\n")

        events_before = _read_events(self.work_ws)
        reopened = driver.call("architect_runs_control", action="reopen")
        self.assertEqual(reopened["status"], "SUCCESS")
        self.assertEqual(reopened["control_action"], "reopen")
        self.assertEqual(reopened["action"]["action"], "WAIT")
        self.assertEqual(reopened["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(reopened["reopened"], [target_rel])
        self.assertEqual(sorted(reopened["unaffected"]), others)

        self.assertEqual(_read_json(self.work_ws, "pipeline-state.json")["current_state"], "STAGE3_WAVE_AUTHORING")
        repair_state = _read_json(self.work_ws, "repair-state.json")
        self.assertEqual(repair_state["reopened"], [target_rel])
        self.assertEqual(sorted(repair_state["pending"]), [target_rel])

        events_after = _read_events(self.work_ws)
        self.assertEqual(len(events_after), len(events_before) + 2)
        self.assertEqual(events_after[-2]["event"], "revision")
        self.assertEqual(events_after[-2]["path"], target_rel)
        self.assertEqual(events_after[-1]["fsm_event"], "REOPENED")
        self.assertEqual(events_after[-1]["reopen"], [target_rel])

        # Stage 3 dispatches ONLY that one reopened page.
        step = driver.call("architect_run_step")
        self.assertEqual(step["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(step["action"]["action"], "DISPATCH")
        self.assertEqual(step["action"]["details"]["input"]["pages"], [target_rel])
        driver.run_worker(step["action"])

        to_stage4 = driver.call("architect_run_step")
        self.assertEqual(to_stage4["state"], "STAGE4_VERIFICATION_AND_JEV")
        final = finalize_after_critic(driver)
        self.assertEqual(final["state"], "FINALIZED_DONE")
        self.assertNotEqual(final["receipt_id"], first_receipt["receipt_id"])

        # Unrelated pages keep exact bytes, revision count, and lineage entry (S08.6).
        new_digests = _page_digests(self.work_ws)
        new_lineage = _read_json(self.work_ws, "page-lineage.json")["pages"]
        for page in others:
            self.assertEqual(new_digests[page], baseline_digests[page], f"unrelated page {page} bytes changed")
            self.assertEqual(len(rev_store.history(page)), baseline_rev_counts[page], f"unrelated page {page} revision changed")
            self.assertEqual(new_lineage[page], baseline_lineage[page], f"unrelated page {page} lineage changed")

    def test_second_process_run_start_blocked_with_holder_pid_and_start_time(self) -> None:
        self.restore(self.snap_stage3)
        run_id = str(_read_json(self.work_ws, "pipeline-state.json")["run_id"])
        # Release the snapshot's inherited lock (owned by this test process) so an independent live child
        # process holds the workspace run lock while a second child process attempts run_start.
        from architect_framework.application.kernel.state_seal import StateSealManager

        StateSealManager(self.work_ws).release_run_lock()
        holder_code = (
            "import json, sys; "
            "from architect_framework.application.kernel.state_seal import StateSealManager; "
            "lock = StateSealManager(sys.argv[1]).acquire_run_lock(sys.argv[2]); "
            "print(json.dumps(lock), flush=True); "
            "sys.stdin.read()"
        )
        env = {**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"}
        holder = subprocess.Popen(
            [sys.executable, "-c", holder_code, str(self.work_ws), run_id],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=REPO_ROOT,
            env=env,
        )
        try:
            assert holder.stdout is not None
            ready_line = holder.stdout.readline().strip()
            if not ready_line:
                err_txt = holder.stderr.read() if holder.stderr else ""
                self.fail(f"lock holder failed to start: {err_txt}")
            lock_doc = json.loads(ready_line)
            holder_pid = int(lock_doc["pid"])
            holder_started = str(lock_doc["started_at"])
            self.assertEqual(holder_pid, holder.pid)

            before_aaf = _aaf_snapshot(self.work_ws)
            before_pages = _page_digests(self.work_ws)

            # 1) Second OS process calling MCP architect_run_start fails closed immediately with ERR-RUN-BLOCKED.
            mcp_caller = (
                "import json, sys; "
                "from architect_framework.interfaces.cli.main import build_server; "
                "srv = build_server('mcp', sys.argv[1], harness='dsh'); "
                "resp = srv.handle_message({'jsonrpc':'2.0','id':1,'method':'tools/call',"
                "'params':{'name':'architect_run_start','arguments':{'goal':'competing'}}}); "
                "print(json.dumps(resp['result']), flush=True)"
            )
            t0 = time.monotonic()
            mcp_proc = subprocess.run(
                [sys.executable, "-c", mcp_caller, str(self.work_ws)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=REPO_ROOT,
                env=env,
                timeout=30,
                check=True,
            )
            self.assertLess(time.monotonic() - t0, 20.0, "run_start waited instead of failing fast")
            mcp_res = json.loads(mcp_proc.stdout)
            self.assertTrue(mcp_res["isError"])
            sc = mcp_res["structuredContent"]
            self.assertEqual(sc["code"], "ERR-RUN-BLOCKED")
            self.assertIn(str(holder_pid), sc["message"])
            self.assertIn(holder_started, sc["message"])

            # 2) Second OS process calling CLI `start` also fails closed with ERR-RUN-BLOCKED.
            cli_code, cli_payload = cli_json("--workspace", str(self.work_ws), "start", "--harness", "dsh", "--goal", "competing")
            self.assertNotEqual(cli_code, 0)
            self.assertEqual(cli_payload["status"], "ERROR")
            self.assertEqual(cli_payload["code"], "ERR-RUN-BLOCKED")
            self.assertIn(str(holder_pid), cli_payload["reason"])
            self.assertIn(holder_started, cli_payload["reason"])

            # Workspace state, events, run.lock, locks/, and pages are completely untouched.
            self.assertEqual(_aaf_snapshot(self.work_ws), before_aaf)
            self.assertEqual(_page_digests(self.work_ws), before_pages)
        finally:
            if holder.stdin:
                holder.stdin.close()
            try:
                holder.wait(timeout=5)
            except subprocess.TimeoutExpired:
                holder.kill()
                holder.wait(timeout=5)

    def test_unknown_control_action_fails_closed_without_touching_state_or_leases(self) -> None:
        driver = self.restore(self.snap_stage3)
        before_aaf = _aaf_snapshot(self.work_ws)
        before_active = driver.server.lease_manager.active_lease_count()
        self.assertGreaterEqual(before_active, 1)

        with self.assertRaises(ToolError) as mcp_err:
            driver.call("architect_runs_control", action="reopen-change")
        self.assertIn("ERR-CONTROL-ACTION-UNKNOWN", mcp_err.exception.message)
        for valid in VALID_CONTROL_ACTIONS:
            self.assertIn(valid, mcp_err.exception.message)

        with self.assertRaises(PipelineError) as typed_err:
            driver.server.architect_runs_control(action="reopen-change")
        self.assertEqual(typed_err.exception.code, "ERR-CONTROL-ACTION-UNKNOWN")
        for valid in VALID_CONTROL_ACTIONS:
            self.assertIn(valid, typed_err.exception.message)

        self.assertEqual(_aaf_snapshot(self.work_ws), before_aaf)
        self.assertEqual(driver.server.lease_manager.active_lease_count(), before_active)


class RunControlCliParityTests(_RunControlBase):
    def test_cli_stop_resume_and_reopen_match_mcp(self) -> None:
        # --- 1) Stage 3 stop + resume: MCP vs CLI ---
        mcp_driver = self.restore(self.snap_stage3)
        mcp_stop = mcp_driver.call("architect_runs_control", action="stop")
        mcp_stop_state = _read_json(self.work_ws, "pipeline-state.json")
        mcp_stop_leases = _read_json(self.work_ws, "leases.json")["leases"]
        mcp_resume = mcp_driver.call("architect_runs_control", action="resume")
        mcp_resume_state = _read_json(self.work_ws, "pipeline-state.json")
        mcp_tail_events = [e.get("fsm_event") for e in _read_events(self.work_ws)[-2:]]

        self.restore(self.snap_stage3)
        code_stop, cli_stop = cli_json("--workspace", str(self.work_ws), "control", "stop")
        self.assertEqual(code_stop, 0, cli_stop)
        cli_stop_state = _read_json(self.work_ws, "pipeline-state.json")
        cli_stop_leases = _read_json(self.work_ws, "leases.json")["leases"]
        code_resume, cli_resume = cli_json("--workspace", str(self.work_ws), "control", "resume")
        self.assertEqual(code_resume, 0, cli_resume)
        cli_resume_state = _read_json(self.work_ws, "pipeline-state.json")
        cli_tail_events = [e.get("fsm_event") for e in _read_events(self.work_ws)[-2:]]

        self.assertEqual(
            (cli_stop["status"], cli_stop["control_action"], cli_stop["state"], cli_stop["leases_revoked"]),
            (mcp_stop["status"], mcp_stop["control_action"], mcp_stop["state"], mcp_stop["leases_revoked"]),
        )
        self.assertEqual(
            (cli_stop_state["current_state"], cli_stop_state["state_revision"]),
            (mcp_stop_state["current_state"], mcp_stop_state["state_revision"]),
        )
        self.assertEqual(
            {k: v["status"] for k, v in cli_stop_leases.items()},
            {k: v["status"] for k, v in mcp_stop_leases.items()},
        )
        self.assertEqual(
            (cli_resume["status"], cli_resume["control_action"], cli_resume["state"]),
            (mcp_resume["status"], mcp_resume["control_action"], mcp_resume["state"]),
        )
        self.assertEqual(
            (cli_resume_state["current_state"], cli_resume_state["state_revision"]),
            (mcp_resume_state["current_state"], mcp_resume_state["state_revision"]),
        )
        self.assertEqual(cli_tail_events, mcp_tail_events)
        self.assertEqual(cli_tail_events, ["STOPPED", "RESUMED"])

        # --- 2) Stage 2 open APPROVAL stop + resume: MCP vs CLI ---
        mcp_driver = self.restore(self.snap_stage2)
        req_id = open_request(self.work_ws, "approve_tree")["request_id"]
        mcp_s2_stop = mcp_driver.call("architect_runs_control", action="stop")
        mcp_s2_resume = mcp_driver.call("architect_runs_control", action="resume")
        mcp_s2_req = open_request(self.work_ws, "approve_tree")["request_id"]

        self.restore(self.snap_stage2)
        c1, cli_s2_stop = cli_json("--workspace", str(self.work_ws), "control", "stop")
        c2, cli_s2_resume = cli_json("--workspace", str(self.work_ws), "control", "resume")
        self.assertEqual((c1, c2), (0, 0))
        cli_s2_req = open_request(self.work_ws, "approve_tree")["request_id"]
        self.assertEqual(
            (cli_s2_stop["state"], cli_s2_resume["state"], cli_s2_req),
            (mcp_s2_stop["state"], mcp_s2_resume["state"], mcp_s2_req),
        )
        self.assertEqual(cli_s2_req, req_id)

        # --- 3) Finalized page reopen: MCP vs CLI ---
        target_rel = sorted(_page_digests(self.snap_finalized))[0]

        mcp_driver = self.restore(self.snap_finalized)
        (self.work_ws / target_rel).write_bytes((self.work_ws / target_rel).read_bytes() + b"\n<!-- parity -->\n")
        mcp_reopen = mcp_driver.call("architect_runs_control", action="reopen")
        mcp_reopen_state = _read_json(self.work_ws, "pipeline-state.json")
        mcp_repair = _read_json(self.work_ws, "repair-state.json")
        mcp_reopen_ev = _read_events(self.work_ws)[-1]

        self.restore(self.snap_finalized)
        (self.work_ws / target_rel).write_bytes((self.work_ws / target_rel).read_bytes() + b"\n<!-- parity -->\n")
        code_reopen, cli_reopen = cli_json("--workspace", str(self.work_ws), "control", "reopen")
        self.assertEqual(code_reopen, 0, cli_reopen)
        cli_reopen_state = _read_json(self.work_ws, "pipeline-state.json")
        cli_repair = _read_json(self.work_ws, "repair-state.json")
        cli_reopen_ev = _read_events(self.work_ws)[-1]

        self.assertEqual(
            (cli_reopen["status"], cli_reopen["control_action"], cli_reopen["state"], cli_reopen["reopened"], cli_reopen["unaffected"]),
            (mcp_reopen["status"], mcp_reopen["control_action"], mcp_reopen["state"], mcp_reopen["reopened"], mcp_reopen["unaffected"]),
        )
        self.assertEqual(
            (cli_reopen_state["current_state"], cli_reopen_state["state_revision"]),
            (mcp_reopen_state["current_state"], mcp_reopen_state["state_revision"]),
        )
        self.assertEqual(cli_repair["reopened"], mcp_repair["reopened"])
        self.assertEqual(cli_reopen_ev["fsm_event"], mcp_reopen_ev["fsm_event"])
        self.assertEqual(cli_reopen_ev["fsm_event"], "REOPENED")

        # --- 4) S07.3 CLI `control repair` parity with MCP `architect_runs_control(action="repair")` ---
        mcp_driver = self.restore(self.snap_stage3)
        mcp_rep = mcp_driver.call("architect_runs_control", action="repair")
        self.restore(self.snap_stage3)
        code_rep, cli_rep = cli_json("--workspace", str(self.work_ws), "control", "repair")
        self.assertEqual(code_rep, 0, cli_rep)
        self.assertEqual(
            (cli_rep["status"], cli_rep["control_action"], cli_rep["action"]["action"], cli_rep["state"]),
            (mcp_rep["status"], mcp_rep["control_action"], mcp_rep["action"]["action"], mcp_rep["state"]),
        )


def _aaf_tree_signature(root: Path) -> list[tuple[str, str, bytes | None]]:
    """Snapshot every entry under ``.aaf`` without following symlinks or junctions."""
    aaf = root / ".aaf"
    if not os.path.lexists(aaf):
        return []
    if aaf.is_symlink() or getattr(aaf, "is_junction", lambda: False)():
        return [(".aaf", "link", None)]
    if not aaf.is_dir():
        return [(".aaf", "file", aaf.read_bytes())]
    entries: list[tuple[str, str, bytes | None]] = []
    for dirpath, dirnames, filenames in os.walk(aaf, followlinks=False):
        dp = Path(dirpath)
        dirnames.sort()
        for name in list(dirnames):
            path = dp / name
            rel = path.relative_to(aaf).as_posix()
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                entries.append((rel, "link", None))
                dirnames.remove(name)
            else:
                entries.append((rel, "dir", None))
        for name in sorted(filenames):
            path = dp / name
            rel = path.relative_to(aaf).as_posix()
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                entries.append((rel, "link", None))
            else:
                entries.append((rel, "file", path.read_bytes()))
    return entries


def _create_dir_link(link_path: Path, target_dir: Path) -> None:
    """Create an NTFS directory junction on Windows or a directory symlink on POSIX."""
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        os.symlink(target_dir, link_path, target_is_directory=True)


def _remove_dir_link(link_path: Path) -> None:
    if not os.path.lexists(link_path):
        return
    if os.name == "nt" and getattr(link_path, "is_junction", lambda: False)():
        os.rmdir(link_path)
    else:
        link_path.unlink()


class RunLockIntegrityTests(unittest.TestCase):
    """Fail-closed run-lock integrity checks (S02.6, T10)."""

    def test_corrupt_or_tampered_run_lock_fails_closed_without_disk_writes(self) -> None:
        cases: list[tuple[str, bytes]] = [
            ("corrupt_json", b"{bad json"),
            ("empty_file", b""),
            ("bad_utf8", b"\xff\xfe\x00\x80"),
            ("json_list", b"[1, 2, 3]"),
            ("json_null", b"null"),
            ("json_string", b'"not-an-object"'),
            ("missing_pid", json.dumps({"run_id": "r1", "version": 1}).encode("utf-8")),
            ("bool_pid_true", json.dumps({"run_id": "r1", "version": 1, "pid": True}).encode("utf-8")),
            ("bool_pid_false", json.dumps({"run_id": "r1", "version": 1, "pid": False}).encode("utf-8")),
            ("str_pid", json.dumps({"run_id": "r1", "version": 1, "pid": "12345"}).encode("utf-8")),
            ("neg_pid", json.dumps({"run_id": "r1", "version": 1, "pid": -5}).encode("utf-8")),
            ("zero_pid", json.dumps({"run_id": "r1", "version": 1, "pid": 0}).encode("utf-8")),
            ("missing_version", json.dumps({"run_id": "r1", "pid": 999999}).encode("utf-8")),
            ("str_version", json.dumps({"run_id": "r1", "pid": 999999, "version": "abc"}).encode("utf-8")),
            ("list_version", json.dumps({"run_id": "r1", "pid": 999999, "version": [1]}).encode("utf-8")),
            ("bool_version", json.dumps({"run_id": "r1", "pid": 999999, "version": True}).encode("utf-8")),
            ("neg_version", json.dumps({"run_id": "r1", "pid": 999999, "version": -1}).encode("utf-8")),
        ]
        for label, payload in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    ws = Path(tmp).resolve() / "ws"
                    aaf = ws / ".aaf"
                    aaf.mkdir(parents=True)
                    (aaf / "run.lock").write_bytes(payload)
                    before = _aaf_tree_signature(ws)

                    mgr = StateSealManager(ws)
                    with self.assertRaises(StateCorruptError) as load_err:
                        mgr.load_run_lock()
                    self.assertEqual(load_err.exception.code, "ERR-STATE-CORRUPT")

                    with self.assertRaises(StateCorruptError) as acq_err:
                        mgr.acquire_run_lock("run-new")
                    self.assertEqual(acq_err.exception.code, "ERR-STATE-CORRUPT")

                    self.assertEqual(_aaf_tree_signature(ws), before)
                    self.assertFalse((aaf / "locks").exists())

        # Also verify MCP run_start propagates StateCorruptError("ERR-STATE-CORRUPT") without mutating disk.
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve() / "ws"
            aaf = ws / ".aaf"
            aaf.mkdir(parents=True)
            (aaf / "run.lock").write_bytes(b"{corrupt")
            before = _aaf_tree_signature(ws)
            server = ArchitectMcpServer(ws, harness="dsh")
            with self.assertRaises(StateCorruptError) as start_err:
                server.architect_run_start(goal="corrupt lock check")
            self.assertEqual(start_err.exception.code, "ERR-STATE-CORRUPT")
            self.assertEqual(_aaf_tree_signature(ws), before)
            self.assertFalse((aaf / "locks").exists())

    def test_directory_and_link_run_lock_fail_closed_without_disk_writes(self) -> None:
        # 1) Directory at .aaf/run.lock fails closed with zero disk writes (no .bak archive).
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve() / "ws"
            lock_dir = ws / ".aaf" / "run.lock"
            lock_dir.mkdir(parents=True)
            before = _aaf_tree_signature(ws)

            mgr = StateSealManager(ws)
            with self.assertRaises(StateCorruptError) as load_err:
                mgr.load_run_lock()
            self.assertEqual(load_err.exception.code, "ERR-STATE-CORRUPT")
            with self.assertRaises(StateCorruptError) as acq_err:
                mgr.acquire_run_lock("run-dir")
            self.assertEqual(acq_err.exception.code, "ERR-STATE-CORRUPT")
            self.assertEqual(_aaf_tree_signature(ws), before)
            self.assertFalse((ws / ".aaf" / "locks").exists())

        # 2) Regular file occupying .aaf control directory fails closed with zero disk writes.
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve() / "ws"
            ws.mkdir(parents=True)
            (ws / ".aaf").write_text("not a directory", encoding="utf-8")
            before = _aaf_tree_signature(ws)

            mgr = StateSealManager(ws)
            with self.assertRaises(StateCorruptError) as load_err:
                mgr.load_run_lock()
            self.assertEqual(load_err.exception.code, "ERR-STATE-CORRUPT")
            with self.assertRaises(StateCorruptError) as acq_err:
                mgr.acquire_run_lock("run-parent-file")
            self.assertEqual(acq_err.exception.code, "ERR-STATE-CORRUPT")
            self.assertEqual(_aaf_tree_signature(ws), before)

        # 3) NTFS junction (Windows) or symlink (POSIX) at .aaf/run.lock fails closed with zero disk writes.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / "ws"
            (ws / ".aaf").mkdir(parents=True)
            ext_target = base / "external_target"
            ext_target.mkdir()
            lock_link = ws / ".aaf" / "run.lock"
            _create_dir_link(lock_link, ext_target)
            try:
                before = _aaf_tree_signature(ws)
                mgr = StateSealManager(ws)
                with self.assertRaises(StateCorruptError) as load_err:
                    mgr.load_run_lock()
                self.assertEqual(load_err.exception.code, "ERR-STATE-CORRUPT")
                with self.assertRaises(StateCorruptError) as acq_err:
                    mgr.acquire_run_lock("run-link")
                self.assertEqual(acq_err.exception.code, "ERR-STATE-CORRUPT")
                self.assertEqual(_aaf_tree_signature(ws), before)
                self.assertFalse((ws / ".aaf" / "locks").exists())
                self.assertEqual(list(ext_target.iterdir()), [])
            finally:
                _remove_dir_link(lock_link)

        # 4) NTFS junction (Windows) or symlink (POSIX) at .aaf parent directory fails closed with zero disk writes.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ws = base / "ws"
            ws.mkdir(parents=True)
            ext_aaf = base / "external_aaf"
            ext_aaf.mkdir()
            ext_lock = ext_aaf / "run.lock"
            valid_payload = json.dumps({"run_id": "r1", "version": 1, "pid": 999999}).encode("utf-8")
            ext_lock.write_bytes(valid_payload)
            aaf_link = ws / ".aaf"
            _create_dir_link(aaf_link, ext_aaf)
            try:
                before = _aaf_tree_signature(ws)
                mgr = StateSealManager(ws)
                with self.assertRaises(StateCorruptError) as load_err:
                    mgr.load_run_lock()
                self.assertEqual(load_err.exception.code, "ERR-STATE-CORRUPT")
                with self.assertRaises(StateCorruptError) as acq_err:
                    mgr.acquire_run_lock("run-parent-link")
                self.assertEqual(acq_err.exception.code, "ERR-STATE-CORRUPT")
                self.assertEqual(_aaf_tree_signature(ws), before)
                self.assertEqual(ext_lock.read_bytes(), valid_payload)
                self.assertFalse((ext_aaf / "locks").exists())
            finally:
                _remove_dir_link(aaf_link)


if __name__ == "__main__":
    unittest.main()
