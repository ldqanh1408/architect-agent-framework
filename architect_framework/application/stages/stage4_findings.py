"""Normalized Stage 4 findings model and lineage persistence (SPEC_09 S09.4).

Every review critic and deterministic DAG finding shares one canonical record
shape: ``{finding_id, page, clause?, severity, check_id, message, evidence[],
status, line?, opened_at_revision?, resolved_at_revision?}``. Statuses are
restricted to ``OPEN`` and ``RESOLVED`` (``ACCEPTED`` is rejected fail-closed).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from architect_framework.application.documents.disk_sync import _disk_matches_head
from architect_framework.application.documents.revisions import Revision, RevisionStore
from architect_framework.application.stages.repair_impact import RUN_REPORT_REL
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

FINDING_STATUSES: tuple[str, ...] = ("OPEN", "RESOLVED")
FINDING_SEVERITIES: tuple[str, ...] = ("blocker", "major", "minor")
LINEAGE_SCHEMA = "aaf-critic-lineage/v1"

_RE_CIT = re.compile(r"^DTG-09\s+\[(CIT-\d{2})\]\s+([^:\s]+):(\d+):\s*(.+)$")
_RE_DTG = re.compile(r"^(DTG-\d{2})\s+(.+)$")
_RE_CLAUSE = re.compile(r"\bClause\s+([A-Za-z0-9_.-]+)\b")
_RE_MD_PATH = re.compile(r"([A-Za-z0-9_./-]+\.md)\b")


def deterministic_finding_id(
    *,
    page: str | None,
    clause: str | None,
    check_id: str,
    message: str,
    source: str = "dag",
) -> str:
    payload = json.dumps((source, page, clause, check_id, message), ensure_ascii=False).encode("utf-8")
    return f"fnd-{hashlib.sha256(payload).hexdigest()[:12]}"


def _normalize_page(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"finding page must be a string or None: {value!r}")
    text = value.strip().replace("\\", "/")
    return text or None


def _normalize_evidence(raw: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    items: list[dict[str, Any]] = []
    ev = raw.get("evidence")
    if ev is not None:
        if not isinstance(ev, Sequence) or isinstance(ev, (str, bytes)):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "finding evidence must be a sequence")
        for entry in ev:
            if isinstance(entry, Mapping):
                items.append(dict(entry))
            elif isinstance(entry, str) and entry.strip():
                items.append({"kind": "note", "text": entry.strip()})
            else:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"invalid evidence entry: {entry!r}")
    quotes = raw.get("evidence_quotes")
    if not items and quotes is not None:
        if not isinstance(quotes, Sequence) or isinstance(quotes, (str, bytes)):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "finding evidence_quotes must be a sequence")
        for q in quotes:
            if isinstance(q, str) and q.strip():
                items.append({"kind": "quote", "quote": q.strip()})
    return tuple(items)


def _validate_status(status: Any) -> str:
    if status is None:
        return "OPEN"
    if not isinstance(status, str) or status not in FINDING_STATUSES:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"invalid finding status {status!r}; allowed statuses are {FINDING_STATUSES}",
        )
    return status


@dataclass(frozen=True)
class Finding:
    """Canonical Stage 4 verification/review finding (S09.4)."""

    finding_id: str
    page: str | None
    severity: str
    check_id: str
    message: str
    evidence: tuple[dict[str, Any], ...] = ()
    status: str = "OPEN"
    clause: str | None = None
    line: int | None = None
    opened_at_revision: str | None = None
    resolved_at_revision: str | None = None

    def __post_init__(self) -> None:
        _validate_status(self.status)
        if self.severity not in FINDING_SEVERITIES:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"invalid finding severity: {self.severity!r}")
        if not self.check_id:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "finding check_id must be non-empty")

    def to_dict(self) -> dict[str, Any]:
        record: dict[str, Any] = {
            "finding_id": self.finding_id,
            "page": self.page,
            "severity": self.severity,
            "check_id": self.check_id,
            "message": self.message,
            "evidence": [dict(item) for item in self.evidence],
            "status": self.status,
        }
        if self.clause is not None:
            record["clause"] = self.clause
        if self.line is not None:
            record["line"] = self.line
        if self.opened_at_revision is not None:
            record["opened_at_revision"] = self.opened_at_revision
        if self.resolved_at_revision is not None:
            record["resolved_at_revision"] = self.resolved_at_revision
        return record


def normalize_finding(
    raw: Mapping[str, Any],
    *,
    page_revision: str | None = None,
    include_legacy_aliases: bool = True,
) -> dict[str, Any]:
    """Normalize a critic or DAG finding mapping into canonical S09.4 shape."""
    if not isinstance(raw, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "finding must be a mapping")
    page = _normalize_page(raw.get("page") if "page" in raw else raw.get("target_page"))
    check_raw = raw.get("check_id") if raw.get("check_id") is not None else raw.get("error_code")
    if not isinstance(check_raw, str) or not check_raw.strip():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "finding requires non-empty check_id or error_code")
    check_id = check_raw.strip()
    severity = raw.get("severity")
    if not isinstance(severity, str) or severity not in FINDING_SEVERITIES:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"invalid finding severity: {severity!r}")
    message = raw.get("message")
    if not isinstance(message, str) or not message.strip():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "finding requires non-empty message")
    clause_raw = raw.get("clause")
    clause = clause_raw.strip() if isinstance(clause_raw, str) and clause_raw.strip() else None
    line_raw = raw.get("line")
    line = int(line_raw) if isinstance(line_raw, int) and not isinstance(line_raw, bool) else None
    status = _validate_status(raw.get("status"))
    evidence = _normalize_evidence(raw)
    opened_rev = raw.get("opened_at_revision")
    if opened_rev is None and page_revision is not None:
        opened_rev = page_revision
    resolved_rev = raw.get("resolved_at_revision")
    fid_raw = raw.get("finding_id")
    finding_id = (
        fid_raw.strip()
        if isinstance(fid_raw, str) and fid_raw.strip()
        else deterministic_finding_id(page=page, clause=clause, check_id=check_id, message=message)
    )
    out = Finding(
        finding_id=finding_id,
        page=page,
        severity=severity,
        check_id=check_id,
        message=message,
        evidence=evidence,
        status=status,
        clause=clause,
        line=line,
        opened_at_revision=str(opened_rev) if isinstance(opened_rev, str) and opened_rev else None,
        resolved_at_revision=str(resolved_rev) if isinstance(resolved_rev, str) and resolved_rev else None,
    ).to_dict()
    if include_legacy_aliases:
        out["target_page"] = page
        out["error_code"] = check_id
        if "evidence_quotes" in raw and isinstance(raw.get("evidence_quotes"), list):
            out["evidence_quotes"] = list(raw["evidence_quotes"])
    for extra in ("section", "target_path", "scope", "resolution_reason"):
        if extra in raw and raw[extra] is not None and extra not in out:
            out[extra] = raw[extra]
    return out


def normalize_critic_finding(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize fresh critic input, keeping finding lifecycle fields runtime-owned."""
    finding = normalize_finding(raw)
    provenance_fields = {"opened_at_revision", "resolved_at_revision", "resolution_reason"}
    if finding["status"] != "OPEN" or provenance_fields.intersection(raw):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "A critic finding must be open; the runtime records its revisions.")
    for alias in ("target_page", "target_path"):
        if raw.get(alias) is not None and _normalize_page(raw[alias]) != finding["page"]:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "The finding page aliases must agree.")
    finding["finding_id"] = deterministic_finding_id(
        page=finding["page"], clause=finding.get("clause"), check_id=finding["check_id"],
        message=finding["message"], source="critic",
    )
    return finding


