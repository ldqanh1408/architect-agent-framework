"""Impact of a source change, from the lineage already recorded (task M7-01, GJ-6, P07-12, P08-25).

An obligation (a ledger clause) is impacted when one of its anchors is in a drifted source. A page (and the task that
authored it, whose id is the page path) is impacted when its text cites an impacted obligation. A drifted source that no
obligation is anchored in is ``unmapped``: reported, never ignored. Everything is sorted, so the answer is stable.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from architect_framework.application.change.dp_impact import (
    DP_IMPACT_ID as DP_IMPACT_ID,
    apply_impact_rail_b_verdicts as apply_impact_rail_b_verdicts,
    changed_units_for_drift as changed_units_for_drift,
    citing_pages_for_drift as citing_pages_for_drift,
    evaluate_dp_impact as evaluate_dp_impact,
    load_dp_impact_contract as load_dp_impact_contract,
)
from architect_framework.application.change.impact_lineage import (
    _DOWNSTREAM_KEYS,
    _UPSTREAM_KEYS,
    assert_acyclic_derived_from,
    citing_in_pages,
    load_planned_pages,
    load_validated_clauses,
    load_validated_lineage,
    load_validated_preview,
    norm_rel_strict,
    read_page_text,
)
from architect_framework.application.change.impact_selection import (
    IMPACT_SELECTION_OPTIONS as IMPACT_SELECTION_OPTIONS,
    IMPACT_SELECTION_QUESTION_ID as IMPACT_SELECTION_QUESTION_ID,
    open_impact_selection as open_impact_selection,
    resolve_impact_selection as resolve_impact_selection,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

_LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)]+\.md)(?:#[^)]+)?\)")


@dataclass(frozen=True)
class LineageGraph:
    """Directed lineage graph whose ``(consumer, source, relation)`` edges point consumer -> authority/source (S09.7)."""

    edges: frozenset[tuple[str, str, str]] = frozenset()

    def _walk(self, subjects: Iterable[str], *, reverse: bool) -> set[str]:
        adj: dict[str, set[str]] = {}
        for consumer, source, _ in self.edges:
            key, val = (consumer, source) if reverse else (source, consumer)
            adj.setdefault(key, set()).add(val)
        reached = set(subjects)
        queue = deque(sorted(reached))
        while queue:
            current = queue.popleft()
            for nxt in sorted(adj.get(current, ())):
                if nxt not in reached:
                    reached.add(nxt)
                    queue.append(nxt)
        return reached

    def downstream(self, subjects: Iterable[str]) -> set[str]:
        """Transitive closure of consumers downstream of ``subjects``."""
        return self._walk(subjects, reverse=False)

    def upstream(self, subjects: Iterable[str]) -> set[str]:
        """Transitive closure of dependencies/sources upstream of ``subjects``."""
        return self._walk(subjects, reverse=True)


def affected(
    old_edges: Iterable[tuple[str, str, str]],
    new_edges: Iterable[tuple[str, str, str]],
    changed: Iterable[str],
) -> set[str]:
    """Port of v4 ``sdd_core.graph.affected``: downstream closure over ``old_edges | new_edges`` (S09.7)."""
    union_edges = frozenset(old_edges) | frozenset(new_edges)
    return LineageGraph(union_edges).downstream(changed)


def graph_impact_oracle(
    old_edges: Iterable[tuple[str, str, str]],
    new_edges: Iterable[tuple[str, str, str]],
    changed: Iterable[str],
) -> set[str]:
    """Port of v4 ``sdd_core.graph.full_impact_oracle``: stateless per-candidate upstream reachability check (S09.7)."""
    edges = set(old_edges) | set(new_edges)
    changed_set = set(changed)
    impacted = set(changed_set)
    candidates = {consumer for consumer, _, _ in edges}
    for candidate in candidates:
        stack, seen = [candidate], set()
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            if node in changed_set:
                impacted.add(candidate)
                break
            stack.extend(source for consumer, source, _ in edges if consumer == node)
    return impacted


def planned_pages(root: Path) -> list[str]:
    """Return sorted planned architecture page paths from validated ``tree_preview``."""
    return load_planned_pages(root)


def citing_pages(root: Path, obligations: list[str]) -> list[str]:
    """Planned pages that exist and cite at least one of ``obligations`` by its id."""
    return citing_in_pages(Path(root).resolve(), planned_pages(root), obligations)


def _validate_drift(drift: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    if not isinstance(drift, Mapping):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "drift report must be a mapping")
    all_paths: set[str] = set()
    added_paths: set[str] = set()
    for key in ("changed", "added", "removed"):
        raw_items = drift.get(key)
        if raw_items is None:
            continue
        if isinstance(raw_items, (str, bytes, bytearray, Mapping)) or not isinstance(raw_items, Iterable):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"drift[{key!r}] must be a sequence")
        for idx, item in enumerate(raw_items):
            if isinstance(item, Mapping):
                norm = norm_rel_strict(item.get("path"), field=f"drift.{key}[{idx}].path")
            elif isinstance(item, str):
                norm = norm_rel_strict(item, field=f"drift.{key}[{idx}]")
            else:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"drift[{key!r}][{idx}] must be a string or mapping with path")
            all_paths.add(norm)
            if key == "added":
                added_paths.add(norm)
    return all_paths, added_paths


def _validate_changed_pages(changed_pages: Iterable[str]) -> set[str]:
    if isinstance(changed_pages, (str, bytes, bytearray, Mapping)) or not isinstance(changed_pages, Iterable):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "changed_pages must be an iterable of relative paths")
    return {norm_rel_strict(p, field="changed_pages") for p in changed_pages}


def _entry_edges(page: str, entry: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    edges: list[tuple[str, str, str]] = []
    for key in _UPSTREAM_KEYS:
        rel = "derived_from" if key == "derived_from" else "references"
        edges.extend((page, dep, rel) for dep in entry.get(key) or ())
    edges.extend((page, wb, "whitebox_of") for wb in entry.get("whitebox_of") or ())
    for key in _DOWNSTREAM_KEYS:
        edges.extend((child, page, "dependents") for child in entry.get(key) or ())
    return edges


def _markdown_links_in_text(root: Path, page: str, content: str, link_targets: set[str]) -> list[str]:
    page_dir = (root / page).parent
    targets: list[str] = []
    for _, link_target in _LINK_RE.findall(content):
        clean = link_target.split("#")[0].strip()
        if not clean or clean.startswith(("http://", "https://")):
            continue
        linked = (page_dir / clean).resolve()
        if not linked.is_relative_to(root) or linked.is_symlink() or not linked.is_file():
            continue
        rel_target = linked.relative_to(root).as_posix()
        if rel_target in link_targets:
            targets.append(rel_target)
    return targets


def _collect_lineage_edges(
    root: Path,
    preview_nodes: list[dict[str, Any]],
    lineage_pages_map: dict[str, dict[str, Any]],
    top_deps: dict[str, list[str]],
    explicit_edges: list[tuple[str, str, str]],
    link_targets: set[str],
) -> tuple[set[tuple[str, str, str]], set[tuple[str, str, str]], set[str]]:
    """Collect (old_edges, new_edges, edge_endpoints) from page_lineage, tree_preview, and markdown links."""
    old_edges: set[tuple[str, str, str]] = set()
    new_edges: set[tuple[str, str, str]] = set()
    endpoints: set[str] = set()

    def add(bucket: set[tuple[str, str, str]], consumer: str, source: str, relation: str) -> None:
        if consumer and source:
            endpoints.update((consumer, source))
            if consumer != source or relation == "derived_from":
                bucket.add((consumer, source, relation))

    for node in preview_nodes:
        if page := node.get("path"):
            endpoints.add(page)
            for cons, src, rel in _entry_edges(page, node):
                add(new_edges, cons, src, rel)
    for page, entry in lineage_pages_map.items():
        endpoints.add(page)
        for cons, src, rel in _entry_edges(page, entry):
            add(old_edges, cons, src, rel)
    for page, deps in top_deps.items():
        for dep in deps:
            add(old_edges, page, dep, "depends_on")
    for cons, src, rel in explicit_edges:
        add(old_edges, cons, src, rel)
    for page in sorted(link_targets | endpoints):
        if (content := read_page_text(root, page)) is not None:
            for rel_target in _markdown_links_in_text(root, page, content, link_targets):
                add(new_edges, page, rel_target, "references")
    assert_acyclic_derived_from(old_edges | new_edges)
    return old_edges, new_edges, endpoints


def _impact_result(
    obligations: list[str],
    pages: list[str],
    known_pages: set[str],
    paths: set[str],
    added_paths: set[str],
    anchored_files: set[str],
) -> dict[str, Any]:
    reharvest_required = bool(added_paths - anchored_files)
    reopen_target = "STAGE1_HARVESTING" if reharvest_required else ("STAGE3_WAVE_AUTHORING" if pages else None)
    return {
        "obligations": obligations,
        "pages": pages,
        "tasks": list(pages),
        "unmapped": sorted(paths - anchored_files),
        "unaffected_pages": sorted(known_pages - set(pages)),
        "reharvest_required": reharvest_required,
        "reopen_target": reopen_target,
    }


def _load_workspace_inputs(
    workspace_root: Path | str, drift: Mapping[str, Any], changed_pages: Iterable[str]
) -> tuple[Path, set[str], set[str], set[str], list[dict[str, Any]], set[str], set[tuple[str, str, str]], set[tuple[str, str, str]], set[str]]:
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    paths, added_paths = _validate_drift(drift)
    seed_changed = _validate_changed_pages(changed_pages)
    clauses = load_validated_clauses(layout)
    preview_nodes, planned = load_validated_preview(layout)
    lineage_map, top_deps, explicit_edges, lineage_pages = load_validated_lineage(layout)
    known_pages = planned if planned else lineage_pages
    old_edges, new_edges, endpoints = _collect_lineage_edges(
        root, preview_nodes, lineage_map, top_deps, explicit_edges, planned | lineage_pages
    )
    return root, paths, added_paths, seed_changed, clauses, known_pages, old_edges, new_edges, known_pages | lineage_pages | endpoints


def compute_impact(
    workspace_root: Path | str, drift: Mapping[str, Any], *, changed_pages: Iterable[str] = ()
) -> dict[str, Any]:
    """Incremental downstream closure over clauses and old+new page lineage (S08.5, S09.7)."""
    root, paths, added_paths, seed_changed, clauses, known_pages, old_edges, new_edges, graph_pages = _load_workspace_inputs(
        workspace_root, drift, changed_pages
    )
    anchors = [(c["clause_id"], a["file"]) for c in clauses for a in c["anchors"] if a.get("file")]
    anchored_files = {file for _, file in anchors}
    obligations = sorted({clause_id for clause_id, file in anchors if file in paths})
    direct_pages = citing_in_pages(root, sorted(graph_pages), obligations)
    impacted_all = affected(old_edges, new_edges, set(direct_pages) | (seed_changed & graph_pages))
    return _impact_result(obligations, sorted(impacted_all & known_pages), known_pages, paths, added_paths, anchored_files)


def full_impact_oracle(
    workspace_root: Path | str,
    drift: Mapping[str, Any],
    *,
    changed_pages: Iterable[str] = (),
) -> dict[str, Any]:
    """Independent stateless full-recompute oracle over page lineage (port of v4 ``full_impact_oracle``, S09.7)."""
    root, paths, added_paths, seed_changed, clauses, known_pages, old_edges, new_edges, page_nodes = _load_workspace_inputs(
        workspace_root, drift, changed_pages
    )
    # Build full tagged dependency relation without incremental frontier/seed propagation.
    typed_edges: set[tuple[tuple[str, str], tuple[str, str]]] = {
        (("page", cons), ("page", src)) for cons, src, _ in (old_edges | new_edges)
    }
    anchored_files = {a["file"] for c in clauses for a in c["anchors"] if a.get("file")}
    clause_ids = [c["clause_id"] for c in clauses]
    for c in clauses:
        for a in c["anchors"]:
            if a.get("file"):
                typed_edges.add((("clause", c["clause_id"]), ("source", a["file"])))
    cite_patterns = {cid: re.compile(rf"(?<![\w-]){re.escape(cid)}(?![\w-])") for cid in sorted(set(clause_ids))}
    for page in sorted(page_nodes):
        if (content := read_page_text(root, page)) is not None:
            for cid, pat in cite_patterns.items():
                if pat.search(content):
                    typed_edges.add((("page", page), ("clause", cid)))
    changed_nodes = {("source", p) for p in paths} | {("page", p) for p in (seed_changed & page_nodes)}

    def reaches_changed(start: tuple[str, str]) -> bool:
        stack, seen = [start], set()
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            if node in changed_nodes:
                return True
            stack.extend(src for cons, src in typed_edges if cons == node)
        return False

    obligations = sorted({cid for cid in clause_ids if reaches_changed(("clause", cid))})
    pages = sorted(p for p in known_pages if reaches_changed(("page", p)))
    return _impact_result(obligations, pages, known_pages, paths, added_paths, anchored_files)


if False:  # pragma: no cover
    IMPACT_OPTIONS: tuple[str, ...]


def __getattr__(name: str) -> Any:
    if name == "IMPACT_OPTIONS":
        from architect_framework.application.change.dp_impact import impact_options  # noqa: PLC0415

        return impact_options()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DP_IMPACT_ID",
    "IMPACT_OPTIONS",
    "IMPACT_SELECTION_OPTIONS",
    "IMPACT_SELECTION_QUESTION_ID",
    "LineageGraph",
    "affected",
    "apply_impact_rail_b_verdicts",
    "changed_units_for_drift",
    "citing_pages",
    "citing_pages_for_drift",
    "compute_impact",
    "evaluate_dp_impact",
    "full_impact_oracle",
    "graph_impact_oracle",
    "load_dp_impact_contract",
    "open_impact_selection",
    "planned_pages",
    "resolve_impact_selection",
]
