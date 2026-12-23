"""Plan preview section aggregation, digest fields, and user_view plan projection (SPEC_03 S03.2, SPEC_04 S04.5, SPEC_10 S10.9, SPEC_18 S18.3/S18.5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

PREVIEW_SCHEMA_VERSION = "aaf-tree-preview/v1"

_TASK_DROP_REASONS = frozenset(
    {
        "level",
        "anti-trigger",
        "incompatible domain",
        "score <= 0",
        "omitted by human",
        "declares no required outputs",
    }
)

def _derive_dp_labels() -> dict[str, str]:
    from architect_framework.application import ports as app_ports  # noqa: PLC0415
    from architect_framework.application.dp_registry import V1_DECISION_POINTS, load_dp_contract  # noqa: PLC0415

    repo = app_ports.get_contract_repo()
    labels: dict[str, str] = {}
    for dp_id in V1_DECISION_POINTS:
        doc = load_dp_contract(repo, dp_id)
        slug = str(doc.get("slug") or dp_id).replace("_", " ").strip()
        labels[dp_id] = slug[:1].upper() + slug[1:] if slug else dp_id
    return labels


_WHO_DECIDED = {
    "deterministic": "rule",
    "rule": "rule",
    "rail_a": "Rail A",
    "rail_b": "Rail B",
    "default": "rule",
}


def node_title_for(path: str) -> str:
    """Return a plain-language page title derived from its output path."""
    stem = Path(path).stem.replace("-", " ").replace("_", " ").strip()
    return stem.title() if stem else "Overview"


def top_folder_of(path: str) -> str:
    """Return the top-level folder under architecture/ for a planned path."""
    from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

    prefix = default_document_prefix()
    norm = path.replace("\\", "/").lstrip("/")
    if norm.startswith(prefix):
        norm = norm[len(prefix) :]
    return norm.split("/", 1)[0] if "/" in norm else "root"


def frames_with_catalog_origins(
    raw_frames: Sequence[Mapping[str, Any]],
    catalog: Mapping[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """Merge winning leaf `origin_root` and `path` from `derived['catalog']` into frame metadata (SPEC_10 S10.8)."""
    frames: dict[str, dict[str, Any]] = {
        str(f["skill_id"]): dict(f) for f in raw_frames if isinstance(f, Mapping) and f.get("skill_id")
    }
    if not isinstance(catalog, Mapping):
        return frames
    for section, kind_dir, kind_name in (("domains", "domains", "domain"), ("task_families", "tasks", "task")):
        for group in catalog.get(section) or []:
            if not isinstance(group, Mapping):
                continue
            for leaf in group.get("leaves") or []:
                if not isinstance(leaf, Mapping):
                    continue
                sid = str(leaf.get("skill_id") or leaf.get("id") or "")
                if not sid:
                    continue
                origin_root = str(leaf.get("origin_root") or "")
                key = str(leaf.get("key") or "")
                existing = frames.get(sid)
                leaf_path = str(leaf.get("path") or "")
                if not leaf_path and origin_root and key:
                    subpath = key.split(":", 1)[1] if ":" in key else key
                    leaf_path = str(Path(origin_root) / kind_dir / subpath)
                elif not leaf_path and origin_root and existing and existing.get("rel_path"):
                    leaf_path = str(Path(origin_root) / str(existing["rel_path"]))
                merged = dict(existing) if existing is not None else {**leaf, "skill_id": sid, "kind": kind_name}
                if origin_root:
                    merged["origin_root"] = origin_root
                if leaf_path:
                    merged["path"] = leaf_path
                frames[sid] = merged
    return frames


def resolve_node_sections(
    entry: Mapping[str, Any],
    frames: Mapping[str, Mapping[str, Any]],
    resolver: Any,
    cache: dict[tuple[str, str, str], list[str]],
) -> list[str]:
    """Return ordered required H2 section headings for a planned node (SPEC_17 S17.3)."""
    if resolver is None:
        return []
    page_class = str(entry.get("page_class") or "")
    template = str(entry.get("template") or "")
    owner_skill = str(entry.get("owner_skill") or "")
    if not page_class and not template:
        return []
    key = (template, page_class, owner_skill)
    if key in cache:
        return list(cache[key])
    frame = frames.get(owner_skill) or {}
    slot = {"template": template, "page_class": page_class, "path": str(entry.get("path") or "")}
    headings = list(
        resolver.headings_for_slot(
            slot,
            leaf_folder=frame.get("path"),
            skill_root=frame.get("origin_root"),
        )
    )
    cache[key] = headings
    return list(headings)


def summarize_folders(nodes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate planned page counts, section counts, and first titles per top-level folder."""
    buckets: dict[str, dict[str, Any]] = {}
    for node in nodes:
        path = str(node.get("path") or "")
        folder = top_folder_of(path)
        bucket = buckets.setdefault(
            folder,
            {"folder": folder, "pages": 0, "sections": 0, "first_titles": []},
        )
        bucket["pages"] += 1
        bucket["sections"] += int(node.get("section_count") or len(node.get("sections") or ()))
        title = str(node.get("title") or node_title_for(path))
        if len(bucket["first_titles"]) < 3 and title not in bucket["first_titles"]:
            bucket["first_titles"].append(title)
    return list(buckets.values())


