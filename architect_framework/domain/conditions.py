"""The condition grammar of Stage 2 slots (task M3-02).

A frame's ``workspace-template.yml`` says *when* a slot exists. The text is data, so it is parsed here and never
evaluated as code. Grammar (``or`` binds loosest, then ``and``, then ``not``)::

    expr   := term ('or' term)*
    term   := factor ('and' factor)*
    factor := 'not' factor | '(' expr ')' | atom
    atom   := 'always'
            | 'module_count' ('>=' | '>' | '<=' | '<' | '==' | '!=') INTEGER
            | 'evidence.has(' STRING ')'
            | 'workspace.level' ('==' | '!=') STRING
            | 'workspace.level' ['not'] 'in' '[' STRING (',' STRING)* ']'

STRING is single or double quoted. Anything else raises ``ConditionError``: an unknown condition is a defect of the
frame, never a silent ``true`` or ``false``.
"""

from __future__ import annotations

import functools
import operator
import re
from dataclasses import dataclass
from typing import AbstractSet, Any, Callable, Iterable

_TOKEN = re.compile(
    r"""\s*(?:(?P<num>\d+)|(?P<str>'[^']*'|"[^"]*")|(?P<op>>=|<=|==|!=|>|<|\(|\)|\[|\]|,)|(?P<word>[A-Za-z_][A-Za-z_.]*))"""
)
_COMPARE: dict[str, Callable[[int, int], bool]] = {
    ">=": operator.ge,
    ">": operator.gt,
    "<=": operator.le,
    "<": operator.lt,
    "==": operator.eq,
    "!=": operator.ne,
}


class ConditionError(ValueError):
    """A slot condition is outside the grammar."""


@dataclass(frozen=True)
class EvidenceVocabulary:
    """Declarations are independent of references collected from conditions."""

    declared: frozenset[str]
    tree: frozenset[str] = frozenset()
    forms: frozenset[str] = frozenset()
    skills: frozenset[str] = frozenset()

    @property
    def unbacked_tokens(self) -> frozenset[str]:
        return (self.tree | self.forms | self.skills) - self.declared

    def to_dict(self) -> dict[str, Any]:
        return {
            "tree": sorted(self.tree),
            "forms": sorted(self.forms),
            "skills": sorted(self.skills),
            "unbacked_tokens": sorted(self.unbacked_tokens),
        }


@dataclass(frozen=True)
class PlanFacts:
    """What a condition may ask about: the module count, the evidence tokens present and the plan level."""

    module_count: int
    evidence: frozenset[str]
    level: str


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    position = 0
    while text[position:].strip():
        match = _TOKEN.match(text, position)
        if match is None:
            raise ConditionError(f"unexpected character in condition {text!r} at {position}")
        position = match.end()
        kind = match.lastgroup or ""
        tokens.append((kind, match.group(kind)))
    return tokens


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokenize(text)
        self.at = 0

    def fail(self, what: str) -> ConditionError:
        return ConditionError(f"condition {self.text!r}: {what}")

    def peek(self) -> tuple[str, str]:
        return self.tokens[self.at] if self.at < len(self.tokens) else ("end", "")

    def take(self, kind: str, value: str | None = None) -> str:
        found_kind, found = self.peek()
        if found_kind != kind or (value is not None and found != value):
            raise self.fail(f"expected {value or kind}, found {found or 'end'!r}")
        self.at += 1
        return found

    def accept(self, kind: str, value: str) -> bool:
        if self.peek() == (kind, value):
            self.at += 1
            return True
        return False

    def parse(self) -> tuple[Any, ...]:
        tree = self.expr()
        if self.peek()[0] != "end":
            raise self.fail(f"unexpected {self.peek()[1]!r}")
        return tree

    def expr(self) -> tuple[Any, ...]:
        parts = [self.term()]
        while self.accept("word", "or"):
            parts.append(self.term())
        return parts[0] if len(parts) == 1 else ("or", tuple(parts))

    def term(self) -> tuple[Any, ...]:
        parts = [self.factor()]
        while self.accept("word", "and"):
            parts.append(self.factor())
        return parts[0] if len(parts) == 1 else ("and", tuple(parts))

    def factor(self) -> tuple[Any, ...]:
        if self.accept("word", "not"):
            return ("not", self.factor())
        if self.accept("op", "("):
            inner = self.expr()
            self.take("op", ")")
            return inner
        return self.atom()

    def string(self) -> str:
        return self.take("str")[1:-1]

    def atom(self) -> tuple[Any, ...]:
        word = self.take("word")
        if word == "always":
            return ("always",)
        if word == "module_count":
            op = self.take("op")
            if op not in _COMPARE:
                raise self.fail(f"{op!r} is not a comparison")
            return ("count", op, int(self.take("num")))
        if word == "evidence.has":
            self.take("op", "(")
            token = self.string()
            self.take("op", ")")
            return ("evidence", token)
        if word == "workspace.level":
            return self.level_atom()
        raise self.fail(f"unknown term {word!r}")

    def level_atom(self) -> tuple[Any, ...]:
        negate = self.accept("word", "not")
        if self.accept("word", "in"):
            self.take("op", "[")
            values = [self.string()]
            while self.accept("op", ","):
                values.append(self.string())
            self.take("op", "]")
            return ("level_in", tuple(values), negate)
        if negate:
            raise self.fail("'not' must be followed by 'in'")
        op = self.take("op")
        if op not in ("==", "!="):
            raise self.fail(f"{op!r} cannot compare a level")
        return ("level_in", (self.string(),), op == "!=")


