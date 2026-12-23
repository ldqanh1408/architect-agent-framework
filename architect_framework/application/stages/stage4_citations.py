"""Stage 4 citation checks CIT-01..04 (SPEC_14 S14.3, task P08-13).

Blocking deterministic checks joined to DTG-09 with page and 1-based file line:
- CIT-01: internal framework/skill-pack paths leaked into architecture pages.
- CIT-02: tokens in table cells or ``## Traceability`` sections shaped like ids produced by
  this run (``FR-NNNN``, ``<file>#L<n>``, or prefixes observed in the run's ledger) must
  resolve to the ledger, a registered artifact, or a planned page (no column-name list).
- CIT-03: a number followed by a unit inside a table cell requires ``[Derived: <anchor>]``
  (citing a real ledger anchor) or ``[Target Budget: <param>]`` in the same row.
- CIT-04: any id matching a prefix observed in the run's ledger that does not resolve to the
  ledger, a registered artifact, or a planned page is an invented id.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

_LOG = logging.getLogger(__name__)

# V4 RLG-04 unit symbols (SPEC_14 S14.3; unit symbols, not meaning words).
METRIC_UNITS: tuple[str, ...] = (
    "ms", "s", "sec", "secs", "seconds", "min", "mins", "minutes", "h", "hours",
    "KiB", "MiB", "GiB", "KB", "MB", "GB", "TB",
    "req/s", "rps", "qps", "tps", "%", "attempts", "retries",
)

# V4 RLG-01 framework/skill-pack internal names (control directory prefix comes from layout_for).
FORBIDDEN_INTERNAL_REFS: tuple[str, ...] = (
    ".tmp/", "skill-contract.yml", "workspace-template.yml", "output-contract.md",
    "domain-rules.md", "SKILL.md", "AUTHORING_CONTRACT.md", "generation-heuristics.md",
    "anti-patterns.md", "aff-package-manifest.yml", "page-classes.yml",
    "system-architect-blueprints.yml", "base-skill-contract.yml", "_shared/",
    "package.yml", "document-tree.yml",
)

BLOCKING_CODES: frozenset[str] = frozenset({"CIT-01", "CIT-02", "CIT-03", "CIT-04"})

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_H2_RE = re.compile(r"^##\s+(.*)$")
_TRACEABILITY_H2_RE = re.compile(r"^##\s+(?:\d+\.\s+)?Traceability\b", re.IGNORECASE)
_TABLE_SEP_RE = re.compile(
    r"^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$|^\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$"
)
_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_CLAUSE_ID_RE = re.compile(r"(?<![A-Za-z0-9_-])FR-\d{4}(?![A-Za-z0-9_-])")
_SOURCE_ANCHOR_RE = re.compile(
    r"(?<![A-Za-z0-9_./:-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.[A-Za-z0-9]+#L(\d+)(?:-L?(\d+))?)(?![A-Za-z0-9_])"
)
_LEDGER_ID_PREFIX_RE = re.compile(
    r"^([A-Z][A-Z0-9]{1,11})-(?:[A-Za-z0-9_]+-)*\d+[A-Za-z0-9_]*(?:[.-][A-Za-z0-9_]+)*$"
)
_METRIC_RE = re.compile(
    r"(?<![A-Za-z0-9_.])\d+(?:[.,]\d+)*\s*(?:"
    + "|".join(re.escape(u) for u in sorted(METRIC_UNITS, key=len, reverse=True))
    + r")(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_DERIVED_RE = re.compile(r"\[\s*Derived:\s*([^\]]*)\]", re.IGNORECASE)
_BUDGET_RE = re.compile(r"\[\s*Target Budget:\s*([^\]]*)\]", re.IGNORECASE)


@dataclass(frozen=True)
class CitationFinding:
    """One blocking citation finding with exact page and 1-based file line (SPEC_14 S14.3)."""

    code: str
    page: str
    line: int
    message: str
    severity: str = "critical"


@dataclass(frozen=True)
class LedgerCitations:
    """Grounded citation index derived from the run's canonical architecture ledger."""

    anchors: frozenset[str] = field(default_factory=frozenset)
    prefixes: frozenset[str] = field(default_factory=frozenset)
    file_line_ranges: Mapping[str, tuple[tuple[int, int], ...]] = field(default_factory=dict)

    def has_source_anchor(self, rel_file: str, line_start: int, line_end: int | None = None) -> bool:
        """True when ``rel_file`` and its line range fall inside an anchored ledger span."""
        norm = rel_file.replace("\\", "/")
        end = line_start if line_end is None else line_end
        if line_start < 1 or end < line_start:
            return False
        return any(s <= line_start and end <= e for s, e in self.file_line_ranges.get(norm, ()))

    def has_anchor(self, token: str) -> bool:
        """True when ``token`` resolves to a real ledger anchor id or anchored source line span."""
        tok = token.strip()
        if not tok:
            return False
        if tok in self.anchors:
            return True
        m = _SOURCE_ANCHOR_RE.fullmatch(tok)
        if m is not None:
            file_part = tok.split("#L", 1)[0]
            start = int(m.group(2))
            end = int(m.group(3)) if m.group(3) is not None else start
            return self.has_source_anchor(file_part, start, end)
        return False