def _is_deferred_skip(entry: Mapping[str, Any]) -> bool:
    reason = str(entry.get("reason") or "")
    return bool(entry.get("path")) and (
        "left to the Stage 3 workers" in reason or "not a document page" in reason
    )


def _is_task_drop(entry: Mapping[str, Any], task_ids: set[str]) -> bool:
    src = str(entry.get("source") or "")
    reason = str(entry.get("reason") or "")
    if not src or _is_deferred_skip(entry) or reason.startswith("when:"):
        return False
    if "outside the tree" in reason or "not used in 1.0.0" in reason:
        return True
    if src not in task_ids:
        return False
    return reason in _TASK_DROP_REASONS or reason.startswith(("frame fault:", "selected skill has no valid frame"))


def summarize_preview_sections(
    nodes: Sequence[Mapping[str, Any]],
    skipped: Sequence[Mapping[str, Any]],
    decisions: Sequence[Mapping[str, Any]],
    passport: Mapping[str, Any] | None,
    variants: Mapping[str, Any],
    frames: Mapping[str, Mapping[str, Any]],
    selected_skills: Sequence[str],
    *,
    work_counts: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Build all S03.2 / S04.5 / S10.9 preview sections from solved plan inputs and outputs."""
    by_folder = summarize_folders(nodes)
    total_pages = len(nodes)
    total_sections = sum(int(n.get("section_count") or 0) for n in nodes)

    deferred = [
        {"path": str(s["path"]), "source": str(s.get("source") or ""), "reason": str(s.get("reason") or "")}
        for s in skipped
        if isinstance(s, Mapping) and _is_deferred_skip(s)
    ]

    task_pages: dict[str, list[str]] = {}
    for node in nodes:
        if node.get("kind") == "task":
            task_pages.setdefault(str(node.get("owner_skill") or ""), []).append(str(node.get("path") or ""))
    dp_task_rail: dict[str, str] = {}
    for dec in decisions or ():
        if isinstance(dec, Mapping) and str(dec.get("dp_id") or "") == "DP-TASK" and str(dec.get("status") or "") == "DECIDED":
            rail_label = str(dec.get("rail") or "rule")
            for tid in dec.get("tasks") or ():
                tid_str = str(tid)
                if tid_str:
                    task_pages.setdefault(tid_str, [])
                    dp_task_rail[tid_str] = rail_label
    selected_tasks = [
        {
            "skill_id": skill_id,
            "pages": pages,
            "reason": (
                f"selected via DP-TASK ({dp_task_rail[skill_id]})"
                if skill_id in dp_task_rail
                else "selected by task rules or human decision"
            ),
        }
        for skill_id, pages in sorted(task_pages.items())
    ]

    task_ids = {str(sid) for sid, f in frames.items() if f.get("kind") == "task"}
    dropped_tasks: list[dict[str, str]] = []
    seen_drops: set[tuple[str, str]] = set()
    for s in skipped:
        if not isinstance(s, Mapping) or not _is_task_drop(s, task_ids):
            continue
        sid = str(s.get("source") or "")
        reason = str(s.get("reason") or "")
        if sid and (sid, reason) not in seen_drops:
            seen_drops.add((sid, reason))
            dropped_tasks.append({"skill_id": sid, "reason": reason})

    selected_set = set(selected_skills)
    primary_skill = str((passport or {}).get("primary") or "")
    skill_roles = {
        str(skill["skill_id"]): str(skill["role"])
        for skill in (passport or {}).get("skills") or []
        if isinstance(skill, Mapping) and skill.get("skill_id") and skill.get("role")
    }
    alternatives: list[dict[str, Any]] = []
    candidates = (passport or {}).get("candidates") or []
    if isinstance(candidates, Sequence) and not isinstance(candidates, (str, bytes)):
        for cand in candidates:
            if not isinstance(cand, Mapping) or not cand.get("skill_id"):
                continue
            sid = str(cand["skill_id"])
            alternatives.append(
                {
                    "skill_id": sid,
                    "score": cand.get("score"),
                    "selected": sid in selected_set,
                    "reason": "primary" if sid == primary_skill else str(cand.get("role") or skill_roles.get(sid) or "alternative candidate"),
                }
            )
    if not alternatives:
        for skill in (passport or {}).get("skills") or []:
            if not isinstance(skill, Mapping) or not skill.get("skill_id"):
                continue
            sid = str(skill["skill_id"])
            alternatives.append(
                {
                    "skill_id": sid,
                    "score": skill.get("rank"),
                    "selected": sid in selected_set,
                    "reason": str(skill.get("role") or ("primary" if sid == primary_skill else "supporting")),
                }
            )

    assumptions: list[dict[str, Any]] = [
        dict(a) for a in ((passport or {}).get("assumptions") or []) if isinstance(a, Mapping)
    ]
    for vkey, vinfo in sorted(variants.items()):
        if isinstance(vinfo, Mapping) and vinfo.get("assumption"):
            vals = [str(v) for v in vinfo.get("values") or []]
            assumptions.append(
                {
                    "id": f"variant:{vkey}",
                    "subject": str(vkey),
                    "values": vals,
                    "summary": f"Defaulted {vkey} variant to {', '.join(vals)}",
                    "recorded_by": "variant_default",
                }
            )

    unresolved: list[dict[str, Any]] = [
        dict(u)
        for u in ((passport or {}).get("unknowns") or [])
        if isinstance(u, Mapping) and not u.get("resolved")
    ]
    for dec in decisions:
        if isinstance(dec, Mapping) and dec.get("status") != "DECIDED":
            unresolved.append(
                {
                    "kind": "decision",
                    "dp_id": str(dec.get("dp_id") or ""),
                    "status": str(dec.get("status") or ""),
                    "reason": "; ".join(str(r) for r in dec.get("reasons") or []) or "decision pending",
                }
            )

    totals_payload: dict[str, Any] = {"pages": total_pages, "sections": total_sections, "by_folder": by_folder}
    if isinstance(work_counts, Mapping):
        if work_counts.get("jobs") is not None:
            totals_payload["jobs"] = int(work_counts["jobs"])
        if work_counts.get("waves") is not None:
            totals_payload["waves"] = int(work_counts["waves"])
    return {
        "totals": totals_payload,
        "deferred": deferred,
        "alternatives": alternatives,
        "selected_tasks": selected_tasks,
        "dropped_tasks": dropped_tasks,
        "assumptions": assumptions,
        "unresolved": unresolved,
    }


def _decisions_taken_for_user(
    layout: Any,
    passport: Mapping[str, Any] | None,
    preview: Mapping[str, Any],
) -> list[dict[str, str]]:
    """Collect decisions taken automatically (rule, Rail A, Rail B) without exposing DP ids (SPEC_18 S18.3/S18.5)."""
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    dp_labels = _derive_dp_labels()

    def add(dp_id: str, choice: str, rail_or_source: str) -> None:
        decided_by = _WHO_DECIDED.get(rail_or_source)
        if not decided_by or not choice:
            return
        what = dp_labels.get(dp_id, "Architecture decision")
        key = (what, choice)
        if key not in seen:
            seen.add(key)
            records.append({"what": what, "choice": choice, "decided_by": decided_by})

    for dec in (passport or {}).get("decisions") or []:
        if isinstance(dec, Mapping) and dec.get("verified") is True:
            add(str(dec.get("decision_point") or "DP-01"), str(dec.get("choice") or ""), str(dec.get("rail") or dec.get("origin") or ""))

    if not records and isinstance((passport or {}).get("decision"), Mapping):
        d = (passport or {})["decision"]
        if d.get("verified") is True:
            add("DP-01", str((passport or {}).get("primary") or d.get("choice") or ""), str(d.get("rail") or "rule"))

    decisions_dir = layout.path("decisions_dir")
    if decisions_dir.is_dir():
        for path in sorted(decisions_dir.glob("*.json")):
            try:
                rec = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ValueError(f"decision record unreadable: {path.name}") from exc
            if isinstance(rec, Mapping) and rec.get("status") == "DECIDED":
                choice = str(rec.get("choice") or ", ".join(str(c) for c in rec.get("choices") or []))
                add(str(rec.get("dp_id") or path.stem), choice, str(rec.get("decision_source") or rec.get("rail") or ""))

    for dec in preview.get("decisions") or []:
        if isinstance(dec, Mapping) and dec.get("status") == "DECIDED":
            choice = str(dec.get("choice") or ", ".join(str(c) for c in dec.get("tasks") or []))
            add(str(dec.get("dp_id") or ""), choice, str(dec.get("decision_source") or dec.get("rail") or ""))

    return records


def _variant_entries(nodes: Sequence[Mapping[str, Any]], variants: Mapping[str, Any]) -> list[dict[str, Any]]:
    variant_folders: dict[str, list[str]] = {}
    for node in nodes:
        v = node.get("variant")
        if v:
            from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

            out_prefix = default_document_prefix()
            path = str(node.get("path") or "").replace("\\", "/")
            if path.startswith(out_prefix):
                path = path[len(out_prefix) :]
            parent = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
            variant_folders.setdefault(str(v), [])
            if parent and parent not in variant_folders[str(v)]:
                variant_folders[str(v)].append(parent)
    out: list[dict[str, Any]] = []
    for key, info in sorted(variants.items()):
        if not isinstance(info, Mapping):
            continue
        vals = [str(v) for v in info.get("values") or []]
        folders = [f for val in vals for f in variant_folders.get(val, [f"{val}/"])]
        out.append({"key": str(key), "values": vals, "folders": folders, "assumption": bool(info.get("assumption"))})
    return out


def build_user_plan_view(
    layout: Any,
    preview: Mapping[str, Any],
    passport: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Build the S18.3/S18.5-3 `user_view.plan` summary + full `pages[]` from `.aaf/tree-preview.json`."""
    raw_nodes = [n for n in preview.get("nodes") or [] if isinstance(n, Mapping)]
    totals = preview.get("totals") if isinstance(preview.get("totals"), Mapping) else {}
    by_folder = list(totals.get("by_folder") or summarize_folders(raw_nodes))
    total_pages = int(totals.get("pages") if totals.get("pages") is not None else len(raw_nodes))
    total_sections = int(
        totals.get("sections")
        if totals.get("sections") is not None
        else sum(int(n.get("section_count") or len(n.get("sections") or ())) for n in raw_nodes)
    )
    deferred = [
        {"path": str(d.get("path") or ""), "reason": str(d.get("reason") or "")}
        for d in (preview.get("deferred") or [])
        if isinstance(d, Mapping) and d.get("path")
    ]
    unknowns = [
        {
            "subject": str(u.get("subject") or ""),
            "question": str(u.get("question") or ""),
            "reason": str(u.get("reason") or ""),
        }
        for u in (preview.get("unresolved") or [])
        if isinstance(u, Mapping) and u.get("kind") != "decision" and not u.get("resolved")
    ]
    pages = [
        {
            "path": str(n.get("path") or ""),
            "title": str(n.get("title") or node_title_for(str(n.get("path") or ""))),
            "folder": top_folder_of(str(n.get("path") or "")),
            "page_class": str(n.get("page_class") or ""),
            "sections": int(n.get("section_count") or len(n.get("sections") or ())),
            "obligation": str(n.get("obligation") or ""),
            **({"variant": str(n["variant"])} if n.get("variant") is not None else {}),
            **({"form": str(n["form"])} if n.get("form") else {}),
            **({"form_source": str(n["form_source"])} if n.get("form_source") else {}),
            **({"form_assumption": bool(n["form_assumption"])} if n.get("form") else {}),
            "assumption": bool(n.get("assumption") or n.get("form_assumption")),
        }
        for n in raw_nodes
    ]
    from architect_framework.application.read_models.plan_summary import summarize_plan_forms

    forms_summary = summarize_plan_forms(raw_nodes)
    variants = _variant_entries(raw_nodes, preview.get("variants") if isinstance(preview.get("variants"), Mapping) else {})
    decisions_taken = _decisions_taken_for_user(layout, passport, preview)
    plan_totals: dict[str, Any] = {"pages": total_pages, "sections": total_sections}
    if totals.get("jobs") is not None:
        plan_totals["jobs"] = int(totals["jobs"])
    if totals.get("waves") is not None:
        plan_totals["waves"] = int(totals["waves"])
    return {
        "totals": plan_totals,
        "by_folder": by_folder,
        "forms": forms_summary,
        "variants": variants,
        "deferred": deferred,
        "unknowns": unknowns,
        "decisions_taken": decisions_taken,
        "reject_hint": "Choose reject with a reason to change it.",
        "pages": pages,
    }


def __getattr__(name: str) -> Any:
    if name == "_DP_LABELS":
        return _derive_dp_labels()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "PREVIEW_SCHEMA_VERSION",
    "build_user_plan_view",
    "frames_with_catalog_origins",
    "node_title_for",
    "resolve_node_sections",
    "summarize_folders",
    "summarize_preview_sections",
    "top_folder_of",
]
