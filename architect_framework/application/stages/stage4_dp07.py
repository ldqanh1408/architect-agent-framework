"""Per-item DP-07 leaf checklist and completion_evidence evaluation (SPEC_04 S04.2, SPEC_21 S21.4)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)

from architect_framework.application.decision_ladder import write_decision_record
from architect_framework.application.decision_rail import resolve_rail_setting
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.dp_registry import load_dp_contract
from architect_framework.application.jev_gate import GATE_STATUS_UNMEASURED, LADDER_FALLBACK_REASONS
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.repair_impact import iter_architecture_pages, page_digests
from architect_framework.application.stages.stage4_dp07_client import (
    dp07_options,
    judge_items_via_gateway,
    preflight_dp07_gateway,
)
from architect_framework.application.stages.stage4_dp07_items import (
    ChecklistItemSpec,
    build_dp07_checklist_items,
    build_not_met_finding,
    extract_bounded_page_excerpt,
    load_dp07_derived,
    redact_dp07_text,
    resolve_leaf_dp07_spec,
)
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.identity import canonical_json

DP07_AUDIT_REL = "reviews/dp07-audit.json"
DP07_DECISION_FILE = "DP-07.json"


def _pages_digest_hash(workspace_root: Path) -> str:
    digests = page_digests(workspace_root)
    return hashlib.sha256(canonical_json(digests).encode("utf-8")).hexdigest()


def evaluate_dp07_checklist_items(
    workspace_root: Path,
    contracts_repo: Any,
    gateway: Any,
    page_path: Path | str,
    *,
    slot_checklist: Sequence[str] | str = (),
    completion_evidence: Sequence[str] | str = (),
    validators: Sequence[str] = (),
    environ: Mapping[str, str] | None = None,
    eval_dir: Path | None = None,
    frame_catalog: Any | None = None,
    derived_cache: Mapping[str, Any] | None = None,
    order_seed: int = 0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Evaluate each DP-07 checklist & completion_evidence item via JEV Rail A without executing validators."""
    root = Path(workspace_root).resolve()
    contract = load_dp_contract(contracts_repo, "DP-07")
    min_confidence = float(contract["min_confidence"])
    resolved = PathGuard.assert_within_root(page_path, root, allow_symlinks=False)
    rel = resolved.relative_to(root).as_posix()
    if not resolved.is_file() or resolved.is_symlink():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Verification page is missing or not a regular file: {rel}")
    try:
        content = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Verification page {rel} could not be read as UTF-8: {exc}") from exc

    if not slot_checklist and not completion_evidence and not validators:
        spec = resolve_leaf_dp07_spec(root, rel, frame_catalog=frame_catalog, derived_cache=derived_cache)
        slot_checklist = spec["slot_checklist"]
        completion_evidence = spec["completion_evidence"]
        validators = spec["validators"]

    env = environ if environ is not None else os.environ
    active_gw, is_cassette, configured_mode, fallback_reason = preflight_dp07_gateway(root, gateway, env, eval_dir)
    items = build_dp07_checklist_items(slot_checklist=slot_checklist, completion_evidence=completion_evidence)
    validators_shown = [str(v).strip() for v in validators if str(v).strip()]

    evaluated: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    requires_reviewer = active_gw is None or not items

    if active_gw is None:
        for item in items:
            evaluated.append(
                {
                    "item_id": item.item_id,
                    "kind": item.kind,
                    "subject": item.subject,
                    "verdict": "abstain",
                    "rail": "rail_b",
                    "confidence": 0.0,
                }
            )
    else:
        pairs = [
            (
                item,
                {
                    "path": rel,
                    "item_id": item.item_id,
                    "kind": item.kind,
                    "item": redact_dp07_text(item.subject),
                    "excerpt": extract_bounded_page_excerpt(content, subject=item.subject),
                },
            )
            for item in items
        ]
        judged = judge_items_via_gateway(
            active_gw,
            pairs,
            is_cassette=is_cassette,
            min_confidence=min_confidence,
            order_seed=order_seed,
            sleep_fn=sleep_fn,
        )
        for entry in judged:
            item = entry["item"]
            verdict = entry["verdict"]
            evaluated.append(
                {
                    "item_id": item.item_id,
                    "kind": item.kind,
                    "subject": item.subject,
                    "verdict": verdict,
                    "rail": entry["rail"],
                    "confidence": float(entry["confidence"]),
                }
            )
            if entry["reason"] and not fallback_reason:
                fallback_reason = entry["reason"]
            if verdict == "not_met":
                requires_reviewer = True
                findings.append(
                    build_not_met_finding(root, rel, content, item_id=item.item_id, subject=item.subject)
                )
            elif verdict == "abstain":
                requires_reviewer = True

    effective_rail = (
        "rail_b"
        if active_gw is None or not evaluated or any(i["rail"] == "rail_b" for i in evaluated)
        else "rail_a"
    )
    return {
        "dp_id": "DP-07",
        "page": rel,
        "configured_mode": configured_mode,
        "effective_rail": effective_rail,
        "rail_fallback_reason": fallback_reason,
        "requires_reviewer": requires_reviewer,
        "items": evaluated,
        "findings": findings,
        "validators_shown": validators_shown,
    }


