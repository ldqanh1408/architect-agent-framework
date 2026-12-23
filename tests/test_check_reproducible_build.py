"""Tests for scripts/check_reproducible_build.py (task M18-03).

Section 11.2 asks that two builds of one revision give the same checksums. The expensive half of
that claim is a real double build, which the gate does; these tests cover the comparison logic it
rests on, because a comparison that cannot report a difference would let the gate pass over any
drift at all. The real double build is exercised once, in the marked test at the bottom.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "check_reproducible_build.py"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import check_reproducible_build as gate  # noqa: E402


def write_zip(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(members.items()):
            archive.writestr(name, data)
    return path


class MemberDigestsTests(unittest.TestCase):
    def test_every_entry_is_digested_by_name(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            artifact = write_zip(root / "a.zip", {"x/one.txt": b"one", "x/two.txt": b"two"})
            digests = gate.member_digests(artifact)
            self.assertEqual(sorted(digests), ["x/one.txt", "x/two.txt"])
            self.assertEqual(len(set(digests.values())), 2, "two different files share a digest")


class CompareTests(unittest.TestCase):
    """A difference must be NAMED, not merely counted: 'the zips differ' cannot be acted on."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_identical_archives_produce_no_problem(self) -> None:
        left = write_zip(self.root / "a.zip", {"one.txt": b"1"})
        right = write_zip(self.root / "b.zip", {"one.txt": b"1"})
        self.assertEqual(gate.compare("bundle", left, right), [])

    def test_a_changed_member_is_named(self) -> None:
        left = write_zip(self.root / "a.zip", {"one.txt": b"1", "two.txt": b"2"})
        right = write_zip(self.root / "b.zip", {"one.txt": b"1", "two.txt": b"CHANGED"})
        problems = gate.compare("wheel", left, right)
        self.assertTrue(problems, "a changed member was not reported")
        self.assertTrue(
            any("two.txt" in problem for problem in problems),
            f"the report does not name the changed entry: {problems}",
        )

    def test_an_entry_only_in_one_build_is_named(self) -> None:
        left = write_zip(self.root / "a.zip", {"one.txt": b"1"})
        right = write_zip(self.root / "b.zip", {"one.txt": b"1", "extra.txt": b"x"})
        problems = gate.compare("bundle", left, right)
        self.assertTrue(any("extra.txt" in problem for problem in problems), problems)

    def test_a_difference_in_the_archive_bytes_alone_is_reported(self) -> None:
        """Same members, different container: the file hash is compared as well as the members."""
        left = write_zip(self.root / "a.zip", {"one.txt": b"1"})
        right = write_zip(self.root / "b.zip", {"one.txt": b"1"})
        with zipfile.ZipFile(right, "a") as archive:
            archive.comment = b"a comment the other build does not carry"
        problems = gate.compare("bundle", left, right)
        self.assertTrue(any("differ as files" in problem for problem in problems), problems)


class BuildOnceTests(unittest.TestCase):
    def test_a_builder_that_is_not_there_is_a_build_failure_not_a_pass(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            with self.assertRaises(gate.BuildFailed):
                gate.build_once("not_a_real_builder.py", Path(name))


class TheRealDoubleBuildTests(unittest.TestCase):
    """The claim itself: the two builders, run twice each, agree. Slow, so it runs once."""

    def test_two_builds_of_this_revision_are_byte_identical(self) -> None:
        done = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=900,
        )
        output = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, output[-3000:])
        self.assertIn("REPRODUCIBLE_BUILD=PASS", output)
        self.assertIn("bundle:", output)
        self.assertIn("wheel:", output)


if __name__ == "__main__":
    unittest.main()
