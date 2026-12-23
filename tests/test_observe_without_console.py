"""The MCP observe module names no Console module, and `architect_runs_observe` answers as before (P02-06, SPEC_07 S07.2).

`tools_observe.py` built a `ConsoleWebAdapter` for `architect_console_url`; P02-06 took the import out and P02-09 removed the tool. `architect_runs_observe` never carried gate fields (the gate is read by `verify`,
P02-08, from `bootstrap.verify_gate`); the golden check below pins the answer it does give.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OBSERVE = ROOT / "architect_framework" / "interfaces" / "mcp" / "tools_observe.py"
OBSERVE_KEYS = [
    "current_state",
    "state_version",
    "legal_next_states",
    "reconciliation_required",
    "reconciliation_reason",
    "legacy_state",
    "legacy_mapped_to",
    "legacy_resumable",
    "caller_role",
    "caller_role_source",
    "capability_matrix",
    "version",
    "leaf_frames",
    "origin_ledger_entries",
    "harness",
    "harness_detection_source",
    "stage_execution",
    "artifacts",
    "progress",
    "progress_line",
]


def _server(workspace: Path):
    from architect_framework.interfaces.cli.main import build_server

    return build_server("mcp", workspace)


def test_observe_answers_with_the_recorded_field_set_on_a_fresh_workspace() -> None:
    with tempfile.TemporaryDirectory() as ws_name:
        answer = _server(Path(ws_name)).architect_runs_observe()
    assert list(answer) == OBSERVE_KEYS
    assert (answer["current_state"], answer["state_version"]) == ("UNINITIALIZED", 1)
    assert answer["stage_execution"] == "TRUSTED_LOCAL_COMPOSITION_ROOT"
    assert answer["legal_next_states"] == ["STAGE0_PROBING", "BLOCKED_NEEDS_HUMAN"]


def test_the_console_url_tool_is_gone() -> None:
    """P02-09 removed it (this test replaces the one that checked it answered through the neutral root)."""
    with tempfile.TemporaryDirectory() as ws_name:
        server = _server(Path(ws_name))
        assert not hasattr(server, "architect_console_url")
        assert "architect_console_url" not in {tool["name"] for tool in server.list_tools()}


def test_the_observe_module_imports_no_console_module() -> None:
    names = []
    for node in ast.walk(ast.parse(OBSERVE.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
        elif isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
    assert not [name for name in names if "console" in name.split(".")[-1] and "interfaces.bootstrap" not in name], names
    assert not [name for name in names if name.startswith("architect_framework.console")], names


def test_importing_the_observe_module_loads_no_console_module() -> None:
    code = (
        "import sys, json; import architect_framework.interfaces.mcp.tools_observe;"
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('architect_framework.console'))))"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.splitlines()[-1]) == []


def test_tools_list_has_eleven_tools_and_console_is_an_unknown_command() -> None:
    """P02-09 acceptance: `tools/list` answers 11 tools; `architect-runtime console` is refused by the parser."""
    with tempfile.TemporaryDirectory() as ws_name:
        tools = _server(Path(ws_name)).list_tools()
    assert len(tools) == 11
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", "console", "url"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=120,
    )
    assert proc.returncode == 2 and "invalid choice" in proc.stderr and "console" in proc.stderr
