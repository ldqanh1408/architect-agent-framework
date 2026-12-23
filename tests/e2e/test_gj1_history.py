"""M12-12 and M12-05: after GJ-1 every page has a revision, and every executed stage has one start and one end event."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.workspace_layout import layout_for
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.test_gj1_fresh_project_to_finalized import Gj1Base
from tests.corpus import load_corpus  # noqa: F401  (keeps the corpus fixtures importable like GJ-1)
from tests.e2e.test_stage1_audit_flow import ORDERS


class HistoryAfterJourneyTests(Gj1Base):
    def make_project(self) -> Path:
        root = Path(self._tmp.name) / "orders"
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        return root

    def test_every_page_has_a_revision_equal_to_its_content_and_the_journal_has_stage_pairs(self) -> None:
        driver, _ = self.run_journey()
        finalize_after_critic(driver)
        layout = layout_for(self.project)
        store = RevisionStore(layout)
        pages = sorted(
            p.relative_to(self.project).as_posix()
            for p in (self.project / "architecture").rglob("*.md")
            if p.is_file() and p.relative_to(self.project).as_posix() != "architecture/RUN-REPORT.md"
        )
        self.assertTrue((self.project / "architecture" / "RUN-REPORT.md").is_file())
        self.assertTrue(pages)
        for page in pages:
            head = store.head(page)
            self.assertIsNotNone(head, page)
            self.assertEqual(store.content(head.revision_id), (self.project / page).read_text(encoding="utf-8"))
        events = [json.loads(x) for x in layout.path("events").read_text(encoding="utf-8").splitlines()]
        started = Counter(e["stage"] for e in events if e["event"] == "stage_started")
        ended = [e for e in events if e["event"] == "stage_ended"]
        self.assertEqual(started, Counter(e["stage"] for e in ended))
        self.assertTrue(all(isinstance(e["duration_ms"], int) and e["duration_ms"] >= 0 for e in ended))
        index = json.loads(layout.path("run_index").read_text(encoding="utf-8"))
        self.assertEqual(len(index["runs"]), 1)
        self.assertEqual((index["runs"][0]["state"], bool(index["runs"][0]["receipt_id"])), ("FINALIZED_DONE", True))

    def test_person_edit_between_stage3_and_stage4_records_external_edit(self) -> None:
        """P07-03 GJ-1H: person edit between Stage 3 and Stage 4 becomes a person/external_edit revision with intact lineage."""
        driver, steps = self.run_journey()
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")

        layout = layout_for(self.project)
        store = RevisionStore(layout)
        pages = sorted(
            p.relative_to(self.project).as_posix()
            for p in (self.project / "architecture").rglob("*.md")
            if p.is_file() and p.relative_to(self.project).as_posix() != "architecture/RUN-REPORT.md"
        )
        self.assertTrue(pages)
        target_page = pages[0]
        target_file = self.project / target_page
        prior_head = store.head(target_page)
        self.assertIsNotNone(prior_head)
        assert prior_head is not None

        edited = target_file.read_text(encoding="utf-8") + "\nPerson clarification note between Stage 3 and Stage 4.\n"
        target_file.write_text(edited, encoding="utf-8", newline="")

        driver.call("architect_run_step")

        head = store.head(target_page)
        self.assertIsNotNone(head)
        assert head is not None
        self.assertEqual(head.actor, "person")
        self.assertEqual(head.reason, "external_edit")
        self.assertEqual(head.base_revision, prior_head.revision_id)
        self.assertEqual(head.parent, prior_head.revision_id)
        self.assertEqual(head.content_sha256, hashlib.sha256(target_file.read_bytes()).hexdigest())

        history = store.history(target_page)
        self.assertGreaterEqual(len(history), 2)
        self.assertEqual([r.revision_id for r in history[-2:]], [prior_head.revision_id, head.revision_id])
        self.assertEqual(store.content(head.revision_id), edited)

        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        lineage = json.loads(layout.path("page_lineage").read_text(encoding="utf-8"))
        self.assertEqual(lineage["pages"][target_page]["digest"], head.content_digest)
        self.assertEqual(store.head(target_page).revision_id, head.revision_id)
