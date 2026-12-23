"""Stage 2 plan solver (task M3-02): the document plan is composed from contracts and facts, never from code.

Inputs, all data: the selected skill frames (frame projection: slots, owner, required outputs), the global workspace
skeleton, the role tokens of the agent team, the contexts and the Stage 1 ledger modules.

* A selected domain frame contributes its ``workspace-template.yml`` slots under the root its contract owns, once
  per context (``{submodule}``); ``repeat: per_module`` repeats a slot per ledger module of that context.
* The skeleton contributes the slots of its bands whose level the plan reaches; ``per_context`` repeats per context.
* ``when`` is a condition of ``domain.conditions``; the facts are the module count, the evidence tokens of the
  context's modules and the plan level.
* Selected tasks contribute pages from their required outputs.

What cannot be decided from the facts is listed in ``skipped`` with its reason instead of being guessed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.stages.stage2_clause_alloc import (
    allocate_clauses_to_plan, allocation_preview_summary, digest_with_allocation,
)
from architect_framework.domain.conditions import ConditionError, PlanFacts, evaluate_condition
from architect_framework.application.stages.stage2_derived_plan import (
    build_derived_frames, compute_plan_digest, derived_catalog_digest, domain_wave_for, expand_slot_variants, frame_inputs, record_variant_path, slot_template, solve_skeleton,
)
from architect_framework.application.workspace_layout import (
    default_document_prefix,
    is_document_page,
    domains_band_prefix,
    layout_for,
)
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.frame_constants import LEVELS, UNIVERSAL_INPUTS
from architect_framework.domain.ports.contract_port import load_contract

_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z_0-9-]*)\}")
_OUTPUT_ROOT = "<output_root>/"


def _dp_task_policy() -> tuple[int, int, frozenset[str]]:
    """Load selection_policy from contracts/dp/DP-TASK.yml."""
    dp = app_ports.get_contract_repo().load_file("dp/DP-TASK.yml")
    policy = (dp or {}).get("selection_policy") if isinstance(dp, Mapping) else None
    if not isinstance(policy, Mapping):
        raise ValueError("DP-TASK.yml must declare selection_policy")
    ignored = frozenset(str(t).strip().lower() for t in (policy.get("ignored_trigger_terms") or ()) if str(t).strip())
    return max(1, int(policy["minimum_evidence_kinds"])), max(1, int(policy["minimum_margin"])), ignored


@dataclass(frozen=True)
class PlanInputs:
    """Everything the solver reads, already loaded."""

    frames: Sequence[Mapping[str, Any]]
    skeleton: Mapping[str, Any]
    role_tokens: Mapping[str, str]
    selected_skills: Sequence[str]
    contexts: Sequence[str]
    ledger_modules: Mapping[str, Mapping[str, Any]]
    level: str
    workspace_root: Path | str | None = None
    variants: Mapping[str, Any] | None = None
    catalog_digest: str | None = None
    clauses: Sequence[Mapping[str, Any]] = ()
    run_flags: frozenset[str] = frozenset()


@dataclass
class SolvedPlan:
    nodes: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    variants: dict[str, Any] = field(default_factory=dict)
    catalog_digest: str = ""
    digest: str = ""
    allocation: dict[str, Any] = field(default_factory=dict)


def _fill(template: str, values: Mapping[str, str]) -> str | None:
    """``template`` with its placeholders filled, or ``None`` when one has no value."""
    missing = [name for name in _PLACEHOLDER.findall(template) if name not in values]
    if missing:
        return None
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)


def _modules_of(inputs: PlanInputs, context: str) -> list[str]:
    own = sorted(name for name, mod in inputs.ledger_modules.items() if mod.get("context_slug") == context)
    return own or [context]


def _evidence_of(inputs: PlanInputs, contexts: Iterable[str]) -> frozenset[str]:
    from architect_framework.application.evidence_vocabulary import EMITTED_EVIDENCE_KINDS  # noqa: PLC0415

    wanted = set(contexts)
    tokens: set[str] = set()
    for mod in inputs.ledger_modules.values():
        if mod.get("context_slug") in wanted:
            tokens.update(str(t) for t in mod.get("evidence_tokens") or [])
    if tokens & EMITTED_EVIDENCE_KINDS:
        tokens.add("domain_fact")
    tokens.update(str(flag) for flag in inputs.run_flags if flag)
    return frozenset(tokens)


def _holds(when: Any, facts: PlanFacts) -> bool:
    return evaluate_condition(str(when if when is not None else "always"), facts)


def _owns_root(frame: Mapping[str, Any]) -> str | None:
    owns = (frame.get("ownership") or {}).get("owns") or []
    if not owns:
        return None
    root = str(owns[0])
    root = root[len(_OUTPUT_ROOT) :] if root.startswith(_OUTPUT_ROOT) else root
    return root.removesuffix("**").rstrip("/") or None


def _active_domain_clusters(inputs: PlanInputs) -> set[str]:
    by_id = build_derived_frames(inputs)
    clusters: set[str] = set()
    for s in inputs.selected_skills:
        f = by_id.get(s)
        if f and f.get("kind") == "domain":
            cid = f.get("group_id") or f.get("cluster_id")
            if cid:
                clusters.add(str(cid))
    return clusters


def _is_inside_tree_band(path: str, skeleton: Mapping[str, Any]) -> bool:
    global_cfg = skeleton.get("global") or {}
    raw_bands = global_cfg.get("bands") or []
    if isinstance(raw_bands, Mapping):
        raw_bands = list(raw_bands.values())
    prefixes = []
    allowed_paths: set[str] = set()
    for b in raw_bands:
        if isinstance(b, Mapping):
            bp = str(b.get("path", "")).strip("/")
            for ap in b.get("allowed_paths") or ():
                allowed_paths.add(str(ap).removeprefix("<output_root>/").lstrip("/"))
        else:
            bp = str(b).strip("/")
        if bp:
            prefixes.append(f"{default_document_prefix()}{bp}/")
    clean = path.removeprefix("<output_root>/").lstrip("/")
    return any(clean.startswith(p) for p in prefixes) or clean in allowed_paths


def _declared_directory(path: str, skeleton: Mapping[str, Any]) -> str | None:
    """Find the directory parameter declared by a repeated tree slot at this path."""
    if "{" not in path:
        return None
    derived = skeleton.get("global") or {}
    bands = derived.get("bands") or load_contract("document-tree")["bands"]
    parent = path.removeprefix(default_document_prefix()).rpartition("/")[0]
    for band in bands:
        if not isinstance(band, Mapping):
            continue
        for slot in band.get("slots") or ():
            if not slot.get("cardinality"):
                continue
            rel = str(slot["path"]).removeprefix(default_document_prefix())
            if not slot.get("band"):
                rel = str(band.get("path", "")) + rel
            if rel.rpartition("/")[0] != parent:
                continue
            match = _PLACEHOLDER.fullmatch(parent.rsplit("/", 1)[-1])
            if match:
                return match.group(1)
    return None


def resolve_slot_path(raw_path: str, inputs: PlanInputs | None = None, context: str = "core", run_id: str = "run-default") -> str:
    ctx = inputs.contexts[0] if (inputs and inputs.contexts) else context
    values = {"submodule": ctx, "context": ctx, "run-id": run_id}
    resolved = _fill(raw_path, values)
    if resolved is not None:
        return resolved
    # Only legacy lookups without planning inputs may match a flattened path.
    if inputs is None and (key := _declared_directory(raw_path, {})):
        shortened = raw_path.replace("/{" + key + "}/", "/")
        return _fill(shortened, values) or shortened
    return raw_path


def _task_variants(output: Mapping[str, Any], inputs: PlanInputs, plan: SolvedPlan) -> list[dict[str, Any]]:
    path = str(output.get("path") or "")
    if _fill(path, {"context": "", "submodule": "", "run-id": ""}) is None and "{variant}" not in path:
        key = _declared_directory(path, inputs.skeleton)
        if key:
            output = {
                **output,
                "path": path.replace("{" + key + "}", "{variant}"),
                "variant_key": str(output.get("variant_key") or key),
            }
    expanded = expand_slot_variants(output, inputs, plan.variants)
    if not expanded:
        plan.skipped.append({"source": str(output.get("variant_key") or ""), "path": path, "reason": "no variant values"})
    return expanded


_resolve_task_path = resolve_slot_path


def _shared_domain_band_folders(skeleton: Mapping[str, Any]) -> set[str]:
    """Derive shared subfolder prefixes under the domains band (e.g. 00-overview) directly from the skeleton."""
    dom_prefix = domains_band_prefix()
    out_prefix = default_document_prefix()
    shared: set[str] = set()
    global_cfg = skeleton.get("global") if isinstance(skeleton, Mapping) else None
    for band in (global_cfg.get("bands") or []) if isinstance(global_cfg, Mapping) else ():
        if not isinstance(band, Mapping):
            continue
        for slot in band.get("slots") or ():
            if not isinstance(slot, Mapping):
                continue
            raw_p = str(slot.get("path") or "")
            full_p = raw_p if raw_p.startswith(out_prefix) else f"{out_prefix}{raw_p}"
            if full_p.startswith(dom_prefix):
                sub = full_p[len(dom_prefix):].strip("/")
                if "/" in sub:
                    folder = sub.split("/")[0]
                    if folder and "{" not in folder:
                        shared.add(folder)
    return shared


def _solve_task_frame(frame: Mapping[str, Any], inputs: PlanInputs, plan: SolvedPlan) -> None:
    skill = str(frame["skill_id"])
    outputs = frame.get("required_outputs") or []
    if not outputs:
        plan.skipped.append({"source": skill, "reason": "declares no required outputs"})
        return
    active_clusters = _active_domain_clusters(inputs)
    shared_folders = _shared_domain_band_folders(inputs.skeleton)
    dom_prefix = domains_band_prefix()
    task_inputs = frame_inputs(frame, inputs.skeleton)
    all_paths: dict[str, str] = {}
    variant_paths: set[str] = set()
    for raw_output in outputs:
        for output in _task_variants(raw_output, inputs, plan):
            raw_path = str(output.get("path", ""))
            refused = output.get("refused_slot") or frame.get("refused_slot")
            if not _is_inside_tree_band(raw_path, inputs.skeleton):
                reason = f"outside the tree: not used in 1.0.0: {refused}" if refused else "outside the tree: not used in 1.0.0"
                plan.skipped.append({"source": skill, "path": raw_path, "reason": reason})
                continue
            if raw_path.startswith(dom_prefix):
                sub = raw_path[len(dom_prefix):].strip("/")
                cluster = sub.split("/")[0]
                if not cluster.startswith("_") and cluster not in shared_folders and cluster not in active_clusters:
                    raise SchemaError(
                        "ERR-FRAME-INVALID",
                        f"task {skill} output path {raw_path} is outside active domains ({cluster} not active)",
                    )
            resolved_path = _resolve_task_path(raw_path, inputs)
            if _PLACEHOLDER.search(resolved_path):
                plan.skipped.append({"source": skill, "path": raw_path, "reason": "unresolved placeholder"})
                continue
            record_variant_path(resolved_path, skill, "variant" in output, all_paths, variant_paths)
            page_class = str(output.get("page_class") or "")
            if not page_class:
                plan.skipped.append(
                    {"source": skill, "path": raw_path, "reason": "no page class: not a document page"}
                )
                continue
            obligation = str(output.get("obligation") or "mandatory")
            node = _node(
                skill,
                resolved_path,
                page_class,
                obligation,
                "task",
                "",
                "task",
                wave=_wave_num(output.get("wave") or frame.get("wave") or 0),
                template=slot_template(output, page_class),
                inputs=task_inputs,
                variant=output.get("variant"),
                assumption=bool(output.get("assumption")),
            )
            _inherit_metadata(node, output)
            plan.nodes.append(node)


def _compatible_task_families_of(frame: Mapping[str, Any], inputs: PlanInputs) -> list[str]:
    compat = frame.get("compatible_task_families")
    if compat is not None:
        return list(compat)
    cat = inputs.skeleton.get("catalog") or {}
    for dom in cat.get("domains") or []:
        for leaf in dom.get("leaves") or []:
            if leaf.get("id") == frame.get("skill_id") and leaf.get("compatible_task_families") is not None:
                return list(leaf["compatible_task_families"])
    return []


def _compatible_domain_clusters_of(frame: Mapping[str, Any], inputs: PlanInputs) -> list[str]:
    compat = frame.get("compatible_domain_clusters")
    if compat is not None:
        return list(compat)
    cat = inputs.skeleton.get("catalog") or {}
    for fam in cat.get("task_families") or []:
        for leaf in fam.get("leaves") or []:
            if leaf.get("id") == frame.get("skill_id") and leaf.get("compatible_domain_clusters") is not None:
                return list(leaf["compatible_domain_clusters"])
    return []


_FAMILY_NUM_PREFIX_RE = re.compile(r"^\d+-")


def _task_evidence_digest(inputs: PlanInputs) -> dict[str, Any]:
    """Build a bounded, sanitized evidence digest for Rail A DP-TASK evaluation (zero raw code/txt bodies)."""
    digest: dict[str, Any] = {}
    if not inputs.workspace_root:
        return digest
    layout = layout_for(inputs.workspace_root)
    facts_path = layout.path("source_facts")
    if facts_path.is_file():
        try:
            raw = json.loads(facts_path.read_text(encoding="utf-8"))
            facts = raw.get("facts") if isinstance(raw, Mapping) else raw
            if isinstance(facts, list):
                goal = next(
                    (
                        str(f.get("value") or "").strip()[:500]
                        for f in facts
                        if isinstance(f, Mapping) and f.get("kind") == "goal" and str(f.get("value") or "").strip()
                    ),
                    "",
                )
                if goal:
                    digest["goal"] = goal
                for digest_key, kinds, limit in (
                    ("file_roles", ("role",), 15),
                    ("languages", ("language",), 15),
                    ("dependencies", ("dependency",), 30),
                    ("structural_objects", ("schema_object", "infra_resource", "module"), 25),
                    ("document_headings", ("heading", "section"), None),
                ):
                    seen: list[str] = []
                    for fact in facts:
                        if not isinstance(fact, Mapping) or fact.get("kind") not in kinds:
                            continue
                        val = str(fact.get("value") or "").strip()[:120]
                        if val and val not in seen:
                            seen.append(val)
                            if limit is not None and len(seen) >= limit:
                                break
                    if seen:
                        digest[digest_key] = seen
        except (OSError, ValueError):
            pass
    audit_path = layout.aaf_dir / "harvest-audit-report.json"
    if audit_path.is_file():
        try:
            audit_raw = json.loads(audit_path.read_text(encoding="utf-8"))
            verified_ev = [
                f"[{item.get('kind', 'evidence')}] {str(item.get('quote') or '').strip()[:240]}"
                for item in (audit_raw.get("verified_evidence") or [])
                if isinstance(item, Mapping) and str(item.get("quote") or "").strip()
            ]
            if verified_ev:
                digest["verified_evidence"] = verified_ev
        except (OSError, ValueError):
            pass
    return digest


def _task_upstream_domains(frame: Mapping[str, Any]) -> list[str]:
    """Extract declared upstream skill ids from a task contract's typed_handoffs.consumes."""
    th = frame.get("typed_handoffs")
    if not isinstance(th, Mapping):
        return []
    seen: list[str] = []
    for entry in th.get("consumes") or ():
        if not isinstance(entry, Mapping):
            continue
        for src in entry.get("from") or ():
            s = str(src or "").strip()
            if s and s not in seen:
                seen.append(s)
    return seen


