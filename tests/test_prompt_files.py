"""SPEC_19 prompt-file guard (S19.2 rules 1-6, S19.3, S19.4, S19.5, S19.6, S19.7).

Verifies agents/*.md, commands/*.md, skills/architect-runtime/SKILL.md, ONBOARDING.md,
and .github/ISSUE_TEMPLATE/*.{md,yml} against live product registries (built plugin
bundle members, MCP tool table, CLI argparse parser, error-catalog.yml, agents/, VERSION).
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from architect_framework.domain.models.agent_roles import parse_agent_front_matter
from architect_framework.interfaces.cli.main import _parser
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from scripts.build_plugin_bundle import _selected
from scripts.package_wheel import _read_metadata

ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = ROOT / "agents"
COMMANDS_DIR = ROOT / "commands"
SKILL_MD = ROOT / "exported_skills" / "architect-runtime" / "SKILL.md"
ONBOARDING_MD = ROOT / "ONBOARDING.md"
ISSUE_TEMPLATES_DIR = ROOT / ".github" / "ISSUE_TEMPLATE"

AGENT_FILES = sorted(AGENTS_DIR.glob("*.md"))
COMMAND_FILES = sorted(COMMANDS_DIR.glob("*.md"))
ISSUE_TEMPLATE_FILES = sorted([*ISSUE_TEMPLATES_DIR.glob("*.md"), *ISSUE_TEMPLATES_DIR.glob("*.yml")])
PROMPT_FILES = [*AGENT_FILES, *COMMAND_FILES, SKILL_MD, ONBOARDING_MD, *ISSUE_TEMPLATE_FILES]

# S19.2 rule 6 size caps
AGENT_MAX_LINES = 120
COMMAND_MAX_LINES = 90
SKILL_MAX_LINES = 160

# S19.2 rule 5 front-matter allowlists
AGENT_FRONT_MATTER_ALLOWED = frozenset({"name", "description", "tools", "role", "stages"})
AGENT_FRONT_MATTER_REQUIRED = frozenset({"name", "description", "tools", "role", "stages"})
COMMAND_FRONT_MATTER_ALLOWED = frozenset({"description", "argument-hint", "allowed-tools"})
COMMAND_FRONT_MATTER_REQUIRED = frozenset({"description", "argument-hint"})

# S19.3 exact P02-24 Claude Code plugin MCP tool prefix
MCP_TOOL_PREFIX = "mcp__plugin_architect-agent-framework_architect-runtime__"
JOB_COMPLETE_MCP = f"{MCP_TOOL_PREFIX}architect_job_complete"

AUTHOR_AGENTS = frozenset({"system-architect-agent", "requirement-clarifier-agent"})
READ_ONLY_WORKERS = frozenset(
    {
        "spec-critic-agent",
        "consistency-auditor-agent",
        "harvest-auditor-agent",
        "harvester-analyst-agent",
    }
)
WRITE_OR_SHELL_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "PowerShell"})

# S19.4 / S19.5 / S19.6 required H2 headings in order
WORKER_HEADINGS = [
    "Your job",
    "What you receive",
    "How to work",
    "What you may write",
    "How to finish",
    "Never",
    "Role checklist",
]
COMMAND_HEADINGS = [
    "What this does",
    "Steps",
    "Show the user",
    "If it fails",
]
SKILL_HEADINGS = [
    "Your role",
    "The loop",
    "Answering requests",
    "How every reply ends",
    "Never",
    "Harness notes",
]
LOOP_ACTIONS = ("DISPATCH", "ASK_USER", "WAIT", "FINALIZE", "BLOCKED")

# S19.2 rule 2 banned terms (case-insensitive)
BANNED_MECHANISM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("passkey", re.compile(r"\bpasskey\w*\b", re.IGNORECASE)),
    ("WebAuthn", re.compile(r"\bwebauthn\b", re.IGNORECASE)),
    ("attestation", re.compile(r"\battestation\w*\b", re.IGNORECASE)),
    ("Console", re.compile(r"\bconsole\b", re.IGNORECASE)),
    ("digest typing", re.compile(r"\bdigest[\s-]+typing\b", re.IGNORECASE)),
    ("V15", re.compile(r"\bv15\b", re.IGNORECASE)),
    ("V16", re.compile(r"\bv16\b", re.IGNORECASE)),
)

# S19.2 rule 3 drifting count patterns
DRIFT_COUNT_RE = re.compile(
    r"\b(?:\d+|eleven|twelve|nineteen)\s+"
    r"(?:registered\s+|open-ended\s+|closed-set\s+|architectural\s+|MCP\s+)*"
    r"(?:domains?|leaves|tasks?|tools?)\b|\b\d+-tool\b",
    re.IGNORECASE,
)

REPO_PATH_PREFIXES = (
    "contracts/",
    "agents/",
    "commands/",
    "exported_skills/",
    "scripts/",
    "architect_framework/",
    "hooks/",
    ".claude-plugin/",
    ".codex-plugin/",
)
STANDALONE_BUNDLE_DOCS = frozenset({"ONBOARDING.md", "README.md", "VERSION"})

CLI_INVOCATION_RE = re.compile(
    r"\b(?:architect-cli|architect-runtime)"
    r"((?:[ \t]+--[a-z][a-z-]*(?:[ \t]+(?!-{2})[^\s`|]+)?)*)"
    r"[ \t]+([A-Za-z][A-Za-z0-9_-]*)"
    r"(?:[ \t]+([A-Za-z][A-Za-z0-9_-]*))?"
)
ERROR_CODE_RE = re.compile(r"\bERR-[A-Z0-9]+(?:-[A-Z0-9]+)+\b")
MCP_PREFIXED_RE = re.compile(r"\bmcp__[A-Za-z0-9_-]+__[A-Za-z0-9_]+\b")
TOOL_TOKEN_RE = re.compile(r"\barchitect_[a-z0-9_]+\b")
AGENT_NAME_RE = re.compile(r"(?<![a-z0-9-])(?:architect-leader|[a-z][a-z0-9-]*-agent)(?![a-z0-9-])")
SEMVER_RE = re.compile(r"\b\d+\.\d+\.\d+\b")


def _split_front_matter(text: str, path: Path) -> tuple[dict, str]:
    lines = text.splitlines()
    assert lines and lines[0].strip() == "---", f"{path.name}: missing YAML front matter"
    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), -1)
    assert end_idx > 0, f"{path.name}: unterminated YAML front matter"
    raw_yaml = "\n".join(lines[1:end_idx])
    parsed = yaml.safe_load(raw_yaml)
    assert isinstance(parsed, dict), f"{path.name}: front matter must be a YAML mapping"
    body = "\n".join(lines[end_idx + 1 :])
    return parsed, body


def _h2_headings(body: str) -> list[str]:
    return [line[3:].strip() for line in body.splitlines() if line.startswith("## ")]


def _parse_tools_field(raw: object) -> list[str]:
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    return []


def _registered_tools() -> set[str]:
    return set(ArchitectMcpServer.tool_table())


def _parser_verbs_and_subs() -> tuple[set[str], dict[str, set[str]]]:
    parser = _parser()
    verbs: set[str] = set()
    subs: dict[str, set[str]] = {}
    for action in parser._actions:  # noqa: SLF001
        if getattr(action, "dest", "") == "command" and isinstance(action.choices, dict):
            verbs = set(action.choices)
            for name, subparser in action.choices.items():
                for inner in getattr(subparser, "_actions", []):  # noqa: SLF001
                    if getattr(inner, "dest", "") == f"{name}_action" and inner.choices:
                        subs[name] = set(inner.choices)
    return verbs, subs


def _catalog_error_codes() -> set[str]:
    data = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))
    errors = data.get("errors", [])
    if isinstance(errors, dict):
        return set(errors)
    return {item["code"] for item in errors if isinstance(item, dict) and "code" in item}


def _bundle_selected() -> set[str]:
    _, layout = _read_metadata()
    return set(_selected(layout))


def _in_plugin_bundle(rel: str, selected: set[str] | None = None) -> bool:
    members = _bundle_selected() if selected is None else selected
    clean = rel.rstrip("/")
    return clean in members or any(member.startswith(f"{clean}/") for member in members)


def _extract_repo_paths(text: str) -> list[str]:
    found: list[str] = []
    # Check backticked spans and whitespace tokens for repo-relative paths.
    for token in re.findall(r"`([^`\n]+)`", text):
        cleaned = token.strip().strip(".,;:()")
        if any(ch in cleaned for ch in ("<", ">", "*", "{", "}", " ")):
            continue
        if cleaned in STANDALONE_BUNDLE_DOCS or cleaned.startswith(REPO_PATH_PREFIXES):
            found.append(cleaned)
    return found


def test_no_dangling_references() -> None:
    """AC1 / S19.2 #1: every path, MCP tool, CLI verb, error code, and agent name resolves."""
    assert ISSUE_TEMPLATE_FILES, "Expected template files in .github/ISSUE_TEMPLATE/"
    registered_tools = _registered_tools()
    cli_verbs, cli_subs = _parser_verbs_and_subs()
    bundle_selected = _bundle_selected()
    error_codes = _catalog_error_codes()
    agent_names = {p.stem for p in AGENT_FILES}

    dangling: list[str] = []
    for path in PROMPT_FILES:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")

        # 1. File paths against disk and built plugin bundle
        for ref in _extract_repo_paths(text):
            target = ROOT / ref.rstrip("/")
            if not target.exists():
                dangling.append(f"{rel}: missing path {ref!r}")
            elif not _in_plugin_bundle(ref, bundle_selected):
                dangling.append(f"{rel}: path not in plugin bundle {ref!r}")

        # 2. Prefixed MCP tools (P02-24 exact prefix) and bare architect_* MCP tool names
        for prefixed in MCP_PREFIXED_RE.findall(text):
            if not prefixed.startswith(MCP_TOOL_PREFIX):
                dangling.append(f"{rel}: wrong MCP prefix {prefixed!r}")
            else:
                bare = prefixed[len(MCP_TOOL_PREFIX) :]
                if bare not in registered_tools:
                    dangling.append(f"{rel}: unknown prefixed MCP tool {prefixed!r}")

        stripped_text = MCP_PREFIXED_RE.sub(" ", text)
        for token in TOOL_TOKEN_RE.findall(stripped_text):
            if token == "architect_framework":
                continue
            if token not in registered_tools:
                dangling.append(f"{rel}: unknown MCP tool {token!r}")

        # 3. CLI verbs and sub-verbs against argparse parser
        for _opts, verb, sub in CLI_INVOCATION_RE.findall(text):
            if verb not in cli_verbs:
                dangling.append(f"{rel}: unknown CLI verb {verb!r}")
            elif verb in cli_subs and sub and sub not in cli_subs[verb]:
                dangling.append(f"{rel}: unknown CLI sub-verb {f'{verb} {sub}'!r}")

        # 4. Error codes against contracts/error-catalog.yml
        for code in ERROR_CODE_RE.findall(text):
            if code not in error_codes:
                dangling.append(f"{rel}: unknown error code {code!r}")

        # 5. Agent names against agents/*.md
        for agent in AGENT_NAME_RE.findall(text):
            if agent not in agent_names:
                dangling.append(f"{rel}: unknown agent name {agent!r}")

    assert dangling == [], "Dangling references found:\n  " + "\n  ".join(dangling)


