"""SQL read by sqlglot, statement by statement; the only module that imports sqlglot (P06-50, SPEC_25 S25.13).

A file is tokenized by a dialect's tokenizer and split at its ``;`` tokens. Strings, comments and dollar-quoted
bodies are single tokens, so a ``;`` or a ``CREATE TABLE`` inside a function body or ``DO`` block never starts a
statement. Each statement is parsed on its own, so a broken one stays inside its own lines. The dialect is the
first of ``DIALECTS`` whose tokenizer reads the file and whose parser models every statement; else the one that
misses the fewest statements (a tokenizer failure ranks last, ties keep the order). Misses are counted rather than
reads because tokenizers cut a file differently: one that splits a dollar-quoted body adds fragments, not reads.
"""

from __future__ import annotations

import logging
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import accumulate

from sqlglot import exp
from sqlglot.dialects.dialect import Dialect
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokenizer_core import Token, TokenType

DIALECTS = ("postgres", "mysql", "tsql", "sqlite")

# sqlglot logs a warning when it falls back to a Command; that outcome is reported by the statements read here.
logging.getLogger("sqlglot").addHandler(logging.NullHandler())

_NAME = frozenset({TokenType.VAR, TokenType.IDENTIFIER})
_LineOf = Callable[[int], int]


@dataclass(frozen=True, slots=True)
class SqlObject:
    """A schema structure a statement declares: ``table``, ``state_set``, ``relation`` or ``view``."""

    kind: str
    name: str
    line_start: int
    line_end: int
    members: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SqlStatement:
    """One statement with the 1-based lines of its first and last token."""

    line_start: int
    line_end: int
    parsed: bool
    created: str = ""  # the lowercased kind of a parsed CREATE (table, view, index, type, function, ...)
    name: str = ""  # the object name of a statement that does not parse
    objects: tuple[SqlObject, ...] = ()


@dataclass(frozen=True, slots=True)
class SqlFile:
    dialect: str
    statements: tuple[SqlStatement, ...]


_Read = list[tuple[Sequence[Token], exp.Expr | None]]


def statements(text: str) -> SqlFile:
    """Read ``text`` in the first dialect of ``DIALECTS`` that models every statement (else the one missing fewest)."""
    starts = list(accumulate((len(line) + 1 for line in text.split("\n")), initial=0))

    def line_of(offset: int) -> int:
        return bisect_right(starts, offset)

    best: tuple[tuple[bool, int], str, _Read] | None = None
    for name in DIALECTS:
        tokenized, read = _read(Dialect.get_or_raise(name), text)
        # A statement the parser only keeps as a Command fallback is not read by that dialect.
        missed = sum(1 for _, tree in read if tree is None or isinstance(tree, exp.Command))
        rank = (not tokenized, missed)
        if rank == (False, 0):
            best = (rank, name, read)
            break
        if best is None or rank < best[0]:
            best = (rank, name, read)
    assert best is not None
    _, dialect, read = best
    last_line = line_of(max(len(text) - 1, 0))
    return SqlFile(dialect, tuple(_statement(chunk, tree, line_of, last_line) for chunk, tree in read))


def _read(dialect: Dialect, text: str) -> tuple[bool, _Read]:
    """Whether the tokenizer read the file, and each statement with its tree (None when it does not parse)."""
    try:
        tokens = dialect.tokenize(text)
    except TokenError:
        return False, [((), None)]
    chunks: list[list[Token]] = [[]]
    for token in tokens:
        if token.token_type == TokenType.SEMICOLON:
            chunks.append([])
        else:
            chunks[-1].append(token)
    read: _Read = []
    for chunk in (c for c in chunks if c):
        try:
            trees = dialect.parser().parse(chunk, text)
        except ParseError:
            read.append((chunk, None))
        else:
            read.append((chunk, trees[0] if trees else None))
    return True, read


def _statement(chunk: Sequence[Token], tree: exp.Expr | None, line_of: _LineOf, last: int) -> SqlStatement:
    span = (line_of(chunk[0].start), line_of(chunk[-1].end)) if chunk else (1, last)
    if tree is None:
        return SqlStatement(*span, parsed=False, name=_object_name(chunk))
    if isinstance(tree, exp.Command):
        return _enum_type_from_tokens(chunk, span)
    created = str(tree.args.get("kind") or "").lower() if isinstance(tree, exp.Create) else ""
    return SqlStatement(*span, parsed=True, created=created, objects=_objects(tree, span, line_of))


def _object_name(chunk: Sequence[Token]) -> str:
    """The last part of the first qualified identifier, skipping an ``IF [NOT] EXISTS`` clause."""
    i = 0
    while i < len(chunk):
        if chunk[i].token_type not in _NAME:
            i += 1
            continue
        parts = [chunk[i].text]
        i += 1
        while i + 1 < len(chunk) and chunk[i].token_type == TokenType.DOT and chunk[i + 1].token_type in _NAME:
            parts.append(chunk[i + 1].text)
            i += 2
        if i < len(chunk) and chunk[i].token_type in (TokenType.NOT, TokenType.EXISTS):
            continue
        return parts[-1]
    return ""


