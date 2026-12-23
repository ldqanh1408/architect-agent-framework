"""The ast-grep-py 0.51.3 layer of Stage 1 (P06-65, SPEC_25 S25.61, S03.1, S15.2).

One module imports ``ast_grep_py``. It guards code the code index read against partial syntax errors (``ERROR`` and
zero-width nodes), adds the members a language defines and CodeGraph leaves out (Python ``Enum``/``@dataclass``, Go
``struct``, Java ``record``, Kotlin ``data class``) and reads HCL/Terraform structure. The tests marked
``RealCodeGraphGuardTests`` run the real binary through ``AAF_CODEGRAPH_BIN`` and skip with a reason when it is absent.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Sequence
from unittest import mock

from architect_framework.application.ports import CodeFile, CodeIndexResult, CodeNode
from architect_framework.application.stages import stage1_astgrep as astgrep
from architect_framework.application.stages.stage1_code_index import code_index_items
from architect_framework.application.stages.stage1_parsers import ParserRegistry, default_registry
from architect_framework.application.stages.stage1_parsers_base import DOMAIN_ENTITY, LIFECYCLE, ParsedItem
from architect_framework.application.stages.stage1_structure_hcl import HclAstGrepParser

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "architect_framework"
CORPUS = ROOT / "tests" / "fixtures" / "corpus" / "parsers"
FIXTURES = CORPUS / "astgrep"
REAL_BIN = os.environ.get("AAF_CODEGRAPH_BIN", "").strip()
# Built from parts so that a grep of the tree for the retired names finds nothing, this file included.
RETIRED_MODULE = "stage1_parsers" + "_blocks"
RETIRED_PARSER = "Hcl" + "Parser"
# The files CodeGraph recovers symbols from with ``files.errors = NULL`` (spike item 5) and the language of each.
PARTIAL_BROKEN = {
    "astgrep/broken.go": "go",
    "astgrep/broken.cpp": "cpp",
    "astgrep/Broken.java": "java",
    "astgrep/Broken.kt": "kotlin",
    "broken_ts.ts": "typescript",
}
# What CodeGraph recovered from each (name, kind, start, end), so that a symbol inside an error region is dropped.
RECOVERED = {
    "astgrep/broken.go": [("brokenGo", "function", 2, 4)],
    "astgrep/broken.cpp": [("BrokenCpp", "class", 1, 3), ("run", "method", 2, 2)],
    "astgrep/Broken.java": [("Broken", "class", 2, 6), ("foo", "method", 3, 5)],
    "astgrep/Broken.kt": [("brokenKt", "function", 2, 4)],
    "broken_ts.ts": [("brokenOrder", "function", 1, 2)],
}


def _text(rel: str) -> str:
    return (CORPUS / rel).read_text(encoding="utf-8")


def _sha(lines: list[str], start: int, end: int) -> str:
    return hashlib.sha256("\n".join(lines[start - 1 : end]).encode("utf-8")).hexdigest()


def _result(rel: str, language: str, symbols: Sequence[tuple[str, str, int, int]], errors: str = "") -> CodeIndexResult:
    """A code index read of one file whose recovered ``symbols`` are given, as CodeGraph reports them."""
    nodes = tuple(
        CodeNode(f"n{i}", kind, name, name, rel, language, start, end) for i, (name, kind, start, end) in enumerate(symbols)
    )
    return CodeIndexResult(
        available=True, binary="cg", version="1.6.5", files=(CodeFile(rel, language, len(nodes) + 1, errors),), nodes=nodes
    )


def _overlaps(item: ParsedItem, start: int, end: int) -> bool:
    return item.line_start <= end and start <= item.line_end


def _i1(items: Sequence[ParsedItem]) -> list[ParsedItem]:
    return [i for i in items if i.kind != "import" and not i.tokens and not i.undecided_reason]


def _imports_ast_grep(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "ast_grep_py" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "ast_grep_py":
            return True
    return False


class ImportBoundaryTests(unittest.TestCase):
    def test_only_stage1_astgrep_imports_ast_grep_py(self) -> None:
        importers = sorted(p.relative_to(ROOT).as_posix() for p in PACKAGE.rglob("*.py") if _imports_ast_grep(p))
        self.assertEqual(importers, ["architect_framework/application/stages/stage1_astgrep.py"])

    def test_domain_may_not_import_ast_grep_py(self) -> None:
        text = (ROOT / "scripts" / "check_import_contracts.py").read_text(encoding="utf-8")
        tree = ast.parse(text)
        rules = next(
            ast.literal_eval(n.value)
            for n in ast.walk(tree)
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == "RULES"
        )
        domain = next(r for r in rules if r["id"] == "domain-pure")
        self.assertIn("ast_grep_py", domain["forbidden"])

    def test_the_layer_is_installed_at_the_pinned_version(self) -> None:
        self.assertTrue(astgrep.ASTGREP_AVAILABLE, astgrep.ASTGREP_ERROR)
        report = astgrep.astgrep_report()
        self.assertEqual((report["available"], report["version"], report["expected_version"]), (True, "0.51.3", "0.51.3"))
        self.assertEqual(
            set(astgrep.SYNTAX_TO_ASTGREP),
            {"python", "javascript", "typescript", "tsx", "java", "kotlin", "csharp", "go", "rust", "php", "ruby",
             "swift", "c", "cpp", "lua", "hcl", "html"},
        )


class SpanAndRegionTests(unittest.TestCase):
    def test_span_is_one_based_inclusive_and_drops_a_trailing_column_zero_line(self) -> None:
        root = astgrep.parse_source("python", "x = 1\n\ndef f():\n    return 2\n")
        fn = astgrep.match_rules(root, {"rule": {"kind": "function_definition"}})
        self.assertEqual([astgrep.span(n) for n in fn], [(3, 4)])
        self.assertEqual([astgrep.span(n, 10) for n in fn], [(13, 14)])
        hcl = astgrep.parse_source("hcl", "locals {\n  a = 1\n}\n")
        self.assertEqual(astgrep.span(hcl.root()), (1, 3))

    def test_error_and_zero_width_nodes_are_regions_and_capped_at_twenty(self) -> None:
        self.assertEqual(astgrep.error_regions(astgrep.parse_source("go", _text("astgrep/broken.go"))), [(2, 2), (3, 3)])
        self.assertEqual(astgrep.error_regions(astgrep.parse_source("cpp", _text("astgrep/broken.cpp"))), [(2, 2)])
        self.assertEqual(astgrep.error_regions(astgrep.parse_source("python", "")), [])
        many = "".join(f"def f{i}(:\n    pass\n" for i in range(40))
        self.assertLessEqual(len(astgrep.error_regions(astgrep.parse_source("python", many))), astgrep.MAX_ERROR_REGIONS)
        self.assertEqual(astgrep.MAX_ERROR_REGIONS, 20)

    def test_unknown_syntax_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            astgrep.parse_source("cobol", "x")
        self.assertIsNone(astgrep.syntax_for_path("a.dart"))
        self.assertEqual(
            [astgrep.syntax_for_path(p) for p in ("a.tsx", "a.ts", "a.jsx", "a.go", "a.tf", "a.tfvars", "a.hcl")],
            ["tsx", "typescript", "javascript", "go", "hcl", "hcl", "hcl"],
        )


class ErrorGuardTests(unittest.TestCase):
    def test_partially_recovered_files_yield_scoped_parse_errors_and_lose_symbols_in_them(self) -> None:
        for rel, language in PARTIAL_BROKEN.items():
            text = _text(rel)
            lines = text.split("\n")
            items = code_index_items(_result(rel, language, RECOVERED[rel]), rel, text)
            errors = [i for i in items if i.kind == "parse_error"]
            self.assertTrue(errors, rel)
            for err in errors:
                self.assertTrue(err.undecided_reason, rel)
                self.assertEqual(err.tokens, (), rel)
                self.assertLess(err.line_end - err.line_start + 1, max(2, len(lines)), (rel, err))  # scoped, not the file
                self.assertEqual(err.sha256, _sha(lines, err.line_start, err.line_end), (rel, err))
                for other in items:
                    if other.kind != "parse_error":
                        self.assertFalse(_overlaps(other, err.line_start, err.line_end), (rel, other, err))
            self.assertEqual(_i1(items), [], rel)

    def test_the_broken_go_of_the_harvest_test_is_a_scoped_parse_error(self) -> None:
        items = code_index_items(_result("core/main.go", "go", []), "core/main.go", "export const a = 1;\n")
        self.assertEqual([(i.kind, i.line_start, i.line_end) for i in items], [("parse_error", 1, 1)])

    def test_the_index_own_parse_error_still_wins(self) -> None:
        errors = json.dumps([{"code": "parse_error", "message": "boom"}])
        items = code_index_items(_result("a.go", "go", [], errors), "a.go", "package (\n")
        self.assertEqual([(i.kind, i.line_start, i.line_end) for i in items], [("parse_error", 1, 1)])
        self.assertIn("CodeGraph", items[0].undecided_reason)

    def test_no_false_region_on_any_valid_code_fixture(self) -> None:
        expected = json.loads((CORPUS / "expected.json").read_text(encoding="utf-8"))
        checked = []
        for name, spec in sorted(expected.items()):
            target = str(spec.get("target_path", name))
            syntax = astgrep.syntax_for_path(target)
            if spec["valid"] and syntax is not None:
                checked.append(target)
                self.assertEqual(astgrep.error_regions(astgrep.parse_source(syntax, _text(name))), [], name)
        self.assertTrue({"python_service.py", "ts_client.ts", "ts_component.tsx", "terraform_heredoc.tf"} <= set(checked))
        for path in sorted(FIXTURES.iterdir()) + sorted((ROOT / "tests" / "fixtures" / "projects").rglob("*")):
            syntax = astgrep.syntax_for_path(path.name)
            if not path.is_file() or syntax is None or "broken" in path.name.lower():
                continue
            text = path.read_text(encoding="utf-8")
            self.assertEqual(astgrep.error_regions(astgrep.parse_source(syntax, text)), [], path)

    def test_php_with_inline_html_and_c_headers_with_cpp_are_not_false_errors(self) -> None:
        template = "<?php if ($a): ?>\n<p>hi</p>\n<?php endif; ?>\n"
        items = code_index_items(_result("v.php", "php", []), "v.php", template)
        self.assertNotIn("parse_error", [i.kind for i in items])
        header = "class Shape {\npublic:\n    int sides;\n};\n"
        items = code_index_items(_result("s.h", "c", [("Shape", "class", 1, 4)]), "s.h", header)
        self.assertEqual([i.kind for i in items], ["class"])
        broken = "int f( {\n"
        self.assertIn("parse_error", [i.kind for i in code_index_items(_result("b.h", "c", []), "b.h", broken)])
        jsx_in_ts = "export const Card = () => {\n  return <div>{1}</div>;\n};\n"
        items = code_index_items(_result("c.ts", "typescript", [("Card", "function", 1, 3)]), "c.ts", jsx_in_ts)
        self.assertEqual([i.kind for i in items], ["function"])

    def test_the_index_parser_guards_typescript_too(self) -> None:
        # The guard operates on an indexed file even when no CodeGraph binary is installed.
        registry = ParserRegistry(code_index_result=_result("a.ts", "typescript", [("brokenOrder", "function", 1, 2)]))
        parser = registry.for_path("a.ts")
        assert parser is not None
        items = parser.parse("a.ts", _text("broken_ts.ts"))
        self.assertIn("parse_error", [i.kind for i in items])


class MemberTests(unittest.TestCase):
    def _by_name(self, items: Sequence[ParsedItem]) -> dict[str, ParsedItem]:
        return {i.name: i for i in items}

    def test_python_enum_and_dataclass_members_and_the_decorator_line(self) -> None:
        text = _text("python_service.py")
        # CodeGraph names the classes without members and starts LineItem after its decorator (spike item 17).
        symbols = [("InvoiceRow", "class", 5, 9), ("InvoiceStatus", "class", 12, 15), ("LineItem", "class", 19, 22),
                   ("Helper", "class", 25, 26)]
        items = self._by_name(code_index_items(_result("svc.py", "python", symbols), "svc.py", text))
        status, line_item = items["InvoiceStatus"], items["LineItem"]
        self.assertEqual((status.kind, status.tokens, status.members), ("state_set", (LIFECYCLE,), ("DRAFT", "ISSUED", "VOID")))
        self.assertEqual((status.line_start, status.line_end), (12, 15))
        self.assertEqual((line_item.kind, line_item.tokens), ("entity", (DOMAIN_ENTITY,)))
        self.assertEqual((line_item.members, line_item.line_start, line_item.line_end), (("sku", "qty", "unit_price"), 18, 22))
        self.assertEqual((items["Helper"].kind, items["Helper"].tokens), ("class", ()))  # an ordinary class gets no token
        self.assertTrue(items["Helper"].undecided_reason)

    def test_registry_keeps_python_structure_and_undecided_items(self) -> None:
        symbols = [("InvoiceRow", "class", 5, 9), ("InvoiceStatus", "class", 12, 15), ("LineItem", "class", 19, 22),
                   ("Helper", "class", 25, 26), ("create_invoice", "function", 30, 31), ("compute_tax", "function", 35, 36)]
        registry = ParserRegistry(code_index_result=_result("svc.py", "python", symbols))
        parser = registry.for_path("svc.py")
        assert parser is not None
        items = self._by_name(parser.parse("svc.py", _text("python_service.py")))
        self.assertEqual(items["InvoiceRow"].kind, "class")
        self.assertEqual(items["create_invoice"].kind, "function")
        self.assertTrue(items["create_invoice"].undecided_reason)
        self.assertEqual((items["LineItem"].kind, items["LineItem"].line_start), ("entity", 18))
        self.assertEqual(items["InvoiceStatus"].members, ("DRAFT", "ISSUED", "VOID"))

    def test_dataclass_spellings_and_enum_kinds(self) -> None:
        text = (
            "import dataclasses\n\n\n@dataclasses.dataclass(frozen=True)\nclass A:\n    x: int\n    y: str = 'a'\n"
            "    _z = 0\n\n\nclass B(enum.IntEnum, metaclass=M):\n    ONE = 1\n    TWO = THREE = 2\n    _hidden = 0\n"
        )
        items = self._by_name(code_index_items(_result("m.py", "python", []), "m.py", text))
        self.assertEqual((items["A"].kind, items["A"].members, items["A"].line_start), ("entity", ("x", "y"), 4))
        self.assertEqual((items["B"].kind, items["B"].members), ("state_set", ("ONE", "TWO", "THREE")))

    def test_go_struct_members_without_a_token(self) -> None:
        text = _text("astgrep/members.go")
        items = self._by_name(
            code_index_items(_result("members.go", "go", [("User", "struct", 3, 7), ("Plain", "struct", 9, 9)]), "members.go", text)
        )
        self.assertEqual((items["User"].kind, items["User"].members, items["User"].tokens), ("struct", ("Name", "Age", "Year"), ()))
        self.assertEqual((items["User"].line_start, items["User"].line_end), (3, 7))
        self.assertTrue(items["User"].undecided_reason)
        self.assertEqual((items["Plain"].members, items["Plain"].tokens), ((), ()))

    def test_java_record_and_kotlin_data_class_are_entities_with_their_components(self) -> None:
        java = self._by_name(
            code_index_items(_result("R.java", "java", [("Point", "class", 3, 3), ("Plain", "class", 5, 7)]), "R.java",
                             _text("astgrep/Records.java"))
        )
        self.assertEqual((java["Point"].kind, java["Point"].tokens, java["Point"].members), ("entity", (DOMAIN_ENTITY,), ("x", "label")))
        self.assertEqual(java["Plain"].tokens, ())
        kotlin = self._by_name(
            code_index_items(_result("R.kt", "kotlin", [("Money", "class", 3, 3), ("Plain", "class", 5, 5)]), "R.kt",
                             _text("astgrep/Records.kt"))
        )
        self.assertEqual((kotlin["Money"].kind, kotlin["Money"].members), ("entity", ("amount", "currency")))
        self.assertEqual(kotlin["Plain"].tokens, ())

    def test_member_items_are_anchored_and_respect_line_offset(self) -> None:
        text = _text("astgrep/members.go")
        lines = text.split("\n")
        items = code_index_items(_result("members.go", "go", [("User", "struct", 3, 7)]), "members.go", text, 100)
        (user,) = [i for i in items if i.name == "User"]
        self.assertEqual((user.line_start, user.line_end), (103, 107))
        self.assertEqual(user.sha256, _sha(lines, 3, 7))


class HclTests(unittest.TestCase):
    def test_heredocs_with_braces_keep_block_spans(self) -> None:
        items = HclAstGrepParser().parse("main.tf", _text("terraform_heredoc.tf"))
        self.assertEqual(
            [(i.kind, i.name, i.line_start, i.line_end) for i in items],
            [("terraform", "terraform", 1, 3), ("resource", "aws_iam_policy.reader", 5, 13), ("variable", "region", 15, 17),
             ("locals", "locals", 19, 23)],
        )
        self.assertTrue(all(i.undecided_reason and not i.tokens for i in items))

    def test_an_unclosed_heredoc_is_a_scoped_parse_error(self) -> None:
        items = HclAstGrepParser().parse("bad.tf", _text("broken_heredoc.tf"))
        kinds = [i.kind for i in items]
        self.assertIn("parse_error", kinds)
        self.assertEqual([(i.kind, i.name) for i in items if i.kind != "parse_error"], [("variable", "region")])

    def test_tfvars_is_checked_but_yields_no_item_and_the_registry_reads_hcl(self) -> None:
        self.assertEqual(HclAstGrepParser().parse("prod.tfvars", 'region = "eu"\n'), [])
        self.assertEqual([i.kind for i in HclAstGrepParser().parse("bad.tfvars", "region = \n")], ["parse_error"])
        registry = default_registry()
        for path in ("main.tf", "a.hcl", "prod.tfvars"):
            self.assertIsInstance(registry.for_path(path), HclAstGrepParser, path)
        self.assertIsInstance(registry.for_fence("terraform"), HclAstGrepParser)


class FailClosedTests(unittest.TestCase):
    def test_without_ast_grep_hcl_is_unparsed_and_doctor_says_so(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        with mock.patch.object(astgrep, "ASTGREP_AVAILABLE", False), mock.patch.object(
            astgrep, "ASTGREP_ERROR", "ast-grep-py is not installed"
        ):
            (item,) = HclAstGrepParser().parse("main.tf", _text("terraform_heredoc.tf"))
            self.assertEqual(item.kind, "unparsed")
            self.assertIn("ast-grep", item.undecided_reason)
            code = code_index_items(_result("members.go", "go", [("User", "struct", 3, 7)]), "members.go",
                                    _text("astgrep/members.go"))
            self.assertEqual([i.kind for i in code], ["unparsed"])
            with tempfile.TemporaryDirectory() as tmp:
                report = ArchitectMcpServer(Path(tmp), contracts_dir=ROOT / "contracts").architect_doctor()
        block = report["code_index"]["ast_grep"]
        self.assertFalse(block["available"])
        self.assertTrue(block["error"])
        self.assertEqual(set(report["mcp_surface"]), {"tool_count", "tools"})

    def test_doctor_reports_ast_grep_available(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        with tempfile.TemporaryDirectory() as tmp:
            report = ArchitectMcpServer(Path(tmp), contracts_dir=ROOT / "contracts").architect_doctor()
        self.assertEqual(report["code_index"]["ast_grep"]["available"], True)


class RetiredParserTests(unittest.TestCase):
    def test_the_brace_counting_module_and_parser_are_gone(self) -> None:
        self.assertFalse((PACKAGE / "application" / "stages" / f"{RETIRED_MODULE}.py").exists())
        for base in (PACKAGE, ROOT / "tests"):
            for path in base.rglob("*.py"):
                text = path.read_text(encoding="utf-8")
                self.assertNotIn(RETIRED_MODULE, text, path)
                self.assertNotIn(RETIRED_PARSER, text, path)

    def test_no_url_and_no_broad_except_in_the_new_modules(self) -> None:
        for rel in ("stage1_astgrep.py", "stage1_structure_hcl.py", "stage1_code_index.py"):
            text = (PACKAGE / "application" / "stages" / rel).read_text(encoding="utf-8")
            self.assertNotIn("http://", text, rel)
            self.assertNotIn("https://", text, rel)
            self.assertNotIn("except Exception", text, rel)


@unittest.skipUnless(REAL_BIN, "AAF_CODEGRAPH_BIN is not set; the real CodeGraph 1.6.5 binary is absent")
class RealCodeGraphGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter

        if not CodeGraphAdapter().probe(None).available:
            raise unittest.SkipTest("AAF_CODEGRAPH_BIN does not run CodeGraph 1.6.5")
        cls.adapter = CodeGraphAdapter()

    def _index(self, files: dict[str, str]) -> tuple[CodeIndexResult, Any]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ws = Path(tmp.name)
        for rel, text in files.items():
            (ws / rel).parent.mkdir(parents=True, exist_ok=True)
            (ws / rel).write_bytes(text.encode("utf-8"))
        result = self.adapter.index_workspace(ws, sorted(files))
        self.assertTrue(result.available, result.error)
        return result, ws

    def test_real_index_partial_errors_become_scoped_parse_errors(self) -> None:
        files = {rel: _text(rel) for rel in PARTIAL_BROKEN}
        files["core/main.go"] = "export const a = 1;\n"
        result, _ = self._index(files)
        for rel, text in files.items():
            items = code_index_items(result, rel, text)
            errors = [i for i in items if i.kind == "parse_error"]
            self.assertTrue(errors, rel)
            for err in errors:
                for other in items:
                    if other.kind != "parse_error":
                        self.assertFalse(_overlaps(other, err.line_start, err.line_end), (rel, other, err))

    def test_real_index_members_and_no_false_errors(self) -> None:
        files = {
            "svc/python_service.py": _text("python_service.py"),
            "go/members.go": _text("astgrep/members.go"),
            "java/Records.java": _text("astgrep/Records.java"),
            "kt/Records.kt": _text("astgrep/Records.kt"),
            "ts/ts_client.ts": _text("ts_client.ts"),
            "ts/ts_component.tsx": _text("ts_component.tsx"),
        }
        result, _ = self._index(files)
        got: dict[str, dict[str, ParsedItem]] = {}
        for rel, text in files.items():
            items = code_index_items(result, rel, text)
            self.assertNotIn("parse_error", [i.kind for i in items], rel)
            self.assertNotIn("unparsed", [i.kind for i in items], rel)
            self.assertEqual(_i1(items), [], rel)
            got[rel] = {i.name: i for i in items}
        self.assertEqual(got["go/members.go"]["User"].members, ("Name", "Age", "Year"))
        self.assertEqual(got["java/Records.java"]["Point"].kind, "entity")
        self.assertEqual(got["java/Records.java"]["Point"].members, ("x", "label"))
        self.assertEqual(got["kt/Records.kt"]["Money"].members, ("amount", "currency"))
        line_item = got["svc/python_service.py"]["LineItem"]
        self.assertEqual((line_item.kind, line_item.line_start, line_item.members), ("entity", 18, ("sku", "qty", "unit_price")))
        self.assertEqual(got["svc/python_service.py"]["InvoiceStatus"].members, ("DRAFT", "ISSUED", "VOID"))


if __name__ == "__main__":
    unittest.main()
