"""M16-03: the mechanical inventory of every path a manifest, a hook or a guide names.

The inventory is extracted by parsing, never by hand, so it cannot be a partial list somebody typed:

* **manifests** are read as JSON or YAML and every string value is shape-checked;
* **hooks** are read from ``hooks/hooks.json`` the same way;
* **guides** are read for backtick-delimited spans, which is how these documents name a path.

Two questions are kept apart on purpose, because they are different defects:

* **exists** - the path is in the source tree. A path that exists but does not ship is missing from
  an install; a path that does not exist cannot be delivered at all.
* **ships** - the path is a member of the plugin bundle (the primary distributable, D-15) and, for
  package data, of the wheel. A manifest or a hook is read by the host from the installed tree, so a
  path it names must ship. A guide is read in the repository, so a path it names must exist.

A token is only a path when it has path shape, a known suffix and a first segment that belongs to this
repository. Tokens that are templates, globs, URLs or a host's own files are classified into their own
buckets and asserted on separately: a silently dropped token would be a hole in the inventory.
"""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]

# The files a host reads at install time. A path inside one of them is resolved by the host against
# the plugin root, so it must be present in the bundle.
HOST_MANIFESTS = (
    ".claude-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".mcp.json",
    "codex.mcp.json",
)
HOOK_SOURCES = ("hooks/hooks.json",)

# The guides an operator follows. README.md ships with the bundle; the five guides are read in the
# repository. Relative markdown links are already checked by tests/test_operator_docs.py.
GUIDES = (
    "README.md",
    "docs/operator/INSTALL.md",
    "docs/operator/FIRST_RUN.md",
    "docs/operator/RECOVERY.md",
    "docs/operator/HOST_LIMITS.md",
    "docs/operator/UNSUPPORTED.md",
)

# The first segments that belong to this repository. A token outside this set is a host's own file
# (for example `.omp/agent/config.yml`) and is reported, never asserted: it is not ours to ship.
REPO_ROOTS = frozenset(
    {
        ".claude-plugin",
        ".codex-plugin",
        ".github",
        "agents",
        "architect_framework",
        "artifacts",
        "ci",
        "commands",
        "contracts",
        "design",
        "dist",
        "docs",
        "examples",
        "exported_skills",
        "hooks",
        "integrations",
        "landing",
        "scripts",
        "skills",
        "tests",
    }
)

PATH_SUFFIXES = frozenset(
    {
        ".css",
        ".csv",
        ".html",
        ".json",
        ".js",
        ".md",
        ".png",
        ".py",
        ".svg",
        ".toml",
        ".txt",
        ".webp",
        ".whl",
        ".woff2",
        ".yaml",
        ".yml",
        ".zip",
    }
)

# A guide that names a file the build produces cannot be required to find it on disk before the build.
# The producing command is asserted in the test instead, so the exclusion cannot hide a file that
# nothing creates.
BUILD_OUTPUT_PREFIXES = ("dist/",)

# A host template such as ``${CLAUDE_PLUGIN_ROOT}`` or the nested ``${{{plugin_root_var}}}``. It is
# replaced by a marker rather than deleted, because a path that followed it is rooted at the plugin root
# and keeps its meaning; deleting the template would leave a stray leading slash.
_TEMPLATE = re.compile(r"\$\{[^}]*\}+")
_MARK = "\x00"
_BACKTICK = re.compile(r"`([^`\n]+)`")
# A guide names a path in two ways: in a backtick span, or as an argument inside a fenced command.
# Both are read, because a command the operator is told to run is a path the product must contain.
_FENCE = re.compile(r"```[a-z]*\n(.*?)```", re.DOTALL)
_CANDIDATE = re.compile(r"[~A-Za-z0-9_.\x00/][A-Za-z0-9_.\x00/*-]*")


