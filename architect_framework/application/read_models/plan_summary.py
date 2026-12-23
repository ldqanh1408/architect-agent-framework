"""Plan work counts (pages, jobs, waves) and plain-language summaries for depth choice and APPROVAL (SPEC_03 S03.0, SPEC_18 S18.3)."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.dispatch_strategy import harness_descriptor, max_parallel as descriptor_max_parallel
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import AafError

def _load_page_class_labels() -> tuple[dict[str, str], dict[str, str]]:
    from architect_framework.domain.ports.contract_port import load_contract  # noqa: PLC0415

    catalog = load_contract("page-classes")
    class_labels: dict[str, str] = {}
    form_labels: dict[str, str] = {}
    for cname, spec in ((catalog or {}).get("page_classes") or {}).items():
        if not isinstance(spec, Mapping):
            continue
        lbl = spec.get("label")
        if isinstance(lbl, str) and lbl.strip():
            class_labels[str(cname)] = lbl.strip()
        for fid, fspec in (spec.get("forms") or {}).items():
            if isinstance(fspec, Mapping):
                flbl = fspec.get("label")
                if isinstance(flbl, str) and flbl.strip():
                    form_labels[str(fid)] = flbl.strip()
    return class_labels, form_labels


def plain_class_group_label(page_class: str) -> str:
    """Return a plain-language plural group label for a page class (SPEC_18 S18.5-1)."""
    key = str(page_class or "").strip()
    class_labels, _ = _load_page_class_labels()
    if key in class_labels:
        return class_labels[key]
    return f"{key.replace('_', ' ')} pages" if key else "pages"


def plain_form_label(form_id: str) -> str:
    """Return a plain-language display label for an executable contract form (SPEC_21 S21.3)."""
    key = str(form_id or "").strip()
    _, form_labels = _load_page_class_labels()
    if key in form_labels:
        return form_labels[key]
    return key.replace("_", " ")


def format_forms_summary_line(forms_summary: Mapping[str, Any]) -> str:
    """Render grouped forms and assumed-form count into one S21.3 / S18.5-1 summary line."""
    segments: list[str] = []
    for group in forms_summary.get("groups") or ():
        if not isinstance(group, Mapping):
            continue
        label = str(group.get("label") or "").strip()
        items = [
            f"{int(item['count'])} {item['label']}"
            for item in (group.get("forms") or ())
            if isinstance(item, Mapping) and int(item.get("count") or 0) > 0
        ]
        if label and items:
            segments.append(f"{label}: {', '.join(items)}")
    assumed = int(forms_summary.get("assumed_count") or 0)
    if assumed == 1:
        segments.append("1 form assumed")
    elif assumed > 1:
        segments.append(f"{assumed} forms assumed")
    return " · ".join(segments)


def summarize_plan_forms(nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Group planned page forms by class and collect assumed forms (SPEC_21 S21.3)."""
    by_class: dict[str, Counter[str]] = {}
    assumed_pages: list[dict[str, str]] = []
    by_source: Counter[str] = Counter()

    for node in nodes:
        if not isinstance(node, Mapping):
            continue
        form_id = str(node.get("form") or "").strip()
        if not form_id:
            continue
        page_class = str(node.get("page_class") or "").strip()
        by_class.setdefault(page_class, Counter())[form_id] += 1
        source = str(node.get("form_source") or "").strip()
        if source:
            by_source[source] += 1
        if bool(node.get("form_assumption")):
            assumed_pages.append(
                {
                    "path": str(node.get("path") or ""),
                    "title": str(node.get("title") or ""),
                    "page_class": page_class,
                    "form": form_id,
                    "form_label": plain_form_label(form_id),
                }
            )

    groups: list[dict[str, Any]] = []
    for page_class in sorted(by_class, key=lambda c: (plain_class_group_label(c).lower(), c)):
        counts = by_class[page_class]
        entries = [
            {"form": fid, "label": plain_form_label(fid), "count": count}
            for fid, count in sorted(counts.items(), key=lambda kv: (-kv[1], plain_form_label(kv[0]).lower(), kv[0]))
        ]
        groups.append(
            {
                "page_class": page_class,
                "label": plain_class_group_label(page_class),
                "total": sum(counts.values()),
                "forms": entries,
            }
        )

    result: dict[str, Any] = {
        "groups": groups,
        "assumed_count": len(assumed_pages),
        "assumed_pages": assumed_pages,
        "by_source": dict(sorted(by_source.items())),
    }
    result["line"] = format_forms_summary_line(result)
    return result


