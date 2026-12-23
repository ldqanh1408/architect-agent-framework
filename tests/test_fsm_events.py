"""P06-06: S02.4 FSM advance events, source/target enforcement, and journal payloads."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml

from architect_framework.application.fsm.run_fsm import ADVANCE_EVENT_PAYLOADS, RunFSM
from architect_framework.application.stages.registry import StageRequest
from architect_framework.application.stages.stage4_lineage import MAX_HEAL_ROUNDS
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from tests.e2e.critic_support import finding, project_at_stage4, run_critic
from tests.e2e.critic_worker import critic_worker

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
SURFACE_SCHEMA = json.loads((CONTRACTS / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
EVENT_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/journal_event", "$defs": SURFACE_SCHEMA["$defs"]}
)

S02_4_EVENTS = (
    "COMPLETED",
    "AWAITING.user",
    "ANSWERED",
    "APPROVED",
    "REJECTED",
    "DEFERRED",
    "REWORK",
    "FINALIZED",
    "REOPENED",
    "BLOCKED",
    "RESOLVED",
    "STOPPED",
    "RESUMED",
)


def _read_events(ws: Path) -> list[dict[str, Any]]:
    path = layout_for(ws).path("events")
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _reach_state(fsm: RunFSM, states: tuple[str, ...]) -> None:
    for st in states:
        fsm.transition_to(st, f"setup->{st}", expected_version=fsm.state_version)


def test_contract_declares_s02_4_advance_events_and_payloads() -> None:
    doc = yaml.safe_load((CONTRACTS / "pipeline-fsm.yml").read_text(encoding="utf-8"))
    advance_events = set(doc.get("advance_events") or [])
    assert {"ANSWERED", "APPROVED", "REJECTED", "DEFERRED", "REWORK", "FINALIZED", "REOPENED", "RESOLVED", "RESUMED"} <= advance_events
    advance = doc["advance"]
    assert advance["STAGE2_AWAITING_TREE_APPROVAL"]["REJECTED"] == "STAGE2_TREE_PROPOSED"
    assert advance["STAGE2_AWAITING_TREE_APPROVAL"]["DEFERRED"] == "STAGE2_AWAITING_TREE_APPROVAL"
    assert advance["STAGE4_VERIFICATION_AND_JEV"]["REWORK"] == "STAGE3_WAVE_AUTHORING"
    assert advance["BLOCKED_NEEDS_HUMAN"]["RESOLVED"] == "resume_state"
    assert advance["STOPPED_BY_USER"]["RESUMED"] == "resume_state"
    assert advance["FINALIZED_DONE"]["REOPENED"] == "STAGE3_WAVE_AUTHORING"
    assert set(ADVANCE_EVENT_PAYLOADS) >= set(S02_4_EVENTS)


def test_pending_texts_point_to_ask_user_without_retired_cli_flags() -> None:
    doc = yaml.safe_load((CONTRACTS / "pipeline-fsm.yml").read_text(encoding="utf-8"))
    pending = doc["pending"]
    for state_name in ("STAGE0_AWAITING_CLARIFICATION", "STAGE2_AWAITING_TREE_APPROVAL"):
        row = pending[state_name]
        rendered = json.dumps(row)
        assert "architect-cli approve" not in rendered
        assert "--answer" not in rendered
        assert "architect_ask_user" in row["command"]


def test_s02_4_events_move_exact_states_and_append_journal() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        fsm = RunFSM(CONTRACTS, ws)

        # COMPLETED: UNINITIALIZED -> STAGE0_PROBING
        assert fsm.apply_event("COMPLETED", "stage0 started", expected_version=fsm.state_version, actor="runtime", stage="stage0") == "STAGE0_PROBING"
        # AWAITING.user: STAGE0_PROBING -> STAGE0_AWAITING_CLARIFICATION
        assert fsm.apply_event("AWAITING.user", "need clarification", expected_version=fsm.state_version, actor="stage0", request_id="req-1") == "STAGE0_AWAITING_CLARIFICATION"
        # ANSWERED with reprobe=True -> STAGE0_PROBING
        assert fsm.apply_event("ANSWERED", "answer changed facts", expected_version=fsm.state_version, actor="user", request_id="req-1", reprobe=True) == "STAGE0_PROBING"
        # COMPLETED: STAGE0_PROBING -> STAGE1_HARVESTING -> STAGE2_TREE_PROPOSED -> STAGE2_AWAITING_TREE_APPROVAL
        assert fsm.apply_event("COMPLETED", "probe done", expected_version=fsm.state_version, actor="runtime", stage="stage0") == "STAGE1_HARVESTING"
        assert fsm.apply_event("COMPLETED", "harvest done", expected_version=fsm.state_version, actor="runtime", stage="stage1") == "STAGE2_TREE_PROPOSED"
        assert fsm.apply_event("COMPLETED", "tree proposed", expected_version=fsm.state_version, actor="runtime", stage="stage2") == "STAGE2_AWAITING_TREE_APPROVAL"

        # REJECTED: STAGE2_AWAITING_TREE_APPROVAL -> STAGE2_TREE_PROPOSED
        assert fsm.apply_event("REJECTED", "split api domain", expected_version=fsm.state_version, actor="user", plan_digest="d1", request_id="req-2") == "STAGE2_TREE_PROPOSED"
        assert fsm.apply_event("COMPLETED", "tree re-proposed", expected_version=fsm.state_version, actor="runtime", stage="stage2") == "STAGE2_AWAITING_TREE_APPROVAL"

        # STOPPED -> STOPPED_BY_USER, RESUMED -> STAGE2_AWAITING_TREE_APPROVAL
        assert fsm.apply_event("STOPPED", "user pause", expected_version=fsm.state_version, actor="operator", leases_revoked=0) == "STOPPED_BY_USER"
        assert fsm.apply_event("RESUMED", "operator resume", expected_version=fsm.state_version, actor="operator") == "STAGE2_AWAITING_TREE_APPROVAL"

        # APPROVED -> STAGE3_WAVE_AUTHORING -> COMPLETED -> STAGE4_VERIFICATION_AND_JEV
        assert fsm.apply_event("APPROVED", "plan approved", expected_version=fsm.state_version, actor="user", plan_digest="d2", request_id="req-3") == "STAGE3_WAVE_AUTHORING"
        assert fsm.apply_event("COMPLETED", "waves authored", expected_version=fsm.state_version, actor="runtime", stage="stage3") == "STAGE4_VERIFICATION_AND_JEV"

        # REWORK: STAGE4_VERIFICATION_AND_JEV -> STAGE3_WAVE_AUTHORING
        assert fsm.apply_event("REWORK", "critic finding on overview", expected_version=fsm.state_version, actor="critic", attempt=1, reopen=["architecture/overview.md"]) == "STAGE3_WAVE_AUTHORING"
        assert fsm.apply_event("COMPLETED", "reworked waves", expected_version=fsm.state_version, actor="runtime", stage="stage3") == "STAGE4_VERIFICATION_AND_JEV"

        # BLOCKED -> BLOCKED_NEEDS_HUMAN, RESOLVED -> STAGE4_VERIFICATION_AND_JEV
        assert fsm.apply_event(
            "BLOCKED",
            "critic blocked",
            expected_version=fsm.state_version,
            actor="stage4",
            code="ERR-CRITIC-BLOCKED",
            artifact=".aaf/blocked/critic-blocked.json",
            next_command="architect-cli step --rerun",
            marker="critic-blocked",
        ) == "BLOCKED_NEEDS_HUMAN"
        assert fsm.apply_event(
            "RESOLVED",
            "resolved marker critic-blocked",
            expected_version=fsm.state_version,
            actor="operator",
            marker="critic-blocked",
        ) == "STAGE4_VERIFICATION_AND_JEV"

        # FINALIZED -> FINALIZED_DONE
        assert fsm.apply_event("FINALIZED", "receipt signed", expected_version=fsm.state_version, actor="runtime", receipt_id="rcpt-1") == "FINALIZED_DONE"
        # REOPENED (default) -> STAGE3_WAVE_AUTHORING; and REOPENED (sources_changed=True) -> STAGE1_HARVESTING
        assert fsm.apply_event("REOPENED", "page reopened", expected_version=fsm.state_version, actor="operator", reopen=["architecture/overview.md"]) == "STAGE3_WAVE_AUTHORING"
        assert fsm.apply_event("COMPLETED", "re-authored", expected_version=fsm.state_version, actor="runtime", stage="stage3") == "STAGE4_VERIFICATION_AND_JEV"
        assert fsm.apply_event("FINALIZED", "re-finalized", expected_version=fsm.state_version, actor="runtime", receipt_id="rcpt-2") == "FINALIZED_DONE"
        assert fsm.apply_event("REOPENED", "sources drifted", expected_version=fsm.state_version, actor="operator", sources_changed=True) == "STAGE1_HARVESTING"

        events = _read_events(ws)
        assert len(events) == 21
        versions = [e["state_version"] for e in events]
        assert versions == list(range(2, 23))
        for ev in events:
            EVENT_VALIDATOR.validate(ev)
            assert ev["run_id"] == fsm.ensure_run_id()
            assert isinstance(ev["state_version"], int)
            assert ev["actor"]
            assert ev["fsm_event"] in S02_4_EVENTS
        by_event = {e["fsm_event"]: e for e in events}
        assert by_event["REJECTED"]["actor"] == "user" and by_event["REJECTED"]["plan_digest"] == "d1"
        assert by_event["REWORK"]["attempt"] == 1 and by_event["REWORK"]["reopen"] == ["architecture/overview.md"]
        assert by_event["RESOLVED"]["marker"] == "critic-blocked"
        assert by_event["RESUMED"]["resume_state"] == "STAGE2_AWAITING_TREE_APPROVAL"
        assert by_event["FINALIZED"]["receipt_id"] == "rcpt-2"


def test_deferred_keeps_state_and_version_and_appends_event() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        fsm = RunFSM(CONTRACTS, ws)
        _reach_state(
            fsm,
            ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL"),
        )
        ver_before = fsm.state_version
        events_before = _read_events(ws)

        result = fsm.apply_event(
            "DEFERRED",
            "user deferred plan approval",
            expected_version=ver_before,
            actor="user",
            plan_digest="digest-123",
            request_id="req-99",
        )
        assert result == "STAGE2_AWAITING_TREE_APPROVAL"
        assert fsm.current_state == "STAGE2_AWAITING_TREE_APPROVAL"
        assert fsm.state_version == ver_before
        events_after = _read_events(ws)
        assert len(events_after) == len(events_before) + 1
        last = events_after[-1]
        EVENT_VALIDATOR.validate(last)
        assert last["fsm_event"] == "DEFERRED"
        assert last["run_id"] == fsm.ensure_run_id()
        assert last["state_version"] == ver_before
        assert last["actor"] == "user"
        assert last["plan_digest"] == "digest-123"
        assert last["request_id"] == "req-99"


def test_s02_4_events_refuse_invalid_sources_and_missing_marker() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        fsm = RunFSM(CONTRACTS, ws)

        # STOPPED is forbidden from UNINITIALIZED
        with pytest.raises(PipelineError):
            fsm.apply_event("STOPPED", "stop before start", expected_version=fsm.state_version, actor="operator")
        assert fsm.current_state == "UNINITIALIZED"
        assert _read_events(ws) == []

        # DEFERRED, REJECTED, REWORK, RESOLVED, RESUMED invalid outside their S02.4 source states
        _reach_state(fsm, ("STAGE0_PROBING", "STAGE1_HARVESTING"))
        for bad_ev in ("DEFERRED", "REJECTED", "REWORK", "RESOLVED", "RESUMED", "APPROVED", "FINALIZED", "REOPENED"):
            ver = fsm.state_version
            count = len(_read_events(ws))
            with pytest.raises(PipelineError):
                fsm.apply_event(bad_ev, "wrong source", expected_version=ver, actor="test", marker="m1")
            assert fsm.current_state == "STAGE1_HARVESTING"
            assert fsm.state_version == ver
            assert len(_read_events(ws)) == count

        # RESOLVED requires marker / reason naming marker and valid resume_state
        fsm.apply_event("BLOCKED", "stage1 failed", expected_version=fsm.state_version, actor="stage1", marker="stage1-evidence-incomplete")
        ver = fsm.state_version
        count = len(_read_events(ws))
        with pytest.raises(PipelineError):
            fsm.apply_event("RESOLVED", "fixed", expected_version=ver, actor="operator")
        assert fsm.current_state == "BLOCKED_NEEDS_HUMAN"
        assert fsm.state_version == ver
        assert len(_read_events(ws)) == count

        # Resolve from blocked marker file's resume_state
        marker_path = layout_for(ws).path("blocked_marker", name="stage1-evidence-incomplete")
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_path.write_text(json.dumps({"stage": "stage1", "resume_state": "STAGE1_HARVESTING"}), encoding="utf-8")
        assert fsm.apply_event(
            "RESOLVED",
            "resolved stage1-evidence-incomplete",
            expected_version=fsm.state_version,
            actor="operator",
            marker="stage1-evidence-incomplete",
        ) == "STAGE1_HARVESTING"

        # STOPPED and BLOCKED are forbidden from FINALIZED_DONE
        _reach_state(
            fsm,
            ("STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL", "STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV", "FINALIZED_DONE"),
        )
        ver = fsm.state_version
        for forbidden in ("STOPPED", "BLOCKED"):
            with pytest.raises(PipelineError):
                fsm.apply_event(forbidden, "after finalize", expected_version=ver, actor="operator")
        assert fsm.current_state == "FINALIZED_DONE"
        assert fsm.state_version == ver


def test_stage4_handler_emits_rework_and_blocked_metadata() -> None:
    page = "architecture/00-plan/concern-inventory.md"
    critic = critic_worker((("FAIL", [finding(page)]), ("FAIL", [finding(page)]), ("FAIL", [finding(page)]), ("FAIL", [finding(page)])))
    driver, project = project_at_stage4({"review": critic})
    run_critic(driver)

    service = StageExecutionService(project, contracts_repo=ContractRepository(ROOT))
    out_rework = service.execute_current_stage("STAGE4_VERIFICATION_AND_JEV", run_id="run-rework", rerun=True)
    assert out_rework["status"] == "AWAITING_CRITIC"
    assert out_rework["fsm_event"] == "REWORK"
    assert out_rework["rework"]["rework_rounds"] == 1
    assert out_rework["rework"]["prior_findings"][0]["target_page"] == page

    # Exhaust remaining rework rounds
    for _ in range(MAX_HEAL_ROUNDS):
        if driver.call("architect_runs_observe")["current_state"] == "STAGE3_WAVE_AUTHORING":
            driver.run_worker(driver.call("architect_run_step")["action"])
        run_critic(driver)

    out_blocked = StageExecutionService(project, contracts_repo=ContractRepository(ROOT)).registry.handler("stage4").run(
        StageRequest(run_id="run-rework")
    )
    assert out_blocked["status"] == "BLOCKED"
    assert out_blocked["fsm_event"] == "BLOCKED"
