"""Strict workspace input loading and lineage validation for impact analysis (P07-12)."""

from __future__ import annotations

import ntpath
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import SchemaError, SecurityError

_LINEAGE_SCHEMA = "aaf-page-lineage/v1"
_UPSTREAM_KEYS = ("depends_on", "dependencies", "parents", "links", "references", "derived_from")
_DOWNSTREAM_KEYS = ("dependents", "children")
_ALL_EDGE_KEYS = (*_UPSTREAM_KEYS, *_DOWNSTREAM_KEYS, "whitebox_of")


def _fail_path(field: str, msg: str, state_path: Path | None, state_kind: str) -> SchemaError:
    if state_path is not None:
        return corrupt_error(state_path, state_kind, f"{field} {msg}")
    return SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{field} {msg}")


def norm_rel_strict(raw: Any, *, field: str, state_path: Path | None = None, state_kind: str = "") -> str:
    """Validate and normalize a relative workspace path."""
    if not isinstance(raw, str):
        raise _fail_path(field, "must be a string", state_path, state_kind)
    cleaned = raw.strip().replace("\\", "/")
    if "\x00" in cleaned or cleaned.startswith("/") or ntpath.splitdrive(cleaned)[0] or os.path.splitdrive(cleaned)[0]:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe path in {field}: {raw!r}")
    raw_parts = cleaned.split("/")
    if (raw_parts and ":" in raw_parts[0]) or ".." in raw_parts:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe traversal or drive path in {field}: {raw!r}")
    parts = [part for part in raw_parts if part and part != "."]
    if not parts:
        raise _fail_path(field, "must be a non-empty relative path", state_path, state_kind)
    return "/".join(parts)


def _str_list_strict(raw: Any, *, field: str, state_path: Path, state_kind: str) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [norm_rel_strict(raw, field=field, state_path=state_path, state_kind=state_kind)]
    if isinstance(raw, (bytes, bytearray, Mapping)) or not isinstance(raw, Iterable):
        raise corrupt_error(state_path, state_kind, f"{field} must be a string or sequence of paths")
    return [norm_rel_strict(item, field=field, state_path=state_path, state_kind=state_kind) for item in raw]


def _normalize_edge_fields(entry: dict[str, Any], *, prefix: str, state_path: Path, state_kind: str) -> None:
    for key in _ALL_EDGE_KEYS:
        if key in entry and entry[key] is not None:
            entry[key] = _str_list_strict(entry[key], field=f"{prefix}.{key}", state_path=state_path, state_kind=state_kind)


def _expect(cond: bool, state_path: Path, state_kind: str, msg: str) -> None:
    if not cond:
        raise corrupt_error(state_path, state_kind, msg)


def load_validated_clauses(layout: WorkspaceLayout) -> list[dict[str, Any]]:
    """Load and validate canonical ledger clauses and source anchors."""
    ledger_path = layout.path("canonical_ledger")
    ledger = read_state_json(ledger_path, "canonical_ledger")
    if ledger is None:
        return []
    for k in ("normative_clauses", "clauses"):
        _expect(ledger.get(k) is None or isinstance(ledger[k], list), ledger_path, "canonical_ledger", f"{k} must be a list")
    raw = ledger.get("normative_clauses") or ledger.get("clauses") or []
    validated: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw):
        _expect(isinstance(entry, Mapping), ledger_path, "canonical_ledger", f"clause[{idx}] must be a JSON object")
        cid, anchors = entry.get("clause_id"), entry.get("anchors")
        _expect(cid is None or (isinstance(cid, str) and bool(cid.strip())), ledger_path, "canonical_ledger", f"clause[{idx}].clause_id invalid")
        _expect(anchors is None or isinstance(anchors, list), ledger_path, "canonical_ledger", f"clause[{idx}].anchors must be a list")
        norm_anchors: list[dict[str, Any]] = []
        for a_idx, anchor in enumerate(anchors or ()):
            _expect(isinstance(anchor, Mapping), ledger_path, "canonical_ledger", f"clause[{idx}].anchors[{a_idx}] must be an object")
            item = dict(anchor)
            if item.get("file") is not None:
                item["file"] = norm_rel_strict(item["file"], field=f"clause[{idx}].anchors[{a_idx}].file", state_path=ledger_path, state_kind="canonical_ledger")
            norm_anchors.append(item)
        if cid:
            validated.append({**dict(entry), "clause_id": cid.strip(), "anchors": norm_anchors})
    return validated


def load_validated_preview(layout: WorkspaceLayout) -> tuple[list[dict[str, Any]], set[str]]:
    """Load and validate tree_preview nodes and planned page paths."""
    preview_path = layout.path("tree_preview")
    raw_nodes = (read_state_json(preview_path, "tree_preview") or {}).get("nodes")
    if raw_nodes is None:
        return [], set()
    _expect(isinstance(raw_nodes, list), preview_path, "tree_preview", "nodes must be a list")
    nodes, planned = [], set()
    for idx, raw_node in enumerate(raw_nodes):
        _expect(isinstance(raw_node, Mapping), preview_path, "tree_preview", f"nodes[{idx}] must be a JSON object")
        node = dict(raw_node)
        if node.get("path") is not None:
            node["path"] = norm_rel_strict(node["path"], field=f"nodes[{idx}].path", state_path=preview_path, state_kind="tree_preview")
            planned.add(node["path"])
        _normalize_edge_fields(node, prefix=f"nodes[{idx}]", state_path=preview_path, state_kind="tree_preview")
        nodes.append(node)
    return nodes, planned


