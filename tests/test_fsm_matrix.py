"""P06-07: Full 11x11 FSM transition matrix test (SPEC_02 S02.5).

Reads states and allowed_transitions dynamically from contracts/pipeline-fsm.yml
(no transition table copy in the test) and asserts every (src, dst) pair.
"""

from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import shutil
from typing import Any

import pytest
import yaml

from architect_framework.application.fsm.advance_table import AdvanceTable
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
FSM_CONTRACT_PATH = CONTRACTS / "pipeline-fsm.yml"

CONTRACT_DOC: dict[str, Any] = yaml.safe_load(FSM_CONTRACT_PATH.read_text(encoding="utf-8"))
STATES: list[str] = list(CONTRACT_DOC["states"])
ALLOWED_TRANSITIONS: dict[str, list[str]] = {
    str(k): [str(v) for v in targets] for k, targets in CONTRACT_DOC["allowed_transitions"].items()
}
TABLE = AdvanceTable.from_contract(CONTRACT_DOC)
ALL_PAIRS: list[tuple[str, str]] = [(src, dst) for src in STATES for dst in STATES]


def _shortest_path(start: str, target: str) -> list[str]:
    if start == target:
        return []
    queue: deque[tuple[str, list[str]]] = deque([(start, [])])
    visited = {start}
    while queue:
        cur, path = queue.popleft()
        for nxt in ALLOWED_TRANSITIONS.get(cur, []):
            if nxt == target:
                return [*path, nxt]
            if nxt not in visited:
                visited.add(nxt)
                queue.append((nxt, [*path, nxt]))
    raise AssertionError(f"Unreachable state {target!r} from {start!r}")


PATHS_FROM_INITIAL: dict[str, list[str]] = {state: _shortest_path("UNINITIALIZED", state) for state in STATES}