def _persist_dp07_artifacts(root: Path, report: Mapping[str, Any]) -> tuple[str, str]:
    layout = layout_for(root)
    ensure_aaf_dir(layout.aaf_dir)
    audit_path = layout.aaf_dir / DP07_AUDIT_REL
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_payload = {
        "schema": "aaf-dp07-audit/v1",
        "dp_id": "DP-07",
        "pages_digest": _pages_digest_hash(root),
        "configured_mode": report["configured_mode"],
        "effective_rail": report["effective_rail"],
        "rail_fallback_reason": report["rail_fallback_reason"],
        "requires_reviewer": report["requires_reviewer"],
        "total_pages": report["total_pages"],
        "pages_met": report["pages_met"],
        "pages_abstain": report["pages_abstain"],
        "pages_not_met": report["pages_not_met"],
        "reviewer_pages": report["reviewer_pages"],
        "reviewer_job_count": report["reviewer_job_count"],
        "validators_shown": report["validators_shown"],
        "findings": report["findings"],
    }
    atomic_write(audit_path, json.dumps(audit_payload, indent=2, sort_keys=True) + "\n")

    settled_by_rail_a = report["effective_rail"] == "rail_a" and not report["pages_abstain"]
    reason = str(report.get("rail_fallback_reason") or "").strip()
    decision_record: dict[str, Any] = {
        "schema": "aaf-decision-record/v1",
        "dp_id": "DP-07",
        "decision_point": "DP-07",
        "status": "DECIDED" if settled_by_rail_a else "ESCALATED",
        "subject_sha256": audit_payload["pages_digest"],
        "choice": "not_met" if report["pages_not_met"] else ("met" if settled_by_rail_a else "abstain"),
        "verified": settled_by_rail_a,
        "rail": "rail_a" if settled_by_rail_a else "rail_b",
        "decision_source": "rail_a" if settled_by_rail_a else "rail_b",
        "candidates": [{"key": opt} for opt in dp07_options()],
        "evidence": report["findings"],
    }
    if not settled_by_rail_a and reason in LADDER_FALLBACK_REASONS:
        decision_record["rail_fallback_reason"] = reason
        if reason == GATE_STATUS_UNMEASURED:
            decision_record["rail_a"] = GATE_STATUS_UNMEASURED
    dec_path = write_decision_record(root, DP07_DECISION_FILE, decision_record, overwrite=True, trailing_newline=True)
    return audit_path.relative_to(root).as_posix(), dec_path.relative_to(root).as_posix()


