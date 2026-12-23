"""No shipped module or active test imports deleted approval/passkey modules (P05-12, SPEC_07 S07.5/S07.6)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DELETED_FILES = (
    "architect_framework/application/kernel/passkey.py",
    "architect_framework/application/kernel/operator_attestation.py",
    "architect_framework/application/kernel/human_approval.py",
    "architect_framework/application/operator_approval.py",
    "architect_framework/application/console_attested.py",
    "architect_framework/interfaces/cli/approve.py",
)

DELETED_MODULE_RE = re.compile(
    r"^architect_framework\.("
    r"application\.kernel\.(passkey|operator_attestation|human_approval)"
    r"|application\.(operator_approval|console_attested)"
    r"|interfaces\.cli\.approve"
    r")(\.|$)"
)

PARENT_MODULES = {
    "architect_framework.application.kernel": {"passkey", "operator_attestation", "human_approval"},
    "architect_framework.application": {"operator_approval", "console_attested"},
    "architect_framework.interfaces.cli": {"approve"},
}


def _active_python_files() -> list[Path]:
    files: list[Path] = []
    for base in (ROOT / "architect_framework", ROOT / "scripts", ROOT / "tests"):
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if (
                rel.startswith("architect_framework/console/")
                or rel.startswith("tests/_frozen_console/")
                or rel
                in {
                    "architect_framework/interfaces/console_composition.py",
                    "architect_framework/application/console_commands.py",
                }
            ):
                continue
            if rel == "tests/test_no_deleted_approval_imports.py":
                continue
            files.append(path)
    install_py = ROOT / "install.py"
    if install_py.is_file():
        files.append(install_py)
    return files


def deleted_imports(source: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module]
            children = PARENT_MODULES.get(node.module)
            if children:
                names += [f"{node.module}.{alias.name}" for alias in node.names if alias.name in children]
        found += [(node.lineno, name) for name in names if DELETED_MODULE_RE.match(name)]
    return found


def test_deleted_approval_modules_are_removed() -> None:
    still_present = [rel for rel in DELETED_FILES if (ROOT / rel).exists()]
    assert still_present == [], f"Deleted modules still on disk: {still_present}"


def test_no_active_module_or_test_imports_deleted_approval_modules() -> None:
    offenders: list[str] = []
    for path in _active_python_files():
        rel = path.relative_to(ROOT).as_posix()
        for line, name in deleted_imports(path.read_text(encoding="utf-8")):
            offenders.append(f"{rel}:{line} imports {name}")
    assert offenders == [], "\n".join(offenders)


def test_scanner_catches_all_deleted_import_forms() -> None:
    forms = [
        "import architect_framework.application.kernel.passkey",
        "from architect_framework.application.kernel.operator_attestation import attest",
        "from architect_framework.application.kernel.human_approval import canonical_json",
        "from architect_framework.application.kernel import passkey",
        "from architect_framework.application.operator_approval import OperatorApproval",
        "from architect_framework.application import console_attested",
        "from architect_framework.interfaces.cli.approve import run_approve",
        "from architect_framework.interfaces.cli import approve",
    ]
    for source in forms:
        assert deleted_imports(source), source
    assert not deleted_imports("from architect_framework.domain.identity import canonical_json, workspace_id_for\n")
