"""GJ-6: a source changes after finalization; drift is found, only the impacted work reopens, Stage 4 recomputes (task M7-01, tier T2).

The host is scripted (``tests/e2e/host_driver.py``). The page author cites each ledger clause on a few pages only, so a
change to one source impacts some pages and not all. Nothing in the product is patched.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import SECTIONS, WORKERS, _section_prose
from tests.test_run_recovery import cli_json

SAMPLE = "rest_backend"
CHANGED = "app/models.py"


def stable_author(action: Mapping[str, Any], project: Path) -> WorkerResult:
    """Each page cites its primary-owned allocated clauses so DTG-04 passes while keeping drift blast radius minimal."""
    ledger = json.loads((project / action["details"]["input"]["ledger"]).read_text(encoding="utf-8"))
    clauses = ledger["normative_clauses"]
    clause_by_id = {str(c["clause_id"]): c for c in clauses if c.get("clause_id")}
    plan = json.loads((project / action["details"]["input"]["tree_preview"]).read_text(encoding="utf-8"))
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

    pages = {}
    for path in action["details"]["input"]["pages"]:
        norm_path = str(path).replace("\\", "/")
        owned = clauses_for_page.get(norm_path) or [clauses[order.index(norm_path) % len(clauses)]]
        sections = [f"## {n}. {t}\n\n{_section_prose(path, t)}\n" for n, t in enumerate(SECTIONS, 1)]
        evidence = "\n".join(f"- {c['clause_id']}: {c['summary']}" for c in owned)
        pages[path] = f"# {path}\n\n" + "\n".join(sections) + f"\n### Evidence\n\n{evidence}\n"
    return WorkerResult(
        pages=pages, payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(pages)}
    )


def digests(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted((root / "architecture").rglob("*.md"))
        if p.relative_to(root).as_posix() != "architecture/RUN-REPORT.md"
    }


def read(root: Path, name: str) -> Any:
    return json.loads((root / ".aaf" / name).read_text(encoding="utf-8"))


class Gj6Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = materialize(SAMPLE, Path(self._tmp.name))
        contexts = scripted_contexts(next(p for p in load_corpus() if p.id == SAMPLE))
        self.workers = {**WORKERS, "wave": stable_author, "review": critic_worker()}
        self.driver = HostDriver(
            self.project, workers=self.workers, answers={"approve_tree": "approve", "contexts": contexts}
        )
        self.driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.first = finalize_after_critic(self.driver)
        self.assertEqual(self.first["state"], "FINALIZED_DONE")
        self.baseline = digests(self.project)

    def change_source(self) -> None:
        source = self.project / CHANGED
        source.write_text(
            source.read_text(encoding="utf-8").replace('default="created"', 'default="pending"'), encoding="utf-8"
        )

    def control(self, action: str, driver: HostDriver | None = None) -> dict[str, Any]:
        return (driver or self.driver).call("architect_runs_control", action=action)

    def rework(self, driver: HostDriver | None = None) -> str:
        """Follow the server's envelopes (audit of the new harvest, impacted pages) until Stage 4."""
        driver = driver or self.driver
        for _ in range(12):
            step = driver.call("architect_run_step")
            if step["state"] == "STAGE4_VERIFICATION_AND_JEV":
                return str(step["state"])
            driver.respond(step["action"])
        raise AssertionError("the rework did not reach Stage 4")


class DriftTests(Gj6Case):
    def test_an_unchanged_source_reports_no_drift_and_reopens_nothing(self) -> None:
        self.assertEqual(self.control("detect")["drift"]["status"], "NO_DRIFT")
        again = self.control("reopen_change")
        self.assertEqual((again["status"], again["reopened"], again["state"]), ("NO_DRIFT", [], "FINALIZED_DONE"))
        self.assertEqual(digests(self.project), self.baseline)

    def test_a_changed_source_is_detected_and_its_impact_is_smaller_than_the_whole(self) -> None:
        self.change_source()
        drift = self.control("detect")["drift"]
        self.assertEqual((drift["status"], [c["path"] for c in drift["changed"]]), ("DRIFT", [CHANGED]))
        impact = self.control("impact")["impact"]
        self.assertTrue(impact["obligations"] and impact["pages"])
        self.assertEqual(impact["tasks"], impact["pages"])
        self.assertLess(len(impact["pages"]), len(self.baseline))
        self.assertEqual(sorted(impact["pages"] + impact["unaffected_pages"]), sorted(self.baseline))

    def test_finalize_without_recomputation_is_refused_with_a_typed_error(self) -> None:
        self.change_source()
        with self.assertRaises(ToolError) as refused:
            self.driver.call("architect_run_finalize")
        self.assertIn("ERR-CHANGE-RECOMPUTE-REQUIRED", refused.exception.message)
        self.assertEqual(read(self.project, "completion-receipt.json")["receipt_id"], self.first["receipt_id"])


