"""Headings, sections and front matter outside Stage 1 read through markdown-it-py (SPEC_25 S25.54, CF-54)."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage3_page_structure import validate_page_structure
from architect_framework.application.stages.stage3_page_validation import validate_page_form
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.models.agent_roles import default_agents_dir, parse_agent_front_matter
from architect_framework.infrastructure.skills.asset_resolver import extract_template_headings
from architect_framework.interfaces.mcp.tools_jobs_checks import _frontmatter_page_class

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = REPO_ROOT / "architect_framework"
FRONT = "---\ntitle: Users API\npage_class: api_contract\n---\n"


def _meta():
    from architect_framework.application import markdown_meta

    return markdown_meta


class TestFrontMatter(unittest.TestCase):
    """Test 1: front matter is read as YAML; broken blocks raise FrontMatterError."""

    def test_comment_quote_and_list_give_the_yaml_mapping(self) -> None:
        text = "---\n# who owns it\nname: 'users: api'  # quoted colon\ntags:\n  - a\n  - \"b\"\n---\n# Body\n"
        meta = _meta().front_matter(text)
        self.assertEqual(meta.data, {"name": "users: api", "tags": ["a", "b"]})
        self.assertEqual((meta.line_start, meta.line_end), (1, 7))

    def test_no_front_matter_is_none(self) -> None:
        self.assertIsNone(_meta().front_matter("# Title\n\nBody\n"))

    def test_unclosed_broken_and_non_mapping_raise(self) -> None:
        mm = _meta()
        for text, reason in (
            ("---\ntitle: x\n# Body\n", "unclosed"),
            ("---\ntitle: [x\n---\n", "invalid YAML"),
            ("---\n- a\n- b\n---\n", "mapping"),
        ):
            with self.subTest(reason=reason), self.assertRaises(mm.FrontMatterError) as caught:
                mm.front_matter(text)
            self.assertIn(reason, str(caught.exception))


class TestHeadings(unittest.TestCase):
    def test_front_matter_yields_no_phantom_heading(self) -> None:
        """Test 2: without the plugin, YAML closed by '---' reads as a setext level-2 heading."""
        text = FRONT + "\n## Overview\nBody.\n"
        self.assertEqual([h.title for h in _meta().headings(text, {1, 2})], ["Overview"])
        present = validate_page_structure("p.md", text, template_source="## Overview\n").present_headings
        self.assertEqual(present, ("Overview",))

    def test_fenced_headings_are_not_headings_and_setext_is(self) -> None:
        """Test 3: '## X' in a '~~~' or four-backtick fence is code; a setext level-2 heading is a heading."""
        text = (
            "# Page\n\n~~~md\n## Tilde\n~~~\n\n````md\n```\n## Four\n```\n````\n\n"
            "Setext Title\n------------\n\n## Real\n"
        )
        found = _meta().headings(text, {2})
        self.assertEqual([(h.title, h.line) for h in found], [("Setext Title", 13), ("Real", 16)])
        present = validate_page_structure("p.md", text, template_source="## Real\n").present_headings
        self.assertEqual(present, ("Setext Title", "Real"))


class TestSection(unittest.TestCase):
    """Test 4: section lines end before the next same-or-higher heading, or at the last line."""

    TEXT = "# Page\n\n## A\nbody a\n### A.1\nnested\n## B\nbody b\nlast line\n"

    def test_section_keeps_nested_level_3_heading(self) -> None:
        self.assertEqual(_meta().section(self.TEXT, "a"), (3, 6))

    def test_section_at_end_of_file(self) -> None:
        self.assertEqual(_meta().section(self.TEXT, "  B "), (7, 9))
        self.assertEqual(_meta().section(self.TEXT.rstrip("\n"), "B"), (7, 9))

    def test_missing_section_is_none(self) -> None:
        self.assertIsNone(_meta().section(self.TEXT, "C"))

    def test_contract_fence_after_tilde_fenced_heading_is_found(self) -> None:
        """A '## 3. Executable Boilerplate' inside a '~~~' fence does not open the contract section."""
        page = (
            "---\npage_class: api_contract\nform: rest_openapi\n---\n# Users\n\n"
            "~~~md\n## 3. Executable Boilerplate\n~~~\n\n## 3. Executable Boilerplate\n\n"
            "```yaml\nopenapi: 3.1.0\n```\n"
        )
        self.assertEqual(_meta().section(page, "3. Executable Boilerplate"), (11, 15))
        self.assertTrue(validate_page_form("p.md", page, "api_contract").valid)


class TestCallers(unittest.TestCase):
    def test_template_heading_in_code_fence_is_not_required(self) -> None:
        """Test 5: a template's '## Ví dụ' inside a code fence is not a required page heading."""
        template = "## Tổng quan\n\n~~~markdown\n## Ví dụ\n~~~\n\n```text\n    ## Ví dụ\n```\n\n## Kết luận\n"
        self.assertEqual(extract_template_headings(template), ["Tổng quan", "Kết luận"])

    def test_stage0_fenced_heading_is_not_a_fact(self) -> None:
        """Test 6: '# cài đặt' inside a sh fence is no heading or section fact."""
        readme = "# Dự án\n\n```sh\n# cài đặt\npip install x\n```\n\nSetext\n======\n"
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text(readme, encoding="utf-8")
            facts = FactExtractor(tmp).extract(["README.md"])
        pairs = {(f.kind, f.value) for f in facts if f.kind in ("heading", "section")}
        self.assertEqual(pairs, {("heading", "Dự án"), ("section", "Dự án"), ("heading", "Setext"), ("section", "Setext")})
        lines = {f.value: f.line for f in facts if f.kind == "section"}
        self.assertEqual(lines, {"Dự án": 1, "Setext": 8})

    def test_page_class_agrees_with_the_stage3_reader(self) -> None:
        """Test 7: 'page_class: api  # ghi chú' is 'api', read as YAML like Stage 3's form reader."""
        self.assertEqual(_frontmatter_page_class("---\npage_class: api  # ghi chú\n---\n# P\n"), "api")
        self.assertEqual(_frontmatter_page_class("---\npage_class: 'api'\n---\n"), "api")
        self.assertIsNone(_frontmatter_page_class("# P\n\npage_class: api\n"))
        with self.assertRaises(SchemaError) as caught:
            validate_page_form("p.md", "---\nform: [x\n---\n", "api_contract")
        self.assertEqual(caught.exception.code, "ERR-PAGE-STRUCTURE")
        self.assertIn("Page 'p.md' has invalid YAML frontmatter: ", str(caught.exception))
        with self.assertRaises(SchemaError) as caught:
            validate_page_form("p.md", "---\nform: x\n# no end\n", "api_contract")
        self.assertIn("Page 'p.md' has unclosed YAML frontmatter block", str(caught.exception))


