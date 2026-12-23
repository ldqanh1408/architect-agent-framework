"""The Stage 1 parser port and the anchored item every parser returns (task M2-06).

A parser reads one text and returns items. An item names the file, the 1-based line
range and the sha256 of exactly those lines. Evidence tokens come from the parsed
structure only. A construct whose meaning structure cannot decide carries an
``undecided_reason`` so that a later decision point can resolve it, and it may carry
candidate tokens: the tokens it would have if decided. A candidate token makes a demand
apply (its basis is ``structure:<token>``, so its absence is never established), but it
never reaches ``SourceUnit.evidence_tokens``, the ledger's module evidence or a
structural clause; those take tokens of decided items only. Nothing here guesses
meaning from words. Bound framework models (specified per family with import or
convention binding and literal arguments, ``stage1_models`` and ``stage1_bindings``)
are parsed structure, not heuristic word cue lists.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from typing import Any, Protocol

INBOUND_PORT = "inbound_port"
OUTBOUND_CALL = "outbound_call"
PERSISTENCE = "persistence_requirement"
AUTHORIZATION = "authorization_rule"
DOMAIN_ENTITY = "domain_entity"
LIFECYCLE = "lifecycle_state"


@dataclass(frozen=True)
class ParsedItem:
    """One structural element of a source, anchored to its exact lines."""

    kind: str
    name: str
    file: str
    line_start: int
    line_end: int
    sha256: str
    tokens: tuple[str, ...] = ()
    members: tuple[str, ...] = ()
    undecided_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["tokens"] = list(self.tokens)
        data["members"] = list(self.members)
        return data


class Stage1Parser(Protocol):
    """The single port behind which every Stage 1 parser sits."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        """Return anchored items of ``text``; ``line_offset`` shifts lines for embedded text."""
        ...


def make_item(
    file: str,
    lines: list[str],
    start: int,
    end: int,
    kind: str,
    name: str,
    *,
    tokens: tuple[str, ...] = (),
    members: tuple[str, ...] = (),
    undecided: str = "",
    offset: int = 0,
) -> ParsedItem:
    """Build an item for 1-based inclusive ``start..end`` of ``lines``; trailing blank lines are dropped."""
    last = max(1, min(end, len(lines)))
    first = max(1, min(start, last))
    while last > first and not lines[last - 1].strip():
        last -= 1
    exact = "\n".join(lines[first - 1 : last])
    return ParsedItem(
        kind=kind,
        name=name,
        file=file,
        line_start=first + offset,
        line_end=last + offset,
        sha256=hashlib.sha256(exact.encode("utf-8")).hexdigest(),
        tokens=tokens,
        members=members,
        undecided_reason=undecided,
    )


def error_item(file: str, lines: list[str], reason: str, offset: int = 0) -> ParsedItem:
    """A parse failure the caller can see: a whole-text item that is undecided with the cause."""
    return make_item(file, lines, 1, len(lines), "parse_error", file, undecided=reason, offset=offset)
