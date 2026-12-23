"""Proposal-conflict human resolution helpers for ``JobTools.architect_ask_user`` (SPEC_09 S09.3, SPEC_06 S06.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from architect_framework.application.change.section_patch import PROPOSAL_RESOLUTION_OPTIONS
from architect_framework.application.documents.commands import DocumentCommands
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.orchestrator import ActionEnvelope
from architect_framework.application.stages.gates import planned_pages_missing
from architect_framework.application.stages.repair_impact import clear_pending_pages, pending_pages, reopen_pages
from architect_framework.application.stages.stage3_wave_audit import retire_wave_baseline
from architect_framework.application.stages.stage3_wave_recovery import reconcile_proposal_resolution_in_wave_baseline
from architect_framework.application.stages.stage_runner import clear_stage_execution
from architect_framework.domain.errors import PipelineError

PROPOSAL_CONFLICT_PREFIX = "proposal_conflict:"


def _advance_stage3_if_ready(
    tools: Any, *, run_id: str, proposal_id: str, page_path: str, option_id: str
) -> ActionEnvelope:
    if tools.fsm.current_state != "STAGE3_WAVE_AUTHORING":
        reconcile_proposal_resolution_in_wave_baseline(tools.workspace_root, proposal_id=proposal_id, page_path=page_path)
        return tools.leader.step({})
    still_open = [
        r
        for r in tools.leader.interactions.open_requests()
        if r["run_id"] == run_id and str(r.get("question_id") or "").startswith(PROPOSAL_CONFLICT_PREFIX)
    ]
    has_preview = tools.layout.path("tree_preview").is_file()
    missing = planned_pages_missing(tools.stage_execution) if has_preview else pending_pages(tools.workspace_root)
    if not still_open and not missing:
        retire_wave_baseline(tools.workspace_root)
        clear_stage_execution(tools.workspace_root)
        return tools.leader.step({})
    reconcile_proposal_resolution_in_wave_baseline(tools.workspace_root, proposal_id=proposal_id, page_path=page_path)
    if still_open:
        return ActionEnvelope(action="ASK_USER", stage="stage3", question=still_open[-1])
    return ActionEnvelope(
        action="WAIT",
        stage="stage3",
        details={"decision": option_id, "proposal_id": proposal_id, "path": page_path, "missing_pages": missing},
    )


def resolve_proposal_conflict(
    tools: Any,
    *,
    proposal_id: str,
    option_id: str,
    answer: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute ``apply_proposal``, ``keep_mine``, or ``reopen_page`` for an open conflict proposal."""
    if option_id not in PROPOSAL_RESOLUTION_OPTIONS:
        raise PipelineError("ERR-INTERACTION-OPTION-UNKNOWN", f"unknown proposal resolution option {option_id!r}")
    run_id = tools.fsm.ensure_run_id()
    commands = DocumentCommands(tools.workspace_root, tools.layout, actor="person", run_id=run_id)
    _, record = commands._proposal(proposal_id)
    page_path = str(record["path"])

    if option_id == "apply_proposal":
        proposal_res = commands.apply_proposal(proposal_id, force=True)
        clear_pending_pages(tools.workspace_root, [page_path])
        envelope = _advance_stage3_if_ready(
            tools, run_id=run_id, proposal_id=proposal_id, page_path=page_path, option_id=option_id
        )
    elif option_id == "keep_mine":
        proposal_res = commands.reject_proposal(proposal_id)
        clear_pending_pages(tools.workspace_root, [page_path])
        envelope = _advance_stage3_if_ready(
            tools, run_id=run_id, proposal_id=proposal_id, page_path=page_path, option_id=option_id
        )
    else:
        proposal_res = commands.reject_proposal(proposal_id)
        head = RevisionStore(tools.layout, run_id).head(page_path)
        head_id = head.revision_id if head is not None else None
        reopen_pages(
            tools.workspace_root,
            {page_path: ["proposal_reopen"]},
            target_sections={page_path: None},
            base_revisions={page_path: head_id} if head_id else None,
            run_id=run_id,
        )
        state_now = tools.fsm.current_state
        if state_now == "STAGE4_VERIFICATION_AND_JEV":
            tools.fsm.apply_event(
                "REWORK",
                f"Reopened {page_path} from proposal {proposal_id}",
                expected_version=tools.fsm.state_version,
                actor="person",
                page_path=page_path,
                proposal_id=proposal_id,
            )
        elif state_now == "FINALIZED_DONE":
            tools.fsm.apply_event(
                "REOPENED",
                f"Reopened {page_path} from proposal {proposal_id}",
                expected_version=tools.fsm.state_version,
                actor="person",
                page_path=page_path,
                proposal_id=proposal_id,
            )
        reconcile_proposal_resolution_in_wave_baseline(tools.workspace_root, proposal_id=proposal_id, page_path=page_path)
        envelope = ActionEnvelope(
            action="WAIT",
            stage="stage3",
            details={
                "decision": "reopen_page",
                "proposal_id": proposal_id,
                "path": page_path,
                "reopened_pages": [page_path],
            },
        )
    return {
        "resolution": option_id,
        "proposal_id": proposal_id,
        "path": page_path,
        "proposal_result": proposal_res,
        "action": envelope,
    }


def answer_proposal_conflict(
    tools: Any,
    *,
    question_id: str,
    chosen: Sequence[str],
    answer: Mapping[str, Any],
    base: Mapping[str, Any],
    attestation: Mapping[str, Any],
) -> dict[str, Any]:
    """Handle non-replayed ``architect_ask_user`` answer for ``proposal_conflict:*``."""
    proposal_id = question_id.split(":", 1)[1]
    res = resolve_proposal_conflict(tools, proposal_id=proposal_id, option_id=str(chosen[0]), answer=answer)
    return {
        **base,
        "replayed": False,
        "human_attested": attestation["human_attested"],
        "approval_verified": False,
        "attestation_source": attestation["source"],
        "resolution": res["resolution"],
        "proposal_id": res["proposal_id"],
        "path": res["path"],
        "proposal_result": res["proposal_result"],
        "state": tools.fsm.current_state,
        "action": res["action"].to_dict(),
    }


def repair_replayed_proposal_conflict(tools: Any, request: Mapping[str, Any], answer: Mapping[str, Any]) -> None:
    """Finish an interrupted ``proposal_conflict:*`` resolution on replay, without re-applying resolved ones."""
    qid = str(request.get("question_id") or "")
    if not qid.startswith(PROPOSAL_CONFLICT_PREFIX):
        return
    proposal_id = qid.split(":", 1)[1]
    chosen = [str(x) for x in (answer.get("option_ids") or ()) if x]
    if not chosen or chosen[0] not in PROPOSAL_RESOLUTION_OPTIONS:
        return
    commands = DocumentCommands(tools.workspace_root, tools.layout, actor="person", run_id=tools.fsm.ensure_run_id())
    _, record = commands._proposal(proposal_id)
    if record.get("state") == "open":
        resolve_proposal_conflict(tools, proposal_id=proposal_id, option_id=chosen[0], answer=answer)


__all__ = [
    "PROPOSAL_CONFLICT_PREFIX",
    "answer_proposal_conflict",
    "repair_replayed_proposal_conflict",
    "resolve_proposal_conflict",
]
