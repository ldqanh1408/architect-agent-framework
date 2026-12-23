"""M4-08 (tier T2): the write boundary of a worker, and tampering with a finalized run (journeys GJ-4 and GJ-1 follow-ups)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import SecurityError
from tests.e2e.critic_support import finalized_project
from tests.e2e.host_driver import ToolError
from tests.e2e.test_gj4_interrupt_and_resume import author_worker, complete, drive_to_wave, make_project

ROOT = Path(__file__).resolve().parent.parent


def hook(workspace: Path, tool: str, tool_input: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """The pre-tool-use hook as Claude Code starts it (`hooks/hooks.json`: `--harness claude`): a JSON payload on stdin,
    the exit code and the host's JSON answer out. Without `--harness` the hook falls back to `generic` (P02-25)."""
    payload = {"cwd": str(workspace), "tool_name": tool, "tool_input": tool_input, "agent_id": "worker-1"}
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "architect_runtime.py"),
            "--bootstrap",
            "hook",
            "pre-tool-use",
            "--harness",
            "claude",
        ],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=workspace,
        timeout=180,
        env=dict(os.environ),
    )
    return proc.returncode, json.loads(proc.stdout.splitlines()[-1])


def _decision(verdict: dict[str, Any]) -> str | None:
    return (verdict.get("hookSpecificOutput") or {}).get("permissionDecision")


class WriteBoundaryJourneyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.driver, cls.action = drive_to_wave(make_project(cls._tmp.name))
        cls.project = cls.driver.project
        cls.page = cls.action["details"]["input"]["pages"][0]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_a_worker_whose_output_names_a_path_outside_its_scope_is_refused_and_nothing_is_written(self) -> None:
        before = sorted(p.relative_to(self.project).as_posix() for p in (self.project / "architecture").rglob("*"))
        for stray in ("src/evil.py", "sdd-workspace.yml", ".aaf/leases.json"):
            action = self.driver.call("architect_run_step")["action"]  # a refused call burns its single-use lease
            lease = action["lease"]
            with self.subTest(stray), self.assertRaises(ToolError) as refused:
                self.driver.call(
                    "architect_job_complete",
                    job_id=action["job_id"],
                    agent_id=lease["agent_id"],
                    payload=None,
                    pages={self.page: "# ok\n", stray: "overwritten"},
                    lease_token=lease,
                )
            self.assertIn("ERR-UNAUTHORIZED-WRITE", refused.exception.message)
            self.assertFalse((self.project / "src" / "evil.py").exists())
            self.assertFalse(
                (self.project / self.page).exists(), "the in-scope page of a refused batch is not written either"
            )
        self.assertEqual(
            before, sorted(p.relative_to(self.project).as_posix() for p in (self.project / "architecture").rglob("*"))
        )

    def test_the_hook_denies_the_out_of_scope_write_and_allows_the_job_page(self) -> None:
        job_folder = next((self.project / ".aaf" / "jobs").glob("*/task_envelope.json"), None)
        self.assertIsNotNone(job_folder, "the server wrote a task envelope for the leased wave job")
        # Claude Code's shape (hook_protocol.serialise, P02-25): deny is exit 2 with hookSpecificOutput, allow is exit 0, {}.
        code, verdict = hook(self.project, "Write", {"file_path": str(self.project / "src" / "evil.py")})
        self.assertEqual((code, _decision(verdict)), (2, "deny"), verdict)
        self.assertIn("Recovery:", verdict["hookSpecificOutput"]["permissionDecisionReason"])
        for protected in (".aaf/leases.json", ".aaf/run_fsm_state.json", ".aaf/completion-receipt.json"):
            code, verdict = hook(self.project, "Write", {"file_path": protected})
            self.assertEqual((code, _decision(verdict)), (2, "deny"), protected)
        code, verdict = hook(self.project, "Bash", {"command": "echo x > ../outside.txt"})
        self.assertEqual((code, _decision(verdict)), (2, "deny"), verdict)
        code, verdict = hook(self.project, "Write", {"file_path": str(self.project / self.page)})
        self.assertEqual((code, verdict), (0, {}), verdict)
        self.assertFalse((self.project / "src" / "evil.py").exists(), "the hook only judges; it writes nothing")


