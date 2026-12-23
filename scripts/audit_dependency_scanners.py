#!/usr/bin/env python3
"""Vulnerability scanner backends and CVSS severity helpers for ``scripts/audit_dependencies.py`` (P09-11)."""

from __future__ import annotations

import importlib.util
import json
import math
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from architect_framework.domain.errors import PipelineError
from scripts.pin_dependencies import _normalise

OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_VULN_URL = "https://api.osv.dev/v1/vulns/{vuln_id}"
ADVISORY_DB_SCHEMA = "aaf-advisory-db/v1"
ERROR_CODE_PRECONDITION = "ERR-STAGE-PRECONDITION-FAILED"

_CVSS3_AV = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.20}
_CVSS3_AC = {"L": 0.77, "H": 0.44}
_CVSS3_UI = {"N": 0.85, "R": 0.62}
_CVSS3_PR_U = {"N": 0.85, "L": 0.62, "H": 0.27}
_CVSS3_PR_C = {"N": 0.85, "L": 0.68, "H": 0.50}
_CVSS3_CIA = {"N": 0.0, "L": 0.22, "H": 0.56}


def cvss3_base_score(vector: str) -> float | None:
    """Compute CVSS v3.0/v3.1 base score from a vector string, or return None if unparseable."""
    if not vector.startswith(("CVSS:3.0/", "CVSS:3.1/")):
        return None
    metrics: dict[str, str] = {}
    for part in vector.split("/")[1:]:
        if ":" not in part:
            return None
        key, value = part.split(":", 1)
        metrics[key] = value
    scope = metrics.get("S")
    pr_table = _CVSS3_PR_C if scope == "C" else _CVSS3_PR_U
    av = _CVSS3_AV.get(metrics.get("AV", ""))
    ac = _CVSS3_AC.get(metrics.get("AC", ""))
    pr = pr_table.get(metrics.get("PR", ""))
    ui = _CVSS3_UI.get(metrics.get("UI", ""))
    c_val = _CVSS3_CIA.get(metrics.get("C", ""))
    i_val = _CVSS3_CIA.get(metrics.get("I", ""))
    a_val = _CVSS3_CIA.get(metrics.get("A", ""))
    if (
        scope not in ("U", "C")
        or av is None
        or ac is None
        or pr is None
        or ui is None
        or c_val is None
        or i_val is None
        or a_val is None
    ):
        return None
    iss = 1.0 - ((1.0 - c_val) * (1.0 - i_val) * (1.0 - a_val))
    impact = 6.42 * iss if scope == "U" else 7.52 * (iss - 0.029) - 3.25 * ((iss - 0.02) ** 15)
    if impact <= 0.0:
        return 0.0
    exploitability = 8.22 * av * ac * pr * ui
    raw = min(impact + exploitability, 10.0) if scope == "U" else min(1.08 * (impact + exploitability), 10.0)
    return math.ceil(round(raw, 6) * 10.0) / 10.0


def classify_severity(
    raw_severity: str | None = None,
    *,
    cvss_score: float | None = None,
    cvss_vectors: Sequence[str] = (),
) -> tuple[str, float | None]:
    """Normalize advisory severity into CRITICAL/HIGH/MEDIUM/LOW/UNKNOWN plus optional score."""
    parsed_score = (
        float(cvss_score)
        if isinstance(cvss_score, (int, float))
        and not isinstance(cvss_score, bool)
        and math.isfinite(cvss_score)
        and 0.0 <= float(cvss_score) <= 10.0
        else None
    )
    if parsed_score is None:
        scores = [s for vec in cvss_vectors if (s := cvss3_base_score(str(vec))) is not None]
        if scores:
            parsed_score = max(scores)

    if isinstance(raw_severity, str) and raw_severity.strip():
        label = raw_severity.strip().upper()
        if label == "MODERATE":
            label = "MEDIUM"
        if label in {"CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"}:
            return label, parsed_score

    if parsed_score is not None:
        if parsed_score >= 9.0:
            return "CRITICAL", parsed_score
        if parsed_score >= 7.0:
            return "HIGH", parsed_score
        if parsed_score >= 4.0:
            return "MEDIUM", parsed_score
        return "LOW", parsed_score
    return "UNKNOWN", None


def has_pip_audit() -> bool:
    """Return True when ``pip-audit`` CLI or ``pip_audit`` module is installed."""
    return bool(shutil.which("pip-audit")) or importlib.util.find_spec("pip_audit") is not None


def _resolve_pip_audit_command(tool_path: str | None = None) -> list[str]:
    if tool_path:
        return [tool_path]
    exe = shutil.which("pip-audit")
    if exe:
        return [exe]
    if importlib.util.find_spec("pip_audit") is not None:
        return [sys.executable, "-m", "pip_audit"]
    raise PipelineError(
        ERROR_CODE_PRECONDITION,
        "pip-audit executable/module is not installed",
        {"scanner": "pip-audit"},
    )


