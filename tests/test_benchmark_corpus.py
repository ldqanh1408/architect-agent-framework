"""The labelled benchmark corpus is complete, honest and clean (task M2-01, tier T1)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from tests.corpus import CORPUS_ROOT, frame_names, load_corpus, load_labels, materialize

REQUIRED_KINDS = {
    "backend_api",
    "frontend",
    "data_pipeline",
    "mobile",
    "infrastructure",
    "machine_learning",
    "documents_only",
    "monorepo",
    "brownfield",
    "mixed_unclear",
}


class CorpusShapeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.projects = load_corpus()
        self.raw = {p.id: p.raw for p in self.projects}

    def test_there_are_at_least_twelve_projects_with_unique_ids(self) -> None:
        self.assertGreaterEqual(len(self.projects), 12)
        self.assertEqual(len({p.id for p in self.projects}), len(self.projects))

    def test_every_required_kind_is_covered(self) -> None:
        self.assertLessEqual(REQUIRED_KINDS, {p.kind for p in self.projects})

    def test_the_review_state_is_recorded_and_pending_the_owner(self) -> None:
        review = load_labels()["review"]
        self.assertEqual(review["status"], "PENDING_OWNER_REVIEW")
        self.assertTrue(review["how_to_review"])

    def test_every_expected_skill_is_a_real_frame_and_is_named_once_per_project(self) -> None:
        frames = frame_names()
        for p in self.projects:
            self.assertEqual(len(set(p.skills)), len(p.skills), p.id)
            if "requires_pack" in p.raw:
                self.assertEqual(p.raw["requires_pack"], "data-ai-gov")
                self.assertTrue(frames.isdisjoint(p.skills), p.id)
            else:
                self.assertLessEqual(set(p.skills), frames, p.id)

    def test_every_label_carries_its_reason(self) -> None:
        for p in self.projects:
            for key in ("skills", "contexts"):
                for item in p.raw.get(key) or []:
                    self.assertTrue(str(item.get("reason", "")).strip(), f"{p.id} {key} {item}")

    def test_a_selecting_project_has_a_ranked_set_and_an_abstaining_one_says_why(self) -> None:
        for p in self.projects:
            self.assertIn(p.decision, ("select", "abstain"), p.id)
            if p.decision == "select":
                self.assertTrue(p.skills and p.contexts, p.id)
            else:
                self.assertEqual((p.skills, p.contexts), ((), ()), p.id)
                self.assertTrue(str(p.raw.get("abstain_reason", "")).strip(), p.id)
        self.assertTrue([p for p in self.projects if p.decision == "abstain"], "the corpus needs an abstain case")

    def test_contexts_are_names_not_paths(self) -> None:
        for p in self.projects:
            for name in p.contexts:
                self.assertRegex(name, r"^[a-z][a-z0-9-]*$", p.id)


class CorpusContentTests(unittest.TestCase):
    def test_every_project_exists_has_files_and_no_workspace(self) -> None:
        for p in load_corpus():
            files = [f for f in p.source.rglob("*") if f.is_file()]
            self.assertGreaterEqual(len(files), 3, p.id)
            self.assertFalse([f for f in files if ".aaf" in f.parts], p.id)

    def test_no_project_holds_a_secret(self) -> None:
        self.assertEqual(SecretScanner().scan_path(CORPUS_ROOT), [])

    def test_materialize_copies_a_project_into_a_fresh_directory(self) -> None:
        for p in load_corpus():
            with tempfile.TemporaryDirectory() as tmp:
                root = materialize(p, Path(tmp))
                self.assertEqual(
                    len([f for f in root.rglob("*") if f.is_file()]),
                    len([f for f in p.source.rglob("*") if f.is_file()]),
                )
                self.assertFalse((root / ".aaf").exists())


if __name__ == "__main__":
    unittest.main()
