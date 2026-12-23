"""Stage 2 clause-to-page allocation, category routing table, and 18-clause overflow cap (SPEC_21 S21.4, SPEC_14 S14.5).

Extracted beside ``stage2_solver.py`` (over 500L, guard F11) and re-exported by it.
Every clause is allocated to pages whose class accepts its category within the clause's
context (no-context pages receive only no-context clauses), capped at ``MAX_ITEMS_PER_PAGE``
clauses per page with ``-part-NN`` overflow pages and replication cap ``max(3, ceil(0.05 * pages))``.
Unallocated clauses stay at 0.
"""

from __future__ import annotations

import hashlib
from pathlib import PurePosixPath
from typing import Any, Mapping, Sequence

from architect_framework.application.runtime_defaults import setting
from architect_framework.application.stages.stage2_allocation import (
    replication_cap as replication_cap_for,
)
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.ports.contract_port import load_contract
from architect_framework.domain.identity import canonical_json


def _runtime_policy() -> Mapping[str, Any]:
    return load_contract("runtime-defaults")


def _derive_category_page_classes() -> dict[str, tuple[str, ...]]:
    """Derive clause category -> page_class tuples from ``contracts/page-classes.yml``."""
    raw = load_contract("page-classes")
    mapping: dict[str, list[str]] = {}
    for class_name, spec in ((raw or {}).get("page_classes") or {}).items():
        if not isinstance(spec, Mapping):
            continue
        for cat in spec.get("clause_categories") or ():
            c_key = str(cat).strip()
            if c_key:
                mapping.setdefault(c_key, []).append(str(class_name))
    return {cat: tuple(dict.fromkeys(names)) for cat, names in sorted(mapping.items())}


def category_page_classes() -> dict[str, tuple[str, ...]]:
    """Return the live clause category -> accepted page classes mapping from ``page-classes.yml``."""
    return _derive_category_page_classes()


def _canonical_category(raw: str) -> str:
    cleaned = str(raw or "").strip()
    aliases = _runtime_policy().get("category_aliases") or {}
    return str(aliases.get(cleaned, cleaned))


def page_accepts_category(node: Mapping[str, Any], category: str) -> bool:
    """True when ``node``'s page_class (and form, for async api_contract) accepts ``category`` (SPEC_21 S21.4)."""
    cat = _canonical_category(category)
    live_classes = category_page_classes()
    accepted = live_classes.get(cat)
    if accepted is None:
        raise ValueError(f"unknown clause category {category!r}; expected one of {sorted(live_classes)}")
    page_class = str(node.get("page_class") or "")
    if page_class not in accepted:
        return False
    restrictions = _runtime_policy().get("clause_form_restrictions") or {}
    allowed = restrictions.get(cat, {}).get(page_class)
    return allowed is None or str(node.get("form") or "").strip() in allowed


def overflow_page_path(base_path: str, part_index: int) -> str:
    """Return S14.5 overflow path ``<stem>-part-NN<suffix>`` for ``part_index >= 2``."""
    if isinstance(part_index, bool) or not isinstance(part_index, int) or part_index < 2:
        raise ValueError(f"part_index must be an integer >= 2, got {part_index!r}")
    p = PurePosixPath(base_path.replace("\\", "/"))
    suffix = p.suffix or ".md"
    stem = p.stem if p.suffix else p.name
    parent = str(p.parent)
    filename = f"{stem}-part-{part_index:02d}{suffix}"
    return filename if parent in ("", ".") else f"{parent}/{filename}"


def _dedupe_nodes(nodes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[str, dict[str, Any]] = {}
    for node in nodes:
        path = str(node.get("path") or "").strip()
        if not path:
            raise ValueError("every planned node must have a non-empty 'path'")
        unique.setdefault(path, dict(node))
    return list(unique.values())


def _normalize_clauses(clauses: Sequence[Mapping[str, Any]]) -> list[tuple[str, str, str]]:
    """Validate and return ``[(clause_id, context, category), ...]``; fail closed on missing/abstained/unknown."""
    live_classes = category_page_classes()
    normalized: list[tuple[str, str, str]] = []
    seen_cats: dict[str, str] = {}
    for idx, clause in enumerate(clauses):
        if not isinstance(clause, Mapping):
            raise ValueError(f"clause at index {idx} must be a mapping")
        cid = str(clause.get("clause_id") or "").strip()
        if not cid:
            raise ValueError(f"clause at index {idx} has no clause_id")
        cat = _canonical_category(str(clause.get("category") or ""))
        if not cat or cat == "abstain":
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED",
                f"Clause {cid!r} has unresolved category {cat!r}; settle via DP-CLAUSE or Rail B before allocation.",
            )
        if cat not in live_classes:
            raise ValueError(
                f"clause {cid!r} has unknown category {cat!r}; expected one of {sorted(live_classes)}"
            )
        if cid in seen_cats:
            if seen_cats[cid] != cat:
                raise ValueError(f"duplicate clause_id {cid!r} with conflicting categories {seen_cats[cid]!r} vs {cat!r}")
            continue
        seen_cats[cid] = cat
        ctx = str(clause.get("context_slug") or clause.get("context") or "").strip()
        normalized.append((cid, ctx, cat))
    return normalized


