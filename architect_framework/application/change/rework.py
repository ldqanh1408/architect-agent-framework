"""Targeted rework after a source change (task M7-01, GJ-6).

The changed sources are read again (inventory, signed snapshot, harvest), which makes the ledger current. Only the
pages that cite an impacted obligation are reopened through the repair mechanics (completion identity, lease and critic
lineage apply as for any page); the approved tree and every other page stay as they are. The change is recorded with
the digests before and after and the impacted ids. The audit of the new harvest is a job the next Stage 3 step hands out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.change.drift import detect_drift, drifted_paths
from architect_framework.application.change.impact import citing_pages, compute_impact
from architect_framework.application.change.recompute import record_change
from architect_framework.application.change.section_patch import infer_target_sections
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.repair_impact import reopen_pages
from architect_framework.application.stages.stage4_lineage import BLOCKING as CRITIC_BLOCKING, MAX_HEAL_ROUNDS
from architect_framework.application.stages.stage4_verify import rework_exhausted_question
from architect_framework.application.stages.stage_runner_steps import Stage1Handler
from architect_framework.application.stages.registry import StageRequest
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.identity import workspace_id_for


def _context_pages(runner: Any, obligations: list[str]) -> list[str]:
    """Pages of the contexts whose new obligations no page cites yet (they must be covered by the rework)."""
    root, layout = runner.workspace_root, runner.layout
    ledger = read_state_json(layout.path("canonical_ledger"), "canonical_ledger") or {}
    contexts = {
        str(c.get("context_slug") or "")
        for c in ledger.get("normative_clauses") or []
        if c.get("clause_id") in obligations
    }
    preview = read_state_json(layout.path("tree_preview"), "tree_preview") or {}
    return sorted(
        str(n["path"])
        for n in preview.get("nodes") or []
        if str(n.get("context") or "") in contexts and (root / n["path"]).is_file()
    )


def reopen_change(runner: Any) -> dict[str, Any]:
    """Detect the drift; when there is some, refresh the evidence and reopen exactly the impacted pages."""
    root = runner.workspace_root
    drift = detect_drift(root)
    if drift["status"] != "DRIFT":
        return {"status": drift["status"], "drift": drift, "impact": None, "reopened": []}
    before = compute_impact(root, drift)
    harvest = Stage1Handler(runner).run(StageRequest(run_id=runner.current_run_id(), rerun=True))
    if harvest.get("status") != "AWAITING_AUDIT" and not harvest.get("advance_allowed"):
        return {
            "status": "BLOCKED",
            "drift": drift,
            "impact": before,
            "reopened": [],
            "reason": harvest.get("blocked_reason"),
        }
    after = compute_impact(root, drift)
    uncited = [o for o in after["obligations"] if not citing_pages(root, [o])]
    pages = sorted({*before["pages"], *after["pages"], *_context_pages(runner, uncited)})
    unaffected = sorted(set(after.get("unaffected_pages") or ()) - set(pages))
    reopen_target = "STAGE1_HARVESTING" if after.get("reharvest_required") else ("STAGE3_WAVE_AUTHORING" if pages else None)
    impact = {
        **after,
        "pages": pages,
        "tasks": list(pages),
        "obligations": sorted({*before["obligations"], *after["obligations"]}),
        "unaffected_pages": unaffected,
        "reopen_target": reopen_target,
    }
    paths = drifted_paths(drift)
    reopened = reopen_pages(root, {page: [f"source_changed:{p}" for p in paths] for page in pages})
    entry = record_change(root, drift, impact, reopened)
    return {"status": "CHANGE_OPEN", "change": entry, "drift": drift, "impact": impact, "reopened": reopened}


def reopen_for_findings(
    workspace_root: Path | str,
    findings: Sequence[Mapping[str, Any]],
    *,
    pages: Sequence[str] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Reopen pages named by ``findings`` with line-derived target sections and base revisions (S14.4, S09.3)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    store = RevisionStore(layout, run_id)
    by_page: dict[str, list[Mapping[str, Any]]] = {}
    for finding in findings or ():
        if not isinstance(finding, Mapping):
            continue
        raw = finding.get("target_page") or finding.get("target_path") or finding.get("page")
        if not isinstance(raw, str) or not raw.strip():
            continue
        rel = PathGuard.assert_page_path(raw.strip(), root)
        by_page.setdefault(rel, []).append(finding)
    for raw_page in pages or ():
        rel = PathGuard.assert_page_path(str(raw_page).strip(), root)
        by_page.setdefault(rel, [])
    if not by_page:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "No valid target pages in findings to reopen.")

    reasons: dict[str, list[str]] = {}
    target_sections: dict[str, list[str] | None] = {}
    locked_sections: dict[str, list[str]] = {}
    base_revisions: dict[str, str | None] = {}
    for rel in sorted(by_page):
        page_findings = by_page[rel]
        target = root / rel
        if target.is_file() and not target.is_symlink():
            text = target.read_bytes().decode("utf-8")
            targets, locked = infer_target_sections(text, page_findings)
            head = store.head(rel)
            if head is None:
                head = store.record(rel, text, actor="runtime", reason="rework_base")
            base_revisions[rel] = head.revision_id
        else:
            targets, locked = None, []
            base_revisions[rel] = None
        target_sections[rel] = targets
        locked_sections[rel] = locked
        reasons[rel] = ["critic_finding"]

    reopened = reopen_pages(root, reasons, target_sections=target_sections, base_revisions=base_revisions)
    return {
        "reopened": reopened,
        "target_sections": target_sections,
        "locked_sections": locked_sections,
        "base_revisions": base_revisions,
    }


def schedule_section_rework(
    workspace_root: Path | str,
    findings: Sequence[Mapping[str, Any]],
    *,
    current_round: int = 1,
    max_rounds: int = MAX_HEAL_ROUNDS,
    run_id: str = "run-default",
    state_version: int = 0,
) -> dict[str, Any]:
    """Schedule section-scoped rework bounded by ``max_heal_rounds`` (3); round 4 opens an ASK_USER SELECTION (S14.4, S06.3)."""
    root = Path(workspace_root).resolve()
    if not findings:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Cannot schedule section rework with an empty findings list.")
    failing_pages = sorted(
        {
            PathGuard.assert_page_path(str(f.get("target_page") or f.get("target_path") or f.get("page") or "").strip(), root)
            for f in findings
            if isinstance(f, Mapping) and (f.get("target_page") or f.get("target_path") or f.get("page"))
        }
    )
    if not failing_pages:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Findings must name at least one target page.")
    if current_round > max_rounds:
        code, reason = CRITIC_BLOCKING["EXHAUSTED"]
        question = rework_exhausted_question(
            failing_pages,
            attempt=current_round,
            rounds_used=max_rounds,
            max_rounds=max_rounds,
            findings=findings,
        )
        req = InteractionService(root).raise_for_question(
            question,
            run_id=run_id,
            workspace_id=workspace_id_for(root),
            state_version=state_version,
        )
        return {
            "status": "EXHAUSTED",
            "code": code,
            "reason": reason,
            "round": current_round,
            "max_rounds": max_rounds,
            "reopened": [],
            "interaction_request": req,
        }
    plan = reopen_for_findings(root, findings, pages=failing_pages, run_id=run_id)
    return {"status": "REWORK", "round": current_round, "max_rounds": max_rounds, **plan}


__all__ = ["reopen_change", "reopen_for_findings", "schedule_section_rework"]