def _read_text_if_exists(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def _read_events(ws: Path) -> list[dict[str, Any]]:
    path = layout_for(ws).path("events")
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_fsm_contract_has_no_orphan_edges() -> None:
    state_set = set(STATES)
    assert len(STATES) == 11
    assert len(state_set) == 11
    assert set(ALLOWED_TRANSITIONS) == state_set

    for src, targets in ALLOWED_TRANSITIONS.items():
        assert targets, f"State {src!r} has no outgoing transitions"
        assert len(targets) == len(set(targets)), f"Duplicate targets for {src!r}: {targets}"
        assert src not in targets, f"Self-loop declared in allowed_transitions for {src!r}"
        unknown = set(targets) - state_set
        assert not unknown, f"Orphan target(s) from {src!r}: {sorted(unknown)}"

    # Reachability from UNINITIALIZED and ability to reach FINALIZED_DONE (no orphan components).
    assert set(PATHS_FROM_INITIAL) == state_set
    for state in STATES:
        _shortest_path(state, "FINALIZED_DONE")

    # Every advance / control edge in the contract resolves to declared states and allowed_transitions.
    advance = CONTRACT_DOC.get("advance") or {}
    assert set(advance) <= state_set
    for src, row in advance.items():
        for key, dst in row.items():
            if dst == "resume_state":
                assert ALLOWED_TRANSITIONS[src], f"{src}.{key} uses resume_state with no allowed targets"
            elif key == "DEFERRED":
                assert dst == src
            else:
                assert dst in ALLOWED_TRANSITIONS[src], f"Orphan advance edge {src}.{key} -> {dst}"

    control = CONTRACT_DOC.get("control") or {}
    block_state = str(control["block"])
    stop_state = str(control["stop"])
    assert {block_state, stop_state} <= state_set
    stage_of_state = CONTRACT_DOC.get("stage_of_state") or {}
    assert set(stage_of_state) <= state_set
    for state in stage_of_state:
        assert block_state in ALLOWED_TRANSITIONS[state], f"Missing block edge from {state}"
        assert stop_state in ALLOWED_TRANSITIONS[state], f"Missing stop edge from {state}"
    for src, dst in (control.get("reopen") or {}).items():
        assert src in state_set and dst in ALLOWED_TRANSITIONS[src], f"Orphan reopen edge {src} -> {dst}"

    assert set(CONTRACT_DOC.get("producer_states") or []) <= set(stage_of_state)
    assert set(CONTRACT_DOC.get("state_dispatch") or {}) <= state_set
    pending = set(CONTRACT_DOC.get("pending") or {})
    plain = set(CONTRACT_DOC.get("plain_states") or {})
    assert pending | plain == state_set


def test_fsm_table_loaded_from_contract_without_copy(tmp_path: Path) -> None:
    assert len(ALL_PAIRS) == 121
    assert len(set(ALL_PAIRS)) == 121

    fsm = RunFSM(CONTRACTS, tmp_path / "live")
    assert fsm.allowed_states == set(STATES)
    assert dict(fsm.allowed_transitions) == ALLOWED_TRANSITIONS
    assert TABLE.states == frozenset(STATES)
    assert {k: set(v) for k, v in TABLE.allowed_transitions.items()} == {k: set(v) for k, v in ALLOWED_TRANSITIONS.items()}

    # Mutating a copy of pipeline-fsm.yml must change RunFSM legality (no hardcoded fallback table).
    mutated_contracts = tmp_path / "mutated_contracts"
    mutated_contracts.mkdir()
    mutated_doc = yaml.safe_load(FSM_CONTRACT_PATH.read_text(encoding="utf-8"))
    first_target = mutated_doc["allowed_transitions"]["UNINITIALIZED"][0]
    mutated_doc["allowed_transitions"]["UNINITIALIZED"] = [
        t for t in mutated_doc["allowed_transitions"]["UNINITIALIZED"] if t != first_target
    ]
    (mutated_contracts / "pipeline-fsm.yml").write_text(yaml.safe_dump(mutated_doc), encoding="utf-8")

    mutated_fsm = RunFSM(mutated_contracts, tmp_path / "mutated_ws")
    with pytest.raises(PipelineError) as exc_info:
        mutated_fsm.transition_to(first_target, "removed in mutated contract", expected_version=mutated_fsm.state_version)
    assert exc_info.value.code == "ERR-STAGE-PRECONDITION-FAILED"


@pytest.fixture(scope="module")
def seed_workspaces(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("fsm_seeds")
    seeds: dict[str, Path] = {}
    for state in STATES:
        ws = base / state
        ws.mkdir()
        fsm = RunFSM(CONTRACTS, ws)
        for step in PATHS_FROM_INITIAL[state]:
            if fsm.current_state == "BLOCKED_NEEDS_HUMAN" and step != "STOPPED_BY_USER":
                fsm.transition_to(step, "resolved seed", expected_version=fsm.state_version, fsm_event="RESOLVED", marker="seed")
            else:
                fsm.transition_to(step, f"setup->{step}", expected_version=fsm.state_version)
        assert fsm.current_state == state
        seeds[state] = ws
    return seeds


@pytest.mark.parametrize(("src", "dst"), ALL_PAIRS, ids=[f"{s}->{d}" for s, d in ALL_PAIRS])
def test_fsm_transition_matrix_121_pairs(
    src: str, dst: str, tmp_path: Path, seed_workspaces: dict[str, Path]
) -> None:
    shutil.copytree(seed_workspaces[src], tmp_path, dirs_exist_ok=True)
    fsm = RunFSM(CONTRACTS, tmp_path)
    assert fsm.current_state == src

    layout = layout_for(tmp_path)
    version_before = fsm.state_version
    events_before = _read_events(tmp_path)
    pipeline_before = _read_text_if_exists(layout.path("pipeline_state"))
    proj_before = _read_text_if_exists(layout.path("run_fsm_state"))

    if src == dst:
        result = fsm.transition_to(dst, f"self:{src}", expected_version=version_before)
        assert result == src
        assert fsm.current_state == src
        assert fsm.state_version == version_before
        assert _read_events(tmp_path) == events_before
        assert _read_text_if_exists(layout.path("pipeline_state")) == pipeline_before
        assert _read_text_if_exists(layout.path("run_fsm_state")) == proj_before
        return

    is_legal = dst in ALLOWED_TRANSITIONS[src]
    assert TABLE.allows(src, dst) is is_legal

    if is_legal:
        if src == "BLOCKED_NEEDS_HUMAN" and dst != "STOPPED_BY_USER":
            result = fsm.transition_to(dst, "resolved m1", expected_version=version_before, fsm_event="RESOLVED", marker="m1")
        else:
            result = fsm.transition_to(dst, f"legal:{src}->{dst}", expected_version=version_before)
        assert result == dst
        assert fsm.current_state == dst
        assert fsm.state_version == version_before + 1
        events_after = _read_events(tmp_path)
        assert len(events_after) == len(events_before) + 1
        last = events_after[-1]
        assert last["from"] == src
        assert last["to"] == dst
        assert last["state_version"] == version_before + 1
        assert last["revision"] == version_before + 1

        reloaded = RunFSM(CONTRACTS, tmp_path)
        assert reloaded.current_state == dst
        assert reloaded.state_version == version_before + 1
        return

    expected_exc = SecurityError if (src, dst) == ("STAGE2_TREE_PROPOSED", "STAGE3_WAVE_AUTHORING") else PipelineError
    expected_code = "ERR-TREE-NOT-APPROVED" if expected_exc is SecurityError else "ERR-STAGE-PRECONDITION-FAILED"
    with pytest.raises(expected_exc) as exc_info:
        fsm.transition_to(dst, f"illegal:{src}->{dst}", expected_version=version_before)
    assert exc_info.value.code == expected_code

    assert fsm.current_state == src
    assert fsm.state_version == version_before
    assert _read_events(tmp_path) == events_before
    assert _read_text_if_exists(layout.path("pipeline_state")) == pipeline_before
    assert _read_text_if_exists(layout.path("run_fsm_state")) == proj_before

    reloaded = RunFSM(CONTRACTS, tmp_path)
    assert reloaded.current_state == src
    assert reloaded.state_version == version_before