def _select_targets(
    clause_ctx: str,
    category: str,
    base_nodes: Sequence[Mapping[str, Any]],
    nodes_by_ctx: Mapping[str, list[dict[str, Any]]],
    loads: Mapping[str, int],
    rep_cap: int,
) -> list[str]:
    """Select up to ``rep_cap`` target page paths obeying S14.5 context isolation and S21.4 category routing."""
    if clause_ctx:
        ctx_pool = nodes_by_ctx.get(clause_ctx) or []
        if ctx_pool:
            eligible = [n for n in ctx_pool if page_accepts_category(n, category)]
            if eligible:
                eligible.sort(key=lambda n: (loads[n["path"]], n["path"]))
                return [n["path"] for n in eligible[:rep_cap]]
            fallback = sorted(ctx_pool, key=lambda n: (loads[n["path"]], n["path"]))
            return [fallback[0]["path"]]
        non_empty_nodes = [n for n in base_nodes if str(n.get("context") or "").strip()]
        eligible_non_empty = [n for n in non_empty_nodes if page_accepts_category(n, category)]
        if eligible_non_empty:
            eligible_non_empty.sort(key=lambda n: (loads[n["path"]], n["path"]))
            return [n["path"] for n in eligible_non_empty[:rep_cap]]
        eligible_any = [n for n in base_nodes if page_accepts_category(n, category)]
        if eligible_any:
            eligible_any.sort(key=lambda n: (loads[n["path"]], n["path"]))
            return [n["path"] for n in eligible_any[:rep_cap]]
        ordered = sorted(base_nodes, key=lambda n: (loads[n["path"]], n["path"]))
        return [ordered[0]["path"]]

    # No-context clause: stays on no-context pages when any exist (S14.5).
    no_ctx_pool = nodes_by_ctx.get("") or []
    if no_ctx_pool:
        eligible = [n for n in no_ctx_pool if page_accepts_category(n, category)]
        if eligible:
            eligible.sort(key=lambda n: (loads[n["path"]], n["path"]))
            return [n["path"] for n in eligible[:rep_cap]]
        fallback = sorted(no_ctx_pool, key=lambda n: (loads[n["path"]], n["path"]))
        return [fallback[0]["path"]]
    eligible_any = [n for n in base_nodes if page_accepts_category(n, category)]
    if eligible_any:
        eligible_any.sort(key=lambda n: (loads[n["path"]], n["path"]))
        return [n["path"] for n in eligible_any[:rep_cap]]
    ordered = sorted(base_nodes, key=lambda n: (loads[n["path"]], n["path"]))
    return [ordered[0]["path"]]


