"""TypeScript structure and HTTP client evidence through CodeGraph and the bound models."""

from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from architect_framework.application.ports import CodeIndexResult
from architect_framework.application.stages.stage1_parsers import ParserRegistry, default_registry
from architect_framework.application.stages.stage1_parsers_base import ParsedItem

SOURCE_LINES = [
    'import axios from "axios";',  # 1
    'import { z } from "zod";',  # 2
    'import { local } from "./local";',  # 3
    '// fetch("/ghost"); interface Ghost { a: 1 }',  # 4
    "const s = \"interface Fake { a: 1 } fetch('/fake')\";",  # 5
    "/* class Hidden { a = 1 } */",  # 6
    "export interface User {",  # 7
    "  id: number;",  # 8
    "  name?: string;",  # 9
    "  save(): void;",  # 10
    "}",  # 11
    "export type Point = {",  # 12
    "  x: number;",  # 13
    "  y: number;",  # 14
    "};",  # 15
    "export type Id = string | number;",  # 16
    'export enum Status { Open = "open", Closed = "closed" }',  # 17
    "export class Repo {",  # 18
    "  items: User[] = [];",  # 19
    "  find(id: number) { return this.items[id]; }",  # 20
    "}",  # 21
    "export function greet(name: string): string {",  # 22
    "  return `hi ${name}`;",  # 23
    "}",  # 24
    "export const Card = (props: { title: string }) => {",  # 25
    "  return <div>{props.title}</div>;",  # 26
    "};",  # 27
    "export async function load(id: number, url: string) {",  # 28
    '  const a = await fetch("/users");',  # 29
    "  const b = await fetch('/users/1', { method: \"DELETE\" });",  # 30
    '  const c = await axios.post("/orders", {});',  # 31
    "  const d = await fetch(`/users/${id}`);",  # 32
    "  const e = await fetch(url);",  # 33
    "  const f = await fetch(`/static`);",  # 34
    "}",  # 35
]
SOURCE = "\n".join(SOURCE_LINES) + "\n"


def _parse(path: str, text: str) -> list[ParsedItem]:
    parser = default_registry().for_path(path)
    assert parser is not None
    return parser.parse(path, text)


def _one(items: list[ParsedItem], kind: str, name: str) -> ParsedItem:
    (found,) = [i for i in items if i.kind == kind and i.name == name]
    return found


def _digest(start: int, end: int) -> str:
    return hashlib.sha256("\n".join(SOURCE_LINES[start - 1 : end]).encode("utf-8")).hexdigest()


class CodeIndexTypeScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.items = _parse("src/a.tsx", SOURCE)

    def test_every_suffix_resolves_to_the_parser(self) -> None:
        registry = default_registry()
        for suffix in (".ts", ".tsx", ".js", ".jsx"):
            self.assertIsNotNone(registry.for_path(f"x{suffix}"))

    def test_declarations_carry_file_line_range_and_digest_of_their_lines(self) -> None:
        expected = {
            ("entity", "User"): (7, 11),
            ("entity", "Point"): (12, 15),
            ("type", "Id"): (16, 16),
            ("state_set", "Status"): (17, 17),
            ("entity", "Repo"): (18, 21),
            ("function", "greet"): (22, 24),
            ("function", "Card"): (25, 27),
            ("function", "load"): (28, 35),
        }
        for (kind, name), (start, end) in expected.items():
            item = _one(self.items, kind, name)
            self.assertEqual((item.file, item.line_start, item.line_end), ("src/a.tsx", start, end), name)
            self.assertEqual(item.sha256, _digest(start, end), name)

    def test_members_and_structural_tokens(self) -> None:
        self.assertEqual(_one(self.items, "entity", "User").members, ("id", "name", "save"))
        self.assertEqual(_one(self.items, "entity", "Point").members, ("x", "y"))
        self.assertEqual(_one(self.items, "entity", "Repo").members, ("items", "find"))
        self.assertEqual(_one(self.items, "state_set", "Status").members, ("Open", "Closed"))
        for name in ("User", "Point", "Repo"):
            self.assertIn("domain_entity", _one(self.items, "entity", name).tokens)
        self.assertEqual(_one(self.items, "function", "Card").tokens, ())
        self.assertTrue(_one(self.items, "type", "Id").undecided_reason)

    def test_relative_browser_calls_yield_backend_call(self) -> None:
        calls = {i.name: i for i in self.items if "backend_call" in i.tokens and not i.undecided_reason}
        self.assertEqual(set(calls), {"GET /users", "DELETE /users/1", "POST /orders", "GET /users/{id}", "GET /static"})
        self.assertEqual((calls["GET /users"].line_start, calls["GET /users"].line_end), (29, 29))
        self.assertEqual(calls["DELETE /users/1"].line_start, 30)
        self.assertEqual(calls["POST /orders"].sha256, _digest(31, 31))

    def test_dynamic_url_keeps_candidate_tokens(self) -> None:
        (call,) = [i for i in self.items if i.kind == "call" and i.line_start == 33]
        self.assertTrue(call.undecided_reason)
        self.assertEqual(set(call.tokens), {"backend_call", "outbound_call"})

    def test_external_imports_only(self) -> None:
        self.assertEqual(sorted(i.name for i in self.items if i.kind == "import"), ["axios", "zod"])
        self.assertEqual(_one(self.items, "import", "zod").sha256, _digest(2, 2))

    def test_comment_and_string_embedded_code_is_not_parsed(self) -> None:
        names = {i.name for i in self.items}
        self.assertFalse(names & {"Ghost", "Fake", "Hidden", "GET /ghost", "GET /fake"})

    def test_same_file_const_string_url_is_resolved_by_binding(self) -> None:
        text = 'const BASE = "/orders";\nexport function f() {\n  return fetch(BASE, { method: "POST" });\n}\n'
        calls = [i for i in _parse("c.ts", text) if "backend_call" in i.tokens and not i.undecided_reason]
        self.assertEqual([(c.name, c.line_start) for c in calls], [("POST /orders", 3)])

    def test_immutable_same_file_template_prefix_keeps_the_destination(self) -> None:
        text = 'const BASE = "https://api.example.test/v1";\nexport function f(id: string) {\n'
        text += '  return fetch(`${BASE}/orders/${id}`);\n}\n'
        item = _one(_parse("client.ts", text), "call", "GET https://api.example.test/v1/orders/{id}")
        self.assertEqual((item.tokens, item.undecided_reason), (("outbound_call",), ""))

    def test_axios_same_file_base_url_keeps_its_scheme(self) -> None:
        text = 'import axios from "axios";\n'
        text += 'const client = axios.create({ baseURL: "https://api.example.test/v1" });\n'
        text += 'export const order = client.get("/orders");\n'
        item = _one(_parse("client.ts", text), "call", "GET https://api.example.test/v1/orders")
        self.assertEqual((item.tokens, item.undecided_reason), (("outbound_call",), ""))

    def test_unbalanced_or_unterminated_input_is_a_parse_error_item(self) -> None:
        for text in (
            "export function f() {\n  return 1;\n",
            "const a = 'abc\nconst b = 2;\n",
            "const a = ];\n",
            "/* open",
        ):
            items = _parse("bad.ts", text)
            self.assertEqual([i.kind for i in items], ["parse_error"], text)
            self.assertTrue(items[0].undecided_reason)

    def test_line_offset_shifts_lines(self) -> None:
        parser = default_registry().for_path("a.tsx")
        assert parser is not None
        item = _one(parser.parse("a.tsx", SOURCE, 10), "function", "greet")
        self.assertEqual((item.line_start, item.line_end), (32, 34))


class FrontendFixtureTests(unittest.TestCase):
    def test_frontend_app_yields_entity_and_backend_call(self) -> None:
        root = Path(__file__).parent / "fixtures" / "projects" / "frontend_app"
        tokens: set[str] = set()
        for path in sorted(root.rglob("*.ts*")):
            rel = path.relative_to(root).as_posix()
            for item in _parse(rel, path.read_text(encoding="utf-8")):
                self.assertNotEqual(item.kind, "parse_error", rel)
                if not item.undecided_reason:
                    tokens.update(item.tokens)
        self.assertIn("domain_entity", tokens)
        self.assertIn("backend_call", tokens)

    def test_code_index_unavailable_marks_python_and_typescript_unparsed(self) -> None:
        registry = ParserRegistry(code_index_result=CodeIndexResult(available=False, error="missing test binary"))
        for path in ("src/client.ts", "src/client.py"):
            with self.subTest(path=path):
                parser = registry.for_path(path)
                assert parser is not None
                (item,) = parser.parse(path, "")
                self.assertEqual((item.kind, item.tokens), ("unparsed", ()))
                self.assertIn("missing test binary", item.undecided_reason)


if __name__ == "__main__":
    unittest.main()
