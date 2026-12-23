"""Derived-skeleton resolution, variant expansion, and plan digest helpers for Stage 2 (SPEC_03 S03.2, SPEC_10 S10.7, S10.9)."""

from __future__ import annotations

import hashlib
from typing import Any, Mapping, Sequence

from architect_framework.application.stages.stage0_variants import expand_variant_slots
from architect_framework.application.workspace_layout import default_document_prefix
from architect_framework.domain.conditions import PlanFacts, evaluate_condition
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.frame_constants import UNIVERSAL_INPUTS
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.ports.contract_port import load_contract


def derived_catalog_digest(inputs: Any) -> str:
    """Return the run's catalog_digest from PlanInputs or its derived skeleton (SPEC_03 S03.2)."""
    return str(getattr(inputs, "catalog_digest", None) or (inputs.skeleton or {}).get("catalog_digest") or "")


def universal_inputs_for(skeleton: Mapping[str, Any]) -> list[str]:
    """Return universal job input keys declared on the derived skeleton or the S10.5 default."""
    inputs_block = skeleton.get("inputs")
    if isinstance(inputs_block, Mapping):
        univ = inputs_block.get("universal")
        if isinstance(univ, Sequence) and not isinstance(univ, (str, bytes)):
            return [str(x) for x in univ]
    return list(UNIVERSAL_INPUTS)


def frame_inputs(frame: Mapping[str, Any] | None, skeleton: Mapping[str, Any]) -> list[str]:
    """Return ordered input keys for a node owned by `frame` (SPEC_03 S03.2)."""
    univ = universal_inputs_for(skeleton)
    if frame is None:
        return univ
    raw = frame.get("required_inputs") or (frame.get("inputs") or {}).get("required") or []
    merged = list(univ)
    for item in raw:
        val = str(item)
        if val and val not in merged:
            merged.append(val)
    return merged


def slot_template(slot: Mapping[str, Any], page_class: str) -> str:
    """Explicit slots take precedence over the declared page-class template."""
    if slot.get("template"):
        return str(slot["template"])
    if not page_class:
        return ""
    classes = load_contract("page-classes")["page_classes"]
    return str(classes.get(page_class, {}).get("template") or "")


def domain_wave_for(skeleton: Mapping[str, Any] | None = None) -> str:
    """A derived tree can override the installed document tree's domain wave."""
    tree = (skeleton or {}).get("global") or {}
    return str(tree.get("domain_wave") or load_contract("document-tree")["domain_wave"])


def _catalog_leaf_index(catalog: Mapping[str, Any] | None) -> tuple[dict[str, Mapping[str, Any]], dict[str, Mapping[str, Any]]]:
    dom_by_key: dict[str, Mapping[str, Any]] = {}
    task_by_key: dict[str, Mapping[str, Any]] = {}
    if not isinstance(catalog, Mapping):
        return dom_by_key, task_by_key
    for domain in catalog.get("domains") or []:
        for leaf in domain.get("leaves") or []:
            key = str(leaf.get("key") or "")
            if key:
                dom_by_key[key] = leaf
    for family in catalog.get("task_families") or []:
        for leaf in family.get("leaves") or []:
            key = str(leaf.get("key") or "")
            if key:
                task_by_key[key] = leaf
    return dom_by_key, task_by_key


