"""Refresh standalone bootstrap checks, CI and runtime messages from their version authorities.

Run with --check in CI. After a pin change run this script without flags,
then regenerate NOTICE and the language support document with their builders.
"""

from __future__ import annotations

import argparse
import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = "architect_framework/infrastructure/code_index/codegraph_adapter.py"
CODEGRAPH = r"\d+\.\d+\.\d+"
PYTHON = r"\d+\.\d+"


def sync(root: Path, *, check: bool) -> list[str]:
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    floor = re.fullmatch(rf">=({PYTHON})", project["requires-python"])
    if not floor:
        raise ValueError("requires-python must specify a single >=major.minor floor")
    python = floor[1]
    tree = ast.parse((root / ADAPTER).read_text(encoding="utf-8"))
    pins = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "EXPECTED_VERSION" for t in node.targets)
    ]
    if len(pins) != 1 or not isinstance(pins[0], str) or not re.fullmatch(CODEGRAPH, pins[0]):
        raise ValueError("expected one literal EXPECTED_VERSION in CodeGraph adapter")
    version = pins[0]
    pair = python.replace(".", ", ")
    sites = [
        ("install.py", r"MIN_PYTHON = \(\d+, \d+\)", f"MIN_PYTHON = ({pair})"),
        ("scripts/onboard.py", r"sys.version_info < \(\d+, \d+\)", f"sys.version_info < ({pair})"),
        ("scripts/onboard.py", rf"Python >= {PYTHON}", f"Python >= {python}"),
        ("install.sh", rf"Install Python {PYTHON}", f"Install Python {python}"),
        ("install.ps1", rf"Install Python {PYTHON}", f"Install Python {python}"),
        (".github/workflows/ci.yml", rf'CODEGRAPH_VERSION: "{CODEGRAPH}"', f'CODEGRAPH_VERSION: "{version}"'),
        ("scripts/build_notice.py", rf"CodeGraph v{CODEGRAPH}", f"CodeGraph v{version}"),
        ("scripts/render_language_support.py", rf"`codegraph` {CODEGRAPH}", f"`codegraph` {version}"),
        ("architect_framework/interfaces/runtime_config.py", rf"CodeGraph {CODEGRAPH}", f"CodeGraph {version}"),
        (
            "architect_framework/application/read_models/state_projections.py",
            rf"CodeGraph v{CODEGRAPH}",
            f"CodeGraph v{version}",
        ),
        (
            "architect_framework/application/stages/stage_runner_steps.py",
            rf"CodeGraph v{CODEGRAPH}",
            f"CodeGraph v{version}",
        ),
    ]
    originals = {name: (root / name).read_bytes().decode("utf-8") for name, _, _ in sites}
    updated = originals.copy()
    for name, pattern, replacement in sites:
        updated[name], count = re.subn(pattern, replacement, updated[name])
        if count != 1:
            raise ValueError(f"{name}: expected one occurrence of {pattern}, found {count}")
    workflow = updated[".github/workflows/ci.yml"]
    installs = re.findall(r"@colbymchenry/codegraph@([^\n\r]+)", workflow)
    if not installs or any(pin != "${{ env.CODEGRAPH_VERSION }}" for pin in installs):
        raise ValueError("CI CodeGraph installs must use env.CODEGRAPH_VERSION")
    changed = [name for name in originals if originals[name] != updated[name]]
    if not check:
        for name in changed:
            (root / name).write_bytes(updated[name].encode("utf-8"))
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    changes = sync(ROOT, check=args.check)
    if args.check and changes:
        raise SystemExit(f"Run python scripts/sync_prerequisites.py to refresh {changes}")
