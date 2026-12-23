"""Public surface compatibility snapshot and S20.6/S20.7 contract tests (P13-13)."""

from __future__ import annotations

import argparse
import copy
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.read_models.user_view import (
    KIND as USER_VIEW_KINDS,
    build_user_view,
    doctor_view,
    error_view,
)
from architect_framework.application.stages.stage4_models import CompletionReceipt
from architect_framework.interfaces.cli.main import (
    CHANGE_ACTIONS,
    OK_STATUSES,
    SETTABLE,
    _parser,
)
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from architect_framework.interfaces.mcp.tool_registry import build_tool_table
from architect_framework.interfaces.mcp.tools_observe import PUBLIC_TOOLS

REPO_ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT_PATH = REPO_ROOT / "tests" / "golden" / "public_surface.json"
COMPATIBILITY_DOC = REPO_ROOT / "docs" / "reference" / "COMPATIBILITY.md"
RELEASING_DOC = REPO_ROOT / "docs" / "contributor" / "RELEASING.md"
CHANGELOG_DOC = REPO_ROOT / "CHANGELOG.md"

CLI_EXIT_CODES: dict[str, str] = {
    "0": "success / verified / healthy",
    "1": "domain, runtime, or verification failure",
    "2": "usage, configuration, or hook blocking deny",
}

KEEP_A_CHANGELOG_SECTIONS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")


def _extract_parser(parser: argparse.ArgumentParser) -> dict[str, Any]:
    flags = sorted(
        opt
        for action in parser._actions
        for opt in action.option_strings
        if opt not in {"-h", "--help"}
    )
    positionals: list[dict[str, Any]] = []
    subcommands: dict[str, Any] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, subparser in sorted(action.choices.items()):
                subcommands[name] = _extract_parser(subparser)
        elif not action.option_strings:
            entry: dict[str, Any] = {"name": action.dest}
            if action.choices is not None:
                entry["choices"] = [str(c) for c in action.choices]
            positionals.append(entry)
    result: dict[str, Any] = {"flags": flags}
    if positionals:
        result["positionals"] = positionals
    if subcommands:
        result["subcommands"] = subcommands
    return result


def _extract_mcp_tools() -> dict[str, Any]:
    table = build_tool_table(ArchitectMcpServer, PUBLIC_TOOLS)
    out: dict[str, Any] = {}
    for name, spec in table.items():
        schema = spec["input_schema"]
        props = {
            prop_name: prop_schema.get("type", "any")
            for prop_name, prop_schema in sorted(schema.get("properties", {}).items())
        }
        out[name] = {
            "capability": spec["capability"],
            "required": sorted(schema.get("required", [])),
            "properties": props,
        }
    return out


def _extract_user_view_surface() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="aaf-surface-") as tmp:
        ws = Path(tmp)
        view = build_user_view(ws, REPO_ROOT)
        err = error_view(ws, REPO_ROOT, "ERR-STATE-CORRUPT")
        doc = doctor_view({}, view)
    return {
        "view_keys": sorted(view.keys()),
        "error_view_keys": sorted(err.keys()),
        "doctor_view_keys": sorted(doc.keys()),
        "optional_keys": ["plan"],
        "needs_you_keys": ["allow_text", "kind", "options", "request_id", "text", "why"],
        "interaction_kinds": {k: USER_VIEW_KINDS[k] for k in sorted(USER_VIEW_KINDS)},
    }