def validate_finding_entry(item: Any) -> str | None:
    """Return an error reason if a persisted finding entry is corrupt, else None."""
    if not isinstance(item, Mapping):
        return "finding must be an object"
    for key in ("page", "target_page"):
        val = item.get(key)
        if val is not None and not isinstance(val, str):
            return f"invalid finding {key}"
    status = item.get("status")
    if status is not None and (not isinstance(status, str) or status not in FINDING_STATUSES):
        return f"invalid finding status {status!r}"
    severity = item.get("severity")
    if severity is not None and (not isinstance(severity, str) or severity not in FINDING_SEVERITIES):
        return f"invalid finding severity {severity!r}"
    ev = item.get("evidence")
    if ev is not None and (not isinstance(ev, list) or not all(isinstance(x, Mapping) for x in ev)):
        return "invalid finding evidence"
    return None


def _architecture_heads(heads: Mapping[str, Any]) -> dict[str, Any]:
    from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

    out_prefix = default_document_prefix()
    return {path: value for path, value in heads.items() if path.startswith(out_prefix) and path != RUN_REPORT_REL}


def _revision_set_id(heads: Mapping[str, str]) -> str:
    serialized = json.dumps(heads, sort_keys=True, separators=(",", ":"))
    return "heads-" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _violation_to_finding(violation: str, heads: Mapping[str, str] | None = None) -> dict[str, Any]:
    cit_match = _RE_CIT.match(violation.strip())
    if cit_match:
        check_id, raw_page, line_s, detail = cit_match.groups()
        page = raw_page.replace("\\", "/")
        line = int(line_s)
        ev = [{"kind": "citation_check", "check_id": check_id, "page": page, "line": line, "detail": detail}]
        rev = heads.get(page) if heads else None
        return Finding(
            finding_id=deterministic_finding_id(page=page, clause=None, check_id=check_id, message=detail),
            page=page,
            severity="blocker",
            check_id=check_id,
            message=detail,
            evidence=tuple(ev),
            status="OPEN",
            line=line,
            opened_at_revision=rev,
        ).to_dict()
    from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

    dtg_match = _RE_DTG.match(violation.strip())
    check_id = dtg_match.group(1) if dtg_match else "DTG-00"
    detail = dtg_match.group(2) if dtg_match else violation.strip()
    path_match = _RE_MD_PATH.search(detail)
    page = path_match.group(1).replace("\\", "/") if path_match else None
    if page and not page.startswith(default_document_prefix()):
        page = None
    clause_match = _RE_CLAUSE.search(detail)
    clause = clause_match.group(1) if clause_match else None
    ev_entry: dict[str, Any] = {"kind": "dag_check", "check_id": check_id, "violation": violation}
    if page is not None:
        ev_entry["page"] = page
    rev = heads.get(page) if heads is not None and page else None
    if page is None and heads is not None:
        rev = _revision_set_id(_architecture_heads(heads))
    return Finding(
        finding_id=deterministic_finding_id(page=page, clause=clause, check_id=check_id, message=detail),
        page=page,
        clause=clause,
        severity="blocker",
        check_id=check_id,
        message=detail,
        evidence=(ev_entry,),
        status="OPEN",
        opened_at_revision=rev,
    ).to_dict()


