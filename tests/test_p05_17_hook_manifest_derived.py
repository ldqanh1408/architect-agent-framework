"""P05-17 tests: MCP tool table derived from ArchitectMcpServer; hook-manifest.yml deleted (SPEC_17 A-07, S07.4, S17.5)."""

from __future__ import annotations

import importlib.util
import inspect
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parent.parent
GEN_PATH = REPO_ROOT / "scripts" / "generate_hook_manifests.py"

EXPECTED_BASE_MATCHER = (
    "Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|apply_patch|write_file|edit_file|"
    "shell|exec_command|local_shell|pwsh|bash|sh|write|edit|multiedit|create_file|"
    "replace_in_file|notebookedit|zsh|cmd|terminal"
)


def _load_generator():
    spec = importlib.util.spec_from_file_location("generate_hook_manifests_p05_17", GEN_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy_generator_fixture_tree(dest: Path) -> None:
    for rel in ("contracts/harnesses", ".claude-plugin", ".codex-plugin", "hooks", "commands", "agents", "exported_skills"):
        shutil.copytree(REPO_ROOT / rel, dest / rel)
    (dest / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "scripts" / "architect_runtime.py", dest / "scripts" / "architect_runtime.py")
    for rel in (".mcp.json", "codex.mcp.json"):
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, target)