def _task_option_label(frame: Mapping[str, Any], active_domain_ids: set[str]) -> str:
    """Build a concise contract-native option label from family, role, concerns, required_outputs, and active upstream handoffs."""
    parts: list[str] = []
    raw_fam = str(frame.get("family_id") or frame.get("group_id") or "").strip()
    fam = _FAMILY_NUM_PREFIX_RE.sub("", raw_fam).replace("-", " ").strip()
    if fam:
        parts.append(f"family: {fam}")
    role = str(frame.get("role") or "").strip()
    if role:
        parts.append(role)
    concerns = [str(c).strip() for c in (frame.get("concerns") or []) if str(c).strip()]
    if concerns:
        parts.append("concerns: " + ", ".join(concerns))
    deliverables = [
        Path(str(o.get("path") or "")).stem
        for o in (frame.get("required_outputs") or [])
        if isinstance(o, Mapping) and str(o.get("path") or "").strip()
    ]
    if deliverables:
        parts.append("deliverables: " + ", ".join(deliverables[:3]))
    upstream = sorted(src for src in _task_upstream_domains(frame) if src in active_domain_ids)
    if upstream:
        parts.append("upstream: " + ", ".join(upstream[:3]))
    return " | ".join(parts) or str(frame.get("skill_id") or "")


