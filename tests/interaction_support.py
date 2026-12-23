"""Raise an interaction request on an in-process server the way a step would (P02-11), for tests that call the tool directly.

A test that forces the run into a state, or asks a question no stage asks, still has to answer a request: the answer names a
`request_id`, never a question id and a string. These helpers raise the request through the leader (`ask`), the one place the
runtime raises them, so the request carries the run's real id, state version and plan digest.
"""

from __future__ import annotations

from typing import Any, Mapping


def raise_for(server: Any, question_id: str, *, prompt: str = "A test question.", **question: Any) -> dict[str, Any]:
    """The open request for `question_id`: the one the run already raised, else one raised now (a plain stage question)."""
    for request in server.leader.interactions.open_requests():
        if request["question_id"] == question_id:
            return dict(request)
    envelope = server.leader.ask("test", {"id": question_id, "prompt": prompt, **question})
    return dict(envelope.question or {})


def answer_with(server: Any, question_id: str, answer: str, **question: Any) -> dict[str, Any]:
    """Raise the request for `question_id`, then answer it the way its type asks: an option for an approval or a selection, else text."""
    request = raise_for(server, question_id, **question)
    return server.architect_ask_user(**answer_arguments(request, answer))


def answer_arguments(request: Mapping[str, Any], answer: str) -> dict[str, Any]:
    arguments: dict[str, Any] = {"request_id": request["request_id"]}
    if request["type"] == "APPROVAL":
        arguments["option_id"] = "approve"
    elif request["type"] == "SELECTION":
        arguments["option_id"] = answer
    else:
        arguments["text"] = answer
    return arguments


def record_approval(
    workspace: Any,
    preview: Mapping[str, Any],
    option: str = "approve",
    *,
    text: str | None = None,
    assurance: str = "model_relayed",
    harness: str = "test-harness",
    run_id: str = "run-test",
) -> dict[str, Any]:
    """The person's answer to an approval request over `preview`'s digest, recorded as the runtime records it (P02-12).

    For tests of the stages that need an approved plan without driving the whole run: it raises the request and records the answer
    through `InteractionService`, so the answer the plan is approved by is a real record, not a flag.
    """
    from pathlib import Path

    from architect_framework.application.interaction_service import InteractionService
    from architect_framework.domain.models import interaction as model

    service = InteractionService(Path(workspace))
    request = service.raise_request(
        run_id=run_id,
        workspace_id="ws-test",
        state_version=1,
        subject_digest=str(preview["digest"]),
        type="APPROVAL",
        question_id="approve_tree",
        prompt_intent="Approve the plan with this digest.",
        subject_kind="plan",
        options=model.approval_options(),
    )
    return dict(
        service.answer(
            request["request_id"],
            option_ids=[option],
            text=text,
            assurance=assurance,
            harness=harness,
            state_version=1,
            current_subject_digest=str(preview["digest"]),
        )["answer"]
    )