def _is_unsafe_regular_file(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)() or (path.exists() and not path.is_file())


def _record_anchor_obj(obj: Any, anchors: set[str], ranges: dict[str, list[tuple[int, int]]]) -> None:
    if isinstance(obj, str) and obj.strip():
        anchors.add(obj.strip())
        return
    if not isinstance(obj, Mapping):
        return
    file_val, start, end = obj.get("file"), obj.get("line_start"), obj.get("line_end")
    if isinstance(file_val, str) and file_val.strip() and isinstance(start, int) and not isinstance(start, bool) and start >= 1:
        norm = file_val.strip().replace("\\", "/")
        line_end = end if isinstance(end, int) and not isinstance(end, bool) and end >= start else start
        ranges.setdefault(norm, []).append((start, line_end))
        anchors.add(f"{norm}#L{start}")
        if line_end > start:
            anchors.add(f"{norm}#L{start}-L{line_end}")


def _extract_prefixes(anchors: Collection[str]) -> frozenset[str]:
    return frozenset(m.group(1) for a in anchors if (m := _LEDGER_ID_PREFIX_RE.match(a)) is not None)


def _assert_optional_type(
    mapping: Mapping[str, Any], key: str, expected: type | tuple[type, ...], *, field_label: str | None = None
) -> Any:
    val = mapping.get(key)
    if val is not None and not isinstance(val, expected):
        label = field_label or str(key)
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Canonical ledger field {label!r} has invalid type {type(val).__name__}")
    return val


