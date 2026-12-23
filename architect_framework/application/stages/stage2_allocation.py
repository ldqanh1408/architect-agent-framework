"""Stage 2 v4 clause allocation & overflow rebalancing, envelope selection, and DTG-04 owner checks (SPEC_14 S14.5, SPEC_03 S03.2/S03.3)."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Mapping, Sequence

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

ALLOCATION_SCHEMA_VERSION = "aaf-plan-allocation/v1"


def replication_cap(page_count: int, *, min_cap: int | None = None, ratio: float | None = None) -> int:
    """Maximum pages that may replicate one clause: ``max(3, ceil(0.05 * pages))`` (SPEC_14 S14.5)."""
    if type(page_count) is not int or page_count < 0:
        raise ValueError(f"page_count must be a non-negative integer, got {page_count!r}")
    floor = setting("replication_cap_floor") if min_cap is None else min_cap
    rate = setting("replication_cap_ratio") if ratio is None else ratio
    return max(floor, math.ceil(rate * page_count)) if page_count else 0


def _norm_path(path: str) -> str:
    return str(path or "").replace("\\", "/")


def _is_index_node(node: Mapping[str, Any]) -> bool:
    if node.get("overflow_of"):
        return False
    page_class = str(node.get("page_class") or "").strip().lower()
    if page_class == "index":
        return True
    stem = Path(_norm_path(str(node.get("path") or ""))).stem.lower()
    return stem == "index"


def _overflow_path(base_path: str, part_num: int) -> str:
    norm = _norm_path(base_path)
    if norm.endswith(".md"):
        return f"{norm[:-3]}-part-{part_num:02d}.md"
    return f"{norm}-part-{part_num:02d}"


def slot_lookup_path(node: Mapping[str, Any] | None, rel_path: str | None = None) -> str | None:
    """Return ``overflow_of`` only for valid sibling ``-part-NN`` (>=02) overflow pages; else exact page path."""
    page_path = rel_path or (str(node["path"]) if isinstance(node, Mapping) and node.get("path") is not None else None)
    if not page_path or not isinstance(node, Mapping):
        return page_path
    raw_base = node.get("overflow_of")
    if not isinstance(raw_base, str) or not raw_base.strip() or raw_base != raw_base.strip():
        return page_path
    base, page = _norm_path(raw_base), _norm_path(page_path)
    base_p, page_p = PurePosixPath(base), PurePosixPath(page)
    if ".." in base_p.parts or ".." in page_p.parts or not base_p.stem:
        return page_path
    if base_p.parent != page_p.parent or base_p.suffix != page_p.suffix:
        return page_path
    if (m := re.fullmatch(rf"{re.escape(base_p.stem)}-part-([0-9]{{2,}})", page_p.stem)) and int(m.group(1)) >= 2:
        return base
    return page_path


def _make_overflow_node(
    base_node: Mapping[str, Any],
    used_paths: set[str],
    initial_cids: list[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    origin_path = _norm_path(str(base_node.get("overflow_of") or base_node["path"]))
    part_num = 2
    candidate_path = _overflow_path(origin_path, part_num)
    while candidate_path in used_paths:
        part_num += 1
        candidate_path = _overflow_path(origin_path, part_num)
    used_paths.add(candidate_path)
    shard = {
        **base_node,
        "path": candidate_path,
        "overflow_of": origin_path,
        "overflow_part": part_num,
        "_cids": list(initial_cids),
    }
    shard.pop("clause_ids", None)
    shard.pop("source_ids", None)
    meta = {"path": candidate_path, "overflow_of": origin_path, "part": part_num}
    return shard, meta


def _collect_clauses(
    clauses: Sequence[Mapping[str, Any]],
    nodes: Sequence[Mapping[str, Any]],
) -> tuple[list[str], dict[str, str]]:
    ordered: list[str] = []
    seen: set[str] = set()
    clause_ctx: dict[str, str] = {}
    for clause in clauses:
        if not isinstance(clause, Mapping):
            continue
        cid = str(clause.get("clause_id") or "").strip()
        if not cid:
            continue
        ctx = str(clause.get("context_slug") or "").strip()
        if cid not in seen:
            seen.add(cid)
            ordered.append(cid)
            clause_ctx[cid] = ctx
    for nd in nodes:
        raw = nd.get("clause_ids") if isinstance(nd.get("clause_ids"), (list, tuple)) else nd.get("source_ids")
        if not isinstance(raw, (list, tuple)):
            continue
        nd_ctx = str(nd.get("context") or "").strip()
        for item in raw:
            cid = str(item or "").strip()
            if cid and cid not in seen:
                seen.add(cid)
                ordered.append(cid)
                clause_ctx[cid] = nd_ctx
    return ordered, clause_ctx


def _enforce_replication_cap(work_nodes: list[dict[str, Any]], max_rep: int) -> None:
    id_to_holders: dict[str, list[dict[str, Any]]] = {}
    for nd in work_nodes:
        for cid in nd["_cids"]:
            id_to_holders.setdefault(cid, []).append(nd)

    for cid, holders in id_to_holders.items():
        if len(holders) <= max_rep:
            continue
        holders_sorted = sorted(
            holders,
            key=lambda nd: (_is_index_node(nd), len(nd["_cids"]), _norm_path(nd["path"])),
            reverse=True,
        )
        need_remove = len(holders) - max_rep
        removed = 0
        for nd in holders_sorted:
            if removed >= need_remove:
                break
            if len(nd["_cids"]) > 1 and cid in nd["_cids"]:
                nd["_cids"].remove(cid)
                removed += 1
        if removed < need_remove:
            for nd in holders_sorted:
                if removed >= need_remove:
                    break
                if cid in nd["_cids"]:
                    nd["_cids"].remove(cid)
                    removed += 1


def _enforce_page_cap(
    work_nodes: list[dict[str, Any]],
    used_paths: set[str],
    overflow_pages: list[dict[str, Any]],
    max_per_page: int,
) -> None:
    for nd in list(work_nodes):
        sids = list(nd["_cids"])
        if len(sids) <= max_per_page:
            continue
        counts: dict[str, int] = {}
        for other in work_nodes:
            for s in other["_cids"]:
                counts[s] = counts.get(s, 0) + 1
        kept: list[str] = []
        overflow: list[str] = []
        for s in sids:
            if len(kept) < max_per_page:
                if counts.get(s, 0) > 1 and len(sids) - len(overflow) > max_per_page:
                    overflow.append(s)
                    counts[s] -= 1
                else:
                    kept.append(s)
            else:
                overflow.append(s)
        nd["_cids"] = kept
        nd_ctx = str(nd.get("context") or "").strip()
        for ov_cid in overflow:
            if any(ov_cid in other["_cids"] for other in work_nodes):
                continue
            candidates = [
                other
                for other in work_nodes
                if not _is_index_node(other)
                and str(other.get("context") or "").strip() == nd_ctx
                and len(other["_cids"]) < max_per_page
            ]
            if candidates:
                best = min(candidates, key=lambda x: (len(x["_cids"]), _norm_path(x["path"])))
                best["_cids"].append(ov_cid)
            else:
                shard, meta = _make_overflow_node(nd, used_paths, [ov_cid])
                work_nodes.append(shard)
                overflow_pages.append(meta)


def _rescue_unallocated(
    work_nodes: list[dict[str, Any]],
    clause_ids_all: list[str],
    clause_ctx: Mapping[str, str],
    used_paths: set[str],
    overflow_pages: list[dict[str, Any]],
    max_per_page: int,
) -> None:
    covered = {cid for nd in work_nodes for cid in nd["_cids"]}
    for cid in clause_ids_all:
        if cid in covered:
            continue
        c_ctx = clause_ctx.get(cid, "")
        same_ctx_open = [
            nd
            for nd in work_nodes
            if not _is_index_node(nd)
            and str(nd.get("context") or "").strip() == c_ctx
            and len(nd["_cids"]) < max_per_page
        ]
        if same_ctx_open:
            best = min(same_ctx_open, key=lambda x: (len(x["_cids"]), _norm_path(x["path"])))
            best["_cids"].append(cid)
            covered.add(cid)
            continue
        same_ctx_any = [nd for nd in work_nodes if str(nd.get("context") or "").strip() == c_ctx]
        if same_ctx_any:
            shard, meta = _make_overflow_node(same_ctx_any[-1], used_paths, [cid])
            work_nodes.append(shard)
            overflow_pages.append(meta)
            covered.add(cid)
            continue
        any_open = [nd for nd in work_nodes if not _is_index_node(nd) and len(nd["_cids"]) < max_per_page]
        if not any_open:
            any_open = [nd for nd in work_nodes if len(nd["_cids"]) < max_per_page]
        if any_open:
            best = min(any_open, key=lambda x: (len(x["_cids"]), _norm_path(x["path"])))
            best["_cids"].append(cid)
        else:
            non_idx = [nd for nd in work_nodes if not _is_index_node(nd)]
            base = non_idx[0] if non_idx else work_nodes[0]
            shard, meta = _make_overflow_node(base, used_paths, [cid])
            work_nodes.append(shard)
            overflow_pages.append(meta)
        covered.add(cid)


def rebalance_allocations(
    nodes: Sequence[Mapping[str, Any]],
    clauses: Sequence[Mapping[str, Any]],
    *,
    max_per_page: int | None = None,
    min_replication_cap: int | None = None,
    replication_ratio: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run v4 clause rebalance after exact per-context assignment (SPEC_14 S14.5, SPEC_03 S03.2).

    Enforces <= ``max_per_page`` clauses per page (spilling to ``-part-NN`` pages of the same slot),
    enforces the replication cap ``max(3, ceil(0.05 * pages))``, fixes the v5 no-context bug so a
    no-context page receives only no-context clauses, and never drops a clause when >=1 page exists.
    """
    resolved_max = setting("clauses_per_page") if max_per_page is None else max_per_page
    clause_ids_all, clause_ctx = _collect_clauses(clauses, nodes)
    if not nodes:
        return [], {
            "schema_version": ALLOCATION_SCHEMA_VERSION,
            "max_clauses_per_page": resolved_max,
            "replication_cap": replication_cap(0, min_cap=min_replication_cap, ratio=replication_ratio),
            "page_count": 0,
            "clause_count": len(clause_ids_all),
            "unallocated_count": len(clause_ids_all),
            "unallocated": list(clause_ids_all),
            "by_page": {},
            "by_clause": {},
            "overflow_pages": [],
        }

    work_nodes: list[dict[str, Any]] = []
    for raw_nd in nodes:
        nd = dict(raw_nd)
        nd["path"] = _norm_path(str(nd["path"]))
        pre = nd.get("clause_ids") if isinstance(nd.get("clause_ids"), (list, tuple)) else nd.get("source_ids")
        if isinstance(pre, (list, tuple)):
            nd["_cids"] = list(dict.fromkeys(str(c).strip() for c in pre if str(c or "").strip()))
        else:
            nd_ctx = str(nd.get("context") or "").strip()
            nd["_cids"] = [cid for cid in clause_ids_all if clause_ctx.get(cid, "") == nd_ctx]
        work_nodes.append(nd)

    used_paths = {nd["path"] for nd in work_nodes}
    overflow_pages: list[dict[str, Any]] = []

    initial_cap = replication_cap(len(work_nodes), min_cap=min_replication_cap, ratio=replication_ratio)
    _enforce_replication_cap(work_nodes, initial_cap)
    _enforce_page_cap(work_nodes, used_paths, overflow_pages, resolved_max)
    _rescue_unallocated(work_nodes, clause_ids_all, clause_ctx, used_paths, overflow_pages, resolved_max)

    by_page: dict[str, list[str]] = {}
    by_clause: dict[str, list[str]] = {}
    out_nodes: list[dict[str, Any]] = []
    for nd in work_nodes:
        cids = list(nd.pop("_cids"))
        nd["clause_ids"] = cids
        nd["clause_count"] = len(cids)
        out_nodes.append(nd)
        path = nd["path"]
        by_page[path] = cids
        for cid in cids:
            by_clause.setdefault(cid, []).append(path)

    unallocated = [cid for cid in clause_ids_all if not by_clause.get(cid)]
    final_cap = replication_cap(len(out_nodes), min_cap=min_replication_cap, ratio=replication_ratio)
    allocation = {
        "schema_version": ALLOCATION_SCHEMA_VERSION,
        "max_clauses_per_page": resolved_max,
        "replication_cap": final_cap,
        "page_count": len(out_nodes),
        "clause_count": len(clause_ids_all),
        "unallocated_count": len(unallocated),
        "unallocated": unallocated,
        "by_page": {p: by_page[p] for p in sorted(by_page)},
        "by_clause": {c: sorted(by_clause[c]) for c in sorted(by_clause)},
        "overflow_pages": sorted(overflow_pages, key=lambda item: (item["overflow_of"], item["part"])),
    }
    return out_nodes, allocation


