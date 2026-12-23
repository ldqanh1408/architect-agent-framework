"""CodeGraph v1.6.5 behind ``CodeIndexPort`` (P06-64, SPEC_25 S25.60).

The binary is a prerequisite the user installs (README); nothing here downloads or installs it. It is looked up in
``AAF_CODEGRAPH_BIN``, then ``"codegraph_bin"`` in the workspace and the user ``config.json``, then ``PATH``, and must
print exactly 1.6.5. A run copies only the D-LANG code files and the Vue/Svelte/Astro hosts (4 MiB at most each) into a
fresh mirror under the ``code_index_dir`` layout key, runs ``codegraph init --yes --local-only`` once there with the
telemetry, update check, daemon and colour turned off and ``CODEGRAPH_DIR=.cg_aaf``, and reads the database read-only.
Any failure is a result with ``available=False`` and the reason, which Stage 1 reports as ``unparsed``.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from architect_framework.application.ports import CodeIndexResult

EXPECTED_VERSION = "1.6.5"
SCHEMA_VERSION = 16
EXTRACTION_VERSION = "29"
DB_DIR = ".cg_aaf"
DB_NAME = "codegraph.db"
BIN_ENV = "AAF_CODEGRAPH_BIN"
CONFIG_KEY = "codegraph_bin"


def _supported_languages() -> tuple[str, ...]:
    from architect_framework.application.ports import CODE_INDEX_LANGUAGE_BY_SUFFIX

    return tuple(sorted(set(CODE_INDEX_LANGUAGE_BY_SUFFIX.values())))


LANGUAGES: tuple[str, ...] = _supported_languages()
# Telemetry, the update check, the daemon and colour off; the database goes to <mirror>/.cg_aaf, never .codegraph/.
ISOLATION_ENV = {
    "CODEGRAPH_DIR": DB_DIR,
    "CODEGRAPH_TELEMETRY": "0",
    "DO_NOT_TRACK": "1",
    "CODEGRAPH_NO_UPDATE_CHECK": "1",
    "CODEGRAPH_NO_DAEMON": "1",
    "NO_COLOR": "1",
}
_NOT_FOUND = (
    f"codegraph binary not found: set {BIN_ENV}, or \"{CONFIG_KEY}\" in the workspace or user config.json, "
    "or put codegraph on PATH"
)
_MODULE_ERRORS = (OSError, subprocess.SubprocessError, sqlite3.Error, ValueError, KeyError, json.JSONDecodeError)


def isolated_env(base: Mapping[str, str]) -> dict[str, str]:
    """``base`` without any inherited ``CODEGRAPH_*`` setting, plus the six isolation variables."""
    env = {k: v for k, v in base.items() if not k.upper().startswith("CODEGRAPH_")}
    env.update(ISOLATION_ENV)
    return env


def _config_value(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    value = data.get(CONFIG_KEY) if isinstance(data, dict) else None
    return value.strip() if isinstance(value, str) else ""


def resolve_binary(
    workspace_root: Path | str | None, environ: Mapping[str, str] | None = None, home: Path | None = None
) -> tuple[str, str]:
    """The binary to run and the layer that named it; ``("", "declared_default")`` when no layer names one."""
    from architect_framework.application.decision_rail import user_config_path, workspace_config_path

    env = os.environ if environ is None else environ
    value = str(env.get(BIN_ENV) or "").strip()
    if value:
        return value, "environment"
    layers: list[tuple[str, Path]] = []
    if workspace_root is not None:
        layers.append(("workspace_file", workspace_config_path(Path(workspace_root))))
    layers.append(("user_file", user_config_path(home)))
    for origin, path in layers:
        value = _config_value(path)
        if value:
            return value, origin
    search = env.get("PATH")
    found = shutil.which("codegraph", path=search) if search else None
    return (found, "detected") if found else ("", "declared_default")


def _tail(text: str, limit: int = 400) -> str:
    return " ".join(text.split())[-limit:]


def _failed(error: str, binary: str = "", version: str = "") -> CodeIndexResult:
    from architect_framework.application.ports import CodeIndexResult

    return CodeIndexResult(available=False, error=error, binary=binary, version=version)


def _resolved_by(metadata: Any) -> str:
    if not metadata:
        return ""
    try:
        data = json.loads(metadata)
    except (TypeError, ValueError):
        return ""
    value = data.get("resolvedBy") if isinstance(data, dict) else None
    return value if isinstance(value, str) else ""


def _integrity_problem(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT MAX(version) FROM schema_versions").fetchone()
    found = row[0] if row else None
    if found != SCHEMA_VERSION:
        return f"codegraph schema version {found} found, {SCHEMA_VERSION} required"
    meta = {str(k): str(v) for k, v in conn.execute("SELECT key, value FROM project_metadata").fetchall()}
    for key, wanted in (
        ("indexed_with_version", EXPECTED_VERSION),
        ("indexed_with_extraction_version", EXTRACTION_VERSION),
        ("index_state", "complete"),
    ):
        if meta.get(key) != wanted:
            return f"codegraph database {key} is {meta.get(key)!r}, {wanted!r} required"
    return ""


def read_database(db_path: Path, binary: str = "", version: str = "") -> CodeIndexResult:
    """Read a CodeGraph database read-only after checking its schema and index version; a failure is a result."""
    from architect_framework.application.ports import (
        CodeEdge,
        CodeFile,
        CodeIndexResult,
        CodeNode,
        CodeRef,
    )

    if not db_path.is_file():
        return _failed(f"codegraph wrote no database at {db_path.name}", binary, version)
    try:
        conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            problem = _integrity_problem(conn)
            if problem:
                return _failed(problem, binary, version)
            files = tuple(
                CodeFile(str(p), str(lang or ""), int(n or 0), str(err or ""))
                for p, lang, n, err in conn.execute(
                    "SELECT path, language, node_count, errors FROM files ORDER BY path"
                ).fetchall()
            )
            nodes = tuple(
                CodeNode(str(i), str(k), str(n or ""), str(q or ""), str(f), str(lang or ""), int(s or 0), int(e or 0))
                for i, k, n, q, f, lang, s, e in conn.execute(
                    "SELECT id, kind, name, qualified_name, file_path, language, start_line, end_line FROM nodes"
                    " ORDER BY file_path, start_line, end_line, kind, id"
                ).fetchall()
            )
            edges = tuple(
                sorted(
                    CodeEdge(str(s), str(t), str(k), _resolved_by(meta), int(line or 0))
                    for s, t, k, meta, line in conn.execute(
                        "SELECT source, target, kind, metadata, line FROM edges"
                    ).fetchall()
                )
            )
            refs = tuple(
                sorted(
                    CodeRef(str(src), str(name), str(kind), int(line or 0), str(path or ""))
                    for src, name, kind, line, path in conn.execute(
                        "SELECT from_node_id, reference_name, reference_kind, line, file_path FROM unresolved_refs"
                    ).fetchall()
                )
            )
        finally:
            conn.close()
    except _MODULE_ERRORS as exc:
        return _failed(f"codegraph database could not be read: {type(exc).__name__}: {exc}", binary, version)
    return CodeIndexResult(True, "", binary, version, files, nodes, edges, refs)


def _indexable(rel: str) -> str | None:
    from architect_framework.application.ports import CODE_INDEX_LANGUAGE_BY_SUFFIX, code_index_path

    clean = code_index_path(rel)
    if clean is None or PurePosixPath(clean).suffix.lower() not in CODE_INDEX_LANGUAGE_BY_SUFFIX:
        return None
    return clean


class CodeGraphAdapter:
    """``CodeIndexPort`` over the CodeGraph CLI and its SQLite database."""

    def __init__(
        self,
        environ: Mapping[str, str] | None = None,
        home: Path | None = None,
        init_timeout_s: float | None = None,
        version_timeout_s: float | None = None,
    ) -> None:
        self._environ = environ
        self._home = home
        self._init_timeout_s = init_timeout_s
        self._version_timeout_s = version_timeout_s
        self._versions: dict[str, tuple[str, str]] = {}

    def _run(self, args: list[str], cwd: Path | None, timeout: float) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=isolated_env(os.environ),
            cwd=str(cwd) if cwd is not None else None,
            timeout=timeout,
            check=False,
        )

    def _version(self, binary: str) -> tuple[str, str]:
        from architect_framework.application.runtime_defaults import setting

        timeout = setting("codegraph_version_timeout_s", self._version_timeout_s)
        try:
            done = self._run([binary, "--version"], None, timeout)
        except subprocess.TimeoutExpired:
            return "", f"`codegraph --version` timed out after {timeout:g}s"
        except (OSError, subprocess.SubprocessError) as exc:
            return "", f"codegraph binary {binary!r} could not run: {type(exc).__name__}: {exc}"
        words = done.stdout.split()
        version = words[-1] if words else ""
        if done.returncode != 0:
            return version, f"`codegraph --version` exited {done.returncode}: {_tail(done.stderr or done.stdout)}"
        if version != EXPECTED_VERSION:
            return version, f"codegraph {version or 'of unknown version'} found, {EXPECTED_VERSION} required"
        return version, ""

    def _binary(self, workspace_root: Path | str | None) -> tuple[str, str, str]:
        binary, _ = resolve_binary(workspace_root, self._environ, self._home)
        if not binary:
            return "", "", _NOT_FOUND
        if binary not in self._versions:
            self._versions[binary] = self._version(binary)
        version, error = self._versions[binary]
        return binary, version, error

    def probe(self, workspace_root: Path | str | None = None) -> CodeIndexResult:
        from architect_framework.application.ports import CodeIndexResult

        binary, version, error = self._binary(workspace_root)
        return CodeIndexResult(available=not error, error=error, binary=binary, version=version)

    def index_workspace(
        self, workspace_root: Path | str, rel_paths: Sequence[str], mirror_dir: Path | str | None = None
    ) -> CodeIndexResult:
        """Index the code files among ``rel_paths`` in a fresh mirror; codegraph runs at most once."""
        from architect_framework.application.ports import CodeIndexResult
        from architect_framework.application.workspace_layout import layout_for

        root = Path(workspace_root).resolve()
        binary, version, error = self._binary(root)
        if error:
            return _failed(error, binary, version)
        mirror = Path(mirror_dir).resolve() if mirror_dir is not None else layout_for(root).path("code_index_dir")
        if mirror == root or mirror in root.parents:
            return _failed(f"code index mirror {mirror} would hold the workspace; it is not used", binary, version)
        # The mirror is wiped before each run, so inside the workspace it may only live under .aaf/.
        if root in mirror.parents and layout_for(root).aaf_dir not in mirror.parents:
            return _failed(f"code index mirror {mirror} is inside the workspace but outside .aaf; it is not used", binary, version)
        try:
            copied = self._fill_mirror(root, rel_paths, mirror)
        except OSError as exc:
            return _failed(f"code index mirror could not be written: {exc}", binary, version)
        if not copied:
            return CodeIndexResult(True, "", binary, version)
        return self._index(binary, version, mirror)

    def _fill_mirror(self, root: Path, rel_paths: Sequence[str], mirror: Path) -> int:
        """Clean and recreate ``mirror`` with the indexable files of ``rel_paths``; returns how many were copied."""
        from architect_framework.application.ports import CODE_INDEX_MAX_BYTES

        if mirror.exists():
            shutil.rmtree(mirror)
        mirror.mkdir(parents=True)
        copied = 0
        for rel in sorted({c for c in (_indexable(r) for r in rel_paths) if c is not None}):
            source = root / rel
            if not source.is_file() or source.stat().st_size > CODE_INDEX_MAX_BYTES:
                continue
            dest = mirror / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
            copied += 1
        return copied

    def index_text(self, rel_path: str, text: str) -> CodeIndexResult:
        """Index one text for a caller outside a run, in a temporary mirror that is removed afterwards."""
        from architect_framework.application.ports import CODE_INDEX_MAX_BYTES, CodeIndexResult

        binary, version, error = self._binary(None)
        if error:
            return _failed(error, binary, version)
        clean = _indexable(rel_path)
        if clean is None or len(text.encode("utf-8")) > CODE_INDEX_MAX_BYTES:
            return CodeIndexResult(True, "", binary, version)
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                mirror = Path(tmp) / "mirror"
                target = mirror / clean
                target.parent.mkdir(parents=True)
                target.write_text(text, encoding="utf-8", newline="")
                return self._index(binary, version, mirror)
        except OSError as exc:
            return _failed(f"temporary code index could not be written: {exc}", binary, version)

    def _index(self, binary: str, version: str, mirror: Path) -> CodeIndexResult:
        if not mirror.is_dir():
            # `codegraph init` on a missing folder creates it and succeeds with nothing indexed; never call it so.
            return _failed(f"code index mirror {mirror.name} does not exist; codegraph was not run", binary, version)
        from architect_framework.application.runtime_defaults import setting

        timeout = setting("codegraph_init_timeout_s", self._init_timeout_s)
        try:
            done = self._run([binary, "init", "--yes", "--local-only", str(mirror)], mirror, timeout)
        except subprocess.TimeoutExpired:
            return _failed(f"codegraph init timed out after {timeout:g}s", binary, version)
        except (OSError, subprocess.SubprocessError) as exc:
            return _failed(f"codegraph init could not run: {type(exc).__name__}: {exc}", binary, version)
        if done.returncode != 0:
            return _failed(
                f"codegraph init exited {done.returncode}: {_tail(done.stderr or done.stdout)}", binary, version
            )
        return read_database(mirror / DB_DIR / DB_NAME, binary, version)


def code_index_report(
    workspace_root: Path | str | None, environ: Mapping[str, str] | None = None, home: Path | None = None
) -> dict[str, Any]:
    """The ``doctor`` block: which binary, which version, whether it can be used and why not."""
    probe = CodeGraphAdapter(environ, home).probe(workspace_root)
    return {
        "tool": "codegraph",
        "binary": probe.binary or None,
        "expected_version": EXPECTED_VERSION,
        "version": probe.version or None,
        "available": probe.available,
        "error": probe.error or None,
        "status": "ok" if probe.available else "warning",
        "languages": list(LANGUAGES),
    }


__all__ = [
    "EXPECTED_VERSION",
    "ISOLATION_ENV",
    "LANGUAGES",
    "CodeGraphAdapter",
    "code_index_report",
    "isolated_env",
    "read_database",
    "resolve_binary",
]
