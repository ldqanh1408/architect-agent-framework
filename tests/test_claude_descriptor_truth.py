"""Claude Code descriptor truth checks against schema, plugin manifests, hooks, and capability invariants."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from architect_framework.infrastructure.harnesses.registry import HarnessRegistry

ROOT = Path(__file__).resolve().parents[1]
CLAUDE_PATH = ROOT / "contracts" / "harnesses" / "claude.yml"
SCHEMA_PATH = ROOT / "contracts" / "schemas" / "harness_descriptor.schema.json"
PLUGIN_PATH = ROOT / ".claude-plugin" / "plugin.json"
HOOKS_PATH = ROOT / "hooks" / "hooks.json"
MCP_PATH = ROOT / ".mcp.json"
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "hooks" / "claude"

PLANNED_T3_RE = re.compile(r"\bplanned\b.*\bT3\s+check\b", re.IGNORECASE)


def _load_claude() -> dict[str, Any]:
    data = yaml.safe_load(CLAUDE_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_claude_descriptor_validates_against_schema_with_required_blocks() -> None:
    """Descriptor validates against harness_descriptor.schema.json and declares subagents and interaction blocks."""
    claude = _load_claude()
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    schema_errors = [err.message for err in Draft202012Validator(schema).iter_errors(claude)]
    assert schema_errors == [], f"Schema validation errors: {schema_errors}"

    repo_errors = HarnessRegistry(ROOT).repository.validate("harnesses/claude.yml")
    assert repo_errors == [], f"ContractRepository validation errors: {repo_errors}"

    assert {"dispatch", "named_agents", "marker", "max_parallel"} <= set(claude.get("subagents") or {})
    assert "interaction" in claude and isinstance(claude["interaction"], dict)


def test_subagents_block_declares_s05_7_fields_and_recorded_marker() -> None:
    """subagents block declares native_parallel, named agents via agents/*.md, max_parallel, and agent_id marker."""
    claude = _load_claude()
    subagents = claude.get("subagents") or {}
    assert subagents.get("dispatch") == "native_parallel"
    assert subagents.get("named_agents") is True
    assert subagents.get("max_parallel") is None
    assert subagents.get("max_parallel") == (claude.get("dispatch_strategy") or {}).get("max_parallel")

    plugin = json.loads(PLUGIN_PATH.read_text(encoding="utf-8"))
    agent_paths = plugin.get("agents") or []
    assert len(agent_paths) >= 7
    for rel in agent_paths:
        assert isinstance(rel, str) and rel.startswith("./agents/") and rel.endswith(".md")
        assert (ROOT / rel[2:]).is_file(), f"Missing plugin agent file: {rel}"

    marker = subagents.get("marker") or {}
    assert marker == {"kind": "hook_field", "name": "agent_id"}
    subagent_payload = json.loads((FIXTURES_DIR / "PreToolUse-write-in-subagent.json").read_text(encoding="utf-8"))["payload"]
    leader_payload = json.loads((FIXTURES_DIR / "PreToolUse-write.json").read_text(encoding="utf-8"))["payload"]
    assert marker["name"] in subagent_payload and bool(subagent_payload[marker["name"]])
    assert marker["name"] not in leader_payload


def test_interaction_block_and_dispatch_and_hooks_match_repo_truth() -> None:
    """interaction, dispatch_strategy, hook_events vs hooks.json, and plugin.json align."""
    claude = _load_claude()
    interaction = claude.get("interaction") or {}
    assert interaction.get("mode") == "ask_tool"
    assert interaction.get("tool_name") == "AskUserQuestion"
    assert interaction.get("max_options") == 4
    notes = str(interaction.get("notes") or "")
    assert "AskUserQuestion" in notes and "4" in notes

    dispatch = claude.get("dispatch_strategy") or {}
    assert dispatch.get("kind") == "native_parallel"
    assert dispatch.get("tool_name") == "Task"
    assert dispatch.get("call_shape") == "per_job"
    assert dispatch.get("max_parallel") is None
    assert dispatch.get("run_in_background") is False
    assert "no stored t3" in str(dispatch.get("conformance_note") or "").lower()
    summary = str(dispatch.get("instruction_summary") or "")
    assert "Task" in summary and "Agent" in summary

    hooks_doc = json.loads(HOOKS_PATH.read_text(encoding="utf-8"))["hooks"]
    declared_hooks = {k for k, v in (claude.get("hook_events") or {}).items() if v in ("declared", "verified")}
    assert declared_hooks == set(hooks_doc) == {
        "PreToolUse",
        "SessionStart",
        "UserPromptSubmit",
        "SubagentStart",
        "SubagentStop",
        "PreCompact",
        "Stop",
    }
    for event, entries in hooks_doc.items():
        command = entries[0]["hooks"][0]["command"]
        assert "--harness claude" in command, f"{event}: {command}"

    plugin = json.loads(PLUGIN_PATH.read_text(encoding="utf-8"))
    assert plugin.get("hooks") == "./hooks/hooks.json"
    assert plugin.get("mcpServers") == "./.mcp.json"
    assert plugin.get("commands") == "./commands/"
    for key in ("hooks", "mcpServers", "commands", "icon"):
        target = str(plugin.get(key) or "").removeprefix("./")
        assert (ROOT / target).exists(), f".claude-plugin/plugin.json {key} missing: {target}"

    mcp_doc = json.loads(MCP_PATH.read_text(encoding="utf-8"))
    runtime_args = mcp_doc["mcpServers"]["architect-runtime"]["args"]
    assert runtime_args[0] == "${CLAUDE_PLUGIN_ROOT}/scripts/architect_runtime.py"


def test_every_declared_capability_has_a_planned_t3_check() -> None:
    """Every declared capability row states a planned live-host T3 check without unproven hard claims."""
    claude = _load_claude()
    rows = claude.get("capabilities") or []
    assert len(rows) == 10
    for row in rows:
        cid = row["id"]
        assert row["support"] == "unknown", f"{cid}: support must remain unknown before T3"
        assert row["enforcement"] == "none", f"{cid}: enforcement must remain none before T3"
        assert row["evidence"] == [], f"{cid}: evidence must remain empty before T3"
        limits = str(row.get("limits") or "")
        assert PLANNED_T3_RE.search(limits), f"{cid}: missing planned T3 check reference in limits: {limits!r}"
        if cid == "tool.pre.block_leader_job":
            assert "until P02-20 fixes it" not in limits
            assert "${CLAUDE_PLUGIN_ROOT:-.}" not in limits
