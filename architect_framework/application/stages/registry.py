"""Which handler runs in which state, read from ``contracts/pipeline-fsm.yml`` (decision D-26, task M12-02).

The state-to-stage table is data: ``stage_of_state`` names the owner of a state and ``producer_states`` names the states
in which that owner's producer runs. This class holds no state name. It refuses a contract that gives a producer state
a stage with no handler, and a handler for a stage the contract does not know, so the two cannot drift apart.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from architect_framework.application.fsm.advance_table import AdvanceTable
from architect_framework.domain.models.stage_outcome import GateVerdict


@dataclass(frozen=True)
class StageRequest:
    """What a person or the run service hands a handler for one execution; a handler reads only what its stage needs."""

    run_id: str
    goal: str = ""
    sources: list[str] | None = None
    profile: str | None = None
    rerun: bool = False


class StageProducer(Protocol):
    """What the registry needs from a handler: its stage name and a way to run it."""

    stage: str

    def run(self, request: StageRequest) -> dict[str, Any]: ...

    def gate(self) -> GateVerdict: ...


class StageRegistry:
    def __init__(self, table: AdvanceTable, handlers: Mapping[str, StageProducer]) -> None:
        stages = {table.stage_of(state) for state in table.producer_states}
        missing = sorted(str(s) for s in stages - set(handlers))
        if missing:
            raise ValueError(f"the contract has producer states for stages with no handler: {missing}")
        unknown = sorted(set(handlers) - set(table.stage_of_state.values()))
        if unknown:
            raise ValueError(f"handlers for stages the contract does not know: {unknown}")
        for name, handler in handlers.items():
            if handler.stage != name:
                raise ValueError(f"handler registered as {name!r} says it runs {handler.stage!r}")
        self._table = table
        self._handlers = dict(handlers)

    @classmethod
    def from_contract(cls, doc: Mapping[str, object], handlers: Mapping[str, StageProducer]) -> StageRegistry:
        return cls(AdvanceTable.from_contract(doc), handlers)

    def stage_for_state(self, state: str) -> str | None:
        """The stage to run when the run is stepped in ``state``, or None when no producer runs there."""
        return self._table.producer_stage(state)

    def handler(self, stage: str) -> StageProducer:
        """The handler of ``stage``; a KeyError names a stage the contract does not run."""
        return self._handlers[stage]

    def stages(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))