def scan_with_pip_audit(
    lock_path: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
    tool_path: str | None = None,
    timeout: float = 180.0,
) -> tuple[str, list[dict[str, Any]]]:
    """Run ``pip-audit`` against ``lock_path`` in JSON mode and return raw advisory records."""
    base_cmd = _resolve_pip_audit_command(tool_path)
    cmd = [*base_cmd, "-r", str(lock_path), "--no-deps", "--disable-pip", "--format", "json"]
    run_fn = runner or subprocess.run
    try:
        proc = run_fn(
            cmd,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"pip-audit execution failed: {exc}",
            {"scanner": "pip-audit"},
        ) from exc

    if proc.returncode not in (0, 1):
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"pip-audit exited with error code {proc.returncode}: {detail}",
            {"scanner": "pip-audit", "returncode": proc.returncode},
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"pip-audit returned invalid JSON: {exc}",
            {"scanner": "pip-audit"},
        ) from exc

    deps = payload.get("dependencies") if isinstance(payload, dict) else payload
    if not isinstance(deps, list) or not deps:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            "pip-audit JSON output missing dependency list",
            {"scanner": "pip-audit"},
        )

    records: list[dict[str, Any]] = []
    for dep in deps:
        if not isinstance(dep, dict):
            raise PipelineError(ERROR_CODE_PRECONDITION, "pip-audit JSON contains non-object entry")
        if dep.get("skip_reason"):
            raise PipelineError(
                ERROR_CODE_PRECONDITION,
                f"pip-audit skipped dependency {dep.get('name') or '<unknown>'}: {dep['skip_reason']}",
                {"scanner": "pip-audit"},
            )
        pkg_name = _normalise(str(dep.get("name") or ""))
        pkg_ver = str(dep.get("version") or "").strip()
        if not pkg_name or not pkg_ver:
            raise PipelineError(ERROR_CODE_PRECONDITION, "pip-audit entry missing package name or version")
        vulns = dep.get("vulns")
        if not isinstance(vulns, list):
            raise PipelineError(ERROR_CODE_PRECONDITION, f"pip-audit entry for {pkg_name} has invalid vulns")
        for vuln in vulns:
            if not isinstance(vuln, dict):
                raise PipelineError(ERROR_CODE_PRECONDITION, f"pip-audit vuln for {pkg_name} is not an object")
            vuln_id = str(vuln.get("id") or "").strip()
            if not vuln_id:
                raise PipelineError(ERROR_CODE_PRECONDITION, f"pip-audit vuln for {pkg_name} missing id")
            records.append(
                {
                    "package": pkg_name,
                    "version": pkg_ver,
                    "id": vuln_id,
                    "aliases": list(vuln.get("aliases") or ()),
                    "severity": vuln.get("severity"),
                    "cvss_score": vuln.get("cvss_score"),
                    "cvss_vectors": list(vuln.get("cvss_vectors") or ()),
                    "fix_versions": list(vuln.get("fix_versions") or ()),
                    "summary": str(vuln.get("description") or vuln.get("summary") or ""),
                    "withdrawn": vuln.get("withdrawn"),
                }
            )
    if proc.returncode == 1 and not records:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            "pip-audit exited 1 without reporting vulnerability records",
            {"scanner": "pip-audit"},
        )
    return "pip-audit", records


def _extract_osv_fixed_versions(vuln: dict[str, Any]) -> list[str]:
    fixed: list[str] = []
    for affected in vuln.get("affected") or ():
        if not isinstance(affected, dict):
            continue
        for rng in affected.get("ranges") or ():
            if not isinstance(rng, dict):
                continue
            for ev in rng.get("events") or ():
                if isinstance(ev, dict) and ev.get("fixed"):
                    fixed.append(str(ev["fixed"]))
    return sorted(set(fixed))