class AuditWriteScopesTests(unittest.TestCase):
    def test_the_wave_audit_flags_a_worker_that_wrote_outside_every_declared_scope(self) -> None:
        from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "architecture").mkdir()
            service = Stage3WaveAuthoringService(
                root, lease_mgr=LeaseManager(KeyProvider.get_run_key()), max_parallel=2
            )
            node_a = {"path": "architecture/index.md", "owner_skill": "system-architect-agent", "page_class": "overview", "source": "skeleton"}
            node_b = {"path": "architecture/00-plan/source-manifest.md", "owner_skill": "system-architect-agent", "page_class": "governance_record", "source": "skeleton"}
            jobs = service.prepare_wave("run", "batch_0", [node_a, node_b])
            before = service.snapshot_workspace()
            (root / "architecture" / "index.md").write_text("page a", encoding="utf-8")
            service.audit_write_scopes(jobs, before)  # a page inside the scope is fine
            (root / "src").mkdir()
            (root / "src" / "backdoor.py").write_text("evil", encoding="utf-8")
            (root / "architecture" / "index.md").unlink()
            with self.assertRaises(SecurityError) as ctx:
                service.audit_write_scopes(jobs, before)
            self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
            self.assertIn("src/backdoor.py", str(ctx.exception))
            self.assertTrue((root / "src" / "backdoor.py").exists(), "the audit reports; it does not hide the evidence")


class ReceiptTamperJourneyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.driver, cls.project = finalized_project()

    def service(self) -> Stage4VerificationService:
        return Stage4VerificationService(
            self.project, key_provider=self.driver.server.key_provider
        )

    def tampered(self, path: Path, change: Any) -> dict[str, Any]:
        original = path.read_bytes()
        try:
            path.write_bytes(change(original))
            return self.service().verify_completion_receipt()
        finally:
            path.write_bytes(original)

    def test_the_untouched_run_verifies(self) -> None:
        report = self.service().verify_completion_receipt()
        self.assertEqual(report["status"], "VERIFIED")
        self.assertTrue((self.project / ".aaf" / "completion-receipt.json").is_file())

    def test_a_changed_page_the_plan_the_ledger_or_the_lineage_is_a_stale_gate_naming_what_changed(self) -> None:
        page_path = sorted((self.project / "architecture").rglob("*.md"))[0]
        cases = {
            page_path: b"\nedited after finalize\n",
            self.project / ".aaf" / "tree-preview.json": None,
            self.project / ".aaf" / "canonical-architecture-ledger.json": None,
            self.project / ".aaf" / "reviews" / "critic-lineage.json": None,
        }
        for path, suffix in cases.items():
            with self.subTest(path.name):
                change = (
                    (lambda raw, s=suffix: raw + s) if suffix else (lambda raw: raw.replace(b"{", b'{"tamper": 1,', 1))
                )
                report = self.tampered(path, change)
                self.assertEqual(report["status"], "STALE_GATE", report)
                self.assertTrue(report["changed"], "the report names the covered evidence that changed")
        self.assertEqual(
            self.service().verify_completion_receipt()["status"], "VERIFIED", "restored bytes verify again"
        )

    def test_a_changed_receipt_or_a_forged_signature_is_an_invalid_signature(self) -> None:
        path = self.project / ".aaf" / "completion-receipt.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        for field, value in (("actor", "human:someone-else"), ("verified_pages", 1), ("hmac_signature", "0" * 64)):
            with self.subTest(field):
                path.write_text(json.dumps({**original, field: value}), encoding="utf-8")
                self.assertEqual(self.service().verify_completion_receipt()["status"], "INVALID_SIGNATURE")
        path.write_text(json.dumps(original), encoding="utf-8")
        self.assertEqual(self.service().verify_completion_receipt()["status"], "VERIFIED")


class RepairAfterTamperTests(unittest.TestCase):
    def test_after_a_page_is_tampered_with_repair_reopens_only_that_page_and_the_receipt_is_not_reissued_by_the_reopen(
        self,
    ) -> None:
        driver, project = finalized_project()
        pages = sorted((project / "architecture").rglob("*.md"))
        target = pages[len(pages) // 2]
        rel = target.relative_to(project).as_posix()
        others = {p: p.read_bytes() for p in pages if p != target}
        old_receipt = (project / ".aaf" / "completion-receipt.json").read_bytes()
        target.write_bytes(target.read_bytes() + b"\ntampered\n")

        report = driver.call("architect_runs_control", action="reopen")
        self.assertEqual((report["reopened"], report["state"]), ([rel], "STAGE3_WAVE_AUTHORING"))
        self.assertEqual(list(report["pages"]), [rel])
        step = driver.call("architect_run_step")["action"]
        self.assertEqual(step["details"]["input"]["pages"], [rel], "only the tampered page is owed")
        self.assertEqual({p: p.read_bytes() for p in others}, others, "the other pages are untouched")
        self.assertEqual((project / ".aaf" / "completion-receipt.json").read_bytes(), old_receipt)
        with self.assertRaises(ToolError):
            driver.call("architect_run_finalize")  # the run is not final while the page is reopened
        self.assertIn(
            "STALE_GATE",
            Stage4VerificationService(
                project, key_provider=driver.server.key_provider
            ).verify_completion_receipt()["status"],
        )
        _ = (author_worker, complete)  # the re-authoring path itself is covered by tests/test_repair_impact.py


if __name__ == "__main__":
    unittest.main()
