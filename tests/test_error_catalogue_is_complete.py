"""The error catalogue is complete in BOTH directions, re-derived from the tree on every run.

THE CLAIM THIS PROTECTS. `architect_framework/domain/errors.py:3` states "Every error maps to a canonical error code
defined in contracts/error-catalog.yml". That was false for two releases: 61 codes the package emitted had no entry, and
4 entries named codes nothing could emit. The gap survived because the sweep could only assert "a surface does not invent
a code" - the catalogue's scope was unstated, so "complete" could not even be asked. `contracts/error-catalog.yml` now
states the scope, and this file holds the tree to it.

THE SCOPE. The product is what the wheel carries (`[tool.aaf.package]` in pyproject.toml); the frozen Console is outside
it (P02-10). `tests/package_support.spelled_error_codes()` is the one definition of that scope and of the extraction, and
the cross-surface sweep's error-code fact reads the same function (P05-30).

WHY ITS OWN FILE RATHER THAN THE SWEEP. The sweep compares consumers of a fact; this compares the catalogue to the code
that raises into it, which is a different question with a different failure mode. Keeping it separate also means the
claim in `errors.py` has a guard that is findable by searching for the claim.

WHAT A HOLLOW ENTRY LOOKS LIKE HERE, AND WHY THESE ASSERTIONS EXCLUDE IT. A catalogue row added only to silence a failure
would carry placeholder text. So every entry must state a non-empty `safe_diagnostics` and a non-empty `next_action`
that is longer than a token, and every `recovery.cli` must name a command the CLI actually has. A row saying "fix it" or
naming a sub-command that does not exist fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.package_support import load_layout, shipped_python_files, spelled_error_codes

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "contracts" / "error-catalog.yml"

# Nothing in the catalogue may be shorter than this and still be an instruction a person can follow.
MIN_NEXT_ACTION = 40


def catalog() -> dict[str, dict]:
    return yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8"))["errors"]


def spelled_codes() -> set[str]:
    """Every code the shipped product spells: what the wheel carries (`[tool.aaf.package]`), read from the AST."""
    return spelled_error_codes()


def cli_subcommands() -> set[str]:
    """The verbs the CLI parser actually offers, so a recovery cannot name a command that does not exist."""
    from architect_framework.interfaces.cli.main import _parser

    parser = _parser()
    verbs: set[str] = set()
    for action in parser._actions:
        choices = getattr(action, "choices", None)
        if choices and getattr(action, "dest", "") == "command":
            verbs |= {str(name) for name in choices}
    return verbs


def test_every_code_the_package_spells_is_declared():
    """Direction one: no module may emit a code the catalogue does not describe."""
    undeclared = sorted(spelled_codes() - set(catalog()))
    assert undeclared == [], (
        "these codes are emitted by the shipped package and declared by no catalogue entry, so an operator who hits "
        f"one has no guidance: {undeclared}"
    )


def test_every_declared_code_is_actually_spelled():
    """Direction two: a declared code nothing emits is vocabulary for an error that cannot happen."""
    unspelled = sorted(set(catalog()) - spelled_codes())
    assert unspelled == [], (
        "these codes are declared and no module can ever emit them, so the catalogue describes errors that cannot "
        f"occur: {unspelled}"
    )


def test_the_two_counts_agree():
    """Stated separately because it is the sentence `domain/errors.py` makes, and a reader should see it asserted."""
    declared, spelled = set(catalog()), spelled_codes()
    assert len(declared) == len(spelled), f"catalogue declares {len(declared)} codes, package spells {len(spelled)}"


def test_every_entry_carries_an_action_a_person_can_take():
    """The guard against a row added to silence a test: it must say what to do, at length, and not in placeholder."""
    problems = []
    for code, entry in catalog().items():
        for field in ("severity", "retryable", "category", "safe_diagnostics", "next_action"):
            if entry.get(field) in (None, ""):
                problems.append(f"{code}: no {field}")
        action = str(entry.get("next_action") or "").strip()
        if len(action) < MIN_NEXT_ACTION:
            problems.append(
                f"{code}: next_action is {len(action)} characters, too short to be an instruction: {action!r}"
            )
        if str(entry.get("safe_diagnostics") or "").strip().lower() in {"", "todo", "tbd", "n/a"}:
            problems.append(f"{code}: safe_diagnostics is a placeholder")
    assert problems == [], "catalogue entries that say nothing:\n  " + "\n  ".join(problems)


def test_every_recovery_command_names_a_real_cli_verb():
    """A recovery is only guidance if the command exists. This is what separates an entry from an assurance."""
    verbs = cli_subcommands()
    assert "observe" in verbs, "the CLI parser did not yield its verbs; this check would pass vacuously"
    problems = []
    for code, entry in catalog().items():
        recovery = entry.get("recovery") or {}
        command = str(recovery.get("cli") or "")
        if not command:
            continue
        tokens = command.split()
        if not tokens or not tokens[0].startswith("architect-cli"):
            problems.append(f"{code}: recovery.cli is {command!r}, which is not an architect-cli invocation")
            continue
        verb = tokens[1] if len(tokens) > 1 else ""
        if verb not in verbs:
            problems.append(f"{code}: recovery.cli names sub-command {verb!r}, which the CLI does not offer")
    assert problems == [], "recovery commands that cannot be run:\n  " + "\n  ".join(problems)


def test_every_entry_states_whether_it_is_retryable():
    """`retryable` decides whether a caller may repeat the work, so it must be a real boolean, not a missing key."""
    for code, entry in catalog().items():
        assert isinstance(entry.get("retryable"), bool), (
            f"{code}: retryable is {entry.get('retryable')!r}, not a boolean"
        )


def test_the_catalogue_states_its_own_scope():
    """Completeness only means something against a stated scope; this is where that scope lives."""
    head = CATALOG_PATH.read_text(encoding="utf-8")
    assert "COMPLETE set of codes the product may emit" in head, (
        "the catalogue no longer says it is the complete set of codes the product may emit, so the completeness "
        "assertions above no longer mean what they say"
    )


def test_every_recovery_names_a_real_mcp_tool():
    """The same rule for the MCP surface: a recovery pointing at a tool that does not exist is an assurance."""
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    declared = set(ArchitectMcpServer.tool_table())
    assert declared, "ArchitectMcpServer declares no MCP tools; this check would pass vacuously"

    problems = []
    named = 0
    for code, entry in catalog().items():
        mcp = (entry.get("recovery") or {}).get("mcp") or {}
        tool = str(mcp.get("tool") or "")
        if not tool:
            continue
        named += 1
        if tool not in declared:
            problems.append(f"{code}: recovery names MCP tool {tool!r}, which the product does not declare")
    assert named >= 5, f"only {named} recoveries name an MCP tool; the check is barely measuring anything"
    assert problems == [], "recoveries that name a tool that does not exist:\n  " + "\n  ".join(problems)


@pytest.mark.parametrize("code", ["ERR-STATE-CORRUPT", "ERR-RUN-STOPPED"])
def test_a_declared_code_is_really_reachable(code):
    """Spot-check that the completeness is real: these live codes are emitted by live paths, not by a docstring."""
    tree_codes = spelled_codes()
    assert code in tree_codes, f"{code} is declared but this tree no longer spells it"


def test_the_scope_is_the_wheel_and_holds_no_excluded_path_part():
    """P05-30: the files scanned are the wheel's .py files; none has a path part the layout excludes."""
    layout = load_layout()
    excluded = set(layout["excluded_path_parts"])
    files = shipped_python_files(layout)
    assert files, "the wheel scope is empty; the completeness checks would pass vacuously"
    assert [rel for rel in files if excluded & set(Path(rel).parts)] == []


def test_a_code_only_the_frozen_console_spells_is_not_counted():
    """The Console spells ERR-CONSOLE-TOKEN-REQUIRED; the wheel does not carry the Console, so it is not a product code."""
    console_path = ROOT / "architect_framework" / "console" / "commands.py"
    if not console_path.is_file():
        pytest.skip("frozen Console excluded from public repo")
    console = console_path.read_text(encoding="utf-8")
    assert "ERR-CONSOLE-TOKEN-REQUIRED" in console, "the probe code moved; pick another Console-only code"
    assert "ERR-CONSOLE-TOKEN-REQUIRED" not in spelled_codes()


def test_a_code_a_shipped_skill_script_spells_is_counted():
    """skills/ is a runtime data root of the wheel, so a code its scripts raise is a product code."""
    assert "ERR-CONTRACT-FITNESS-PREFIX" in spelled_codes()
