"""M10-08: one journal event schema and the run index layout keys (decision D-26, plan section 7.6).

The schema accepts what the code writes today (version 1: state_transition, source_change) and the eight event kinds
of the run journal (version 2). Layout keys give the run index a path through the layout authority.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import jsonschema
import pytest
import yaml

from architect_framework.application.workspace_layout import layout_for
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_stage1_audit_flow import ORDERS

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
EVENT = jsonschema.Draft202012Validator({"$ref": "#/$defs/journal_event", "$defs": SCHEMA["$defs"]})
INDEX = jsonschema.Draft202012Validator({"$ref": "#/$defs/run_index", "$defs": SCHEMA["$defs"]})
EIGHT = [
    "transition",
    "stage_started",
    "stage_ended",
    "job_dispatched",
    "job_completed",
    "decision",
    "approval",
    "control",
]

SAMPLES = {
    "transition": {"from": "STAGE0_PROBING", "to": "STAGE1_HARVESTING", "revision": 3, "reason": "probe accepted"},
    "stage_started": {"stage": "stage1"},
    "stage_ended": {"stage": "stage1", "outcome": "COMPLETED", "duration_ms": 1200, "code": None},
    "job_dispatched": {"job_id": "wave:batch_1", "lease_id": "l-1"},
    "job_completed": {"job_id": "wave:batch_1", "pages_committed": 4},
    "decision": {"point": "DP-05", "rail": "B", "verdict": "pass"},
    "approval": {"method": "operator_attestation", "plan_digest": "d" * 64, "key_id": "0123456789abcdef"},
    "control": {"action": "stop", "actor": "operator"},
}


def v2(kind: str, **changes: object) -> dict[str, object]:
    return {
        "schema_version": "aaf-run-event/v2",
        "event": kind,
        "run_id": "r-1",
        "timestamp": 1.5,
        **SAMPLES[kind],
        **changes,
    }


FOUR = ["revision", "annotation", "request", "attestation"]  # a person's records, added by task M10-13


def test_the_schema_lists_exactly_the_twelve_kinds_for_version_2() -> None:
    event = SCHEMA["$defs"]["journal_event"]
    version2 = next(
        b for b in event["allOf"] if b["if"]["properties"]["schema_version"].get("const") == "aaf-run-event/v2"
    )
    assert sorted(version2["then"]["properties"]["event"]["enum"]) == sorted([*EIGHT, *FOUR])


@pytest.mark.parametrize("kind", EIGHT)
def test_a_sample_of_each_new_kind_validates(kind: str) -> None:
    EVENT.validate(v2(kind))


@pytest.mark.parametrize("kind", EIGHT)
def test_a_new_kind_without_its_required_field_is_refused(kind: str) -> None:
    broken = v2(kind)
    del broken[SAMPLES_REQUIRED[kind]]
    assert list(EVENT.iter_errors(broken)), kind


SAMPLES_REQUIRED = {
    "transition": "to",
    "stage_started": "stage",
    "stage_ended": "duration_ms",
    "job_dispatched": "job_id",
    "job_completed": "job_id",
    "decision": "verdict",
    "approval": "plan_digest",
    "control": "action",
}


def test_a_version_2_event_needs_a_run_id_and_a_known_kind_and_version_1_kinds_are_not_version_2() -> None:
    assert list(EVENT.iter_errors({k: v for k, v in v2("control").items() if k != "run_id"}))
    assert list(EVENT.iter_errors(v2("control", event="state_transition")))
    assert list(EVENT.iter_errors({**v2("control"), "schema_version": "aaf-run-event/v3"}))


def test_the_events_the_code_writes_today_validate() -> None:
    # Imported here: `change.recompute` and `stages.stage4_receipt` import each other, so the stages load first (finding F-M10-02).
    from architect_framework.application.change.recompute import record_change

    with tempfile.TemporaryDirectory() as tmp:
        project = Path(tmp) / "orders"
        (project / "docs").mkdir(parents=True)
        (project / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
        driver = HostDriver(project, workers=WORKERS, answers={"approve_tree": "approve", "contexts": "orders"})
        driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE3_WAVE_AUTHORING",))
        record_change(
            project,
            {"changed": [{"path": "a.py"}], "added": [], "removed": []},
            {"obligations": ["OB-1"], "pages": ["architecture/a.md"], "tasks": ["architecture/a.md"], "unmapped": []},
            ["architecture/a.md"],
        )
        events = [
            json.loads(line) for line in layout_for(project).path("events").read_text(encoding="utf-8").splitlines()
        ]
    kinds = {event["event"] for event in events}
    assert {"state_transition", "source_change"} <= kinds, kinds
    for event in events:
        EVENT.validate(event)


def test_the_run_index_has_layout_keys_and_a_schema() -> None:
    layout = yaml.safe_load((ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))
    assert layout["paths"]["runs_dir"] == "runs" and layout["paths"]["run_index"] == "runs/index.json"
    with tempfile.TemporaryDirectory() as tmp:
        resolved = layout_for(tmp)
        assert resolved.path("run_index") == resolved.path("runs_dir") / "index.json"
    INDEX.validate(
        {
            "schema_version": "aaf-run-index/v1",
            "runs": [{"run_id": "r-1", "started_at": 1.5, "ended_at": None, "state": "STAGE1_HARVESTING"}],
        }
    )
    assert list(INDEX.iter_errors({"schema_version": "aaf-run-index/v1", "runs": [{"run_id": "r-1"}]}))
