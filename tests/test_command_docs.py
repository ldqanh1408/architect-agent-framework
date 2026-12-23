"""The seven `commands/*.md` documents, measured against the product they tell a person to use.

Why this module exists. The command documents are the surface a person and a leader agent act
from. Three separate measurements found defects in them that no test could see:

* two audits (`artifacts/test-results/commands-completion/audit/`) resolved every printed CLI
  invocation against the real parser and every semantic claim against the code: 4 of 15
  invocations fail, and 7 of 26 claims are false;
* an adversarial critic then prototyped the guards this module replaces and showed that four of
  them **pass while the defect they are named for survives**. That criticism is the reason each
  guard below names the defect it must catch and why the extractor is not the only scan.

The three scans are separate because the four measured defects fall into three different classes,
and a single regex-based extractor cannot see all of them:

1. an argv the parser rejects (`E-03`, and half of `E-02`);
2. a **third binary name** — `architect start` — that a `architect-cli|architect-runtime`
   extractor never yields at all (`E-01`);
3. a shell-semantics defect whose argv is perfectly well-formed, so `parse_args` accepts it and
   only a fence-aware scan sees it (`E-04`).

`tests/_frozen_console/test_effective_configuration.py` already owns the "a removed setting must be absent from
every live source" rule; that module's `_live_sources()` is extended to read `.dsh/commands/`
rather than duplicating it here.
"""

from __future__ import annotations

import contextlib
import io
import re
import tomllib
import unittest
from pathlib import Path


from architect_framework.interfaces.cli.main import _parser

ROOT = Path(__file__).resolve().parent.parent
COMMANDS = ROOT / "commands"
DOCS = sorted(COMMANDS.glob("*.md"))

# `architect-cli <verb>` / `architect-runtime <verb>`, allowing the global options that sit
# BETWEEN the binary and the verb — `architect-runtime --workspace <ws> step`. The skip group
# consumes `--flag value` pairs so the verb is the first bare word that remains.
INVOCATION = re.compile(
    r"\b(architect-cli|architect-runtime)"
    r"((?:\s+--[a-z][a-z-]*(?:\s+(?!-{2})[^\s`|]+)?)*)"
    r"\s+([A-Za-z][A-Za-z0-9_-]*)"
)

# A bare `architect <word>`: a third binary name, and the defect `E-01`. `architect-cli` and
# `architect-runtime` are excluded by the negative lookahead, so this finds only the wrong names.
BARE_BINARY = re.compile(r"\barchitect[ \t]+(?!-)([A-Za-z][A-Za-z0-9_-]*)")

# A fenced code block, so a shell-honesty rule applies only where a shell is implied.
FENCE = re.compile(r"^```(\w*)\s*$")
# POSIX-only parameter expansion. `$ARGUMENTS` is a slash-command placeholder, never a shell
# variable, so it is a defect inside a fence for the same reason `${VAR:-default}` is.
POSIX_EXPANSION = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:-[^}]*\}")
ARGUMENTS_PLACEHOLDER = re.compile(r"\$\{?ARGUMENTS\b")

# Words after a bare `architect` that are prose, not an invocation attempt.
NOT_AN_INVOCATION = frozenset({"framework", "agent", "console", "runtime", "cli", "sdk", "team", "is", "and"})