def classify(token: str) -> str:
    """Say what a raw token is, so nothing is dropped without being counted.

    Returns one of ``repo-path``, ``host-path``, ``glob``, ``url``, ``template``, ``build-output``
    or ``word``.
    """
    token = token.removeprefix("./")
    if "://" in token or token.startswith(("www.", "mailto:")):
        return "url"
    if "${" in token:
        return "template"
    if "*" in token:
        return "glob"
    if "/" not in token:
        return "word"
    leaf = token.rstrip("/").rsplit("/", 1)[-1]
    if not token.endswith("/") and Path(leaf).suffix not in PATH_SUFFIXES:
        return "word"
    first = token.lstrip("/").split("/", 1)[0]
    if not first:
        return "word"
    if token.startswith(BUILD_OUTPUT_PREFIXES):
        return "build-output"
    if first in REPO_ROOTS:
        return "repo-path"
    # `bundle/` and `env/` are what the INSTALLER places under its `--dest`, so a guide naming them is describing the installed layout rather
    # than a repository path or a host-provided one. They were classified as `word` because a bare directory has no suffix, which made the
    # inventory silently ignore them - the one direction a classifier must never err in.
    if first in {"bundle", "env"}:
        return "host-path"
    return "host-path"


def _unmark(value: str) -> str:
    """Drop a template-root marker together with the slash that followed it."""
    return value.replace(_MARK + "/", "").replace(_MARK, "")


def _strip_root(value: str) -> str:
    """Resolve a manifest value against the plugin root: drop a template prefix and a leading './'."""
    text = _TEMPLATE.sub(_MARK, value.strip())
    text = _unmark(text).removeprefix("./")
    return text.strip("/") if text.endswith("/") and len(text) > 1 else text


def _strings(node: Any) -> Iterator[str]:
    """Every string in a parsed JSON/YAML document, in document order."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


# Fields whose values name a piece of development tooling rather than a path an install resolves.
# ``consumers:`` on a contract says which script reads it in this repository; the bundle builder
# forbids every script except the launcher, so requiring these to ship would ship the toolchain to
# end users. They are still required to exist, which is asserted separately.
DEV_CONSUMER_KEYS = frozenset({"consumers", "_generated_by"})

# Fields whose values are prose. A path inside a sentence ("... the generator writes into the Claude
# hooks file ...") is a description of behaviour, not a declaration that the install resolves, so it
# is not an install path. The keys are listed rather than guessed from length: a field added later
# with prose in it must be added here deliberately, and the bucket is asserted in the test.
PROSE_KEYS = frozenset({"reason", "rationale", "note", "notes", "description", "summary", "detail"})


def _install_strings(node: Any) -> Iterator[str]:
    """Every string that describes the installed tree, leaving out prose and development-tooling fields."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in DEV_CONSUMER_KEYS or key in PROSE_KEYS:
                continue
            yield from _install_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _install_strings(value)
    elif isinstance(node, str):
        yield node


def _load(relative: str) -> Any:
    text = (REPO_ROOT / relative).read_text(encoding="utf-8")
    return yaml.safe_load(text) if relative.endswith((".yml", ".yaml")) else json.loads(text)


def manifest_inventory(sources: tuple[str, ...]) -> dict[str, set[str]]:
    """The repo paths each named source declares as part of the installed tree."""
    inventory: dict[str, set[str]] = {}
    for relative in sources:
        named: set[str] = set()
        for value in _install_strings(_load(relative)):
            for word in _TEMPLATE.sub(_MARK, value).split():
                token = _strip_root(word.strip("\"'()[],"))
                if classify(token) == "repo-path":
                    named.add(token)
        inventory[relative] = named
    return inventory


def dev_reference_inventory(sources: tuple[str, ...]) -> dict[str, set[str]]:
    """The repo paths a source names as development tooling rather than as installed content."""
    inventory: dict[str, set[str]] = {}
    for relative in sources:
        document = _load(relative)
        named: set[str] = set()
        if isinstance(document, dict):
            for key in DEV_CONSUMER_KEYS & set(document):
                for value in _strings(document[key]):
                    for word in _TEMPLATE.sub(_MARK, value).split():
                        token = _strip_root(word.strip("\"'()[],"))
                        if classify(token) == "repo-path":
                            named.add(token)
        inventory[relative] = named
    return inventory


