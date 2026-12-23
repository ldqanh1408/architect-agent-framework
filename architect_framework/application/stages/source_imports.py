"""The imports of a source file, read from a code index through ``CodeIndexPort`` (P06-56, SPEC_25 S25.23).

One reader for every stage: Stage 0 records ``import`` facts from it and Stage 1 binds framework models with it. Only
the code index adapter runs a parser; this module reads the structure the index returned (its ``import`` nodes) and
normalises each name by the import syntax of the file's language. It never reads source text.

A file whose imports were not all read gives ``None``, never an empty list: the index is unavailable, the file is not
in it (over 4 MiB or outside the workspace), the index reports a parse error, the language has no syntax here, or the
file loads a module at run time (``require(...)``, ``import(...)``, ``importlib.import_module(...)``), which CodeGraph
records as a call without the module it names.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable

from architect_framework.application.ports import CodeIndexResult, code_index_path
from architect_framework.application.stages.stage1_code_index import _parse_error


def _python(name: str) -> str | None:
    return None if name.startswith(".") else name.split(".")[0].lower()


def _script(name: str) -> str | None:
    # A relative or absolute path, or a scheme (`node:fs`, `http://...`), names no package.
    if not name or name.startswith((".", "/")) or ":" in name:
        return None
    parts = name.lower().split("/")
    return "/".join(parts[:2]) if parts[0].startswith("@") else parts[0]


def _jvm(name: str) -> str | None:
    return ".".join(name.lower().split(".")[:2]) or None


def _path(name: str) -> str | None:
    return name.lower() or None


IMPORT_SYNTAXES: dict[str, Callable[[str], str | None]] = {
    "python": _python,
    "javascript": _script,
    "typescript": _script,
    "tsx": _script,
    "vue": _script,
    "svelte": _script,
    "astro": _script,
    "java": _jvm,
    "kotlin": _jvm,
    "go": _path,
    "rust": _path,
    "php": _path,
    "ruby": _path,
    "csharp": _path,
    "swift": _path,
    "c": _path,
    "cpp": _path,
}
_SCRIPT_LOADERS = frozenset({"require", "import"})
DYNAMIC_IMPORT_CALLS: dict[str, frozenset[str]] = {
    "python": frozenset({"__import__", "import_module", "importlib.import_module"}),
    **{language: _SCRIPT_LOADERS for language in ("javascript", "typescript", "tsx", "vue", "svelte", "astro")},
}

# The languages whose import names are defined by the names their manifests declare, so that "no source imports this
# dependency" can be told from the manifest and the imports:
# - python: a distribution's import package is its name under PEP 503, or a known other name (``_IMPORT_NAME`` beside
#   the demand vocabulary);
# - typescript and javascript: an npm specifier starts with the package name, scope included;
# - go: an import path is the module path from go.mod, or that path plus "/" and a package directory.
# Not java or kotlin (a Maven groupId:artifactId has no defined relation to a Java package), rust (Cargo.toml lists
# direct crates only, which are usable by path with no `use` and can be renamed with `package =`), csharp (a namespace
# is not a NuGet package ID), php (a `use` names a namespace, not a Composer package) or ruby (a `require` is not
# defined to be a gem name).
IMPORT_NAMES_MATCH_MANIFEST = frozenset({"python", "typescript", "javascript", "go"})


def read_import_lines(index_result: CodeIndexResult, rel_paths: Iterable[str]) -> dict[str, list[tuple[str, int]] | None]:
    """Per path, each import as (normalised name, line) in file order; ``None`` for a path whose imports were not all
    read. The result is walked once for all paths."""
    paths = {rel: code_index_path(rel) for rel in rel_paths}
    if not index_result.available:
        return dict.fromkeys(paths)
    files = {f.path: f for f in index_result.files}
    loaded: set[str] = set()
    for ref in index_result.unresolved_refs:
        indexed = files.get(ref.file_path)
        if ref.reference_kind == "calls" and indexed and ref.reference_name in DYNAMIC_IMPORT_CALLS.get(indexed.language, ()):
            loaded.add(ref.file_path)
    imports: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for node in index_result.nodes:
        indexed = files.get(node.file_path)
        syntax = IMPORT_SYNTAXES.get(indexed.language) if node.kind == "import" and indexed else None
        name = syntax(node.name) if syntax else None
        if name:
            imports[node.file_path].append((name, node.start_line))
    out: dict[str, list[tuple[str, int]] | None] = {}
    for rel, path in paths.items():
        indexed = files.get(path) if path is not None else None
        unread = indexed is None or indexed.language not in IMPORT_SYNTAXES or bool(_parse_error(indexed.errors))
        out[rel] = None if unread or path in loaded else list(imports.get(path or "", []))
    return out


def read_imports(index_result: CodeIndexResult, rel_path: str) -> list[str] | None:
    """The normalised imports of ``rel_path``; ``None`` when they were not all read."""
    lines = read_import_lines(index_result, [rel_path])[rel_path]
    return None if lines is None else [name for name, _ in lines]


__all__ = [
    "DYNAMIC_IMPORT_CALLS",
    "IMPORT_NAMES_MATCH_MANIFEST",
    "IMPORT_SYNTAXES",
    "read_import_lines",
    "read_imports",
]
