"""Closed-Set Semantic Classifier Port v2 (`WO-V15-01` / `AX-12`, `AX-13`, `AX-15`).

Enforces mandatory `abstain` option on every `ClassificationQuestion` and returns `Decided[ClassifiedVerdict]`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol, runtime_checkable

from architect_framework.domain.models.decided import Decided
from architect_framework.domain.models.evidence import EvidenceRef

@dataclass(frozen=True)
class OptionSpec:
    """A single option in a closed-set classification question."""

    key: str
    description: str

    def to_dict(self) -> dict[str, str]:
        """Serialize `OptionSpec` to a dictionary."""
        return {"key": self.key, "description": self.description}

@dataclass(frozen=True)
class ClassificationQuestion:
    """Closed-set classification question requiring an explicit `abstain` option."""

    question_id: str
    prompt: str
    options: tuple[OptionSpec, ...]
    allow_abstain: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.options, Mapping):
            opts = [OptionSpec(str(k), str(v)) for k, v in self.options.items()]
            object.__setattr__(self, "options", tuple(opts))
        if len(self.options) < 2:
            raise ValueError(f"ClassificationQuestion '{self.question_id}' requires >= 2 options")
        keys = [o.key for o in self.options]
        if self.allow_abstain and "abstain" not in keys:
            object.__setattr__(
                self,
                "options",
                (*self.options, OptionSpec("abstain", "Abstain when evidence is insufficient or ambiguous")),
            )

    @classmethod
    def from_criteria(cls, question_id: str, prompt: str, criteria: Mapping[str, str]) -> ClassificationQuestion:
        """Construct a `ClassificationQuestion` from a `{key: description}` mapping."""
        opts = [OptionSpec(str(k), str(v)) for k, v in criteria.items()]
        if not any(o.key == "abstain" for o in opts):
            opts.append(OptionSpec("abstain", "Abstain when evidence is insufficient or ambiguous"))
        return cls(question_id=question_id, prompt=prompt, options=tuple(opts))

    def to_dict(self) -> dict[str, Any]:
        """Serialize `ClassificationQuestion` to a dictionary."""
        return {
            "question_id": self.question_id,
            "prompt": self.prompt,
            "options": [o.to_dict() for o in self.options],
            "criteria": {o.key: o.description for o in self.options},
        }

@dataclass(frozen=True)
class ClassificationRequest:
    """Batch closed-set classification request for a registered `decision_point_id`."""

    decision_point_id: str = "DP-01"
    state: dict[str, Any] = field(default_factory=dict)
    questions: tuple[ClassificationQuestion, ...] = ()
    contract_hash: str = "sha256:dp-contract-v16"
    stage: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    # Local evaluation policy only. Never serialize it into the model request.
    min_confidence: float | None = None

    def __post_init__(self) -> None:
        if self.min_confidence is not None and (
            type(self.min_confidence) not in (int, float) or not 0 <= self.min_confidence <= 1
        ):
            raise ValueError("min_confidence must be in [0, 1]")
        if self.stage and self.decision_point_id == "DP-01":
            object.__setattr__(self, "decision_point_id", self.stage)
        if self.context and not self.state:
            object.__setattr__(self, "state", dict(self.context))

    def to_dict(self) -> dict[str, Any]:
        """Serialize `ClassificationRequest` to a dictionary."""
        return {
            "decision_point_id": self.decision_point_id,
            "state": self.state,
            "questions": [q.to_dict() for q in self.questions],
            "contract_hash": self.contract_hash,
        }

@dataclass(frozen=True)
class QuestionVerdict:
    """Verdict for a single `ClassificationQuestion`."""

    question_id: str
    choice: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)
    abstained: bool = False
    low_confidence: bool = False
    margin: float = 1.0
    decision_origin: str = "replay_cassette"
    synthesized_asm_id: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()

    @property
    def selected_option(self) -> str:
        """Alias for `self.choice`."""
        return self.choice

    @property
    def is_map_dominant(self) -> bool:
        """True when the chosen option beats the uniform baseline over all options and is not an abstention."""
        if self.abstained or self.choice == "abstain":
            return False
        baseline = 1.0 / max(2, len(self.probabilities))
        return self.confidence > baseline and self.margin >= 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize `QuestionVerdict` to a dictionary."""
        return {
            "question_id": self.question_id,
            "choice": self.choice,
            "confidence": self.confidence,
            "probabilities": dict(self.probabilities),
            "abstained": self.abstained,
            "low_confidence": self.low_confidence,
            "margin": self.margin,
            "decision_origin": self.decision_origin,
            "synthesized_asm_id": self.synthesized_asm_id,
            "evidence": [e.to_dict() for e in self.evidence],
        }

@dataclass(frozen=True)
class ClassifiedVerdict:
    """Batch verdict for a `ClassificationRequest`."""

    decision_point_id: str
    verdicts: dict[str, QuestionVerdict]
    model_id: str = "jev-1.15.0"
    live_verified: bool = True
    calls: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize `ClassifiedVerdict` to a dictionary."""
        origin = "jev_live" if self.live_verified else "replay_cassette"
        return {
            "decision_point_id": self.decision_point_id,
            "decision_origin": origin,
            "origin_alias": origin,
            "verdicts": {k: v.to_dict() for k, v in self.verdicts.items()},
            "answers": {k: v.to_dict() for k, v in self.verdicts.items()},
            "model_id": self.model_id,
            "jev_live_verified": self.live_verified,
            "calls": list(self.calls),
        }

@runtime_checkable
class ClassifierPort(Protocol):
    """Domain Port for closed-set semantic classification over registered v1 decision points."""

    def classify_closed_set(self, request: ClassificationRequest) -> Decided[ClassifiedVerdict]:
        """Classify all questions in `request` and return a provenance-wrapped `Decided[ClassifiedVerdict]`."""
        ...


ClassifierFactory = Callable[[Any], ClassifierPort]
_bound_classifier: ClassifierPort | None = None
_bound_factory: ClassifierFactory | None = None


def bind_classifier(classifier: ClassifierPort | None) -> ClassifierPort | None:
    """Bind a default `ClassifierPort` adapter and return the previous binding."""
    global _bound_classifier
    previous, _bound_classifier = _bound_classifier, classifier
    return previous


def get_classifier() -> ClassifierPort | None:
    """Return the bound `ClassifierPort` adapter, or ``None`` when unbound."""
    return _bound_classifier


def bind_classifier_factory(factory: ClassifierFactory | None) -> ClassifierFactory | None:
    """Bind a factory adapting a gateway into `ClassifierPort` and return the previous factory."""
    global _bound_factory
    previous, _bound_factory = _bound_factory, factory
    return previous


def classifier_for_gateway(gateway: Any) -> ClassifierPort | None:
    """Resolve a `ClassifierPort` for ``gateway`` via direct conformance, bound factory, or bound default."""
    if isinstance(gateway, ClassifierPort):
        return gateway
    if gateway is not None and _bound_factory is not None:
        return _bound_factory(gateway)
    return _bound_classifier
