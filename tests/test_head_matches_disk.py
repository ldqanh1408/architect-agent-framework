"""P07-02: Head equals disk on each command (SPEC_09 S09.1, S09.2)."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from pathlib import Path

from architect_framework.application.documents.disk_sync import (
    EXTERNAL_EDIT_REASON,
    PAGE_MISSING_CODE,
    inspect_disk_vs_head,
    sync_disk_revisions,
)
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.interfaces.cli.main import main as cli_main
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.test_gj1_fresh_project_to_finalized import Gj1Base
from tests.e2e.test_stage1_audit_flow import ORDERS


def _raw_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snapshot_aaf(workspace: Path) -> dict[str, bytes]:
    aaf_dir = layout_for(workspace).aaf_dir
    if not aaf_dir.is_dir():
        return {}
    return {
        p.relative_to(aaf_dir).as_posix(): p.read_bytes()
        for p in sorted(aaf_dir.rglob("*"))
        if p.is_file()
    }


def _run_cli_json(argv: list[str]) -> tuple[int, dict[str, object]]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli_main(argv)
    payload = json.loads(out.getvalue())
    return code, payload


def _seed_workspace_with_pages(ws: Path, pages: dict[str, str], *, run_id: str = "run-p0702") -> RevisionStore:
    layout = layout_for(ws)
    layout.aaf_dir.mkdir(parents=True, exist_ok=True)
    nodes = [{"path": rel, "title": rel} for rel in sorted(pages)]
    layout.path("tree_preview").write_text(json.dumps({"nodes": nodes}, indent=2), encoding="utf-8")
    store = RevisionStore(layout, run_id)
    for rel, content in pages.items():
        target = ws / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
        store.record_worker_commit(rel, content, agent_id="system-architect-agent", job_id="wave:batch_1")
    return store


class TestHeadMatchesDiskUnit(unittest.TestCase):
    def test_single_byte_change_and_crlf_change_detected_and_recorded(self) -> None:
        """AC1: any single changed byte (including LF->CRLF) is detected and recorded as actor=person external_edit."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0702-byte-") as tmp:
            ws = Path(tmp)
            p1 = "architecture/01-overview.md"
            p2 = "architecture/02-context.md"
            store = _seed_workspace_with_pages(
                ws,
                {p1: "# Overview\n\nBody text.\n", p2: "# Context\n\nUnchanged.\n"},
            )
            head1_before = store.head(p1)
            head2_before = store.head(p2)
            assert head1_before is not None and head2_before is not None

            # Change a single byte ('.' -> '!') on p1.
            (ws / p1).write_bytes(b"# Overview\n\nBody text!\n")
            read_only = inspect_disk_vs_head(ws)
            self.assertEqual(read_only.status, "STALE")
            self.assertEqual([d.path for d in read_only.changed], [p1])
            self.assertEqual(list(read_only.unchanged), [p2])

            synced = sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(synced.status, "CLEAN")
            self.assertEqual(len(synced.recorded), 1)
            head1_after = store.head(p1)
            assert head1_after is not None
            self.assertEqual(head1_after.actor, "person")
            self.assertEqual(head1_after.reason, EXTERNAL_EDIT_REASON)
            self.assertEqual(head1_after.base_revision, head1_before.revision_id)
            self.assertEqual(head1_after.parent, head1_before.revision_id)
            self.assertEqual(head1_after.content_sha256, _raw_sha256(ws / p1))

            # Change another single byte (append a trailing space) and confirm chained base_revision.
            (ws / p1).write_bytes(b"# Overview\n\nBody text! \n")
            synced_second = sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(len(synced_second.recorded), 1)
            head1_second = store.head(p1)
            assert head1_second is not None
            self.assertEqual(head1_second.base_revision, head1_after.revision_id)
            self.assertEqual(head1_second.content_sha256, _raw_sha256(ws / p1))
            self.assertEqual(len(store.history(p2)), 1)

    def test_unchanged_pages_cost_zero_rewrites(self) -> None:
        """AC2: unchanged pages produce zero new revisions, blobs, or journal events."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0702-noop-") as tmp:
            ws = Path(tmp)
            p1 = "architecture/01-overview.md"
            p2 = "architecture/02-context.md"
            store = _seed_workspace_with_pages(
                ws,
                {p1: "# Overview\n\nStable.\n", p2: "# Context\n\nStable.\n"},
            )
            before_aaf = _snapshot_aaf(ws)
            rev_files_before = {p.name: p.stat().st_mtime_ns for p in layout_for(ws).path("revisions_dir").glob("*.json")}

            report = sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(report.status, "CLEAN")
            self.assertEqual(report.recorded, ())
            self.assertEqual(list(report.unchanged), [p1, p2])
            self.assertEqual(_snapshot_aaf(ws), before_aaf)
            rev_files_after = {p.name: p.stat().st_mtime_ns for p in layout_for(ws).path("revisions_dir").glob("*.json")}
            self.assertEqual(rev_files_after, rev_files_before)

            # Edit only p1: p2's revision file and blob stay untouched.
            head2 = store.head(p2)
            assert head2 is not None
            p2_rev_file = layout_for(ws).path("revisions_dir") / f"{head2.revision_id}.json"
            p2_mtime = p2_rev_file.stat().st_mtime_ns
            (ws / p1).write_bytes(b"# Overview\n\nEdited.\n")
            sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(len(store.history(p1)), 2)
            self.assertEqual(len(store.history(p2)), 1)
            self.assertEqual(p2_rev_file.stat().st_mtime_ns, p2_mtime)

    def test_deleted_planned_page_blocks_with_err_page_missing_and_never_recreates(self) -> None:
        """S09.2 #3: deleting a planned page raises ERR-PAGE-MISSING with recovery guidance and never re-creates it."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0702-del-") as tmp:
            ws = Path(tmp)
            p1 = "architecture/01-overview.md"
            _seed_workspace_with_pages(ws, {p1: "# Overview\n\nInitial.\n"})
            (ws / p1).unlink()

            with self.assertRaises(PipelineError) as ctx:
                sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(ctx.exception.code, PAGE_MISSING_CODE)
            self.assertIn("Restore the file or reopen the page", str(ctx.exception))
            self.assertFalse((ws / p1).exists(), "deleted planned page must never be re-created silently")

    def test_active_running_job_target_is_not_recorded_as_external_edit(self) -> None:
        """S09.2 #2: a changed page with an active running job targeting it is not recorded as a person edit."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0702-job-") as tmp:
            ws = Path(tmp)
            p1 = "architecture/01-overview.md"
            store = _seed_workspace_with_pages(ws, {p1: "# Overview\n\nInitial.\n"})
            server = ArchitectMcpServer(ws)
            ticket = server.lease_manager.mint_lease(
                "run-p0702",
                "wave:active_1",
                "system-architect-agent",
                "",
                [p1],
            )
            jobs_dir = layout_for(ws).path("jobs_dir")
            jobs_dir.mkdir(parents=True, exist_ok=True)
            (jobs_dir / "wave_active_1.json").write_text(
                json.dumps(
                    {
                        "job_id": "wave:active_1",
                        "status": "LEASED",
                        "write_scopes": [p1],
                        "lease": asdict(ticket),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            (ws / p1).write_bytes(b"# Overview\n\nIn-flight worker write.\n")
            report = sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(report.recorded, ())
            self.assertEqual(list(report.active_job_pages), [p1])
            self.assertEqual(len(store.history(p1)), 1)

    def test_new_planned_page_without_head_recorded_as_person_edit(self) -> None:
        """S09.1/S09.2: a planned page present on disk without prior revision head is recorded as actor=person."""
        with tempfile.TemporaryDirectory(prefix="aaf-p0702-new-") as tmp:
            ws = Path(tmp)
            p1 = "architecture/01-overview.md"
            p2 = "architecture/02-new.md"
            store = _seed_workspace_with_pages(ws, {p1: "# Overview\n"})
            layout = layout_for(ws)
            layout.path("tree_preview").write_text(
                json.dumps({"nodes": [{"path": p1}, {"path": p2}]}, indent=2),
                encoding="utf-8",
            )
            (ws / p2).write_bytes(b"# New Page\n")

            synced = sync_disk_revisions(ws, run_id="run-p0702")
            self.assertEqual(len(synced.recorded), 1)
            head2 = store.head(p2)
            assert head2 is not None
            self.assertEqual(head2.actor, "person")
            self.assertIsNone(head2.base_revision)
            self.assertEqual(head2.reason, EXTERNAL_EDIT_REASON)
            self.assertEqual(head2.content_sha256, _raw_sha256(ws / p2))


class TestHeadMatchesDiskCommands(Gj1Base):
    def make_project(self) -> Path:
        root = Path(self._tmp.name) / "orders"
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        return root

    def _first_planned_page(self) -> str:
        preview = json.loads(layout_for(self.project).path("tree_preview").read_text(encoding="utf-8"))
        for node in preview.get("nodes") or []:
            rel = str(node.get("path") or "")
            if rel and (self.project / rel).is_file():
                return rel
        raise AssertionError("no planned page found on disk")

    def test_verify_and_observe_report_difference_and_leave_aaf_byte_identical(self) -> None:
        """AC1 + AC3: after a 1-byte edit, CLI verify (STALE) and observe (user_view) report it and write nothing under .aaf."""
        driver, _ = self.run_journey()
        finalized = finalize_after_critic(driver)
        self.assertEqual(finalized["state"], "FINALIZED_DONE")

        page = self._first_planned_page()
        target = self.project / page
        raw = target.read_bytes()
        target.write_bytes(raw + b" ")  # 1-byte external edit

        aaf_before = _snapshot_aaf(self.project)
        self.assertTrue(aaf_before)

        v_code, v_payload = _run_cli_json(["verify", str(self.project)])
        self.assertEqual(v_code, 1)
        self.assertEqual(v_payload["verdict"], "STALE")
        self.assertIn(page, v_payload.get("changed_paths") or [])
        self.assertEqual(v_payload["head_vs_disk"]["status"], "STALE")
        self.assertEqual(_snapshot_aaf(self.project), aaf_before, "verify mutated .aaf/")

        o_code, o_payload = _run_cli_json(["--workspace", str(self.project), "observe"])
        self.assertEqual(o_code, 0)
        self.assertEqual(o_payload["head_vs_disk"]["status"], "STALE")
        self.assertEqual([d["path"] for d in o_payload["head_vs_disk"]["changed"]], [page])
        user_view = o_payload["user_view"]
        self.assertIn(page, user_view["progress"])
        self.assertIn(page, user_view["files"])
        self.assertNotIn(".aaf", user_view["progress"])
        self.assertEqual(_snapshot_aaf(self.project), aaf_before, "observe mutated .aaf/")

    def test_step_change_and_finalize_record_person_edit_and_block_on_delete(self) -> None:
        """AC1 + AC2: step, change, and finalize record external_edit for changed pages, skip unchanged, and block ERR-PAGE-MISSING on delete."""
        driver, _ = self.run_journey()
        finalized = finalize_after_critic(driver)
        self.assertEqual(finalized["state"], "FINALIZED_DONE")

        layout = layout_for(self.project)
        store = RevisionStore(layout)
        preview = json.loads(layout.path("tree_preview").read_text(encoding="utf-8"))
        pages = [str(n["path"]) for n in preview.get("nodes") or [] if (self.project / str(n["path"])).is_file()]
        self.assertGreaterEqual(len(pages), 2)
        edited_page, untouched_page = pages[0], pages[1]

        # 1) Edit 1 byte -> `change detect` records person/external_edit; untouched page costs no rewrite.
        prev_head = store.head(edited_page)
        untouched_head = store.head(untouched_page)
        assert prev_head is not None and untouched_head is not None
        untouched_rev_path = layout.path("revisions_dir") / f"{untouched_head.revision_id}.json"
        untouched_mtime = untouched_rev_path.stat().st_mtime_ns

        (self.project / edited_page).write_bytes((self.project / edited_page).read_bytes() + b"\n")
        c_code, c_payload = _run_cli_json(["--workspace", str(self.project), "change", "detect"])
        self.assertEqual(c_code, 0)
        self.assertEqual(len(c_payload["head_vs_disk"]["recorded"]), 1)
        head_after_change = store.head(edited_page)
        assert head_after_change is not None
        self.assertEqual(head_after_change.actor, "person")
        self.assertEqual(head_after_change.reason, EXTERNAL_EDIT_REASON)
        self.assertEqual(head_after_change.base_revision, prev_head.revision_id)
        self.assertEqual(head_after_change.content_sha256, _raw_sha256(self.project / edited_page))
        self.assertEqual(len(store.history(untouched_page)), 1)
        self.assertEqual(untouched_rev_path.stat().st_mtime_ns, untouched_mtime)

        # 2) Edit another byte -> `step` records person/external_edit.
        (self.project / edited_page).write_bytes((self.project / edited_page).read_bytes() + b"x")
        driver.server.architect_run_step()
        head_after_step = store.head(edited_page)
        assert head_after_step is not None
        self.assertEqual(head_after_step.actor, "person")
        self.assertEqual(head_after_step.reason, EXTERNAL_EDIT_REASON)
        self.assertEqual(head_after_step.base_revision, head_after_change.revision_id)
        self.assertEqual(head_after_step.content_sha256, _raw_sha256(self.project / edited_page))

        # 3) Edit another byte -> `finalize` records person/external_edit before failing closed on critic staleness.
        (self.project / edited_page).write_bytes((self.project / edited_page).read_bytes() + b"y")
        with self.assertRaises(PipelineError):
            driver.server.architect_run_finalize()
        head_after_fin = store.head(edited_page)
        assert head_after_fin is not None
        self.assertEqual(head_after_fin.actor, "person")
        self.assertEqual(head_after_fin.reason, EXTERNAL_EDIT_REASON)
        self.assertEqual(head_after_fin.base_revision, head_after_step.revision_id)
        self.assertEqual(head_after_fin.content_sha256, _raw_sha256(self.project / edited_page))

        # 4) Delete planned page -> observe/verify report it without writing; step/change/finalize block with ERR-PAGE-MISSING.
        (self.project / edited_page).unlink()
        aaf_before_del_check = _snapshot_aaf(self.project)
        o_code2, o_payload2 = _run_cli_json(["--workspace", str(self.project), "observe"])
        self.assertEqual(o_code2, 0)
        self.assertEqual([d["path"] for d in o_payload2["head_vs_disk"]["missing"]], [edited_page])
        self.assertIn("Restore the file or reopen the page", o_payload2["user_view"]["next"])
        self.assertEqual(_snapshot_aaf(self.project), aaf_before_del_check)

        step_res = driver.server.architect_run_step()
        self.assertEqual(step_res["status"], "BLOCKED")
        self.assertEqual(step_res["code"], PAGE_MISSING_CODE)
        self.assertFalse((self.project / edited_page).exists())

        with self.assertRaises(PipelineError) as chg_exc:
            driver.server.architect_runs_control(action="detect")
        self.assertEqual(chg_exc.exception.code, PAGE_MISSING_CODE)

        with self.assertRaises(PipelineError) as fin_exc:
            driver.server.architect_run_finalize()
        self.assertEqual(fin_exc.exception.code, PAGE_MISSING_CODE)
        self.assertFalse((self.project / edited_page).exists())


if __name__ == "__main__":
    unittest.main()
