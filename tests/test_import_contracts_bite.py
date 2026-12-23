"""The boundary rules must BITE: a rule that cannot fail is not a rule, it is a comment.

THE DEFECT THIS FILE EXISTS FOR. `scripts/check_import_contracts.py`'s `no-host-sdk-in-core` rule lists four
forbidden imports - `anthropic`, `openai`, `claude_agent_sdk`, `openai_agents` - and for a while all four were DEAD.
`check_import_contracts.py` filtered every import that was not one of the package's own modules out of the comparison
BEFORE the forbidden loop ran, so a third-party name in a `forbidden` list could never match. The gate printed
`IMPORT_CONTRACTS=PASS` on a tree where a `domain/` module imported a host SDK. A later commit moved the filter so it
applies only to the rule's SOURCE matching; this file makes sure that fix cannot be quietly undone.

WHY A TEST AND NOT JUST THE FIX. The visible symptom was a passing gate, and a passing gate is indistinguishable from a
correct tree. Reading the script was not enough either: the filter looked reasonable at a glance, and the rules looked
enforced. So this test does what the audit did - it puts a real `import anthropic` into a real module under
`architect_framework/domain/` in a TEMP COPY of the tree, runs the real checker, and requires `IMPORT_CONTRACTS=FAIL`
naming `no-host-sdk-in-core`. If the filter ever regrows over the forbidden loop, this goes red.

IT RUNS ON A COPY ON PURPOSE. Nothing under `architect_framework/` may be written by a test: `py_files` is capped and a
concurrent run must never see an injected module. The copy holds exactly what the checker reads - the package and the
script itself - so the probe cannot interfere with the real tree.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "architect_framework"
CHECKER = ROOT / "scripts" / "check_import_contracts.py"
RULE_ID = "no-host-sdk-in-core"
PROBE_RELATIVE = "architect_framework/domain/models/_boundary_probe.py"


def _forbidden_imports() -> list[str]:
    """The rule's own forbidden list, read from the checker module so this test cannot drift from what it protects."""
    spec = importlib.util.spec_from_file_location("check_import_contracts_bite_src", CHECKER)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for rule in getattr(mod, "RULES", ()):
        if isinstance(rule, dict) and rule.get("id") == RULE_ID:
            return [str(name) for name in (rule.get("forbidden") or [])]
    raise AssertionError(f"{RULE_ID} is not declared in {CHECKER.name}; the rule this test guards is gone")


def _copy_tree(destination: Path) -> None:
    """Exactly what the checker reads, so the probe runs against the real rules rather than a restatement of them."""
    shutil.copytree(PACKAGE, destination / "architect_framework")
    (destination / "scripts").mkdir()
    shutil.copy2(CHECKER, destination / "scripts" / CHECKER.name)


def _run_checker(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(root / "scripts" / CHECKER.name)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(root),
        check=False,
    )


def test_the_rule_declares_forbidden_host_sdks():
    """A rule with an empty forbidden list would pass every injection below for the wrong reason."""
    forbidden = _forbidden_imports()
    assert forbidden, f"{RULE_ID} declares no forbidden imports, so nothing about it can fail"
    assert "anthropic" in forbidden, f"the measured injection target is no longer forbidden: {forbidden}"


def test_a_clean_copy_passes_so_the_injection_is_the_only_difference(tmp_path):
    """The control. Without it, a FAIL caused by a broken copy would read as the rule working."""
    _copy_tree(tmp_path)
    result = _run_checker(tmp_path)
    assert "IMPORT_CONTRACTS=PASS" in result.stdout + result.stderr, (
        "the unmodified copy does not pass, so the injection test below would prove nothing:\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


@pytest.mark.parametrize("forbidden_import", _forbidden_imports())
def test_each_forbidden_host_sdk_makes_the_rule_fire(tmp_path, forbidden_import):
    """The measured defect, one forbidden name at a time: the rule must name itself and fail the gate.

    Parametrised over the contract's own list rather than over a copy in this file, so a fifth host SDK added to the
    rule is covered the day it is added - and a dead entry is caught rather than assumed live.
    """
    _copy_tree(tmp_path)
    probe = tmp_path / PROBE_RELATIVE
    probe.write_text(
        f"import {forbidden_import}\n\nNAME = {forbidden_import}.__name__\n", encoding="utf-8", newline="\n"
    )

    result = _run_checker(tmp_path)
    output = result.stdout + result.stderr

    assert "IMPORT_CONTRACTS=FAIL" in output, (
        f"importing {forbidden_import} in {PROBE_RELATIVE} left the gate passing, so {RULE_ID} is DEAD:\n{output}"
    )
    assert RULE_ID in output, f"the gate failed but did not name {RULE_ID}:\n{output}"
    assert forbidden_import in output, f"the refusal does not name the import it refused:\n{output}"
    assert result.returncode != 0, "the gate reported FAIL but exited 0"
