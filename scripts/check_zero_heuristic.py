#!/usr/bin/env python3
"""Repository-level zero-heuristic invariant gate and specifications (SPEC_13 S13.5, SPEC_15 S15.9, P08-05).

Provides deterministic module and repository auditing over shipped Python modules under
`architect_framework/` (excluding the frozen Console package per D-07) using pure stdlib
AST rules from `scripts/zero_heuristic_rules.py`.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[1])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

from scripts.zero_heuristic_constants import (
    GATEWAY_ALLOWED_PREFIXES,
    RETIRED_PACKAGE_DIRS,
    RULE_CODES,
)
from scripts.zero_heuristic_rules import (
    InvariantFinding,
    ModuleSource,
    Violation,
    check_module_source,
    exports_forbidden_gateway_symbols,
)

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
GATE_NAME = "GATE-ZERO-HEURISTIC-INVARIANTS"
SCAN_ROOT = "architect_framework"
FROZEN_CONSOLE_PREFIX = "architect_framework/console/"
FROZEN_CONSOLE_FILES: frozenset[str] = frozenset(
    {
        "architect_framework/application/console_attested.py",
        "architect_framework/application/console_commands.py",
        "architect_framework/interfaces/console_composition.py",
    }
)


def _is_shipped_module(rel_path: str) -> bool:
    if rel_path.startswith(FROZEN_CONSOLE_PREFIX) or rel_path in FROZEN_CONSOLE_FILES:
        return False
    return "/__pycache__/" not in rel_path


def _module_of(rel_path: str) -> str:
    return rel_path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def check_retired_packages(repo_root: Path) -> tuple[InvariantFinding, ...]:
    """Fail if any retired v4 package directory exists under `architect_framework/`."""
    root = Path(repo_root).resolve()
    findings: list[InvariantFinding] = []
    for rel_dir in RETIRED_PACKAGE_DIRS:
        if (root / rel_dir).exists():
            findings.append(
                InvariantFinding(
                    code="ZH-RETIRED-PACKAGE",
                    path=rel_dir,
                    line=0,
                    message=f"retired v4 directory {rel_dir!r} must not exist in v1.0.0",
                )
            )
    return tuple(findings)


def audit_zero_heuristic(repo_root: Path) -> dict[str, Any]:
    """Run every ported zero-heuristic and v18 AST/structural rule across shipped `architect_framework/`."""
    root = Path(repo_root).resolve()
    scan_dir = root / SCAN_ROOT
    files = (
        [
            path
            for path in sorted(scan_dir.rglob("*.py"))
            if _is_shipped_module(path.relative_to(root).as_posix())
        ]
        if scan_dir.is_dir()
        else []
    )

    sources: dict[str, str] = {}
    parsed: dict[str, ast.Module] = {}
    findings: list[InvariantFinding] = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        source = path.read_text(encoding="utf-8")
        sources[rel] = source
        try:
            parsed[rel] = ast.parse(source, filename=rel)
        except SyntaxError as exc:
            findings.append(InvariantFinding("ZH-SYNTAX", rel, exc.lineno or 0, exc.msg))

    reexporters = frozenset(
        _module_of(rel)
        for rel, tree in parsed.items()
        if not any(rel.startswith(prefix) for prefix in GATEWAY_ALLOWED_PREFIXES)
        and exports_forbidden_gateway_symbols(tree)
    )

    for rel in sorted(parsed):
        findings.extend(check_module_source(sources[rel], rel, reexporters=reexporters))

    findings.extend(check_retired_packages(root))
    findings.sort(key=lambda item: (item.path, item.line, item.code, item.message))
    return {
        "gate": GATE_NAME,
        "rule_codes": RULE_CODES,
        "scanned_files": len(files),
        "violation_count": len(findings),
        "passed": not findings,
        "violations": [finding.render() for finding in findings],
        "findings": tuple(findings),
    }


@dataclass(frozen=True)
class InvariantReport:
    """Aggregated evaluation result of a zero-heuristic invariant specification."""

    satisfied: bool
    violations: tuple[Violation, ...] = ()


class ZeroHeuristicModuleSpec:
    """Deterministic specification enforcing all module-level zero-heuristic invariants."""

    def __init__(self, *, reexporters: frozenset[str] = frozenset()) -> None:
        self._reexporters = reexporters

    def evaluate(self, candidate: ModuleSource) -> InvariantReport:
        """Evaluate `candidate` against all module-level zero-heuristic rules."""
        findings = check_module_source(candidate.source, candidate.rel_path, reexporters=self._reexporters)
        violations = tuple(finding.to_violation() for finding in findings)
        return InvariantReport(satisfied=not violations, violations=violations)

    def is_satisfied_by(self, candidate: ModuleSource) -> bool:
        """Return True iff `candidate` has zero zero-heuristic violations."""
        return self.evaluate(candidate).satisfied


class ZeroHeuristicRepositorySpec:
    """Deterministic specification enforcing all zero-heuristic invariants across a repository root."""

    def evaluate(self, candidate: Path) -> InvariantReport:
        """Evaluate every shipped module and retired-package rule under `candidate`."""
        report = audit_zero_heuristic(candidate)
        findings: tuple[InvariantFinding, ...] = report["findings"]
        violations = tuple(finding.to_violation() for finding in findings)
        return InvariantReport(satisfied=not violations, violations=violations)

    def is_satisfied_by(self, candidate: Path) -> bool:
        """Return True iff the repository at `candidate` has zero zero-heuristic violations."""
        return self.evaluate(candidate).satisfied


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint scanning `repo_root` and exiting 0 when clean or 1 on violations."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(DEFAULT_REPO_ROOT), help="repository root (default: script parent)")
    parser.add_argument("--json", action="store_true", help="emit JSON report")
    parser.add_argument("--quiet", action="store_true", help="print only verdict line")
    args = parser.parse_args(argv)

    report = audit_zero_heuristic(Path(args.root).resolve())
    if args.json:
        payload = {
            "gate": report["gate"],
            "rule_codes": list(report["rule_codes"]),
            "scanned_files": report["scanned_files"],
            "violation_count": report["violation_count"],
            "passed": report["passed"],
            "violations": report["violations"],
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        if not args.quiet:
            print(f"gate       : {report['gate']}")
            print(f"scanned    : {report['scanned_files']}")
            print(f"violations : {report['violation_count']}")
            for violation in report["violations"]:
                print(f"violation  : {violation}", file=sys.stderr)
        print(f"ZERO_HEURISTIC={'PASS' if report['passed'] else 'FAIL'}")
    return 0 if report["passed"] else 1


__all__ = [
    "GATE_NAME",
    "RETIRED_PACKAGE_DIRS",
    "RULE_CODES",
    "InvariantFinding",
    "InvariantReport",
    "ModuleSource",
    "Violation",
    "ZeroHeuristicModuleSpec",
    "ZeroHeuristicRepositorySpec",
    "audit_zero_heuristic",
    "check_module_source",
    "check_retired_packages",
    "main",
]

if __name__ == "__main__":
    sys.exit(main())
