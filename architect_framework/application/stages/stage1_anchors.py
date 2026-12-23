"""Anchors for the Stage 1 canonical ledger (task M2-07).

An anchor is ``{file, line_start, line_end, sha256}``: the digest covers exactly the source lines it names, so a
reader can re-read the file and check it. A ledger entry that cannot be anchored is reported, never emitted.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.application.stages.prompt_isolation import strip_html_comments
from architect_framework.domain.utils.source_encoding import read_source_file, split_normalized_lines

_NORMATIVE = re.compile(r"\b(?:SHALL|MUST|SHOULD|MAY|WILL)\b", re.IGNORECASE)
_CLAUSE_TIERS = ("tier1_authority", "tier2_implementation")
_CLAUSE_LIMIT = 50
_CLAUSE_TABLE_CLASSES = ("use_case", "requirement")


def make_anchor(file: str, start: int, end: int, sha256: str) -> dict[str, Any]:
    return {"file": file, "line_start": start, "line_end": end, "sha256": sha256}


def source_lines(workspace_root: Path, rel_path: str) -> list[str]:
    try:
        decoded = read_source_file(workspace_root / rel_path)
    except OSError:
        return []
    return split_normalized_lines(decoded.text) if decoded.ok and decoded.text is not None else []


def fact_anchors(units: list[Any]) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Anchors of every parsed table, endpoint and state, by kind and name, as the parsers anchored them."""
    out: dict[str, dict[str, list[dict[str, Any]]]] = {"table": {}, "endpoint": {}, "state": {}}
    for u in units:
        for item in u.structure:
            if item.get("undecided_reason"):
                continue
            anchor = make_anchor(item["file"], item["line_start"], item["line_end"], item["sha256"])
            if item["kind"] == "table":
                out["table"].setdefault(str(item["name"]).lower(), []).append(anchor)
            elif item["kind"] == "endpoint":
                out["endpoint"].setdefault(str(item["name"]), []).append(anchor)
            elif item["kind"] == "state_set":
                for member in item["members"]:
                    out["state"].setdefault(str(member).lower(), []).append(anchor)
    return out


def module_anchors(workspace_root: Path, units: list[Any]) -> list[dict[str, Any]]:
    """What a module stands on: its parsed structure items, else the exact lines of its units; never a guess."""
    anchors = [make_anchor(i["file"], i["line_start"], i["line_end"], i["sha256"]) for u in units for i in u.structure]
    if not anchors:
        for u in units:
            exact = "\n".join(source_lines(workspace_root, u.source_path)[u.line_start - 1 : u.line_end])
            if exact:
                anchors.append(make_anchor(u.source_path, u.line_start, u.line_end, _digest(exact)))
    return [dict(t) for t in dict.fromkeys(tuple(a.items()) for a in anchors)]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _line_anchor(lines: list[str], unit: Any, text_line: str) -> dict[str, Any] | None:
    """The anchor of the one source line a clause was read from, or None when no line of the unit carries it."""
    for number in range(unit.line_start, min(unit.line_end, len(lines)) + 1):
        cleaned_line, _ = strip_html_comments(lines[number - 1])
        if cleaned_line.strip().lstrip("# -*").strip() == text_line:
            return make_anchor(unit.source_path, number, number, _digest(lines[number - 1]))
    return None


def row_candidate_line(item: Mapping[str, Any]) -> str:
    """Return one candidate line for a parsed ``table_row`` item with cells joined by ``' | '`` (SPEC_03 S03.1 step 2a)."""
    columns = item.get("columns") or ()
    members = item.get("members") or ()
    cells = item.get("cells")
    if isinstance(cells, Mapping) and columns and len(set(columns)) == len(columns):
        return " | ".join(str(cells.get(col, "")) for col in columns)
    if members:
        return " | ".join(str(m) for m in members)
    if isinstance(cells, Mapping):
        return " | ".join(str(v) for v in cells.values())
    return ""


def _resolve_table_class(
    item: Mapping[str, Any],
    tables_by_anchor: Mapping[str, Mapping[str, Any]],
    table_items: list[Mapping[str, Any]],
    table_classes: Mapping[str, str] | None = None,
) -> str:
    row_anchor = str(item.get("anchor") or "")
    table_anchor = str(item.get("table_anchor") or "")
    if table_classes:
        if row_anchor and row_anchor in table_classes:
            return str(table_classes[row_anchor])
        if table_anchor and table_anchor in table_classes:
            return str(table_classes[table_anchor])
    parent = tables_by_anchor.get(table_anchor) if table_anchor else None
    if parent is None:
        line_no = item.get("line") or item.get("line_start") or 0
        parent = next(
            (t for t in table_items if int(t.get("line_start") or 0) <= int(line_no) <= int(t.get("line_end") or 0)),
            None,
        )
    if parent and parent.get("table_class") and parent.get("table_class") != "other":
        return str(parent["table_class"])
    return str(item.get("table_class") or "other")


