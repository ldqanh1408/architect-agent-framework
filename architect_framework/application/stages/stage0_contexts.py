"""Bounded-context candidates from module boundaries and document headings (task M2-05, PRB-06).

A context name is never read off a bare file name. It comes from structure the typed facts record: a module
boundary (Python package, Terraform module, npm package, Helm chart, compose service) or a level 1/2 document
heading. A name that two different kinds of fact support is a candidate; a name only one kind supports is
returned with ``needs_confirmation`` so clarification asks the owner. Generic structural directory names come
from ``context_policy.generic_names`` in ``contracts/dp/DP-01.yml``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from architect_framework.application import ports as app_ports
from architect_framework.application.stages.stage0_facts import Fact

COMPOSE_PREFIX = "compose:service:"
MIN_TOKEN = 3


@dataclass(frozen=True)
class ContextEvidence:
    fact_id: str
    kind: str
    path: str
    line: int


@dataclass(frozen=True)
class ContextCandidate:
    name: str
    evidence: tuple[ContextEvidence, ...]
    needs_confirmation: bool


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _key(text: str) -> str:
    """Normalised name: lower-case tokens joined by ``-``, each without a plural ``s``."""
    return "-".join(
        t[:-1] if len(t) > MIN_TOKEN and t.endswith("s") and not t.endswith("ss") else t for t in _tokens(text)
    )


def _structural_name(fact: Fact) -> str | None:
    if fact.kind == "module":
        return fact.value.split(":", 1)[1]
    if fact.kind == "infra_resource" and fact.value.startswith(COMPOSE_PREFIX):
        return fact.value[len(COMPOSE_PREFIX) :]
    return None


def load_generic_names(contracts_repo: Any | None = None) -> frozenset[str]:
    repo = contracts_repo or app_ports.get_contract_repo()
    names = (repo.load_file("dp/DP-01.yml").get("context_policy") or {}).get("generic_names") or []
    return frozenset(_key(str(n)) for n in names)


def _evidence(fact: Fact) -> ContextEvidence:
    return ContextEvidence(fact.id, fact.kind, fact.path, fact.line)


def derive_contexts(
    facts: Iterable[Fact], contracts_repo: Any | None = None, generic_names: Iterable[str] | None = None
) -> list[ContextCandidate]:
    generic = (
        frozenset(_key(n) for n in generic_names) if generic_names is not None else load_generic_names(contracts_repo)
    )
    facts = list(facts)
    names: dict[str, str] = {}
    support: dict[str, list[Fact]] = {}
    for fact in facts:
        raw = _structural_name(fact)
        key = _key(raw) if raw else ""
        if key and key not in generic:
            names.setdefault(key, "-".join(_tokens(raw or "")))
            support.setdefault(key, []).append(fact)
    for fact in (f for f in facts if f.kind == "section"):
        key = _key(fact.value)
        tokens = {_key(t) for t in _tokens(fact.value)}
        for hit in [k for k in names if k in tokens or k == key]:
            support[hit].append(fact)
        if key and key not in generic and key not in names and len(tokens) == 1:
            names[key] = "-".join(_tokens(fact.value))
            support[key] = [fact]
    found = [_candidate(names[k], support[k]) for k in names]
    return sorted(found, key=lambda c: c.name)


def _candidate(name: str, support: list[Fact]) -> ContextCandidate:
    kinds = {f.kind for f in support}
    return ContextCandidate(name, tuple(_evidence(f) for f in support), needs_confirmation=len(kinds) < 2)


__all__ = ["ContextCandidate", "ContextEvidence", "derive_contexts", "load_generic_names"]