def build_derived_frames(inputs: Any) -> dict[str, dict[str, Any]]:
    """Build skill_id -> frame view exclusively from the derived skeleton when present (SPEC_03 S03.2).

    Falls back to `inputs.frames` only for synthetic unit-test skeletons without `domains`/`tasks`.
    """
    skeleton = inputs.skeleton or {}
    has_derived = isinstance(skeleton.get("domains"), Mapping) or isinstance(skeleton.get("tasks"), Mapping)
    if not has_derived:
        return {str(f["skill_id"]): dict(f) for f in inputs.frames}

    dom_cat, task_cat = _catalog_leaf_index(skeleton.get("catalog"))
    inputs_leaves = (skeleton.get("inputs") or {}).get("leaves") or {}
    domain_wave = domain_wave_for(skeleton)
    univ = universal_inputs_for(skeleton)
    by_id: dict[str, dict[str, Any]] = {}

    for leaf_key, dom in (skeleton.get("domains") or {}).items():
        key_str = str(leaf_key)
        tail = key_str.split(":", 1)[1] if ":" in key_str else key_str
        cluster = tail.split("/", 1)[0] if "/" in tail else ""
        cat_leaf = dom_cat.get(key_str) or {}
        skill_id = str(cat_leaf.get("skill_id") or cat_leaf.get("id") or (tail.rsplit("/", 1)[-1] if "/" in tail else tail))
        leaf_in = inputs_leaves.get(key_str) or {}
        req_inputs = list(leaf_in.get("inputs") or [])
        if not req_inputs:
            req_inputs = [*univ, *[x for x in cat_leaf.get("required_inputs") or [] if x not in univ]]
        owns_root = dom.get("owns_root") if isinstance(dom, Mapping) else None
        owns = [f"<output_root>/{str(owns_root).rstrip('/')}/**"] if owns_root else []
        by_id[skill_id] = {
            **cat_leaf,
            "skill_id": skill_id,
            "key": key_str,
            "kind": "domain",
            "group_id": cluster,
            "cluster_id": cluster,
            "wave": dom.get("wave") if isinstance(dom, Mapping) and dom.get("wave") else domain_wave,
            "availability": {"contract": "VALID"},
            "ownership": {"owns": owns},
            "workspace": {
                "contribution": "defined" if owns_root else "none",
                "slots": dom.get("slots") if isinstance(dom, Mapping) else None,
                "output_modules": dom.get("output_modules") if isinstance(dom, Mapping) else None,
            },
            "output_modules": list((dom.get("output_modules") or [])) if isinstance(dom, Mapping) else [],
            "required_outputs": (dom.get("required_outputs") or []) if isinstance(dom, Mapping) else [],
            "required_inputs": req_inputs,
            "compatible_task_families": list(cat_leaf.get("compatible_task_families") or []),
            "triggers": list(cat_leaf.get("triggers") or []),
            "anti_triggers": list(cat_leaf.get("anti_triggers") or []),
            "role": str(cat_leaf.get("role") or ""),
        }

    for leaf_key, tsk in (skeleton.get("tasks") or {}).items():
        key_str = str(leaf_key)
        tail = key_str.split(":", 1)[1] if ":" in key_str else key_str
        family = tail.split("/", 1)[0] if "/" in tail else ""
        cat_leaf = task_cat.get(key_str) or {}
        skill_id = str(cat_leaf.get("skill_id") or cat_leaf.get("id") or (tail.rsplit("/", 1)[-1] if "/" in tail else tail))
        leaf_in = inputs_leaves.get(key_str) or {}
        req_inputs = list(leaf_in.get("inputs") or [])
        if not req_inputs:
            req_inputs = [*univ, *[x for x in cat_leaf.get("required_inputs") or [] if x not in univ]]
        by_id[skill_id] = {
            **cat_leaf,
            "skill_id": skill_id,
            "key": key_str,
            "kind": "task",
            "group_id": family,
            "family_id": family,
            "wave": tsk.get("wave") if isinstance(tsk, Mapping) and tsk.get("wave") else 0,
            "availability": {"contract": "VALID"},
            "required_outputs": (tsk.get("outputs") or []) if isinstance(tsk, Mapping) else [],
            "used_in_1_0_0": tsk.get("used_in_1_0_0") if isinstance(tsk, Mapping) else None,
            "required_inputs": req_inputs,
            "compatible_domain_clusters": list(cat_leaf.get("compatible_domain_clusters") or []),
            "triggers": list(cat_leaf.get("triggers") or []),
            "anti_triggers": list(cat_leaf.get("anti_triggers") or []),
            "role": str(cat_leaf.get("role") or ""),
        }

    return by_id