def _table_row_anchor(lines: list[str], unit: Any, item: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
    line_no = item.get("line") or item.get("line_start")
    if (
        not isinstance(line_no, int)
        or isinstance(line_no, bool)
        or line_no < unit.line_start
        or line_no > min(unit.line_end, len(lines))
    ):
        return None, ""
    raw_line = lines[line_no - 1]
    digest = _digest(raw_line)
    expected_sha = item.get("sha256")
    if isinstance(expected_sha, str) and expected_sha and expected_sha != digest:
        return None, ""
    return make_anchor(unit.source_path, line_no, line_no, digest), raw_line


def _unit_table_index(
    unit: Any,
) -> tuple[set[int], dict[str, Mapping[str, Any]], list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    table_lines: set[int] = set()
    tables_by_anchor: dict[str, Mapping[str, Any]] = {}
    table_items: list[Mapping[str, Any]] = []
    row_items: list[Mapping[str, Any]] = []
    for item in getattr(unit, "structure", ()):
        kind = item.get("kind")
        if kind == "table" and ("columns" in item or item.get("table_class") is not None):
            table_items.append(item)
            if item.get("anchor"):
                tables_by_anchor[str(item["anchor"])] = item
            start, end = int(item.get("line_start") or 0), int(item.get("line_end") or 0)
            if start >= 1 and end >= start:
                table_lines.update(range(start, end + 1))
        elif kind == "table_row":
            row_items.append(item)
            start, end = int(item.get("line_start") or 0), int(item.get("line_end") or 0)
            if start >= 1 and end >= start:
                table_lines.update(range(start, end + 1))
    row_items.sort(key=lambda r: (int(r.get("line") or r.get("line_start") or 0), int(r.get("row_index") or 0)))
    return table_lines, tables_by_anchor, table_items, row_items


def _make_exclusion(
    ctx: str, unit: Any, candidate: str, summary: str, anchor: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "context_slug": ctx,
        "candidate": candidate,
        "summary": summary,
        "anchor_ref": f"{unit.source_path}#L{anchor['line_start']}",
        "table_class": "out_of_scope",
        "source_unit_ids": [unit.unit_id],
        "anchors": [dict(anchor)],
    }


def table_exclusions(
    workspace_root: Path,
    ctx: str,
    units: list[Any],
    *,
    table_classes: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Anchored exclusion entries for ``table_row`` items whose table class is ``out_of_scope`` (SPEC_03 S03.1 step 2a)."""
    exclusions: list[dict[str, Any]] = []
    for u in units:
        if u.tier_role not in _CLAUSE_TIERS and u.unit_type not in ("heading", "prose_block"):
            continue
        lines = source_lines(workspace_root, u.source_path)
        _, tables_by_anchor, table_items, row_items = _unit_table_index(u)
        for item in row_items:
            if _resolve_table_class(item, tables_by_anchor, table_items, table_classes) != "out_of_scope":
                continue
            anchor, raw_line = _table_row_anchor(lines, u, item)
            if anchor is None:
                continue
            candidate = strip_html_comments(row_candidate_line(item))[0].strip()
            summary = candidate if candidate and candidate in raw_line else strip_html_comments(raw_line)[0].strip()
            if not summary:
                continue
            exclusions.append(_make_exclusion(ctx, u, candidate, summary, anchor))
    return exclusions


def anchored_clauses(
    workspace_root: Path,
    ctx: str,
    units: list[Any],
    counter: int,
    unanchored: list[dict[str, Any]],
    *,
    table_classes: Mapping[str, str] | None = None,
    exclusions: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Explicit normative lines and table-row candidate lines of ``units`` (SPEC_03 S03.1 steps 2a, 4)."""
    clauses: list[dict[str, Any]] = []
    for u in units:
        if u.tier_role not in _CLAUSE_TIERS and u.unit_type not in ("heading", "prose_block"):
            continue
        lines = source_lines(workspace_root, u.source_path)
        table_lines, tables_by_anchor, table_items, row_items = _unit_table_index(u)
        emitted_rows: set[int] = set()

        def emit_rows_up_to(max_line: int) -> bool:
            nonlocal counter
            for idx, item in enumerate(row_items):
                if idx in emitted_rows:
                    continue
                row_line = int(item.get("line") or item.get("line_start") or 0)
                if row_line > max_line:
                    continue
                emitted_rows.add(idx)
                candidate = strip_html_comments(row_candidate_line(item))[0].strip()
                tclass = _resolve_table_class(item, tables_by_anchor, table_items, table_classes)
                anchor, raw_line = _table_row_anchor(lines, u, item)
                if anchor is None:
                    unanchored.append(
                        {"kind": "clause", "name": candidate or str(item.get("name") or ""), "reason": "no source line carries the clause"}
                    )
                    continue
                summary = candidate if candidate and candidate in raw_line else strip_html_comments(raw_line)[0].strip()
                if not summary:
                    continue
                if tclass == "out_of_scope":
                    if exclusions is not None:
                        exclusions.append(_make_exclusion(ctx, u, candidate, summary, anchor))
                    continue
                if tclass not in _CLAUSE_TABLE_CLASSES and not _NORMATIVE.search(candidate):
                    continue
                clauses.append(
                    {
                        "clause_id": f"FR-{counter:04d}",
                        "context_slug": ctx,
                        "summary": summary,
                        "source_unit_ids": [u.unit_id],
                        "anchors": [anchor],
                    }
                )
                counter += 1
                if counter > _CLAUSE_LIMIT:
                    return True
            return False

        cursor = u.line_start
        max_line = min(u.line_end, len(lines))
        cleaned_content, _ = strip_html_comments(u.content, preserve_lines=True)
        for raw_line in split_normalized_lines(cleaned_content):
            text_line = raw_line.strip().lstrip("# -*").strip()
            matched_line = next(
                (
                    num
                    for num in range(cursor, max_line + 1)
                    if strip_html_comments(lines[num - 1])[0].strip().lstrip("# -*").strip() == text_line
                ),
                None,
            )
            if matched_line is not None:
                if emit_rows_up_to(matched_line):
                    return clauses, counter
                cursor = matched_line + 1
                if matched_line in table_lines:
                    continue
            if len(text_line) < 10 or not _NORMATIVE.search(text_line):
                continue
            anchor = _line_anchor(lines, u, text_line) if matched_line is None else make_anchor(
                u.source_path, matched_line, matched_line, _digest(lines[matched_line - 1])
            )
            if anchor is None:
                unanchored.append({"kind": "clause", "name": text_line, "reason": "no source line carries the clause"})
                continue
            clauses.append(
                {
                    "clause_id": f"FR-{counter:04d}",
                    "context_slug": ctx,
                    "summary": text_line,
                    "source_unit_ids": [u.unit_id],
                    "anchors": [anchor],
                }
            )
            counter += 1
            if counter > _CLAUSE_LIMIT:
                return clauses, counter
        if emit_rows_up_to(max_line if max_line >= u.line_start else u.line_end):
            return clauses, counter
    return clauses, counter


_STRUCTURAL_SKIP = ("parse_error", "unparsed", "table_row")
_STRUCTURAL_LIMIT = 25


def anchor_rehashes(workspace_root: Path, anchor: Any) -> bool:
    """True when ``anchor`` names a real line range of a file under the root whose lines hash to its sha256."""
    if not isinstance(anchor, dict):
        return False
    file, start, end, digest = (anchor.get(k) for k in ("file", "line_start", "line_end", "sha256"))
    if not isinstance(file, str) or not file or not isinstance(digest, str) or not digest:
        return False
    if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or start < 1 or end < start:
        return False
    rel = Path(file)
    if rel.is_absolute() or ".." in rel.parts:
        return False
    path = workspace_root / rel
    if path.is_symlink() or not path.is_file():
        return False
    lines = source_lines(workspace_root, file)
    if end > len(lines):
        return False
    return _digest("\n".join(lines[start - 1 : end])) == digest


def structural_clauses(
    workspace_root: Path, ctx: str, units: list[Any], counter: int, unanchored: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """One ``structural`` clause per decided, anchored parsed fact (table, endpoint, state set, entity).

    The summary is the first source line of the anchored span, verbatim, so it is quoted from the unit it cites;
    ``fact_kind`` and ``name`` carry what the parser read. A fact whose anchor does not re-hash is reported.
    """
    clauses: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for u in units:
        for item in u.structure:
            if item["kind"] in _STRUCTURAL_SKIP or item["undecided_reason"] or not item["tokens"]:
                continue
            anchor = make_anchor(item["file"], item["line_start"], item["line_end"], item["sha256"])
            key = (item["file"], item["line_start"], item["line_end"], item["kind"], str(item["name"]))
            if key in seen:
                continue
            seen.add(key)
            lines = source_lines(workspace_root, item["file"])
            first_raw = next((ln.strip() for ln in lines[item["line_start"] - 1 : item["line_end"]] if ln.strip()), "")
            first = strip_html_comments(first_raw)[0].strip() if first_raw else ""
            if not anchor_rehashes(workspace_root, anchor) or not first or first not in u.content:
                unanchored.append(
                    {
                        "kind": "structural",
                        "name": str(item["name"]),
                        "reason": "anchor does not re-hash or quote the unit",
                    }
                )
                continue
            if len(clauses) >= _STRUCTURAL_LIMIT:
                unanchored.append(
                    {"kind": "structural", "name": str(item["name"]), "reason": "structural clause limit reached"}
                )
                continue
            clauses.append(
                {
                    "clause_id": f"FR-{counter:04d}",
                    "kind": "structural",
                    "fact_kind": item["kind"],
                    "name": str(item["name"]),
                    "context_slug": ctx,
                    "summary": first,
                    "source_unit_ids": [u.unit_id],
                    "anchors": [anchor],
                }
            )
            counter += 1
    return clauses, counter