class TestDerivedHookManifests(unittest.TestCase):
    def test_adding_tool_method_updates_hook_outputs_without_yml_edit(self) -> None:
        """AC1: adding a guarded tool method on ArchitectMcpServer changes generated hook outputs with no yml edit."""
        gen = _load_generator()

        def architect_demo_guarded_write(self: Any, target: str, dry_run: bool = False) -> dict[str, Any]:
            """Guarded demo write tool."""
            return {"target": target, "dry_run": dry_run}

        architect_demo_guarded_write.mcp_capability = "guarded_write"
        architect_demo_guarded_write.mcp_description = "Demo guarded write tool."

        with tempfile.TemporaryDirectory(prefix="aaf-p05-17-ac1-") as tmp:
            root = Path(tmp)
            _copy_generator_fixture_tree(root)
            ArchitectMcpServer.architect_demo_guarded_write = architect_demo_guarded_write  # type: ignore[attr-defined]
            try:
                outputs, errors = gen.render_all(root)
                server = ArchitectMcpServer(root, contracts_dir=REPO_ROOT / "contracts")
                listed_names = {t["name"]: t for t in server.list_tools()}
            finally:
                delattr(ArchitectMcpServer, "architect_demo_guarded_write")

        self.assertEqual(errors, [])
        claude_doc = json.loads(outputs[root / "hooks" / "hooks.json"])
        codex_doc = json.loads(outputs[root / ".codex-plugin" / "plugin.json"])
        claude_matcher = claude_doc["hooks"]["PreToolUse"][0]["matcher"]
        codex_matcher = codex_doc["hooks"]["hooks"]["PreToolUse"][0]["matcher"]
        self.assertIn("mcp__.*architect_demo_guarded_write", claude_matcher)
        self.assertIn("mcp__.*architect_job_complete", claude_matcher)
        self.assertEqual(claude_matcher, codex_matcher)
        self.assertIn("architect_demo_guarded_write", listed_names)
        self.assertEqual(listed_names["architect_demo_guarded_write"]["inputSchema"]["required"], ["target"])

    def test_hook_manifest_deleted_and_zero_non_frozen_references(self) -> None:
        """AC2 & T12: contracts/hook-manifest.yml is gone and zero non-frozen shipped references remain."""
        self.assertFalse((REPO_ROOT / "contracts" / "hook-manifest.yml").exists())
        repo = ContractRepository(REPO_ROOT)
        self.assertNotIn("hook-manifest", repo.ids())
        policy = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("hook-manifest.yml", policy.get("x-contract-schema-bindings", {}))
        self.assertNotIn("hook-manifest", policy.get("$defs", {}))

        offenders: list[str] = []
        for folder in ("architect_framework", "contracts", "scripts", "commands", "agents", "skills", "docs/operator"):
            base = REPO_ROOT / folder
            if not base.exists():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(REPO_ROOT).as_posix()
                if rel.startswith("architect_framework/console/"):
                    continue
                if path.suffix in {".pyc", ".png", ".jpg", ".webp", ".woff2"}:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                if re.search(r"hook-manifest(?!s)", text):
                    offenders.append(rel)
        self.assertEqual(offenders, [], f"Leftover hook-manifest references: {offenders}")

    def test_generated_hook_outputs_match_checked_in_files(self) -> None:
        """AC3 & S07.4: generated hook outputs are byte-identical to checked-in files without hook-manifest.yml."""
        gen = _load_generator()
        with tempfile.TemporaryDirectory(prefix="aaf-p05-17-ac3-") as tmp:
            root = Path(tmp)
            _copy_generator_fixture_tree(root)
            outputs, errors = gen.render_all(root)
            self.assertEqual(errors, [])

            expected_claude = (REPO_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8")
            expected_codex = (REPO_ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
            self.assertEqual(outputs[root / "hooks" / "hooks.json"], expected_claude)
            self.assertEqual(outputs[root / ".codex-plugin" / "plugin.json"], expected_codex)

            claude_json = json.loads(expected_claude)
            self.assertEqual(
                claude_json["hooks"]["PreToolUse"][0]["matcher"],
                f"{EXPECTED_BASE_MATCHER}|mcp__.*architect_job_complete",
            )
            for event, cli_event in (
                ("PreToolUse", "pre-tool-use"),
                ("SessionStart", "session-start"),
                ("UserPromptSubmit", "user-prompt-submit"),
                ("Stop", "stop"),
            ):
                hook = claude_json["hooks"][event][0]["hooks"][0]
                self.assertEqual(hook["timeout"], 30)
                self.assertTrue(hook["command"].endswith(f"--bootstrap hook {cli_event} --harness claude"))

    def test_server_list_tools_derived_without_yaml_and_matches_signatures(self) -> None:
        """Objective & S07.1: server.py derives list_tools() from live methods with no hook-manifest.yml or yaml."""
        server_src = (REPO_ROOT / "architect_framework" / "interfaces" / "mcp" / "server.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("hook-manifest", server_src)
        self.assertNotIn("import yaml", server_src)

        with tempfile.TemporaryDirectory(prefix="aaf-p05-17-srv-") as tmp:
            server = ArchitectMcpServer(Path(tmp), contracts_dir=REPO_ROOT / "contracts")
            tools = server.list_tools()
        self.assertEqual(len(tools), 11)
        for tool in tools:
            name = tool["name"]
            self.assertTrue(tool["description"].strip(), name)
            schema = tool["inputSchema"]
            self.assertEqual(schema["type"], "object", name)
            self.assertFalse(schema.get("additionalProperties", True), name)
            sig = inspect.signature(getattr(ArchitectMcpServer, name))
            params = [p for p in sig.parameters.values() if p.name != "self"]
            self.assertEqual(sorted(schema["properties"]), sorted(p.name for p in params), name)
            expected_req = [p.name for p in params if p.default is inspect.Parameter.empty]
            self.assertEqual(sorted(schema["required"]), sorted(expected_req), name)

    def test_generate_hook_manifests_check_fails_on_one_byte_edit(self) -> None:
        """S17.5: generate_hook_manifests.py --check exits 0 on clean tree and 1 after a one-byte edit."""
        gen = _load_generator()
        with tempfile.TemporaryDirectory(prefix="aaf-p05-17-chk-") as tmp:
            root = Path(tmp)
            _copy_generator_fixture_tree(root)
            self.assertEqual(gen.main(["--root", str(root), "--check"]), 0)

            hooks_file = root / "hooks" / "hooks.json"
            original = hooks_file.read_text(encoding="utf-8")
            hooks_file.write_text(original.replace("30", "31", 1), encoding="utf-8", newline="\n")
            self.assertEqual(gen.main(["--root", str(root), "--check"]), 1)

            hooks_file.write_text(original, encoding="utf-8", newline="\n")
            codex_file = root / ".codex-plugin" / "plugin.json"
            codex_orig = codex_file.read_text(encoding="utf-8")
            codex_file.write_text(codex_orig.replace("30", "31", 1), encoding="utf-8", newline="\n")
            self.assertEqual(gen.main(["--root", str(root), "--check"]), 1)


if __name__ == "__main__":
    unittest.main()
