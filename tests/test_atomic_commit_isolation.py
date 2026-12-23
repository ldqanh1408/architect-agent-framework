"""An idempotency key belongs to one workspace: a second workspace must still be written (found in M1-02)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from architect_framework.application.kernel.atomic_commit import commit_files_idempotent, load_receipt


class AtomicCommitWorkspaceIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._a = tempfile.TemporaryDirectory()
        self._b = tempfile.TemporaryDirectory()
        self.addCleanup(self._a.cleanup)
        self.addCleanup(self._b.cleanup)
        self.a, self.b = Path(self._a.name), Path(self._b.name)

    def test_same_key_in_another_workspace_is_written_not_replayed(self) -> None:
        first = commit_files_idempotent(self.a, {"out/page.md": "A"}, "job_complete:shared-key")
        second = commit_files_idempotent(self.b, {"out/page.md": "B"}, "job_complete:shared-key")
        self.assertFalse(first["duplicate"])
        self.assertFalse(second["duplicate"], "the second workspace received the first workspace's receipt")
        self.assertEqual((self.b / "out" / "page.md").read_text(encoding="utf-8"), "B")
        self.assertIsNotNone(load_receipt(self.b, "job_complete:shared-key"))

    def test_same_key_in_the_same_workspace_is_still_idempotent(self) -> None:
        commit_files_idempotent(self.a, {"out/page.md": "A"}, "job_complete:k")
        again = commit_files_idempotent(self.a, {"out/page.md": "changed"}, "job_complete:k")
        self.assertTrue(again["duplicate"])
        self.assertEqual((self.a / "out" / "page.md").read_text(encoding="utf-8"), "A")


if __name__ == "__main__":
    unittest.main()