def _resolve_rail_a_tasks(
    inputs: PlanInputs,
    eligible_frames: Sequence[Mapping[str, Any]],
) -> tuple[list[str] | None, dict[str, float]]:
    """Score compatible task skills via live non-cassette Rail A (DP-TASK) in bounded dual-polarity System One batches."""
    if not inputs.workspace_root or not eligible_frames:
        return None, {}
    from architect_framework.application.decision_ladder import resolve_rail_a  # noqa: PLC0415
    from architect_framework.application.jev_gate import prepare_rail_a_call  # noqa: PLC0415
    from architect_framework.application.stages.evidence_digest import (  # noqa: PLC0415
        spec_excerpt_chunks_from_workspace,
    )
    from architect_framework.application.stages.prompt_isolation import isolate_rail_a_subject  # noqa: PLC0415
    from architect_framework.domain.jev_cassette import MAX_JEV_QUESTIONS_PER_REQUEST  # noqa: PLC0415

    gateway, is_cassette, _ = prepare_rail_a_call(inputs.workspace_root, "DP-TASK")
    if gateway is None or is_cassette:
        return None, {}

    dp = app_ports.get_contract_repo().load_file("dp/DP-TASK.yml") or {}
    min_conf = float(dp.get("min_confidence", 0.6))
    base_digest = _task_evidence_digest(inputs)
    spec_chunks = spec_excerpt_chunks_from_workspace(inputs.workspace_root)
    chunk_subjects = [
        isolate_rail_a_subject("DP-TASK", {**base_digest, "source_unit_excerpts": chunk})
        for chunk in spec_chunks
    ] or [isolate_rail_a_subject("DP-TASK", base_digest)]
    active_domain_ids = {str(s) for s in inputs.selected_skills}

    by_id = {str(f["skill_id"]): f for f in eligible_frames}
    by_family: dict[str, list[str]] = {}
    for tid, frame in sorted(by_id.items()):
        fid = str(frame.get("family_id") or frame.get("group_id") or "default")
        by_family.setdefault(fid, []).append(tid)

    # Dual-polarity DP-TASK sends 2 questions (need + exclusion) per candidate task, keeping
    # total questions per HTTP request <= MAX_JEV_QUESTIONS_PER_REQUEST (20).
    task_batch_size = max(1, MAX_JEV_QUESTIONS_PER_REQUEST // 2)

    candidate_ids = sorted(by_id.keys())
    any_succeeded = False
    scored: dict[str, float] = {}

    def _score_batch(subject: Any, batch_ids: list[str], *, retries_left: int = 1) -> None:
        nonlocal any_succeeded
        if not batch_ids:
            return
        batch_opts = [
            {"id": tid, "label": _task_option_label(by_id[tid], active_domain_ids)}
            for tid in batch_ids
        ]
        if len(batch_opts) == 1:
            batch_opts.append({"id": "abstain", "label": "None of the task candidates fit"})
        verified, fb = resolve_rail_a(
            inputs.workspace_root,
            "DP-TASK",
            subject,
            min_confidence=min_conf,
            pass_choice="",
            valid_choices=batch_ids,
            has_ranked_candidate=True,
            options=batch_opts,
            multi_label=True,
            dual_polarity=True,
        )
        if verified is None:
            if fb in ("abstain",):
                any_succeeded = True
                return
            if retries_left > 0:
                _score_batch(subject, batch_ids, retries_left=retries_left - 1)
                return
            if len(batch_ids) > 1:
                mid = len(batch_ids) // 2
                _score_batch(subject, batch_ids[:mid], retries_left=0)
                _score_batch(subject, batch_ids[mid:], retries_left=0)
            return
        any_succeeded = True
        b_scores: dict[str, float] = dict(verified.get("scores") or {})
        if b_scores:
            for tid, sc in b_scores.items():
                if tid in by_id:
                    scored[tid] = max(scored.get(tid, 0.0), float(sc))
        else:
            base_conf = float(verified.get("confidence") or min_conf)
            b_rank = list(verified.get("ranking") or [])
            b_choice = str(verified.get("choice") or "")
            if b_choice and b_choice not in b_rank:
                b_rank.insert(0, b_choice)
            for tid in b_rank:
                if tid in by_id:
                    scored[tid] = max(scored.get(tid, 0.0), base_conf)

    for subject in chunk_subjects:
        for idx in range(0, len(candidate_ids), task_batch_size):
            _score_batch(subject, candidate_ids[idx : idx + task_batch_size])

    if not any_succeeded:
        return None, {}
    selected = [tid for tid, sc in sorted(scored.items(), key=lambda pair: (-pair[1], pair[0])) if sc >= min_conf]
    return selected, scored


def _select_and_solve_tasks(
    inputs: PlanInputs, plan: SolvedPlan, by_id: Mapping[str, Mapping[str, Any]]
) -> None:
    # Any task leaf whose outputs fall outside every tree band is never a candidate
    # and is listed in the preview's dropped tasks as 'not used in 1.0.0' with its refused_slot reason (F-27).
    all_tasks = [f for f in by_id.values() if f.get("kind") == "task"]
    for frame in all_tasks:
        task_id = str(frame.get("skill_id", ""))
        outputs = frame.get("required_outputs") or []
        inside_band = bool(outputs) and all(
            _is_inside_tree_band(str(o.get("path", "")), inputs.skeleton) for o in outputs
        )
        if not inside_band:
            refused = next(
                (str(o.get("refused_slot")) for o in outputs if o.get("refused_slot")),
                frame.get("refused_slot"),
            )
            reason = (
                f"outside the tree: not used in 1.0.0: {refused}"
                if refused
                else "outside the tree: not used in 1.0.0"
            )
            if not any(s.get("source") == task_id for s in plan.skipped):
                plan.skipped.append({"source": task_id, "reason": reason})

    active_domains = [
        by_id[s] for s in inputs.selected_skills if s in by_id and by_id[s].get("kind") == "domain"
    ]
    if not active_domains:
        return
    active_domain_ids = {str(d.get("skill_id") or "") for d in active_domains}
    active_clusters = {
        str(d.get("group_id") or d.get("cluster_id") or "") for d in active_domains
    }
    active_clusters.discard("")
    shared_folders = _shared_domain_band_folders(inputs.skeleton)

    candidate_families: set[str] = set()
    for d in active_domains:
        candidate_families.update(_compatible_task_families_of(d, inputs))

    candidate_tasks = [
        f
        for f in by_id.values()
        if f.get("kind") == "task"
        and (
            f.get("group_id") in candidate_families
            or f.get("family_id") in candidate_families
            or any(c in active_clusters for c in _compatible_domain_clusters_of(f, inputs))
            or any(src in active_domain_ids for src in _task_upstream_domains(f))
        )
    ]
    candidate_tasks.sort(key=lambda f: str(f.get("skill_id", "")))

    filtered_candidates = []
    for frame in candidate_tasks:
        task_id = str(frame.get("skill_id", ""))
        if task_id in inputs.selected_skills:
            continue
        outputs = frame.get("required_outputs") or []

        # Outside tree check: already handled above
        inside_band = bool(outputs) and all(
            _is_inside_tree_band(str(o.get("path", "")), inputs.skeleton) for o in outputs
        )
        if not inside_band:
            continue

        # Compatible domain clusters
        compat_clusters = _compatible_domain_clusters_of(frame, inputs)
        if compat_clusters and not any(c in active_clusters for c in compat_clusters):
            plan.skipped.append({"source": task_id, "reason": "incompatible domain"})
            continue

        # Inactive domain output check
        dom_prefix = domains_band_prefix()
        out_prefix = default_document_prefix()
        incompat_output = False
        for o in outputs:
            p = str(o.get("path", ""))
            if p.startswith(dom_prefix):
                sub = p[len(dom_prefix):].strip("/")
                cl = sub.split("/")[0]
                if not cl.startswith("_") and cl not in shared_folders and cl not in active_clusters:
                    incompat_output = True
                    break
        if incompat_output:
            plan.skipped.append({"source": task_id, "reason": "incompatible domain"})
            continue

        # Level filter
        levels = list(inputs.skeleton.get("levels") or LEVELS)
        target_idx = (
            levels.index(inputs.level)
            if inputs.level in levels
            else LEVELS.index(inputs.level)
            if inputs.level in LEVELS
            else 0
        )
        kept_pages = 0
        for o in outputs:
            p = str(o.get("path", ""))
            if p.startswith(dom_prefix):
                kept_pages += 1
                continue
            found_level = None
            global_cfg = inputs.skeleton.get("global") or {}
            raw_bands = global_cfg.get("bands") or []
            for b in raw_bands:
                bpath = f"{out_prefix}{b.get('path', '')}" if b.get("path") else ""
                if bpath and p.startswith(bpath):
                    for s in b.get("slots") or []:
                        sp = (
                            f"{out_prefix}{s.get('path', '')}"
                            if not str(s.get("path", "")).startswith(out_prefix)
                            else str(s.get("path", ""))
                        )
                        if sp == p:
                            found_level = s.get("from_level")
                            break
                    if found_level is None:
                        found_level = b.get("from_level", "minimal")
                    break
            if found_level is None:
                found_level = "minimal"
            slot_idx = levels.index(found_level) if found_level in levels else 0
            if slot_idx <= target_idx:
                kept_pages += 1
        if kept_pages == 0:
            plan.skipped.append({"source": task_id, "reason": "level"})
            continue

        filtered_candidates.append(frame)

    # Rung 1 evidence tokens
    tokens: set[str] = set()
    for mod in inputs.ledger_modules.values():
        tokens.update(str(t).lower() for t in mod.get("evidence_tokens") or [])
        if mod.get("context_slug"):
            tokens.add(str(mod["context_slug"]).lower())
        for ep in mod.get("endpoints") or []:
            tokens.add("endpoint")
            tokens.add("endpoints")
            tokens.add("api")
            tokens.add("rest")
        for tbl in mod.get("tables") or []:
            tokens.add("table")
            tokens.add("tables")
            tokens.add("schema")
            tokens.add(str(tbl).lower())
        for anchor in mod.get("anchors") or []:
            f = str(anchor.get("file", "")).lower()
            if f:
                tokens.add(f)
                if "routes" in f or "api" in f:
                    tokens.add("api")
                    tokens.add("rest")
                if "models" in f or "schema" in f or "db" in f:
                    tokens.add("schema")
    for ctx in inputs.contexts:
        tokens.add(str(ctx).lower())
    for s in inputs.selected_skills:
        tokens.add(str(s).lower())

    min_evidence_kinds, min_margin, ignored_terms = _dp_task_policy()
    scored_selected = []
    undecided = []
    task_scores: dict[str, int] = {}
    task_evidence: dict[str, list[str]] = {}

    for frame in filtered_candidates:
        task_id = str(frame["skill_id"])
        triggers = frame.get("triggers") or []
        anti_triggers = list(frame.get("anti_triggers") or [])
        for nt in frame.get("negative_triggers") or []:
            if nt not in anti_triggers:
                anti_triggers.append(nt)
        raw_inputs_field = frame.get("inputs")
        req_inputs = (
            frame.get("required_inputs")
            or (raw_inputs_field.get("required") if isinstance(raw_inputs_field, Mapping) else raw_inputs_field)
            or []
        )

        anti_matches = []
        for a in anti_triggers:
            a_clean = str(a).strip().lower()
            if "*" in a_clean or "?" in a_clean:
                if any(fnmatchcase(tok, a_clean) for tok in tokens):
                    anti_matches.append(a)
            elif a_clean in tokens:
                anti_matches.append(a)
            elif "escapes" in a_clean and "escapes_output_root" in tokens:
                anti_matches.append(a)
            elif "missing" in a_clean and ("missing_authority" in tokens or "unauthorized" in tokens):
                anti_matches.append(a)

        trigger_matches = []
        for tr in triggers:
            t_clean = str(tr).strip().lower()
            if "*" in t_clean or "?" in t_clean:
                if any(fnmatchcase(tok, t_clean) for tok in tokens):
                    trigger_matches.append(tr)
            elif t_clean in tokens or task_id in tokens:
                trigger_matches.append(tr)
            else:
                words = [w for w in t_clean.split() if len(w) > 2 and w not in ignored_terms]
                if words and all(any(w == tok or w.startswith(tok) for tok in tokens) for w in words):
                    trigger_matches.append(tr)
                else:
                    tid_words = [w for w in task_id.split("-") if len(w) > 2 and w not in ignored_terms]
                    if tid_words and all(any(w == tok or w.startswith(tok) for tok in tokens) for w in tid_words):
                        trigger_matches.append(tr)

        req_matches = []
        for r in req_inputs:
            if isinstance(r, Mapping) and not r.get("required", True):
                continue
            r_str = str(r.get("name") or r.get("path") or r.get("id") or r if isinstance(r, Mapping) else r).lower()
            if r_str in UNIVERSAL_INPUTS or r_str in (
                "problem brief or scoped request",
                "authoritative source paths",
            ):
                continue
            if r_str in tokens or any(r_str in tok for tok in tokens):
                req_matches.append(r_str)

        anchored = list(dict.fromkeys(trigger_matches + req_matches))
        raw_score = len(trigger_matches) - 2 * len(anti_matches) + len(req_matches)
        task_scores[task_id] = raw_score
        task_evidence[task_id] = anchored

        if anti_matches:
            plan.skipped.append({"source": task_id, "reason": "anti-trigger"})
        elif raw_score >= min_margin and len(anchored) >= min_evidence_kinds:
            scored_selected.append(frame)
        elif raw_score <= 0 and not trigger_matches:
            plan.skipped.append({"source": task_id, "reason": "score <= 0"})
        else:
            undecided.append(frame)

    # Check DP-TASK record if already decided (e.g. previous Rail A or human selection)
    decided_tasks: set[str] | None = None
    decided_rail = "person"
    decided_scores: dict[str, float] = {}
    if inputs.workspace_root:
        dec_file = layout_for(inputs.workspace_root).path("decisions_dir") / "DP-TASK.json"
        if dec_file.is_file():
            try:
                rec = json.loads(dec_file.read_text(encoding="utf-8"))
                if rec.get("status") == "DECIDED":
                    decided_tasks = set(
                        rec.get("choices")
                        or (rec.get("choice") and [rec["choice"]])
                        or []
                    )
                    decided_rail = str(rec.get("rail") or rec.get("decision_source") or "person")
                    if isinstance(rec.get("scores"), Mapping):
                        decided_scores = {str(k): float(v) for k, v in rec["scores"].items() if isinstance(v, (int, float))}
            except (OSError, ValueError):
                decided_tasks = None

    # Rung 2 (Rail A DP-TASK): score all compatible non-anti-triggered task candidates via System One multi-label
    # when live non-cassette Rail A is active and no DP-TASK decision has been persisted yet.
    rail_a_task_scores: dict[str, float] = dict(decided_scores)
    if decided_tasks is None and inputs.workspace_root:
        anti_set = {str(s.get("source") or "") for s in plan.skipped if s.get("reason") == "anti-trigger"}
        det_ids = {str(f["skill_id"]) for f in scored_selected}
        rail_a_eligible = [
            f for f in filtered_candidates
            if str(f["skill_id"]) not in det_ids and str(f["skill_id"]) not in anti_set
        ]
        if rail_a_eligible:
            ra_selected, ra_scores = _resolve_rail_a_tasks(inputs, rail_a_eligible)
            if ra_selected is not None:
                rail_a_task_scores.update(ra_scores)
                ra_set = set(ra_selected)
                by_tid = {str(f["skill_id"]): f for f in rail_a_eligible}
                for tid in ra_selected:
                    if tid in by_tid and by_tid[tid] not in scored_selected:
                        scored_selected.append(by_tid[tid])
                # Remove Rail A selected tasks from undecided and stale "score <= 0" skip entries
                undecided = [f for f in undecided if str(f["skill_id"]) not in ra_set]
                plan.skipped = [
                    s for s in plan.skipped
                    if not (s.get("reason") == "score <= 0" and str(s.get("source") or "") in ra_set)
                ]
                # Remaining eligible tasks scored below DP-TASK min_confidence are settled as omitted by Rail A
                for f in list(undecided):
                    plan.skipped.append({"source": str(f["skill_id"]), "reason": "below DP-TASK threshold"})
                undecided = []
                decided_tasks = set(ra_selected)
                decided_rail = "rail_a"
                import hashlib
                from architect_framework.application.decision_ladder import write_decision_record  # noqa: PLC0415

                subject = hashlib.sha256(
                    json.dumps(sorted(str(f["skill_id"]) for f in rail_a_eligible), sort_keys=True).encode("utf-8")
                ).hexdigest()
                write_decision_record(
                    inputs.workspace_root,
                    "DP-TASK.json",
                    {
                        "schema_version": "aaf-decision-record/v1",
                        "dp_id": "DP-TASK",
                        "subject_sha256": subject,
                        "status": "DECIDED",
                        "rail": "rail_a",
                        "decision_source": "rail_a",
                        "choice": ra_selected[0] if ra_selected else "none",
                        "choices": list(ra_selected),
                        "scores": {k: round(v, 4) for k, v in sorted(ra_scores.items(), key=lambda p: (-p[1], p[0]))},
                    },
                    overwrite=True,
                )

    # Conflict check for duplicate output paths
    path_to_tasks: dict[str, list[Mapping[str, Any]]] = {}
    for frame in scored_selected:
        for o in frame.get("required_outputs") or []:
            p = _resolve_task_path(str(o.get("path", "")), inputs)
            path_to_tasks.setdefault(p, []).append(frame)

    conflicting_tasks: set[str] = set()
    superseded_tasks: set[str] = set()
    for p, task_list in path_to_tasks.items():
        if len(task_list) > 1:
            # If Rail A scores break the conflict strictly, keep the highest-scoring task; escalate exact ties.
            if rail_a_task_scores and all(str(t["skill_id"]) in rail_a_task_scores for t in task_list):
                ranked_t = sorted(
                    task_list,
                    key=lambda t: (-rail_a_task_scores[str(t["skill_id"])], str(t["skill_id"])),
                )
                top_score = rail_a_task_scores[str(ranked_t[0]["skill_id"])]
                tied_top = [t for t in ranked_t if rail_a_task_scores[str(t["skill_id"])] == top_score]
                if len(tied_top) == 1:
                    for loser in ranked_t[1:]:
                        superseded_tasks.add(str(loser["skill_id"]))
                    continue
            conflicting_tasks.update(str(t["skill_id"]) for t in task_list)

    final_selected = []
    for frame in scored_selected:
        tid = str(frame["skill_id"])
        if tid in superseded_tasks:
            plan.skipped.append({"source": tid, "reason": "output path conflict"})
        elif tid in conflicting_tasks:
            if frame not in undecided:
                undecided.append(frame)
        else:
            final_selected.append(frame)

    if decided_tasks is not None:
        final_ids = {str(f["skill_id"]) for f in final_selected}
        for frame in list(undecided):
            tid = str(frame["skill_id"])
            if tid in decided_tasks and tid not in final_ids:
                final_selected.append(frame)
                final_ids.add(tid)
            elif tid not in decided_tasks:
                plan.skipped.append({"source": tid, "reason": "omitted by human"})
        # Also include any previously persisted Rail A / human choices that weren't in Rung 1 scored_selected
        if decided_rail == "rail_a":
            by_tid_all = {str(f["skill_id"]): f for f in filtered_candidates}
            for tid in sorted(decided_tasks):
                if tid in by_tid_all and tid not in final_ids and tid not in superseded_tasks:
                    final_selected.append(by_tid_all[tid])
                    final_ids.add(tid)
        plan.decisions.append(
            {
                "dp_id": "DP-TASK",
                "status": "DECIDED",
                "rail": decided_rail,
                "tasks": [str(f["skill_id"]) for f in final_selected],
                "planes": [str(f["skill_id"]) for f in final_selected],
            }
        )
        undecided = []
    elif undecided:
        options = [
            {
                "key": str(t["skill_id"]),
                "option_id": str(t["skill_id"]),
                "label": str(t["skill_id"]),
                "detail": str(t.get("role") or ""),
                "score": task_scores.get(str(t["skill_id"]), 0),
                "evidence": task_evidence.get(str(t["skill_id"]), []),
            }
            for t in undecided
        ]
        q = {
            "type": "DP-TASK-CLARIFICATION",
            "id": "DP-TASK-CLARIFICATION",
            "decision_point": "DP-TASK",
            "prompt": "Select the task skills to include in the plan, or none to omit.",
            "select_many": True,
            "options": options,
            "why_asked": ["Task evidence does not settle whether to include these tasks."],
        }
        task_ids = [str(t["skill_id"]) for t in undecided]
        plan.decisions.append(
            {
                "dp_id": "DP-TASK",
                "status": "NEEDS_HUMAN",
                "tasks": task_ids,
                "planes": task_ids,
                "question": q,
            }
        )
        if inputs.workspace_root:
            import hashlib
            from architect_framework.application.decision_ladder import write_decision_record  # noqa: PLC0415

            subject = hashlib.sha256(json.dumps(task_ids, sort_keys=True).encode("utf-8")).hexdigest()
            write_decision_record(
                inputs.workspace_root,
                "DP-TASK.json",
                {
                    "schema_version": "aaf-decision-record/v1",
                    "dp_id": "DP-TASK",
                    "subject_sha256": subject,
                    "status": "ESCALATED_TO_HUMAN",
                    "candidates": options,
                    "reasons": ["Task evidence does not settle whether to include these tasks."],
                },
            )

    for frame in final_selected:
        _solve_isolated(frame, inputs, plan)


def _solve_frame(frame: Mapping[str, Any], inputs: PlanInputs, plan: SolvedPlan) -> None:
    skill = str(frame["skill_id"])
    if frame.get("kind") == "task":
        _solve_task_frame(frame, inputs, plan)
        return
    root = _owns_root(frame)
    workspace = frame.get("workspace") or {}
    if frame.get("kind") != "domain" or workspace.get("contribution") != "defined" or root is None:
        plan.skipped.append({"source": skill, "reason": "contributes no layout"})
        return
    dom_wave = _wave_num(frame.get("wave") or domain_wave_for(inputs.skeleton))
    dom_inputs = frame_inputs(frame, inputs.skeleton)
    for context in sorted(set(inputs.contexts)):
        modules = _modules_of(inputs, context)
        facts = PlanFacts(len(modules), _evidence_of(inputs, [context]), inputs.level)
        nodes: dict[str, dict[str, Any]] = {}
        all_paths: dict[str, str] = {}
        variant_paths: set[str] = set()
        blocked_by_when: set[str] = set()
        raw_slots = list(workspace.get("slots") or [])
        raw_modules = [m for m in (workspace.get("output_modules") or frame.get("output_modules") or []) if isinstance(m, Mapping)]
        modules_by_path: dict[str, Mapping[str, Any]] = {}
        for mod in raw_modules:
            mpath = str(mod.get("path") or "")
            if mpath:
                modules_by_path[mpath] = mod
        seen_slot_paths: set[str] = set()
        for slot in raw_slots:
            spath = str(slot.get("path") or "")
            seen_slot_paths.add(spath)
            merged_slot = {**modules_by_path[spath], **slot} if spath in modules_by_path else slot
            _solve_slot(skill, root, merged_slot, context, modules, facts, nodes, plan, inputs, dom_wave, dom_inputs, all_paths, variant_paths, blocked_paths=blocked_by_when)
        for mod in raw_modules:
            mpath = str(mod.get("path") or "")
            if mpath and mpath not in seen_slot_paths:
                _solve_slot(skill, root, mod, context, modules, facts, nodes, plan, inputs, dom_wave, dom_inputs, all_paths, variant_paths, blocked_paths=blocked_by_when)
        for output in frame.get("required_outputs") or []:
            path = _fill(str(output.get("path", "")), {"submodule": context})
            if path is None or path in blocked_by_when:
                continue
            out_pc = str(output.get("page_class", ""))
            node = nodes.setdefault(
                path,
                _node(
                    skill,
                    path,
                    "",
                    "mandatory",
                    "domain",
                    context,
                    "frame",
                    wave=dom_wave,
                    template=slot_template(output, out_pc),
                    inputs=dom_inputs,
                ),
            )
            node["page_class"] = node["page_class"] or out_pc
            node["template"] = node["template"] or slot_template(output, node["page_class"])
            _inherit_metadata(node, output)
        for path, node in sorted(nodes.items()):
            if not is_document_page(path):
                plan.skipped.append({"source": skill, "path": path, "reason": "non-Markdown artifact outside the document tree"})
            elif node["page_class"]:
                plan.nodes.append(node)
            else:
                plan.skipped.append(
                    {
                        "source": skill,
                        "path": path,
                        "reason": "no page class: not a document page; left to the Stage 3 workers",
                    }
                )


def _cause(frame: Mapping[str, Any] | None) -> str:
    """Why a selected skill has no usable frame: the catalog diagnostics, or that the catalog does not know it."""
    if frame is None:
        return "the skill is not in the frame catalog"
    messages = [
        str(d.get("message", "")).splitlines()[0] for d in frame.get("diagnostics") or [] if isinstance(d, Mapping)
    ]
    return "; ".join(m for m in messages if m) or "the frame contract is not valid"


def _solve_isolated(frame: Mapping[str, Any], inputs: PlanInputs, plan: SolvedPlan) -> None:
    """One frame that cannot be solved is reported and leaves the plan of the other frames alone."""
    kept = len(plan.nodes)
    try:
        _solve_frame(frame, inputs, plan)
    except SchemaError as exc:
        if exc.code in ("ERR-FRAME-INVALID", "ERR-VARIANT-CONFLICT"):
            raise
        del plan.nodes[kept:]
        plan.skipped.append(
            {
                "source": str(frame.get("skill_id", "")),
                "reason": "frame fault: the frame could not be solved",
                "cause": f"{type(exc).__name__}: {exc}",
            }
        )
    except Exception as exc:  # noqa: BLE001 - any fault of one frame must not abort the others; it is reported
        # justified: per-frame supervisor - one frame's fault must not abort the others, and the handler reports the exception type in `cause` so the failure stays visible
        del plan.nodes[kept:]
        plan.skipped.append(
            {
                "source": str(frame.get("skill_id", "")),
                "reason": "frame fault: the frame could not be solved",
                "cause": f"{type(exc).__name__}: {exc}",
            }
        )


def _solve_slot(
    skill: str,
    root: str,
    slot: Mapping[str, Any],
    context: str,
    modules: list[str],
    facts: PlanFacts,
    nodes: dict[str, dict[str, Any]],
    plan: SolvedPlan,
    inputs: PlanInputs,
    dom_wave: int,
    dom_inputs: list[str],
    all_paths: dict[str, str],
    variant_paths: set[str],
    *,
    blocked_paths: set[str] | None = None,
) -> None:
    relative = str(slot.get("path", ""))
    if slot.get("kind") == "folder" or relative.endswith("/"):
        return  # a folder exists because a page lives in it
    try:
        holds = _holds(slot.get("when"), facts)
    except ConditionError as exc:
        plan.skipped.append({"source": skill, "path": relative, "reason": f"invalid condition: {exc}"})
        return
    if not holds:
        plan.skipped.append({"source": skill, "path": relative, "reason": f"when: {slot.get('when')}"})
        if blocked_paths is not None:
            for module in modules if slot.get("repeat") == "per_module" else [None]:
                blocked = _fill(f"{root}/{relative}", {"submodule": context, **({"module": module} if module else {})})
                if blocked:
                    blocked_paths.add(blocked)
        return
    repeat = slot.get("repeat")
    if repeat not in (None, "per_module"):
        plan.skipped.append({"source": skill, "path": relative, "reason": f"repeat {repeat} has no fact source"})
        return
    for expanded in expand_slot_variants(slot, inputs, plan.variants):
        exp_rel = str(expanded.get("path", ""))
        for module in modules if repeat == "per_module" else [None]:
            values = {"submodule": context, **({"module": module} if module else {})}
            path = _fill(f"{root}/{exp_rel}", values)
            if path is None:
                plan.skipped.append({"source": skill, "path": exp_rel, "reason": "unresolved placeholder"})
                continue
            record_variant_path(path, skill, "variant" in expanded, all_paths, variant_paths)
            pc = str(expanded.get("page_class") or "")
            nodes[path] = _node(
                skill,
                path,
                pc,
                str(expanded.get("obligation", "")),
                "domain",
                context,
                "frame",
                module,
                wave=_wave_num(expanded.get("wave") or dom_wave),
                template=slot_template(expanded, pc),
                inputs=dom_inputs,
                variant=expanded.get("variant"),
                assumption=bool(expanded.get("assumption")),
            )
            _inherit_metadata(nodes[path], expanded)


def _inherit_metadata(node: dict[str, Any], descriptor: Mapping[str, Any]) -> None:
    """Carry validated descriptor values through, preserving solver fields and slot precedence."""
    for key, value in descriptor.items():
        # These are instructions consumed during selection and expansion.
        if key in {"when", "repeat", "variant_key", "variant_default", "variant", "assumption"}:
            continue
        if value is not None:
            node.setdefault(key, value)


def _node(
    owner: str,
    path: str,
    page_class: str,
    obligation: str,
    kind: str,
    context: str,
    source: str,
    module: str | None = None,
    *,
    wave: int = 0,
    template: str = "",
    inputs: Sequence[str] = (),
    variant: str | None = None,
    assumption: bool = False,
) -> dict[str, Any]:
    node: dict[str, Any] = {
        "path": path,
        "owner_skill": owner,
        "page_class": page_class,
        "obligation": obligation,
        "kind": kind,
        "wave": wave,
        "template": template,
        "inputs": list(inputs),
        "context": context,
        "module": module or "",
        "source": source,
    }
    if variant is not None:
        node["variant"] = str(variant)
    if assumption:
        node["assumption"] = True
    return node


def _wave_num(w: Any) -> int:
    if isinstance(w, int):
        return w
    s = str(w or "0").lstrip("wW")
    try:
        return int(s)
    except ValueError:
        return 0


def solve_plan(inputs: PlanInputs) -> SolvedPlan:
    """The deterministic plan: derived skeleton slots by wave and path, then active domains and selected tasks."""
    plan = SolvedPlan(catalog_digest=derived_catalog_digest(inputs))
    solve_skeleton(inputs, plan, levels_default=LEVELS, fill_fn=_fill, modules_of_fn=_modules_of, evidence_of_fn=_evidence_of, wave_num_fn=_wave_num, node_fn=_node)
    by_id = build_derived_frames(inputs)
    seen: set[str] = set()
    for skill in inputs.selected_skills:
        if skill in seen:
            continue
        seen.add(skill)
        frame = by_id.get(skill)
        if frame is None or (frame.get("availability") or {}).get("contract") != "VALID":
            plan.skipped.append({"source": skill, "reason": "selected skill has no valid frame", "cause": _cause(frame)})
            continue
        _solve_isolated(frame, inputs, plan)
    _select_and_solve_tasks(inputs, plan, by_id)
    unique: dict[str, dict[str, Any]] = {}
    for node in plan.nodes:
        unique.setdefault(node["path"], node)
    plan.nodes = list(unique.values())
    if inputs.clauses:
        alloc = allocate_clauses_to_plan(plan.nodes, inputs.clauses)
        plan.nodes = alloc["nodes"]
        plan.allocation = alloc
    plan.digest = digest_with_allocation(compute_plan_digest(plan, inputs), plan.allocation)
    return plan


if False:  # pragma: no cover
    CATEGORY_PAGE_CLASSES: dict[str, tuple[str, ...]]
    MAX_ITEMS_PER_PAGE: int


def __getattr__(name: str) -> Any:
    if name in ("CATEGORY_PAGE_CLASSES", "MAX_ITEMS_PER_PAGE"):
        from architect_framework.application.stages import stage2_clause_alloc as _clause_alloc  # noqa: PLC0415

        return getattr(_clause_alloc, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["CATEGORY_PAGE_CLASSES", "LEVELS", "MAX_ITEMS_PER_PAGE", "PlanInputs", "SolvedPlan", "allocate_clauses_to_plan", "allocation_preview_summary", "resolve_slot_path", "solve_plan"]
