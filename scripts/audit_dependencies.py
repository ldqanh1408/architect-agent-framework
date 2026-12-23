#!/usr/bin/env python3
"""Fail-closed dependency vulnerability audit on ``requirements.lock.txt`` (SPEC_12 S12.1 #16, P09-11).

Validates lock integrity (hash-pinned, pip-readable, and direct dependencies covered) and audits
every pinned `(name, version)` pair via ``pip-audit``, the OSV batch advisory API, or an explicit
offline JSON advisory database (``--advisory-db``). Failures raise typed domain errors
(``SecurityError`` / ``PipelineError``) and exit nonzero; never silent success.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from architect_framework.domain.errors import PipelineError, SecurityError
from scripts.audit_dependency_scanners import (
    ADVISORY_DB_SCHEMA,
    ERROR_CODE_PRECONDITION,
    OSV_BATCH_URL,
    classify_severity,
    cvss3_base_score,
    has_pip_audit,
    scan_with_local_db,
    scan_with_osv,
    scan_with_pip_audit,
)
from scripts.pin_dependencies import (
    LOCK_NAME,
    LockError,
    _direct_dependencies,
    _project,
    parse_lock,
    require_every_pin_hashed,
    require_floors_are_pins,
    require_pip_can_read_the_lock,
)

BLOCKING_SEVERITIES_HIGH = frozenset({"CRITICAL", "HIGH", "UNKNOWN"})
VALID_SCANNERS = ("auto", "pip-audit", "osv", "db")
VALID_THRESHOLDS = ("high", "any")
ERROR_CODE_VULNERABLE = "ERR-SECURITY-VIOLATION"

__all__ = [
    "ADVISORY_DB_SCHEMA",
    "OSV_BATCH_URL",
    "AdvisoryFinding",
    "AuditReport",
    "audit_dependencies",
    "classify_severity",
    "cvss3_base_score",
    "is_blocking_severity",
    "main",
    "scan_with_local_db",
    "scan_with_osv",
    "scan_with_pip_audit",
    "validate_lock_pins",
]


@dataclass(frozen=True)
class AdvisoryFinding:
    """Normalized vulnerability advisory record for a pinned dependency."""

    package: str
    version: str
    advisory_id: str
    aliases: tuple[str, ...]
    severity: str
    cvss_score: float | None
    fix_versions: tuple[str, ...]
    summary: str
    blocking: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AuditReport:
    """Structured result of a dependency vulnerability audit."""

    status: str
    scanner: str
    lock_path: str
    severity_threshold: str
    pins_audited: int
    findings: tuple[AdvisoryFinding, ...]
    blocking_findings: tuple[AdvisoryFinding, ...]
    error_code: str | None = None
    error_type: str | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "scanner": self.scanner,
            "lock_path": self.lock_path,
            "severity_threshold": self.severity_threshold,
            "pins_audited": self.pins_audited,
            "total_findings": len(self.findings),
            "blocking_count": len(self.blocking_findings),
            "findings": [item.to_dict() for item in self.findings],
            "error_code": self.error_code,
            "error_type": self.error_type,
            "message": self.message,
        }


def validate_lock_pins(
    lock_path: Path,
    *,
    check_direct: bool = True,
    pyproject_path: Path | None = None,
) -> list[tuple[str, str]]:
    """Validate lock syntax, SHA-256 hashes, pip continuations, and direct dependency pins."""
    if not lock_path.is_file():
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"dependency lock file missing: {lock_path}",
            {"lock_path": str(lock_path)},
        )
    try:
        text = lock_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"cannot read dependency lock file {lock_path}: {exc}",
            {"lock_path": str(lock_path)},
        ) from exc

    try:
        pins = parse_lock(text)
        require_every_pin_hashed(pins)
        require_pip_can_read_the_lock(text, pins)
        if check_direct:
            if pyproject_path is not None:
                doc = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
                project = doc.get("project")
                if not isinstance(project, dict):
                    raise LockError("pyproject.toml must define [project]")
            else:
                project = _project()
            require_floors_are_pins(pins, _direct_dependencies(project))
    except LockError as exc:
        raise SecurityError(
            ERROR_CODE_VULNERABLE,
            f"dependency lock integrity failure: {exc}",
            {"lock_path": str(lock_path)},
        ) from exc
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"cannot read project manifest for dependency lock check: {exc}",
            {"lock_path": str(lock_path)},
        ) from exc

    seen: set[tuple[str, str]] = set()
    ordered: list[tuple[str, str]] = []
    for name in sorted(pins):
        for entry in pins[name]["entries"]:
            pair = (str(entry["name"]), str(entry["version"]))
            if pair not in seen:
                seen.add(pair)
                ordered.append(pair)
    return ordered


def is_blocking_severity(severity: str, *, threshold: str = "high") -> bool:
    """Return True when `severity` violates the configured release threshold."""
    if threshold == "any":
        return True
    return severity in BLOCKING_SEVERITIES_HIGH


def _build_findings(raw_records: Sequence[dict[str, Any]], *, threshold: str) -> list[AdvisoryFinding]:
    findings: list[AdvisoryFinding] = []
    for item in raw_records:
        if not isinstance(item, dict):
            raise PipelineError(ERROR_CODE_PRECONDITION, "advisory record is not an object")
        if item.get("withdrawn"):
            continue
        pkg = str(item.get("package") or "").strip()
        ver = str(item.get("version") or "").strip()
        adv_id = str(item.get("id") or "").strip()
        if not pkg or not ver or not adv_id:
            raise PipelineError(ERROR_CODE_PRECONDITION, "advisory record missing package, version, or id")
        severity, score = classify_severity(
            item.get("severity"),
            cvss_score=item.get("cvss_score"),
            cvss_vectors=item.get("cvss_vectors") or (),
        )
        findings.append(
            AdvisoryFinding(
                package=pkg,
                version=ver,
                advisory_id=adv_id,
                aliases=tuple(str(a) for a in (item.get("aliases") or ())),
                severity=severity,
                cvss_score=score,
                fix_versions=tuple(str(v) for v in (item.get("fix_versions") or ())),
                summary=str(item.get("summary") or "")[:300],
                blocking=is_blocking_severity(severity, threshold=threshold),
            )
        )
    findings.sort(key=lambda f: (f.package, f.version, f.advisory_id))
    return findings


def audit_dependencies(
    lock_path: Path,
    *,
    scanner: str = "auto",
    advisory_db: Path | None = None,
    offline: bool = False,
    severity_threshold: str = "high",
    check_direct: bool = True,
    pyproject_path: Path | None = None,
    custom_scanner: Callable[[Sequence[tuple[str, str]]], tuple[str, list[dict[str, Any]]]] | None = None,
) -> AuditReport:
    """Validate `lock_path` and fail closed on missing tooling, unreachable feeds, or blocking CVEs."""
    if scanner not in VALID_SCANNERS:
        raise PipelineError(ERROR_CODE_PRECONDITION, f"unknown dependency scanner {scanner!r}")
    if severity_threshold not in VALID_THRESHOLDS:
        raise PipelineError(ERROR_CODE_PRECONDITION, f"unknown severity threshold {severity_threshold!r}")
    if advisory_db is not None and scanner in ("pip-audit", "osv"):
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"scanner={scanner!r} cannot be combined with --advisory-db",
        )

    pins = validate_lock_pins(lock_path, check_direct=check_direct, pyproject_path=pyproject_path)

    if custom_scanner is not None:
        used_scanner, raw_records = custom_scanner(pins)
    elif advisory_db is not None or scanner == "db":
        if advisory_db is None:
            raise PipelineError(ERROR_CODE_PRECONDITION, "scanner='db' requires --advisory-db")
        used_scanner, raw_records = scan_with_local_db(pins, advisory_db)
    elif offline:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            "offline dependency audit requires --advisory-db; cannot assert no CVEs without an advisory source",
        )
    elif scanner == "pip-audit":
        used_scanner, raw_records = scan_with_pip_audit(lock_path)
    elif scanner == "osv":
        used_scanner, raw_records = scan_with_osv(pins)
    elif has_pip_audit():
        used_scanner, raw_records = scan_with_pip_audit(lock_path)
    else:
        used_scanner, raw_records = scan_with_osv(pins)

    findings = tuple(_build_findings(raw_records, threshold=severity_threshold))
    blocking = tuple(item for item in findings if item.blocking)
    if blocking:
        summary = ", ".join(f"{f.package}=={f.version} ({f.advisory_id}:{f.severity})" for f in blocking[:5])
        msg = f"dependency audit found {len(blocking)} blocking advisory(ies): {summary}"
        failed_report = AuditReport(
            status="FAIL",
            scanner=used_scanner,
            lock_path=str(lock_path),
            severity_threshold=severity_threshold,
            pins_audited=len(pins),
            findings=findings,
            blocking_findings=blocking,
            error_code=ERROR_CODE_VULNERABLE,
            error_type="SecurityError",
            message=msg,
        )
        raise SecurityError(
            ERROR_CODE_VULNERABLE,
            msg,
            {"report": failed_report.to_dict(), "findings": [item.to_dict() for item in blocking]},
        )

    return AuditReport(
        status="PASS",
        scanner=used_scanner,
        lock_path=str(lock_path),
        severity_threshold=severity_threshold,
        pins_audited=len(pins),
        findings=findings,
        blocking_findings=(),
    )


def _emit_error_payload(
    *,
    as_json: bool,
    scanner: str,
    lock_path: Path,
    severity: str,
    error_type: str,
    exc: SecurityError | PipelineError,
) -> None:
    report_dict = exc.details.get("report")
    if as_json:
        payload = (
            report_dict
            if isinstance(report_dict, dict)
            else AuditReport(
                status="FAIL",
                scanner=scanner,
                lock_path=str(lock_path),
                severity_threshold=severity,
                pins_audited=0,
                findings=(),
                blocking_findings=(),
                error_code=exc.code,
                error_type=error_type,
                message=exc.message,
            ).to_dict()
        )
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    print(f"DEPENDENCY_AUDIT=FAIL code={exc.code} error={error_type}: {exc.message}", file=sys.stderr)
    for item in exc.details.get("findings") or ():
        print(
            f"  BLOCK {item['package']}=={item['version']} {item['advisory_id']} "
            f"severity={item['severity']} fix={','.join(item.get('fix_versions') or ()) or 'none'}",
            file=sys.stderr,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail-closed CVE audit on requirements.lock.txt.")
    parser.add_argument("--lock", default=LOCK_NAME, help=f"lock file path (default: {LOCK_NAME})")
    parser.add_argument("--scanner", choices=VALID_SCANNERS, default="auto", help="advisory scanner backend")
    parser.add_argument("--advisory-db", default=None, help="optional offline JSON advisory database path")
    parser.add_argument("--offline", action="store_true", help="refuse network calls (requires --advisory-db)")
    parser.add_argument("--severity", choices=VALID_THRESHOLDS, default="high", help="blocking severity threshold")
    parser.add_argument(
        "--no-check-direct", action="store_true", help="skip pyproject.toml direct-dependency pin check"
    )
    parser.add_argument("--json", action="store_true", help="emit one JSON report")
    args = parser.parse_args(argv)

    raw_lock = Path(args.lock)
    lock_path = raw_lock if raw_lock.is_absolute() else (REPO_ROOT / raw_lock)
    db_path = Path(args.advisory_db).expanduser().resolve() if args.advisory_db else None

    try:
        report = audit_dependencies(
            lock_path,
            scanner=args.scanner,
            advisory_db=db_path,
            offline=args.offline,
            severity_threshold=args.severity,
            check_direct=not args.no_check_direct,
        )
    except SecurityError as exc:
        _emit_error_payload(
            as_json=args.json,
            scanner=args.scanner,
            lock_path=lock_path,
            severity=args.severity,
            error_type="SecurityError",
            exc=exc,
        )
        return 1
    except PipelineError as exc:
        _emit_error_payload(
            as_json=args.json,
            scanner=args.scanner,
            lock_path=lock_path,
            severity=args.severity,
            error_type="PipelineError",
            exc=exc,
        )
        return 2

    if args.json:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        print(
            f"DEPENDENCY_AUDIT=PASS scanner={report.scanner} lock={lock_path.name} "
            f"pins={report.pins_audited} findings={len(report.findings)} blocking=0"
        )
        for item in report.findings:
            print(f"  WARN {item.package}=={item.version} {item.advisory_id} severity={item.severity}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
