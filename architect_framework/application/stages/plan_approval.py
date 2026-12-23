"""The approval of a plan is a structured answer of the person, recorded, and bound to the plan digest (P02-12, SPEC_03 S03.2 step 5).

Stage 2 opens one APPROVAL request over the digest of the previewed plan (`interaction_service`). The person's `approve` option is a
record in `.aaf/interaction/answers.jsonl`. The preview then carries `approval_request_id` and a copy of that answer, and the run key
signs the whole preview, so a change to the plan or to the approval after the fact shows. Whether a plan is approved is decided here,
in one place: by reading the record, never by a flag a caller passes.

There is no signature of the person's own and no terminal ceremony (SPEC_12 S12.3). The answer says who relayed it
(`assurance`: the model or the command line) and through which harness; the plan digest says what was approved.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.models import interaction as model

METHOD = "interaction_answer"


def approval_fields(answer: Mapping[str, Any]) -> dict[str, Any]:
    """What the preview records about the answer it was approved by."""
    return {
        "approval_method": METHOD,
        "approval_request_id": str(answer.get("request_id") or ""),
        "approval_answer": {
            key: answer[key] for key in ("request_id", "option_ids", "answered_at", "assurance", "harness") if key in answer
        },
    }


def approval_error(workspace_root: Path | str, preview: Mapping[str, Any]) -> str | None:
    """Why `preview` is not an approved plan, or None when it is: an `approve` answer exists for exactly this digest."""
    if preview.get("approved") is not True:
        return "the plan has not been approved"
    if preview.get("approval_method") != METHOD:
        return "the plan was not approved by the person's answer to an approval request"
    request_id = str(preview.get("approval_request_id") or "")
    interactions = InteractionService(workspace_root)
    request, answer = interactions.get(request_id), interactions.answer_of(request_id)
    if request is None or answer is None:
        interaction_dir = Path(layout_for(workspace_root).rel("interaction_requests")).parent.as_posix()
        return f"the approval request or its answer is missing from {interaction_dir}/"
    if request["type"] != "APPROVAL" or request["subject_kind"] != "plan":
        return "the answer is not an answer to a plan approval request"
    if list(answer.get("option_ids") or []) != [model.APPROVE]:
        return "the person's answer to the approval request was not approve"
    if request["subject_digest"] != preview.get("digest"):
        return "the approval was given for another plan digest"
    if preview.get("approval_answer") != approval_fields(answer)["approval_answer"]:
        return "the approval recorded in the plan differs from the answer on record"
    return None


def approved_actor(preview: Mapping[str, Any]) -> str:
    """Who relayed the approval, for the evidence a receipt covers: the harness and how the answer reached the runtime."""
    answer = preview.get("approval_answer") or {}
    harness, assurance = answer.get("harness"), answer.get("assurance")
    return f"{harness}:{assurance}" if harness and assurance else ""


__all__ = ["METHOD", "approval_error", "approval_fields", "approved_actor"]
