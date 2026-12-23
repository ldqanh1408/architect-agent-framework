"""Stage 4 DP-CITE citation index loading and per-page claim extraction helpers."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.repair_impact import iter_architecture_pages
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.models.evidence import EvidenceRef
from architect_framework.domain.utils.source_encoding import read_source_file

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_DERIVED_RE = re.compile(r"\[\s*Derived:\s*([^\]]+)\]", re.IGNORECASE)
_CLAUSE_ID_RE = re.compile(r"(?<![A-Za-z0-9_-])FR-\d{4}(?![A-Za-z0-9_-])")
_SOURCE_ANCHOR_RE = re.compile(
    r"(?<![A-Za-z0-9_./:-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.[A-Za-z0-9]+#L(\d+)(?:-L?(\d+))?)(?![A-Za-z0-9_])"
)


def _split_frontmatter_offset(text: str) -> tuple[str, int]:
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    if norm.startswith("---\n") and (end := norm.find("\n---", 4)) >= 0:
        nl = norm.find("\n", end + 4)
        return (norm[nl + 1 :], norm[: nl + 1].count("\n")) if nl >= 0 else ("", norm.count("\n") + 1)
    return norm, 0


def _fenced_flags(lines: Sequence[str]) -> list[bool]:
    flags = [False] * len(lines)
    fence_char: str | None = None
    fence_len = 0
    for idx, line in enumerate(lines):
        if fence_char is None:
            if (match := _FENCE_RE.match(line)) is not None:
                fence_char, fence_len = match.group(1)[0], len(match.group(1))
                flags[idx] = True
        else:
            flags[idx] = True
            if re.match(rf"^\s*{re.escape(fence_char)}{{{fence_len},}}\s*$", line):
                fence_char, fence_len = None, 0
    return flags


def _load_json_object(path: Path, label: str) -> dict[str, Any] | None:
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)() or (path.exists() and not path.is_file()):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} is unsafe or not a regular file: {path.name}")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read {label}: {type(exc).__name__}") from exc
    if not isinstance(data, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{label} must be a JSON object")
    return dict(data)


def _load_source_units_map(units_path: Path) -> dict[str, dict[str, Any]]:
    if units_path.is_symlink() or getattr(units_path, "is_junction", lambda: False)() or (units_path.exists() and not units_path.is_file()):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Source units file is unsafe or not a regular file")
    if not units_path.exists():
        return {}
    try:
        raw = json.loads(units_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cannot read source units: {type(exc).__name__}") from exc
    items = raw.get("units") if isinstance(raw, Mapping) else raw
    if not isinstance(items, list):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Source units must be a JSON array or object with units")
    return {
        str(u["unit_id"]): dict(u)
        for u in items
        if isinstance(u, Mapping) and isinstance(u.get("unit_id"), str) and u["unit_id"]
    }


def load_citation_index(workspace_root: Path) -> tuple[dict[str, dict[str, Any]], re.Pattern[str] | None]:
    """Load cited clause summaries and snippet quotes from `.aaf/` state."""
    layout = layout_for(workspace_root)
    ledger = _load_json_object(layout.path("canonical_ledger"), "canonical ledger") or {}
    units_by_id = _load_source_units_map(layout.path("source_units"))
    entries: dict[str, dict[str, Any]] = {}

    for list_key in ("clauses", "normative_clauses"):
        raw_list = ledger.get(list_key)
        if raw_list is not None and not isinstance(raw_list, list):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Canonical ledger {list_key!r} must be a list")
        for item in raw_list or ():
            if not isinstance(item, Mapping):
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Canonical ledger {list_key!r} contains non-object")
            cid = str(item.get("clause_id") or "").strip()
            if not cid:
                continue
            summary = str(item.get("summary") or "").strip()
            anchors = [a for a in (item.get("anchors") or ()) if isinstance(a, Mapping)]
            doc_path = str(anchors[0].get("file") or "source.md") if anchors else "source.md"
            line_start = int(anchors[0].get("line_start") or 1) if anchors else 1
            line_end = int(anchors[0].get("line_end") or line_start) if anchors else line_start
            if not summary:
                for uid in item.get("source_unit_ids") or ():
                    unit = units_by_id.get(str(uid))
                    if unit and str(unit.get("content") or "").strip():
                        summary = str(unit["content"]).strip()
                        doc_path = str(unit.get("source_path") or doc_path)
                        break
            if summary:
                entries[cid] = {"quote": summary, "doc_path": doc_path, "line_start": line_start, "line_end": line_end}

    raw_snippets = ledger.get("source_snippets")
    if raw_snippets is not None and not isinstance(raw_snippets, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Canonical ledger source_snippets must be a JSON object")
    for sid, quote in (raw_snippets or {}).items():
        if isinstance(sid, str) and sid.strip() and isinstance(quote, str) and quote.strip():
            entries.setdefault(sid.strip(), {"quote": quote.strip(), "doc_path": "source.md", "line_start": 1, "line_end": 1})

    ids = sorted((k for k in entries if "#" not in k), key=len, reverse=True)
    id_re = re.compile(r"(?<![A-Za-z0-9_-])(?:" + "|".join(re.escape(i) for i in ids) + r")(?![A-Za-z0-9_-])") if ids else None
    return entries, id_re


def _resolve_source_span(workspace_root: Path, rel_file: str, start: int, end: int) -> tuple[str, int, int]:
    resolved = PathGuard.assert_within_root(workspace_root / rel_file, workspace_root, allow_symlinks=False)
    if not resolved.is_file() or resolved.is_symlink():
        return "", 0, 0
    try:
        decoded = read_source_file(resolved)
    except OSError as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Cited source {rel_file} is unreadable: {exc}") from exc
    if not decoded.ok or decoded.text is None:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"Cited source {rel_file} is unreadable: {decoded.reason or 'decode_error'}",
        )
    text = decoded.text
    lines = text.splitlines()
    if start < 1 or end < start or end > len(lines):
        return "", 0, 0
    quote = "\n".join(lines[start - 1 : end]).strip()
    start_char = sum(len(ln) + 1 for ln in lines[: start - 1])
    end_char = start_char + len(quote)
    return quote, start_char, end_char


def extract_page_claims(
    workspace_root: Path,
    rel_page: str,
    content: str,
    index: Mapping[str, Mapping[str, Any]],
    id_re: re.Pattern[str] | None,
) -> list[dict[str, Any]]:
    """Extract cited claim spans outside frontmatter and fenced blocks for one page."""
    body, line_offset = _split_frontmatter_offset(content)
    lines = body.splitlines()
    fenced = _fenced_flags(lines)
    claims: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()

    for idx, line in enumerate(lines):
        if fenced[idx] or not line.strip():
            continue
        file_line = line_offset + idx + 1
        cleaned = _URL_RE.sub(" ", line)
        anchors_on_line: list[str] = []
        for m in _DERIVED_RE.finditer(cleaned):
            tok = m.group(1).strip().strip("`")
            if tok:
                anchors_on_line.append(tok)
        for m in _SOURCE_ANCHOR_RE.finditer(cleaned):
            anchors_on_line.append(m.group(1))
        for m in _CLAUSE_ID_RE.finditer(cleaned):
            anchors_on_line.append(m.group(0))
        if id_re is not None:
            for m in id_re.finditer(cleaned):
                anchors_on_line.append(m.group(0))

        for anchor in dict.fromkeys(anchors_on_line):
            if (file_line, anchor) in seen:
                continue
            quote = ""
            doc_path = "source.md"
            start_char = 0
            end_char = 0
            if (src_m := _SOURCE_ANCHOR_RE.fullmatch(anchor)) is not None:
                doc_path = anchor.split("#L", 1)[0]
                l_start = int(src_m.group(2))
                l_end = int(src_m.group(3)) if src_m.group(3) is not None else l_start
                quote, start_char, end_char = _resolve_source_span(workspace_root, doc_path, l_start, l_end)
            if not quote and anchor in index:
                entry = index[anchor]
                doc_path = str(entry["doc_path"])
                quote = str(entry["quote"])
                if doc_path != "source.md":
                    span_q, s_c, e_c = _resolve_source_span(
                        workspace_root, doc_path, int(entry["line_start"]), int(entry["line_end"])
                    )
                    if span_q:
                        quote, start_char, end_char = span_q, s_c, e_c
            if not quote:
                continue
            seen.add((file_line, anchor))
            ev = EvidenceRef(doc_path=doc_path, start_char=start_char, end_char=end_char or len(quote), quote=quote)
            claims.append(
                {
                    "page": rel_page,
                    "line": file_line,
                    "anchor": anchor,
                    "claim": line.strip(),
                    "quote": quote,
                    "evidence_ref": ev,
                }
            )
    return claims


def validate_pages(workspace_root: Path, pages: Sequence[Path | str] | None) -> list[tuple[str, str]]:
    """Validate and read verification pages within `workspace_root` (no symlinks)."""
    raw_pages: Sequence[Path | str] = iter_architecture_pages(workspace_root) if pages is None else pages
    loaded: list[tuple[str, str]] = []
    for raw_p in raw_pages:
        resolved = PathGuard.assert_within_root(raw_p, workspace_root, allow_symlinks=False)
        rel = resolved.relative_to(workspace_root).as_posix()
        if not resolved.is_file() or resolved.is_symlink():
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Verification page is missing or not a regular file: {rel}")
        try:
            content = resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Verification page {rel} could not be read as UTF-8: {exc}") from exc
        loaded.append((rel, content))
    return loaded


__all__ = ["extract_page_claims", "load_citation_index", "validate_pages"]