def allocate_clauses_to_plan(
    nodes: Sequence[Mapping[str, Any]],
    clauses: Sequence[Mapping[str, Any]],
    *,
    max_items_per_page: int | None = None,
) -> dict[str, Any]:
    """Allocate classified clauses to planned pages, applying category table, replication cap, and overflow pages."""
    limit = setting("clauses_per_page") if max_items_per_page is None else max_items_per_page
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError(f"max_items_per_page must be a positive integer, got {limit!r}")

    base_nodes = _dedupe_nodes(nodes)
    normalized = _normalize_clauses(clauses)

    if normalized and not base_nodes:
        raise PipelineError(
            "ERR-STAGE-PRECONDITION-FAILED",
            f"Cannot allocate {len(normalized)} clauses to an empty plan: 0 pages available.",
        )

    rep_cap = replication_cap_for(len(base_nodes))
    nodes_by_ctx: dict[str, list[dict[str, Any]]] = {}
    for node in base_nodes:
        ctx = str(node.get("context") or "").strip()
        nodes_by_ctx.setdefault(ctx, []).append(node)

    assigned: dict[str, list[str]] = {n["path"]: [] for n in base_nodes}
    loads: dict[str, int] = {n["path"]: 0 for n in base_nodes}
    by_category: dict[str, int] = {}

    for cid, ctx, cat in normalized:
        by_category[cat] = by_category.get(cat, 0) + 1
        targets = _select_targets(ctx, cat, base_nodes, nodes_by_ctx, loads, rep_cap)
        for path in targets:
            assigned[path].append(cid)
            loads[path] += 1

    # Rebalance pages exceeding limit into -part-NN overflow pages (S14.5).
    final_nodes: list[dict[str, Any]] = []
    by_page: dict[str, list[str]] = {}
    overflow_pages: list[str] = []
    used_paths: set[str] = {n["path"] for n in base_nodes}

    for node in base_nodes:
        path = node["path"]
        cids = assigned[path]
        head = cids[:limit]
        kept_node = dict(node)
        kept_node["clause_ids"] = list(head)
        kept_node["clause_count"] = len(head)
        final_nodes.append(kept_node)
        by_page[path] = head

        if len(cids) > limit:
            part_idx = 2
            for start in range(limit, len(cids), limit):
                chunk = cids[start : start + limit]
                ov_path = overflow_page_path(path, part_idx)
                while ov_path in used_paths:
                    part_idx += 1
                    ov_path = overflow_page_path(path, part_idx)
                used_paths.add(ov_path)
                ov_node = dict(node)
                ov_node["path"] = ov_path
                ov_node["overflow_of"] = path
                ov_node["part_index"] = part_idx
                ov_node["clause_ids"] = list(chunk)
                ov_node["clause_count"] = len(chunk)
                final_nodes.append(ov_node)
                by_page[ov_path] = chunk
                overflow_pages.append(ov_path)
                part_idx += 1

    owned = {cid for cids in by_page.values() for cid in cids}
    ordered_ids = [cid for cid, _, _ in normalized]
    unallocated = [cid for cid in ordered_ids if cid not in owned]
    if unallocated:
        raise PipelineError(
            "ERR-STAGE-PRECONDITION-FAILED",
            f"Clause allocation invariant violated: {len(unallocated)} unallocated clauses ({unallocated[:5]}).",
        )

    sorted_by_page = {p: list(by_page[p]) for p in sorted(by_page)}
    by_clause_map: dict[str, list[str]] = {}
    for path, cids in sorted_by_page.items():
        for cid in cids:
            by_clause_map.setdefault(cid, []).append(path)
    sorted_by_clause = {cid: sorted(by_clause_map[cid]) for cid in sorted(by_clause_map)}
    page_counts = {p: len(cids) for p, cids in sorted_by_page.items()}
    sorted_by_cat = {k: by_category[k] for k in sorted(by_category)}

    preview = {
        "pages": len(final_nodes),
        "total_clauses": len(ordered_ids),
        "allocated_clauses": len(owned),
        "unallocated": 0,
        "per_page": dict(page_counts),
        "by_category": dict(sorted_by_cat),
        "overflow_pages": list(overflow_pages),
    }

    return {
        "nodes": final_nodes,
        "by_page": sorted_by_page,
        "by_clause": sorted_by_clause,
        "page_counts": page_counts,
        "by_category": sorted_by_cat,
        "total_clauses": len(ordered_ids),
        "allocated_clauses": len(owned),
        "unallocated": unallocated,
        "unallocated_count": 0,
        "overflow_pages": overflow_pages,
        "max_items_per_page": limit,
        "replication_cap": rep_cap,
        "preview": preview,
    }


def _node_field(node: Any, key: str, default: Any = None) -> Any:
    return node.get(key, default) if isinstance(node, Mapping) else getattr(node, key, default)


def _node_has_field(node: Any, key: str) -> bool:
    return key in node if isinstance(node, Mapping) else hasattr(node, key)


def _validate_nodes_against_by_page(nodes: Sequence[Any], by_page: Mapping[str, list[str]]) -> None:
    node_by_path: dict[str, Any] = {}
    for node in nodes:
        path = str(_node_field(node, "path", "") or "").strip()
        if not path:
            raise ValueError("every planned node must have a non-empty 'path'")
        if path in node_by_path:
            raise ValueError(f"duplicate planned node path {path!r}")
        node_by_path[path] = node
    missing_nodes = sorted(set(by_page) - set(node_by_path))
    if missing_nodes:
        raise ValueError(f"allocation by_page references pages missing from plan.nodes: {missing_nodes}")
    for path, node in node_by_path.items():
        expected_ids = by_page.get(path, [])
        if _node_has_field(node, "clause_ids"):
            raw_ids = _node_field(node, "clause_ids")
            if raw_ids is None:
                node_ids: list[str] = []
            elif isinstance(raw_ids, (list, tuple)):
                node_ids = [str(cid) for cid in raw_ids]
            else:
                raise ValueError(f"node {path!r} clause_ids must be a list or tuple")
            if node_ids != expected_ids:
                raise ValueError(f"node {path!r} clause_ids diverge from allocation by_page")
        if _node_has_field(node, "clause_count"):
            raw_count = _node_field(node, "clause_count")
            if isinstance(raw_count, bool) or not isinstance(raw_count, int):
                raise ValueError(f"node {path!r} clause_count must be an integer, got {raw_count!r}")
            if raw_count != len(expected_ids):
                raise ValueError(
                    f"node {path!r} clause_count {raw_count} diverges from allocation by_page count {len(expected_ids)}"
                )


