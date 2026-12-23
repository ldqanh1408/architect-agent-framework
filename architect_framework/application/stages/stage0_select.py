"""Rank skill frames against facts using the conditions each frame declares (task M2-02, decision D-17).

A frame may carry ``selection.conditions``: each is a fact ``kind`` and an ``any_of`` list of lowercase patterns
(``*`` matches any run of characters). A condition is satisfied when some fact of that kind matches a pattern.
The rule decides only when one frame's satisfied conditions cover at least ``minimum_evidence_kinds`` kinds of
fact and beat every other frame by ``minimum_margin`` conditions (both from ``contracts/dp/DP-01.yml``). Anything
else is left to a reviewer, who also sees the frames that declare no conditions. No skill name, keyword or
project kind is written here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import re
from typing import Any, Iterable, Mapping, Sequence

from architect_framework.application.stages.stage0_facts import Fact
from architect_framework.domain.frame_constants import UNIVERSAL_INPUTS

_HEADING_NUM_PREFIX = re.compile(r"^\d+(?:\.\d+)*\.?\s+")


@dataclass(frozen=True)
class SelectionPolicy:
    minimum_evidence_kinds: int
    minimum_margin: int

    @classmethod
    def from_contract(cls, dp: Mapping[str, Any]) -> "SelectionPolicy":
        policy = dp.get("selection_policy")
        if not isinstance(policy, Mapping):
            raise ValueError("DP-01 must declare selection_policy; Stage 0 has no code defaults")
        return cls(max(1, int(policy["minimum_evidence_kinds"])), max(1, int(policy["minimum_margin"])))


@dataclass
class Candidate:
    skill_id: str
    role: str
    satisfied: list[str] = field(default_factory=list)
    kinds: set[str] = field(default_factory=set)
    fact_ids: list[str] = field(default_factory=list)
    triggers_matched: list[str] = field(default_factory=list)
    anti_triggers_matched: list[str] = field(default_factory=list)
    required_inputs_matched: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        raw = (
            len(self.triggers_matched)
            - 2 * len(self.anti_triggers_matched)
            + len(self.required_inputs_matched)
            + len(self.satisfied)
        )
        return max(0, raw)

    @property
    def raw_score(self) -> int:
        return (
            len(self.triggers_matched)
            - 2 * len(self.anti_triggers_matched)
            + len(self.required_inputs_matched)
            + len(self.satisfied)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "score": self.score,
            "evidence_kinds": sorted(self.kinds),
            "satisfied_conditions": list(self.satisfied),
            "fact_ids": list(self.fact_ids),
            "triggers_matched": list(self.triggers_matched),
            "anti_triggers_matched": list(self.anti_triggers_matched),
            "required_inputs_matched": list(self.required_inputs_matched),
        }


def _matches(fact: Fact, kind: str, patterns: Iterable[str]) -> bool:
    if fact.kind != kind:
        return False
    val = fact.value.lower().strip()
    candidates = [val]
    if kind == "heading":
        stripped = _HEADING_NUM_PREFIX.sub("", val).strip()
        if stripped and stripped != val:
            candidates.append(stripped)
    return any(fnmatchcase(candidate, str(p).lower()) for candidate in candidates for p in patterns)


def _text_matches(pattern: str, text: str) -> bool:
    p = str(pattern).strip().lower()
    t = str(text).strip().lower()
    if not p or not t:
        return False
    if "*" in p or "?" in p:
        return fnmatchcase(t, p) or fnmatchcase(t, f"*{p}*")
    return p in t


def rank(facts: Sequence[Fact], archetypes: Iterable[Mapping[str, Any]]) -> list[Candidate]:
    """Frames ranked by score over evidence, best first (SPEC_04 S04.4)."""
    ranked = []
    for frame in archetypes:
        candidate = Candidate(str(frame.get("skill_id") or frame.get("id") or ""), str(frame.get("role") or ""))

        # +1 per triggers pattern matched in facts/source (anchored evidence recorded)
        for trigger in frame.get("triggers") or []:
            trigger_str = str(trigger)
            hits = [
                f for f in facts
                if _text_matches(trigger_str, f.value) or (f.path and _text_matches(trigger_str, f.path))
            ]
            if hits:
                candidate.triggers_matched.append(trigger_str)
                for f in hits[:3]:
                    if f.id not in candidate.fact_ids:
                        candidate.fact_ids.append(f.id)
                    candidate.kinds.add(f.kind)

        # -2 per anti_triggers / negative_triggers match (Contract 2.2)
        anti_list = list(frame.get("anti_triggers") or [])
        for nt in frame.get("negative_triggers") or []:
            if nt not in anti_list:
                anti_list.append(nt)
        for anti in anti_list:
            anti_str = str(anti)
            hits = [
                f for f in facts
                if _text_matches(anti_str, f.value) or (f.path and _text_matches(anti_str, f.path))
            ]
            if hits:
                candidate.anti_triggers_matched.append(anti_str)
                for f in hits[:3]:
                    if f.id not in candidate.fact_ids:
                        candidate.fact_ids.append(f.id)

        # +1 per required_inputs / required Contract 2.2 inputs item that Stage 0 found
        req_list = list(frame.get("required_inputs") or [])
        if not req_list:
            req_list = [
                item for item in (frame.get("inputs") or [])
                if not isinstance(item, dict) or item.get("required", True)
            ]
        for req in req_list:
            req_str = str(req.get("name") or req.get("path") or req.get("id") or req) if isinstance(req, dict) else str(req)
            if req_str in UNIVERSAL_INPUTS:
                continue
            hits = [
                f for f in facts
                if _text_matches(req_str, f.value) or (f.path and _text_matches(req_str, f.path))
            ]
            if hits:
                candidate.required_inputs_matched.append(req_str)
                for f in hits[:3]:
                    if f.id not in candidate.fact_ids:
                        candidate.fact_ids.append(f.id)
                    candidate.kinds.add(f.kind)

        # conditions when the leaf declares them (each satisfied condition adds +1)
        for condition in (frame.get("selection") or {}).get("conditions") or []:
            hits = [f for f in facts if _matches(f, str(condition["kind"]), condition.get("any_of") or [])]
            if hits:
                candidate.satisfied.append(str(condition["id"]))
                candidate.kinds.add(str(condition["kind"]))
                for f in hits[:3]:
                    if f.id not in candidate.fact_ids:
                        candidate.fact_ids.append(f.id)

        if (
            candidate.triggers_matched
            or candidate.anti_triggers_matched
            or candidate.required_inputs_matched
            or candidate.satisfied
        ):
            ranked.append(candidate)
    return sorted(ranked, key=lambda c: (-c.score, c.skill_id))


def rule_choice(ranked: Sequence[Candidate], policy: SelectionPolicy) -> Candidate | None:
    """The one frame the structured conditions settle, or None (the ladder then asks a reviewer)."""
    if not ranked:
        return None
    top = ranked[0]
    if top.score <= 0:
        return None
    runner_up = ranked[1].score if len(ranked) > 1 else 0
    if len(top.kinds) >= policy.minimum_evidence_kinds and top.score - runner_up >= policy.minimum_margin:
        return top
    return None


__all__ = ["Candidate", "SelectionPolicy", "rank", "rule_choice"]
