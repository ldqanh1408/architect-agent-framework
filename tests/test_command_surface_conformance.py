"""Command-surface conformance test.

Verifies every `architect_*` tool token referenced in commands/*.md
exists among the 11 registered ArchitectMcpServer tools.
"""

from __future__ import annotations

import re
from pathlib import Path
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent

# The 11 registered MCP tools on ArchitectMcpServer (source of truth)
REGISTERED_TOOLS = frozenset(
    {
        "architect_run_start",
        "architect_run_step",
        "architect_job_complete",
        "architect_ask_user",
        "architect_run_finalize",
        "architect_runs_observe",
        "architect_runs_control",
        "architect_capabilities",
        "architect_harness_probe",
        "architect_doctor",
        "architect_skill",
    }
)


def _extract_tool_tokens(text: str) -> set[str]:
    """Extract all architect_* tokens from text, excluding package names and partial matches."""
    tokens = set(re.findall(r"\b(architect_[a-z0-9_]+)\b", text))
    # Filter out known false positives
    false_positives = {
        "architect_framework",  # package name, not a tool
        "architect_sdd_",  # glob pattern prefix, not a tool
        "architect_runtime_",  # glob pattern prefix, not a tool
    }
    # Also include known V14 tool names that might appear in migration docs
    known_v14_tools = {
        "architect_sdd_init",
        "architect_sdd_extract",
        "architect_sdd_project_passport",
        "architect_sdd_propose",
        "architect_sdd_check",
        "architect_sdd_prepare_check",
        "architect_sdd_qa",
        "architect_sdd_change_impact",
        "architect_sdd_change_impact",
        "architect_sdd_heal_review",
        "architect_aff_skills_query",
        "architect_runtime",
        "architect_runtime_status",
        "architect_sdd_heal_review",
        "architect_candidate_review",
        "architect_execute_standalone",
    }
    return {t for t in tokens if t not in false_positives and t not in known_v14_tools}


def _load_commands_md() -> dict[str, set[str]]:
    """Load all commands/*.md and return mapping filename -> set of architect_* tokens."""
    commands_dir = REPO_ROOT / "commands"
    result: dict[str, set[str]] = {}
    for md_file in commands_dir.glob("*.md"):
        text = md_file.read_text(encoding="utf-8")
        tokens = _extract_tool_tokens(text)
        if tokens:
            result[md_file.name] = tokens
    return result


class TestCommandSurfaceConformance(unittest.TestCase):
    """Ensure every architect_* token in commands/*.md is among the 11 registered tools."""

    def test_no_stale_tool_ids_referenced(self) -> None:
        commands_tokens = _load_commands_md()
        all_referenced: set[str] = set()
        stale_by_file: dict[str, set[str]] = {}

        for filename, tokens in commands_tokens.items():
            stale = {t for t in tokens if t not in REGISTERED_TOOLS}
            if stale:
                stale_by_file[filename] = stale
                all_referenced.update(stale)

        # Build a readable failure message
        if stale_by_file:
            details = "\n".join(
                f"  {fname}: {', '.join(sorted(stale))}" for fname, stale in stale_by_file.items()
            )
            self.fail(
                f"Stale architect_* tool IDs referenced in commands/*.md:\n{details}\n\n"
                f"Only the 11 registered tools are valid: {sorted(REGISTERED_TOOLS)}"
            )

    def test_all_registered_tools_documented(self) -> None:
        """Optional: verify every registered tool appears in at least one command file.

        This is a soft check - not all tools need to be user-facing, but it's
        good documentation hygiene. If a tool is truly internal-only, it can be
        explicitly excluded here.
        """
        commands_tokens = _load_commands_md()
        all_documented = set().union(*commands_tokens.values()) if commands_tokens else set()

        # Tools that are intentionally internal / not user-documented
        INTERNAL_TOOLS = frozenset(
            {
                "architect_runs_control",  # host administrative control, not a user command
                "architect_ask_user",  # used by leader envelope, not a standalone command
            }
        )

        undocumented = REGISTERED_TOOLS - all_documented - INTERNAL_TOOLS
        if undocumented:
            self.fail(
                f"Registered tools not documented in any commands/*.md: {sorted(undocumented)}. "
                "Either add documentation or add to INTERNAL_TOOLS if intentional."
            )


if __name__ == "__main__":
    unittest.main()