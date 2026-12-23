"""M10-05: the advance table of the FSM contract reproduces every transition the code takes today (D-26).

The table is checked three ways: it is consistent with the legal transitions; the leader's real step takes the
transition the table predicts for each case (and stays where the table has no entry); and every state change in
the recorded golden runs is explained by the table or by a declared control move. A mutated table gives a
different prediction, so the check is not vacuous.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
import yaml

from architect_framework.application.fsm.advance_table import AdvanceTable
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.domain.models.stage_outcome import AWAITING_PARTIES, OutcomeKind
from tests.e2e.golden_support import read_golden

ROOT = Path(__file__).resolve().parents[1]
DOC: dict[str, Any] = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
TABLE = AdvanceTable.from_contract(DOC)
OUTCOME_KEYS = {k.value for k in OutcomeKind if k is not OutcomeKind.AWAITING} | {
    f"AWAITING.{party}" for party in AWAITING_PARTIES
}


def test_the_table_is_consistent_with_the_states_and_the_legal_transitions() -> None:
    for state, row in TABLE.advance.items():
        assert state in TABLE.states, state
        for key, target in row.items():
            assert key in OUTCOME_KEYS | TABLE.advance_events, (state, key)
            if key == "DEFERRED":
                assert target == state, (state, key, target)
            elif target == "resume_state":
                assert DOC["allowed_transitions"][state], (state, key, target)
            else:
                assert target in DOC["allowed_transitions"][state], (state, key, target)
    assert set(TABLE.stage_of_state) <= TABLE.states
    for state, target in TABLE.reopen.items():
        assert target in DOC["allowed_transitions"][state]
    assert {TABLE.block, TABLE.stop} <= TABLE.states


CASES = [
    # state, stage output given to the leader, outcome or event key ("" when none happened), expected next state
    ("UNINITIALIZED", None, "COMPLETED", "STAGE0_PROBING"),
    ("STAGE0_PROBING", {"needs_clarification": True}, "AWAITING.user", "STAGE0_AWAITING_CLARIFICATION"),
    ("STAGE0_PROBING", {}, "COMPLETED", "STAGE1_HARVESTING"),
    ("STAGE0_AWAITING_CLARIFICATION", {"answer": "orders"}, "ANSWERED", "STAGE1_HARVESTING"),
    ("STAGE0_AWAITING_CLARIFICATION", {}, "AWAITING.user", None),
    ("STAGE1_HARVESTING", None, "COMPLETED", "STAGE2_TREE_PROPOSED"),
    ("STAGE2_TREE_PROPOSED", {}, "COMPLETED", "STAGE2_AWAITING_TREE_APPROVAL"),
    ("STAGE2_TREE_PROPOSED", {"awaiting": "user"}, "AWAITING.user", None),
    ("STAGE2_AWAITING_TREE_APPROVAL", {}, "APPROVED", "STAGE3_WAVE_AUTHORING"),  # the application says the plan is approved
    ("STAGE2_AWAITING_TREE_APPROVAL", {}, "", None),  # no approval happened: no event, the run stays
    ("STAGE3_WAVE_AUTHORING", None, "COMPLETED", "STAGE4_VERIFICATION_AND_JEV"),
]


@pytest.mark.parametrize(("state", "output", "key", "expected"), CASES)
def test_the_leader_takes_the_transition_the_table_predicts(
    state: str, output: dict[str, Any] | None, key: str, expected: str | None
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        fsm = RunFSM(ROOT / "contracts", Path(tmp))
        fsm.current_state = state
        # Whether the plan is approved is the application's answer (the person's recorded approval), never the stage output's.
        leader = UltraThinLeader(fsm, plan_approved=lambda: key == "APPROVED", harness_id="dsh")
        leader.step(output)
        predicted = TABLE.next_state(state, key)
        assert predicted == expected
        assert fsm.current_state == (predicted or state)


def _observed_moves() -> list[tuple[str, str, str]]:
    moves: list[tuple[str, str, str]] = []
    for name in ("gj1", "gj3", "gj4", "gj6"):
        previous: str | None = None
        for row in read_golden(name):
            response = row["response"]
            state = response.get("state") if isinstance(response, dict) else None
            if isinstance(state, str) and state in TABLE.states:
                if previous and state != previous:
                    moves.append((name, previous, state))
                previous = state
    return moves


def test_every_state_change_in_the_golden_runs_is_explained_by_the_table_or_a_control_move() -> None:
    moves = _observed_moves()
    assert len(moves) >= 12
    unexplained = [
        move
        for move in moves
        if move[2] not in TABLE.advance_targets(move[1]) | TABLE.control_targets(move[1])
        and move[1] not in {TABLE.block, TABLE.stop}  # leaving a blocked run is the recovery, checked next
    ]
    assert unexplained == []
    recoveries = {(a, b) for _, a, b in moves if a == TABLE.block}
    assert recoveries and all(b in DOC["allowed_transitions"][TABLE.block] for _, b in recoveries)


def test_the_golden_runs_use_every_advance_entry_of_the_happy_path() -> None:
    seen = {(a, b) for _, a, b in _observed_moves()}
    for state, row in TABLE.advance.items():
        if state in {"UNINITIALIZED", TABLE.stop, TABLE.block}:
            continue  # start/stop/blocked recovery are not happy-path moves in gj1/3/4/6
        assert any((state, target) in seen for target in row.values()), state


def test_a_changed_table_changes_the_prediction() -> None:
    mutated = json.loads(json.dumps(DOC))
    mutated["advance"]["STAGE1_HARVESTING"]["COMPLETED"] = "STAGE3_WAVE_AUTHORING"
    changed = AdvanceTable.from_contract(mutated)
    assert changed.next_state("STAGE1_HARVESTING", "COMPLETED") != TABLE.next_state("STAGE1_HARVESTING", "COMPLETED")
    assert TABLE.stage_of("STAGE3_WAVE_AUTHORING") == "stage3" and TABLE.stage_of("FINALIZED_DONE") is None
