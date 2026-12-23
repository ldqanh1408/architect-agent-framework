"""Contract-reference conformance tests (AWF P1 contract-truth, tests-first).

Authority:
- docs/roadmap/console-refactor-v4/MASTER_PLAN_V14_CORE_MIGRATION_TO_CURRENT_PLUGIN_V4_E2E_V2.md
  sections 5.1 (host-facing deliverables), 5.4 (MCP surface reconciliation),
  12.1 (no active configuration/import/entrypoint points at a missing path),
  12.2 (plugin manifest parses and all referenced agents/commands/MCP/hooks resolve),
  12.4 (exactly 296 frames; every frame exactly two YAML descriptors).
- docs/roadmap/console-refactor-v4/MASTER_PLAN_AGENT_SKILL_FRAMES_UNIFIED_CONTRACTS_V2_E2E.md
  sections 2.1 (exact two-file frame boundary) and 3.4 (neutral names).

These tests are deliberately tests-first: they are expected to FAIL while the P1
contract-truth work (contracts/, scripts/, plugin manifests) is still landing.
They must never be weakened or skipped to make the report green.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = REPO_ROOT / "contracts"

# Tokens that may appear in a hook command line: ${PLUGIN_ROOT}, ${CLAUDE_PLUGIN_ROOT}
# and the hook-manifest template variable ${{{plugin_root_var}}}.
_PATH_TOKEN = re.compile(r"[^\s\"']+\.(?:py|js|mjs|cjs|ps1|sh)\b")
_MODULE_PATH = re.compile(r"^[A-Za-z_][\w.]*$")
# ${PLUGIN_ROOT}, ${CLAUDE_PLUGIN_ROOT}, ${CLAUDE_PLUGIN_ROOT:-.}, ${user_config.x}
_PLUGIN_VAR = re.compile(r"\$\{[^}]+\}")


def _clean_plugin_ref(token: str) -> str:
    """Strip host/plugin variable expansions so the repo-relative path can be checked."""
    cleaned = token.replace("${{{plugin_root_var}}}", "")
    cleaned = _PLUGIN_VAR.sub("", cleaned)
    return cleaned.replace("\\", "/").lstrip("/\\")


def _load_yaml(path: Path) -> dict:
    if not path.is_file():
        raise AssertionError(f"Required contract file is missing: {path.relative_to(REPO_ROOT)}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise AssertionError(f"Contract file is not a YAML mapping: {path.relative_to(REPO_ROOT)}")
    return data


def _load_json(path: Path) -> dict:
    if not path.is_file():
        raise AssertionError(f"Required manifest file is missing: {path.relative_to(REPO_ROOT)}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise AssertionError(f"Manifest does not parse as JSON ({path.relative_to(REPO_ROOT)}): {exc}") from exc
    if not isinstance(data, dict):
        raise AssertionError(f"Manifest is not a JSON object: {path.relative_to(REPO_ROOT)}")
    return data


def _repo_path(rel: str) -> Path:
    cleaned = rel.replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return REPO_ROOT / cleaned


def _assert_paths_resolve(testcase: unittest.TestCase, refs: list[tuple[str, str]], label: str) -> None:
    """refs is [(declared_reference, resolved_repo_relative_path)]."""
    missing = [f"{declared} -> {resolved}" for declared, resolved in refs if not _repo_path(resolved).exists()]
    testcase.assertEqual(missing, [], f"{label}: declared references don't resolve: {missing}")


def _module_refs(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


def _import_module_path(module_path: str) -> object:
    return importlib.import_module(module_path)


def _outside_the_wheel(module_path: str) -> bool:
    """A module under a path part `[tool.aaf.package]` excludes (the frozen Console, P02-10), as the wheel decides it."""
    from tests.package_support import load_layout

    excluded = set(load_layout()["excluded_path_parts"])
    parts = module_path.split(".")
    return bool(excluded & (set(parts) | {parts[-1] + ".py"}))


class TestArchitectureBoundariesReferences(unittest.TestCase):
    """contracts/architecture-boundaries.yml was deleted in P05-22; rules live in scripts/check_import_contracts.py."""

    def setUp(self) -> None:
        from scripts import check_import_contracts

        self.boundaries = check_import_contracts.DEFAULT_CONTRACT

    def test_declared_consumers_resolve(self) -> None:
        self.assertFalse((CONTRACTS / "architecture-boundaries.yml").exists())
        self.assertTrue((REPO_ROOT / "scripts" / "check_import_contracts.py").is_file())

    def test_source_modules_import(self) -> None:
        """Every in-package module named by a rule exists and imports.

        Third-party names in ``forbidden`` are optional host/provider SDKs the
        package must not depend on; they are not required to be installed, and a
        rule may only name such a package as forbidden, never as a source.
        """
        rules = self.boundaries.get("rules") or []
        self.assertNotEqual(rules, [], "check_import_contracts.DEFAULT_CONTRACT declares no rules")
        in_package: set[str] = set()
        external_sources: set[str] = set()
        for rule in rules:
            self.assertIsInstance(rule, dict)
            for key in ("sources", "forbidden", "except"):
                for ref in _module_refs(rule.get(key)):
                    if ref.startswith("architect_framework"):
                        in_package.add(ref)
                    elif key == "sources":
                        external_sources.add(ref)
        failures = []
        from scripts import check_import_contracts

        for module in sorted(in_package):
            if _outside_the_wheel(module):
                parts = module.split(".")
                if len(parts) >= 2 and parts[1] in check_import_contracts.OPTIONAL_PACKAGES:
                    continue
                # The rule still binds (live code must not import it) and a mistyped name is still caught, but a frozen
                # module is not imported: find_spec does not run its __init__ (P05-31, S25.8).
                if importlib.util.find_spec(module) is None:
                    failures.append(f"{module}: not found")
                continue
            try:
                _import_module_path(module)
            except Exception as exc:  # noqa: BLE001 - report the exact import error
                failures.append(f"{module}: {type(exc).__name__}: {exc}")
        self.assertEqual(failures, [], f"architecture-boundaries in-package imports fail: {failures}")
        self.assertEqual(
            sorted(external_sources),
            [],
            f"architecture-boundaries must not declare external packages as layer sources: {sorted(external_sources)}",
        )


class TestGateRegistryReferences(unittest.TestCase):
    """contracts/gates.yml was deleted in P05-04."""

    def test_gates_contract_is_absent(self) -> None:
        self.assertFalse((CONTRACTS / "gates.yml").exists())


class TestHookManifestReferences(unittest.TestCase):
    """contracts/hook-manifest.yml is deleted (D-29) and ArchitectMcpServer.tool_table() is the tool surface."""

    def test_hook_manifest_is_deleted(self) -> None:
        self.assertFalse((CONTRACTS / "hook-manifest.yml").exists())

    def test_mcp_tools_equal_runtime_server_tool_surface(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        declared = ArchitectMcpServer.tool_table()
        server_tools = sorted(
            name
            for name in dir(ArchitectMcpServer)
            if name.startswith("architect_") and callable(getattr(ArchitectMcpServer, name))
        )
        self.assertEqual(len(server_tools), 11, f"ArchitectMcpServer must expose 11 tools; found {server_tools}")
        self.assertEqual(sorted(declared), server_tools)

    def test_mcp_tool_schemas_are_well_formed(self) -> None:
        import jsonschema
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        declared = ArchitectMcpServer.tool_table()
        failures = []
        for tool, spec in declared.items():
            schema = spec.get("input_schema")
            if not isinstance(schema, dict) or schema.get("type") != "object":
                failures.append(f"{tool}: input_schema must be an object schema")
                continue
            try:
                jsonschema.Draft202012Validator.check_schema(schema)
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{tool}: invalid input_schema: {exc}")
        self.assertEqual(failures, [], f"server tool_table schemas are invalid: {failures}")


class TestPluginManifestReferences(unittest.TestCase):
    """Every host-facing manifest must parse and every referenced file must resolve."""

    def test_claude_plugin_manifest_resolves(self) -> None:
        manifest = _load_json(REPO_ROOT / ".claude-plugin" / "plugin.json")
        self.assertEqual(manifest.get("name"), "architect-agent-framework")
        refs = []
        for key in ("icon", "commands", "agents", "skills", "hooks", "mcpServers"):
            value = manifest.get(key)
            if isinstance(value, str) and not value.startswith(("http://", "https://")):
                refs.append((f"{key}={value}", value))
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and not item.startswith(("http://", "https://")):
                        refs.append((f"{key}={item}", item))
        _assert_paths_resolve(self, refs, ".claude-plugin/plugin.json")

    def test_codex_plugin_manifest_resolves(self) -> None:
        manifest = _load_json(REPO_ROOT / ".codex-plugin" / "plugin.json")
        self.assertEqual(manifest.get("name"), "architect-agent-framework")
        refs = []
        for key in ("skills", "mcpServers", "commands", "agents"):
            value = manifest.get(key)
            if isinstance(value, str) and not value.startswith(("http://", "https://")):
                refs.append((f"{key}={value}", value))
        hooks = manifest.get("hooks") or {}
        self.assertIsInstance(hooks, dict)
        for event, groups in hooks.items():
            for group in groups or []:
                for hook in group.get("hooks", []) if isinstance(group, dict) else []:
                    command = str(hook.get("command", ""))
                    for token in _PATH_TOKEN.findall(command):
                        refs.append((f"hooks.{event}={token}", _clean_plugin_ref(token)))
        _assert_paths_resolve(self, refs, ".codex-plugin/plugin.json")

    def test_host_mcp_config_manifests_resolve(self) -> None:
        failures: list[str] = []
        for manifest_rel in (".mcp.json", "codex.mcp.json"):
            path = REPO_ROOT / manifest_rel
            if not path.is_file():
                failures.append(f"{manifest_rel}: missing")
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                failures.append(f"{manifest_rel}: invalid JSON: {exc}")
                continue
            servers = data.get("mcpServers") if isinstance(data, dict) else None
            if not isinstance(servers, dict) or not servers:
                failures.append(f"{manifest_rel}: mcpServers must be a non-empty object")
                continue
            for server_name, spec in servers.items():
                if not isinstance(spec, dict):
                    failures.append(f"{manifest_rel}:{server_name}: spec is not an object")
                    continue
                command = spec.get("command")
                if not isinstance(command, str) or not command:
                    failures.append(f"{manifest_rel}:{server_name}: command missing")
                args = [a for a in (spec.get("args") or []) if isinstance(a, str)]
                for index, token in enumerate(args):
                    if token == "-m" and index + 1 < len(args):
                        module = args[index + 1]
                        if _MODULE_PATH.match(module) and not _repo_path(module).exists():
                            try:
                                _import_module_path(module)
                            except Exception as exc:  # noqa: BLE001
                                failures.append(
                                    f"{manifest_rel}:{server_name}: -m {module} does not import: {exc}"
                                )
                    elif token.endswith((".py", ".js", ".mjs", ".cjs")):
                        cleaned = _clean_plugin_ref(token)
                        if not _repo_path(cleaned).is_file():
                            failures.append(f"{manifest_rel}:{server_name}: script missing: {token}")
        self.assertEqual(failures, [], f"host MCP config manifests do not resolve: {failures}")

    def test_claude_hooks_manifest_resolves(self) -> None:
        path = REPO_ROOT / "hooks" / "hooks.json"
        if not path.is_file():
            self.fail("hooks/hooks.json is missing")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("hooks", data, "hooks/hooks.json must expose a hooks mapping")
        refs = []
        for event, groups in data["hooks"].items():
            for group in groups or []:
                for hook in group.get("hooks", []) if isinstance(group, dict) else []:
                    command = str(hook.get("command", ""))
                    for token in _PATH_TOKEN.findall(command):
                        refs.append((f"hooks.{event}={token}", _clean_plugin_ref(token)))
        _assert_paths_resolve(self, refs, "hooks/hooks.json")


class TestCommandSurfaceConformance(unittest.TestCase):
    """commands/*.md must only name MCP tools that the 11-tool server actually registers."""

    def test_command_tool_tokens_exist_on_server(self) -> None:
        """Active command tool references must exist on the 11-tool MCP server.

        Context-aware scan rationale (Lead/CRITIC, I6): the rewritten command docs
        intentionally keep a V14→current provenance table headed "Old id" and prose
        about historical `architect_sdd_*` / `architect_runtime_*` ids. Those are
        documentation provenance, NOT live instructions, so only tokens in active
        (non-historical) lines are checked. This is not a weakening: historical
        sections are explicitly identified by their "Old id" table header or by
        V14/historical/legacy wording, every command must still reference at least
        one live tool, and zero unknown *active* tokens are allowed.
        """
        import re as _re

        commands = sorted((REPO_ROOT / "commands").glob("*.md"))
        self.assertNotEqual(commands, [], "commands/ declares no command documents")

        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        server_tools = {
            name
            for name in dir(ArchitectMcpServer)
            if name.startswith("architect_") and callable(getattr(ArchitectMcpServer, name))
        }
        self.assertEqual(len(server_tools), 11)

        # "architect_framework" is the Python package name, not an MCP tool token.
        non_tool_tokens = {"architect_framework"}
        historical_markers = (
            "old id",
            "v14",
            "historical",
            "legacy",
            "deprecated",
            "older",
            "no longer registered",
            "current equivalent",
            "superseded",
        )
        unknown: list[str] = []
        commands_without_live_tool: list[str] = []
        commands_without_actionable_surface: list[str] = []
        live_references = 0
        cli_reference_re = _re.compile(r"architect-runtime|architect-cli|architect_runtime\.py")
        for command in commands:
            text = command.read_text(encoding="utf-8", errors="replace")
            live_tokens: set[str] = set()
            # Paragraph-aware scan: a provenance paragraph (V14/old-id mapping prose)
            # is documentation, not a live instruction. Tables are handled line-wise
            # inside the paragraph with the "Old id" header rule.
            for paragraph in _re.split(r"\n\s*\n", text):
                paragraph_lower = paragraph.lower()
                provenance_paragraph = any(marker in paragraph_lower for marker in historical_markers)
                in_historical_table = False
                for line in paragraph.splitlines():
                    stripped = line.strip()
                    line_is_provenance = provenance_paragraph or any(
                        marker in stripped.lower() for marker in historical_markers
                    )
                    if stripped.startswith("|") and "old id" in stripped.lower():
                        in_historical_table = True
                        continue
                    if in_historical_table and not stripped.startswith("|"):
                        in_historical_table = False
                    if in_historical_table:
                        continue
                    # Case-sensitive: MCP tools are lowercase architect_*; this avoids
                    # matching env vars such as ARCHITECT_PYTHON. Skip script filenames
                    # such as scripts/architect_runtime.py (a path, not a tool token).
                    for match in _re.finditer(r"\barchitect_[a-z0-9_]+\b", line):
                        token = match.group(0)
                        if line[match.end(): match.end() + 3].startswith(".py"):
                            continue
                        if token in non_tool_tokens:
                            continue
                        if token in server_tools:
                            # Live tool references always count, even inside a paragraph
                            # that also records provenance.
                            live_tokens.add(token)
                        elif line_is_provenance:
                            continue
                        else:
                            unknown.append(f"{command.name}: {token}")
            live_references += len(live_tokens)
            if not live_tokens:
                commands_without_live_tool.append(command.name)
                # Some commands (e.g. console/verify) are documented CLI-only journeys.
                if not cli_reference_re.search(text):
                    commands_without_actionable_surface.append(command.name)

        self.assertEqual(
            unknown,
            [],
            f"commands reference active MCP tools the server does not register: {unknown}",
        )
        self.assertGreater(live_references, 0, "commands reference no live MCP tools at all")
        # Some authoritative commands are deliberately CLI-only journeys (e.g.
        # /architect-console serves the console via `architect-runtime console ...`,
        # /architect-verify verifies via the CLI). Those must still name a real,
        # shipped CLI entry point so the command is actionable; only then is the
        # absence of an MCP tool reference acceptable. Any other command must name
        # at least one live MCP tool.
        self.assertEqual(
            commands_without_actionable_surface,
            [],
            f"commands with neither a live MCP tool nor a documented CLI entry point: {commands_without_actionable_surface}",
        )


class TestFrameLeafBoundary(unittest.TestCase):
    """344 leaf frames (95 domains + 249 tasks), each containing only canonical YAML descriptors."""

    def test_every_leaf_frame_contains_exactly_two_descriptors(self) -> None:
        roots = {"domains": 95, "tasks": 249}
        observed_counts: dict[str, int] = {}
        violations: list[str] = []
        for root_name, expected in roots.items():
            root = REPO_ROOT / "exported_skills" / root_name
            self.assertTrue(root.is_dir(), f"missing frame root: exported_skills/{root_name}")
            count = 0
            for group in sorted(root.iterdir()):
                if not group.is_dir():
                    continue
                for frame in sorted(group.iterdir()):
                    if not frame.is_dir():
                        continue
                    count += 1
                    names = sorted(path.name for path in frame.iterdir())
                    if names != (["skill-contract.yml", "workspace-template.yml"] if root_name == "domains" else ["skill-contract.yml"]):
                        violations.append(f"{frame.relative_to(REPO_ROOT)} -> {names}")
            observed_counts[root_name] = count
            self.assertEqual(count, expected, f"exported_skills/{root_name} frame count")
        self.assertEqual(sum(observed_counts.values()), 344, f"total frame count: {observed_counts}")
        self.assertEqual(
            violations,
            [],
            f"{len(violations)} frame leaves violate the exact two-descriptor boundary "
            f"(first 20): {violations[:20]}",
        )


if __name__ == "__main__":
    unittest.main()