def allocation_preview_summary(plan: Any) -> dict[str, Any]:
    """Compute the allocation preview summary from a ``SolvedPlan``, ``TreePreview``, or plan mapping (AC3)."""
    if isinstance(plan, Mapping):
        nodes = list(plan.get("nodes") or [])
        alloc = plan.get("allocation")
        if not alloc:
            alloc = plan.get("plan_allocation")
        if alloc is None:
            alloc = {}
    else:
        nodes = list(getattr(plan, "nodes", None) or [])
        alloc = getattr(plan, "allocation", None)
        if not alloc:
            alloc = getattr(plan, "plan_allocation", None)
        if alloc is None:
            alloc = {}
    if not isinstance(alloc, Mapping):
        raise ValueError("plan allocation must be a mapping")

    raw_by_page = alloc.get("by_page") or {}
    if not isinstance(raw_by_page, Mapping):
        raise ValueError("plan allocation 'by_page' must be a mapping")

    normalized_by_page: dict[str, list[str]] = {}
    for path, cids in sorted(raw_by_page.items()):
        if isinstance(cids, (str, bytes)) or not isinstance(cids, Sequence):
            raise ValueError(f"plan allocation by_page[{path!r}] must be a sequence of clause ids")
        normalized_by_page[str(path)] = [str(cid) for cid in cids]

    if nodes:
        _validate_nodes_against_by_page(nodes, normalized_by_page)

    per_page = {path: len(cids) for path, cids in normalized_by_page.items()}
    owned = {cid for cids in normalized_by_page.values() for cid in cids}
    raw_total = alloc.get("total_clauses")
    if raw_total is None:
        raw_total = alloc.get("clause_count")
    if raw_total is None:
        total_clauses = len(owned)
    else:
        if isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0:
            raise ValueError(f"plan allocation total_clauses/clause_count must be a non-negative integer, got {raw_total!r}")
        total_clauses = raw_total
    unallocated_list = list(alloc.get("unallocated") or [])
    by_category = {str(k): int(v) for k, v in sorted((alloc.get("by_category") or {}).items())}
    overflow_pages = [
        str(p["path"]) if isinstance(p, Mapping) and "path" in p else str(p)
        for p in (alloc.get("overflow_pages") or [])
    ]

    return {
        "pages": len(nodes),
        "total_clauses": total_clauses,
        "allocated_clauses": len(owned),
        "unallocated": len(unallocated_list),
        "per_page": per_page,
        "by_category": by_category,
        "overflow_pages": overflow_pages,
    }


def digest_with_allocation(base_digest: str, allocation: Mapping[str, Any]) -> str:
    """Bind ``allocation`` into the solved plan digest when clauses were allocated (SPEC_14 S14.5)."""
    if not allocation:
        return base_digest
    payload = {
        "base_digest": base_digest,
        "by_page": allocation.get("by_page") or {},
        "unallocated": allocation.get("unallocated") or [],
        "overflow_pages": allocation.get("overflow_pages") or [],
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


if False:  # pragma: no cover
    CATEGORY_PAGE_CLASSES: dict[str, tuple[str, ...]]
    ASYNC_API_FORMS: frozenset[str]
    MAX_ITEMS_PER_PAGE: int
    REPLICATION_CAP_FLOOR: int
    REPLICATION_CAP_RATIO: float


def __getattr__(name: str) -> Any:
    if name == "CATEGORY_PAGE_CLASSES":
        return category_page_classes()
    if name == "ASYNC_API_FORMS":
        restrictions = _runtime_policy().get("clause_form_restrictions") or {}
        return frozenset(restrictions["integration_event"]["api_contract"])
    if name == "MAX_ITEMS_PER_PAGE":
        return setting("clauses_per_page")
    if name == "REPLICATION_CAP_FLOOR":
        return setting("replication_cap_floor")
    if name == "REPLICATION_CAP_RATIO":
        return setting("replication_cap_ratio")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "CATEGORY_PAGE_CLASSES",
    "ASYNC_API_FORMS",
    "MAX_ITEMS_PER_PAGE",
    "REPLICATION_CAP_FLOOR",
    "REPLICATION_CAP_RATIO",
    "allocate_clauses_to_plan",
    "allocation_preview_summary",
    "digest_with_allocation",
    "overflow_page_path",
    "page_accepts_category",
    "replication_cap_for",
]
