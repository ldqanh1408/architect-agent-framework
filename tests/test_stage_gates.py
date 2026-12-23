"""M12-04: each stage has one gate recomputed from disk; a missing or corrupt artifact is refused with a catalog code."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest

from architect_framework.application.recovery import recovery_for
from architect_framework.application.stages.gates import gate_verdict, stage_gate
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.domain.models.stage_outcome import (
    AWAITING_PARTIES,
    Awaiting,
    GateVerdict,
    OutcomeKind,
    StageOutcome,
)
from architect_framework.infrastructure.contracts.repository import ContractRepository

ROOT = Path(__file__).resolve().parents[1]
REPO = ContractRepository(ROOT)

# The outcome vocabulary the FSM advance table keys on, named here so the advance-key test cannot drift from the contract.
OUTCOME_KEYS = {k.value for k in OutcomeKind if k is not OutcomeKind.AWAITING} | {
    f"AWAITING.{party}" for party in AWAITING_PARTIES
}


def service(tmp: str) -> StageExecutionService:
    return StageExecutionService(tmp, contracts_repo=REPO)


def write(svc: StageExecutionService, key: str, value: Any) -> None:
    path = svc.layout.path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.mark.parametrize("stage", ["stage0", "stage1", "stage2", "stage3"])
def test_an_empty_workspace_is_refused_with_a_catalog_code_and_a_recovery(stage: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(tmp)
        answer = stage_gate(svc, stage)
        assert answer["allowed"] is False and answer["stage"] == stage
        assert answer["code"] and answer["reason"]
        assert recovery_for(REPO, answer["code"], answer["reason"])
        verdict = gate_verdict(answer)
        assert verdict.may_advance is False and verdict.code == answer["code"]


def test_stage0_passes_with_both_artifacts_and_is_refused_when_one_is_deleted() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(tmp)
        write(svc, "source_inventory", {"files": ["a"]})
        assert stage_gate(svc, "stage0")["allowed"] is False
        write(svc, "source_snapshot", {"snapshot_sha256": "x"})
        assert stage_gate(svc, "stage0")["allowed"] is True
        assert svc.layout.path("source_snapshot").unlink() is None
        assert stage_gate(svc, "stage0")["allowed"] is False


def test_stage2_needs_a_tree_that_plans_a_page_and_a_corrupt_one_is_refused() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(tmp)
        write(svc, "tree_preview", {"nodes": []})
        assert stage_gate(svc, "stage2")["allowed"] is False
        write(svc, "tree_preview", {"nodes": [{"path": "architecture/a.md"}]})
        assert stage_gate(svc, "stage2")["allowed"] is True
        write(svc, "tree_preview", ["not", "an", "object"])
        assert stage_gate(svc, "stage2")["allowed"] is False


def test_stage3_is_refused_while_a_planned_page_is_not_authored() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(tmp)
        write(svc, "tree_preview", {"nodes": [{"path": "architecture/a.md"}]})
        answer = stage_gate(svc, "stage3")
        assert answer["allowed"] is False and answer["missing_pages"] == ["architecture/a.md"]


@pytest.mark.parametrize(
    ("critic_state", "allowed", "code"),
    [
        ("NEEDS_CRITIC", False, "ERR-CRITIC-RESULT-MISSING"),
        ("BLOCKED", False, "ERR-CRITIC-BLOCKED"),
        ("EXHAUSTED", False, "ERR-CRITIC-REWORK-EXHAUSTED"),
        ("PASSED", True, None),
    ],
)
def test_stage4_follows_the_critic(critic_state: str, allowed: bool, code: str | None) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(tmp)
        svc.critic.status = lambda: {"state": critic_state}  # type: ignore[method-assign]
        answer = stage_gate(svc, "stage4")
        assert answer["allowed"] is allowed and answer["code"] == code


def test_the_handler_gate_is_the_same_answer_typed() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        svc = service(tmp)
        handler = svc.registry.handler("stage3")
        assert handler.gate().may_advance is False


# The refusal invariants of `stage_outcome.py`. Its `StageHandler` protocol went with `stages/handler.py`, which had no
# implementation; these types kept their place because `gates.py` builds a `GateVerdict` and the advance table keys on
# `OutcomeKind`/`AWAITING_PARTIES`. The cases are carried over from the removed protocol test so nothing a reader could
# rely on became unchecked: a refused gate must say why, and a passing one must not pretend to a reason it lacks.
@pytest.mark.parametrize(
    "build",
    [
        lambda: GateVerdict(False),
        lambda: GateVerdict(True, reasons=("x",)),
        lambda: Awaiting("robot", "q"),
        lambda: Awaiting("user", ""),
        lambda: StageOutcome(OutcomeKind.AWAITING, "s"),
        lambda: StageOutcome(OutcomeKind.COMPLETED, "s", awaiting=Awaiting("user", "q")),
        lambda: StageOutcome(OutcomeKind.BLOCKED, "s"),
        lambda: StageOutcome(OutcomeKind.COMPLETED, "s", code="ERR-X"),
        lambda: StageOutcome(OutcomeKind.COMPLETED, ""),
    ],
)
def test_an_inconsistent_outcome_value_is_refused_where_it_is_made(build: object) -> None:
    with pytest.raises(ValueError):
        build()  # type: ignore[operator]


def test_a_gate_verdict_carries_reasons_and_a_code_when_refused() -> None:
    refused = GateVerdict(False, ("page missing",), "ERR-GATE")
    assert not refused.may_advance and refused.reasons == ("page missing",) and refused.code == "ERR-GATE"
    assert GateVerdict(True).may_advance and GateVerdict(True).reasons == ()


def test_every_awaiting_party_has_its_own_advance_key() -> None:
    keys = {Awaiting(party, "r").advance_key for party in AWAITING_PARTIES}
    assert len(keys) == len(AWAITING_PARTIES) == 4


def test_an_outcome_advance_key_is_the_key_the_contract_tables_on() -> None:
    assert StageOutcome(OutcomeKind.COMPLETED, "stage1").advance_key == "COMPLETED"
    assert StageOutcome(OutcomeKind.NOOP, "stage1").advance_key == "NOOP"
    assert StageOutcome(OutcomeKind.BLOCKED, "stage1", code="ERR-X").advance_key == "BLOCKED"
    waiting = StageOutcome(OutcomeKind.AWAITING, "stage0", awaiting=Awaiting("user", "q-1"))
    assert waiting.advance_key == "AWAITING.user"
    assert waiting.advance_key in OUTCOME_KEYS
