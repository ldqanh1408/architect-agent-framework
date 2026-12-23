"""Guards that `docs/reference/AUTHORING.md` prints valid CLI invocations and repo paths."""

from __future__ import annotations

import contextlib
import io
import re
import unittest
from pathlib import Path

from architect_framework.interfaces.cli.main import _parser

REPO_ROOT = Path(__file__).resolve().parent.parent
GUIDE = REPO_ROOT / "docs" / "reference" / "AUTHORING.md"
INVOCATION = re.compile(r"\b(architect-cli|architect-runtime)\s+([^\n`|#)]+)")
REPO_PATHS = re.compile(
    r"`((?:architect_framework|contracts|scripts|docs|tests|exported_skills)/[\w./*-]+)`"
)


def _extract_argvs(text: str) -> list[tuple[int, list[str]]]:
    """Return `(lineno, argv)` for every `architect-cli`/`architect-runtime` invocation."""
    found: list[tuple[int, list[str]]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for match in INVOCATION.finditer(line):
            tail = match.group(2).strip()
            if not tail or tail.startswith("<"):
                continue
            words: list[str] = []
            for raw in tail.split():
                token = raw.strip("\"'`,.;:()")
                if not token:
                    continue
                if token.startswith("["):
                    break
                if "<" in token and ">" in token:
                    token = re.sub(r"<[^>]+>", "PLACEHOLDER", token)
                words.append(token)
            if words:
                found.append((lineno, words))
    return found


class TestFrameAuthoringGuide(unittest.TestCase):
    """CLI ordering, path integrity, and LF encoding checks for `docs/reference/AUTHORING.md`."""

    def setUp(self) -> None:
        self.raw = GUIDE.read_bytes()
        self.text = self.raw.decode("utf-8")

    def test_guide_uses_pure_lf_without_bom(self) -> None:
        self.assertFalse(self.raw.startswith(b"\xef\xbb\xbf"), "UTF-8 BOM is not allowed")
        self.assertEqual(self.raw.count(b"\r"), 0, "AUTHORING.md must use LF-only line endings")

    def test_every_documented_cli_invocation_parses(self) -> None:
        """Every `architect-runtime`/`architect-cli` invocation (including flag ordering) must parse."""
        parser = _parser()
        invocations = _extract_argvs(self.text)
        self.assertGreaterEqual(len(invocations), 8, "expected at least 8 CLI invocations in AUTHORING.md")

        rejected: list[str] = []
        for lineno, argv in invocations:
            stderr = io.StringIO()
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    parser.parse_args(argv)
            except SystemExit as exc:
                msg = (stderr.getvalue().strip().splitlines() or [f"exit {exc.code}"])[-1]
                rejected.append(f"AUTHORING.md:{lineno} {' '.join(argv)} -> {msg}")
        self.assertEqual(rejected, [], "invalid CLI invocations in AUTHORING.md:\n  " + "\n  ".join(rejected))

    def test_doctor_places_workspace_before_subcommand(self) -> None:
        """Regression guard: `--workspace` is a top-level parser option before `doctor`."""
        parser = _parser()
        parsed = parser.parse_args(["--workspace", "/path/to/workspace", "doctor"])
        self.assertEqual(parsed.command, "doctor")
        self.assertEqual(parsed.workspace, "/path/to/workspace")

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc_info:
                parser.parse_args(["doctor", "--workspace", "/path/to/workspace"])
        self.assertEqual(exc_info.exception.code, 2)

        self.assertIn("architect-runtime --workspace /path/to/workspace doctor", self.text)
        self.assertNotIn("doctor --workspace", self.text)

    def test_cited_repo_paths_exist(self) -> None:
        checked = 0
        missing: list[str] = []
        for path_str in sorted(set(REPO_PATHS.findall(self.text))):
            if "*" in path_str or "<" in path_str or "{" in path_str:
                continue
            checked += 1
            if not (REPO_ROOT / path_str).exists():
                missing.append(path_str)
        self.assertGreaterEqual(checked, 10)
        self.assertEqual(missing, [], f"missing repo paths in AUTHORING.md: {missing}")


if __name__ == "__main__":
    unittest.main()