def load_ledger_citations(ledger_path: Path) -> LedgerCitations:
    """Load grounded anchors, source spans, and observed id prefixes from the canonical ledger (fail closed)."""
    if _is_unsafe_regular_file(ledger_path):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger is unsafe or not a regular file")
    if not ledger_path.exists():
        return LedgerCitations()
    try:
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read canonical ledger: {type(exc).__name__}") from exc
    if not isinstance(ledger, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger must be a JSON object")

    anchors: set[str] = set()
    ranges: dict[str, list[tuple[int, int]]] = {}

    for list_key in ("clauses", "normative_clauses"):
        for item in _assert_optional_type(ledger, list_key, list) or []:
            if not isinstance(item, Mapping):
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Canonical ledger {list_key!r} contains non-object")
            cid = item.get("clause_id")
            if isinstance(cid, str) and cid.strip():
                anchors.add(cid.strip())
            for anc in _assert_optional_type(item, "anchors", list, field_label=f"{list_key}[].anchors") or ():
                _record_anchor_obj(anc, anchors, ranges)

    for excl in _assert_optional_type(ledger, "exclusions", list) or []:
        if isinstance(excl, Mapping):
            if isinstance(excl.get("anchor_ref"), str) and excl["anchor_ref"].strip():
                anchors.add(excl["anchor_ref"].strip())
            for anc in _assert_optional_type(excl, "anchors", list, field_label="exclusions[].anchors") or ():
                _record_anchor_obj(anc, anchors, ranges)

    for mod_key, prof in (_assert_optional_type(ledger, "modules", Mapping) or {}).items():
        if not isinstance(prof, Mapping):
            continue
        source_ids = _assert_optional_type(prof, "source_ids", list, field_label=f"modules.{mod_key}.source_ids") or ()
        anchors.update(s.strip() for s in source_ids if isinstance(s, str) and s.strip())
        for anc in _assert_optional_type(prof, "anchors", list, field_label=f"modules.{mod_key}.anchors") or ():
            _record_anchor_obj(anc, anchors, ranges)
        for map_key in ("endpoint_anchors", "state_anchors"):
            amap = _assert_optional_type(prof, map_key, Mapping, field_label=f"modules.{mod_key}.{map_key}")
            for ak in amap or ():
                for anc in _assert_optional_type(amap, ak, list, field_label=f"modules.{mod_key}.{map_key}.{ak}") or ():
                    _record_anchor_obj(anc, anchors, ranges)

    for tbl in _assert_optional_type(ledger, "tables", list) or []:
        if isinstance(tbl, Mapping):
            for anc in _assert_optional_type(tbl, "anchors", list, field_label="tables[].anchors") or ():
                _record_anchor_obj(anc, anchors, ranges)

    anchors.update(a.strip() for a in (_assert_optional_type(ledger, "valid_source_anchors", list) or []) if isinstance(a, str) and a.strip())
    for anc in _assert_optional_type(ledger, "anchors", list) or []:
        _record_anchor_obj(anc, anchors, ranges)
    anchors.update(k.strip() for k in (_assert_optional_type(ledger, "source_snippets", Mapping) or {}) if isinstance(k, str) and k.strip())

    for key in ("adrs", "e2e_flows", "requirements"):
        val = _assert_optional_type(ledger, key, (Mapping, list))
        if isinstance(val, Mapping):
            anchors.update(str(k).strip() for k in val if str(k).strip())
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    anchors.add(item.strip())
                elif isinstance(item, Mapping):
                    anchors.update(item[k].strip() for k in ("id", "clause_id") if isinstance(item.get(k), str) and item[k].strip())

    frozen_anchors = frozenset(anchors)
    return LedgerCitations(
        anchors=frozen_anchors,
        prefixes=_extract_prefixes(frozen_anchors),
        file_line_ranges={k: tuple(dict.fromkeys(v)) for k, v in ranges.items()},
    )


def load_registered_artifacts(
    workspace_root: Path, planned_pages: Mapping[str, Any] | None = None
) -> tuple[frozenset[str], frozenset[str]]:
    """Return ``(registered_artifacts, planned_page_paths)`` for CIT-02/CIT-04 resolution."""
    registered: set[str] = set()
    planned: set[str] = set()
    for rel, node in (planned_pages or {}).items():
        norm_rel = str(rel).replace("\\", "/").strip()
        if norm_rel:
            planned.add(norm_rel)
        if isinstance(node, Mapping):
            for key in ("artifact_id", "id", "path"):
                val = node.get(key)
                if isinstance(val, str) and val.strip():
                    registered.add(val.strip().replace("\\", "/") if key == "path" else val.strip())

    ws_cfg = workspace_root / "sdd-workspace.yml"
    if _is_unsafe_regular_file(ws_cfg):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Workspace artifact registry is unsafe or not a regular file")
    if ws_cfg.exists():
        try:
            data = app_ports.get_yaml_parser().safe_load(ws_cfg.read_text(encoding="utf-8"))
        except (OSError, ValueError, app_ports.YamlParseError) as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read workspace artifact registry: {type(exc).__name__}") from exc
        if data is not None and not isinstance(data, Mapping):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Workspace artifact registry must be a YAML mapping")
        artifacts = (data or {}).get("artifacts") if isinstance(data, Mapping) else None
        if isinstance(artifacts, Mapping):
            for aid, meta in artifacts.items():
                if str(aid).strip():
                    registered.add(str(aid).strip())
                if isinstance(meta, Mapping) and isinstance(meta.get("path"), str) and meta["path"].strip():
                    registered.add(meta["path"].strip().replace("\\", "/"))
    return frozenset(registered), frozenset(planned)


def _split_body_with_offset(text: str) -> tuple[str, int]:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.startswith("---\n") and (end := norm.find("\n---", 4)) >= 0:
        try:
            fm = app_ports.get_yaml_parser().safe_load(norm[4:end])
        except app_ports.YamlParseError as exc:
            _LOG.warning("Ignoring unparseable YAML frontmatter in CIT check: %s", exc)
            return norm, 0
        if isinstance(fm, dict):
            nl = norm.find("\n", end + 4)
            return (norm[nl + 1 :], norm[: nl + 1].count("\n")) if nl >= 0 else ("", norm.count("\n") + 1)
    return norm, 0


def _compile_forbidden_re(control_prefix: str) -> re.Pattern[str]:
    refs = [r for r in (control_prefix, *FORBIDDEN_INTERNAL_REFS) if r]
    return re.compile("|".join(rf"(?<![A-Za-z0-9_-]){re.escape(r)}" for r in sorted(refs, key=len, reverse=True)), re.IGNORECASE)


def _compile_prefix_id_re(prefixes: Collection[str]) -> re.Pattern[str] | None:
    ordered = sorted({p for p in prefixes if p}, key=len, reverse=True)
    if not ordered:
        return None
    return re.compile(
        r"(?<![A-Za-z0-9_-])(?:"
        + "|".join(re.escape(p) for p in ordered)
        + r")-(?:[A-Za-z0-9_]+-)*\d+[A-Za-z0-9_]*(?:[.-][A-Za-z0-9_]+)*(?![A-Za-z0-9_-])"
    )


def _finding(code: str, page: str, line: int, message: str) -> CitationFinding:
    return CitationFinding(code=code, page=page, line=line, message=message, severity="critical" if code in BLOCKING_CODES else "info")


def _check_cit02_text(
    page_path: str, line_no: int, text: str, *, ledger: LedgerCitations, prefix_re: re.Pattern[str] | None,
    registered: frozenset[str], planned: frozenset[str], findings: list[CitationFinding], seen: set[tuple[int, str]],
) -> None:
    cleaned = _URL_RE.sub(" ", text)
    for m in _SOURCE_ANCHOR_RE.finditer(cleaned):
        tok = m.group(1)
        if (line_no, tok) in seen:
            continue
        file_part = tok.split("#L", 1)[0]
        start, end = int(m.group(2)), (int(m.group(3)) if m.group(3) is not None else int(m.group(2)))
        if not (tok in ledger.anchors or ledger.has_source_anchor(file_part, start, end) or tok in registered or tok in planned):
            seen.add((line_no, tok))
            findings.append(_finding("CIT-02", page_path, line_no, f"Source anchor {tok!r} does not resolve to the canonical ledger, a registered artifact, or a planned page."))

    for regex in (_CLAUSE_ID_RE, prefix_re):
        if regex is None:
            continue
        for m in regex.finditer(cleaned):
            tok = m.group(0)
            if (line_no, tok) in seen:
                continue
            if not (tok in ledger.anchors or tok in registered or tok in planned):
                seen.add((line_no, tok))
                findings.append(_finding("CIT-02", page_path, line_no, f"Citation id {tok!r} does not resolve to the canonical ledger, a registered artifact, or a planned page."))


def _check_cit03_row(
    page_path: str, line_no: int, row_text: str, cells: list[str], *, ledger: LedgerCitations, findings: list[CitationFinding]
) -> None:
    derived_matches = list(_DERIVED_RE.finditer(row_text))
    budget_matches = list(_BUDGET_RE.finditer(row_text))
    has_valid_budget = any(m.group(1).strip() for m in budget_matches)
    metric_match = next((m for cell in cells if (m := _METRIC_RE.search(cell)) is not None), None)
    if metric_match is not None and not (derived_matches or has_valid_budget):
        findings.append(_finding("CIT-03", page_path, line_no, f"Table metric {metric_match.group(0)!r} has no [Derived: <ledger anchor>] or [Target Budget: <param>] provenance label."))
    for m in derived_matches:
        anchor = m.group(1).strip().strip("`")
        if not anchor or not ledger.has_anchor(anchor):
            findings.append(_finding("CIT-03", page_path, line_no, f"[Derived: {anchor}] does not cite a real canonical ledger anchor."))


def _classify_fenced_lines(lines: list[str]) -> list[bool]:
    fenced = [False] * len(lines)
    fence_char: str | None = None
    fence_len = 0
    for i, ln in enumerate(lines):
        if fence_char is None:
            if (fm := _FENCE_RE.match(ln)) is not None:
                fence_char, fence_len = fm.group(1)[0], len(fm.group(1))
                fenced[i] = True
        else:
            fenced[i] = True
            if re.match(rf"^\s*{re.escape(fence_char)}{{{fence_len},}}\s*$", ln):
                fence_char, fence_len = None, 0
    return fenced


def check_page_citations(
    page_path: str, content: str, *, ledger: LedgerCitations, control_prefix: str = "",
    registered_artifacts: Collection[str] = (), planned_pages: Collection[str] = (),
) -> list[CitationFinding]:
    """Run deterministic CIT-01..04 citation checks on one architecture page (SPEC_14 S14.3)."""
    norm = content.replace("\r\n", "\n").replace("\r", "\n")
    body, line_offset = _split_body_with_offset(norm)
    lines = body.splitlines()
    findings: list[CitationFinding] = []
    registered, planned = frozenset(registered_artifacts), frozenset(planned_pages)
    forbidden_re = _compile_forbidden_re(control_prefix)
    prefix_re = _compile_prefix_id_re(ledger.prefixes)

    for idx, ln in enumerate(norm.splitlines(), 1):
        for m in forbidden_re.finditer(ln):
            findings.append(_finding("CIT-01", page_path, idx, f"Internal framework reference {m.group(0)!r} leaked; cite architecture anchors instead."))

    fenced = _classify_fenced_lines(lines)
    in_table = in_traceability = False
    seen_cit02: set[tuple[int, str]] = set()
    seen_cit04: set[tuple[int, str]] = set()

    for i, ln in enumerate(lines):
        if fenced[i]:
            in_table = False
            continue
        file_line, stripped = line_offset + i + 1, ln.strip()

        if prefix_re is not None:
            for m in prefix_re.finditer(ln):
                tok = m.group(0)
                if (file_line, tok) not in seen_cit04 and not (tok in ledger.anchors or tok in registered or tok in planned):
                    seen_cit04.add((file_line, tok))
                    findings.append(_finding("CIT-04", page_path, file_line, f"Invented id {tok!r} is not in the canonical ledger; cite a ledger id or remove it."))

        if _TRACEABILITY_H2_RE.match(stripped):
            in_table, in_traceability = False, True
            continue
        if _H2_RE.match(stripped):
            in_table = in_traceability = False
            continue
        if _TABLE_SEP_RE.match(stripped):
            in_table = True
            continue
        if "|" in stripped and i + 1 < len(lines) and not fenced[i + 1] and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            in_table = True
            continue

        if stripped.startswith("|") or (in_table and "|" in stripped):
            in_table = True
            cells = [c.strip() for c in _CELL_SPLIT_RE.split(stripped.strip("|"))]
            for cell in cells:
                _check_cit02_text(page_path, file_line, cell, ledger=ledger, prefix_re=prefix_re, registered=registered, planned=planned, findings=findings, seen=seen_cit02)
            _check_cit03_row(page_path, file_line, stripped, cells, ledger=ledger, findings=findings)
            continue

        in_table = False
        if in_traceability and stripped:
            _check_cit02_text(page_path, file_line, stripped, ledger=ledger, prefix_re=prefix_re, registered=registered, planned=planned, findings=findings, seen=seen_cit02)

    findings.sort(key=lambda f: (f.page, f.line, f.code, f.message))
    return findings


def check_workspace_citations(
    workspace_root: Path, pages_by_path: Mapping[str, str], *, planned_pages: Mapping[str, Any] | None = None
) -> list[CitationFinding]:
    """Run CIT-01..04 across all workspace architecture pages using the layout's canonical ledger."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    ledger = load_ledger_citations(layout.path("canonical_ledger"))
    registered, planned = load_registered_artifacts(root, planned_pages)
    control_prefix = f"{layout.root_name}/"
    return [
        f
        for rel in sorted(pages_by_path)
        for f in check_page_citations(
            rel, pages_by_path[rel], ledger=ledger, control_prefix=control_prefix,
            registered_artifacts=registered, planned_pages=planned,
        )
    ]


__all__ = [
    "BLOCKING_CODES", "CitationFinding", "FORBIDDEN_INTERNAL_REFS", "LedgerCitations",
    "METRIC_UNITS", "check_page_citations", "check_workspace_citations",
    "load_ledger_citations", "load_registered_artifacts",
]