class SurfaceTests(Gj6Case):
    def test_the_command_line_and_the_mcp_tool_give_the_same_drift_and_impact(self) -> None:
        self.change_source()
        for word, action in (("detect", "detect"), ("impact", "impact")):
            code, cli = cli_json("--workspace", str(self.project), "change", word, "--json")
            self.assertEqual(code, 0)
            mcp = self.control(action)
            self.assertEqual((cli["control_action"], cli["drift"], cli["impact"]), (mcp["control_action"], mcp["drift"], mcp["impact"]))

    def test_cli_change_reopen_exits_zero_and_records_change(self) -> None:
        self.change_source()
        code, cli = cli_json("--workspace", str(self.project), "change", "reopen", "--json")
        self.assertEqual(code, 0, cli)
        self.assertEqual((cli["control_action"], cli["status"], cli["state"]), ("reopen_change", "CHANGE_OPEN", "STAGE3_WAVE_AUTHORING"))
        change = read(self.project, "change-ledger.json")["changes"][-1]
        self.assertEqual((change["status"], change["reopened"]), ("OPEN", cli["reopened"]))


class ReworkTests(Gj6Case):
    def test_only_the_impacted_pages_are_reworked_and_the_run_is_signed_again(self) -> None:
        self.change_source()
        impact = self.control("impact")["impact"]
        opened = self.control("reopen_change")
        self.assertEqual((opened["status"], opened["state"]), ("CHANGE_OPEN", "STAGE3_WAVE_AUTHORING"))
        self.assertEqual(opened["reopened"], impact["pages"])
        self.assertEqual(self.rework(), "STAGE4_VERIFICATION_AND_JEV")
        final = finalize_after_critic(self.driver)
        self.assertEqual((final["status"], final["state"]), ("FINALIZED", "FINALIZED_DONE"))
        now = digests(self.project)
        for page in impact["unaffected_pages"]:
            self.assertEqual(now[page], self.baseline[page], f"{page} was not impacted and must not change")
        self.assertEqual(read(self.project, "completion-receipt.json")["page_digests"], now)
        self.assertEqual(self.control("detect")["drift"]["status"], "NO_DRIFT")

    def test_the_change_is_recorded_and_the_old_receipt_is_superseded_not_deleted(self) -> None:
        self.change_source()
        self.control("reopen_change")
        self.rework()
        final = finalize_after_critic(self.driver)
        self.assertNotEqual(final["receipt_id"], self.first["receipt_id"])
        change = read(self.project, "change-ledger.json")["changes"][-1]
        self.assertEqual((change["status"], change["receipt_id"]), ("RECOMPUTED", final["receipt_id"]))
        self.assertEqual([c["path"] for c in change["changed"]], [CHANGED])
        self.assertNotEqual(change["changed"][0]["before"], change["changed"][0]["after"])
        kept = read(self.project, f"receipts/{self.first['receipt_id']}.json")
        self.assertEqual((kept["status"], kept["superseded_by"]), ("SUPERSEDED", final["receipt_id"]))
        events = [
            json.loads(line)
            for line in (self.project / ".aaf" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual([e["change_id"] for e in events if e.get("event") == "source_change"], [change["change_id"]])

    def test_a_forged_receipt_is_rejected(self) -> None:
        self.change_source()
        self.control("reopen_change")
        self.rework()
        finalize_after_critic(self.driver)
        path = self.project / ".aaf" / "completion-receipt.json"
        genuine = path.read_bytes()
        service = Stage4VerificationService(
            self.project, key_provider=self.driver.server.key_provider
        )
        self.assertEqual(service.verify_completion_receipt()["status"], "VERIFIED")
        forged = json.loads(genuine)
        forged["receipt_id"] = self.first["receipt_id"]
        path.write_text(json.dumps(forged), encoding="utf-8")
        self.assertEqual(service.verify_completion_receipt()["status"], "INVALID_SIGNATURE")

    def test_a_run_interrupted_midway_resumes_in_a_new_process(self) -> None:
        self.change_source()
        impact = self.control("impact")["impact"]
        self.control("reopen_change")
        self.driver.call("architect_run_step")  # the audit job is leased; the process dies before it is completed
        resumed = HostDriver(self.project, workers=self.workers)
        self.assertEqual(resumed.call("architect_runs_observe")["current_state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(self.rework(resumed), "STAGE4_VERIFICATION_AND_JEV")
        final = finalize_after_critic(resumed)
        self.assertEqual(final["state"], "FINALIZED_DONE")
        now = digests(self.project)
        self.assertEqual(
            [p for p in now if now[p] != self.baseline[p]], [p for p in impact["pages"] if now[p] != self.baseline[p]]
        )

    def test_unrelated_pages_keep_bytes_revision_and_lineage(self) -> None:
        """AC1 GJ-DRIFT-01: unrelated pages keep exact bytes, RevisionStore history, and page lineage; assert_recomputed gates re-author and re-review."""
        from architect_framework.application.change.recompute import assert_recomputed
        from architect_framework.application.documents.revisions import RevisionStore
        from architect_framework.application.workspace_layout import layout_for
        from architect_framework.domain.errors import PipelineError

        layout = layout_for(self.project)
        store = RevisionStore(layout)
        all_pages = sorted(self.baseline)
        bytes_before = {p: (self.project / p).read_bytes() for p in all_pages}
        revs_before = {p: [r.to_dict() for r in store.history(p)] for p in all_pages}
        lineage_before = read(self.project, "page-lineage.json")["pages"]
        self.assertTrue(all(revs_before[p] for p in all_pages))

        self.change_source()
        impact = self.control("impact")["impact"]
        with self.assertRaises(PipelineError) as err_drift:
            assert_recomputed(self.project)
        self.assertEqual(err_drift.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

        opened = self.control("reopen_change")
        self.assertEqual(opened["status"], "CHANGE_OPEN")
        self.assertEqual(opened["reopened"], impact["pages"])
        self.assertEqual(self.control("detect")["drift"]["status"], "NO_DRIFT")

        with self.assertRaises(PipelineError) as err_pending:
            assert_recomputed(self.project)
        self.assertEqual(err_pending.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

        def revising_rework(action: Mapping[str, Any], project: Path) -> WorkerResult:
            res = stable_author(action, project)
            revised = {
                p: text + ("\nRe-authored after source drift.\n" if p == impact["pages"][0] else "")
                for p, text in res.pages.items()
            }
            return WorkerResult(pages=revised, payload=res.payload)

        self.driver.workers["wave"] = revising_rework
        self.assertEqual(self.rework(), "STAGE4_VERIFICATION_AND_JEV")
        with self.assertRaises(PipelineError) as err_unreviewed:
            assert_recomputed(self.project)
        self.assertEqual(err_unreviewed.exception.code, "ERR-CHANGE-RECOMPUTE-REQUIRED")

        final = finalize_after_critic(self.driver)
        self.assertEqual(final["state"], "FINALIZED_DONE")
        assert_recomputed(self.project)

        lineage_after = read(self.project, "page-lineage.json")["pages"]
        store_after = RevisionStore(layout)
        for page in impact["unaffected_pages"]:
            self.assertEqual((self.project / page).read_bytes(), bytes_before[page], f"{page} bytes changed")
            self.assertEqual([r.to_dict() for r in store_after.history(page)], revs_before[page], f"{page} revision changed")
            self.assertEqual(lineage_after[page], lineage_before[page], f"{page} lineage changed")

        changed_pages = [p for p in impact["pages"] if (self.project / p).read_bytes() != bytes_before[p]]
        self.assertTrue(changed_pages)
        for page in changed_pages:
            hist = store_after.history(page)
            self.assertEqual(len(hist), len(revs_before[page]) + 1)
            self.assertEqual(hist[-1].parent, revs_before[page][-1]["revision_id"])
        attempts = read(self.project, "reviews/critic-lineage.json")["attempts"]
        self.assertEqual([(a["attempt"], a["parent_attempt"], a["verdict"]) for a in attempts], [(1, None, "PASS"), (2, 1, "PASS")])

    def test_old_receipt_verifies_stale_with_changed_paths_after_drift_and_supersession(self) -> None:
        """AC2: old receipt verifies STALE with changed_paths on CLI & service after drift and after supersession."""
        code_ok, out_ok = cli_json("verify", str(self.project))
        self.assertEqual((code_ok, out_ok["verdict"]), (0, "VERIFIED"))

        self.change_source()
        code_drift, out_drift = cli_json("verify", str(self.project))
        self.assertEqual((code_drift, out_drift["status"], out_drift["verdict"]), (1, "NOT_VERIFIED", "STALE"))
        self.assertEqual(out_drift["receipt"]["status"], "STALE_GATE")
        self.assertIn(CHANGED, out_drift["changed_paths"])
        svc_drift = Stage4VerificationService(self.project, key_provider=self.driver.server.key_provider).verify_completion_receipt()
        self.assertEqual((svc_drift["status"], svc_drift["verdict"]), ("STALE_GATE", "STALE"))
        self.assertIn(CHANGED, svc_drift["changed_paths"])

        self.control("reopen_change")
        code_reopen, out_reopen = cli_json("verify", str(self.project))
        self.assertEqual((code_reopen, out_reopen["verdict"]), (1, "STALE"))
        self.assertTrue(out_reopen["changed_paths"])

        self.rework()
        final = finalize_after_critic(self.driver)
        new_receipt = read(self.project, "completion-receipt.json")
        self.assertEqual(new_receipt["supersedes"], self.first["receipt_id"])

        code_new, out_new = cli_json("verify", str(self.project))
        self.assertEqual((code_new, out_new["verdict"]), (0, "VERIFIED"))

        kept = read(self.project, f"receipts/{self.first['receipt_id']}.json")
        self.assertEqual((kept["status"], kept["superseded_by"]), ("SUPERSEDED", final["receipt_id"]))

        code_old, out_old = cli_json("verify", str(self.project), "--receipt-id", self.first["receipt_id"])
        self.assertEqual((code_old, out_old["status"], out_old["verdict"]), (1, "NOT_VERIFIED", "STALE"))
        self.assertEqual(out_old["receipt"]["status"], "STALE_GATE")
        self.assertEqual(out_old["receipt"]["superseded_by"], final["receipt_id"])
        self.assertIn(CHANGED, out_old["changed_paths"])
        self.assertNotEqual(out_old["verdict"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
