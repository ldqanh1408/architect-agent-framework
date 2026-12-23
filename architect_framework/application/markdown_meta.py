"""Headings, sections and front matter of a Markdown text, read through markdown-it-py (SPEC_25 S25.54).

One CommonMark source for Stage 0, Stage 3, skills and MCP checks: headings come from Stage 1's
``markdown_blocks`` (CF-18), front matter from the same parse with ``mdit-py-plugins`` ``front_matter_plugin``
and is read by ``yaml.safe_load``. Fenced, ``~~~`` and indented code never yields a heading, setext headings do,
and front matter never turns into a phantom level-2 heading.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.stages.stage1_parsers_md import markdown_blocks

# markdown-it-py reads "\r\n", "\r" and "\n" as one line break each; line numbers here follow it.
_NEWLINE = re.compile(r"\r\n?|\n")
# The opening line front_matter_plugin starts on; with no closing line the plugin yields no block at all.
_OPENING_LINE = re.compile(r"---[ \t]*(?:\r\n?|\n|\Z)")


class FrontMatterError(ValueError):
    """Front matter that opens but does not close, is not YAML, or is not a mapping."""


@dataclass(frozen=True)
class FrontMatter:
    """The front matter mapping and its 1-based inclusive lines, ``---`` delimiters included."""

    data: dict[str, Any] = field(default_factory=dict)
    line_start: int = 1
    line_end: int = 1


@dataclass(frozen=True)
class Heading:
    """A CommonMark ATX or setext heading on 1-based ``line`` (a setext heading's title line)."""

    level: int
    title: str
    line: int


def _lines(text: str) -> list[str]:
    return _NEWLINE.split(text)


def _normalize(title: str) -> str:
    """Case and whitespace normalisation, as Stage 3 compares template headings."""
    return re.sub(r"\s+", " ", title.strip().lower())


def front_matter(text: str) -> FrontMatter | None:
    """The leading front matter of ``text`` as a mapping, or ``None`` when the text has none."""
    block = next((b for b in markdown_blocks(text) if b.kind == "front_matter"), None)
    if block is None:
        if _OPENING_LINE.match(text):
            raise FrontMatterError("unclosed YAML frontmatter block")
        return None
    body = "\n".join(_lines(text)[block.start : block.end - 1])
    try:
        data = app_ports.get_yaml_parser().safe_load(body)
    except app_ports.YamlParseError as exc:
        raise FrontMatterError(f"invalid YAML frontmatter: {exc}") from exc
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise FrontMatterError(f"invalid YAML frontmatter: expected a mapping, got {type(data).__name__}")
    return FrontMatter(data, block.start, block.end)


def headings(text: str, levels: Collection[int]) -> list[Heading]:
    """Headings of ``text`` at ``levels``, in document order."""
    return [
        Heading(block.level, block.title.strip(), block.start)
        for block in markdown_blocks(text)
        if block.kind == "heading" and block.level in levels
    ]


def section(text: str, title: str, level: int = 2) -> tuple[int, int] | None:
    """1-based inclusive lines of the first ``level`` heading titled ``title`` and its body.

    The section ends before the next heading of the same or a smaller level, or at the last line.
    """
    found = headings(text, range(1, 7))
    target = _normalize(title)
    for index, heading in enumerate(found):
        if heading.level != level or _normalize(heading.title) != target:
            continue
        following = next((h.line for h in found[index + 1 :] if h.level <= level), None)
        if following is not None:
            return heading.line, following - 1
        lines = _lines(text)
        last = len(lines) - 1 if len(lines) > 1 and lines[-1] == "" else len(lines)
        return heading.line, last
    return None


def section_by_anchor(text: str, anchor: str, level: int = 2) -> tuple[tuple[int, int], Heading] | None:
    """1-based inclusive lines and matching Heading for the first ``level`` heading ending with ``anchor`` (e.g. ``{#interfaces}``)."""
    found = headings(text, range(1, 7))
    target = anchor.strip().lower()
    if not target:
        return None
    pattern = re.compile(rf"(?:^|\s){re.escape(target)}\s*$")
    for index, heading in enumerate(found):
        if heading.level != level or not pattern.search(heading.title.lower()):
            continue
        following = next((h.line for h in found[index + 1 :] if h.level <= level), None)
        if following is not None:
            return (heading.line, following - 1), heading
        lines = _lines(text)
        last = len(lines) - 1 if len(lines) > 1 and lines[-1] == "" else len(lines)
        return (heading.line, last), heading
    return None


__all__ = ["FrontMatter", "FrontMatterError", "Heading", "front_matter", "headings", "section", "section_by_anchor"]