def test_no_removed_mechanism_words() -> None:
    """AC2 / S19.2 #2: no removed mechanism words and no stale product version strings."""
    assert ISSUE_TEMPLATE_FILES, "Expected template files in .github/ISSUE_TEMPLATE/"
    product_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    violations: list[str] = []

    for path in PROMPT_FILES:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for label, pattern in BANNED_MECHANISM_PATTERNS:
            for match in pattern.finditer(text):
                violations.append(f"{rel}: banned term {label!r} ({match.group(0)!r})")

        # Strip bracketed issue-template examples like `[e.g. 1.0.0]` before checking semver strings.
        semver_text = re.sub(r"\[e\.g\.[^\]]*\]", "", text) if path.parent == ISSUE_TEMPLATES_DIR else text
        for ver in SEMVER_RE.findall(semver_text):
            if ver != product_version:
                violations.append(f"{rel}: version string {ver!r} != VERSION {product_version!r}")

    assert violations == [], "Removed mechanism / stale version violations:\n  " + "\n  ".join(violations)


def test_no_drifting_counts() -> None:
    """S19.2 #3: no hard-coded counts of domains, leaves, tasks, or tools."""
    assert ISSUE_TEMPLATE_FILES, "Expected template files in .github/ISSUE_TEMPLATE/"
    violations: list[str] = []
    for path in PROMPT_FILES:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for match in DRIFT_COUNT_RE.finditer(text):
            violations.append(f"{rel}: drifting count {match.group(0)!r}")
    assert violations == [], "Drifting counts found:\n  " + "\n  ".join(violations)


