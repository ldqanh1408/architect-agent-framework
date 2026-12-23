"""Dry Stage 2 plan solver for Stage 0 depth-choice counts (SPEC_03 S03.0, P06-39).

Extracted beside ``stage2_solver.py`` (over 500 lines) to solve every declared document level purely in
memory without writing any file to ``.aaf/`` or ``architecture/``. Uses the exact same source-unit
partitioning, context assignment, structural facts, variant extraction, Stage 2 solver, and Stage 3
wave/job graph rules as a live run so each option's counts equal the plan the run then makes at that level.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.read_models.plan_summary import count_plan_work
from architect_framework.application.run_identity import run_profile_state
from architect_framework.application.stages.stage0_variants import extract_variants_for_slots
from architect_framework.application.stages.stage1_anchors import module_anchors
from architect_framework.application.stages.stage1_context import assign_units
from architect_framework.application.stages.stage1_units import SourceUnit, SuPartitioner
from architect_framework.application.stages.stage2_solver import LEVELS, PlanInputs, solve_plan
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.models.agent_roles import ROLE_TOKENS
from architect_framework.domain.utils.source_encoding import read_source_file


def _extract_module_facts(units: Sequence[SourceUnit]) -> tuple[list[str], list[str], list[str], list[str]]:
    tables: list[str] = []
    endpoints: list[str] = []
    states: list[str] = []
    tokens: list[str] = []
    for unit in units:
        for item in unit.structure:
            if item.get("undecided_reason"):
                continue
            kind, name = item["kind"], str(item["name"])
            if kind == "table":
                tables.append(name.lower())
            elif kind == "endpoint":
                endpoints.append(name)
            elif kind == "state_set":
                states.extend(str(m).lower() for m in item["members"])
            tokens.extend(item["tokens"])
    return (
        list(dict.fromkeys(tables)),
        list(dict.fromkeys(endpoints)),
        list(dict.fromkeys(states)),
        list(dict.fromkeys(tokens)),
    )


def _in_memory_ledger_modules(
    workspace_root: Path,
    contracts_repo: Any,
    contexts: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """Derive Stage 1 module records purely in memory from the workspace inventory (0 files written)."""
    layout = layout_for(workspace_root)
    ledger_path = layout.path("canonical_ledger")
    if ledger_path.is_file() and not ledger_path.is_symlink():
        loaded = json.loads(ledger_path.read_text(encoding="utf-8"))
        if isinstance(loaded, Mapping) and isinstance(loaded.get("modules"), Mapping):
            return {str(k): dict(v) for k, v in loaded["modules"].items() if isinstance(v, Mapping)}

    inv_path = layout.path("source_inventory")
    if not inv_path.is_file() or inv_path.is_symlink():
        return {}
    inventory = json.loads(inv_path.read_text(encoding="utf-8"))
    files = inventory.get("files") if isinstance(inventory, Mapping) else None
    if not isinstance(files, list):
        return {}

    partitioner = SuPartitioner(workspace_root, contracts_repo)
    units: list[SourceUnit] = []
    counter = 1
    for item in files:
        if not isinstance(item, Mapping):
            continue
        path_str = str(item.get("path") or item.get("rel_path") or "")
        rel_path = str(item.get("rel_path") or path_str)
        tier = str(item.get("tier_role") or "tier2_implementation")
        target = Path(path_str) if Path(path_str).is_absolute() else (workspace_root / path_str)
        if not target.exists() or not target.is_file():
            continue
        try:
            decoded = read_source_file(target)
        except OSError as exc:
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED",
                f"source file unreadable during dry plan solve: {rel_path}: {exc}",
            ) from exc
        if not decoded.ok or decoded.text is None:
            continue
        file_units = partitioner.partition_document(rel_path, decoded.text, tier, start_index=counter)
        counter += len(file_units)
        units.extend(file_units)

    modules: dict[str, dict[str, Any]] = {}
    for ctx in contexts:
        ctx_units, _ = assign_units(ctx, units)
        tables, endpoints, states, tokens = _extract_module_facts(ctx_units)
        anchors = module_anchors(workspace_root, ctx_units)
        if not anchors:
            continue
        modules[ctx] = {
            "anchors": anchors,
            "context_slug": ctx,
            "module_code": f"MOD-{ctx.upper()}",
            "tables": tables,
            "endpoints": endpoints,
            "states": states,
            "evidence_tokens": tokens,
        }
    return modules


def _dry_solve_one(
    workspace_root: Path,
    level: str,
    *,
    frames: Sequence[Mapping[str, Any]],
    skeleton: Mapping[str, Any],
    derived: Mapping[str, Any],
    selected_skills: Sequence[str],
    contexts: Sequence[str],
    ledger_modules: Mapping[str, Mapping[str, Any]],
    variants: Mapping[str, Any],
    contracts_repo: Any,
    harness_id: str | None,
) -> dict[str, Any]:
    if level not in LEVELS:
        raise ValueError(f"unknown document level {level!r}; expected one of {LEVELS}")
    inputs = PlanInputs(
        frames=frames,
        skeleton={**skeleton, "catalog": derived.get("catalog")},
        role_tokens={str(k): str(v) for k, v in ROLE_TOKENS.items()},
        selected_skills=list(selected_skills),
        contexts=sorted(set(contexts)),
        ledger_modules=ledger_modules,
        level=level,
        workspace_root=None,  # guarantees zero writes (e.g. never persists DP-TASK.json)
        variants=variants,
        catalog_digest=str(derived.get("catalog_digest") or ""),
    )
    solved = solve_plan(inputs)
    counts = count_plan_work(
        solved.nodes,
        solved.skipped,
        derived=derived,
        contracts_repo=contracts_repo,
        workspace_root=workspace_root,
        harness_id=harness_id,
    )
    return {
        "level": level,
        "pages": counts["pages"],
        "jobs": counts["jobs"],
        "waves": counts["waves"],
        "digest": solved.digest,
    }


def _all_skeleton_slots(skeleton: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    slots: list[Mapping[str, Any]] = []
    global_cfg = skeleton.get("global")
    if isinstance(global_cfg, Mapping):
        for band in global_cfg.get("bands") or ():
            if isinstance(band, Mapping):
                slots.extend(s for s in band.get("slots") or () if isinstance(s, Mapping))
    for section, field in (("domains", "slots"), ("tasks", "outputs")):
        block = skeleton.get(section)
        if isinstance(block, Mapping):
            for entry in block.values():
                if isinstance(entry, Mapping):
                    slots.extend(s for s in entry.get(field) or () if isinstance(s, Mapping))
    return slots


def dry_solve_all_levels(
    workspace_root: Path | str,
    *,
    passport: Mapping[str, Any] | None,
    contexts: Sequence[str],
    contracts_repo: Any | None = None,
    frame_catalog: Any | None = None,
    harness_id: str | None = None,
    levels: Sequence[str] = LEVELS,
) -> dict[str, dict[str, Any]]:
    """Dry-solve Stage 2 for every level in ``levels`` on current workspace evidence without writing any file."""
    root = Path(workspace_root).resolve()
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    catalog = frame_catalog if frame_catalog is not None else app_ports.get_frame_catalog()
    pinned = pinned_digest(root)
    derived = catalog.derived(run={"catalog_digest": pinned}) if pinned else catalog.derived()
    skeleton = derived.get("skeleton") or {}
    frames = catalog.frame_projection().get("frames") or []
    selected_skills = [str(s["skill_id"]) for s in (passport or {}).get("skills") or [] if isinstance(s, Mapping) and s.get("skill_id")]
    ctx_list = sorted({str(c) for c in contexts if str(c).strip()})
    raw_variants = (passport or {}).get("variants")
    variants: Mapping[str, Any] = (
        raw_variants
        if isinstance(raw_variants, Mapping)
        else extract_variants_for_slots(
            root, [{"variant_key": s.get("variant_key")} for s in _all_skeleton_slots(skeleton) if s.get("variant_key")]
        )
    )
    ledger_modules = _in_memory_ledger_modules(root, repo, ctx_list)
    return {
        level: _dry_solve_one(
            root,
            level,
            frames=frames,
            skeleton=skeleton,
            derived=derived,
            selected_skills=selected_skills,
            contexts=ctx_list,
            ledger_modules=ledger_modules,
            variants=variants,
            contracts_repo=repo,
            harness_id=harness_id,
        )
        for level in levels
    }


def needs_depth_choice(workspace_root: Path | str, run_id: str | None = None) -> bool:
    """True when the active run started without an explicit `--profile` (SPEC_03 S03.0)."""
    _, needs_depth = run_profile_state(workspace_root, run_id)
    return needs_depth


def depth_provider_for(
    workspace_root: Path | str,
    *,
    passport: Mapping[str, Any] | None,
    clarification: Any,
    contracts_repo: Any | None = None,
    frame_catalog: Any | None = None,
    harness_id: str | None = None,
    depth_question_id: str = "depth",
) -> tuple[dict[str, dict[str, Any]], str] | None:
    """Return ``(level_counts, subject_sha256)`` when Stage 0 needs to ask depth, else ``None`` (0 writes)."""
    if not needs_depth_choice(workspace_root):
        return None
    if not isinstance(passport, Mapping) or (passport.get("decision") or {}).get("verified") is not True:
        return None
    contexts = clarification.usable_contexts()
    subject = clarification.depth_subject(passport, contexts)
    clarification.sync_subject(depth_question_id, subject)
    if clarification.answer_for(depth_question_id, subject) is not None:
        return None
    counts = dry_solve_all_levels(
        workspace_root,
        passport=passport,
        contexts=contexts,
        contracts_repo=contracts_repo,
        frame_catalog=frame_catalog,
        harness_id=harness_id,
    )
    return counts, subject


__all__ = ["depth_provider_for", "dry_solve_all_levels", "needs_depth_choice"]
