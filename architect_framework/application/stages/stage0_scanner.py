"""Stage 0 source scanner: metadata-only inventory by source tier with secret hygiene.

Bounded source text is kept in memory for the duration of classification only and is never persisted.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pathspec import GitIgnoreSpec, PathSpec

from architect_framework.application import ports as app_ports
from architect_framework.application.change.generated import generated_outputs
from architect_framework.domain.errors import SecurityError
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.domain.utils.source_encoding import (
    decode_source_bytes as _decode_source_bytes,
    skip_reason_for,
    split_normalized_lines,
)

from architect_framework.application.workspace_layout import default_document_root

_DEFAULT_DOC_ROOT = default_document_root()
_TIER_KEYS = ("tier1_authority", "tier2_implementation", "tier3_verification", "provisional_tier2", "excluded")
CONFLICT_PRECEDENCE: tuple[str, ...] = ("tier1_authority", "tier2_implementation", "tier3_verification")
UNMATCHED_DISPOSITION: str = "provisional_tier2"
BUILTIN_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".aaf",
        _DEFAULT_DOC_ROOT,
        ".venv",
        "venv",
        "env",
        "node_modules",
        "vendor",
        "dist",
        "build",
        "out",
        "target",
        "coverage",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".eggs",
        ".next",
        ".nuxt",
        ".turbo",
        ".gradle",
        ".dart_tool",
    }
)
BUILTIN_SKIP_GLOBS: tuple[str, ...] = (
    "*.lock",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "Cargo.lock",
    "poetry.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "*.sqlite",
    "*.db",
    "*.pyc",
    "*.pyo",
    "*.bin",
)
_PRUNED_WALK_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".aaf",
        _DEFAULT_DOC_ROOT,
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".eggs",
    }
)
_SILENT_RUNTIME_DIRS: frozenset[str] = frozenset({".git", ".hg", ".svn", ".aaf", _DEFAULT_DOC_ROOT})
# Tier patterns use gitignore syntax (one meaning everywhere: `*` never crosses `/`, case-sensitive on every OS); a pattern
# with a `/` is matched at any depth (`_any_depth`), one without already is.
SOURCE_TIERS: dict[str, tuple[str, ...]] = {
    "tier1_authority": (
        "docs/**/*.md",
        "requirements/**/*.md",
        "specifications/**/*.md",
        "ADR/**/*.md",
        "README*.md",
    ),
    "tier2_implementation": (
        "src/**/*",
        "lib/**/*",
        "app/**/*",
        "**/*.py",
        "**/*.ts",
        "**/*.js",
        "**/*.sql",
    ),
    "tier3_verification": (
        "tests/**/*",
        "test/**/*",
        "spec/**/*",
        "fixtures/**/*",
    ),
    "excluded": (
        "node_modules/**",
        "vendor/**",
        ".git/**",
        ".venv/**",
        "build/**",
        "dist/**",
        "__pycache__/**",
        ".pytest_cache/**",
    ),
}


def _any_depth(pattern: str) -> str:
    """In gitignore syntax a ``/`` anchors a pattern to the root; a tier pattern means "at any depth", so say so."""
    return pattern if "/" not in pattern or pattern.startswith("**/") else f"**/{pattern}"


def _tier_spec(patterns: tuple[str, ...]) -> PathSpec:
    return PathSpec.from_lines("gitignore", [_any_depth(pattern) for pattern in patterns])


_BUILTIN_SKIP_SPEC = PathSpec.from_lines("gitignore", BUILTIN_SKIP_GLOBS)


class GitIgnoreMatcher:
    """Matches workspace-relative POSIX paths the way ``git check-ignore`` does, on ``pathspec.GitIgnoreSpec``.

    Sources, lowest precedence first: ``.git/info/exclude``, the root ``.gitignore``, then each deeper ``.gitignore`` on
    the way to the path, each applied relative to its own folder; the last matching pattern wins. A path under an ignored
    folder is ignored, and a ``.gitignore`` inside an ignored folder is never read, because Git never enters it. Matching is
    case-sensitive; an ignore file that is a symlink is skipped; ``core.excludesFile`` and global git configuration belong
    to the machine, not the project, and are never read.
    """

    def __init__(self, workspace_root: Path | None = None) -> None:
        self._root = workspace_root
        self._specs: dict[Path, GitIgnoreSpec | None] = {}
        self._ignored_dirs: dict[str, bool] = {}

    @classmethod
    def from_root(cls, workspace_root: Path) -> GitIgnoreMatcher:
        return cls(Path(workspace_root))

    def _spec(self, ignore_file: Path) -> GitIgnoreSpec | None:
        if ignore_file not in self._specs:
            lines: list[str] = []
            if ignore_file.is_file() and not ignore_file.is_symlink():
                try:
                    lines = ignore_file.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    lines = []
            self._specs[ignore_file] = GitIgnoreSpec.from_lines(lines) if lines else None
        return self._specs[ignore_file]

    def _verdict(self, root: Path, parts: list[str], is_dir: bool) -> bool:
        sources = [(0, self._spec(root / ".git" / "info" / "exclude"))]
        sources += [(depth, self._spec(root.joinpath(*parts[:depth], ".gitignore"))) for depth in range(len(parts))]
        ignored = False
        for depth, spec in sources:
            if spec is None:
                continue
            include = spec.check_file("/".join(parts[depth:]) + ("/" if is_dir else "")).include
            if include is not None:
                ignored = include
        return ignored

    def _dir_ignored(self, root: Path, parts: list[str]) -> bool:
        key = "/".join(parts)
        if key not in self._ignored_dirs:
            parent_ignored = len(parts) > 1 and self._dir_ignored(root, parts[:-1])
            self._ignored_dirs[key] = parent_ignored or self._verdict(root, parts, True)
        return self._ignored_dirs[key]

    def is_ignored(self, rel_path: str, *, is_dir: bool = False) -> bool:
        norm = rel_path.replace("\\", "/").strip("/")
        if self._root is None or not norm:
            return False
        parts = norm.split("/")
        if len(parts) > 1 and self._dir_ignored(self._root, parts[:-1]):
            return True
        return self._verdict(self._root, parts, is_dir)


def is_builtin_excluded(rel_path_str: str) -> bool:
    """Return True if ``rel_path_str`` hits built-in skip directories or globs."""
    norm = rel_path_str.replace("\\", "/").strip("/")
    if not norm:
        return False
    parts = norm.split("/")
    if any(part in BUILTIN_SKIP_DIRS for part in parts[:-1]):
        return True
    return _BUILTIN_SKIP_SPEC.match_file(parts[-1])


def decode_source_bytes(raw_bytes: bytes) -> str | None:
    """Strictly decode UTF-8, UTF-8 BOM, or UTF-16 LE/BE BOM bytes to LF-normalized text, or ``None`` (SPEC_03 S03.0)."""
    decoded = _decode_source_bytes(raw_bytes)
    return decoded.text if decoded.ok else None


@dataclass(frozen=True)
class SourceRecord:
    """Record of a scanned source file with content hash, line count, and tier classification."""

    source_id: str
    path: str
    rel_path: str
    sha256: str
    size_bytes: int
    line_count: int
    tier_role: str
    disposition: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SourceInventoryScanner:
    """Scans sources by tier constants and checks secret hygiene."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        scanner: app_ports.ScannerPort | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo
        self.scanner = scanner or app_ports.get_scanner()
        self._classification_corpus = ""
        self.max_classification_bytes = 1_000_000
        self.max_classification_file_bytes = 64_000
        self.gitignore = GitIgnoreMatcher.from_root(self.workspace_root)
        self._load_policy()

    def _load_policy(self) -> None:
        self.tier_specs: dict[str, PathSpec] = {tier: _tier_spec(patterns) for tier, patterns in SOURCE_TIERS.items()}
        self.conflict_precedence: list[str] = list(CONFLICT_PRECEDENCE)
        self.disposition_rules: dict[str, str] = {"unmatched_disposition": UNMATCHED_DISPOSITION}

    def is_gitignore_ignored(self, rel_path_str: str) -> bool:
        return self.gitignore.is_ignored(rel_path_str)

    def is_excluded(self, rel_path_str: str) -> bool:
        norm = rel_path_str.replace("\\", "/")
        parts = norm.split("/")
        for part in parts[:-1]:
            if part in self.scanner.ignored_dirs or part in BUILTIN_SKIP_DIRS or part.startswith("."):
                return True
        return is_builtin_excluded(norm) or self.tier_specs["excluded"].match_file(norm)

    def classify_tier(self, rel_path_str: str) -> tuple[str, str]:
        if is_secret_path(rel_path_str) or self.is_excluded(rel_path_str):
            return "excluded", "excluded"

        norm = rel_path_str.replace("\\", "/")
        for tier in self.conflict_precedence:
            if self.tier_specs[tier].match_file(norm):
                return tier, "included"

        unmatched = self.disposition_rules.get("unmatched_disposition", "provisional_tier2")
        return unmatched, "provisional"

    def _candidate_files(self, target_paths: list[str | Path] | None) -> list[Path]:
        if target_paths:
            search_roots = [Path(p) if Path(p).is_absolute() else (self.workspace_root / p) for p in target_paths]
        else:
            search_roots = [self.workspace_root]
        candidates: list[Path] = []
        for root in search_roots:
            if not root.exists():
                continue
            if root.is_file():
                candidates.append(root)
            elif root.is_dir():
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [
                        d
                        for d in dirnames
                        if d not in _PRUNED_WALK_DIRS and not d.startswith(".")
                    ]
                    for fname in sorted(filenames):
                        candidates.append(Path(dirpath) / fname)
        return sorted(set(candidates), key=lambda p: str(p))

    def _require_no_secret(self, file_path: Path, rel_path: str) -> None:
        findings = self.scanner.scan_path(file_path)
        if findings:
            raise SecurityError(
                "ERR-SECRET-IN-ARTIFACT",
                f"Forbidden secret file discovered: {rel_path}",
                {"file": rel_path},
            )

    def _relative(self, file_path: Path) -> str:
        try:
            return file_path.relative_to(self.workspace_root).as_posix()
        except ValueError:
            return file_path.name

    def _bounded_text(self, text_content: str, used_bytes: int) -> str:
        """Bounded, ephemeral text for evidence-based matching; never persisted in inventory or snapshots."""
        if used_bytes >= self.max_classification_bytes or not text_content:
            return ""
        remaining = self.max_classification_bytes - used_bytes
        return text_content[: min(self.max_classification_file_bytes, remaining)]

    def scan(self, target_paths: list[str | Path] | None = None) -> dict[str, Any]:
        """Scans workspace sources, computes digests, checks secrets, and creates inventory."""
        files: list[SourceRecord] = []
        skipped: list[dict[str, str]] = []  # user files left out, each with the reason the person is told (S18.3)
        tier_summary = dict.fromkeys(_TIER_KEYS, 0)
        hasher = hashlib.sha256()
        classification_parts: list[str] = []
        classification_bytes = 0
        generated = generated_outputs(self.workspace_root)  # what the runtime wrote is never a source (M7-01)

        for file_path in self._candidate_files(target_paths):
            rel_path = self._relative(file_path)
            if rel_path in generated or any(p in _SILENT_RUNTIME_DIRS for p in rel_path.split("/")[:-1]):
                continue
            if is_secret_path(file_path):
                tier_summary["excluded"] = tier_summary.get("excluded", 0) + 1
                skipped.append({"path": rel_path, "reason": "secret-like name"})
                continue
            if self.is_gitignore_ignored(rel_path):
                tier_summary["excluded"] = tier_summary.get("excluded", 0) + 1
                skipped.append({"path": rel_path, "reason": "ignored by .gitignore"})
                continue

            tier, disp = self.classify_tier(rel_path)
            if tier == "excluded":
                tier_summary["excluded"] = tier_summary.get("excluded", 0) + 1
                skipped.append({"path": rel_path, "reason": "built-in skip list"})
                continue
            self._require_no_secret(file_path, rel_path)

            try:
                raw_bytes = file_path.read_bytes()
            except (OSError, PermissionError):
                skipped.append({"path": rel_path, "reason": "could not be read"})
                continue

            decoded = _decode_source_bytes(raw_bytes)
            if not decoded.ok or decoded.text is None:
                tier_summary["excluded"] = tier_summary.get("excluded", 0) + 1
                skipped.append({"path": rel_path, "reason": skip_reason_for(decoded.reason)})
                continue
            text_content = decoded.text
            file_hash = decoded.raw_sha256
            line_count = len(split_normalized_lines(text_content))

            bounded_text = self._bounded_text(text_content, classification_bytes)
            if bounded_text:
                classification_parts.append(f"\n{rel_path}\n{bounded_text}")
                classification_bytes += len(bounded_text.encode("utf-8"))

            hasher.update(rel_path.encode("utf-8"))
            hasher.update(file_hash.encode("utf-8"))

            tier_summary[tier] = tier_summary.get(tier, 0) + 1
            files.append(
                SourceRecord(
                    source_id=f"SRC-{len(files) + 1:04d}",
                    path=str(file_path),
                    rel_path=rel_path,
                    sha256=file_hash,
                    size_bytes=len(raw_bytes),
                    line_count=line_count,
                    tier_role=tier,
                    disposition=disp,
                )
            )

        self._classification_corpus = "\n".join(classification_parts)
        return {
            "schema_version": "aaf-source-inventory/v1",
            "scanned_at": datetime.now(timezone.utc).isoformat(),
            "source_count": len(files),
            "skipped": skipped,
            "files": [f.to_dict() for f in files],
            "tier_summary": tier_summary,
            "source_snapshot_sha256": hasher.hexdigest(),
        }


__all__ = [
    "BUILTIN_SKIP_DIRS",
    "BUILTIN_SKIP_GLOBS",
    "CONFLICT_PRECEDENCE",
    "GitIgnoreMatcher",
    "SOURCE_TIERS",
    "SourceInventoryScanner",
    "SourceRecord",
    "UNMATCHED_DISPOSITION",
    "decode_source_bytes",
    "is_builtin_excluded",
]
