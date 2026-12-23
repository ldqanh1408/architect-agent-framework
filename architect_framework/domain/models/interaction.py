"""User interaction request and answer (SPEC_06 S06.1, S06.2; DF-05).

A request is raised by the runtime and shown by the model in the harness chat; an answer is a structured choice. Free text is
never an approval: an APPROVAL answer carries text only together with `reject`. The record shapes are
`contracts/schemas/user-interaction-request.schema.json`; this module holds the vocabulary and the per-type rules that file states,
so the service and the tests read one definition.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

REQUEST_VERSION = "aaf-interaction-request/v1"
ANSWER_VERSION = "aaf-interaction-answer/v1"
STATUS_VERSION = "aaf-interaction-status/v1"

TYPES = ("CLARIFICATION", "SELECTION", "APPROVAL", "CONSENT", "INFORMATION")
SUBJECT_KINDS = ("plan", "decision", "question", "operation", "info")
STATUSES = ("OPEN", "ANSWERED", "EXPIRED", "SUPERSEDED")
ASSURANCES = ("model_relayed", "cli_relayed")

APPROVE, REJECT, DEFER = "approve", "reject", "defer"


def option(option_id: str, label: str, detail: str = "") -> dict[str, str]:
    """One choice. `detail` is omitted when empty (the schema allows a missing detail, not an empty one to be required)."""
    return {"option_id": option_id, "label": label, **({"detail": detail} if detail else {})}


def approval_options() -> list[dict[str, str]]:
    return [
        option(APPROVE, "Approve", "Approve exactly this plan; a later change to it needs a new approval."),
        option(REJECT, "Reject", "Do not approve; say what is wrong in the reason."),
        option(DEFER, "Defer", "Decide later; nothing changes."),
    ]


def consent_options() -> list[dict[str, str]]:
    return [option("allow", "Allow"), option("deny", "Deny")]


def information_options() -> list[dict[str, str]]:
    return [option("ok", "OK")]


def text_allowed(request: Mapping[str, Any], option_ids: Sequence[str]) -> bool:
    """Text goes with a CLARIFICATION, or with the `reject` of an APPROVAL (the reason). Nowhere else (S06.2)."""
    if request.get("allow_text") is True:
        return True
    return request.get("type") == "APPROVAL" and list(option_ids) == [REJECT]


__all__ = [
    "ANSWER_VERSION",
    "APPROVE",
    "ASSURANCES",
    "DEFER",
    "REJECT",
    "REQUEST_VERSION",
    "STATUSES",
    "STATUS_VERSION",
    "SUBJECT_KINDS",
    "TYPES",
    "approval_options",
    "consent_options",
    "information_options",
    "option",
    "text_allowed",
]
