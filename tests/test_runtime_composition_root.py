"""The runtime does not depend on the Console's composition module (P02-04, DF-08, SPEC_01 S01.1).

`interfaces/bootstrap.py` is the neutral composition root: it holds `operator_approval_for` and `verify_gate`. P02-04 left one
function-local import of `console_composition` in it; P02-09 removed the Console surfaces, so no runtime module names it now.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "architect_framework"
NEUTRAL = "architect_framework.interfaces.console_composition"


def _importers_of_console_composition() -> list[str]:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("architect_framework/console/") or rel.endswith("console_composition.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.endswith("console_composition"):
                found.append(rel)
            if isinstance(node, ast.Import) and any(alias.name.endswith("console_composition") for alias in node.names):
                found.append(rel)
    return sorted(set(found))


def test_no_runtime_module_names_the_console_composition() -> None:
    assert _importers_of_console_composition() == []


def test_importing_the_runtime_modules_does_not_load_the_console_composition() -> None:
    code = (
        "import sys, json;"
        "import architect_framework.interfaces.cli.main, architect_framework.interfaces.mcp.tools_observe;"
        f"print(json.dumps({NEUTRAL!r} in sys.modules))"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.splitlines()[-1]) is False


def test_the_run_key_store_factory_lives_in_the_root_and_retired_approval_factory_is_gone() -> None:
    from architect_framework.interfaces import bootstrap

    assert bootstrap.run_key_store_for.__module__ == "architect_framework.interfaces.bootstrap"
    assert not hasattr(bootstrap, "operator_approval_for")


def _interface_runtime_files() -> list[Path]:
    interfaces_dir = PACKAGE / "interfaces"
    return [
        path
        for path in sorted(interfaces_dir.rglob("*.py"))
        if path.name not in {"bootstrap.py", "console_composition.py"}
    ]


def test_only_bootstrap_imports_infrastructure_in_interfaces() -> None:
    """P10-02: concrete infrastructure is imported and constructed only in interfaces/bootstrap.py."""
    offenders: list[str] = []
    for path in _interface_runtime_files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "architect_framework.infrastructure" or alias.name.startswith(
                        "architect_framework.infrastructure."
                    ):
                        offenders.append(f"{rel}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "architect_framework.infrastructure" or node.module.startswith(
                    "architect_framework.infrastructure."
                ):
                    offenders.append(f"{rel}:{node.lineno}: from {node.module}")
    assert offenders == [], offenders


def test_no_service_locator_or_port_rebinding_outside_bootstrap_in_interfaces() -> None:
    """P10-02: no bind_ports or get_* service locator calls appear outside bootstrap.py in interfaces/**."""
    forbidden_names = {
        "bind_ports",
        "get_asset_resolver",
        "get_code_index",
        "get_contract_repo",
        "get_frame_catalog",
        "get_harness_registry",
        "get_jev_gateway",
        "get_scanner",
    }
    offenders: list[str] = []
    for path in _interface_runtime_files():
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and "ports" in node.module:
                for alias in node.names:
                    if alias.name in forbidden_names:
                        offenders.append(f"{rel}:{node.lineno}: from {node.module} import {alias.name}")
            elif isinstance(node, ast.Attribute) and node.attr in forbidden_names:
                offenders.append(f"{rel}:{node.lineno}: .{node.attr}")
    assert offenders == [], offenders


def test_compose_server_runtime_binds_all_ports_and_attaches_scanner(tmp_path: Path) -> None:
    """P10-02: ArchitectMcpServer receives all bound adapters from bootstrap.compose_server_runtime."""
    from architect_framework.application import ports as app_ports
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    server = ArchitectMcpServer(tmp_path, harness="dsh")
    assert server.scanner is app_ports.get_scanner()
    assert server.contracts_repo is app_ports.get_contract_repo()
    assert server.harness_registry is app_ports.get_harness_registry()
    assert server.frame_catalog is app_ports.get_frame_catalog()
    assert server.asset_resolver is app_ports.get_asset_resolver()
    assert server.jev_gateway is app_ports.get_jev_gateway()


def test_bootstrap_import_keeps_jsonschema_lazy() -> None:
    """Importing interfaces.bootstrap must not eagerly execute jsonschema._format (keeps CLI/hooks fast)."""
    code = (
        "import sys;"
        "import architect_framework.interfaces.bootstrap;"
        "print('jsonschema._format' in sys.modules)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"},
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "False"
