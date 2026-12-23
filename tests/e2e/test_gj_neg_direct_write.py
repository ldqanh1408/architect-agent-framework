"""GJ-NEG-13: Direct page writes during a run — hook run guard, audit block, editor-edit resume & re-check (P06-41, SPEC_05 S05.6, SPEC_11 S11.3, SPEC_22 S22.4)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.change.recompute import verify_receipt
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.kernel.atomic_commit import _IDEMPOTENCY_REGISTRY
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.workspace_layout import layout_for
from architect_framework.interfaces import hook_protocol as hp
from architect_framework.interfaces.bootstrap import run_key_store_for
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, author_worker
from tests.test_error_words import s185_violations
from tests.test_hook_protocol import claude_call, denial, hook, one_json

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE = "rest_backend"
PLAIN_GUARD_MSG = "A run is writing these pages. Wait for it, or say *stop*."
RESUME_KEEP_PHRASE = "say resume to keep your edits; they are checked again before the run ends"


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
    snap_stage3 = base / "snap_stage3"

    materialize(SAMPLE, work_ws)
    KeyProvider.install(run_key_store_for(work_ws).durable_run_key())
    contexts = scripted_contexts(next(p for p in load_corpus() if p.id == SAMPLE))
    workers = {**WORKERS, "wave": author_worker, "review": critic_worker()}

    driver = HostDriver(
        work_ws,
        workers=workers,
        answers={"approve_tree": "approve", "contexts": contexts},
        host_shape="one_call",
        harness="dsh",
    )
    driver.drive(goal="document this project", max_steps=25, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
    step2 = driver.call("architect_run_step")
    assert step2["state"] == "STAGE2_AWAITING_TREE_APPROVAL"
    driver.respond(step2["action"])

    # Author first half of planned pages in Wave 1, then open Wave 2 with an active wave baseline.
    first_wave = driver.call("architect_run_step")
    assert first_wave["state"] == "STAGE3_WAVE_AUTHORING"
    assert first_wave["action"]["action"] == "DISPATCH"
    all_pages = list(first_wave["action"]["details"]["input"]["pages"])
    assert len(all_pages) >= 2, f"expected >=2 planned pages, got {all_pages}"
    half = max(1, len(all_pages) // 2)
    wave1_pages = all_pages[:half]
    full = author_worker(first_wave["action"], work_ws)
    partial = {p: full.pages[p] for p in wave1_pages}
    driver.call(
        "architect_job_complete",
        job_id=first_wave["action"]["job_id"],
        agent_id=first_wave["action"]["target_agent"],
        pages=partial,
        payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(partial)},
        lease_token=first_wave["action"]["lease"],
    )
    second_wave = driver.call("architect_run_step")
    assert second_wave["state"] == "STAGE3_WAVE_AUTHORING"
    assert second_wave["action"]["action"] == "DISPATCH"
    _copy_workspace(work_ws, snap_stage3)

    _MODULE_CACHE.update(
        {
            "tmp": tmp,
            "work_ws": work_ws,
            "snap_stage3": snap_stage3,
            "wave1_pages": wave1_pages,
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


class DirectWriteGuardJourneyTests(unittest.TestCase):
    work_ws: Path
    snap_stage3: Path
    wave1_pages: list[str]
    workers: dict[str, Any]
    contexts: str

    @classmethod
    def setUpClass(cls) -> None:
        setUpModule()
        cls.work_ws = _MODULE_CACHE["work_ws"]
        cls.snap_stage3 = _MODULE_CACHE["snap_stage3"]
        cls.wave1_pages = list(_MODULE_CACHE["wave1_pages"])
        cls.workers = _MODULE_CACHE["workers"]
        cls.contexts = _MODULE_CACHE["contexts"]

    def _restore(self, *, host_shape: str, harness: str) -> HostDriver:
        _copy_workspace(self.snap_stage3, self.work_ws)
        ws_key = str(self.work_ws.resolve())
        for key in [k for k in _IDEMPOTENCY_REGISTRY if k[0] == ws_key]:
            _IDEMPOTENCY_REGISTRY.pop(key, None)
        KeyProvider.install(run_key_store_for(self.work_ws).durable_run_key())
        return HostDriver(
            self.work_ws,
            workers=self.workers,
            answers={"approve_tree": "approve", "contexts": self.contexts},
            host_shape=host_shape,
            harness=harness,
        )

    def _leader_write_hook(self, harness: str, rel_page: str) -> tuple[str, str, str]:
        if harness == "dsh":
            payload = {
                "name": "write",
                "arguments": {"path": rel_page},
                "sessionId": "dsh-leader",
                "cwd": str(self.work_ws),
                "agent": {"id": "leader-1"},
            }
            done = hook("pre-tool-use", "dsh", payload, self.work_ws)
            self.assertEqual(done.returncode, 0, done.stderr)
            doc = one_json(done)
            return str(doc.get("decision") or ""), str(doc.get("policy_id") or ""), str(doc.get("reason") or "")
        done = hook("pre-tool-use", "claude", claude_call(self.work_ws, "Write", {"file_path": rel_page}), self.work_ws)
        reason = denial(done)
        if reason:
            self.assertEqual(done.returncode, 2)
            policy = "POL-RUN-GUARD" if "POL-RUN-GUARD" in reason else ""
            return "deny", policy, reason
        self.assertEqual(done.returncode, 0)
        return "allow", "", ""

    def _run_gj_neg_13_leg(self, *, host_shape: str, harness: str) -> str:
        target_page = self.wave1_pages[0]
        driver = self._restore(host_shape=host_shape, harness=harness)
        page_file = self.work_ws / target_page
        original_text = page_file.read_text(encoding="utf-8")

        # AC1: leader write during Stage 3 is denied with POL-RUN-GUARD and plain S05.6 message; file untouched.
        decision, policy, reason = self._leader_write_hook(harness, target_page)
        self.assertEqual((decision, policy), ("deny", "POL-RUN-GUARD"))
        self.assertIn(PLAIN_GUARD_MSG, reason)
        rel_tail = target_page.split("/", 1)[1]
        for variant in (
            f"ARCHITECTURE\\{rel_tail.replace('/', '\\')}",
            f"{self.work_ws}\\Architecture\\{rel_tail.replace('/', '\\')}",
            f"docs/../{target_page}",
        ):
            v_dec, v_pol, v_reason = self._leader_write_hook(harness, variant)
            self.assertEqual((v_dec, v_pol), ("deny", "POL-RUN-GUARD"), (harness, variant, v_reason))
            self.assertIn(PLAIN_GUARD_MSG, v_reason)
        self.assertEqual(page_file.read_text(encoding="utf-8"), original_text)

        # AC2: editor write outside any hook is caught by the audit layer, naming the file in plain user_view.
        editor_note = "\nEditor clarification note preserved across resume.\n"
        edited_text = original_text.replace("## 2. Scope", f"{editor_note}\n## 2. Scope", 1)
        self.assertNotEqual(edited_text, original_text)
        page_file.write_text(edited_text, encoding="utf-8")

        blocked = driver.call("architect_run_step")
        self.assertEqual(
            (blocked["status"], blocked["state"], blocked["code"]),
            ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-UNAUTHORIZED-WRITE"),
        )
        self.assertIn(target_page, blocked["blocked_reason"])
        view = blocked["user_view"]
        self.assertEqual(view["files"], [target_page])
        self.assertIn(target_page, view["progress"])
        self.assertIn(RESUME_KEEP_PHRASE, view["next"].lower())
        self.assertTrue(view["next"].endswith(" (code: ERR-UNAUTHORIZED-WRITE)"))
        self.assertEqual(s185_violations(view["headline"]), [])
        self.assertEqual(s185_violations(view["progress"]), [])
        self.assertEqual(s185_violations(view["next"], allow_trailing_code="ERR-UNAUTHORIZED-WRITE"), [])
        self.assertNotIn(".aaf", json.dumps(view))

        # AC3: resume keeps the editor's edit, records a person revision, and Stage 3 does not overwrite it.
        resumed = driver.call("architect_runs_control", action="resume")
        self.assertEqual((resumed["status"], resumed["state"]), ("SUCCESS", "STAGE3_WAVE_AUTHORING"))
        self.assertEqual(page_file.read_text(encoding="utf-8"), edited_text)
        head = RevisionStore(layout_for(self.work_ws)).head(target_page)
        self.assertIsNotNone(head)
        assert head is not None
        self.assertEqual(head.actor, "person")
        self.assertEqual(head.content_digest, digest_of(edited_text))

        # Finish remaining Stage 3 pages, ensuring target_page is never re-dispatched or overwritten.
        for _ in range(20):
            st = driver.call("architect_run_step")
            if st["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            act = st["action"]
            self.assertEqual(act["action"], "DISPATCH")
            self.assertNotIn(target_page, act["details"]["input"]["pages"])
            driver.run_worker(act)

        self.assertEqual(driver.server.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")
        # AC1 also holds in Stage 4 before finalization.
        s4_dec, s4_pol, s4_reason = self._leader_write_hook(harness, target_page)
        self.assertEqual((s4_dec, s4_pol), ("deny", "POL-RUN-GUARD"))
        self.assertIn(PLAIN_GUARD_MSG, s4_reason)

        # Stage 4 critic re-checks every page (including the kept editor edit) and finalizes cleanly.
        final = finalize_after_critic(driver)
        self.assertEqual(final["state"], "FINALIZED_DONE")
        self.assertEqual(page_file.read_text(encoding="utf-8"), edited_text)
        verified = verify_receipt(
            self.work_ws,
            contracts_repo=driver.server.contracts_repo,
            key_provider=driver.server.key_provider,
        )
        self.assertEqual(verified["verdict"], "VERIFIED")

        # AC4: once the run is finalized (no longer active), POL-RUN-GUARD does NOT deny.
        post_dec, post_pol, _ = self._leader_write_hook(harness, target_page)
        self.assertEqual((post_dec, post_pol), ("allow", ""))
        return str(verified["verdict"])

    def test_gj_neg_13_dsh_one_call_leader_denied_editor_blocked_and_resume_rechecked(self) -> None:
        """AC1-AC4: GJ-NEG-13 end-to-end on DSH (one_call) harness shape."""
        verdict = self._run_gj_neg_13_leg(host_shape="one_call", harness="dsh")
        self.assertEqual(verdict, "VERIFIED")

    def test_gj_neg_13_claude_per_job_leader_denied_editor_blocked_and_resume_rechecked(self) -> None:
        """AC1-AC4: GJ-NEG-13 end-to-end on Claude Code (per_job) harness shape."""
        verdict = self._run_gj_neg_13_leg(host_shape="per_job", harness="claude")
        self.assertEqual(verdict, "VERIFIED")

    def test_gj_neg_13_invalid_editor_edit_fails_stage4_recheck(self) -> None:
        """AC3: an invalid editor edit kept on resume is genuinely re-checked and fails Stage 4 verification."""
        target_page = self.wave1_pages[0]
        driver = self._restore(host_shape="per_job", harness="claude")
        page_file = self.work_ws / target_page
        broken_text = f"# {target_page}\n\n<PLACEHOLDER>\nBroken editor draft missing required sections.\n"
        page_file.write_text(broken_text, encoding="utf-8")

        blocked = driver.call("architect_run_step")
        self.assertEqual((blocked["status"], blocked["code"]), ("BLOCKED", "ERR-UNAUTHORIZED-WRITE"))
        self.assertIn(target_page, blocked["user_view"]["files"])

        resumed = driver.call("architect_runs_control", action="resume")
        self.assertEqual((resumed["status"], resumed["state"]), ("SUCCESS", "STAGE3_WAVE_AUTHORING"))
        self.assertEqual(page_file.read_text(encoding="utf-8"), broken_text)

        for _ in range(20):
            st = driver.call("architect_run_step")
            if st["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            driver.run_worker(st["action"])

        self.assertEqual(driver.server.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")
        stage4_step = driver.call("architect_run_step")
        self.assertEqual(page_file.read_text(encoding="utf-8"), broken_text)
        stage_out = stage4_step.get("stage_output") or {}
        self.assertEqual(stage_out.get("status"), "VERIFICATION_FAILED")
        self.assertNotEqual(driver.server.fsm.current_state, "FINALIZED_DONE")
        self.assertFalse((self.work_ws / ".aaf" / "completion-receipt.json").exists())

    def test_marker_none_no_hook_deny_and_audit_blocks(self) -> None:
        """AC5: with marker kind 'none' (generic), hook does not POL-RUN-GUARD deny, audit catches the write, and doctor says so."""
        target_page = self.wave1_pages[0]
        driver = self._restore(host_shape="per_job", harness="claude")
        self.assertEqual(hp.marker_kind("generic", REPO_ROOT), "none")

        # Hook with generic descriptor does NOT issue POL-RUN-GUARD deny.
        payload = {"tool_name": "Write", "tool_input": {"file_path": target_page}, "cwd": str(self.work_ws)}
        done = hook("pre-tool-use", "generic", payload, self.work_ws)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("POL-RUN-GUARD", done.stdout)

        # Direct write on disk is still caught by the audit layer, blocking with ERR-UNAUTHORIZED-WRITE naming the file.
        page_file = self.work_ws / target_page
        page_file.write_text(page_file.read_text(encoding="utf-8") + "\nDirect generic-host edit.\n", encoding="utf-8")
        blocked = driver.call("architect_run_step")
        self.assertEqual(
            (blocked["status"], blocked["state"], blocked["code"]),
            ("BLOCKED", "BLOCKED_NEEDS_HUMAN", "ERR-UNAUTHORIZED-WRITE"),
        )
        self.assertIn(target_page, blocked["blocked_reason"])
        self.assertEqual(blocked["user_view"]["files"], [target_page])
        self.assertIn(RESUME_KEEP_PHRASE, blocked["user_view"]["next"].lower())

        # Doctor under generic harness reports helper identity lease-only and audit fallback.
        generic_server = ArchitectMcpServer(self.work_ws, contracts_dir=REPO_ROOT / "contracts", harness="generic")
        doc = generic_server.architect_doctor()
        self.assertEqual(doc["run_guard"]["marker_kind"], "none")
        self.assertFalse(doc["run_guard"]["guard_active"])
        self.assertEqual(doc["run_guard"]["helper_identity"], "lease only")
        self.assertTrue(any("helper identity: lease only" in line.lower() for line in doc["lines"]), doc["lines"])


if __name__ == "__main__":
    unittest.main()
