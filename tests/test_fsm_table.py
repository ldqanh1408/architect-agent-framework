"""P06-05: FSM transition table v1 (SPEC_02 S02.2, S02.3).

Verifies:
- AC1: contracts/pipeline-fsm.yml allowed_transitions equals S02.3 (no STAGE2_TREE_PROPOSED -> STAGE3_WAVE_AUTHORING;
  FINALIZED_DONE -> STAGE1_HARVESTING added; STOPPED_BY_USER and BLOCKED_NEEDS_HUMAN can resume to waiting states).
- AC2: attempting to skip STAGE2_AWAITING_TREE_APPROVAL raises ERR-TREE-NOT-APPROVED.
- AC3: stopping and resuming at STAGE2_AWAITING_TREE_APPROVAL returns to STAGE2_AWAITING_TREE_APPROVAL with the
  exact same approval request OPEN and answerable.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest
import yaml

from architect_framework.application.fsm.advance_table import AdvanceTable
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.interaction_service import InteractionService
from architect_framework.domain.errors import SecurityError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"

S02_2_STATES = [
    "UNINITIALIZED",
    "STAGE0_PROBING",
    "STAGE0_AWAITING_CLARIFICATION",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "STAGE3_WAVE_AUTHORING",
    "STAGE4_VERIFICATION_AND_JEV",
    "FINALIZED_DONE",
    "STOPPED_BY_USER",
    "BLOCKED_NEEDS_HUMAN",
]

S02_3_TABLE: dict[str, set[str]] = {
    "UNINITIALIZED": {"STAGE0_PROBING", "BLOCKED_NEEDS_HUMAN"},
    "STAGE0_PROBING": {
        "STAGE0_AWAITING_CLARIFICATION",
        "STAGE1_HARVESTING",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "STAGE0_AWAITING_CLARIFICATION": {
        "STAGE0_PROBING",
        "STAGE1_HARVESTING",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "STAGE1_HARVESTING": {
        "STAGE2_TREE_PROPOSED",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "STAGE2_TREE_PROPOSED": {
        "STAGE2_AWAITING_TREE_APPROVAL",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "STAGE2_AWAITING_TREE_APPROVAL": {
        "STAGE2_TREE_PROPOSED",
        "STAGE3_WAVE_AUTHORING",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "STAGE3_WAVE_AUTHORING": {
        "STAGE4_VERIFICATION_AND_JEV",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "STAGE4_VERIFICATION_AND_JEV": {
        "FINALIZED_DONE",
        "STAGE3_WAVE_AUTHORING",
        "STOPPED_BY_USER",
        "BLOCKED_NEEDS_HUMAN",
    },
    "FINALIZED_DONE": {
        "STAGE3_WAVE_AUTHORING",
        "STAGE1_HARVESTING",
    },
    "STOPPED_BY_USER": {
        "STAGE0_PROBING",
        "STAGE0_AWAITING_CLARIFICATION",
        "STAGE1_HARVESTING",
        "STAGE2_TREE_PROPOSED",
        "STAGE2_AWAITING_TREE_APPROVAL",
        "STAGE3_WAVE_AUTHORING",
        "STAGE4_VERIFICATION_AND_JEV",
    },
    "BLOCKED_NEEDS_HUMAN": {
        "STAGE0_PROBING",
        "STAGE0_AWAITING_CLARIFICATION",
        "STAGE1_HARVESTING",
        "STAGE2_TREE_PROPOSED",
        "STAGE2_AWAITING_TREE_APPROVAL",
        "STAGE3_WAVE_AUTHORING",
        "STAGE4_VERIFICATION_AND_JEV",
        "STOPPED_BY_USER",
    },
}


def test_pipeline_fsm_table_equals_s02_3() -> None:
    doc = yaml.safe_load((CONTRACTS / "pipeline-fsm.yml").read_text(encoding="utf-8"))
    assert doc["states"] == S02_2_STATES
    raw_transitions = doc["allowed_transitions"]
    assert set(raw_transitions.keys()) == set(S02_3_TABLE.keys())
    for source, expected_targets in S02_3_TABLE.items():
        actual_list = raw_transitions[source]
        assert len(actual_list) == len(set(actual_list)), f"duplicate targets in {source}: {actual_list}"
        assert set(actual_list) == expected_targets, f"mismatch for {source}: {actual_list}"

    table = AdvanceTable.from_contract(doc)
    assert not table.allows("STAGE2_TREE_PROPOSED", "STAGE3_WAVE_AUTHORING")
    assert table.allows("FINALIZED_DONE", "STAGE1_HARVESTING")
    assert table.allows("STOPPED_BY_USER", "STAGE2_AWAITING_TREE_APPROVAL")
    assert table.allows("BLOCKED_NEEDS_HUMAN", "STAGE0_AWAITING_CLARIFICATION")


def test_skipping_approval_raises_err_tree_not_approved(tmp_path: Path) -> None:
    fsm = RunFSM(CONTRACTS, tmp_path)
    for target in ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED"):
        fsm.transition_to(target, "setup", expected_version=fsm.state_version)

    version_before = fsm.state_version
    with pytest.raises(SecurityError) as exc_info:
        fsm.transition_to("STAGE3_WAVE_AUTHORING", "skip approval", expected_version=fsm.state_version)
    assert exc_info.value.code == "ERR-TREE-NOT-APPROVED"
    assert fsm.current_state == "STAGE2_TREE_PROPOSED"
    assert fsm.state_version == version_before


def test_finalized_done_can_transition_to_stage1_harvesting_change_loop(tmp_path: Path) -> None:
    fsm = RunFSM(CONTRACTS, tmp_path)
    for target in (
        "STAGE0_PROBING",
        "STAGE1_HARVESTING",
        "STAGE2_TREE_PROPOSED",
        "STAGE2_AWAITING_TREE_APPROVAL",
        "STAGE3_WAVE_AUTHORING",
        "STAGE4_VERIFICATION_AND_JEV",
        "FINALIZED_DONE",
    ):
        fsm.transition_to(target, "setup", expected_version=fsm.state_version)

    assert fsm.transition_to("STAGE1_HARVESTING", "change loop", expected_version=fsm.state_version) == "STAGE1_HARVESTING"


def _advance_to_awaiting_tree_approval(project: Path) -> HostDriver:
    contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
    driver = HostDriver(project, workers=WORKERS, answers={"contexts": contexts})
    current = driver.call("architect_run_start", goal="document rest backend", profile="standard")
    for _ in range(25):
        if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
            return driver
        if driver.respond(current.get("action") or {}) is None:
            break
        current = driver.call("architect_run_step")
    raise AssertionError(f"failed to reach STAGE2_AWAITING_TREE_APPROVAL; last state={current.get('state')}")


def test_stop_and_resume_at_awaiting_tree_approval_keeps_same_request_open() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = seed_rest_backend_contract(materialize("rest_backend", Path(tmp)), if_codegraph_absent=True)
        driver = _advance_to_awaiting_tree_approval(project)

        open_before = InteractionService(project).open_requests()
        approval_reqs = [r for r in open_before if r["question_id"] == "approve_tree"]
        assert len(approval_reqs) == 1
        req_before = approval_reqs[0]
        assert req_before["status"] == "OPEN"
        preview = json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        assert req_before["subject_digest"] == preview["digest"]

        stopped = driver.call("architect_runs_control", action="stop")
        assert stopped["state"] == "STOPPED_BY_USER"

        resumed = driver.call("architect_runs_control", action="resume")
        assert resumed["state"] == "STAGE2_AWAITING_TREE_APPROVAL"

        open_after = InteractionService(project).open_requests()
        assert len(open_after) == 1
        assert open_after[0]["request_id"] == req_before["request_id"]
        assert open_after[0]["status"] == "OPEN"
        assert open_after[0]["subject_digest"] == req_before["subject_digest"]

        stepped = driver.call("architect_run_step")
        assert stepped["status"] == "AWAITING_USER"
        assert stepped["state"] == "STAGE2_AWAITING_TREE_APPROVAL"
        assert stepped["action"]["question"]["request_id"] == req_before["request_id"]
        assert stepped["action"]["question"]["subject_digest"] == req_before["subject_digest"]

        approved = driver.call("architect_ask_user", request_id=req_before["request_id"], option_id="approve")
        assert approved["approval_verified"] is True
        assert approved["state"] == "STAGE3_WAVE_AUTHORING"


def test_block_and_resume_at_awaiting_clarification_returns_to_waiting_state() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        project = materialize("documents_only_brief", Path(tmp))
        server = ArchitectMcpServer(project, reviewer_rail=False, harness="dsh")
        started = server.architect_run_start(goal="document it")
        assert started["state"] == "STAGE0_AWAITING_CLARIFICATION"

        open_before = InteractionService(project).open_requests()
        assert len(open_before) == 1
        req_before = open_before[0]

        server.fsm.apply_event("BLOCKED", "simulated block", expected_version=server.fsm.state_version, actor="stage0", marker="sim-block")
        server.fsm.apply_event("RESOLVED", "resolved sim-block", expected_version=server.fsm.state_version, actor="runtime", marker="sim-block")
        assert server.fsm.current_state == "STAGE0_AWAITING_CLARIFICATION"

        open_after = InteractionService(project).open_requests()
        assert [r["request_id"] for r in open_after] == [req_before["request_id"]]
        assert open_after[0]["status"] == "OPEN"
        assert open_after[0]["subject_digest"] == req_before["subject_digest"]

        stepped = server.architect_run_step()
        assert stepped["status"] == "AWAITING_USER"
        assert stepped["state"] == "STAGE0_AWAITING_CLARIFICATION"
        assert stepped["action"]["question"]["request_id"] == req_before["request_id"]

        if req_before.get("options"):
            answered = server.architect_ask_user(
                request_id=req_before["request_id"], option_id=req_before["options"][0]["option_id"]
            )
        else:
            answered = server.architect_ask_user(request_id=req_before["request_id"], text="orders, billing")
        assert answered["status"] == "ANSWER_RECORDED"
        assert answered["state"] in ("STAGE0_AWAITING_CLARIFICATION", "STAGE1_HARVESTING")