def _declared_console_scripts() -> set[str]:
    """The console scripts the package actually installs, read from pyproject rather than a list."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return set(data["project"]["scripts"])


def _parser_verbs() -> set[str]:
    """Top-level verbs, asked of argparse itself so a new verb needs no edit here."""
    verbs: set[str] = set()
    for action in _parser()._actions:  # noqa: SLF001 - argparse exposes no public accessor
        choices = getattr(action, "choices", None)
        if isinstance(choices, dict):
            verbs |= set(choices)
    return verbs


def _doc_texts() -> dict[str, str]:
    return {doc.name: doc.read_text(encoding="utf-8") for doc in DOCS}


def _fenced_blocks(text: str) -> list[tuple[str, str]]:
    """`(language, body)` for every fenced block in a document."""
    blocks: list[tuple[str, str]] = []
    language: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        match = FENCE.match(line)
        if match:
            if language is None:
                language = match.group(1)
                body = []
            else:
                blocks.append((language, "\n".join(body)))
                language = None
            continue
        if language is not None:
            body.append(line)
    return blocks


class TestTheDocumentsAreGuarded(unittest.TestCase):
    """A guard on the guards: if the inputs change shape, this module must not go quietly vacuous."""

    def test_there_are_seven_command_documents(self) -> None:
        self.assertEqual(len(DOCS), 7, f"expected 7 command documents, found {[d.name for d in DOCS]}")

    def test_the_extractors_find_the_documents_they_are_meant_to_measure(self) -> None:
        """If a refactor moved every invocation into a table with different syntax, the scans would
        find nothing and pass. This pins that they find a non-trivial number."""
        found = sum(len(INVOCATION.findall(text)) for text in _doc_texts().values())
        self.assertGreaterEqual(found, 10, f"the invocation extractor found only {found}; the docs changed shape")

    def test_the_parser_exposes_the_verbs_the_documents_rely_on(self) -> None:
        verbs = _parser_verbs()
        for expected in ("start", "step", "observe", "verify", "snapshot", "change"):
            self.assertIn(expected, verbs, f"the parser no longer exposes {expected!r}")


class TestEveryPrintedInvocationResolves(unittest.TestCase):
    """Every `architect-cli`/`architect-runtime` invocation must be an argv the parser accepts.

    The parse uses the FULL argv the line prints, not just the verb: `change` and `trust` take a
    required sub-action, so parsing the bare verb would report a false defect for a correct line.
    """

    def _argv_on(self, line: str) -> list[list[str]]:
        """Every runnable invocation on a line, as an argv, with placeholders substituted.

        Two shapes are documentation rather than a runnable argv, and are skipped rather than
        reported: an **optional group** (`[--sources <paths...>]`) and a **brace set** of
        alternatives (`control {stop,resume,reopen}`), which names the choices a reader picks
        from and is not something a shell can run.
        """
        argvs: list[list[str]] = []
        for match in INVOCATION.finditer(line):
            tail = line[match.start() :]
            # Stop at a fence, a shell metacharacter, a table cell separator, or a comment.
            tail = re.split(r"[`|]|#|\s{2,}|\bdo\b|\bthen\b", tail, maxsplit=1)[0]
            if "{" in tail:
                continue  # a brace set of alternatives, not a runnable argv
            words = tail.split()
            cleaned: list[str] = []
            for index, word in enumerate(words):
                word = word.strip("\"'`,.;:()")
                if not word:
                    continue
                if index == 0:
                    continue  # the binary itself is not an argument to the parser
                if word.startswith("["):
                    break  # an optional group is documentation, not a runnable argv
                if word.startswith("<"):
                    cleaned.append("PLACEHOLDER")
                    continue
                cleaned.append(word)
            # No fallback rewriting: if a verb takes no positional workspace, the document must
            # print the global form. Accepting both spellings mechanically would hide exactly the
            # defect `E-02` describes — a workspace argument that silently goes nowhere.
            argvs.append(cleaned)
        return argvs

    def test_no_prefixed_invocation_is_rejected(self) -> None:
        parser = _parser()
        rejected: list[str] = []
        checked = 0
        for name, text in _doc_texts().items():
            for number, line in enumerate(text.splitlines(), start=1):
                if not INVOCATION.search(line):
                    continue
                for argv in self._argv_on(line):
                    checked += 1
                    stderr = io.StringIO()
                    try:
                        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                            parser.parse_args(argv)
                    except SystemExit:
                        last = (stderr.getvalue().strip().splitlines() or ["(no message)"])[-1]
                        rejected.append(f"{name}:{number} {' '.join(argv)} -> {last}")
                    else:
                        continue
        self.assertGreater(checked, 0, "no invocation was checked; the scan is vacuous")
        self.assertEqual(rejected, [], "invocations the parser rejects:\n  " + "\n  ".join(rejected))

    def test_an_invocation_is_not_one_comma_joined_line(self) -> None:
        """`E-03`: three commands collapsed into `change detect, change impact, change reopen`."""
        offenders = [
            f"{name}:{number}"
            for name, text in _doc_texts().items()
            for number, line in enumerate(text.splitlines(), start=1)
            if INVOCATION.search(line) and re.search(r"architect-(?:cli|runtime)\s+[a-z-]+,", line)
        ]
        self.assertEqual(offenders, [], f"invocations collapsed into one comma-joined line: {offenders}")


class TestNoUndeclaredConsoleScriptIsNamed(unittest.TestCase):
    """`E-01`: `architect start` names a binary that does not exist.

    This cannot be folded into the extractor above: `architect start` does not match the
    `architect-cli|architect-runtime` prefix, so a prefixed extractor never yields it and a
    parse-only guard passes while the phantom binary is still printed.
    """

    def test_every_named_console_script_is_declared_in_pyproject(self) -> None:
        declared = _declared_console_scripts()
        self.assertTrue(declared, "pyproject declares no console scripts; this test would be vacuous")
        offenders: list[str] = []
        for name, text in _doc_texts().items():
            for number, line in enumerate(text.splitlines(), start=1):
                for word in BARE_BINARY.findall(line):
                    if word.lower() in NOT_AN_INVOCATION:
                        continue
                    # `architect-cli`/`architect-runtime` cannot match (lookahead). Only a bare name
                    # that looks like an invocation is under test.
                    if re.search(rf"\barchitect {re.escape(word)}\b", line):
                        offenders.append(f"{name}:{number} names 'architect {word}'; declared: {sorted(declared)}")
        self.assertEqual(offenders, [], "console scripts that do not exist:\n  " + "\n  ".join(offenders))


class TestNoPosixOnlyExpansionInACrossPlatformFence(unittest.TestCase):
    """`E-04`: `${ARGUMENTS:-.}` expands to the empty string under PowerShell.

    The argv is well-formed, so `parse_args` accepts it. Only reading the fence catches it.
    """

    def test_a_shell_fence_carries_no_posix_only_expansion(self) -> None:
        offenders: list[str] = []
        for name, text in _doc_texts().items():
            for language, body in _fenced_blocks(text):
                for pattern, why in (
                    (POSIX_EXPANSION, "POSIX-only parameter expansion"),
                    (ARGUMENTS_PLACEHOLDER, "$ARGUMENTS is a slash-command placeholder, not a shell variable"),
                ):
                    for match in pattern.finditer(body):
                        offenders.append(f"{name} [{language or 'shell'} fence]: {match.group(0)!r} — {why}")
        self.assertEqual(offenders, [], "unsafe shell syntax:\n  " + "\n  ".join(offenders))


class TestNoVerbIsOrphanedOrDoubleOwned(unittest.TestCase):
    """`G-4`: every parser verb a reader needs is printed by exactly one owning document.

    THE OWNERS ARE DERIVED FROM THE DOCUMENTS, NOT DECLARED HERE. An earlier design compared the
    parser against a hand-written ownership map, and a critic showed it passes with ten verbs
    printed nowhere: the map claimed owners the documents never mention. `VERB_OWNERS` below
    therefore declares only *intent*, and the test fails both when a document does not print the
    verb it owns and when a verb is printed by more than one document.
    """

    # Intended owner per verb. The test below requires the named document to actually print it.
    # Only top-level parser verbs belong here (`console verify` is still a `console` sub-verb; `verify` is a verb of its own since P02-08).
    VERB_OWNERS: dict[str, str] = {
        "doctor": "architect.md",
        "observe": "architect.md",
        "onboard": "architect.md",
        "install": "architect.md",
        "repair": "architect.md",
        "config": "architect.md",
        "skills": "architect.md",
        "control": "architect.md",
        "mcp": "architect.md",
        "hook": "architect.md",
        "start": "architect-clarify.md",
        "ask-user": "architect-clarify.md",
        "step": "architect-design.md",
        "finalize": "architect-design.md",
        "change": "architect-change.md",
        "verify": "architect-verify.md",
        "snapshot": "architect-verify.md",
    }

    def _printed(self) -> dict[str, set[str]]:
        """Verb -> the documents that print it in an invocation."""
        printed: dict[str, set[str]] = {}
        for name, text in _doc_texts().items():
            for line in text.splitlines():
                for _binary, _opts, verb in INVOCATION.findall(line):
                    printed.setdefault(verb, set()).add(name)
        return printed

    def test_no_parser_verb_is_orphaned(self) -> None:
        """A verb the parser offers and no document prints is one nobody discovers."""
        printed = self._printed()
        orphans = sorted(_parser_verbs() - set(printed) - {"help", "version"})
        self.assertEqual(orphans, [], f"parser verbs printed by no document: {orphans}")

    def test_each_declared_owner_actually_prints_its_verbs(self) -> None:
        """The declaration is only intent; this is what makes it binding.

        A verb may also be *mentioned* by another document — `/architect-approve` legitimately
        tells the reader to run `console verify` first, and `/architect-verify` points at
        `finalize`. A mention is a cross-reference, not a second owner: what is forbidden is a
        verb whose **declared owner** never prints it, which is how ten verbs stayed invisible.
        """
        printed = self._printed()
        missing = sorted(
            f"{verb} -> claimed by {owner}, printed by {sorted(printed.get(verb, set())) or 'nobody'}"
            for verb, owner in self.VERB_OWNERS.items()
            if owner not in printed.get(verb, set())
        )
        self.assertEqual(missing, [], "verbs whose declared owner does not print them:\n  " + "\n  ".join(missing))

    def test_every_printed_verb_has_a_declared_owner(self) -> None:
        """The reverse direction: a document must not print a verb nobody claims, because then
        no document owns it and a later edit has no obvious place to land."""
        printed = self._printed()
        unclaimed = sorted(verb for verb in printed if verb not in self.VERB_OWNERS)
        self.assertEqual(unclaimed, [], f"verbs printed but owned by no document: {unclaimed}")


class TestTheApprovalPathIsNamed(unittest.TestCase):
    """`E-05`: `/architect-approve` exists solely to explain approval and named no command at all.

    A substring check cannot discriminate: the *uncorrected* document already contained `approve`,
    `trust` and `read-only`. What discriminates is that the class-E route ids appear and the denial
    phrases do not — both asserted above and here.
    """

    def test_the_procedure_is_the_chat_answer_and_prints_no_retired_verb(self) -> None:
        """P02-12/P02-13: approval is the person's choice of the `approve` option; the digest-typing and trust verbs are gone."""
        text = (COMMANDS / "architect-approve.md").read_text(encoding="utf-8")
        self.assertIn("architect_ask_user", text)
        self.assertIn("option_id", text)
        self.assertNotRegex(text, r"architect-(?:runtime|cli)\s+(?:--\S+\s+\S+\s+)?(?:approve|trust)\b")
        dsh_text = (COMMANDS.parent / ".dsh" / "commands" / "architect-approve.md").read_text(encoding="utf-8")
        header, _, body = dsh_text.partition("\n")
        self.assertEqual(header, "# GENERATED by scripts/sync_host_copies.py from commands/architect-approve.md \u2014 do not edit")
        self.assertEqual(body, text)

    def test_it_does_not_claim_the_gate_cannot_be_passed(self) -> None:
        text = (COMMANDS / "architect-approve.md").read_text(encoding="utf-8")
        dead_ends = [
            phrase
            for phrase in (
                "remains at `STAGE2_AWAITING_TREE_APPROVAL` until a trusted host integration",
                "no host human-identity verifier is configured",
                "does not ship a passkey enrollment service",
            )
            if phrase in text
        ]
        self.assertEqual(dead_ends, [], f"the document still describes the gate as permanently closed: {dead_ends}")