def test_front_matter_allowlist_and_no_model() -> None:
    """S19.2 #5 & S19.3: front-matter keys stay inside the allowlist and never set `model`."""
    assert len(AGENT_FILES) == 7
    assert len(COMMAND_FILES) == 7

    for path in AGENT_FILES:
        text = path.read_text(encoding="utf-8")
        stdlib_meta = parse_agent_front_matter(text, source=path.name)
        yaml_meta, _ = _split_front_matter(text, path)
        keys = set(yaml_meta)
        extra = keys - AGENT_FRONT_MATTER_ALLOWED
        missing = AGENT_FRONT_MATTER_REQUIRED - keys
        assert extra == set(), f"{path.name}: disallowed front-matter keys {sorted(extra)}"
        assert missing == set(), f"{path.name}: missing front-matter keys {sorted(missing)}"
        assert "model" not in keys, f"{path.name}: model must never be set (D-11)"
        assert yaml_meta["name"] == path.stem, f"{path.name}: name must match file stem"
        assert stdlib_meta["name"] == path.stem
        assert isinstance(yaml_meta["stages"], list) and yaml_meta["stages"], f"{path.name}: stages must be non-empty"
        if path.stem != "architect-leader":
            desc = str(yaml_meta["description"]).lower()
            assert "dispatched" in desc or "runtime" in desc, (
                f"{path.name}: worker description must say the runtime dispatches it"
            )

    for path in COMMAND_FILES:
        text = path.read_text(encoding="utf-8")
        yaml_meta, _ = _split_front_matter(text, path)
        keys = set(yaml_meta)
        extra = keys - COMMAND_FRONT_MATTER_ALLOWED
        missing = COMMAND_FRONT_MATTER_REQUIRED - keys
        assert extra == set(), f"{path.name}: disallowed front-matter keys {sorted(extra)}"
        assert missing == set(), f"{path.name}: missing front-matter keys {sorted(missing)}"
        assert "model" not in keys, f"{path.name}: model must never be set (D-11)"