def write_plan_allocation(workspace_root: Path | str, allocation: Mapping[str, Any]) -> Path:
    """Single writer persisting canonical ``plan_allocation`` JSON under the workspace layout (S14.5, S02.1)."""
    target = layout_for(workspace_root).path("plan_allocation")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(dict(allocation), indent=2, sort_keys=True) + "\n")
    return target


def load_plan_allocation(workspace_root: Path | str) -> dict[str, Any] | None:
    """Fail-closed reader for ``plan_allocation``; returns ``None`` only when the file does not exist."""
    target = layout_for(workspace_root).path("plan_allocation")
    if target.is_symlink():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{target.name} must not be a symlink")
    if not target.exists():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{target.name} is unreadable or corrupt: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("by_page"), dict) or not isinstance(data.get("by_clause"), dict):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{target.name} is missing required by_page/by_clause maps")
    for field in ("by_page", "by_clause"):
        for key, items in data[field].items():
            if not isinstance(key, str) or not isinstance(items, list) or not all(isinstance(v, str) for v in items):
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"{target.name} {field}[{key!r}] must be a list of strings")
    return data


def select_envelope_clauses(
    node: Mapping[str, Any],
    clauses: Iterable[Mapping[str, Any]],
    *,
    budget: int,
    spent: int,
    estimate_tokens: Callable[[str], int],
    owned_clause_ids: Sequence[str] | None = None,
    reference_clauses: Iterable[Mapping[str, Any]] = (),
) -> tuple[list[dict[str, Any]], int, int]:
    """Select envelope sources honoring S14.5 ownership, pointer fallback over budget, and exact context matching."""
    explicit_owned: list[str] | None = None
    if owned_clause_ids is not None:
        explicit_owned = [str(cid) for cid in owned_clause_ids if cid]
    elif "clause_ids" in node and isinstance(node.get("clause_ids"), (list, tuple, set)):
        explicit_owned = [str(cid) for cid in node["clause_ids"] if cid]

    sources: list[dict[str, Any]] = []
    omitted = 0
    if explicit_owned is not None:
        clause_map = {str(c["clause_id"]): c for c in clauses if isinstance(c, Mapping) and c.get("clause_id")}
        seen: set[str] = set()
        for cid in explicit_owned:
            if cid in seen:
                continue
            seen.add(cid)
            clause = clause_map.get(cid)
            if clause is None:
                sources.append({"clause_id": cid, "pointer": True})
                continue
            entry = {k: clause[k] for k in ("clause_id", "context_slug", "summary", "source_unit_ids") if k in clause}
            cost = estimate_tokens(str(entry))
            if spent + cost <= budget:
                sources.append(entry)
                spent += cost
            else:
                sources.append({"clause_id": cid, "pointer": True})
        for ref in reference_clauses:
            if not isinstance(ref, Mapping):
                continue
            ref_id = str(ref.get("clause_id") or "")
            if ref_id and ref_id in seen:
                continue
            entry = {k: ref[k] for k in ("clause_id", "context_slug", "summary", "source_unit_ids") if k in ref}
            cost = estimate_tokens(str(entry))
            if spent + cost > budget:
                omitted += 1
                continue
            sources.append(entry)
            spent += cost
        return sources, spent, omitted

    ctx_slug = str(node.get("context") or "").strip()
    for clause in clauses:
        if not isinstance(clause, Mapping):
            continue
        if str(clause.get("context_slug") or "").strip() != ctx_slug:
            continue  # S14.5: exact context match; a no-context page gets only no-context clauses
        entry = {k: clause[k] for k in ("clause_id", "context_slug", "summary", "source_unit_ids") if k in clause}
        cost = estimate_tokens(str(entry))
        if spent + cost > budget:
            omitted += 1
            continue
        sources.append(entry)
        spent += cost
    return sources, spent, omitted


