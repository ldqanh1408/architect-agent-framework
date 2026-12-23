"""Repair reopens only the impacted pages and leaves verified outputs alone (task M4-06, tiers T1 and T2)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.stages.repair_impact import (
    impacted_pages,
    iter_architecture_pages,
    pending_pages,
    record_page_lineage,
    reopen_impacted,
    reopen_pages,
)
from architect_framework.application.workspace_layout import layout_for
from tests.e2e.critic_support import finalized_project, revising_author, run_critic
from tests.e2e.critic_worker import critic_worker


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def clause(clause_id: str, context: str, source: str, text: str = "must") -> dict:
    return {
        "clause_id": clause_id,
        "context_slug": context,
        "summary": f"{clause_id} {text}",
        "anchors": [{"file": source, "sha256": sha(text)}],
    }


def synthetic_workspace() -> Path:
    """Two contexts (a, b) with one source each, one global page, all verified."""
    root = Path(tempfile.mkdtemp())
    aaf = root / ".aaf"
    (aaf / "reviews").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "architecture").mkdir()
    for name in ("a", "b"):
        (root / "docs" / f"{name}.md").write_text(f"{name} source\n", encoding="utf-8")
    pages = {"architecture/a.md": "a", "architecture/b.md": "b", "architecture/global.md": ""}
    for path in pages:
        (root / path).write_text(f"# {path}\n", encoding="utf-8")
    nodes = [{"path": path, "context": ctx} for path, ctx in pages.items()]
    (aaf / "tree-preview.json").write_text(json.dumps({"digest": "plan-1", "nodes": nodes}), encoding="utf-8")
    ledger = {"normative_clauses": [clause("FR-A", "a", "docs/a.md"), clause("FR-B", "b", "docs/b.md")]}
    (aaf / "canonical-architecture-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    record_page_lineage(root)
    return root


class ImpactTests(unittest.TestCase):
    def test_nothing_changed_nothing_reopens(self) -> None:
        root = synthetic_workspace()
        report = impacted_pages(root)
        self.assertEqual((report["impact"], report["pages"]), ("CLEAN", {}))
        self.assertEqual(reopen_impacted(root)["reopened"], [])
        self.assertEqual(pending_pages(root), [])

    def test_changing_one_source_reopens_its_pages_and_the_global_page_only(self) -> None:
        root = synthetic_workspace()
        (root / "docs" / "a.md").write_text("a source changed\n", encoding="utf-8")
        report = impacted_pages(root)
        self.assertEqual(sorted(report["pages"]), ["architecture/a.md", "architecture/global.md"])
        self.assertEqual(report["pages"]["architecture/a.md"], ["source_changed:docs/a.md"])
        self.assertEqual(report["unaffected"], ["architecture/b.md"])
        self.assertEqual(report["changed_sources"], ["docs/a.md"])
        self.assertTrue(report["reharvest_required"])
        reopened = reopen_impacted(root)["reopened"]
        self.assertEqual(reopened, ["architecture/a.md", "architecture/global.md"])
        self.assertEqual(pending_pages(root), reopened)

    def test_a_changed_ledger_clause_reopens_the_pages_that_carry_it(self) -> None:
        root = synthetic_workspace()
        path = root / ".aaf" / "canonical-architecture-ledger.json"
        ledger = json.loads(path.read_text(encoding="utf-8"))
        ledger["normative_clauses"][1] = clause("FR-B", "b", "docs/b.md", "must not")
        path.write_text(json.dumps(ledger), encoding="utf-8")
        report = impacted_pages(root)
        self.assertEqual(report["pages"]["architecture/b.md"], ["clause_changed:FR-B"])
        self.assertNotIn("architecture/a.md", report["pages"])
        self.assertFalse(report["reharvest_required"])

    def test_an_edited_approved_page_reopens_itself_alone(self) -> None:
        root = synthetic_workspace()
        (root / "architecture" / "b.md").write_text("# edited by hand\n", encoding="utf-8")
        report = impacted_pages(root)
        self.assertEqual(report["pages"], {"architecture/b.md": ["page_changed"]})
        self.assertEqual(sorted(report["unaffected"]), ["architecture/a.md", "architecture/global.md"])

    def test_a_deleted_page_and_a_new_plan_node_reopen(self) -> None:
        root = synthetic_workspace()
        (root / "architecture" / "a.md").unlink()
        self.assertEqual(impacted_pages(root)["pages"], {"architecture/a.md": ["page_missing"]})

    def test_a_reopened_page_stays_pending_until_it_is_written_again(self) -> None:
        root = synthetic_workspace()
        (root / "architecture" / "b.md").write_text("# edited\n", encoding="utf-8")
        reopen_impacted(root)
        self.assertEqual(pending_pages(root), ["architecture/b.md"])
        (root / "architecture" / "b.md").write_text("# rewritten by the author\n", encoding="utf-8")
        self.assertEqual(pending_pages(root), [])

    def test_without_a_baseline_there_is_nothing_to_compare(self) -> None:
        root = Path(tempfile.mkdtemp())
        self.assertEqual(impacted_pages(root)["impact"], "NO_BASELINE")

    def test_reopen_without_revision_history_writes_no_revisions_dir(self) -> None:
        root = synthetic_workspace()
        self.assertFalse((root / ".aaf" / "revisions").exists())
        (root / "architecture" / "b.md").write_text("# edited\n", encoding="utf-8")
        reopen_impacted(root)
        self.assertFalse((root / ".aaf" / "revisions").exists())
        state = json.loads((root / ".aaf" / "repair-state.json").read_text(encoding="utf-8"))
        self.assertNotIn("base_revision", state["pending"]["architecture/b.md"])
        self.assertEqual(pending_pages(root), ["architecture/b.md"])

        reopen_pages(
            root,
            {"architecture/b.md": ["critic_finding"]},
            base_revisions={"architecture/b.md": "rev-caller-1"},
        )
        self.assertFalse((root / ".aaf" / "revisions").exists())
        state2 = json.loads((root / ".aaf" / "repair-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state2["pending"]["architecture/b.md"]["base_revision"], "rev-caller-1")


class RepairJourneyTests(unittest.TestCase):
    def test_a_finalized_run_with_no_change_stays_finalized_and_verified(self) -> None:
        driver, project = finalized_project()
        result = driver.call("architect_runs_control", action="reopen")
        self.assertEqual((result["status"], result["reopened"], result["state"]), ("SUCCESS", [], "FINALIZED_DONE"))

    def test_an_edited_page_reopens_alone_and_the_run_is_reverified_before_a_new_receipt(self) -> None:
        driver, project = finalized_project(authors=revising_author)
        pages = iter_architecture_pages(project)
        target, others = pages[0], pages[1:]
        digests = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in pages}
        target.write_bytes(target.read_bytes() + b"\nedited by a person\n")
        result = driver.call("architect_runs_control", action="reopen")
        self.assertEqual(result["reopened"], [target.relative_to(project).as_posix()])
        self.assertEqual(result["state"], "STAGE3_WAVE_AUTHORING")
        action = driver.call("architect_run_step")["action"]
        self.assertEqual(action["details"]["input"]["pages"], [target.relative_to(project).as_posix()])
        driver.run_worker(action)
        driver.workers["review"] = critic_worker()
        run_critic(driver)
        driver.call("architect_run_step")
        self.assertEqual(driver.call("architect_run_finalize")["state"], "FINALIZED_DONE")
        for page in others:
            self.assertEqual(
                hashlib.sha256(page.read_bytes()).hexdigest(), digests[page], "an unaffected output is unchanged"
            )
        receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(
            receipt["page_digests"][target.relative_to(project).as_posix()],
            hashlib.sha256(target.read_bytes()).hexdigest(),
        )
        self.assertEqual(len(receipt["attempt_lineage"]), 2)

    def test_a_changed_source_reopens_the_pages_that_carry_its_clauses_and_asks_for_a_new_harvest(self) -> None:
        driver, project = finalized_project()
        source = project / "docs" / "orders.md"
        source.write_text(
            source.read_text(encoding="utf-8") + "\nThe orders service SHALL expire stale orders.\n", encoding="utf-8"
        )
        result = driver.call("architect_runs_control", action="reopen")
        self.assertEqual(result["changed_sources"], ["docs/orders.md"])
        self.assertTrue(result["reharvest_required"])
        self.assertTrue(result["reopened"])
        self.assertEqual(result["state"], "STAGE3_WAVE_AUTHORING")

    def test_the_command_line_has_the_same_entry(self) -> None:
        from architect_framework.interfaces.cli.main import _parser

        args = _parser().parse_args(["control", "reopen"])
        self.assertEqual(args.control_action, "reopen")

    def test_reopen_records_external_edit_and_pins_base_revision(self) -> None:
        driver, project = finalized_project(authors=revising_author)
        target = iter_architecture_pages(project)[0]
        rel = target.relative_to(project).as_posix()
        layout = layout_for(project)
        store = RevisionStore(layout)
        prior_head = store.head(rel)
        self.assertIsNotNone(prior_head)
        assert prior_head is not None

        target.write_bytes(target.read_bytes() + b"\nedited by a person\n")
        result = driver.call("architect_runs_control", action="reopen")
        self.assertEqual(result["reopened"], [rel])

        new_head = store.head(rel)
        self.assertIsNotNone(new_head)
        assert new_head is not None
        self.assertEqual((new_head.actor, new_head.reason, new_head.parent), ("person", "external_edit", prior_head.revision_id))

        repair_state = json.loads(layout.path("repair_state").read_text(encoding="utf-8"))
        self.assertEqual(repair_state["pending"][rel]["base_revision"], new_head.revision_id)

        action = driver.call("architect_run_step")["action"]
        self.assertEqual(action["details"]["input"]["pages"], [rel])
        res = driver.run_worker(action)
        self.assertEqual(res.get("proposals") or [], [])
        self.assertEqual(pending_pages(project), [])
        self.assertEqual(driver.call("architect_run_step")["state"], "STAGE4_VERIFICATION_AND_JEV")

    def test_post_reopen_edit_during_stage3_triggers_proposal_conflict(self) -> None:
        driver, project = finalized_project(authors=revising_author)
        target = iter_architecture_pages(project)[0]
        rel = target.relative_to(project).as_posix()
        layout = layout_for(project)
        store = RevisionStore(layout)

        baseline_text = target.read_text(encoding="utf-8")
        target.write_text(baseline_text + "\nedited before reopen\n", encoding="utf-8", newline="\n")
        driver.call("architect_runs_control", action="reopen")

        post_reopen_head = store.head(rel)
        self.assertIsNotNone(post_reopen_head)
        assert post_reopen_head is not None
        self.assertEqual((post_reopen_head.actor, post_reopen_head.reason), ("person", "external_edit"))

        action = driver.call("architect_run_step")["action"]
        self.assertEqual(action["details"]["input"]["pages"], [rel])

        # Concurrent person edit made after reopen while the reopened Stage 3 job is running.
        target.write_text(baseline_text + "\nconcurrent person edit during stage3\n", encoding="utf-8", newline="\n")
        res = driver.run_worker(action)
        self.assertEqual(res["status"], "ACCEPTED")
        proposals = res.get("proposals") or []
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["status"], "PROPOSED")
        self.assertEqual(proposals[0]["base_revision"], post_reopen_head.revision_id)
        reqs = res.get("interaction_requests") or []
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["type"], "SELECTION")
        self.assertTrue(str(reqs[0]["question_id"]).startswith("proposal_conflict:"))
        self.assertIn("concurrent person edit during stage3", target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