def test_reviewers_and_auditors_have_no_write_or_edit() -> None:
    """AC3 / S19.3: reviewers, auditors, harvester, and leader have no Write/Edit/shell tools."""
    for path in AGENT_FILES:
        meta, _ = _split_front_matter(path.read_text(encoding="utf-8"), path)
        tools = _parse_tools_field(meta.get("tools"))
        assert tools, f"{path.name}: tools must be declared"
        tool_set = set(tools)

        if path.stem in READ_ONLY_WORKERS or path.stem == "architect-leader":
            forbidden = sorted(tool_set & WRITE_OR_SHELL_TOOLS)
            assert forbidden == [], f"{path.name}: must not have write/shell tools {forbidden}"

        if path.stem in AUTHOR_AGENTS:
            assert {"Write", "Edit", JOB_COMPLETE_MCP}.issubset(tool_set), (
                f"{path.name}: author must have Write, Edit, and {JOB_COMPLETE_MCP}"
            )
            assert not (tool_set & {"Bash", "PowerShell"}), f"{path.name}: author must not have shell tools"

        if path.stem != "architect-leader":
            assert JOB_COMPLETE_MCP in tool_set, f"{path.name}: worker must declare {JOB_COMPLETE_MCP}"
        else:
            assert JOB_COMPLETE_MCP not in tool_set, "architect-leader must not declare architect_job_complete"


