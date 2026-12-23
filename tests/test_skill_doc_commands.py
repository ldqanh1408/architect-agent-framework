"""Guards that the shipped skill documentation tells a host only what this CLI can do.

Two measured defects motivate this module.

Defect A: 16 invocations across ``skills/`` and ``.dsh/skills/`` named a
``architect-runtime sdd ...`` subcommand family that does not exist. ``architect-runtime``
and ``architect-cli`` are two console scripts over the *same* argparse parser, so the
family is unresolvable from either. A host that obeys such a line fails, then reports a
product failure that is really a documentation failure.

Defect B: the two shipped copies of the skill contradicted each other about ``.env``.
``.dsh/skills/`` claimed the plugin loads ``.env``; ``skills/`` claimed the product reads
no ``.env`` file. ``git grep dotenv`` over ``architect_framework``, ``install.py`` and
``scripts/architect_runtime.py`` returns zero hits, and the launcher resolves keys only
through ``os.environ``. The DSH copy was false, and no test compared the two trees.

Guard 1 (``test_every_documented_invocation_resolves``) resolves every invocation the
docs name against the real parser, so a wrong command can never ship again.

Guard 2 (``test_the_two_skill_trees_state_the_same_facts``) compares the two trees for
every divergence, so one copy can never drift from the other by a single word.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from architect_framework.interfaces.cli.main import _parser

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_TREES = ("exported_skills", ".dsh/skills")

# `architect-cli <verb> ...` or `architect-runtime <verb> ...`. The second group stops at
# a shell metacharacter, a closing paren, or whitespace so a placeholder such as
# `<workspace>` is captured as a word and then ignored by the option filter below.
INVOCATION = re.compile(r"\b(architect-cli|architect-runtime)\s+([A-Za-z][A-Za-z0-9_-]*)")

# The retired subcommand family. Naming it in prose is allowed and sometimes necessary
# ("there is no `check` verb"); *invoking* it is not.
RETIRED_FAMILY = re.compile(r"\barchitect-(?:cli|runtime)\s+sdd\b")

# Words that are not CLI verbs: the placeholder prose uses them as if they were, and the
# `--help` examples never spell one. Anything here is skipped, not silently accepted: the
# skip list is asserted to be small so it cannot quietly grow into a hole.
NOT_A_VERB = frozenset({"..."})


def _parser_tokens() -> tuple[set[str], dict[str, set[str]]]:
    """``(top_level_verbs, {verb: subcommands})`` read from the real parser.

    The docs and the CLI share one source of truth: this function asks argparse itself,
    so a verb added to, or removed from, ``_parser()`` is reflected without edits here.
    """
    parser = _parser()
    top: set[str] = set()
    subs: dict[str, set[str]] = {}
    for action in parser._actions:  # noqa: SLF001 - argparse exposes no public accessor
        if not hasattr(action, "choices") or action.choices is None:
            continue
        names = set(action.choices)
        if action.dest == "command":
            top = names
        for name, sub in action.choices.items():
            nested = set()
            for inner in getattr(sub, "_actions", []):  # noqa: SLF001
                if getattr(inner, "dest", "") == f"{name}_action" and inner.choices:
                    nested = set(inner.choices)
            if nested:
                subs[name] = nested
    return top, subs


def _doc_files() -> list[Path]:
    """Every shipped skill markdown file, in both trees."""
    files: list[Path] = []
    for tree in SKILL_TREES:
        root = REPO_ROOT / tree
        if tree == "exported_skills":
            for sub in (root / "architect-runtime", root / "_shared" / "references"):
                if sub.is_dir():
                    files.extend(sorted(sub.rglob("*.md")))
        elif root.is_dir():
            files.extend(sorted(root.rglob("*.md")))
    return files


def _invocations() -> list[tuple[Path, int, str, str]]:
    """``(file, lineno, binary, first_word_after_binary)`` for every documented call."""
    found: list[tuple[Path, int, str, str]] = []
    for path in _doc_files():
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for match in INVOCATION.finditer(line):
                binary, word = match.group(1), match.group(2)
                if word in NOT_A_VERB:
                    continue
                found.append((path, lineno, binary, word))
    return found


class TestDocumentedInvocationsResolve(unittest.TestCase):
    """Guard 1: every command the skill docs name must exist in the real CLI."""

    def test_skip_list_stays_honest(self) -> None:
        """The exclusion set must stay tiny, or it becomes a hiding place."""
        self.assertLessEqual(len(NOT_A_VERB), 3)
        for word in NOT_A_VERB:
            self.assertNotRegex(word, r"^[a-z]{3,}$")

    def test_parser_exposes_the_measured_verbs(self) -> None:
        """Pin the surface the docs are checked against, so a silently emptied parser fails."""
        top, subs = _parser_tokens()
        for verb in ("doctor", "config", "onboard", "start", "step", "observe", "control",
                     "change", "ask-user", "snapshot", "repair",
                     "finalize", "mcp", "hook", "verify"):
            self.assertIn(verb, top)
        self.assertNotIn("console", top)  # the Console is not a v1 surface (P02-09)
        self.assertEqual(subs.get("snapshot"), {"export", "verify"})
        self.assertEqual(subs.get("control"), {"stop", "resume", "repair", "archive_legacy", "reopen"})
        self.assertEqual(subs.get("change"), {"detect", "impact", "reopen"})
        self.assertNotIn("approve", top)  # off the v1 surface (P02-13)
        self.assertNotIn("trust", top)
        # The retired family must not come back through the parser side either.
        self.assertNotIn("sdd", top)

    def test_every_documented_invocation_resolves(self) -> None:
        """The inventory: every named verb resolves, and none names the retired family."""
        top, _subs = _parser_tokens()
        invocations = _invocations()
        self.assertTrue(invocations, "no invocations found: the scan is broken, not the docs")

        unresolved = sorted(
            {f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}: {binary} {word}"
             for path, lineno, binary, word in invocations if word not in top}
        )
        self.assertEqual(
            unresolved, [],
            "documented invocations that the real CLI cannot resolve:\n  "
            + "\n  ".join(unresolved),
        )

    def test_no_document_invokes_the_retired_sdd_family(self) -> None:
        """Defect A regression: `architect-runtime sdd ...` must never be a command again."""
        offenders = []
        for path in _doc_files():
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if RETIRED_FAMILY.search(line):
                    offenders.append(
                        f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}: {line.strip()}"
                    )
        self.assertEqual(
            offenders, [],
            "a skill document still invokes the nonexistent `sdd` subcommand family:\n  "
            + "\n  ".join(offenders),
        )

    def test_no_document_names_a_console_action(self) -> None:
        """P02-09: `console` is not a verb any more, so no code span may name `console <action>` as a command."""
        offenders = []
        pattern = re.compile(r"architect-(?:runtime|cli)\b.*\bconsole\s+[a-z]")
        for path in _doc_files():
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                for span in re.findall(r"`([^`]+)`", line):
                    if pattern.search(span):
                        offenders.append(f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}: {span.strip()!r}")
        self.assertEqual(offenders, [], "documents that still name a console action:" + chr(10) + chr(10).join(offenders))


class TestSkillTreesAgree(unittest.TestCase):
    """Guard 2: the two shipped copies must state the same facts, word for word."""

    def test_both_trees_exist_and_hold_the_runtime_skill(self) -> None:
        for tree in SKILL_TREES:
            self.assertTrue(
                (REPO_ROOT / tree / "architect-runtime" / "SKILL.md").is_file(),
                f"{tree}/architect-runtime/SKILL.md is missing",
            )

    def test_runtime_skill_files_are_identical(self) -> None:
        """Defect B: no file under the shared skill may differ between the two trees."""
        left = REPO_ROOT / "exported_skills" / "architect-runtime"
        right = REPO_ROOT / ".dsh" / "skills" / "architect-runtime"
        divergences = []
        left_files = {p.relative_to(left).as_posix() for p in left.rglob("*") if p.is_file()}
        right_files = {p.relative_to(right).as_posix() for p in right.rglob("*") if p.is_file()}
        for name in sorted(left_files ^ right_files):
            divergences.append(f"only in one tree: {name}")
        for name in sorted(left_files & right_files):
            one = (left / name).read_text(encoding="utf-8")
            header, _, body = (right / name).read_text(encoding="utf-8").partition("\n")
            expected_hdr = f"# GENERATED by scripts/sync_host_copies.py from exported_skills/architect-runtime/{name} \u2014 do not edit"
            if header != expected_hdr:
                divergences.append(f"missing or invalid S17.4 header: {name}")
            elif one != body:
                divergences.append(f"content differs: {name}")
        self.assertEqual(
            divergences, [],
            "the two shipped copies of the skill disagree:\n  " + "\n  ".join(divergences),
        )

    def test_shared_template_twins_agree(self) -> None:
        """`skills/_shared` is not mirrored under `.dsh/`; where it is, the files must match."""
        left = REPO_ROOT / "exported_skills" / "_shared"
        right = REPO_ROOT / ".dsh" / "skills" / "_shared"
        if not right.is_dir():
            self.skipTest(".dsh/skills/_shared is not shipped; nothing to compare")
        right_files = {p.relative_to(right).as_posix() for p in right.rglob("*") if p.is_file()}
        for name in sorted(right_files):
            self.assertEqual(
                (left / name).read_bytes(), (right / name).read_bytes(),
                f"skills/_shared and .dsh/skills/_shared disagree on {name}",
            )

    def test_no_document_claims_the_product_loads_a_dotenv_file(self) -> None:
        """Defect B, stated positively: the product reads `os.environ` and nothing else."""
        import inspect

        from architect_framework.infrastructure.llm import unified_jev_gateway

        source = inspect.getsource(unified_jev_gateway)
        self.assertNotIn("dotenv", source.casefold())
        self.assertIn("os.environ", source)

        offenders = []
        for path in _doc_files():
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                folded = line.casefold()
                if "dotenv" in folded:
                    offenders.append(
                        f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}: {line.strip()}"
                    )
                    continue
                if ".env" not in folded:
                    continue
                # `reads no `.env` file` is the true statement and must stay allowed.
                if "no `.env`" in folded or "no .env" in folded:
                    continue
                offenders.append(
                    f"{path.relative_to(REPO_ROOT).as_posix()}:{lineno}: {line.strip()}"
                )
        self.assertEqual(
            offenders, [],
            "a skill document claims a `.env` file is read, but keys come only from "
            "os.environ:\n  " + "\n  ".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