def _parse_lineage_edge(item: Any, idx: int, lineage_path: Path) -> tuple[str, str, str]:
    if isinstance(item, (list, tuple)) and len(item) in (2, 3):
        raw_cons, raw_src, rel_val = item[0], item[1], (item[2] if len(item) == 3 else "references")
    elif isinstance(item, Mapping) and ("consumer" in item or "from" in item) and ("source" in item or "to" in item):
        raw_cons = item["consumer"] if "consumer" in item else item.get("from")
        raw_src = item["source"] if "source" in item else item.get("to")
        rel_val = item.get("relation", "references")
    else:
        raise corrupt_error(lineage_path, "page_lineage", f"edges[{idx}] has invalid shape")
    cons = norm_rel_strict(raw_cons, field=f"edges[{idx}].consumer", state_path=lineage_path, state_kind="page_lineage")
    src = norm_rel_strict(raw_src, field=f"edges[{idx}].source", state_path=lineage_path, state_kind="page_lineage")
    _expect(isinstance(rel_val, str) and bool(rel_val.strip()), lineage_path, "page_lineage", f"edges[{idx}].relation invalid")
    return cons, src, rel_val.strip()


def load_validated_lineage(layout: WorkspaceLayout) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], list[tuple[str, str, str]], set[str]]:
    """Load and validate page_lineage state."""
    lineage_path = layout.path("page_lineage")
    lineage = read_state_json(lineage_path, "page_lineage")
    if lineage is None:
        return {}, {}, [], set()
    _expect("schema_version" not in lineage or lineage["schema_version"] == _LINEAGE_SCHEMA, lineage_path, "page_lineage", f"invalid schema_version: {lineage.get('schema_version')!r}")
    pages_out: dict[str, dict[str, Any]] = {}
    if (raw_pages := lineage.get("pages")) is not None:
        _expect(isinstance(raw_pages, Mapping), lineage_path, "page_lineage", "pages must be a JSON object")
        for raw_page, raw_entry in raw_pages.items():
            page = norm_rel_strict(raw_page, field="pages key", state_path=lineage_path, state_kind="page_lineage")
            _expect(isinstance(raw_entry, Mapping), lineage_path, "page_lineage", f"pages[{page!r}] must be a JSON object")
            entry = dict(raw_entry)
            _normalize_edge_fields(entry, prefix=f"pages[{page!r}]", state_path=lineage_path, state_kind="page_lineage")
            pages_out[page] = entry
    top_deps_out: dict[str, list[str]] = {}
    if (raw_top := lineage.get("dependencies")) is not None:
        _expect(isinstance(raw_top, Mapping), lineage_path, "page_lineage", "dependencies must be a JSON object")
        for raw_page, deps in raw_top.items():
            page = norm_rel_strict(raw_page, field="dependencies key", state_path=lineage_path, state_kind="page_lineage")
            top_deps_out[page] = _str_list_strict(deps, field=f"dependencies[{page!r}]", state_path=lineage_path, state_kind="page_lineage")
    edges_out: list[tuple[str, str, str]] = []
    if (raw_edges := lineage.get("edges")) is not None:
        _expect(isinstance(raw_edges, list), lineage_path, "page_lineage", "edges must be a list")
        edges_out = [_parse_lineage_edge(item, idx, lineage_path) for idx, item in enumerate(raw_edges)]
    return pages_out, top_deps_out, edges_out, set(pages_out)


def read_page_text(root: Path, page: str) -> str | None:
    """Read an architecture page under ``root`` with strict symlink/traversal validation."""
    rel = norm_rel_strict(page, field="page")
    target = root / rel
    if not os.path.lexists(target):
        return None
    if target.is_symlink() or getattr(target, "is_junction", lambda: False)() or not target.is_file() or not target.resolve().is_relative_to(root):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe architecture page path: {rel}")
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise corrupt_error(target, "architecture_page", str(exc)) from exc


def assert_acyclic_derived_from(edges: Iterable[tuple[str, str, str]]) -> None:
    """Reject derivation cycles in ``derived_from`` lineage edges."""
    adj: dict[str, set[str]] = {}
    for consumer, source, relation in edges:
        if relation == "derived_from":
            adj.setdefault(consumer, set()).add(source)
    if not adj:
        return
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> None:
        cur = state.get(node, 0)
        if cur == 1:
            cycle = stack[stack.index(node) :] + [node]
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Derivation cycle detected in page lineage: {' -> '.join(cycle)}")
        if cur == 2:
            return
        state[node] = 1
        stack.append(node)
        for nxt in sorted(adj.get(node, ())):
            visit(nxt)
        stack.pop()
        state[node] = 2

    for node in sorted(adj):
        if state.get(node, 0) == 0:
            visit(node)


def load_planned_pages(root: Path) -> list[str]:
    """Return sorted planned architecture page paths from validated ``tree_preview``."""
    _, planned = load_validated_preview(layout_for(Path(root).resolve()))
    return sorted(planned)


def citing_in_pages(root: Path, pages: Iterable[str], obligations: list[str]) -> list[str]:
    """Return pages that exist and cite at least one of ``obligations``."""
    if not obligations:
        return []
    ordered = sorted(obligations, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(o) for o in ordered) + r")(?![\w-])")
    matched: list[str] = []
    for page in pages:
        content = read_page_text(root, page)
        if content is not None and pattern.search(content):
            matched.append(page)
    return matched