def _normalized_variants_map(raw: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    norm: dict[str, Any] = {}
    for k, v in raw.items():
        key = str(k)
        if isinstance(v, Mapping):
            norm[key] = dict(v)
        elif isinstance(v, Sequence) and not isinstance(v, (str, bytes)):
            norm[key] = {"key": key, "values": [str(x) for x in v], "assumption": False}
    return norm


def expand_slot_variants(
    slot: Mapping[str, Any],
    inputs: Any,
    plan_variants: dict[str, Any],
) -> list[dict[str, Any]]:
    """Expand `{variant}` in `slot['path']` using `inputs.variants` or workspace extraction (S10.9)."""
    raw_path = str(slot.get("path", ""))
    if "{variant}" not in raw_path:
        return [dict(slot)]
    vmap = _normalized_variants_map(getattr(inputs, "variants", None))
    ws_root = None if vmap is not None else getattr(inputs, "workspace_root", None)
    expanded = expand_variant_slots([slot], variants_map=vmap, workspace_root=ws_root)
    key = str(slot.get("variant_key") or "")
    if key:
        plan_variants[key] = {
            "values": [str(s["variant"]) for s in expanded if "variant" in s],
            "assumption": any(bool(s.get("assumption")) for s in expanded),
        }
    return expanded


def record_variant_path(
    path: str,
    owner: str,
    is_variant: bool,
    all_paths: dict[str, str],
    variant_paths: set[str],
) -> None:
    """Fail closed with ERR-VARIANT-CONFLICT when a variant slot collides with any slot path (S10.9)."""
    if (is_variant and path in all_paths) or path in variant_paths:
        raise SchemaError(
            "ERR-VARIANT-CONFLICT",
            f"Two slots expand to the same path {path!r}: {all_paths.get(path, owner)!r} and {owner!r}.",
        )
    all_paths.setdefault(path, owner)
    if is_variant:
        variant_paths.add(path)


def solve_skeleton(
    inputs: Any,
    plan: Any,
    *,
    levels_default: Sequence[str],
    fill_fn: Any,
    modules_of_fn: Any,
    evidence_of_fn: Any,
    wave_num_fn: Any,
    node_fn: Any,
) -> None:
    """Solve global slots from `inputs.skeleton['global']` (SPEC_03 S03.2)."""
    skeleton = inputs.skeleton
    levels = [str(level) for level in skeleton.get("levels") or levels_default]
    if inputs.level not in levels:
        raise ValueError(f"unknown plan level {inputs.level!r}; the skeleton declares {levels}")
    global_cfg = skeleton.get("global") or {}
    if global_cfg:
        bands = {b["id"] for b in global_cfg.get("bands", []) if b.get("id") != "root"}
        raw_slots = [s for b in global_cfg.get("bands", []) for s in b.get("slots", [])]
    else:
        bands = set((skeleton.get("bands") or {}).keys())
        raw_slots = list(skeleton.get("slots") or [])
    contexts = sorted(set(inputs.contexts))
    glob = PlanFacts(len(contexts), evidence_of_fn(inputs, contexts), inputs.level)
    univ = universal_inputs_for(skeleton)
    all_paths: dict[str, str] = {}
    variant_paths: set[str] = set()
    for slot in sorted(raw_slots, key=lambda s: (wave_num_fn(s.get("wave", 0)), str(s.get("path")))):
        path = str(slot.get("path", ""))
        if slot.get("band") not in bands or levels.index(str(slot.get("from_level", levels[0]))) > levels.index(
            inputs.level
        ):
            continue
        if not slot.get("page_class"):
            continue
        out_prefix = default_document_prefix()
        if global_cfg and not path.startswith(out_prefix):
            path = f"{out_prefix}{path}"
        cardinality = slot.get("cardinality")
        if cardinality not in (None, "per_context"):
            plan.skipped.append(
                {"source": str(slot.get("id", "")), "path": path, "reason": f"{cardinality} has no fact source"}
            )
            continue
        for context in contexts if cardinality == "per_context" else [None]:
            facts = (
                glob
                if context is None
                else PlanFacts(len(modules_of_fn(inputs, context)), evidence_of_fn(inputs, [context]), inputs.level)
            )
            if not evaluate_condition(str(slot.get("when") if slot.get("when") is not None else "always"), facts):
                continue
            for expanded in expand_slot_variants({**slot, "path": path}, inputs, plan.variants):
                resolved = fill_fn(str(expanded.get("path", "")), {"context": context} if context else {})
                owner = fill_fn(str(expanded.get("owner", "")), inputs.role_tokens) or str(expanded.get("owner", ""))
                if resolved is None or not owner:
                    plan.skipped.append(
                        {"source": str(expanded.get("id", "")), "path": path, "reason": "unresolved placeholder"}
                    )
                    continue
                record_variant_path(resolved, owner, "variant" in expanded, all_paths, variant_paths)
                pc = str(expanded["page_class"])
                node = node_fn(
                    owner,
                    resolved,
                    pc,
                    str(expanded.get("obligation", "")),
                    "global",
                    context or "",
                    "skeleton",
                    wave=wave_num_fn(expanded.get("wave", 0)),
                    template=slot_template(expanded, pc),
                    inputs=univ,
                    variant=expanded.get("variant"),
                    assumption=bool(expanded.get("assumption")),
                )
                plan.nodes.append(node)


def compute_plan_digest(plan: Any, inputs: Any) -> str:
    """Deterministic SHA256 digest of the solved plan bound to `catalog_digest` (SPEC_03 S03.2)."""
    payload = {
        "catalog_digest": derived_catalog_digest(inputs),
        "level": inputs.level,
        "contexts": sorted(set(inputs.contexts)),
        "selected_skills": list(dict.fromkeys(inputs.selected_skills)),
        "nodes": plan.nodes,
        "skipped": plan.skipped,
        "decisions": plan.decisions,
        "variants": plan.variants,
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


__all__ = [
    "build_derived_frames",
    "compute_plan_digest",
    "derived_catalog_digest",
    "domain_wave_for",
    "expand_slot_variants",
    "frame_inputs",
    "record_variant_path",
    "slot_template",
    "solve_skeleton",
    "universal_inputs_for",
]
