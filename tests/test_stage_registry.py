"""M12-02: which handler runs in which state is read from the contract; the old state sets and free functions are gone."""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
import yaml

from architect_framework.application.stages.registry import StageRegistry, StageRequest
from architect_framework.application.stages import stage_runner, stage_runner_steps

ROOT = Path(__file__).resolve().parents[1]
DOC = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
RUNNER_SOURCE = (ROOT / "architect_framework" / "application" / "stages" / "stage_runner.py").read_text(
    encoding="utf-8"
)
STEPS_SOURCE = (ROOT / "architect_framework" / "application" / "stages" / "stage_runner_steps.py").read_text(
    encoding="utf-8"
)


class Fake:
    def __init__(self, stage: str) -> None:
        self.stage = stage

    def gate(self) -> object:
        return None

    def run(self, request: StageRequest) -> dict[str, object]:
        return {"stage": self.stage, "run_id": request.run_id}


def handlers(doc: dict[str, object] = DOC) -> dict[str, Fake]:
    stages = set(doc["stage_of_state"].values())  # type: ignore[attr-defined]
    return {name: Fake(name) for name in stages}


def test_the_old_state_sets_and_free_functions_are_gone() -> None:
    assert not re.search(r"STAGE[0-4](_PLAN)?_STATES", RUNNER_SOURCE)
    assert not re.search(r"\brun_stage[0-4]\b", RUNNER_SOURCE + STEPS_SOURCE)
    assert not hasattr(stage_runner, "STAGE0_STATES")
    assert not hasattr(stage_runner_steps, "run_stage1")


def test_the_registry_answers_from_the_contract_for_every_state() -> None:
    registry = StageRegistry.from_contract(DOC, handlers())
    for state in DOC["states"]:
        expected = DOC["stage_of_state"].get(state) if state in DOC["producer_states"] else None
        assert registry.stage_for_state(state) == expected, state
    assert registry.stage_for_state("STAGE1_HARVESTING") == "stage1"
    assert registry.stage_for_state("STAGE2_AWAITING_TREE_APPROVAL") is None


def test_a_producer_state_moved_in_a_fixture_contract_moves_the_producer() -> None:
    fixture = copy.deepcopy(DOC)
    fixture["producer_states"] = [s for s in fixture["producer_states"] if s != "STAGE3_WAVE_AUTHORING"]
    registry = StageRegistry.from_contract(fixture, handlers(fixture))
    assert registry.stage_for_state("STAGE3_WAVE_AUTHORING") is None


def test_the_registry_refuses_a_contract_and_handlers_that_disagree() -> None:
    missing = handlers()
    del missing["stage2"]
    with pytest.raises(ValueError, match="no handler"):
        StageRegistry.from_contract(DOC, missing)
    extra = {**handlers(), "stage9": Fake("stage9")}
    with pytest.raises(ValueError, match="do not know|does not know"):
        StageRegistry.from_contract(DOC, extra)
    swapped = {**handlers(), "stage1": Fake("stage4")}
    with pytest.raises(ValueError, match="registered as"):
        StageRegistry.from_contract(DOC, swapped)


def test_the_handler_is_the_one_registered_for_the_stage() -> None:
    registry = StageRegistry.from_contract(DOC, handlers())
    assert registry.handler("stage4").run(StageRequest(run_id="r-9")) == {"stage": "stage4", "run_id": "r-9"}
    assert registry.stages() == ("stage0", "stage1", "stage2", "stage3", "stage4")


def test_the_real_handlers_fit_the_contract() -> None:
    from architect_framework.application.stages.stage_runner import StageExecutionService

    with pytest.MonkeyPatch.context() as mp:
        import tempfile

        from architect_framework.infrastructure.contracts.repository import ContractRepository

        with tempfile.TemporaryDirectory() as tmp:
            service = StageExecutionService(tmp, contracts_repo=ContractRepository(ROOT))
            assert service.stage_for_state("STAGE0_PROBING") == "stage0"
            assert service.stage_for_state("STAGE0_AWAITING_CLARIFICATION") is None
            assert service.stage_for_state("FINALIZED_DONE") is None
            assert service.registry.stages() == ("stage0", "stage1", "stage2", "stage3", "stage4")
        assert mp is not None
