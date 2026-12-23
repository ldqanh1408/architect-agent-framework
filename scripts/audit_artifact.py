#!/usr/bin/env python3
"""Deterministic URL egress and release-artifact scanner (SPEC_12 S12.1 #11, #18; P09-07, P13-03).

Audits shipped Python modules under ``architect_framework/`` (excluding the frozen Console
per D-07) and built distribution archives (``.whl``, ``.zip``, ``.tar.gz``, ``.tgz``, ``.tar``)
using pure stdlib AST inspection to ensure no unauthorized URLs or forbidden paths ship.
"""

from __future__ import annotations

import argparse
import ast
import glob
import hashlib
import json
import re
import sys
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    _repo_root_str = str(DEFAULT_REPO_ROOT)
    if _repo_root_str not in sys.path:
        sys.path.insert(0, _repo_root_str)

from architect_framework.domain.utils.credential_patterns import (  # noqa: E402
    FORBIDDEN_CONTENT_PATTERNS,
    is_secret_path,
)

ALLOWED_EGRESS_URLS: frozenset[str] = frozenset({"https://api.typesafe.ai/v1/systemone"})
SHIPPED_PYTHON_DIR = "architect_framework"
SHIPPED_LAUNCHERS: tuple[str, ...] = ("scripts/architect_runtime.py", "install.py")
FROZEN_CONSOLE_PREFIX = "architect_framework/console/"
FROZEN_CONSOLE_FILENAMES: frozenset[str] = frozenset({"console_attested.py", "console_commands.py", "console_composition.py"})
FROZEN_CONSOLE_FILES: frozenset[str] = frozenset(
    {
        "architect_framework/application/console_attested.py",
        "architect_framework/application/console_commands.py",
        "architect_framework/interfaces/console_composition.py",
    }
)
CONSOLE_MODULE_PATTERN = re.compile(
    r"^architect_framework\.(console(\.|$)|application\.console_|interfaces\.console_composition)|^(?:tests\.)?_frozen_console(?:\.|$)"
)
CONSOLE_REF_PATTERN = re.compile(
    r"architect_framework[./]console|console_attested|console_commands|console_composition|_frozen_console|/api/document-tree"
)
CONSOLE_IMPORT_PARENTS: frozenset[str] = frozenset(
    {"architect_framework", "architect_framework.application", "architect_framework.interfaces", "tests"}
)
RUNTIME_MANIFEST_FILENAMES: frozenset[str] = frozenset(
    {
        "package.json", "cordis.patch.yml", "BUNDLE-MANIFEST.json", "entry_points.txt",
        "METADATA", "hooks.json", ".mcp.json", "codex.mcp.json", "plugin.json", "pyproject.toml",
    }
)
RUNTIME_SCRIPT_SUFFIXES: tuple[str, ...] = (".js", ".mjs", ".cjs", ".ts")
MAX_SECRET_SCAN_BYTES = 2 * 1024 * 1024
SIDECAR_SUFFIX = ".sha256"
URL_PATTERN = re.compile(r"(?i)\b(?:https?|wss?|ftp)://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+")
SCHEME_JOIN_PATTERN = re.compile(r"(?i)\b(?:https?|wss?|ftp)://")
FORBIDDEN_CACHE_PARTS: frozenset[str] = frozenset({".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".omc"})
FORBIDDEN_CACHE_SUFFIXES: tuple[str, ...] = (".pyc", ".pyo")
FORBIDDEN_SECRET_PARTS: frozenset[str] = frozenset({".env", "secrets.json", "id_rsa", "id_ed25519"})
FORBIDDEN_SECRET_SUFFIXES: tuple[str, ...] = (".pem", ".key", ".p12", ".pfx", ".secret")
FORBIDDEN_ENV_PREFIX = ".env."
ARCHIVE_SUFFIXES: tuple[str, ...] = (".whl", ".zip", ".tar.gz", ".tgz", ".tar")
_NON_SDIST_ROOTS: frozenset[str] = frozenset(
    {
        SHIPPED_PYTHON_DIR, ".aaf", "console", "_frozen_console", "node_modules",
        *{p.split("/", 1)[0] for p in SHIPPED_LAUNCHERS if "/" in p}, *FORBIDDEN_CACHE_PARTS, *FORBIDDEN_SECRET_PARTS,
    }
)


@dataclass(frozen=True)
class AuditFinding:
    """Single deterministic egress or artifact-hygiene violation."""

    code: str
    path: str
    line: int
    message: str

    def render(self) -> str:
        """Render finding in ``CODE path:line: message`` format."""
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{self.code} {where}: {self.message}"


def _report(target: str, scanned_files: int, findings: list[AuditFinding]) -> dict[str, Any]:
    ordered = sorted(findings, key=lambda item: (item.path, item.line, item.code, item.message))
    return {
        "gate": "ARTIFACT_AUDIT",
        "target": target,
        "scanned_files": scanned_files,
        "violation_count": len(ordered),
        "passed": not ordered,
        "violations": [finding.render() for finding in ordered],
        "findings": tuple(ordered),
    }


def _is_frozen_console_path(rel_path: str) -> bool:
    if rel_path.startswith(FROZEN_CONSOLE_PREFIX) or rel_path in FROZEN_CONSOLE_FILES:
        return True
    parts = PurePosixPath(rel_path).parts
    lowered = [part.lower() for part in parts]
    if "console" in lowered or "_frozen_console" in lowered:
        return True
    return any(part in FROZEN_CONSOLE_FILENAMES for part in parts)


def _is_shipped_python_path(rel_path: str) -> bool:
    if not rel_path.endswith(".py"):
        return False
    if _is_frozen_console_path(rel_path):
        return False
    if "/__pycache__/" in rel_path:
        return False
    return rel_path.startswith(f"{SHIPPED_PYTHON_DIR}/") or rel_path in SHIPPED_LAUNCHERS


def _check_dynamic_url_expr(node: ast.AST, rel_path: str) -> AuditFinding | None:
    if isinstance(node, ast.JoinedStr):
        preview = "".join(p.value if isinstance(p, ast.Constant) and isinstance(p.value, str) else "{...}" for p in node.values)
        if SCHEME_JOIN_PATTERN.search(preview):
            return AuditFinding("EGRESS-UNAUTHORIZED-URL", rel_path, getattr(node, "lineno", 0), f"dynamic URL template {preview!r} in shipped Python source")
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        for side in (node.left, node.right):
            if isinstance(side, ast.Constant) and isinstance(side.value, str) and SCHEME_JOIN_PATTERN.search(side.value):
                return AuditFinding("EGRESS-UNAUTHORIZED-URL", rel_path, getattr(node, "lineno", 0), f"dynamic URL concatenation with {side.value!r} in shipped Python source")
    return None


def _scan_urls_tree(tree: ast.AST, rel: str, allowed_urls: frozenset[str]) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            line = getattr(node, "lineno", 0)
            for match in URL_PATTERN.findall(node.value):
                if match not in allowed_urls and (line, match) not in seen:
                    seen.add((line, match))
                    findings.append(AuditFinding("EGRESS-UNAUTHORIZED-URL", rel, line, f"unauthorized URL {match!r} in shipped Python source"))
        elif (dyn := _check_dynamic_url_expr(node, rel)) is not None and (dyn.line, dyn.message) not in seen:
            seen.add((dyn.line, dyn.message))
            findings.append(dyn)
    return findings


def _scan_console_tree(tree: ast.AST, rel: str) -> list[AuditFinding]:
    docstrings = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
    }
    findings: list[AuditFinding] = []
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imp_line = node.lineno
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif node.module and node.level == 0:
                names = [node.module]
                if node.module in CONSOLE_IMPORT_PARENTS:
                    names.extend(f"{node.module}.{alias.name}" for alias in node.names)
            else:
                names = []
            for mod_name in names:
                if CONSOLE_MODULE_PATTERN.match(mod_name) and (imp_line, mod_name) not in seen:
                    seen.add((imp_line, mod_name))
                    findings.append(AuditFinding("ARTIFACT-FORBIDDEN-CONSOLE", rel, imp_line, f"forbidden Console import {mod_name!r}"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings and CONSOLE_REF_PATTERN.search(node.value):
            line = getattr(node, "lineno", 0)
            if (line, "ref") not in seen:
                seen.add((line, "ref"))
                findings.append(AuditFinding("ARTIFACT-FORBIDDEN-CONSOLE", rel, line, "forbidden Console reference in Python source"))
    return findings


def scan_python_urls(source: str, rel_path: str, *, allowed_urls: frozenset[str] = ALLOWED_EGRESS_URLS) -> tuple[AuditFinding, ...]:
    """Scan one Python module's AST for URL literals/templates outside ``allowed_urls``."""
    rel = rel_path.replace("\\", "/")
    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        return (AuditFinding("AUDIT-SYNTAX", rel, exc.lineno or 0, exc.msg),)
    return tuple(sorted(_scan_urls_tree(tree, rel, allowed_urls), key=lambda item: (item.path, item.line, item.code, item.message)))


def scan_python_console_refs(source: str, rel_path: str) -> tuple[AuditFinding, ...]:
    """Scan one Python module's AST for frozen Console imports or non-docstring Console refs."""
    rel = rel_path.replace("\\", "/")
    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        return (AuditFinding("AUDIT-SYNTAX", rel, exc.lineno or 0, exc.msg),)
    return tuple(sorted(_scan_console_tree(tree, rel), key=lambda item: (item.path, item.line, item.code, item.message)))


def _scan_python_source(source: str, rel_path: str, *, check_urls: bool, allowed_urls: frozenset[str]) -> list[AuditFinding]:
    rel = rel_path.replace("\\", "/")
    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        return [AuditFinding("AUDIT-SYNTAX", rel, exc.lineno or 0, exc.msg)]
    out = _scan_console_tree(tree, rel)
    if check_urls:
        out.extend(_scan_urls_tree(tree, rel, allowed_urls))
    return out


def audit_shipped_urls(repo_root: Path, *, include_launchers: bool = True, allowed_urls: frozenset[str] = ALLOWED_EGRESS_URLS) -> dict[str, Any]:
    """Scan every shipped Python file under ``repo_root`` for unauthorized URLs and Console refs."""
    root = Path(repo_root).resolve()
    pkg_dir = root / SHIPPED_PYTHON_DIR
    files: list[Path] = []
    if pkg_dir.is_dir():
        files.extend(p for p in sorted(pkg_dir.rglob("*.py")) if _is_shipped_python_path(p.relative_to(root).as_posix()))
    if include_launchers:
        files.extend(root / rel_l for rel_l in SHIPPED_LAUNCHERS if (root / rel_l).is_file())
    findings: list[AuditFinding] = []
    if not files:
        findings.append(AuditFinding("AUDIT-NO-FILES", SHIPPED_PYTHON_DIR, 0, f"no shipped Python files found under {root}"))
    for path in files:
        rel = path.relative_to(root).as_posix()
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(AuditFinding("AUDIT-READ-ERROR", rel, 0, f"{type(exc).__name__}: {exc}"))
            continue
        findings.extend(_scan_python_source(source, rel, check_urls=True, allowed_urls=allowed_urls))
    return _report(str(root), len(files), findings)


def _check_archive_member_path(rel_path: str, *, logical_path: str | None = None) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    parts = PurePosixPath(rel_path).parts
    if ".." in parts:
        findings.append(AuditFinding("ARTIFACT-UNSAFE-MEMBER-PATH", rel_path, 0, "path traversal entry in archive"))
    if _is_frozen_console_path(rel_path) or (logical_path is not None and _is_frozen_console_path(logical_path)):
        findings.append(AuditFinding("ARTIFACT-FORBIDDEN-CONSOLE", rel_path, 0, "frozen Console path in archive"))
    secret_hit = False
    for part in parts:
        low = part.lower()
        if low == ".aaf" or low.startswith(".aaf"):
            findings.append(AuditFinding("ARTIFACT-FORBIDDEN-AAF", rel_path, 0, f"workspace control path {part!r}"))
        elif low == "node_modules":
            findings.append(AuditFinding("ARTIFACT-FORBIDDEN-NODE-MODULES", rel_path, 0, "node_modules in archive"))
        elif low in FORBIDDEN_CACHE_PARTS:
            findings.append(AuditFinding("ARTIFACT-FORBIDDEN-CACHE", rel_path, 0, f"cache/VCS path {part!r}"))
        elif low in FORBIDDEN_SECRET_PARTS or (low.startswith(FORBIDDEN_ENV_PREFIX) and not low.endswith(".example")):
            findings.append(AuditFinding("ARTIFACT-FORBIDDEN-SECRET", rel_path, 0, f"secret-like entry {part!r}"))
            secret_hit = True
    if not secret_hit and (is_secret_path(rel_path) or (logical_path is not None and is_secret_path(logical_path))):
        findings.append(
            AuditFinding("ARTIFACT-FORBIDDEN-SECRET", rel_path, 0, f"secret-like entry {PurePosixPath(rel_path).name!r}")
        )
        secret_hit = True
    low_rel = rel_path.lower()
    if not secret_hit and low_rel.endswith(FORBIDDEN_SECRET_SUFFIXES):
        findings.append(AuditFinding("ARTIFACT-FORBIDDEN-SECRET", rel_path, 0, "key/certificate material in archive"))
    elif low_rel.endswith(FORBIDDEN_CACHE_SUFFIXES):
        findings.append(AuditFinding("ARTIFACT-FORBIDDEN-CACHE", rel_path, 0, "compiled Python cache in archive"))
    return findings


def _scan_archive_entry_content(rel_path: str, logical_path: str, raw_bytes: bytes) -> list[AuditFinding]:
    """Scan non-secret archive text entries for secret tokens and runtime Console references."""
    findings: list[AuditFinding] = []
    if len(raw_bytes) > MAX_SECRET_SCAN_BYTES or b"\x00" in raw_bytes[:4096]:
        return findings
    text = raw_bytes.decode("utf-8", errors="ignore")
    lines = text.splitlines()
    for name, pattern in FORBIDDEN_CONTENT_PATTERNS:
        if pattern.search(text):
            line_no = next((idx for idx, ln in enumerate(lines, 1) if pattern.search(ln)), 0)
            findings.append(
                AuditFinding("ARTIFACT-FORBIDDEN-SECRET", rel_path, line_no, f"forbidden credential pattern {name!r} in archive")
            )
    parts = PurePosixPath(logical_path).parts
    if not logical_path.endswith(".py") and (
        any(part in RUNTIME_MANIFEST_FILENAMES for part in parts)
        or logical_path.lower().endswith(RUNTIME_SCRIPT_SUFFIXES)
    ):
        for idx, line in enumerate(lines, 1):
            if CONSOLE_REF_PATTERN.search(line):
                findings.append(
                    AuditFinding("ARTIFACT-FORBIDDEN-CONSOLE", rel_path, idx, "forbidden Console reference in archive")
                )
    return findings


def _normalize_archive_rel(raw_name: str) -> str:
    rel = raw_name.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return rel.lstrip("/")


def _sdist_root_prefix(entries: list[tuple[str, bytes]]) -> str:
    """Return optional ``<name>-<version>/`` sdist root prefix shared by all entries."""
    if not entries:
        return ""
    first_parts: set[str] = set()
    for rel_path, _ in entries:
        if "/" not in rel_path:
            return ""
        first_parts.add(rel_path.split("/", 1)[0])
        if len(first_parts) > 1:
            return ""
    root = next(iter(first_parts))
    if root in _NON_SDIST_ROOTS or root.startswith((".aaf-", FORBIDDEN_ENV_PREFIX)) or root.endswith(".dist-info"):
        return ""
    return f"{root}/"


def _iter_archive_entries(artifact_path: Path) -> tuple[list[tuple[str, bytes]], list[AuditFinding]]:
    lower_name = artifact_path.name.lower()
    entries: list[tuple[str, bytes]] = []
    pre_findings: list[AuditFinding] = []
    if lower_name.endswith((".whl", ".zip")):
        with zipfile.ZipFile(artifact_path, "r") as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                rel = _normalize_archive_rel(info.filename)
                if info.filename.replace("\\", "/").startswith("/"):
                    pre_findings.append(AuditFinding("ARTIFACT-UNSAFE-MEMBER-PATH", rel, 0, "absolute path in archive"))
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    pre_findings.append(AuditFinding("ARTIFACT-FORBIDDEN-SYMLINK", rel, 0, "symlink entry in archive"))
                entries.append((rel, archive.read(info.filename)))
        return entries, pre_findings
    if lower_name.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(artifact_path, "r:*") as archive:
            for member in archive.getmembers():
                rel = _normalize_archive_rel(member.name)
                if member.name.replace("\\", "/").startswith("/"):
                    pre_findings.append(AuditFinding("ARTIFACT-UNSAFE-MEMBER-PATH", rel, 0, "absolute path in archive"))
                if member.issym() or member.islnk():
                    pre_findings.append(AuditFinding("ARTIFACT-FORBIDDEN-SYMLINK", rel, 0, "symlink/hardlink entry in archive"))
                elif member.isfile():
                    extracted = archive.extractfile(member)
                    entries.append((rel, extracted.read() if extracted is not None else b""))
        return entries, pre_findings
    raise ValueError(f"unsupported artifact format for {artifact_path.name!r} (expected {ARCHIVE_SUFFIXES})")


def audit_archive(
    artifact_path: Path,
    *,
    allowed_urls: frozenset[str] = ALLOWED_EGRESS_URLS,
) -> dict[str, Any]:
    """Audit a wheel, bundle zip, or tarball for forbidden entries and unauthorized Python URLs."""
    target = Path(artifact_path).resolve()
    findings: list[AuditFinding] = []
    scanned_files = 0
    if not target.is_file():
        findings.append(AuditFinding("AUDIT-MISSING-TARGET", str(target), 0, "artifact file does not exist"))
    else:
        try:
            entries, pre_findings = _iter_archive_entries(target)
        except (zipfile.BadZipFile, tarfile.TarError, OSError, ValueError) as exc:
            findings.append(AuditFinding("AUDIT-ARCHIVE-ERROR", str(target), 0, f"{type(exc).__name__}: {exc}"))
            entries, pre_findings = [], []
        findings.extend(pre_findings)
        if not entries and not findings:
            findings.append(AuditFinding("AUDIT-EMPTY-ARCHIVE", str(target), 0, "archive contains zero files"))
        prefix = _sdist_root_prefix(entries)
        for rel_path, raw_bytes in entries:
            scanned_files += 1
            logical_path = rel_path[len(prefix) :] if prefix and rel_path.startswith(prefix) else rel_path
            member_findings = _check_archive_member_path(rel_path, logical_path=logical_path)
            findings.extend(member_findings)
            if any(item.code == "ARTIFACT-FORBIDDEN-SECRET" for item in member_findings):
                continue
            findings.extend(_scan_archive_entry_content(rel_path, logical_path, raw_bytes))
            if logical_path.endswith(".py"):
                try:
                    source = raw_bytes.decode("utf-8")
                except UnicodeDecodeError as exc:
                    findings.append(AuditFinding("AUDIT-READ-ERROR", rel_path, 0, f"UnicodeDecodeError: {exc}"))
                    continue
                findings.extend(
                    _scan_python_source(
                        source, rel_path, check_urls=_is_shipped_python_path(logical_path), allowed_urls=allowed_urls
                    )
                )
    return _report(str(target), scanned_files, findings)


def _audit_sha256_sidecar(sidecar_path: Path, *, archive_targets: set[Path]) -> dict[str, Any]:
    """Verify a ``.sha256`` sidecar matches its sibling archive included in the same audit."""
    target = sidecar_path.resolve()
    findings: list[AuditFinding] = []
    sibling = target.with_suffix("")
    if not sibling.is_file() or sibling.resolve() not in archive_targets:
        findings.append(AuditFinding("ARTIFACT-SIDECAR-INVALID", str(target), 0, f"missing sibling archive {sibling.name!r}"))
    else:
        try:
            text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            findings.append(AuditFinding("ARTIFACT-SIDECAR-INVALID", str(target), 0, f"{type(exc).__name__}: {exc}"))
        else:
            match = re.fullmatch(r"([0-9a-fA-F]{64})\s+(\S+)\s*", text)
            if not match or match.group(2) != sibling.name or match.group(1).lower() != hashlib.sha256(sibling.read_bytes()).hexdigest():
                findings.append(AuditFinding("ARTIFACT-SIDECAR-INVALID", str(target), 0, "invalid or mismatched .sha256 sidecar"))
    return _report(str(target), 1, findings)


def _resolve_targets(raw_targets: list[str]) -> list[Path | None]:
    resolved: list[Path | None] = []
    for raw in raw_targets:
        if not raw.strip():
            resolved.append(None)
        elif matches := sorted(glob.glob(raw)):
            resolved.extend(Path(m) for m in matches)
        else:
            resolved.append(Path(raw))
    return resolved


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint: scan shipped repository URLs or explicit artifact paths."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("targets", nargs="*", help="optional artifact paths/globs (default: audit repo shipped code)")
    parser.add_argument("--root", default=str(DEFAULT_REPO_ROOT), help="repository root when no targets are given")
    parser.add_argument("--json", action="store_true", help="emit JSON report")
    parser.add_argument("--quiet", action="store_true", help="print only verdict line")
    args = parser.parse_args(argv)

    if not args.targets:
        reports = [audit_shipped_urls(Path(args.root).resolve())]
    else:
        resolved = _resolve_targets(args.targets)
        archive_targets = {t.resolve() for t in resolved if t is not None and t.is_file() and t.name.lower().endswith(ARCHIVE_SUFFIXES)}
        reports = []
        for target in resolved:
            if target is None:
                reports.append(_report("", 0, [AuditFinding("AUDIT-MISSING-TARGET", "<empty>", 0, "empty target path")]))
            elif target.is_dir():
                reports.append(audit_shipped_urls(target))
            elif target.is_file() and target.name.lower().endswith(SIDECAR_SUFFIX):
                reports.append(_audit_sha256_sidecar(target, archive_targets=archive_targets))
            else:
                reports.append(audit_archive(target))

    all_violations = [item for rep in reports for item in rep["violations"]]
    total_scanned = sum(int(rep["scanned_files"]) for rep in reports)
    passed = all(bool(rep["passed"]) for rep in reports)
    if args.json:
        keys = ("target", "scanned_files", "violation_count", "passed", "violations")
        payload = {
            "gate": "ARTIFACT_AUDIT",
            "scanned_files": total_scanned,
            "violation_count": len(all_violations),
            "passed": passed,
            "violations": all_violations,
            "targets": [{k: rep[k] for k in keys} for rep in reports],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        if not args.quiet:
            print(f"gate       : ARTIFACT_AUDIT\nscanned    : {total_scanned}\nviolations : {len(all_violations)}")
            for violation in all_violations:
                print(f"violation  : {violation}", file=sys.stderr)
        print(f"ARTIFACT_AUDIT={'PASS' if passed else 'FAIL'}")
        if passed and not args.quiet:
            print("Zero findings.")
    return 0 if passed else 1


__all__ = [
    "ALLOWED_EGRESS_URLS",
    "AuditFinding",
    "audit_archive",
    "audit_shipped_urls",
    "main",
    "scan_python_console_refs",
    "scan_python_urls",
]

if __name__ == "__main__":
    sys.exit(main())
