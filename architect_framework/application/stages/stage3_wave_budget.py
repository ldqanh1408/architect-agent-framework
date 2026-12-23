"""Pure budget-validation, frame-contract lookup, and per-wave budget reporting helpers (P12-02)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence as SequenceABC
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.stages.stage2_solver import _declared_directory, _fill, resolve_slot_path
from architect_framework.application.stages.stage3_pointer_prompt import build_pointer_prompt, extract_lease_token
from architect_framework.application.workspace_layout import default_document_prefix, layout_for
from architect_framework.domain.errors import BridgeError, SchemaError


def _skeleton_slot_regex(slot_path: str, *, variant: str | None) -> str:
    prefixed = (
        slot_path
        if slot_path.startswith(default_document_prefix())
        else f"{default_document_prefix()}{slot_path.lstrip('/')}"
    )
    rx = re.escape(prefixed).replace(r"\{context\}", r"[^/]+")
    if variant is not None:
        rx = rx.replace(r"\{variant\}", re.escape(variant))
    return "^" + rx + "$"


def _leaf_slot_matches(
    slot_path: str,
    rel_path: str,
    *,
    owns_root: str,
    variant: str | None,
    context: str,
    skeleton: Mapping[str, Any],
) -> bool:
    if not slot_path:
        return False
    candidate = slot_path
    if variant is not None:
        if "{variant}" in candidate:
            candidate = candidate.replace("{variant}", variant)
        elif key := _declared_directory(candidate, skeleton):
            candidate = candidate.replace("{" + key + "}", variant)
    if rel_path == candidate:
        return True
    ctx = context or "core"
    values = {"submodule": ctx, "context": ctx, "run-id": "run-default"}
    filled = _fill(candidate, values)
    if filled is not None and rel_path == filled:
        return True
    if variant is None and rel_path == resolve_slot_path(slot_path, context=ctx):
        return True
    if owns_root:
        full = owns_root.rstrip("/") + "/" + candidate.lstrip("/")
        rx = (
            "^"
            + re.escape(full)
            .replace(r"\{submodule\}", r"[^/]+")
            .replace(r"\{module\}", r"[^/]+")
            .replace(r"\{context\}", r"[^/]+")
            + "$"
        )
        if re.fullmatch(rx, rel_path):
            return True
    return False


def resolve_slot_for_node(
    derived: Mapping[str, Any],
    *,
    page_class: str,
    leaf_skill_id: str | None,
    rel_path: str | None,
    node: Mapping[str, Any] | None,
    source: str | None,
    catalog_leaf_ids: Mapping[str, str],
) -> dict[str, Any]:
    """Match the owning skeleton or leaf slot dict for template identity resolution (AUTH-002)."""
    resolved_source = str(node.get("source") or "") if (source is None and node) else (source or "")
    variant = str(node["variant"]) if (node and node.get("variant") is not None) else None
    if resolved_source == "skeleton":
        skel = derived.get("skeleton") or {}
        global_skel = skel.get("global") or {}
        slots = (
            [s for b in global_skel.get("bands", []) for s in b.get("slots", []) if isinstance(s, dict)]
            if global_skel
            else [s for s in skel.get("slots", []) if isinstance(s, dict)]
        )
        target = rel_path or ""
        matches = [
            s
            for s in slots
            if re.fullmatch(_skeleton_slot_regex(str(s.get("path") or ""), variant=variant), target)
        ]
        if len(matches) != 1:
            raise BridgeError("ERR-FRAME-INVALID", f"Skeleton node '{target}' matched {len(matches)} slots")
        return matches[0]

    if not leaf_skill_id:
        raise BridgeError("ERR-FRAME-INVALID", "leaf_skill_id is required")
    skeleton = derived.get("skeleton") or {}
    sk_map = {**skeleton.get("domains", {}), **skeleton.get("tasks", {})}
    matched_leaves = [
        (k, v)
        for k, v in sk_map.items()
        if isinstance(v, dict) and (v.get("skill_id") or catalog_leaf_ids.get(k)) == leaf_skill_id
    ]
    if len(matched_leaves) > 1:
        raise BridgeError(
            "ERR-FRAME-INVALID",
            f"Duplicate skill_id {leaf_skill_id!r} shared by {matched_leaves[0][0]} and {matched_leaves[1][0]}",
        )
    if not matched_leaves:
        raise BridgeError("ERR-FRAME-INVALID", f"Leaf {leaf_skill_id!r} not found in catalog")
    leaf_data = matched_leaves[0][1]
    slots = (leaf_data.get("slots") or []) + (leaf_data.get("output_modules") or []) + (leaf_data.get("outputs") or [])
    owns_root = str(leaf_data.get("owns_root") or "")
    node_ctx = str(node.get("context") or "").strip() if node else ""
    if rel_path:
        matched_slots: list[dict[str, Any]] = []
        seen_signatures: set[tuple[str, str, str]] = set()
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            slot_path = str(slot.get("path") or "")
            if _leaf_slot_matches(
                slot_path,
                rel_path,
                owns_root=owns_root,
                variant=variant,
                context=node_ctx,
                skeleton=skeleton,
            ):
                sig = (slot_path, str(slot.get("template") or ""), str(slot.get("page_class") or ""))
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    matched_slots.append(slot)
        if len(matched_slots) == 1:
            return matched_slots[0]
        if len(matched_slots) > 1:
            raise BridgeError(
                "ERR-FRAME-INVALID",
                f"Leaf {leaf_skill_id!r} matched {len(matched_slots)} conflicting slots for rel_path '{rel_path}'",
            )
    else:
        for slot in slots:
            if isinstance(slot, dict) and slot.get("page_class") == page_class:
                return slot
    desc = f"rel_path '{rel_path}'" if rel_path else f"page_class '{page_class}'"
    raise BridgeError("ERR-FRAME-INVALID", f"No slot of leaf {leaf_skill_id!r} matches {desc}")


def validate_token_budget(budget: Any, *, limit: int, label: str = "budget") -> int:
    """Validate that an explicit token/section budget is an int in ``1..limit``."""
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1 or budget > limit:
        raise SchemaError(
            "ERR-LIMIT-EXCEEDED",
            f"{label} must be between 1 and {limit}, got {budget!r}",
        )
    return budget


def validate_wave_batch_size(count: int, *, limit: int, wave_id: str) -> int:
    """Refuse waves whose page count exceeds ``limit`` with ``ERR-LIMIT-EXCEEDED``."""
    if isinstance(count, bool) or not isinstance(count, int) or count < 0 or count > limit:
        raise SchemaError(
            "ERR-LIMIT-EXCEEDED",
            f"Wave {wave_id!r} has {count} pages, exceeding MAX_PAGES_PER_BATCH ({limit})",
        )
    return count


def envelope_budget_report(
    *,
    tokens_used: int,
    token_budget: int,
    omitted_count: int,
    frame_contract_included: bool,
) -> dict[str, Any]:
    """Summarize token budget consumption and omissions for a single task envelope."""
    ratio = round(tokens_used / token_budget, 4) if token_budget > 0 else 0.0
    return {
        "tokens_used": int(tokens_used),
        "token_budget": int(token_budget),
        "utilization_ratio": ratio,
        "omitted_source_count": int(omitted_count),
        "frame_contract_included": bool(frame_contract_included),
        "within_budget": bool(tokens_used <= token_budget),
    }


def resolve_frame_contract_text(
    skill_id: str,
    frames: SequenceABC[Mapping[str, Any]],
    default_origin: Any,
) -> str | None:
    """Resolve ``skill-contract.yml`` text for ``skill_id`` from cached manifest frames."""
    matched = [leaf for leaf in frames if leaf.get("skill_id") == skill_id]
    if len(matched) > 1:
        raise BridgeError(
            "ERR-FRAME-INVALID",
            f"Duplicate skill_id {skill_id!r} shared by {matched[0].get('key')} and {matched[1].get('key')}",
        )
    if not matched:
        return None
    leaf = matched[0]
    key = str(leaf.get("key") or "")
    origin = Path(leaf.get("origin_root") or default_origin)
    kind_dir = "domains" if leaf.get("kind") == "domain" else "tasks"
    leaf_subpath = key.split(":", 1)[1] if ":" in key else key
    path = origin / kind_dir / leaf_subpath / "skill-contract.yml"
    if path.is_file():
        return path.read_text(encoding="utf-8")
    if leaf.get("rel_path"):
        rel_path = origin / str(leaf["rel_path"]) / "skill-contract.yml"
        if rel_path.is_file():
            return rel_path.read_text(encoding="utf-8")
    return None


def _omitted_count(raw: Any) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return max(0, raw)
    if isinstance(raw, SequenceABC) and not isinstance(raw, (str, bytes)):
        return len(raw)
    return 0


def envelope_job_row(
    job: Any,
    envelope: Mapping[str, Any],
    *,
    prompt_chars: int | None = None,
    default_budget: int = 0,
    job_id_override: str | None = None,
    target_path_override: str | None = None,
) -> dict[str, Any]:
    """Extract normalized per-job budget metrics from a ``WaveJob``/envelope pair."""
    report = envelope.get("budget_report")
    report_map = report if isinstance(report, Mapping) else {}
    tokens = int(report_map.get("tokens_used", envelope.get("tokens") or 0))
    token_budget = int(report_map.get("token_budget", envelope.get("token_budget") or default_budget))
    omitted_count = (
        int(report_map["omitted_source_count"])
        if "omitted_source_count" in report_map
        else _omitted_count(envelope.get("omitted_sources"))
    )
    frame_included = (
        bool(report_map["frame_contract_included"])
        if "frame_contract_included" in report_map
        else (envelope.get("frame_contract") is not None)
    )
    within = bool(report_map["within_budget"]) if "within_budget" in report_map else bool(tokens <= token_budget)
    return {
        "job_id": str(job_id_override or getattr(job, "job_id", None) or envelope.get("job_id") or ""),
        "target_path": str(target_path_override or getattr(job, "target_path", None) or envelope.get("target_path") or ""),
        "tokens": tokens,
        "token_budget": token_budget,
        "omitted_sources_count": omitted_count,
        "frame_contract_included": frame_included,
        "prompt_chars": prompt_chars,
        "within_budget": within,
    }


def build_wave_budget_report(
    wave_id: str,
    job_rows: SequenceABC[Mapping[str, Any]],
    *,
    max_pages_per_batch: int,
    token_budget_cap: int,
    max_prompt_chars_cap: int,
) -> dict[str, Any]:
    """Aggregate normalized job rows into a per-wave budget report."""
    rows = [dict(row) for row in job_rows]
    job_count = len(rows)
    total_tokens = sum(int(r.get("tokens") or 0) for r in rows)
    max_job_tokens = max((int(r.get("tokens") or 0) for r in rows), default=0)
    budgets = [int(r.get("token_budget") or token_budget_cap) for r in rows]
    token_budget = max(budgets, default=token_budget_cap)
    omitted_sources_count = sum(int(r.get("omitted_sources_count") or 0) for r in rows)
    prompt_lengths = [int(r["prompt_chars"]) for r in rows if isinstance(r.get("prompt_chars"), int)]
    max_prompt_chars = max(prompt_lengths) if prompt_lengths else None
    within_budget = (
        job_count <= max_pages_per_batch
        and all(
            int(r.get("tokens") or 0) <= int(r.get("token_budget") or token_budget_cap) <= token_budget_cap
            for r in rows
        )
        and (max_prompt_chars is None or max_prompt_chars <= max_prompt_chars_cap)
    )
    return {
        "wave_id": wave_id,
        "job_count": job_count,
        "max_pages_per_batch": max_pages_per_batch,
        "token_budget": token_budget,
        "total_tokens": total_tokens,
        "max_job_tokens": max_job_tokens,
        "omitted_sources_count": omitted_sources_count,
        "max_prompt_chars": max_prompt_chars,
        "max_subagent_prompt_chars": max_prompt_chars_cap,
        "within_budget": within_budget,
        "jobs": rows,
    }


def reconstruct_wave_reports_from_jobs_dir(
    workspace_root: Path,
    jobs_dir: Path,
    *,
    max_pages_per_batch: int,
    token_budget_cap: int,
    max_prompt_chars_cap: int,
) -> dict[str, dict[str, Any]]:
    """Read-only reconstruction of per-wave budget reports from persisted job/task envelopes."""
    if not jobs_dir.is_dir():
        return {}
    jobs_rel = layout_for(workspace_root).rel("jobs_dir")
    grouped: dict[str, list[dict[str, Any]]] = {}
    for job_dir in sorted(jobs_dir.iterdir()):
        if not job_dir.is_dir() or job_dir.name.startswith("_"):
            continue
        job_env_path = job_dir / "job_envelope.json"
        task_env_path = job_dir / "task_envelope.json"
        if not job_env_path.is_file() or not task_env_path.is_file():
            continue
        try:
            job_env = json.loads(job_env_path.read_text(encoding="utf-8"))
            task_env = json.loads(task_env_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED",
                f"Job envelope files under {job_dir.name} are unreadable: {exc}",
            ) from exc
        if not isinstance(job_env, Mapping) or not isinstance(task_env, Mapping):
            continue
        wave_id = str(job_env.get("wave_id") or "").strip()
        job_id = str(job_env.get("job_id") or job_dir.name).strip()
        if not wave_id or not job_id:
            continue
        ticket = job_env.get("lease_ticket")
        prompt_chars: int | None = None
        if extract_lease_token(ticket):
            prompt = build_pointer_prompt(
                job_id,
                ticket,
                f"{jobs_rel}/{job_id}/task_envelope.json",
                max_chars=max_prompt_chars_cap,
            )
            prompt_chars = len(prompt)
        row = envelope_job_row(
            None,
            task_env,
            prompt_chars=prompt_chars,
            default_budget=token_budget_cap,
            job_id_override=job_id,
            target_path_override=str(job_env.get("target_path") or ""),
        )
        grouped.setdefault(wave_id, []).append(row)
    return {
        wid: build_wave_budget_report(
            wid,
            rows,
            max_pages_per_batch=max_pages_per_batch,
            token_budget_cap=token_budget_cap,
            max_prompt_chars_cap=max_prompt_chars_cap,
        )
        for wid, rows in grouped.items()
    }


def aggregate_wave_reports(waves: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Combine per-wave budget reports into a deterministic summary dictionary."""
    ordered = {wid: dict(waves[wid]) for wid in sorted(waves)}
    prompt_maxes = [w["max_prompt_chars"] for w in ordered.values() if isinstance(w.get("max_prompt_chars"), int)]
    return {
        "waves": ordered,
        "summary": {
            "wave_count": len(ordered),
            "job_count": sum(int(w.get("job_count", 0)) for w in ordered.values()),
            "total_tokens": sum(int(w.get("total_tokens", 0)) for w in ordered.values()),
            "omitted_sources_count": sum(int(w.get("omitted_sources_count", 0)) for w in ordered.values()),
            "max_prompt_chars": max(prompt_maxes) if prompt_maxes else None,
            "within_budget": all(bool(w.get("within_budget", False)) for w in ordered.values()),
        },
    }