def evaluate_dp07_pages(
    workspace_root: Path | str,
    contracts_repo: Any,
    gateway: Any,
    *,
    pages: Sequence[Path | str] | None = None,
    page_specs: Mapping[str, Mapping[str, Any]] | None = None,
    environ: Mapping[str, str] | None = None,
    eval_dir: Path | None = None,
    frame_catalog: Any | None = None,
    run_id: str | None = None,
    attempt: int = 1,
    parent_attempt: int | None = None,
    prior_findings: Sequence[Mapping[str, Any]] = (),
    author_agent: str = "",
) -> dict[str, Any]:
    """Run DP-07 checklist/completion_evidence across pages and filter reviewer subagent dispatch."""
    root = Path(workspace_root).resolve()
    target_paths = list(pages) if pages is not None else iter_architecture_pages(root)
    per_page: dict[str, dict[str, Any]] = {}
    pages_met: list[str] = []
    pages_abstain: list[str] = []
    pages_not_met: list[str] = []
    all_findings: list[dict[str, Any]] = []
    validators_shown: list[str] = []
    configured_mode = resolve_rail_setting(root, environ if environ is not None else os.environ).mode
    fallback_reason = ""
    derived_cache = load_dp07_derived(root, frame_catalog)

    for p in target_paths:
        resolved = PathGuard.assert_within_root(p, root, allow_symlinks=False)
        rel = resolved.relative_to(root).as_posix()
        override = (page_specs or {}).get(rel) or {}
        res = evaluate_dp07_checklist_items(
            root,
            contracts_repo,
            gateway,
            resolved,
            slot_checklist=override.get("slot_checklist", ()),
            completion_evidence=override.get("completion_evidence", ()),
            validators=override.get("validators", ()),
            environ=environ,
            eval_dir=eval_dir,
            frame_catalog=frame_catalog,
            derived_cache=derived_cache,
        )
        per_page[rel] = res
        configured_mode = res["configured_mode"]
        if res["rail_fallback_reason"] and not fallback_reason:
            fallback_reason = str(res["rail_fallback_reason"])
        for v in res["validators_shown"]:
            if v not in validators_shown:
                validators_shown.append(v)
        all_findings.extend(res["findings"])
        if res["findings"]:
            pages_not_met.append(rel)
        elif res["requires_reviewer"] or res["effective_rail"] != "rail_a":
            pages_abstain.append(rel)
        else:
            pages_met.append(rel)

    reviewer_pages = sorted({*pages_abstain, *pages_not_met})
    effective_rail = (
        "rail_a"
        if (per_page and not pages_abstain and all(r["effective_rail"] == "rail_a" for r in per_page.values()))
        else "rail_b"
    )
    report: dict[str, Any] = {
        "dp_id": "DP-07",
        "configured_mode": configured_mode,
        "effective_rail": effective_rail,
        "rail_fallback_reason": fallback_reason,
        "requires_reviewer": bool(reviewer_pages),
        "reviewer_pages": reviewer_pages,
        "pages_met": sorted(pages_met),
        "pages_abstain": sorted(pages_abstain),
        "pages_not_met": sorted(pages_not_met),
        "total_pages": len(per_page),
        "pages": per_page,
        "findings": all_findings,
        "validators_shown": validators_shown,
    }
    layout = layout_for(root)
    dispatch_summary = DispatchPlan(layout, contracts_repo).review_dispatch_for_dp07(
        {
            "attempt": attempt,
            "parent_attempt": parent_attempt,
            "prior_findings": list(prior_findings),
            "pages": list(per_page.keys()),
            "author_agent": author_agent,
            "run_id": run_id,
            "tree_preview": layout.rel("tree_preview"),
            "ledger": layout.rel("canonical_ledger"),
        },
        dp07_report=report,
    )
    report["reviewer_job_count"] = dispatch_summary["reviewer_job_count"]
    report["reviewer_jobs"] = dispatch_summary["jobs"]
    audit_rel, decision_rel = _persist_dp07_artifacts(root, report)
    report["audit_path"] = audit_rel
    report["decision_path"] = decision_rel
    return report


def apply_dp07_rework(
    workspace_root: Path | str,
    findings: Sequence[Mapping[str, Any]],
    *,
    current_round: int = 1,
    max_rounds: int = 3,
    run_id: str = "run-default",
    state_version: int = 0,
) -> dict[str, Any]:
    """Trigger section-scoped rework from DP-07 not_met findings without touching passing pages/sections."""
    from architect_framework.application.change.rework import schedule_section_rework  # noqa: PLC0415

    return schedule_section_rework(
        workspace_root,
        findings,
        current_round=current_round,
        max_rounds=max_rounds,
        run_id=run_id,
        state_version=state_version,
    )


def dp07_settled_pages_passed(workspace_root: Path | str) -> bool:
    """True only when current workspace pages were all judged `met` on DP-07 Rail A."""
    root = Path(workspace_root).resolve()
    audit_path = layout_for(root).aaf_dir / DP07_AUDIT_REL
    if not audit_path.is_file():
        return False
    try:
        payload = json.loads(audit_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _LOG.debug("Unreadable DP-07 audit record %s: %s", audit_path, exc)
        return False
    if not isinstance(payload, Mapping) or payload.get("pages_digest") != _pages_digest_hash(root):
        return False
    return (
        payload.get("effective_rail") == "rail_a"
        and not payload.get("requires_reviewer", True)
        and int(payload.get("total_pages") or 0) > 0
        and not payload.get("pages_abstain")
        and not payload.get("pages_not_met")
    )


if False:  # pragma: no cover
    DP07_OPTIONS: tuple[str, ...]


def __getattr__(name: str) -> Any:
    if name == "DP07_OPTIONS":
        return dp07_options()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "ChecklistItemSpec",
    "DP07_AUDIT_REL",
    "DP07_DECISION_FILE",
    "DP07_OPTIONS",
    "apply_dp07_rework",
    "build_dp07_checklist_items",
    "dp07_settled_pages_passed",
    "evaluate_dp07_checklist_items",
    "evaluate_dp07_pages",
]