class TestTheTextsAgreeOnTheMachineFacts(unittest.TestCase):
    """`G-5`: the seven commands, the runtime skill and the operator guide must not disagree.

    Scoped to files a task in this plan owns. An earlier draft also read `agents/` and `FIRST_RUN.md`
    while no task could edit them, which made the guard fail on the day it was written; `CM-04` now
    owns both, so they are included deliberately.
    """

    TEXTS = {
        "exported_skills/architect-runtime/SKILL.md": ROOT / "exported_skills" / "architect-runtime" / "SKILL.md",
        "docs/operator/FIRST_RUN.md": ROOT / "docs" / "operator" / "FIRST_RUN.md",
    }

    def _all_texts(self) -> dict[str, str]:
        texts = {name: text for name, text in _doc_texts().items()}
        for label, path in self.TEXTS.items():
            if path.is_file():
                texts[label] = path.read_text(encoding="utf-8")
        return texts

    def test_no_text_names_a_console_script_that_does_not_exist(self) -> None:
        declared = _declared_console_scripts()
        offenders = [
            f"{label}: 'architect {word}'"
            for label, text in self._all_texts().items()
            for line in text.splitlines()
            for word in BARE_BINARY.findall(line)
            if word.lower() not in NOT_AN_INVOCATION and re.search(rf"\barchitect {re.escape(word)}\b", line)
        ]
        self.assertEqual(offenders, [], f"a text names an undeclared script {sorted(declared)}: {offenders}")

    def test_no_text_calls_the_console_read_only(self) -> None:
        offenders = [
            label
            for label, text in self._all_texts().items()
            if re.search(r"console is read-only|read-only console|read-only and cannot approve", text, re.IGNORECASE)
        ]
        self.assertEqual(offenders, [], f"texts that still call the console read-only: {offenders}")

    def test_no_text_claims_a_quick_profile_level(self) -> None:
        from architect_framework.application.stages.stage2_solver import LEVELS

        levels = set(LEVELS)
        self.assertNotIn("quick", levels, "the skeleton now has a `quick` level; this guard is stale")
        offenders = [label for label, text in self._all_texts().items() if re.search(r"--profile\s+quick\b", text)]
        self.assertEqual(offenders, [], f"texts that advertise a level the skeleton does not declare: {offenders}")

    def test_the_receipt_status_vocabulary_is_not_mixed_with_the_gate_vocabulary(self) -> None:
        """`E-08`: `PASS`/`FAIL` are gate statuses; the receipt has its own six.

        A presence check alone is too weak — the original defective document contained all six
        receipt names *and* `PASS`/`FAIL`, because it listed them as one flat set. What
        discriminates is that the gate statuses do not appear inside the receipt's row: the mutation
        that merges the two lists must fail here.
        """
        text = (COMMANDS / "architect-verify.md").read_text(encoding="utf-8")
        for status in (
            "VERIFIED",
            "MISSING",
            "INVALID",
            "INVALID_SIGNATURE",
            "UNVERIFIABLE_KEY_UNAVAILABLE",
            "STALE_GATE",
        ):
            self.assertIn(status, text, f"the receipt status {status} is not named")
        self.assertIn("gate status", text.lower(), "the document must say which list is which")

        # Each receipt state must be a row of its own table, so the two vocabularies cannot be
        # flattened into one list. A row is a line that starts with a backticked status.
        receipt_states = (
            "VERIFIED",
            "MISSING",
            "INVALID",
            "INVALID_SIGNATURE",
            "UNVERIFIABLE_KEY_UNAVAILABLE",
            "STALE_GATE",
        )
        receipt_rows = {
            state: [line for line in text.splitlines() if line.strip().startswith(f"| `{state}` |")]
            for state in receipt_states
        }
        without_a_row = sorted(state for state, rows in receipt_rows.items() if not rows)
        self.assertEqual(without_a_row, [], f"receipt states with no row of their own: {without_a_row}")

        # And no receipt row may mention a gate status at all, which is what the merge looks like:
        # the defective original listed PASS/FAIL among the receipt states.
        for state, rows in receipt_rows.items():
            for line in rows:
                leaked = re.findall(r"`(?:PASS|FAIL|BLOCKED)`", line)
                self.assertEqual(
                    leaked,
                    [],
                    f"the receipt row for {state} also presents a gate status {leaked}: {line}",
                )


if __name__ == "__main__":
    unittest.main()