def _enum_type_from_tokens(chunk: Sequence[Token], span: tuple[int, int]) -> SqlStatement:
    """``CREATE TYPE name AS ENUM ('a', ...)`` that the dialect keeps as a Command, read from its tokens."""
    words = [t.text.upper() for t in chunk]
    if words[:2] != ["CREATE", "TYPE"]:
        return SqlStatement(*span, parsed=True)
    i, parts = 2, []
    while i < len(chunk) and chunk[i].token_type in _NAME:
        parts.append(chunk[i].text)
        if i + 1 < len(chunk) and chunk[i + 1].token_type == TokenType.DOT:
            i += 2
        else:
            i += 1
            break
    if not parts or words[i : i + 3] != ["AS", "ENUM", "("]:
        return SqlStatement(*span, parsed=True)
    body = chunk[i + 3 :]
    inner = body[:-1]
    closed = bool(body) and body[-1].token_type == TokenType.R_PAREN
    values = all(t.token_type == TokenType.STRING for t in inner[0::2])
    commas = all(t.token_type == TokenType.COMMA for t in inner[1::2]) and (not inner or len(inner) % 2 == 1)
    if not (closed and values and commas):
        return SqlStatement(*span, parsed=False, name=parts[-1])
    state = SqlObject("state_set", ".".join(parts), *span, members=tuple(t.text for t in inner[0::2]))
    return SqlStatement(*span, parsed=True, objects=(state,))


def _objects(tree: exp.Expr, span: tuple[int, int], line_of: _LineOf) -> tuple[SqlObject, ...]:
    if isinstance(tree, exp.Alter) and isinstance(tree.this, exp.Table):
        return tuple(_foreign_key(tree.this.name, fk, line_of, span) for fk in tree.find_all(exp.ForeignKey))
    if not isinstance(tree, exp.Create):
        return ()
    kind = str(tree.args.get("kind") or "").upper()
    target = tree.this
    table = target.this if isinstance(target, exp.Schema) else target
    if not isinstance(table, exp.Table):
        return ()
    if kind == "TABLE":
        return _table(tree, table.name, target, span, line_of)
    if kind == "VIEW":
        return (SqlObject("view", table.name, *span),)
    enum = tree.expression
    if kind == "TYPE" and isinstance(enum, exp.DataType) and enum.this == exp.DataType.Type.ENUM:
        name = ".".join(part.name for part in table.parts)
        return (SqlObject("state_set", name, *span, members=_literals(enum.expressions)),)
    return ()


def _table(
    tree: exp.Create, name: str, target: exp.Expression, span: tuple[int, int], line_of: _LineOf
) -> tuple[SqlObject, ...]:
    columns = [c for c in target.expressions if isinstance(c, exp.ColumnDef)] if isinstance(target, exp.Schema) else []
    objects = [SqlObject("table", name, *span, members=tuple(c.name for c in columns))]
    for column in columns:
        kind = column.args.get("kind")
        if isinstance(kind, exp.DataType) and kind.this == exp.DataType.Type.ENUM:
            lines = _lines(line_of, span, column.this, kind)
            objects.append(SqlObject("state_set", f"{name}.{column.name}", *lines, members=_literals(kind.expressions)))
        for ref in column.find_all(exp.Reference):
            if isinstance(ref.parent, exp.ColumnConstraint):
                objects.append(_relation(name, (column.name,), ref, _lines(line_of, span, column)))
    for check in tree.find_all(exp.CheckColumnConstraint):
        for found in check.find_all(exp.In):
            # An exclusion list (NOT IN) is not a closed set of states.
            if found.find_ancestor(exp.Not) is None and isinstance(found.this, exp.Column):
                lines = _lines(line_of, span, found)
                state = f"{name}.{found.this.name}"
                objects.append(SqlObject("state_set", state, *lines, members=_literals(found.expressions)))
    objects.extend(_foreign_key(name, fk, line_of, span) for fk in tree.find_all(exp.ForeignKey))
    return tuple(objects)


def _foreign_key(name: str, fk: exp.ForeignKey, line_of: _LineOf, span: tuple[int, int]) -> SqlObject:
    columns = tuple(c.name for c in fk.expressions)
    return _relation(name, columns, fk.args.get("reference"), _lines(line_of, span, fk))


def _relation(name: str, columns: tuple[str, ...], ref: exp.Expression | None, lines: tuple[int, int]) -> SqlObject:
    target = ref.this if ref is not None else None
    table = target.this if isinstance(target, exp.Schema) else target
    ref_name = table.name if isinstance(table, exp.Table) else ""
    ref_columns = [c.name for c in target.expressions] if isinstance(target, exp.Schema) else []
    to = f"{ref_name}({', '.join(ref_columns)})" if ref_columns else ref_name
    return SqlObject("relation", f"{name}({', '.join(columns)}) -> {to}", *lines, members=(ref_name,))


def _literals(values: Sequence[exp.Expression]) -> tuple[str, ...]:
    return tuple(v.name for v in values if isinstance(v, exp.Literal))


def _lines(line_of: _LineOf, fallback: tuple[int, int], *nodes: exp.Expression | None) -> tuple[int, int]:
    """First and last line of the tokens under ``nodes``; ``fallback`` when none carries a position."""
    offsets = [
        n.meta[key]
        for node in nodes
        if node is not None
        for n in node.walk()
        for key in ("start", "end")
        if key in n.meta
    ]
    return (line_of(min(offsets)), line_of(max(offsets))) if offsets else fallback


__all__ = ["DIALECTS", "SqlFile", "SqlObject", "SqlStatement", "statements"]