def host_paths_in(sources: tuple[str, ...]) -> dict[str, set[str]]:
    """The paths a source names that belong to a host rather than to this repository."""
    found: dict[str, set[str]] = {}
    for relative in sources:
        named: set[str] = set()
        for value in _strings(_load(relative)):
            for word in _TEMPLATE.sub(_MARK, value).split():
                token = _unmark(word.strip("\"'()[],"))
                if classify(token) == "host-path":
                    named.add(token)
        found[relative] = named
    return found


def _spans(relative: str) -> Iterator[str]:
    """The backtick spans and the fenced command blocks of one guide, in document order."""
    text = (REPO_ROOT / relative).read_text(encoding="utf-8")
    for span in (*_BACKTICK.findall(text), *_FENCE.findall(text)):
        yield re.sub(r"<br\s*/?>", "", span, flags=re.IGNORECASE)


def guide_inventory(guides: tuple[str, ...] = GUIDES) -> dict[str, set[str]]:
    """The repo paths each guide names, keyed by the guide that names them."""
    inventory: dict[str, set[str]] = {}
    for relative in guides:
        named: set[str] = set()
        for span in _spans(relative):
            for token in _CANDIDATE.findall(_TEMPLATE.sub(_MARK, span)):
                if classify(token) == "repo-path":
                    named.add(token)
        inventory[relative] = named
    return inventory


def guide_tokens_outside_scope(guides: tuple[str, ...] = GUIDES) -> dict[str, set[str]]:
    """The non-repository tokens a guide names, so the buckets stay visible instead of vanishing."""
    found: dict[str, set[str]] = {}
    for relative in guides:
        named: set[str] = set()
        for span in _spans(relative):
            for token in _CANDIDATE.findall(_TEMPLATE.sub(_MARK, span)):
                if classify(token) in {"host-path", "build-output"}:
                    named.add(token)
        found[relative] = named
    return found


def bundle_members() -> set[str]:
    """The file list of the plugin bundle, built by scripts/build_plugin_bundle.py."""
    from scripts.build_plugin_bundle import build

    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(build(Path(tmp) / "inventory")) as opened:
            return {name for name in opened.namelist() if not name.endswith("/")}


def wheel_members() -> set[str]:
    """The file list of the wheel, built from pyproject.toml [tool.aaf.package]."""
    import scripts.package_wheel as package_wheel

    with zipfile.ZipFile(package_wheel.build()) as opened:
        return set(opened.namelist())


def absent_from_tree(named: set[str]) -> list[str]:
    """The named paths that are not in the source tree."""
    return [token for token in sorted(named) if not (REPO_ROOT / token.rstrip("/")).exists()]


def absent_from_bundle(named: set[str], members: set[str]) -> list[str]:
    """The named paths the bundle does not carry; a directory needs at least one member."""
    absent = []
    for token in sorted(named):
        if token.endswith("/"):
            if not any(member.startswith(token) for member in members):
                absent.append(token)
        elif token not in members:
            absent.append(token)
    return absent


def absent_from_wheel(named: set[str], members: set[str]) -> list[str]:
    """The named paths the wheel does not carry.

    The wheel ships the Python package and the runtime data roots only, so a host manifest or a launcher
    is legitimately absent from it; the bundle is what those ship in.
    """
    wheel_roots = ("architect_framework/", "contracts/", "exported_skills/", "agents/")
    relevant = [token for token in sorted(named) if token.startswith(wheel_roots)]
    absent = []
    for token in relevant:
        if token.endswith("/"):
            if not any(member.startswith(token) for member in members):
                absent.append(token)
        elif token not in members:
            absent.append(token)
    return absent