def _noun(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def _deferred_for_graph(skipped: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "path": str(s["path"]),
            "owner": str(s.get("source") or s.get("owner") or ""),
            "reason": str(s.get("reason") or ""),
        }
        for s in skipped
        if isinstance(s, Mapping) and s.get("path") and "left to the Stage 3 workers" in str(s.get("reason") or "")
    ]


def _resolve_wave_rules(contracts_repo: Any | None, wave_rules: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if isinstance(wave_rules, Mapping):
        return wave_rules
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    fsm = repo.load("pipeline-fsm")
    return ((fsm.get("dispatch") or {}).get("wave") or {}).get("task_graph") or {}


def _read_harness_profile(hp: Path) -> tuple[str | None, Mapping[str, Any] | None]:
    if not hp.is_file():
        return None, None
    try:
        doc = json.loads(hp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"harness profile unreadable: {exc}") from exc
    if not isinstance(doc, Mapping):
        raise ValueError("harness profile malformed")
    persisted = doc.get("harness")
    harness = persisted.strip() if isinstance(persisted, str) and persisted.strip() else None
    desc = doc.get("descriptor")
    embedded = desc if isinstance(desc, Mapping) and isinstance(desc.get("dispatch_strategy"), Mapping) else None
    return harness, embedded


def _resolve_max_parallel(
    workspace_root: Path | str | None,
    harness_id: str | None,
    explicit_max_parallel: int | None,
    *,
    contracts_repo: Any | None = None,
) -> int:
    from architect_framework.application.runtime_defaults import setting as runtime_setting  # noqa: PLC0415

    default_batch = int(runtime_setting("max_pages_per_batch"))
    if explicit_max_parallel is not None:
        return int(explicit_max_parallel)
    effective_harness = harness_id
    profile_descriptor: Mapping[str, Any] | None = None
    if effective_harness is None and workspace_root is not None:
        try:
            layout = (
                WorkspaceLayout(workspace_root, contracts_repo.load("workspace-layout"))
                if contracts_repo is not None
                else layout_for(workspace_root)
            )
        except RuntimeError:
            return 1
        effective_harness, profile_descriptor = _read_harness_profile(layout.path("harness_profile"))
    try:
        _, descriptor = harness_descriptor(effective_harness, workspace_root)
        resolved = descriptor_max_parallel(descriptor)
        return default_batch if resolved is None else resolved
    except (RuntimeError, AafError, OSError, ValueError):
        if profile_descriptor is not None:
            resolved = descriptor_max_parallel(profile_descriptor)
            return default_batch if resolved is None else resolved
        return 1


def count_plan_work(
    nodes: Sequence[Mapping[str, Any]],
    skipped: Sequence[Mapping[str, Any]] = (),
    *,
    derived: Mapping[str, Any] | None = None,
    contracts_repo: Any | None = None,
    wave_rules: Mapping[str, Any] | None = None,
    workspace_root: Path | str | None = None,
    harness_id: str | None = None,
    max_parallel: int | None = None,
) -> dict[str, int]:
    """Compute exact `{pages, jobs, waves}` for a plan using the Stage 3 task-graph and wave rules (0 writes)."""
    from architect_framework.application.stages.stage3_graph import build_task_graph, plan_waves
    from architect_framework.application.stages.stage3_page_structure import is_non_prose_node

    node_list = [dict(n) for n in nodes if isinstance(n, Mapping) and n.get("path")]
    prose_pages = [p for p in node_list if not is_non_prose_node(p, derived)]
    if not prose_pages:
        return {"pages": len(node_list), "jobs": 0, "waves": 0}
    rules = _resolve_wave_rules(contracts_repo, wave_rules)
    parallel = _resolve_max_parallel(workspace_root, harness_id, max_parallel, contracts_repo=contracts_repo)
    graph = build_task_graph(prose_pages, _deferred_for_graph(skipped), rules)
    batches = plan_waves(graph, parallel, rules)
    non_empty = [b for b in batches if b.get("pages")]
    jobs = sum(int(b.get("page_count") or len(b.get("pages") or ())) for b in non_empty)
    return {"pages": len(node_list), "jobs": jobs, "waves": len(non_empty)}


def format_depth_detail(pages: int, jobs: int) -> str:
    """Plain-language option detail for the Stage 0 depth SELECTION (SPEC_03 S03.0, SPEC_18 S18.4)."""
    return f"{_noun(int(pages), 'page', 'pages')}, {_noun(int(jobs), 'job', 'jobs')}"


def enrich_plan_totals(
    plan: dict[str, Any],
    preview: Mapping[str, Any],
    *,
    workspace_root: Path | str | None = None,
    wave_rules: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Ensure `plan['totals']` carries `pages`, `sections`, `jobs`, and `waves`."""
    totals = dict(plan.get("totals") or {})
    raw_totals = preview.get("totals") if isinstance(preview.get("totals"), Mapping) else {}
    if raw_totals.get("jobs") is not None and raw_totals.get("waves") is not None:
        totals["jobs"] = int(raw_totals["jobs"])
        totals["waves"] = int(raw_totals["waves"])
    else:
        counts = count_plan_work(
            preview.get("nodes") or (),
            preview.get("skipped") or (),
            wave_rules=wave_rules,
            workspace_root=workspace_root,
        )
        totals["jobs"] = counts["jobs"]
        totals["waves"] = counts["waves"]
    return {**plan, "totals": totals}


def format_plan_summary_sentence(plan: Mapping[str, Any]) -> str:
    """Plain-language APPROVAL summary naming pages, sections, jobs, waves, folders, variants, and decisions (SPEC_18 S18.3)."""
    totals = plan["totals"]
    metrics = [
        _noun(int(totals["pages"]), "page", "pages"),
        _noun(int(totals["sections"]), "section", "sections"),
    ]
    if totals.get("jobs") is not None:
        metrics.append(_noun(int(totals["jobs"]), "job", "jobs"))
    if totals.get("waves") is not None:
        metrics.append(_noun(int(totals["waves"]), "wave", "waves"))
    folders = ", ".join(f"{f['folder']} ({f['pages']})" for f in plan.get("by_folder") or ())
    parts = [f"Plan: {', '.join(metrics)}" + (f" across {folders}." if folders else ".")]
    forms = plan.get("forms") if isinstance(plan.get("forms"), Mapping) else None
    forms_line = str((forms or {}).get("line") or (format_forms_summary_line(forms) if forms else ""))
    if forms_line:
        parts.append(f"Forms: {forms_line}.")
    variant_folders = [f for v in plan.get("variants") or () for f in v.get("folders") or ()]
    if variant_folders:
        parts.append(f"Variants: {', '.join(variant_folders)}.")
    if plan.get("deferred"):
        parts.append(f"Deferred: {len(plan['deferred'])}.")
    if plan.get("unknowns"):
        parts.append(f"Open unknowns: {len(plan['unknowns'])}.")
    if plan.get("decisions_taken"):
        parts.append(
            "Decisions taken for you: "
            + "; ".join(f"{d['what']} -> {d['choice']} (by {d['decided_by']})" for d in plan["decisions_taken"])
            + "."
        )
    return " ".join(parts)


def build_plan_summary(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Build the S18.3 / S21.3 plain-language APPROVAL plan summary passing S18.5-1."""
    totals = plan.get("totals") if isinstance(plan.get("totals"), Mapping) else {}
    by_folder = list(plan.get("by_folder") or ())
    pages = list(plan.get("pages") or ())
    forms = plan.get("forms") if isinstance(plan.get("forms"), Mapping) else summarize_plan_forms(pages)
    variants = list(plan.get("variants") or ())
    deferred = list(plan.get("deferred") or ())
    unknowns = list(plan.get("unknowns") or ())
    decisions_taken = list(plan.get("decisions_taken") or ())
    reject_hint = str(plan.get("reject_hint") or "Choose reject with a reason to change it.")
    total_pages = int(totals.get("pages") if totals.get("pages") is not None else len(pages))
    total_sections = int(totals.get("sections") or 0)
    normalized_totals: dict[str, Any] = {"pages": total_pages, "sections": total_sections}
    if totals.get("jobs") is not None:
        normalized_totals["jobs"] = int(totals["jobs"])
    if totals.get("waves") is not None:
        normalized_totals["waves"] = int(totals["waves"])
    normalized_plan = {
        "totals": normalized_totals,
        "by_folder": by_folder,
        "forms": dict(forms),
        "variants": variants,
        "deferred": deferred,
        "unknowns": unknowns,
        "decisions_taken": decisions_taken,
    }
    return {
        **normalized_plan,
        "assumed_forms": list(forms.get("assumed_pages") or ()),
        "reject_hint": reject_hint,
        "summary_text": format_plan_summary_sentence(normalized_plan),
    }


__all__ = [
    "build_plan_summary",
    "count_plan_work",
    "enrich_plan_totals",
    "format_depth_detail",
    "format_forms_summary_line",
    "format_plan_summary_sentence",
    "plain_class_group_label",
    "plain_form_label",
    "summarize_plan_forms",
]