def test_leader_loop_exists_only_in_skill_md() -> None:
    """AC4 / S19.2 #4 / S19.6: the leader loop exists only in SKILL.md and commands do not copy worker rules."""
    assert ISSUE_TEMPLATE_FILES, "Expected template files in .github/ISSUE_TEMPLATE/"
    skill_text = SKILL_MD.read_text(encoding="utf-8")
    assert "## The loop" in skill_text
    for action in LOOP_ACTIONS:
        assert f"`{action}`" in skill_text, f"SKILL.md missing loop action {action}"

    for path in [*AGENT_FILES, *COMMAND_FILES, ONBOARDING_MD, *ISSUE_TEMPLATE_FILES]:
        text = path.read_text(encoding="utf-8")
        headings_lower = {h.lower() for h in _h2_headings(text)}
        assert not (headings_lower & {"the loop", "execution loop", "leader loop"}), (
            f"{path.name}: duplicates leader loop section"
        )
        present_actions = [a for a in LOOP_ACTIONS if re.search(rf"\b{a}\b", text)]
        assert len(present_actions) < len(LOOP_ACTIONS), (
            f"{path.name}: repeats all leader loop actions {present_actions}; keep loop only in SKILL.md"
        )

    worker_only_headings = {h.lower() for h in WORKER_HEADINGS if h != "Never"}
    worker_rule_markers = ("write_scopes", "checklist_gates", "completion_evidence")
    for path in COMMAND_FILES:
        text = path.read_text(encoding="utf-8")
        headings_lower = {h.lower() for h in _h2_headings(text)}
        copied_headings = sorted(headings_lower & worker_only_headings)
        assert copied_headings == [], f"{path.name}: copies worker sections {copied_headings}"
        copied_markers = [marker for marker in worker_rule_markers if marker in text]
        assert copied_markers == [], f"{path.name}: copies worker job rules {copied_markers}"

    leader_text = (AGENTS_DIR / "architect-leader.md").read_text(encoding="utf-8")
    assert "exported_skills/architect-runtime/SKILL.md" in leader_text, "architect-leader.md must point to SKILL.md"

    design_text = (COMMANDS_DIR / "architect-design.md").read_text(encoding="utf-8")
    assert "exported_skills/architect-runtime/SKILL.md" in design_text, "architect-design.md must point to SKILL.md"


def test_size_caps_hold() -> None:
    """AC5 / S19.2 #6: agent <= 120 lines, command <= 90 lines, SKILL.md <= 160 lines."""
    oversized: list[str] = []
    for path in AGENT_FILES:
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > AGENT_MAX_LINES:
            oversized.append(f"{path.relative_to(ROOT).as_posix()}: {count}L > {AGENT_MAX_LINES}L")
    for path in COMMAND_FILES:
        count = len(path.read_text(encoding="utf-8").splitlines())
        if count > COMMAND_MAX_LINES:
            oversized.append(f"{path.relative_to(ROOT).as_posix()}: {count}L > {COMMAND_MAX_LINES}L")
    skill_lines = len(SKILL_MD.read_text(encoding="utf-8").splitlines())
    if skill_lines > SKILL_MAX_LINES:
        oversized.append(f"{SKILL_MD.relative_to(ROOT).as_posix()}: {skill_lines}L > {SKILL_MAX_LINES}L")
    assert oversized == [], "Prompt files exceed S19.2 size caps:\n  " + "\n  ".join(oversized)


def test_worker_agent_headings_follow_s19_4() -> None:
    """S19.4 & S19.7: every worker agent has the seven standard sections in order."""
    for path in AGENT_FILES:
        if path.stem == "architect-leader":
            continue
        _, body = _split_front_matter(path.read_text(encoding="utf-8"), path)
        assert _h2_headings(body) == WORKER_HEADINGS, (
            f"{path.name}: expected S19.4 headings {WORKER_HEADINGS}, got {_h2_headings(body)}"
        )


def test_command_headings_follow_s19_5() -> None:
    """S19.5 & S19.7: every command has the four S19.5 body sections in order."""
    for path in COMMAND_FILES:
        _, body = _split_front_matter(path.read_text(encoding="utf-8"), path)
        assert _h2_headings(body) == COMMAND_HEADINGS, (
            f"{path.name}: expected S19.5 headings {COMMAND_HEADINGS}, got {_h2_headings(body)}"
        )


def test_skill_md_headings_follow_s19_6() -> None:
    """S19.6 & S19.7: SKILL.md has the six S19.6 sections in order."""
    text = SKILL_MD.read_text(encoding="utf-8")
    body = text.split("---\n", 2)[2] if text.startswith("---\n") else text
    assert _h2_headings(body) == SKILL_HEADINGS, (
        f"SKILL.md: expected S19.6 headings {SKILL_HEADINGS}, got {_h2_headings(body)}"
    )