def scan_with_osv(
    pins: Sequence[tuple[str, str]],
    *,
    opener: Callable[..., Any] | None = None,
    timeout: float = 30.0,
) -> tuple[str, list[dict[str, Any]]]:
    """Query OSV batch API for all pinned `(name, version)` pairs; fail closed on network/schema error."""
    open_fn = opener or urllib.request.urlopen
    queries = [{"package": {"name": name, "ecosystem": "PyPI"}, "version": ver} for name, ver in pins]
    req = urllib.request.Request(
        OSV_BATCH_URL,
        data=json.dumps({"queries": queries}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with open_fn(req, timeout=timeout) as resp:
            batch_payload = json.loads(resp.read().decode("utf-8"))
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ) as exc:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"OSV advisory batch query failed: {exc}",
            {"scanner": "osv-api", "url": OSV_BATCH_URL},
        ) from exc

    results = batch_payload.get("results") if isinstance(batch_payload, dict) else None
    if not isinstance(results, list) or len(results) != len(pins):
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            "OSV batch response missing or mismatched result count",
            {"scanner": "osv-api"},
        )

    detail_cache: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    for (name, ver), entry in zip(pins, results):
        if not isinstance(entry, dict):
            raise PipelineError(ERROR_CODE_PRECONDITION, "OSV result item is not an object")
        raw_vulns = entry.get("vulns")
        if raw_vulns is not None and not isinstance(raw_vulns, list):
            raise PipelineError(ERROR_CODE_PRECONDITION, "OSV result vulns field is not a list")
        for item in raw_vulns or ():
            if not isinstance(item, dict) or not item.get("id"):
                raise PipelineError(ERROR_CODE_PRECONDITION, "OSV vulnerability entry missing id")
            vuln_id = str(item["id"])
            detail = item
            if "database_specific" not in item and "severity" not in item:
                if vuln_id not in detail_cache:
                    quoted_id = urllib.parse.quote(vuln_id, safe="")
                    detail_req = urllib.request.Request(OSV_VULN_URL.format(vuln_id=quoted_id), method="GET")
                    try:
                        with open_fn(detail_req, timeout=timeout) as resp:
                            loaded = json.loads(resp.read().decode("utf-8"))
                    except (
                        urllib.error.HTTPError,
                        urllib.error.URLError,
                        TimeoutError,
                        OSError,
                        UnicodeDecodeError,
                        json.JSONDecodeError,
                    ) as exc:
                        raise PipelineError(
                            ERROR_CODE_PRECONDITION,
                            f"OSV vulnerability detail lookup failed for {vuln_id}: {exc}",
                            {"scanner": "osv-api", "vuln_id": vuln_id},
                        ) from exc
                    if not isinstance(loaded, dict):
                        raise PipelineError(ERROR_CODE_PRECONDITION, f"OSV detail for {vuln_id} is not an object")
                    detail_cache[vuln_id] = loaded
                detail = detail_cache[vuln_id]
            db_spec = detail.get("database_specific") if isinstance(detail.get("database_specific"), dict) else {}
            vectors = [
                str(s["score"]) for s in (detail.get("severity") or ()) if isinstance(s, dict) and s.get("score")
            ]
            records.append(
                {
                    "package": _normalise(name),
                    "version": ver,
                    "id": vuln_id,
                    "aliases": list(detail.get("aliases") or ()),
                    "severity": db_spec.get("severity"),
                    "cvss_score": None,
                    "cvss_vectors": vectors,
                    "fix_versions": _extract_osv_fixed_versions(detail),
                    "summary": str(detail.get("summary") or detail.get("details") or ""),
                    "withdrawn": detail.get("withdrawn"),
                }
            )
    return "osv-api", records


def scan_with_local_db(pins: Sequence[tuple[str, str]], db_path: Path) -> tuple[str, list[dict[str, Any]]]:
    """Audit pinned packages against an explicit offline ``aaf-advisory-db/v1`` JSON file."""
    if not db_path.is_file():
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"advisory database file missing: {db_path}",
            {"scanner": "advisory-db", "db_path": str(db_path)},
        )
    try:
        doc = json.loads(db_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"cannot parse advisory database {db_path}: {exc}",
            {"scanner": "advisory-db", "db_path": str(db_path)},
        ) from exc

    if (
        not isinstance(doc, dict)
        or doc.get("schema") != ADVISORY_DB_SCHEMA
        or not isinstance(doc.get("advisories"), list)
    ):
        raise PipelineError(
            ERROR_CODE_PRECONDITION,
            f"invalid advisory database schema in {db_path} (expected {ADVISORY_DB_SCHEMA})",
            {"scanner": "advisory-db", "db_path": str(db_path)},
        )

    by_pkg: dict[str, list[dict[str, Any]]] = {}
    for entry in doc["advisories"]:
        if not isinstance(entry, dict):
            raise PipelineError(ERROR_CODE_PRECONDITION, "advisory DB entry is not an object")
        pkg = entry.get("package")
        adv_id = entry.get("id")
        versions = entry.get("versions")
        if (
            not isinstance(pkg, str)
            or not pkg.strip()
            or not isinstance(adv_id, str)
            or not adv_id.strip()
            or not isinstance(versions, list)
        ):
            raise PipelineError(ERROR_CODE_PRECONDITION, "advisory DB entry missing required package/id/versions")
        by_pkg.setdefault(_normalise(pkg), []).append(entry)

    records: list[dict[str, Any]] = []
    for name, ver in pins:
        for entry in by_pkg.get(_normalise(name), ()):
            if ver not in {str(v) for v in entry["versions"]}:
                continue
            records.append(
                {
                    "package": _normalise(name),
                    "version": ver,
                    "id": str(entry["id"]),
                    "aliases": list(entry.get("aliases") or ()),
                    "severity": entry.get("severity"),
                    "cvss_score": entry.get("cvss_score"),
                    "cvss_vectors": list(entry.get("cvss_vectors") or ()),
                    "fix_versions": list(entry.get("fix_versions") or ()),
                    "summary": str(entry.get("summary") or ""),
                    "withdrawn": entry.get("withdrawn"),
                }
            )
    return "advisory-db", records
