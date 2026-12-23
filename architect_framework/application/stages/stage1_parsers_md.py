"""Markdown parser: one CommonMark block list (markdown-it-py) feeds the units and the items.

Headings, fenced code (delegated by its language tag), indented code, pipe tables, front matter and prose blocks.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.front_matter import front_matter_plugin

from .stage1_parsers_base import ParsedItem, Stage1Parser, make_item

_LOG = logging.getLogger(__name__)
_MD = MarkdownIt("commonmark").enable("table").use(front_matter_plugin)
PROSE_REASON = "prose: meaning is not decided from words"
TABLE_REASON = "table: classification is undecided until rail decision"
CODE_BLOCK_REASON = "indented code block has no language tag"
FRONT_MATTER_REASON = "front matter: metadata is not decided at parse time"
ERR_TABLE_SHAPE = "ERR-TABLE-SHAPE"


@dataclass(frozen=True)
class MarkdownBlock:
    """One CommonMark block on 1-based inclusive lines ``start..end``.

    ``kind`` is ``heading`` (``level``, ``title``), ``fence`` (``lang``; content lines ``start + 1..body_end``),
    ``code_block`` (indented code), ``table`` (``columns``; body ``rows`` as ``(line, raw cells)``) or
    ``front_matter``. Lines no block covers are prose or blank.
    """

    kind: str
    start: int
    end: int
    level: int = 0
    title: str = ""
    lang: str = ""
    body_end: int = 0
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[int, tuple[str, ...]], ...] = ()


def markdown_blocks(text: str) -> list[MarkdownBlock]:
    """Blocks of ``text`` in document order, read by markdown-it-py ("commonmark" + table + front matter)."""
    lines = text.split("\n")
    tokens = _MD.parse(text)
    blocks: list[MarkdownBlock] = []
    for index, token in enumerate(tokens):
        if token.map is None:
            continue
        start, end = token.map[0] + 1, token.map[1]  # the one place a 0-based [start, end) map becomes 1-based lines
        if token.type == "heading_open":
            blocks.append(
                MarkdownBlock("heading", start, end, level=int(token.tag[1:]), title=tokens[index + 1].content)
            )
        elif token.type == "fence":
            words = token.info.strip().split()
            body = token.content.count("\n") + (1 if token.content and not token.content.endswith("\n") else 0)
            blocks.append(
                MarkdownBlock("fence", start, end, lang=words[0].lower() if words else "", body_end=start + body)
            )
        elif token.type in ("code_block", "front_matter"):
            blocks.append(MarkdownBlock(token.type, start, end))
        elif token.type == "table_open":
            table = _table_block(lines, tokens[index + 1 :], start)
            if table is not None:
                blocks.append(table)
    return blocks


def _table_block(lines: list[str], tokens: list[Token], start: int) -> MarkdownBlock | None:
    """A table markdown-it found, with raw cells so ragged rows stay visible (``ERR-TABLE-SHAPE``).

    Body rows end at the first row without an unescaped pipe: markdown-it (GFM) would keep such a line as a row,
    which changes ``test_stage1_parsers_md_tables`` expectations, so that change waits for a decision (S25.18 MUST).
    """
    columns = _split_pipe_cells(lines[start - 1])
    width = 0
    rows: list[tuple[int, tuple[str, ...]]] = []
    for token in tokens:
        if token.type == "table_close":
            break
        if token.type == "th_open":
            width += 1
        elif token.type == "tr_open" and token.map is not None and token.map[0] + 1 > start:
            cells = _split_pipe_cells(lines[token.map[0]])
            if cells is None:
                break
            rows.append((token.map[0] + 1, tuple(cells)))
    if columns is None or len(columns) != width:
        return None
    end = rows[-1][0] if rows else start + 1
    return MarkdownBlock("table", start, end, columns=tuple(columns), rows=tuple(rows))


@dataclass(frozen=True)
class MarkdownTableItem(ParsedItem):
    """Anchored Markdown pipe table (SPEC_03 S03.1 step 2a); classification stays undecided at parse time."""

    anchor: str = ""
    heading_path: tuple[str, ...] = ()
    columns: tuple[str, ...] = ()
    table_class: str = "other"
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data["heading_path"] = list(self.heading_path)
        data["columns"] = list(self.columns)
        data["warnings"] = list(self.warnings)
        return data


@dataclass(frozen=True)
class MarkdownTableRowItem(ParsedItem):
    """One body row of a Markdown pipe table with header-mapped cells and row anchor (SPEC_03 S03.1 step 2a)."""

    line: int = 0
    anchor: str = ""
    heading_path: tuple[str, ...] = ()
    columns: tuple[str, ...] = ()
    cells: dict[str, str] = field(default_factory=dict)
    row_index: int = 0
    table_anchor: str = ""
    table_class: str = "other"
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data["heading_path"] = list(self.heading_path)
        data["columns"] = list(self.columns)
        data["cells"] = dict(self.cells)
        data["warnings"] = list(self.warnings)
        return data


def _find_closing_ticks(text: str, start: int, tick_len: int) -> int:
    n = len(text)
    j = start
    while j < n:
        if text[j] == "`":
            k = j
            while k < n and text[k] == "`":
                k += 1
            if k - j == tick_len:
                return k
            j = k
        else:
            j += 1
    return -1


def _pipe_positions(text: str) -> list[int]:
    """Indices of unescaped ``|`` characters outside inline code spans."""
    pipes: list[int] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
        elif ch == "`":
            k = i
            while k < n and text[k] == "`":
                k += 1
            end = _find_closing_ticks(text, k, k - i)
            i = end if end != -1 else k
        elif ch == "|":
            pipes.append(i)
            i += 1
        else:
            i += 1
    return pipes


def _unescape_cell(raw: str) -> str:
    """Turn ``\\|`` into ``|`` outside inline code spans while preserving inline code content."""
    out: list[str] = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch == "`":
            k = i
            while k < n and raw[k] == "`":
                k += 1
            end = _find_closing_ticks(raw, k, k - i)
            if end != -1:
                out.append(raw[i:end])
                i = end
                continue
            out.append(raw[i:k])
            i = k
        elif ch == "\\" and i + 1 < n and raw[i + 1] == "|":
            out.append("|")
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out).strip()


def _split_pipe_cells(line: str) -> list[str] | None:
    """Split a Markdown pipe-table row into trimmed cell texts, or ``None`` if not a pipe line."""
    if line.startswith("\t") or len(line) - len(line.lstrip(" ")) > 3:
        return None
    s = line.strip()
    if not s:
        return None
    pipes = _pipe_positions(s)
    if not pipes:
        return None
    start = 0
    end = len(s)
    if pipes[0] == 0:
        start = 1
        pipes = pipes[1:]
    if pipes and pipes[-1] == len(s) - 1:
        end = len(s) - 1
        pipes = pipes[:-1]
    bounds = [start, *[p + 1 for p in pipes]]
    ends = [*pipes, end]
    return [_unescape_cell(s[b:e]) for b, e in zip(bounds, ends)]


class MarkdownParser:
    """Fenced code goes to the parser registered for its language tag; pipe tables yield row units; prose stays undecided."""

    def __init__(self, fence_parser: Callable[[str], Stage1Parser | None]) -> None:
        self._fence_parser = fence_parser

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        return self._parse(file, text, line_offset=line_offset, in_fence=False)

    def _parse(self, file: str, text: str, line_offset: int = 0, *, in_fence: bool = False) -> list[ParsedItem]:
        text = text.replace("\r\n", "\n")
        lines = text.split("\n")
        items: list[ParsedItem] = []
        heading_stack: list[tuple[int, str]] = []
        next_line = 1
        for block in markdown_blocks(text):
            if in_fence and block.kind == "table":
                continue  # a table inside an embedded Markdown fence is an example, not a source table
            items.extend(_prose(file, lines, next_line, block.start - 1, line_offset))
            if block.kind == "heading":
                while heading_stack and heading_stack[-1][0] >= block.level:
                    heading_stack.pop()
                heading_stack.append((block.level, block.title))
                items.append(make_item(file, lines, block.start, block.end, "heading", block.title, offset=line_offset))
            elif block.kind == "fence":
                self._fence(file, lines, block, line_offset, items)
            elif block.kind == "table":
                items.extend(_table_items(file, lines, block, line_offset, tuple(t for _, t in heading_stack)))
            elif block.kind == "code_block":
                items.append(
                    make_item(
                        file,
                        lines,
                        block.start,
                        block.end,
                        "code_block",
                        "indented",
                        undecided=CODE_BLOCK_REASON,
                        offset=line_offset,
                    )
                )
            else:
                items.append(
                    make_item(
                        file,
                        lines,
                        block.start,
                        block.end,
                        "front_matter",
                        "front matter",
                        undecided=FRONT_MATTER_REASON,
                        offset=line_offset,
                    )
                )
            next_line = block.end + 1
        items.extend(_prose(file, lines, next_line, len(lines), line_offset))
        return items

    def _fence(self, file: str, lines: list[str], block: MarkdownBlock, offset: int, items: list[ParsedItem]) -> None:
        lang = block.lang
        parser = self._fence_parser(lang)
        if parser is None:
            reason = f"code fence language {lang!r} has no parser" if lang else "code fence has no language tag"
            items.append(
                make_item(
                    file,
                    lines,
                    block.start,
                    block.end,
                    "code_fence",
                    lang or "untagged",
                    undecided=reason,
                    offset=offset,
                )
            )
            return
        items.append(make_item(file, lines, block.start, block.end, "code_fence", lang, offset=offset))
        body = "\n".join(lines[block.start : block.body_end])
        if isinstance(parser, MarkdownParser):
            items.extend(parser._parse(file, body, offset + block.start, in_fence=True))
        else:
            items.extend(parser.parse(file, body, offset + block.start))


def _prose(file: str, lines: list[str], first: int, last: int, offset: int) -> list[ParsedItem]:
    """One undecided prose item per run of non-blank lines in ``first..last`` that no block covers."""
    items: list[ParsedItem] = []
    run = 0
    for number in range(first, last + 2):
        if number <= last and lines[number - 1].strip():
            run = run or number
        elif run:
            items.append(
                make_item(
                    file, lines, run, number - 1, "prose", f"line {run + offset}", undecided=PROSE_REASON, offset=offset
                )
            )
            run = 0
    return items


def _table_items(
    file: str, lines: list[str], block: MarkdownBlock, offset: int, heading_path: tuple[str, ...]
) -> list[ParsedItem]:
    columns = block.columns
    table_anchor = f"{file}#L{block.start + offset}"
    row_items: list[ParsedItem] = []
    any_ragged = False
    for row_index, (line, raw_cells) in enumerate(block.rows):
        row_warnings: tuple[str, ...] = ()
        padded = list(raw_cells)
        if len(raw_cells) != len(columns):
            any_ragged = True
            row_warnings = (ERR_TABLE_SHAPE,)
            _LOG.warning(
                "%s: %s#L%d has %d cell(s), expected %d",
                ERR_TABLE_SHAPE,
                file,
                line + offset,
                len(raw_cells),
                len(columns),
            )
            padded = (padded + [""] * len(columns))[: len(columns)]
        base_row = make_item(
            file,
            lines,
            line,
            line,
            "table_row",
            f"line {line + offset}",
            members=tuple(padded),
            undecided=TABLE_REASON,
            offset=offset,
        )
        row_items.append(
            MarkdownTableRowItem(
                kind=base_row.kind,
                name=base_row.name,
                file=base_row.file,
                line_start=base_row.line_start,
                line_end=base_row.line_end,
                sha256=base_row.sha256,
                tokens=base_row.tokens,
                members=base_row.members,
                undecided_reason=base_row.undecided_reason,
                line=base_row.line_start,
                anchor=f"{file}#L{base_row.line_start}",
                heading_path=heading_path,
                columns=columns,
                cells=dict(zip(columns, padded)),
                row_index=row_index,
                table_anchor=table_anchor,
                table_class="other",
                warnings=row_warnings,
            )
        )
    table_name = heading_path[-1] if heading_path else f"table line {block.start + offset}"
    base_table = make_item(
        file,
        lines,
        block.start,
        block.end,
        "table",
        table_name,
        members=columns,
        undecided=TABLE_REASON,
        offset=offset,
    )
    table_item = MarkdownTableItem(
        kind=base_table.kind,
        name=base_table.name,
        file=base_table.file,
        line_start=base_table.line_start,
        line_end=base_table.line_end,
        sha256=base_table.sha256,
        tokens=base_table.tokens,
        members=base_table.members,
        undecided_reason=base_table.undecided_reason,
        anchor=table_anchor,
        heading_path=heading_path,
        columns=columns,
        table_class="other",
        warnings=(ERR_TABLE_SHAPE,) if any_ragged else (),
    )
    return [table_item, *row_items]