def _extract_workspace_schemas() -> dict[str, Any]:
    layout = yaml.safe_load((REPO_ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))
    fsm = yaml.safe_load((REPO_ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
    errors = yaml.safe_load((REPO_ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))
    index = yaml.safe_load((REPO_ROOT / "contracts" / "index.yml").read_text(encoding="utf-8"))
    interaction = json.loads(
        (REPO_ROOT / "contracts" / "schemas" / "user-interaction-request.schema.json").read_text(encoding="utf-8")
    )
    req_def = interaction["$defs"]["request"]
    ans_def = interaction["$defs"]["answer"]
    bootstrap_src = (REPO_ROOT / "architect_framework" / "interfaces" / "bootstrap.py").read_text(encoding="utf-8")
    bootstrap_versions = sorted(set(re.findall(r'"(aaf-[a-z0-9-]+/v[0-9.]+)"', bootstrap_src)))
    return {
        "bootstrap_schemas": bootstrap_versions,
        "workspace_layout": layout["schema_version"],
        "pipeline_fsm": fsm["schema_version"],
        "error_catalog": errors["schema_version"],
        "contract_index": index["schema_version"],
        "completion_receipt": CompletionReceipt.__dataclass_fields__["schema_version"].default,
        "interaction_request": {
            "schema_version": req_def["properties"]["schema_version"]["const"],
            "required": sorted(req_def["required"]),
        },
        "interaction_answer": {
            "schema_version": ans_def["properties"]["schema_version"]["const"],
            "required": sorted(ans_def["required"]),
        },
    }


def _resolve_local_ref(node: Any, defs: dict[str, Any]) -> dict[str, Any]:
    if isinstance(node, dict) and isinstance(node.get("$ref"), str) and node["$ref"].startswith("#/$defs/"):
        target = defs.get(node["$ref"].split("#/$defs/", 1)[1])
        if isinstance(target, dict):
            return target
    return node if isinstance(node, dict) else {}


def _extract_version_spec(branches: list[dict[str, Any]]) -> str:
    patterns: list[str] = []
    consts: list[str] = []
    for branch in branches:
        sv = (branch.get("properties") or {}).get("schema_version") or {}
        if isinstance(sv.get("pattern"), str):
            patterns.append(sv["pattern"])
        elif sv.get("const") is not None:
            consts.append(str(sv["const"]))
        elif isinstance(sv.get("enum"), list):
            consts.extend(str(item) for item in sv["enum"])
    if patterns and not consts:
        return patterns[0] if len(patterns) == 1 else "|".join(sorted(set(patterns)))
    unique_consts = sorted(set(consts))
    if len(unique_consts) == 1:
        return f"^{re.escape(unique_consts[0])}$"
    return f"^(?:{'|'.join(re.escape(v) for v in unique_consts)})$"


def _extract_frame_schemas() -> dict[str, Any]:
    skill_contract = json.loads(
        (REPO_ROOT / "contracts" / "schemas" / "skill-contract-frame.schema.json").read_text(encoding="utf-8")
    )
    ws_template = json.loads(
        (REPO_ROOT / "contracts" / "schemas" / "workspace-template-frame.schema.json").read_text(encoding="utf-8")
    )
    sc_branches = list(skill_contract.get("oneOf") or [skill_contract])
    sc_primary = sc_branches[0]
    sc_defs = dict(skill_contract.get("$defs") or {})
    sc_ro_items = _resolve_local_ref(
        ((sc_primary.get("properties") or {}).get("required_outputs") or {}).get("items"),
        sc_defs,
    )

    ws_branches = list(ws_template.get("oneOf") or [ws_template])
    ws_primary = ws_branches[0]
    ws_defs = dict(ws_template.get("$defs") or {})
    ws_slot_items = _resolve_local_ref(
        ((ws_primary.get("properties") or {}).get("slots") or {}).get("items"),
        ws_defs,
    )

    return {
        "skill_contract": {
            "schema_version_pattern": _extract_version_spec(sc_branches),
            "required": sorted(sc_primary.get("required") or []),
            "properties": sorted({k for branch in sc_branches for k in (branch.get("properties") or {}).keys()}),
            "required_output_fields": sorted(sc_ro_items.get("required") or []),
        },
        "workspace_template": {
            "schema_version_pattern": _extract_version_spec(ws_branches),
            "required": sorted(ws_primary.get("required") or []),
            "properties": sorted({k for branch in ws_branches for k in (branch.get("properties") or {}).keys()}),
            "slot_required_fields": sorted(ws_slot_items.get("required") or []),
        },
    }


def _extract_harness_schema() -> dict[str, Any]:
    harness = json.loads(
        (REPO_ROOT / "contracts" / "schemas" / "harness_descriptor.schema.json").read_text(encoding="utf-8")
    )
    return {
        "schema_version": harness["properties"]["schema_version"]["const"],
        "required": sorted(harness["required"]),
        "properties": sorted(harness["properties"].keys()),
    }


def _extract_page_layout() -> dict[str, Any]:
    from architect_framework.infrastructure.contracts.repository import ContractRepository

    repo = ContractRepository(REPO_ROOT)
    tree = dict(repo.load("document-tree"))
    page_classes = dict(repo.load("page-classes"))
    bands: dict[str, str] = {}
    slots: dict[str, str] = {}
    for band in tree.get("bands", []):
        band_id = str(band["id"])
        band_path = str(band.get("path", ""))
        bands[band_id] = band_path
        for slot in band.get("slots", []):
            slots[str(slot["id"])] = f"{band_path}{slot['path']}"
    raw_module_slots = tree.get("module_slots")
    if raw_module_slots is None:
        bsc = yaml.safe_load((REPO_ROOT / "exported_skills" / "_shared" / "contracts" / "base-skill-contract.yml").read_text(encoding="utf-8")) or {}
        raw_module_slots = bsc.get("module_slots", [])
    module_slots = {str(slot["id"]): str(slot["path"]) for slot in raw_module_slots}
    return {
        "schema_version": tree["schema_version"],
        "page_classes_schema_version": page_classes["schema_version"],
        "bands": bands,
        "slots": slots,
        "module_slots": module_slots,
    }


def collect_public_surface() -> dict[str, Any]:
    """Build the canonical public surface snapshot from live runtime code and contracts."""
    cli = _extract_parser(_parser())
    return {
        "schema_version": "aaf-public-surface-snapshot/v1",
        "mcp_tools": _extract_mcp_tools(),
        "user_view": _extract_user_view_surface(),
        "cli": {
            "global_flags": cli["flags"],
            "verbs": cli["subcommands"],
            "change_actions": {k: CHANGE_ACTIONS[k] for k in sorted(CHANGE_ACTIONS)},
            "settable_config": list(SETTABLE),
            "ok_statuses": {k: list(OK_STATUSES[k]) for k in sorted(OK_STATUSES)},
            "exit_codes": CLI_EXIT_CODES,
        },
        "workspace_schemas": _extract_workspace_schemas(),
        "frame_descriptor_schemas": _extract_frame_schemas(),
        "harness_descriptor_schema": _extract_harness_schema(),
        "page_layout": _extract_page_layout(),
    }


def _diff_surfaces(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Return human-readable mismatch descriptions between snapshot and live surface."""
    diffs: list[str] = []
    all_sections = sorted(set(expected.keys()) | set(actual.keys()))
    for section in all_sections:
        if section not in expected:
            diffs.append(f"added top-level surface section: {section}")
        elif section not in actual:
            diffs.append(f"removed top-level surface section: {section}")
        elif expected[section] != actual[section]:
            exp_val, act_val = expected[section], actual[section]
            if isinstance(exp_val, dict) and isinstance(act_val, dict):
                for key in sorted(set(exp_val.keys()) | set(act_val.keys())):
                    if key not in exp_val:
                        diffs.append(f"{section}.{key}: added")
                    elif key not in act_val:
                        diffs.append(f"{section}.{key}: removed")
                    elif exp_val[key] != act_val[key]:
                        diffs.append(f"{section}.{key}: changed")
            else:
                diffs.append(f"{section}: changed ({exp_val!r} -> {act_val!r})")
    return diffs


def _format_snapshot(snapshot: dict[str, Any]) -> str:
    """Format JSON deterministically with compact string lists (<= 500 lines)."""
    raw = json.dumps(snapshot, indent=2, sort_keys=True)

    def _compact_str_list(match: re.Match[str]) -> str:
        block = match.group(0)
        items = re.findall(r'"(?:\\.|[^"\\])*"', block)
        single = "[" + ", ".join(items) + "]"
        if len(single) <= 108:
            return single
        first_item = block.splitlines()[1]
        indent = first_item[: len(first_item) - len(first_item.lstrip(" "))]
        close_indent = indent[:-2] if len(indent) >= 2 else ""
        lines: list[str] = ["["]
        cur = indent
        for idx, item in enumerate(items):
            sep = ", " if idx < len(items) - 1 else ""
            piece = item + sep
            if cur == indent:
                cur += piece
            elif len(cur) + len(piece) <= 108:
                cur += piece
            else:
                lines.append(cur.rstrip())
                cur = indent + piece
        if cur != indent:
            lines.append(cur.rstrip())
        lines.append(close_indent + "]")
        return "\n".join(lines)

    compact = re.sub(
        r"\[\n(?:\s+\"(?:\\.|[^\"\\])*\",?\n)+\s+\]",
        _compact_str_list,
        raw,
    )
    return compact + "\n"


def _assert_lf_and_length(path: Path, max_lines: int = 500) -> str:
    raw = path.read_bytes()
    assert b"\r\n" not in raw, f"{path.relative_to(REPO_ROOT)} must use pure LF line endings"
    text = raw.decode("utf-8")
    lines = text.splitlines()
    assert len(lines) <= max_lines, f"{path.relative_to(REPO_ROOT)} has {len(lines)} lines (> {max_lines})"
    return text


class TestPublicSurfaceSnapshot(unittest.TestCase):
    """AC1: Live public surfaces match tests/golden/public_surface.json; mutations fail."""

    def test_snapshot_file_exists_and_matches_live_public_surface(self) -> None:
        self.assertTrue(SNAPSHOT_PATH.is_file(), "tests/golden/public_surface.json is missing")
        text = _assert_lf_and_length(SNAPSHOT_PATH)
        expected = json.loads(text)
        actual = collect_public_surface()
        diffs = _diff_surfaces(expected, actual)
        self.assertEqual(
            diffs,
            [],
            "Public surface changed without updating tests/golden/public_surface.json:\n"
            + "\n".join(f"  - {d}" for d in diffs),
        )

    def test_renaming_mcp_tool_fails_snapshot_comparison(self) -> None:
        expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(expected)
        mutated["mcp_tools"]["architect_doctor_renamed"] = mutated["mcp_tools"].pop("architect_doctor")
        diffs = _diff_surfaces(expected, mutated)
        self.assertTrue(any("mcp_tools.architect_doctor" in d for d in diffs), diffs)

    def test_renaming_cli_verb_fails_snapshot_comparison(self) -> None:
        expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(expected)
        mutated["cli"]["verbs"]["verify_renamed"] = mutated["cli"]["verbs"].pop("verify")
        diffs = _diff_surfaces(expected, mutated)
        self.assertTrue(any("cli.verbs" in d for d in diffs), diffs)

    def test_renaming_schema_field_or_user_view_key_fails_snapshot_comparison(self) -> None:
        expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        mutated_frame = copy.deepcopy(expected)
        mutated_frame["frame_descriptor_schemas"]["skill_contract"]["required"] = [
            "skill_id" if f == "skill" else f
            for f in mutated_frame["frame_descriptor_schemas"]["skill_contract"]["required"]
        ]
        self.assertTrue(
            any("frame_descriptor_schemas.skill_contract" in d for d in _diff_surfaces(expected, mutated_frame))
        )

        mutated_uv = copy.deepcopy(expected)
        mutated_uv["user_view"]["view_keys"] = [
            "summary" if k == "headline" else k for k in mutated_uv["user_view"]["view_keys"]
        ]
        self.assertTrue(any("user_view.view_keys" in d for d in _diff_surfaces(expected, mutated_uv)))

    def test_renaming_page_path_or_id_fails_snapshot_comparison(self) -> None:
        expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        mutated = copy.deepcopy(expected)
        mutated["page_layout"]["slots"]["SYS-INDEX-RENAMED"] = mutated["page_layout"]["slots"].pop("SYS-INDEX")
        diffs = _diff_surfaces(expected, mutated)
        self.assertTrue(any("page_layout.slots" in d for d in diffs), diffs)


class TestCompatibilityAndReleasingDocs(unittest.TestCase):
    """Verify COMPATIBILITY.md and RELEASING.md stay complete."""

    def test_compatibility_doc_covers_all_s20_6_surfaces_and_deprecation(self) -> None:
        self.assertTrue(COMPATIBILITY_DOC.is_file(), "docs/reference/COMPATIBILITY.md is missing")
        text = _assert_lf_and_length(COMPATIBILITY_DOC)
        lower = text.lower()
        for required_phrase in (
            "semver",
            "1.0.0",
            "user_view",
            "exit code",
            "update the plugin",
            "skill-contract.yml",
            "workspace-template.yml",
            "harness_descriptor.schema.json",
            "architecture/",
            "doctor",
            "tests/test_public_surface.py",
            "tests/golden/public_surface.json",
        ):
            self.assertIn(required_phrase, lower, f"COMPATIBILITY.md missing {required_phrase!r}")

    def test_releasing_doc_covers_all_s20_7_steps_and_no_push_rule(self) -> None:
        if not RELEASING_DOC.is_file():
            self.skipTest("docs/contributor/RELEASING.md is maintainer-local and not committed")
        text = _assert_lf_and_length(RELEASING_DOC)
        lower = text.lower()
        for required_phrase in (
            "version",
            "scripts/sync_version.py",
            "--check",
            "check_reproducible_build.py",
            "build_release_manifest.py",
            "audit_artifact.py",
            "sha256sums",
            "installed_gj7_run.py",
            "never pushes, tags, or publishes",
        ):
            self.assertIn(required_phrase, lower, f"RELEASING.md missing {required_phrase!r}")


if __name__ == "__main__":
    import sys

    if "--write-snapshot" in sys.argv:
        SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT_PATH.write_bytes(_format_snapshot(collect_public_surface()).encode("utf-8"))
        print(f"Wrote {SNAPSHOT_PATH.relative_to(REPO_ROOT)}")
    else:
        unittest.main()
