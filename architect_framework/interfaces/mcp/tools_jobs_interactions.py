"""Interaction answer and host-session-log attestation helpers for ``JobTools``."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Mapping, Sequence

_LOG = logging.getLogger(__name__)

from architect_framework.application.job_check_runners import handle_job_result_rejected_answer
from architect_framework.application.run_service_recovery import recover_awaiting_interaction_step
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.interfaces.mcp.tools_jobs_proposals import (
    PROPOSAL_CONFLICT_PREFIX,
    answer_proposal_conflict,
    repair_replayed_proposal_conflict,
)
from architect_framework.application.stages.stage2_decision import (
    QUESTION_CLASS_PREFIX,
    QUESTION_ID as PLANE_QUESTION_ID,
    QUESTION_TASK_ID,
)


def execute_answer_interaction(
    tools: Any,
    request_id: str,
    option_ids: Sequence[str],
    text: str | None,
    idempotency_key: str | None,
    assurance: str,
) -> dict[str, Any]:
    if hasattr(tools, "run_service"):
        tools.run_service.recover_workspace()
    interactions = tools.leader.interactions
    asked = interactions.get(request_id)
    subject = interactions.current_plan_digest() or "" if asked is not None and asked["subject_kind"] == "plan" else None
    state_before_answer = tools.fsm.current_state
    checked = interactions.check(
        request_id,
        option_ids=option_ids,
        text=text,
        state_version=tools.fsm.active_state_version(int(asked["state_version"])) if asked is not None else tools.fsm.state_version,
        current_subject_digest=subject,
    )
    request = checked["request"]
    question_id = str(request["question_id"])
    if checked["replayed"]:
        base = {"status": "ANSWER_RECORDED", "request_id": request_id, "question_id": question_id, "answer": checked["answer"]}
        repair_plan_approval(tools, request, checked["answer"])
        repair_replayed_proposal_conflict(tools, request, checked["answer"])
        if tools.fsm.current_state == "STAGE2_AWAITING_TREE_APPROVAL" and list(checked["answer"].get("option_ids") or []) == ["approve"] and tools.leader.plan_approved():
            tools.leader.step({})
        elif tools.fsm.current_state == "STAGE0_AWAITING_CLARIFICATION" and hasattr(tools, "run_service"):
            recover_awaiting_interaction_step(tools.run_service, tools.active_harness_id)
        return {**base, "replayed": True, "state": tools.fsm.current_state}
    chosen = checked["chosen"]
    if question_id == "approve_tree" and request["type"] == "APPROVAL" and state_before_answer == "STAGE2_AWAITING_TREE_APPROVAL":
        return answer_plan_approval(tools, checked, idempotency_key or "", assurance)
    recorded = interactions.record(
        checked, idempotency_key=idempotency_key or "", assurance=assurance, harness=tools.active_harness_id or "unknown"
    )
    answer = recorded["answer"]
    base = {"status": "ANSWER_RECORDED", "request_id": request_id, "question_id": question_id, "answer": answer}
    # KRN-014 (P0): human_attested=True ONLY with valid host session-log evidence
    # (actor/identity corroborated); otherwise stays unattested.
    attestation = check_host_log_evidence(tools, question_id, None)
    if question_id == "job_result_rejected" or question_id.startswith("job_result_rejected:"):
        return handle_job_result_rejected_answer(tools, question_id, chosen, base, attestation)
    if question_id.startswith(PROPOSAL_CONFLICT_PREFIX):
        return answer_proposal_conflict(
            tools, question_id=question_id, chosen=chosen, answer=answer, base=base, attestation=attestation
        )
    said = str(answer.get("text") or ",".join(chosen))
    stage_output: dict[str, Any] = {"question_id": question_id, "answer": said}
    if state_before_answer == "STAGE2_TREE_PROPOSED" and (
        question_id in (PLANE_QUESTION_ID, QUESTION_TASK_ID) or question_id.startswith(QUESTION_CLASS_PREFIX)
    ):
        decided = tools.stage_execution.stage2_planner().answer_decision(said, question_id=question_id)
        if decided["status"] != "DECIDED":
            follow_up = decided.get("question") or {}
            ans_status = (
                "ANSWER_RECORDED"
                if follow_up.get("selection_stage") == "page_class" and follow_up.get("base_class")
                else "ANSWER_REJECTED"
            )
            return rejected_answer(tools, base, ans_status, decided["reasons"], "stage2", decided["question"])
        # The plan is solved again with the decision; the relay then asks for its approval.
        stage_output = tools.stage_execution.execute_current_stage(
            state_before_answer, run_id=tools.fsm.ensure_run_id(), rerun=True
        )
    if state_before_answer == "STAGE0_AWAITING_CLARIFICATION":
        step = tools.stage_execution.decision.answer_question(question_id, said)
        if step is not None:
            return rejected_answer(tools, base, step["status"], step["reasons"], "stage0", step["question"])
    envelope = tools.leader.step(stage_output)
    return {
        **base,
        "replayed": False,
        "human_attested": attestation["human_attested"],
        "approval_verified": False,
        "attestation_source": attestation["source"],
        "state": tools.fsm.current_state,
        "action": envelope.to_dict(),
    }


def answer_plan_approval(tools: Any, checked: Mapping[str, Any], idempotency_key: str, assurance: str) -> dict[str, Any]:
    """The answer to the approval request over the plan digest (SPEC_03 S03.2 step 5, SPEC_02 S02.4).

    approve -> the plan is approved for exactly this digest and the run moves on; reject -> back to STAGE2_TREE_PROPOSED with the
    reason on record; defer -> nothing changes and the request stays open (nothing is recorded, so the person can still answer it).
    """
    request, chosen = checked["request"], checked["chosen"]
    base = {"request_id": request["request_id"], "question_id": request["question_id"], "replayed": False}
    planner = tools.stage_execution.stage2_planner()
    if chosen == ["defer"]:
        envelope = tools.leader.step({})
        return {**base, "status": "DEFERRED", "state": tools.fsm.current_state, "action": envelope.to_dict()}
    if chosen == ["approve"]:
        planner.assert_approvable()  # an open decision or an edited plan refuses here, before the answer counts
    recorded = tools.leader.interactions.record(
        checked, idempotency_key=idempotency_key, assurance=assurance, harness=tools.active_harness_id or "unknown"
    )
    answer = recorded["answer"]
    base["answer"] = answer
    if chosen == ["reject"]:
        envelope = tools.leader.reject_plan(str(answer.get("text") or "the plan was rejected"))
        return {**base, "status": "PLAN_REJECTED", "state": tools.fsm.current_state, "action": envelope.to_dict()}
    planner.handle_approval_action("approve", approval_answer=answer)
    envelope = tools.leader.step({})
    return {
        **base,
        "status": "ANSWER_RECORDED",
        "approval_verified": tools.fsm.current_state == "STAGE3_WAVE_AUTHORING",
        "human_attested": check_host_log_evidence(tools, str(request["question_id"]), None)["human_attested"],
        "state": tools.fsm.current_state,
        "action": envelope.to_dict(),
    }


def repair_plan_approval(tools: Any, request: Mapping[str, Any], answer: Mapping[str, Any]) -> None:
    """A replayed `approve` finishes what a crash between recording the answer and approving the plan left undone."""
    if request["type"] != "APPROVAL" or list(answer.get("option_ids") or []) != ["approve"]:
        return
    if tools.fsm.current_state != "STAGE2_AWAITING_TREE_APPROVAL":
        return
    planner = tools.stage_execution.stage2_planner()
    if planner.approved_request_id() != request["request_id"] and request["subject_digest"] == planner.current_digest():
        planner.handle_approval_action("approve", approval_answer=answer)


def rejected_answer(
    tools: Any, base: Mapping[str, Any], status: str, reasons: Any, stage: str, question: Any
) -> dict[str, Any]:
    """The stage did not accept what was answered (or has a next question): the person is asked again with a fresh request."""
    reopened = tools.leader.ask(stage, question)
    return {
        **base,
        "status": status,
        "replayed": False,
        "reasons": reasons,
        "state": tools.fsm.current_state,
        "action": reopened.to_dict(),
    }


def check_host_log_evidence(
    tools: Any, question_id: str, host_session_log: Mapping[str, Any] | str | None
) -> dict[str, Any]:
    """KRN-014: cross-check the host session log; only a valid entry (actor/identity,
    session_id, matching question_id) yields human_attested."""
    # 1) Explicit in-memory host log record, validated by the session auditor.
    if isinstance(host_session_log, Mapping):
        return tools.session_auditor.attest(
            question_id, "", host_session_log=host_session_log, harness=tools.active_harness_id
        )
    # 2) On-disk session logs: explicit path, then the workspace session log.
    candidates: list[Path] = []
    if isinstance(host_session_log, (str, Path)):
        candidates.append(Path(host_session_log))
    candidates.append(tools.layout.path("session_log"))
    for cand in candidates:
        found = session_log_entry(tools, cand, question_id)
        if found is not None:
            return found
    # 3) Harness home session logs per contracts/harnesses/*.yml session_log spec.
    return tools.session_auditor.attest(question_id, "", host_session_log=None, harness=tools.active_harness_id)


def session_log_entry(tools: Any, candidate: Path, question_id: str) -> dict[str, Any] | None:
    try:
        if is_secret_path(candidate) or not candidate.is_file():
            return None
        for line in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except ValueError as exc:
                _LOG.debug("Skipping non-JSON session log line in %s: %s", candidate, exc)
                continue
            if tools.session_auditor._valid_entry(ev, question_id):
                return {
                    "human_attested": True,
                    "source": "workspace_session_log",
                    "session_id": ev.get("session_id"),
                }
    except OSError as exc:
        _LOG.debug("Could not read session log %s: %s", candidate, exc)
        return None
    return None


__all__ = [
    "answer_plan_approval",
    "check_host_log_evidence",
    "execute_answer_interaction",
    "rejected_answer",
    "repair_plan_approval",
    "session_log_entry",
]