def _owners_by_clause(
    allocation: Mapping[str, Any] | None,
    planned_map: Mapping[str, Mapping[str, Any]],
) -> dict[str, list[str]] | None:
    if isinstance(allocation, Mapping) and isinstance(allocation.get("by_clause"), Mapping):
        out: dict[str, list[str]] = {}
        for cid, pages in allocation["by_clause"].items():
            if not isinstance(cid, str) or not isinstance(pages, list) or not all(isinstance(p, str) for p in pages):
                return {"__invalid__": []}
            if cid:
                out[cid] = [_norm_path(p) for p in pages if p]
        return out
    if any(isinstance(nd.get("clause_ids"), list) for nd in planned_map.values() if isinstance(nd, Mapping)):
        inv: dict[str, list[str]] = {}
        for rel, nd in planned_map.items():
            if not isinstance(nd, Mapping):
                continue
            for cid in nd.get("clause_ids") or ():
                inv.setdefault(str(cid), []).append(_norm_path(rel))
        return inv
    return None


def clause_coverage_with_allocation(
    page_content_by_path: Mapping[str, str],
    clauses_list: Sequence[Mapping[str, Any]],
    allocation: Mapping[str, Any] | None,
    planned_map: Mapping[str, Mapping[str, Any]],
) -> tuple[list[str], list[str], list[str]]:
    """DTG-04 check verifying each clause is cited by at least one owner page (SPEC_14 S14.5)."""
    uncovered: list[str] = []
    pages_without_source_evidence: list[str] = []
    violations: list[str] = []
    owners_map = _owners_by_clause(allocation, planned_map)
    joined_text = "\n".join(page_content_by_path.values())

    for clause in clauses_list:
        cid = str(clause.get("clause_id") or "")
        summary = str(clause.get("summary", "")).strip()
        if not cid:
            continue
        if owners_map is not None:
            owners = owners_map.get(cid) or []
            if not owners:
                uncovered.append(cid)
                violations.append(f"DTG-04 Clause {cid} has no owner page in plan_allocation")
                continue
            cited_by_owner = bool(summary) and any(
                (content := page_content_by_path.get(owner)) is not None and cid in content and summary in content
                for owner in owners
            )
            if not cited_by_owner:
                uncovered.append(cid)
                violations.append(f"DTG-04 Clause {cid} is not cited by any owner page: {', '.join(owners)}")
        elif cid not in joined_text or not summary or summary not in joined_text:
            uncovered.append(cid)

    for rel, content in page_content_by_path.items():
        has_anchored_clause = any(
            str(clause.get("clause_id", "")) in content
            and str(clause.get("summary", "")).strip()
            and str(clause.get("summary", "")).strip() in content
            for clause in clauses_list
        )
        if not has_anchored_clause:
            pages_without_source_evidence.append(rel)
            violations.append(f"DTG-04 Page has no exact source-clause citation: {rel}")

    return uncovered, pages_without_source_evidence, violations


if False:  # pragma: no cover
    MAX_CLAUSES_PER_PAGE: int
    MIN_REPLICATION_CAP: int
    REPLICATION_CAP_RATIO: float


def __getattr__(name: str) -> Any:
    if name == "MAX_CLAUSES_PER_PAGE":
        return setting("clauses_per_page")
    if name == "MIN_REPLICATION_CAP":
        return setting("replication_cap_floor")
    if name == "REPLICATION_CAP_RATIO":
        return setting("replication_cap_ratio")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ALLOCATION_SCHEMA_VERSION", "MAX_CLAUSES_PER_PAGE", "MIN_REPLICATION_CAP", "REPLICATION_CAP_RATIO",
    "clause_coverage_with_allocation", "load_plan_allocation", "rebalance_allocations", "replication_cap",
    "select_envelope_clauses", "slot_lookup_path", "write_plan_allocation",
]
