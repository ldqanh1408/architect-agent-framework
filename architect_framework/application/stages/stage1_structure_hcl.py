"""HCL / Terraform structure read with the ast-grep ``hcl`` grammar (P06-65, SPEC_25 S25.61).

Every top-level block (``resource``, ``data``, ``module``, ``provider``, ``variable``, ``output``, ``locals``,
``terraform``, ...) is one item named by its labels joined with ``.``. What a block means (a database, a network) is not
decided from its words, so each item is undecided and names its block type. A ``.tfvars`` file is only checked for
syntax. A region that does not parse is a scoped ``parse_error``; a heredoc is a string, so braces inside it are text.
"""

from __future__ import annotations

from typing import Any

from . import stage1_astgrep as astgrep
from .stage1_code_index import scoped_errors, without_overlaps
from .stage1_parsers_base import ParsedItem, make_item


def _labels(block: Any) -> list[str]:
    labels: list[str] = []
    for child in block.children()[1:]:
        if child.kind() == "string_lit":
            labels.append("".join(c.text() for c in child.children() if c.kind() == "template_literal"))
        elif child.kind() == "identifier":
            labels.append(child.text())
        elif child.kind() == "block_start":
            break
    return labels


class HclAstGrepParser:
    """Terraform and HCL: each top-level block is one undecided item; a ``.tfvars`` file yields none."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.split("\n")
        try:
            root = astgrep.parse_source("hcl", text)
        except (RuntimeError, ValueError, TypeError) as exc:
            reason = f"HCL not read: {exc}"
            return [make_item(file, lines, 1, len(lines), "unparsed", file, undecided=reason, offset=line_offset)]
        errors = scoped_errors(file, lines, astgrep.error_regions(root), "hcl", line_offset)
        items: list[ParsedItem] = []
        if not file.lower().endswith(".tfvars"):
            body = next((c for c in root.root().children() if c.kind() == "body"), None)
            for block in body.children() if body is not None else []:
                if block.kind() != "block":
                    continue
                kind = block.children()[0].text()
                labels = _labels(block)
                start, end = astgrep.span(block)
                reason = f"HCL {kind} block read by ast-grep; what it means is not decided"
                items.append(
                    make_item(file, lines, start, end, kind, ".".join(labels) or kind, undecided=reason, offset=line_offset)
                )
        return without_overlaps(items, errors)


__all__ = ["HclAstGrepParser"]
