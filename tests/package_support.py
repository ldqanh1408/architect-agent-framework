"""Shared helpers of the package content tests (task M6-01): the layout is read, never copied.

The expected file list is computed here by an independent walk of the roots the layout names, so a
builder that adds or drops a file differs from it in one direction or the other.
"""

from __future__ import annotations

import ast
import os
import re
import tomllib
from pathlib import Path
from typing import Any

from scripts.build_plugin_bundle import BUNDLE_FILES, BUNDLE_OPERATOR_DOCS, BUNDLE_ROOTS

REPO_ROOT = Path(__file__).resolve().parents[1]
DEV_ONLY_PARTS = frozenset(
    {"tests", "artifacts", "dist", ".omc", ".aaf", ".git", "__pycache__", "node_modules", ".claude"}
)
# The shape the product spells an error code in; the one definition both catalogue checks use (P05-30).
CODE_SHAPE = re.compile(r"ERR-[A-Z0-9]+(?:-[A-Z0-9]+)+")
PRIVATE_PATH_PATTERN = re.compile(r"[A-Za-z]:\\+(?:Users|dev)\\|/home/[a-z]|/Users/[A-Za-z]|CYBORG", re.IGNORECASE)


def load_layout() -> dict[str, Any]:
    doc = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    layout = dict(doc["tool"]["aaf"]["package"])
    layout["plugin_bundle"] = {
        "roots": list(BUNDLE_ROOTS),
        "files": list(BUNDLE_FILES),
        "operator_docs": list(BUNDLE_OPERATOR_DOCS),
    }
    return layout


def project_metadata() -> dict[str, Any]:
    return tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]  # type: ignore[no-any-return]


def walk_roots(roots: list[str], layout: dict[str, Any]) -> set[str]:
    """Every file under the named roots that the layout does not exclude, as posix paths from the repository root."""
    parts = set(layout["excluded_path_parts"]) | DEV_ONLY_PARTS
    suffixes = set(layout["excluded_suffixes"])
    found: set[str] = set()
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(REPO_ROOT / root):
            dirnames[:] = [d for d in dirnames if d not in parts and not d.startswith(".aaf")]
            for name in filenames:
                path = Path(dirpath) / name
                if path.suffix in suffixes or name == ".DS_Store" or name == ".env" or name.startswith(".env."):
                    continue
                if parts & set(path.relative_to(REPO_ROOT).parts):
                    continue
                found.add(path.relative_to(REPO_ROOT).as_posix())
    return found


def wheel_expected(layout: dict[str, Any]) -> set[str]:
    return walk_roots([*layout["python_package_roots"], *layout["runtime_data_roots"]], layout)


def shipped_python_files(layout: dict[str, Any]) -> list[str]:
    """The .py files the wheel carries (`[tool.aaf.package]` in pyproject.toml), as sorted posix paths from the root."""
    return sorted(rel for rel in wheel_expected(layout) if rel.endswith(".py"))


def spelled_error_codes() -> set[str]:
    """Every error code the shipped product spells: what the wheel carries (`[tool.aaf.package]`), read from the AST.

    Docstrings and comments are prose: a code named only in a docstring documents a condition, it is not a code a
    caller can receive. Only string constants outside a docstring count. A code built at run time (f"ERR-{x}") is not
    seen; the product spells every code as a literal. The frozen Console is outside the wheel (P02-10), so a code only
    the Console spells is not counted.
    """
    found: set[str] = set()
    for rel in shipped_python_files(load_layout()):
        path = REPO_ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                found |= set(CODE_SHAPE.findall(node.value))
    return found


def bundle_expected(layout: dict[str, Any]) -> set[str]:
    spec = layout["plugin_bundle"]
    files = walk_roots(list(spec["roots"]), layout)
    for relative in [*spec["files"], *spec["operator_docs"]]:
        if not (REPO_ROOT / relative).is_file():
            raise AssertionError(f"layout names a bundle file that does not exist: {relative}")
        files.add(relative)
    return files


def private_path_hits(members: dict[str, bytes]) -> list[str]:
    hits = []
    for name, data in sorted(members.items()):
        if b"\0" in data[:2048]:
            continue
        match = PRIVATE_PATH_PATTERN.search(data.decode("utf-8", "replace"))
        if match:
            hits.append(f"{name}: {match.group(0)!r}")
    return hits
