"""The one module that imports ``ast-grep-py`` 0.51.3 (P06-65, SPEC_25 S25.61).

It parses a text with a tree-sitter grammar and answers in source lines: where a node lies, which regions of a file do
not parse, and which nodes a rule given as data matches. It decides no meaning. Without the package nothing is read:
``ASTGREP_AVAILABLE`` is False, ``parse_source`` refuses, and each caller reports its text as unread.
"""

from __future__ import annotations

from importlib import metadata
from pathlib import PurePosixPath
from typing import Any

from architect_framework.application.ports import CODE_INDEX_LANGUAGE_BY_SUFFIX

try:
    from ast_grep_py import SgNode, SgRoot
except ImportError as exc:  # fail closed: every caller reports its text as unread
    SgNode = SgRoot = None  # type: ignore[assignment,misc]
    ASTGREP_AVAILABLE, ASTGREP_ERROR = False, f"ast-grep-py is not installed: {exc}"
else:
    ASTGREP_AVAILABLE, ASTGREP_ERROR = True, ""

EXPECTED_VERSION = "0.51.3"
MAX_ERROR_REGIONS = 20
# A Stage 1 syntax name -> the ast-grep language that reads it.
SYNTAX_TO_ASTGREP: dict[str, str] = {
    "python": "python",
    "javascript": "javascript",
    "typescript": "typescript",
    "tsx": "tsx",
    "java": "java",
    "kotlin": "kotlin",
    "csharp": "csharp",
    "go": "go",
    "rust": "rust",
    "php": "php",
    "ruby": "ruby",
    "swift": "swift",
    "c": "c",
    "cpp": "cpp",
    "lua": "lua",
    "hcl": "hcl",
    "html": "html",
}
# The code index names .tsx TypeScript; its JSX needs the tsx grammar. HCL is not code the index reads.
_SYNTAX_BY_SUFFIX = {
    **{s: lang for s, lang in CODE_INDEX_LANGUAGE_BY_SUFFIX.items() if lang in SYNTAX_TO_ASTGREP},
    ".tsx": "tsx",
    ".tf": "hcl",
    ".hcl": "hcl",
    ".tfvars": "hcl",
}


class AstGrepUnavailable(ValueError):
    """``ast-grep-py`` is not installed: the text was not read (a ``ValueError``, so a reader reports it unparsed)."""


def syntax_for_path(path: str) -> str | None:
    """The syntax ast-grep reads ``path`` with, or ``None`` (a Vue/Svelte/Astro host or an unknown suffix)."""
    return _SYNTAX_BY_SUFFIX.get(PurePosixPath(path.replace("\\", "/")).suffix.lower())


def parse_source(syntax: str, text: str) -> Any:
    """``SgRoot`` of ``text``. ``AstGrepUnavailable`` without the package, ``ValueError`` for a syntax with no grammar."""
    if not ASTGREP_AVAILABLE:
        raise AstGrepUnavailable(ASTGREP_ERROR)
    language = SYNTAX_TO_ASTGREP.get(syntax)
    if language is None:
        raise ValueError(f"ast-grep has no grammar for syntax {syntax!r}")
    return SgRoot(text, language)


def match_rules(root: Any, config: dict[str, Any]) -> list[Any]:
    """Nodes of ``root`` (an ``SgRoot``) that a rule given as data (an ast-grep ``Config``) matches, in source order."""
    return list(root.root().find_all(config))


def span(node: Any, line_offset: int = 0) -> tuple[int, int]:
    """1-based inclusive lines of ``node``; an end at column 0 of a later line belongs to the line before."""
    rng = node.range()
    start, end = rng.start.line + 1, rng.end.line + 1
    if rng.end.column == 0 and end > start:
        end -= 1
    return start + line_offset, end + line_offset


def error_regions(root: Any, line_offset: int = 0) -> list[tuple[int, int]]:
    """Line spans that do not parse: every ``ERROR`` node and every zero-width (missing) node outside one.

    The search does not enter an ``ERROR`` node or a zero-width node, the file's own root is never a region (an empty
    file parses), and at most ``MAX_ERROR_REGIONS`` spans are returned, in source order and without repeats.
    """
    regions: list[tuple[int, int]] = []
    stack = list(reversed(root.root().children()))
    while stack and len(regions) < MAX_ERROR_REGIONS:
        node = stack.pop()
        rng = node.range()
        if node.kind() == "ERROR" or rng.start.index == rng.end.index:
            found = span(node, line_offset)
            if found not in regions:
                regions.append(found)
            continue
        stack.extend(reversed(node.children()))
    return regions


def astgrep_report() -> dict[str, Any]:
    """The ``doctor`` block under ``code_index``: whether the layer can read, which version, and why not."""
    version = ""
    if ASTGREP_AVAILABLE:
        try:
            version = metadata.version("ast-grep-py")
        except metadata.PackageNotFoundError:
            version = ""
    return {
        "tool": "ast-grep-py",
        "expected_version": EXPECTED_VERSION,
        "version": version or None,
        "available": ASTGREP_AVAILABLE,
        "error": ASTGREP_ERROR or None,
        "status": "ok" if ASTGREP_AVAILABLE and version == EXPECTED_VERSION else "warning",
    }


__all__ = [
    "ASTGREP_AVAILABLE",
    "ASTGREP_ERROR",
    "AstGrepUnavailable",
    "EXPECTED_VERSION",
    "MAX_ERROR_REGIONS",
    "SYNTAX_TO_ASTGREP",
    "SgNode",
    "astgrep_report",
    "error_regions",
    "match_rules",
    "parse_source",
    "span",
    "syntax_for_path",
]