def update_wave_reports_with_dispatch(
    wave_reports: dict[str, dict[str, Any]],
    jobs: SequenceABC[Any],
    prompt_chars_by_job: Mapping[str, int],
    *,
    jobs_dir: Path,
    max_pages_per_batch: int,
    token_budget_cap: int,
    max_prompt_chars_cap: int,
) -> None:
    """Record dispatched pointer-prompt lengths into per-wave budget reports."""
    by_wave: dict[str, list[Any]] = {}
    for job in jobs:
        by_wave.setdefault(str(job.wave_id), []).append(job)
    for wid, wave_jobs in by_wave.items():
        existing = wave_reports.get(wid)
        if existing is not None:
            rows = []
            for row in existing.get("jobs", []):
                updated = dict(row)
                jid = str(updated.get("job_id") or "")
                if jid in prompt_chars_by_job:
                    updated["prompt_chars"] = prompt_chars_by_job[jid]
                rows.append(updated)
        else:
            rows = []
            for job in wave_jobs:
                env_path = jobs_dir / job.job_id / "task_envelope.json"
                env_doc: Mapping[str, Any] = {}
                if env_path.is_file():
                    try:
                        loaded = json.loads(env_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError) as exc:
                        raise SchemaError(
                            "ERR-SCHEMA-VALIDATION-FAILED", f"Task envelope {env_path} is unreadable: {exc}"
                        ) from exc
                    if isinstance(loaded, Mapping):
                        env_doc = loaded
                rows.append(
                    envelope_job_row(
                        job,
                        env_doc,
                        prompt_chars=prompt_chars_by_job.get(job.job_id),
                        default_budget=token_budget_cap,
                    )
                )
        wave_reports[wid] = build_wave_budget_report(
            wid,
            rows,
            max_pages_per_batch=max_pages_per_batch,
            token_budget_cap=token_budget_cap,
            max_prompt_chars_cap=max_prompt_chars_cap,
        )


__all__ = [
    "aggregate_wave_reports",
    "build_wave_budget_report",
    "envelope_budget_report",
    "envelope_job_row",
    "reconstruct_wave_reports_from_jobs_dir",
    "resolve_frame_contract_text",
    "resolve_slot_for_node",
    "update_wave_reports_with_dispatch",
    "validate_token_budget",
    "validate_wave_batch_size",
]