class TestAgentFrontMatter(unittest.TestCase):
    def test_shipped_agents_front_matter_matches_yaml(self) -> None:
        """Test 8: the stdlib agent parser agrees with yaml.safe_load on every shipped agents/*.md."""
        paths = sorted(default_agents_dir().glob("*.md"))
        self.assertTrue(paths)
        for path in paths:
            text = path.read_text(encoding="utf-8")
            with self.subTest(agent=path.name):
                self.assertEqual(parse_agent_front_matter(text, source=path.name), _meta().front_matter(text).data)


class TestNoLineScanning(unittest.TestCase):
    def test_no_hand_rolled_heading_or_front_matter_scan(self) -> None:
        """Test 9: no line scanner for headings, front matter or fences outside markdown_meta and markdown_blocks."""
        allowed = {
            PACKAGE / "application" / "markdown_meta.py",
            PACKAGE / "application" / "stages" / "stage1_parsers_md.py",
        }
        pattern = re.compile(r"""startswith\(\s*["']## ["']|startswith\(\s*["']---["']|\bin_fence\b""")
        hits = [
            f"{path.relative_to(REPO_ROOT).as_posix()}:{number}"
            for path in sorted(PACKAGE.rglob("*.py"))
            if path not in allowed and "console" not in path.relative_to(PACKAGE).parts[:1]
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if pattern.search(line)
        ]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
