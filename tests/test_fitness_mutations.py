"""P10-01: Executable fitness rules and mutation tests (SPEC_15 S15.1/S15.7/S15.9, SPEC_22 S22.2)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_import_contracts.py"


def _load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("p10_check_import_contracts", CHECKER)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _build_clean_tree(root: Path) -> None:
    """Build a minimal 100%-reachable, fitness-clean repository tree under ``root``."""
    _write(
        root / "architect_framework" / "__init__.py",
        '"""Root package."""\nBOOTSTRAP_ACTIVE = True\n',
    )
    _write(
        root / "architect_framework" / "launcher.py",
        "from architect_framework.interfaces import bootstrap\n\nENTRY = bootstrap.WIRE\n",
    )
    _write(
        root / "architect_framework" / "interfaces" / "__init__.py",
        '"""Interfaces package."""\n',
    )
    _write(
        root / "architect_framework" / "interfaces" / "bootstrap.py",
        "from architect_framework.application import run_service\n"
        "from architect_framework.infrastructure import adapter\n"
        "from architect_framework.interfaces.cli import main\n"
        "from architect_framework.interfaces.mcp import server\n"
        "WIRE = (run_service.RUN, adapter.ADAPT, main.CLI, server.MCP)\n",
    )
    _write(
        root / "architect_framework" / "interfaces" / "cli" / "__init__.py",
        '"""CLI package."""\n',
    )
    _write(
        root / "architect_framework" / "interfaces" / "cli" / "main.py",
        "from architect_framework.application import run_service\nCLI = run_service.RUN\n",
    )
    _write(
        root / "architect_framework" / "interfaces" / "mcp" / "__init__.py",
        '"""MCP package."""\n',
    )
    _write(
        root / "architect_framework" / "interfaces" / "mcp" / "server.py",
        "from architect_framework.application.read_models import view\nMCP = view.VIEW\n",
    )
    _write(
        root / "architect_framework" / "interfaces" / "hooks.py",
        "from architect_framework.interfaces import hook_protocol\nHOOK = hook_protocol.parse\n",
    )
    _write(
        root / "architect_framework" / "interfaces" / "hook_protocol.py",
        'def parse(payload):\n    return payload.get("hook_event_name"), payload.get("delegationDepth")\n',
    )
    _write(
        root / "architect_framework" / "domain" / "__init__.py",
        '"""Domain package."""\n',
    )
    _write(
        root / "architect_framework" / "domain" / "models" / "__init__.py",
        '"""Domain models."""\n',
    )
    _write(
        root / "architect_framework" / "domain" / "models" / "item.py",
        "import json\nimport jsonschema\nVALUE = (json, jsonschema)\n_SECRET = 1\n",
    )
    _write(
        root / "architect_framework" / "application" / "__init__.py",
        '"""Application package."""\n',
    )
    _write(
        root / "architect_framework" / "application" / "workspace_layout.py",
        'CONTROL_DIR = ".aaf/pipeline-state.json"\n',
    )
    _write(
        root / "architect_framework" / "application" / "run_service.py",
        "from architect_framework.application import workspace_layout\n"
        "from architect_framework.domain.models import item\n"
        "RUN = (workspace_layout.CONTROL_DIR, item.VALUE)\n",
    )
    _write(
        root / "architect_framework" / "application" / "read_models" / "__init__.py",
        '"""Read models."""\n',
    )
    _write(
        root / "architect_framework" / "application" / "read_models" / "view.py",
        "from architect_framework.domain.models import item\nVIEW = item.VALUE\n",
    )
    _write(
        root / "architect_framework" / "infrastructure" / "__init__.py",
        '"""Infrastructure package."""\n',
    )
    _write(
        root / "architect_framework" / "infrastructure" / "adapter.py",
        "from architect_framework.domain.models import item\nADAPT = item.VALUE\n",
    )
    _write(
        root / "architect_framework" / "console" / "__init__.py",
        '"""Frozen console."""\n',
    )
    _write(
        root / "architect_framework" / "console" / "web.py",
        "CONSOLE = True\n",
    )


def _check_with_empty_known(root: Path) -> dict:
    mod = _load_checker()
    contract = {**mod.DEFAULT_CONTRACT, "known_violations": []}
    return mod.check(root, contract=contract)


def test_clean_synthetic_tree_passes_all_fitness_rules(tmp_path: Path) -> None:
    _build_clean_tree(tmp_path)
    report = _check_with_empty_known(tmp_path)
    assert report["status"] == "PASS", report
    assert report["violations"] == []
    assert report["contract_errors"] == []


@pytest.mark.parametrize(
    ("rule_id", "rel_path", "snippet"),
    [
        ("domain-pure", "architect_framework/domain/models/item.py", "import yaml\n"),
        ("domain-pure", "architect_framework/domain/models/item.py", "import pydantic\n"),
        (
            "domain-pure",
            "architect_framework/domain/models/item.py",
            "import architect_framework.application.run_service\n",
        ),
        (
            "application-inward",
            "architect_framework/application/run_service.py",
            "import architect_framework.infrastructure.adapter\n",
        ),
        (
            "application-contract-gateway",
            "architect_framework/application/run_service.py",
            "import architect_framework.infrastructure.contracts.repository\n",
        ),
        (
            "infrastructure-no-interfaces",
            "architect_framework/infrastructure/adapter.py",
            "import architect_framework.interfaces.bootstrap\n",
        ),
        (
            "console-domain-ports-only",
            "architect_framework/console/web.py",
            "import architect_framework.application.run_service\n",
        ),
        (
            "read-models-inward",
            "architect_framework/application/read_models/view.py",
            "import architect_framework.infrastructure.adapter\n",
        ),
        (
            "composition-root-singleton",
            "architect_framework/application/run_service.py",
            "import architect_framework.interfaces.bootstrap\n",
        ),
        ("no-host-sdk-in-core", "architect_framework/domain/models/item.py", "import anthropic\n"),
        ("no-host-sdk-in-core", "architect_framework/interfaces/hooks.py", "import claude_agent_sdk\n"),
        (
            "private_cross_package_imports",
            "architect_framework/application/run_service.py",
            "from architect_framework.domain.models.item import _SECRET\n",
        ),
        (
            "no-console-import",
            "architect_framework/interfaces/bootstrap.py",
            "import architect_framework.console.web\n",
        ),
        (
            "no-console-import",
            "architect_framework/interfaces/bootstrap.py",
            "from architect_framework.application import console_commands\n",
        ),
        (
            "application-no-yaml",
            "architect_framework/application/run_service.py",
            "import yaml\nDATA = yaml.safe_load('a: 1')\n",
        ),
        (
            "native-payload-adapter-only",
            "architect_framework/interfaces/hooks.py",
            "def bad(p):\n    return p.get('hook_event_name')\n",
        ),
        (
            "native-payload-adapter-only",
            "architect_framework/application/run_service.py",
            "def bad(p):\n    return p.get('tool_input')\n",
        ),
        (
            "native-payload-adapter-only",
            "architect_framework/interfaces/hooks.py",
            "def bad_cordis(p):\n    return p.get('delegationDepth'), 'tools/pre-execute'\n",
        ),
        (
            "native-payload-adapter-only",
            "architect_framework/application/run_service.py",
            "import cordis\n",
        ),
        (
            "layout-authority",
            "architect_framework/application/run_service.py",
            'BAD_PATH = ".aaf/pipeline-state.json"\n',
        ),
        (
            "no-taxonomy-in-code",
            "architect_framework/application/run_service.py",
            'BAD_TAX = "web_saas_and_b2b_platform"\n',
        ),
        (
            "no-word-lists",
            "architect_framework/interfaces/mcp/server.py",
            '_AFFIRMATIVE = frozenset({"yes", "ok"})\n',
        ),
    ],
)
def test_each_fitness_rule_fails_on_mutation(tmp_path: Path, rule_id: str, rel_path: str, snippet: str) -> None:
    """AC1: every architectural fitness rule (including native-payload) catches an injected violation."""
    _build_clean_tree(tmp_path)
    target = tmp_path / rel_path
    existing = target.read_text(encoding="utf-8")
    target.write_text(existing + "\n" + snippet, encoding="utf-8", newline="\n")

    report = _check_with_empty_known(tmp_path)
    matched = [v for v in report["violations"] if v["rule"] == rule_id and v["source"] == rel_path]
    assert report["status"] == "FAIL", f"Expected FAIL for {rule_id}, got PASS"
    assert matched, f"Expected violation for {rule_id} in {rel_path}, got: {report['violations']}"


def test_no_unreachable_module_rejects_injected_even_when_init_reexports(tmp_path: Path) -> None:
    """AC3 (mutation): an unimported module fails no-unreachable-module; __init__ re-export is not a use."""
    _build_clean_tree(tmp_path)
    _write(tmp_path / "architect_framework" / "domain" / "models" / "orphan_probe.py", "ORPHAN = 1\n")
    _write(
        tmp_path / "architect_framework" / "domain" / "models" / "__init__.py",
        "from architect_framework.domain.models.orphan_probe import ORPHAN\n__all__ = ['ORPHAN']\n",
    )

    report = _check_with_empty_known(tmp_path)
    unreached = [v for v in report["violations"] if v["rule"] == "no-unreachable-module"]
    assert report["status"] == "FAIL"
    assert any(v["source"] == "architect_framework/domain/models/orphan_probe.py" for v in unreached), unreached

    # Wiring via real import from an entry-reachable module makes it pass.
    run_svc = tmp_path / "architect_framework" / "application" / "run_service.py"
    run_svc.write_text(
        run_svc.read_text(encoding="utf-8") + "\nfrom architect_framework.domain.models import ORPHAN\nUSE = ORPHAN\n",
        encoding="utf-8",
        newline="\n",
    )
    wired_report = _check_with_empty_known(tmp_path)
    assert wired_report["status"] == "PASS", wired_report

    # Function-local import and string module path also count as real reachability edges (SPEC_15 S15.9).
    _write(tmp_path / "architect_framework" / "domain" / "models" / "lazy_probe.py", "LAZY = 1\n")
    _write(tmp_path / "architect_framework" / "domain" / "models" / "str_probe.py", "STR = 2\n")
    run_svc.write_text(
        run_svc.read_text(encoding="utf-8")
        + "\ndef f():\n    from architect_framework.domain.models import lazy_probe\n    return lazy_probe.LAZY\n"
        + 'STR_MOD = "architect_framework.domain.models.str_probe"\n',
        encoding="utf-8",
        newline="\n",
    )
    assert _check_with_empty_known(tmp_path)["status"] == "PASS"


def test_non_dsh_integration_cordis_reference_fails(tmp_path: Path) -> None:
    """SPEC_22 S22.2: only integrations/dsh/ may read Cordis objects in TypeScript/JS."""
    _build_clean_tree(tmp_path)
    _write(tmp_path / "integrations" / "dsh" / "index.ts", "export const ok = 'tools/pre-execute';\n")
    assert _check_with_empty_known(tmp_path)["status"] == "PASS"
    _write(tmp_path / "integrations" / "codex" / "index.ts", "export const bad = 'tools/pre-execute';\n")
    report = _check_with_empty_known(tmp_path)
    assert report["status"] == "FAIL"
    assert any(v["rule"] == "native-payload-adapter-only" and v["source"] == "integrations/codex/index.ts" for v in report["violations"])


def test_current_violations_listed_and_stale_entry_fails(tmp_path: Path) -> None:
    """AC2: current known violations and P00-10 audit are reported, and stale entries fail."""
    mod = _load_checker()
    report = mod.check(ROOT)

    assert "current_violations" in report
    assert "p00_10_audit" in report
    assert len(report["p00_10_audit"]) == 5
    for item in report["p00_10_audit"]:
        assert item["status"] in ("EMPTIED", "REASON", "VIOLATION")
        assert item["reason"]

    assert report["contract_errors"] == []
    observed_keys = {mod.private_key(rec) for rec in report["known_violations_observed"]}
    for entry in mod.KNOWN_VIOLATIONS:
        assert mod.private_key(entry) in observed_keys

    # Stale KNOWN_VIOLATIONS entry on a clean tree must produce a contract error.
    _build_clean_tree(tmp_path)
    stale_contract = {
        **mod.DEFAULT_CONTRACT,
        "known_violations": [
            {"rule": "application-no-yaml", "source": "architect_framework/application/app_mod.py", "import": "yaml", "reason": "stale"}
        ],
    }
    stale_report = mod.check(tmp_path, stale_contract)
    assert stale_report["status"] == "FAIL"
    assert stale_report["contract_errors"], "Expected stale known_violations contract error"


def test_no_unreachable_module_passes_real_tree() -> None:
    """AC3 (real tree): python scripts/check_import_contracts.py reports zero unreachable shipped modules and PASS."""
    done = subprocess.run(
        [sys.executable, str(CHECKER), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    report = json.loads(done.stdout)
    unreached = [v["source"] for v in report["violations"] if v["rule"] == "no-unreachable-module"]
    assert unreached == [], f"Unreachable shipped modules on real tree: {unreached}"
    assert report["status"] == "PASS"
    assert done.returncode == 0
