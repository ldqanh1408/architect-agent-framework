"""Typed result of one stage execution and of one gate check (decision D-26, task M10-04).

A stage handler returns a ``StageOutcome`` instead of a dictionary of status words, so a mistyped key or an
unknown kind fails where it is made. What a kind leads to is not decided here: the transition table in
``contracts/pipeline-fsm.yml`` (``advance``) maps ``(state, outcome)`` to the next state. Nothing calls these
types yet; the run service (task M12) is their first caller.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum


class OutcomeKind(str, Enum):
    COMPLETED = "COMPLETED"  # the stage did its work; the gate decides advancement
    AWAITING = "AWAITING"  # a worker, reviewer, auditor or the person must act
    BLOCKED = "BLOCKED"  # cannot proceed; carries an error-catalog code
    NOOP = "NOOP"  # already executed for this state


# Who an AWAITING outcome waits for. The advance table keys on ``AWAITING.<party>``.
AWAITING_PARTIES: tuple[str, ...] = ("worker", "reviewer", "auditor", "user")


@dataclass(frozen=True)
class Awaiting:
    """Who must act and what they are handed: a job id, a question id or an approval digest."""

    party: str
    reference: str
    summary: str = ""

    def __post_init__(self) -> None:
        if self.party not in AWAITING_PARTIES:
            raise ValueError(f"unknown awaiting party {self.party!r}; expected one of {AWAITING_PARTIES}")
        if not self.reference:
            raise ValueError("an awaiting value names the job, question or digest it waits for")

    @property
    def advance_key(self) -> str:
        """The key the transition table uses for this value."""
        return f"{OutcomeKind.AWAITING.value}.{self.party}"


@dataclass(frozen=True)
class GateVerdict:
    """The answer to "may this stage advance", recomputed from disk; ``reasons`` is non-empty when it may not."""

    may_advance: bool
    reasons: tuple[str, ...] = ()
    code: str | None = None

    def __post_init__(self) -> None:
        if not self.may_advance and not self.reasons:
            raise ValueError("a refused gate gives at least one reason")
        if self.may_advance and (self.reasons or self.code):
            raise ValueError("a passing gate carries no reason or code")


@dataclass(frozen=True)
class StageOutcome:
    """What one execution of a stage produced."""

    kind: OutcomeKind
    stage: str
    awaiting: Awaiting | None = None
    code: str | None = None
    facts: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.stage:
            raise ValueError("an outcome names its stage")
        if (self.kind is OutcomeKind.AWAITING) != (self.awaiting is not None):
            raise ValueError("an awaiting value goes with the AWAITING kind and with no other")
        if (self.kind is OutcomeKind.BLOCKED) != (self.code is not None):
            raise ValueError("an error-catalog code goes with the BLOCKED kind and with no other")

    @property
    def advance_key(self) -> str:
        """The outcome half of a transition-table key: ``COMPLETED`` or ``AWAITING.user`` and so on."""
        return self.awaiting.advance_key if self.awaiting else self.kind.value
