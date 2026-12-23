"""Secret scanner for pre-commit, packaging gates, and CI preflight.

Enforces P0 security containment: no .env files, private keys, or credentials
may enter release artifacts or packaging inputs (SEC-005, E2E-12).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from architect_framework.domain.errors import SecurityError
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.infrastructure.security.redaction import (
    DEFAULT_REDACTION_MARKER,
    redact_text as _redact_text,
    redact_transcript as _redact_transcript,
    redact_value as _redact_value,
    scan_tokens,
)

IGNORED_DIRS: set[str] = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
}
DISTRIBUTION_SURFACE_ROOTS: tuple[str, ...] = (
    "architect_framework",
    "contracts",
    "exported_skills",
    "agents",
)


class SecretScanError(SecurityError):
    """Raised when an unredacted credential or forbidden secret file is detected."""

    def __init__(self, message: str, findings: list[str] | None = None) -> None:
        super().__init__("ERR-SECRET-IN-ARTIFACT", message, details={"findings": list(findings or [])})
        self.error_code = self.code
        self.findings = list(findings or [])


class SecretScanner:
    """Scans directories and file lists for release-blocking credentials."""

    def __init__(self, ignored_dirs: set[str] | None = None) -> None:
        self.ignored_dirs = ignored_dirs or IGNORED_DIRS

    def scan_path(self, target: Path | str) -> list[str]:
        target_path = Path(target)
        if not target_path.exists():
            return []

        findings: list[str] = []
        if target_path.is_file():
            findings.extend(self._scan_single_file(target_path))
        else:
            for root, dirs, files in os.walk(target_path):
                dirs[:] = [d for d in dirs if d not in self.ignored_dirs]
                for filename in files:
                    file_path = Path(root) / filename
                    findings.extend(self._scan_single_file(file_path))

        return findings

    def scan_path_respecting_gitignore(self, target: Path | str) -> list[str]:
        """Scan only files git would track or add (honours .gitignore).

        Outside a git work tree, or if git is unavailable, falls back to the
        full scan so that nothing is skipped silently.
        """
        root = Path(target)
        try:
            proc = subprocess.run(
                ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                cwd=root,
                capture_output=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError):
            return self.scan_path(root)
        findings: list[str] = []
        for rel in proc.stdout.decode("utf-8", errors="replace").split("\0"):
            file_path = root / rel
            if rel and file_path.is_file() and not set(Path(rel).parts) & self.ignored_dirs:
                findings.extend(self._scan_single_file(file_path))
        return findings

    def scan_distribution_surface(self, plugin_root: Path | str) -> list[str]:
        """Scan only files declared for distribution, not source/forensic workspace state."""
        root = Path(plugin_root).resolve()
        findings: list[str] = []
        for relative in DISTRIBUTION_SURFACE_ROOTS:
            target = root / relative
            if target.exists():
                findings.extend(self.scan_path(target))
        return findings

    def _scan_single_file(self, file_path: Path) -> list[str]:
        findings: list[str] = []
        if is_secret_path(file_path):
            findings.append(f"Forbidden secret filename pattern matched: {file_path}")
            return findings
        if file_path.is_symlink():
            try:
                resolved = file_path.resolve()
            except OSError:
                resolved = file_path
            if is_secret_path(resolved):
                findings.append(f"Forbidden secret filename pattern matched: {file_path}")
                return findings

        # Skip scanning binaries and large files (>2MB)
        if file_path.stat().st_size > 2 * 1024 * 1024:
            return findings

        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return findings

        return self.scan_text(content, str(file_path))

    def scan_text(self, text: str, label: str) -> list[str]:
        """Findings for credential patterns in ``text`` (a page, a payload); ``label`` names where it came from."""
        return scan_tokens(text, label)

    def redact_text(
        self,
        text: str,
        marker: str = DEFAULT_REDACTION_MARKER,
        *,
        extra_secrets: Sequence[str] = (),
        include_env: bool = True,
    ) -> str:
        """``text`` with every credential/token match replaced by ``marker`` (a private key block is replaced whole)."""
        return _redact_text(text, marker, extra_secrets=extra_secrets, include_env=include_env)

    def redact_value(
        self,
        value: Any,
        marker: str = DEFAULT_REDACTION_MARKER,
        *,
        extra_secrets: Sequence[str] = (),
        include_env: bool = False,
    ) -> Any:
        """Recursively redact credential/token strings in structured dicts, lists, and tuples."""
        return _redact_value(value, marker, extra_secrets=extra_secrets, include_env=include_env)

    def redact_transcript(
        self,
        transcript: Any,
        marker: str = DEFAULT_REDACTION_MARKER,
        *,
        extra_secrets: Sequence[str] = (),
        include_env: bool = True,
    ) -> Any:
        """Redact a structured or text/JSON transcript."""
        return _redact_transcript(transcript, marker, extra_secrets=extra_secrets, include_env=include_env)

    def enforce_clean(self, target: Path | str) -> None:
        findings = self.scan_path(target)
        if findings:
            summary = "\n".join(f" - {f}" for f in findings)
            raise SecretScanError(
                f"Release-blocking secret found in packaging surface:\n{summary}",
                findings=findings,
            )


def scan_directory_for_secrets(target: Path | str, enforce: bool = True) -> list[str]:
    scanner = SecretScanner()
    findings = scanner.scan_path(target)
    if enforce and findings:
        scanner.enforce_clean(target)
    return findings


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--respect-gitignore"]
    target = args[0] if args else "."
    try:
        if "--respect-gitignore" in sys.argv[1:]:
            scanner = SecretScanner()
            findings = scanner.scan_path_respecting_gitignore(target)
            if findings:
                summary = "\n".join(f" - {f}" for f in findings)
                raise SecretScanError(
                    f"Release-blocking secret found in packaging surface:\n{summary}", findings=findings
                )
        else:
            findings = scan_directory_for_secrets(target, enforce=True)
        print(f"Secret scan PASS: 0 secrets found in {target}")
        return 0
    except SecretScanError as e:
        print(f"Secret scan FAIL: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
