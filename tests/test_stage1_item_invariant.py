"""Stage 1 item invariant I1 (P06-47, SPEC_25 S25.10).

Every item a parser returns is either a decided fact (it carries at least one evidence token) or a later decision
point (it carries an ``undecided_reason``). Nothing may sit between the two, undecided yet presented as a fact.
"""

from __future__ import annotations

import json
import unittest
from collections.abc import Iterable
from pathlib import Path

from architect_framework.application.stages.stage1_parsers import default_registry
from architect_framework.application.stages.stage1_parsers_base import ParsedItem

PARSERS_CORPUS = Path(__file__).resolve().parent / "fixtures" / "corpus" / "parsers"
EXPECTED_PATH = PARSERS_CORPUS / "expected.json"

# Container kinds: structure whose child items carry the meaning. A kind is added here only when it is such a
# container, never to make this test pass; an item that falls between "token" and "reason" is a parser bug.
CONTAINER_KINDS: dict[str, str] = {
    "heading": "section structure; the items under it carry the meaning",
    "code_fence": "its content is parsed into separate items; a fence without a parser already has a reason",
    "import": "a dependency edge; its meaning comes from the Stage 0 facts",
    # S25.17: a diagram block records syntax shape only (S14.2, no keyword decides meaning); an unread line is undecided.
    "diagram_node": "a shape in a diagram block; its kind is recorded as shape, never as an evidence token",
    "diagram_edge": "a relation between diagram nodes; it carries no meaning of its own",
    "diagram_group": "a boundary in a diagram block; the nodes it lists carry the structure",
    "diagram_include": "an !include directive; recorded, never read or followed",
}


def _violations(items: Iterable[ParsedItem]) -> list[ParsedItem]:
    """Items that carry neither a token nor an ``undecided_reason`` and are not a named container kind."""
    return [i for i in items if i.kind not in CONTAINER_KINDS and not i.tokens and not i.undecided_reason]


class StageOneItemInvariantTests(unittest.TestCase):
    def test_every_corpus_item_has_a_token_or_an_undecided_reason(self) -> None:
        expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
        self.assertTrue(expected)
        registry = default_registry()
        checked: set[str] = set()
        for filename, spec in sorted(expected.items()):
            target_path = str(spec.get("target_path", filename))
            parser = registry.for_path(target_path)
            self.assertIsNotNone(parser, target_path)
            assert parser is not None
            items = parser.parse(target_path, (PARSERS_CORPUS / filename).read_text(encoding="utf-8"))
            self.assertTrue(items, filename)
            self.assertEqual(_violations(items), [], filename)
            checked.add(filename)
        self.assertEqual(checked, set(expected))

    def test_checker_reports_a_planted_tokenless_reasonless_item(self) -> None:
        planted = ParsedItem(kind="type", name="Money", file="Money.kt", line_start=1, line_end=7, sha256="0" * 64)
        decided = ParsedItem(
            kind="entity", name="Order", file="a.ts", line_start=1, line_end=1, sha256="0" * 64, tokens=("x",)
        )
        undecided = ParsedItem(
            kind="function", name="f", file="a.ts", line_start=2, line_end=2, sha256="0" * 64, undecided_reason="r"
        )
        container = ParsedItem(kind="heading", name="Orders", file="a.md", line_start=1, line_end=1, sha256="0" * 64)
        self.assertEqual(_violations([planted, decided, undecided, container]), [planted])

    def test_every_container_kind_names_its_reason(self) -> None:
        for kind, reason in CONTAINER_KINDS.items():
            self.assertTrue(reason.strip(), kind)


if __name__ == "__main__":
    unittest.main()
