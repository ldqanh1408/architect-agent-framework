"""S08.6 step 1a impact SELECTION open/resolve helpers for DP-IMPACT (SPEC_21 S21.4, SPEC_08 S08.6)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.application.change.dp_impact import citing_pages_for_drift
from architect_framework.application.change.drift import drifted_paths
from architect_framework.application.change.recompute import record_change
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.repair_impact import reopen_pages
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import workspace_id_for

IMPACT_SELECTION_OPTIONS: tuple[str, ...] = ("reopen_listed", "reopen_all_citing", "not_now")
IMPACT_SELECTION_QUESTION_ID = "change_impact_choice"


def open_impact_selection(
    workspace_root: Path | str,
    impact_report: Mapping[str, Any],
    *,
    run_id: str = "run-default",
    state_version: int = 0,
    interaction_service: InteractionService | None = None,
) -> dict[str, Any]:
    """Open one S08.6 step 1a SELECTION (``subject_kind='operation'``) with folder and classifier breakdown."""
    root = Path(workspace_root).resolve()
    svc = interaction_service or InteractionService(root)
    by_folder = impact_report.get("by_folder") or {}
    folder_lines = []
    for folder, entry in sorted(by_folder.items()):
        reopen_desc = ", ".join(f"{r['page']} ({r['classified_by']})" for r in entry.get("reopen") or ()) or "none"
        keep_desc = ", ".join(f"{k['page']} ({k['classified_by']})" for k in entry.get("keep") or ()) or "none"
        folder_lines.append(f"{folder}: reopen=[{reopen_desc}]; keep=[{keep_desc}]")
    prompt = "Choose change reopen scope (DP-IMPACT): " + (" | ".join(folder_lines) if folder_lines else "no impacted pages")
    listed_pages = list(impact_report.get("pages") or ())
    citing_pages_all = list(impact_report.get("all_citing_pages") or ())
    options = [
        {"option_id": "reopen_listed", "label": "Reopen listed pages", "detail": ", ".join(listed_pages) or "none"},
        {"option_id": "reopen_all_citing", "label": "Reopen all citing pages", "detail": ", ".join(citing_pages_all) or "none"},
        {"option_id": "not_now", "label": "Not now", "detail": "Keep all pages unchanged; receipt stays stale."},
    ]
    req = svc.raise_request(
        run_id=run_id,
        workspace_id=workspace_id_for(root),
        state_version=state_version,
        subject_digest=str(impact_report["subject_digest"]),
        type="SELECTION",
        question_id=IMPACT_SELECTION_QUESTION_ID,
        prompt_intent=prompt[:400],
        subject_kind="operation",
        options=options,
        select_many=False,
        allow_text=False,
    )
    return {
        "request": req,
        "by_folder": by_folder,
        "subject_digest": impact_report["subject_digest"],
        "will_reopen": list(impact_report.get("will_reopen") or ()),
        "kept": list(impact_report.get("kept") or ()),
    }


def resolve_impact_selection(
    workspace_root: Path | str,
    drift: Mapping[str, Any],
    impact_report: Mapping[str, Any],
    choice: str,
    *,
    request_id: str | None = None,
    state_version: int | None = None,
    interaction_service: InteractionService | None = None,
    idempotency_key: str = "",
    assurance: str = "model_relayed",
    harness: str = "unknown",
) -> dict[str, Any]:
    """Execute the S08.6 step 1a choice (``reopen_listed`` / ``reopen_all_citing`` / ``not_now``)."""
    chosen = str(choice or "").strip()
    if chosen not in IMPACT_SELECTION_OPTIONS:
        raise PipelineError(
            "ERR-INTERACTION-OPTION-UNKNOWN",
            f"Invalid impact selection option {chosen!r}; expected one of {', '.join(IMPACT_SELECTION_OPTIONS)}.",
        )
    root = Path(workspace_root).resolve()
    if request_id is not None:
        svc = interaction_service or InteractionService(root)
        svc.answer(
            request_id,
            option_ids=[chosen],
            state_version=state_version,
            current_subject_digest=str(impact_report["subject_digest"]),
            idempotency_key=idempotency_key,
            assurance=assurance,
            harness=harness,
        )
    if chosen == "not_now":
        return {
            "status": "DEFERRED",
            "choice": "not_now",
            "reopened": [],
            "kept": list(impact_report.get("known_pages") or ()),
            "receipt_status": "STALE",
        }
    target_pages = (
        citing_pages_for_drift(root, drift)
        if chosen == "reopen_all_citing"
        else list(impact_report.get("pages") or ())
    )
    paths = drifted_paths(drift)
    reopened = (
        reopen_pages(root, {p: [f"source_changed:{src}" for src in paths] or [f"dp_impact:{chosen}"] for p in target_pages})
        if target_pages
        else []
    )
    impact_entry = {
        "obligations": list(impact_report.get("obligations") or ()),
        "pages": list(target_pages),
        "tasks": list(target_pages),
        "unmapped": list(impact_report.get("unmapped") or ()),
    }
    change = record_change(root, drift, impact_entry, reopened) if reopened else None
    kept = sorted(set(impact_report.get("known_pages") or ()) - set(reopened))
    return {
        "status": "CHANGE_OPEN" if reopened else "NO_REOPEN",
        "choice": chosen,
        "reopened": reopened,
        "kept": kept,
        "change": change,
        "reharvest_required": bool(impact_report.get("reharvest_required")),
        "reopen_target": impact_report.get("reopen_target"),
    }


__all__ = [
    "IMPACT_SELECTION_OPTIONS",
    "IMPACT_SELECTION_QUESTION_ID",
    "open_impact_selection",
    "resolve_impact_selection",
]