@functools.lru_cache(maxsize=512)
def parse_condition(text: str) -> tuple[Any, ...]:
    """The parsed form of ``text``; raises ``ConditionError`` outside the grammar."""
    return _Parser(text).parse()


def _walk(node: tuple[Any, ...], facts: PlanFacts) -> bool:
    kind = node[0]
    if kind == "always":
        return True
    if kind == "count":
        return _COMPARE[node[1]](facts.module_count, node[2])
    if kind == "evidence":
        return node[1] in facts.evidence
    if kind == "level_in":
        negate = node[2] is True
        return (facts.level in node[1]) != negate
    if kind == "not":
        return not _walk(node[1], facts)
    results = (_walk(part, facts) for part in node[1])
    return all(results) if kind == "and" else any(results)


def _collect_evidence(node: tuple[Any, ...], found: list[str]) -> None:
    kind = node[0]
    if kind == "evidence":
        found.append(str(node[1]))
    elif kind == "not":
        _collect_evidence(node[1], found)
    elif kind in ("and", "or"):
        for part in node[1]:
            _collect_evidence(part, found)


def condition_evidence_kinds(text: str) -> tuple[str, ...]:
    """Return every evidence kind named in ``evidence.has(...)`` within ``text``."""
    found: list[str] = []
    _collect_evidence(parse_condition(str(text).strip()), found)
    return tuple(dict.fromkeys(found))


def extract_evidence_kinds(expressions: Iterable[str]) -> frozenset[str]:
    """Return every unique evidence token referenced across ``expressions``."""
    tokens: set[str] = set()
    for expr in expressions:
        tokens.update(condition_evidence_kinds(expr))
    return frozenset(tokens)


def validate_condition_against(
    text: str,
    allowed: AbstractSet[str] | EvidenceVocabulary,
) -> tuple[str, ...]:
    """Parse ``text`` and ensure every referenced ``evidence.has(...)`` token is in ``allowed``."""
    kinds = condition_evidence_kinds(text)
    allowed_set = allowed.declared if isinstance(allowed, EvidenceVocabulary) else allowed
    unknown = [kind for kind in kinds if kind not in allowed_set]
    if unknown:
        raise ConditionError(
            f"condition {text!r}: unknown evidence kind(s): {', '.join(unknown)}"
        )
    return kinds


def evaluate_condition(text: str, facts: PlanFacts) -> bool:
    """Whether the slot condition ``text`` holds for ``facts``."""
    return _walk(parse_condition(str(text).strip()), facts)


__all__ = [
    "ConditionError",
    "EvidenceVocabulary",
    "PlanFacts",
    "condition_evidence_kinds",
    "evaluate_condition",
    "extract_evidence_kinds",
    "parse_condition",
    "validate_condition_against",
]
