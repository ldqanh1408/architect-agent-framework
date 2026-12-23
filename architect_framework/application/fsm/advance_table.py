"""The transition table of the run, read from ``contracts/pipeline-fsm.yml`` (decision D-26, task M10-05).

``stage_of_state`` says which stage owns a state, ``advance`` says where an outcome or an outside event leads, and
``control`` names the moves that are not the outcome of a stage. This class only answers questions about the
table; ``RunFSM`` stays the only writer of state. The run service (task M12) is its first production caller.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class AdvanceTable:
    states: frozenset[str]
    stage_of_state: Mapping[str, str]
    producer_states: frozenset[str]
    advance: Mapping[str, Mapping[str, str]]
    advance_events: frozenset[str]
    block: str
    stop: str
    reopen: Mapping[str, str]
    allowed_transitions: Mapping[str, frozenset[str]] = field(default_factory=dict)

    @classmethod
    def from_contract(cls, doc: Mapping[str, object]) -> AdvanceTable:
        control = doc.get("control")
        control = control if isinstance(control, Mapping) else {}
        return cls(
            states=frozenset(_strings(doc.get("states"))),
            stage_of_state=_mapping(doc.get("stage_of_state")),
            producer_states=frozenset(_strings(doc.get("producer_states"))),
            advance=_nested(doc.get("advance")),
            advance_events=frozenset(_strings(doc.get("advance_events"))),
            block=str(control.get("block", "")),
            stop=str(control.get("stop", "")),
            reopen=_mapping(control.get("reopen")),
            allowed_transitions=_sets(doc.get("allowed_transitions")),
        )

    def allows(self, from_state: str, to_state: str) -> bool:
        """Whether ``contracts/pipeline-fsm.yml`` permits transitioning directly from ``from_state`` to ``to_state``."""
        return to_state in self.allowed_transitions.get(from_state, frozenset())

    def stage_of(self, state: str) -> str | None:
        return self.stage_of_state.get(state)

    def producer_stage(self, state: str) -> str | None:
        """The stage whose producer runs when the run is stepped in ``state``; None where a person must act."""
        return self.stage_of_state.get(state) if state in self.producer_states else None

    def next_state(self, state: str, outcome_key: str) -> str | None:
        """Where ``outcome_key`` (``COMPLETED``, ``AWAITING.user``, ``APPROVED`` ...) leads, or None to stay."""
        return self.advance.get(state, {}).get(outcome_key)

    def keys_of(self, state: str) -> frozenset[str]:
        """The outcome keys and events that move a run out of ``state``."""
        return frozenset(self.advance.get(state, {}))

    def targets_of(self, key: str) -> frozenset[str]:
        """Every state that ``key`` leads to."""
        return frozenset(row[key] for row in self.advance.values() if key in row)

    def advance_targets(self, state: str) -> frozenset[str]:
        return frozenset(self.advance.get(state, {}).values())

    def control_targets(self, state: str) -> frozenset[str]:
        """States reachable from ``state`` by a move that is not a stage outcome."""
        targets = {self.block, self.stop} if state in self.stage_of_state else set()
        if state in self.reopen:
            targets.add(self.reopen[state])
        return frozenset(targets)


def _mapping(value: object) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, Mapping) else {}


def _nested(value: object) -> dict[str, dict[str, str]]:
    return {str(k): _mapping(v) for k, v in value.items()} if isinstance(value, Mapping) else {}


def _strings(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _sets(value: object) -> dict[str, frozenset[str]]:
    return {str(k): frozenset(_strings(v)) for k, v in value.items()} if isinstance(value, Mapping) else {}
