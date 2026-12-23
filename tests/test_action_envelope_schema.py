"""M10-10: the action envelope has a schema with a version; hosts see one added field and no removed field (D-26)."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from architect_framework.application.orchestrator import ACTION_ENVELOPE_VERSION, ActionEnvelope
from tests.e2e.golden_scenarios import play

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
ENVELOPE = jsonschema.Draft202012Validator({"$ref": "#/$defs/action_envelope", "$defs": SCHEMA["$defs"]})
# The ten fields every host receives today (milestone M10 baseline, recorded in the golden files before the version).
# What an ASK_USER envelope carries since P02-11 (SPEC_07 S07.1): the stored interaction request.
REQUEST = {
    "request_id": "req-run-1-1",
    "type": "CLARIFICATION",
    "question_id": "contexts",
    "options": [],
    "status": "OPEN",
}
BASELINE_FIELDS = {
    "action",
    "stage",
    "job_id",
    "subagent_prompt",
    "target_agent",
    "write_scopes",
    "question",
    "receipt",
    "details",
    "lease",
}


def test_the_schema_has_the_baseline_fields_plus_exactly_the_version() -> None:
    required = set(SCHEMA["$defs"]["action_envelope"]["required"])
    assert required == BASELINE_FIELDS | {"schema_version"}
    assert set(ActionEnvelope(action="WAIT", stage="s").to_dict()) == required


def test_the_version_in_code_is_the_version_in_the_schema() -> None:
    assert SCHEMA["$defs"]["action_envelope"]["properties"]["schema_version"]["const"] == ACTION_ENVELOPE_VERSION


@pytest.mark.parametrize(
    "envelope",
    [
        ActionEnvelope(action="WAIT", stage="stage1"),
        ActionEnvelope(action="BLOCKED", stage="blocked", details={"reason": "r"}),
        ActionEnvelope(action="ASK_USER", stage="stage0", question=REQUEST),
        ActionEnvelope(action="FINALIZE", stage="stage4", receipt={"status": "PENDING_VERIFICATION"}),
        ActionEnvelope(
            action="DISPATCH",
            stage="stage3",
            job_id="wave:batch_1",
            subagent_prompt="p",
            target_agent="writer",
            write_scopes=["architecture/**"],
            lease={"lease_id": "l"},
        ),
    ],
)
def test_each_kind_of_envelope_validates(envelope: ActionEnvelope) -> None:
    ENVELOPE.validate(envelope.to_dict())


@pytest.mark.parametrize(
    "broken",
    [
        {"action": "GO"},
        {"schema_version": "aaf-action-envelope/v0"},
        {"stage": ""},
        {"action": "DISPATCH", "job_id": None},
        {"action": "ASK_USER", "question": {}},
        {"action": "ASK_USER", "question": {"type": "contexts"}},  # the pre-request shape
    ],
)
def test_a_wrong_envelope_is_refused(broken: dict[str, object]) -> None:
    value = {**ActionEnvelope(action="WAIT", stage="s").to_dict(), **broken}
    assert list(ENVELOPE.iter_errors(value))
    removed = ActionEnvelope(action="WAIT", stage="s").to_dict()
    del removed["lease"]
    assert list(ENVELOPE.iter_errors(removed))


@pytest.mark.parametrize("journey", ["gj1", "gj3"])
def test_every_envelope_a_host_receives_in_a_journey_validates(journey: str) -> None:
    seen = 0
    for call in play(journey):
        response = call["response"]
        action = response.get("action") if isinstance(response, dict) else None
        if isinstance(action, dict):
            ENVELOPE.validate(action)
            seen += 1
    assert seen >= 8
