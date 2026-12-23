"""No shipped module imports the Console (P02-10, SPEC_01 S01.1 and S01.3, DF-08).

The Console is frozen: its package, its three Console-named application and interface modules and its tests stay in the
repository for reference and are not part of 1.0.0. This test reads every shipped Python module with `ast` (function-local
imports included, because a lazy import is still a dependency) and fails on the first import of a Console module.

Shipped modules are everything under `architect_framework/` that is not Console, `scripts/architect_runtime.py` and `install.py`.
The wheel and the plugin bundle exclude the Console through `pyproject.toml` `[tool.aaf.package]`; the last test checks that.
"""

from __future__ import annotations

import ast
import re
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "architect_framework"
CONSOLE_MODULE = re.compile(r"^architect_framework\.(console(\.|$)|application\.console_|interfaces\.console_composition)")
CONSOLE_FILE = re.compile(r"^architect_framework/(console/|application/console_[^/]*\.py$|interfaces/console_composition\.py$)")
PARENTS = {"architect_framework", "architect_framework.application", "architect_framework.interfaces"}


def shipped_modules() -> list[Path]:
    modules = [p for p in sorted(PACKAGE.rglob("*.py")) if not CONSOLE_FILE.match(p.relative_to(ROOT).as_posix())]
    modules += [p for p in (ROOT / "scripts" / "architect_runtime.py", ROOT / "install.py") if p.is_file()]
    return modules


def console_imports(source: str) -> list[tuple[int, str]]:
    """(line, module) of every import of a Console module, wherever in the file it sits."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module]
            if node.module in PARENTS:  # `from architect_framework.application import console_commands`
                names += [f"{node.module}.{alias.name}" for alias in node.names]
        found += [(node.lineno, name) for name in names if CONSOLE_MODULE.match(name)]
    return found


def test_the_scan_sees_the_shipped_modules() -> None:
    assert len(shipped_modules()) > 100
    assert any(p.name == "main.py" and p.parent.name == "cli" for p in shipped_modules())
    assert not any("/console/" in p.as_posix() for p in shipped_modules())


def test_no_shipped_module_imports_a_console_module() -> None:
    offenders = []
    for path in shipped_modules():
        for line, name in console_imports(path.read_text(encoding="utf-8")):
            offenders.append(f"{path.relative_to(ROOT).as_posix()}:{line} imports {name}")
    assert offenders == [], offenders


def test_the_scan_bites_on_each_import_form() -> None:
    """The fence is only worth something if it fails on every way to write the import (a mutation proved here, not on disk)."""
    forms = [
        "import architect_framework.console.config",
        "from architect_framework.console.web_adapter import ConsoleWebAdapter",
        "from architect_framework.console import ConsoleWebAdapter",
        "from architect_framework.interfaces.console_composition import console_providers",
        "from architect_framework.application.console_commands import ConsoleCommands",
        "from architect_framework.application import console_attested",
        "def f():\n    from architect_framework.console.service import ConsoleService\n",
    ]
    for source in forms:
        assert console_imports(source), source
    assert not console_imports("from architect_framework.application.run_service import RunService\nimport json\n")


def test_the_wheel_and_the_bundle_exclude_the_console_package() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    parts = set(pyproject["tool"]["aaf"]["package"]["excluded_path_parts"])
    assert {"console", "console_attested.py", "console_commands.py", "console_composition.py"} <= parts
    wheels = sorted((ROOT / "dist").glob("architect_agent_framework-*.whl"))
    if not wheels:  # the wheel is built by scripts/package_wheel.py; the layout check above is the part that does not need a build
        return
    names = zipfile.ZipFile(wheels[-1]).namelist()
    assert not [n for n in names if n.startswith("architect_framework/console/") or re.search(r"architect_framework/(application/console_|interfaces/console_composition)", n)]


FROZEN_TESTS = "tests._frozen_console"


def frozen_test_imports(source: str) -> list[tuple[int, str]]:
    """(line, module) of every import of the frozen Console tests, function-local imports included (P05-31)."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = [node.module] + ([f"{node.module}.{alias.name}" for alias in node.names] if node.module == "tests" else [])
        found += [(node.lineno, name) for name in names if name == FROZEN_TESTS or name.startswith(FROZEN_TESTS + ".")]
    return found


def test_no_live_test_imports_the_frozen_console_tests() -> None:
    """The live suite must not lean on tests/_frozen_console, which the default run ignores (P05-31, S25.8)."""
    frozen = ROOT / "tests" / "_frozen_console"
    offenders = []
    for path in sorted((ROOT / "tests").rglob("*.py")):
        if frozen in path.parents:
            continue
        for line, name in frozen_test_imports(path.read_text(encoding="utf-8")):
            offenders.append(f"{path.relative_to(ROOT).as_posix()}:{line} imports {name}")
    assert offenders == [], offenders
    assert frozen_test_imports("def f():\n    from tests._frozen_console.ui.support.run_states import build_state\n")
    assert frozen_test_imports("from tests import _frozen_console\n")
    assert not frozen_test_imports("from tests.package_support import load_layout\n")