def dag_report_to_findings(
    violations: Sequence[str],
    *,
    heads: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Convert DagVerificationReport violation strings into normalized Finding dicts."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for violation in violations:
        item = _violation_to_finding(str(violation), heads=heads)
        fid = item["finding_id"]
        if fid not in seen:
            seen.add(fid)
            out.append(item)
    return out


def _read_revision_heads(workspace_root: Path, pages: Sequence[str] | None = None) -> dict[str, Revision]:
    """Read-only lookup of latest Revision object per page (never mutates .aaf/)."""
    layout = layout_for(workspace_root)
    if not layout.path("revisions_dir").is_dir():
        return {}
    heads = RevisionStore(layout).heads()
    if pages is None:
        return heads
    selected = {str(page).replace("\\", "/") for page in pages}
    return {path: head for path, head in heads.items() if path in selected}


def read_page_heads(workspace_root: Path, pages: Sequence[str] | None = None) -> dict[str, str]:
    """Read-only lookup of latest committed revision_id per page (never mutates .aaf/)."""
    return {path: rev.revision_id for path, rev in _read_revision_heads(workspace_root, pages).items()}


def _is_dag_finding(finding: Mapping[str, Any]) -> bool:
    check_id = str(finding.get("check_id") or finding.get("error_code") or "")
    critic_id = deterministic_finding_id(
        page=finding.get("page"), clause=finding.get("clause"), check_id=check_id,
        message=str(finding.get("message") or ""), source="critic",
    )
    if finding.get("finding_id") == critic_id:
        return False
    if check_id.startswith(("DTG-", "CIT-")):
        return True
    ev = finding.get("evidence")
    return isinstance(ev, Sequence) and any(
        isinstance(e, Mapping) and e.get("kind") in ("dag_check", "citation_check") for e in ev
    )


def dag_checks_pass_map(checks: Mapping[str, Mapping[str, Any]]) -> dict[str, bool]:
    """Map DTG-01..10 and CIT-01..04 codes to pass/fail booleans from DagVerificationReport.checks."""
    out: dict[str, bool] = {}
    for key, val in checks.items():
        code = str(key).split("_", 1)[0]
        passed = bool(val.get("passed")) if isinstance(val, Mapping) else False
        out[code] = passed
    if "DTG-09" in out:
        for cit in ("CIT-01", "CIT-02", "CIT-03", "CIT-04"):
            out[cit] = out["DTG-09"]
    return out


def _disk_matches_revision(workspace_root: Path, page: str, head: Revision) -> bool:
    root = Path(workspace_root).resolve()
    target = root / str(page).replace("\\", "/")
    if not target.resolve().is_relative_to(root) or target.is_symlink() or not target.is_file():
        return False
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    return _disk_matches_head(target, digest, head.content_digest)


def _passing_revision(
    workspace_root: Path,
    finding: Mapping[str, Any],
    heads: Mapping[str, Revision],
    dag_passed_checks: Mapping[str, bool] | None,
) -> str | None:
    """The checked disk content must be a committed revision newer than the opening revision."""
    opened = finding.get("opened_at_revision")
    if not opened or (dag_passed_checks is not None and not dag_passed_checks.get(str(finding.get("check_id") or ""), False)):
        return None
    page = finding.get("page")
    if isinstance(page, str) and page:
        head = heads.get(page)
        if head is not None and head.revision_id != opened and _disk_matches_revision(workspace_root, page, head):
            return head.revision_id
    elif dag_passed_checks is not None:
        page_heads = _architecture_heads(heads)
        revision_set = _revision_set_id({path: head.revision_id for path, head in page_heads.items()})
        if revision_set != opened and all(_disk_matches_revision(workspace_root, path, head) for path, head in page_heads.items()):
            return revision_set
    return None


def resolve_findings_on_pass(
    workspace_root: Path,
    existing: Sequence[Mapping[str, Any]],
    *,
    current_findings: Sequence[Mapping[str, Any]] = (),
    is_dag: bool = False,
    dag_passed_checks: Mapping[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """Transition eligible OPEN findings to RESOLVED when S09.4 revision + re-review gates pass."""
    reported_ids = {str(f.get("finding_id") or "") for f in current_findings if isinstance(f, Mapping)}
    heads: dict[str, Revision] | None = None
    updated: list[dict[str, Any]] = []
    for raw in existing:
        item = dict(raw)
        if item.get("status") == "RESOLVED" or str(item.get("finding_id") or "") in reported_ids:
            updated.append(item)
            continue
        item_is_dag = _is_dag_finding(item)
        if is_dag != item_is_dag:
            updated.append(item)
            continue
        if heads is None:
            heads = _read_revision_heads(workspace_root)
        rev_id = _passing_revision(workspace_root, item, heads, dag_passed_checks)
        if rev_id is not None:
            item.update(status="RESOLVED", resolved_at_revision=rev_id)
        updated.append(item)
    return updated


def merge_findings_registry(
    existing: Sequence[Mapping[str, Any]],
    incoming: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Merge incoming findings by finding_id, preserving chronological order."""
    by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for raw in existing:
        if isinstance(raw, Mapping) and isinstance(raw.get("finding_id"), str):
            fid = raw["finding_id"]
            if fid not in by_id:
                order.append(fid)
            by_id[fid] = dict(raw)
    for raw in incoming:
        if not isinstance(raw, Mapping):
            continue
        fid = str(raw.get("finding_id") or "")
        if not fid:
            continue
        prev = by_id.get(fid, {})
        merged = {**prev, **dict(raw)}
        if merged.get("status", "OPEN") == "OPEN":
            merged.pop("resolved_at_revision", None)
            if prev.get("status") == "OPEN" and prev.get("opened_at_revision"):
                merged["opened_at_revision"] = prev["opened_at_revision"]
        if fid not in by_id:
            order.append(fid)
        by_id[fid] = merged
    return [by_id[fid] for fid in order]


def update_findings_registry(
    workspace_root: Path,
    existing: Sequence[Mapping[str, Any]],
    incoming: Sequence[Mapping[str, Any]],
    *,
    critic_passed: bool = False,
    dag_checks: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    normalized = [normalize_finding(finding, include_legacy_aliases=False) for finding in incoming]
    merged = merge_findings_registry(existing, normalized)
    if dag_checks is not None:
        return resolve_findings_on_pass(
            workspace_root, merged, current_findings=normalized, is_dag=True, dag_passed_checks=dag_checks_pass_map(dag_checks)
        )
    if critic_passed:
        return resolve_findings_on_pass(workspace_root, merged, current_findings=normalized)
    return merged


def load_lineage_findings(workspace_root: Path) -> list[dict[str, Any]]:
    """Read top-level normalized findings from reviews/critic-lineage.json without writing."""
    path = layout_for(workspace_root).path("critic_lineage")
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("findings") if isinstance(raw, Mapping) else None
    out: list[dict[str, Any]] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, Mapping):
                _validate_status(item.get("status"))
                out.append(dict(item))
    return out


def open_findings(workspace_root: Path) -> list[dict[str, Any]]:
    """Return all OPEN (unresolved) findings sorted by finding_id."""
    items = [f for f in load_lineage_findings(workspace_root) if f.get("status", "OPEN") != "RESOLVED"]
    return sorted(items, key=lambda f: str(f.get("finding_id") or ""))


def open_blocker_findings(workspace_root: Path) -> list[dict[str, Any]]:
    """Return OPEN findings with severity == 'blocker'."""
    return [f for f in open_findings(workspace_root) if f.get("severity") == "blocker"]


def unresolved_receipt_items(workspace_root: Path) -> list[dict[str, Any]]:
    """Return OPEN non-blocker findings for CompletionReceipt.unresolved_items (S09.4)."""
    return [f for f in open_findings(workspace_root) if f.get("severity") != "blocker"]
