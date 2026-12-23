"""Stage 1 parsers behind one port (task M2-06): evidence from structure, never from words."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.ports import CodeFile, CodeIndexResult, CodeNode
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService, SuPartitioner
from architect_framework.application.stages.stage1_parsers import ParsedItem, default_registry
from architect_framework.application.stages.stage1_code_index import CodeIndexParser
from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter

STAGES = Path(__file__).resolve().parent.parent / "architect_framework" / "application" / "stages"

SQL = """-- CREATE TABLE ghost (id int);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    customer TEXT NOT NULL,
    status TEXT CHECK (status IN ('created', 'paid')),
    FOREIGN KEY (customer) REFERENCES customers (name)
);
CREATE TYPE mood AS ENUM ('happy', 'sad');
"""

OPENAPI = """openapi: 3.0.3
info: {title: Shop, version: "1"}
paths:
  /orders:
    get:
      summary: list
    post:
      security:
        - bearer: []
      callbacks:
        onPaid:
          '{$request.body#/url}': {}
  /orders/{id}:
    parameters: []
    delete:
      summary: drop
components:
  securitySchemes:
    bearer: {type: http, scheme: bearer}
  schemas:
    Order:
      type: object
      properties:
        id: {type: integer}
        status: {type: string, enum: [created, paid]}
    Alias:
      type: string
"""

JSON_SCHEMA = (
    '{"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "Invoice",'
    ' "type": "object", "properties": {"number": {"type": "string"}, "state": {"enum": ["open", "closed"]}}}'
)

PY = """import enum
from pydantic import BaseModel


class Row(Base):
    __tablename__ = "orders"
    id = Column(Integer)


class Color(enum.Enum):
    RED = 1
    BLUE = 2


class OrderIn(BaseModel):
    customer: str
    total: float


class Empty:
    pass


@router.post("/{order_id}/pay")
def pay(order_id: int):
    return order_id


@cached
def other():
    return 1
"""


def _by_kind(items: list[ParsedItem], kind: str) -> list[ParsedItem]:
    return [i for i in items if i.kind == kind]


def _has_codegraph() -> bool:
    return bool(CodeGraphAdapter().probe().available)


def _parse(path: str, text: str) -> list[ParsedItem]:
    if path.endswith(".py") and not _has_codegraph():
        if path == "m.py":
            stub = CodeIndexResult(
                available=True,
                files=(CodeFile(path="m.py", language="python", node_count=2, errors=""),),
                nodes=(
                    CodeNode(
                        id="py:Row",
                        kind="class",
                        name="Row",
                        qualified_name="m.Row",
                        file_path="m.py",
                        language="python",
                        start_line=5,
                        end_line=7,
                    ),
                    CodeNode(
                        id="py:Empty",
                        kind="class",
                        name="Empty",
                        qualified_name="m.Empty",
                        file_path="m.py",
                        language="python",
                        start_line=20,
                        end_line=21,
                    ),
                ),
            )
            return CodeIndexParser(stub).parse(path, text)
        return CodeIndexParser(
            CodeIndexResult(available=True, files=(CodeFile(path=path, language="python", node_count=0, errors=""),))
        ).parse(path, text)
    parser = default_registry().for_path(path)
    assert parser is not None, path
    return parser.parse(path, text)


class AnchorTests(unittest.TestCase):
    def test_every_item_anchors_file_line_range_and_sha256_of_its_lines(self) -> None:
        for path, text in (("a.sql", SQL), ("a.yaml", OPENAPI), ("a.json", JSON_SCHEMA), ("a.py", PY)):
            lines = text.split("\n")
            items = _parse(path, text)
            self.assertTrue(items, path)
            for item in items:
                self.assertEqual(item.file, path)
                self.assertTrue(1 <= item.line_start <= item.line_end <= len(lines), (path, item))
                exact = "\n".join(lines[item.line_start - 1 : item.line_end])
                self.assertEqual(item.sha256, hashlib.sha256(exact.encode("utf-8")).hexdigest(), (path, item))


class SqlTests(unittest.TestCase):
    def test_tables_columns_and_check_in_states_come_from_ddl_syntax(self) -> None:
        items = _parse("a.sql", SQL)
        (table,) = _by_kind(items, "table")
        self.assertEqual((table.name, table.tokens), ("orders", ("persistence_requirement", "sql_schema")))
        self.assertEqual(table.members, ("id", "customer", "status"))
        self.assertEqual((table.line_start, table.line_end), (2, 7))
        states = {s.name: s for s in _by_kind(items, "state_set")}
        self.assertEqual(states["orders.status"].members, ("created", "paid"))
        self.assertEqual(states["mood"].members, ("happy", "sad"))
        self.assertEqual(states["mood"].tokens, ("lifecycle_state",))

    def test_commented_out_ddl_is_not_parsed(self) -> None:
        self.assertNotIn("ghost", [i.name for i in _parse("a.sql", SQL)])


class SchemaTests(unittest.TestCase):
    def test_openapi_operations_entities_enums_and_security(self) -> None:
        items = _parse("api.yaml", OPENAPI)
        endpoints = {i.name: i for i in _by_kind(items, "endpoint")}
        self.assertEqual(set(endpoints), {"GET /orders", "POST /orders", "DELETE /orders/{id}"})
        self.assertEqual(endpoints["GET /orders"].tokens, ("inbound_port",))
        self.assertEqual(endpoints["POST /orders"].tokens, ("inbound_port", "authorization_rule", "access_control"))
        (entity,) = _by_kind(items, "entity")
        self.assertEqual((entity.name, entity.members, entity.tokens), ("Order", ("id", "status"), ("domain_entity",)))
        states = _by_kind(items, "state_set")
        self.assertEqual([(s.name, s.members) for s in states], [("Order.status", ("created", "paid"))])
        self.assertEqual([i.tokens for i in _by_kind(items, "callback")], [("outbound_call", "webhook_adapter")])
        self.assertEqual(len(_by_kind(items, "security_scheme")), 1)

    def test_what_structure_cannot_decide_is_reported_undecided(self) -> None:
        items = _parse("api.yaml", OPENAPI)
        undecided = [i for i in items if i.undecided_reason]
        self.assertEqual([i.name for i in undecided], ["Alias"])
        self.assertTrue(all(not i.tokens for i in undecided))

    def test_json_schema_entity_and_enum(self) -> None:
        items = _parse("invoice.json", JSON_SCHEMA)
        (entity,) = _by_kind(items, "entity")
        self.assertEqual((entity.name, entity.members), ("Invoice", ("number", "state")))
        (state,) = _by_kind(items, "state_set")
        self.assertEqual(state.members, ("open", "closed"))

    def test_unrelated_json_is_undecided_and_broken_yaml_is_reported(self) -> None:
        (plain,) = _parse("package.json", '{"name": "x", "version": "1"}')
        self.assertTrue(plain.undecided_reason and not plain.tokens)
        (broken,) = _parse("bad.yaml", "a: [1, 2\nb: }")
        self.assertEqual(broken.kind, "parse_error")
        self.assertTrue(broken.undecided_reason)


class PythonTests(unittest.TestCase):
    def test_ast_classes_routes_and_enums(self) -> None:
        items = _parse("m.py", PY)
        # ``__tablename__`` without an ORM import is no table (S25.66): ``Row`` is an undecided class. The bound
        # SQLAlchemy tables are checked on tests/fixtures/corpus/frameworks/db_python/sa_core.py.
        self.assertEqual(_by_kind(items, "table"), [])
        (row,) = [i for i in items if i.name == "Row"]
        self.assertEqual((row.kind, row.tokens, bool(row.undecided_reason)), ("class", (), True))
        (state,) = _by_kind(items, "state_set")
        self.assertEqual((state.name, state.members), ("Color", ("RED", "BLUE")))
        (entity,) = _by_kind(items, "entity")
        self.assertEqual((entity.name, entity.members), ("OrderIn", ("customer", "total")))
        # ``@router.post(...)`` without a framework import is no endpoint (S25.64): an undecided decorated function.
        # The bound FastAPI routes are checked on tests/fixtures/corpus/frameworks/web_python/fastapi_app.py.
        self.assertEqual(_by_kind(items, "endpoint"), [])
        (pay,) = [i for i in items if i.name == "pay"]
        self.assertEqual((pay.kind, pay.tokens, bool(pay.undecided_reason)), ("function", (), True))

    def test_unknown_constructs_are_undecided_and_syntax_errors_are_items(self) -> None:
        undecided = [i.name for i in _parse("m.py", PY) if i.undecided_reason]
        self.assertEqual(undecided, ["Row", "Empty", "pay", "other"])
        (broken,) = _parse("bad.py", "def (:\n")
        self.assertEqual(broken.kind, "parse_error")


class MarkdownTests(unittest.TestCase):
    MD = "# Orders\n\nThe REST endpoint publishes Kafka events to the database.\n\n```sql\nCREATE TABLE t (a INT);\n```\n"

    def test_prose_yields_no_tokens_and_is_undecided(self) -> None:
        items = _parse("a.md", self.MD)
        prose = _by_kind(items, "prose")
        self.assertEqual(len(prose), 1)
        self.assertTrue(prose[0].undecided_reason and not prose[0].tokens)
        self.assertEqual((prose[0].line_start, prose[0].line_end), (3, 3))
        self.assertEqual(_by_kind(items, "heading")[0].name, "Orders")

    def test_fenced_sql_is_parsed_with_document_line_numbers(self) -> None:
        (table,) = _by_kind(_parse("a.md", self.MD), "table")
        self.assertEqual((table.name, table.line_start), ("t", 6))

    def test_files_without_a_parser_have_none(self) -> None:
        # P06-64 (S25.60 section 3.8): Go is read by the code index now; Dart is not in D-LANG.
        self.assertIsNone(default_registry().for_path("src/main.dart"))


class HarvestIntegrationTests(unittest.TestCase):
    def test_keyword_table_is_gone_and_words_do_not_make_evidence(self) -> None:
        self.assertNotIn("token_keywords", (STAGES / "stage1_harvest.py").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            units = SuPartitioner(tmp).partition_document(
                "docs/a.md", "# T\n\nREST endpoint, Kafka event, jwt role.\n", "tier1_authority"
            )
        self.assertTrue(units)
        self.assertTrue(all(u.evidence_tokens == [] for u in units))

    def test_structure_reaches_units_ledger_and_undecided_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "core").mkdir()
            (root / "core" / "schema.sql").write_text(SQL, encoding="utf-8")
            (root / "core" / "api.yaml").write_text(OPENAPI, encoding="utf-8")
            (root / "core" / "m.py").write_text(PY, encoding="utf-8")
            (root / "core" / "main.go").write_text("export const a = 1;\n", encoding="utf-8")
            inventory = [
                {
                    "path": f"core/{n}",
                    "rel_path": f"core/{n}",
                    "tier_role": "tier2_implementation",
                    "disposition": "included",
                }
                for n in ("schema.sql", "api.yaml", "m.py", "main.go")
            ]
            # Without a codegraph binary a .go file is unparsed and reported. With one, CodeGraph indexes the broken .go
            # file with no error (spike: errors=NULL) and the ast-grep guard (P06-65) reports it as a scoped parse_error.
            Stage1HarvestService(root).execute_harvest(["core"], source_inventory=inventory, self_audit=False)
            ledger = json.loads((root / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
        module = ledger["modules"]["core"]
        self.assertIn("orders", module["tables"])
        self.assertIn("POST /orders", module["endpoints"])
        self.assertIn("paid", module["states"])
        self.assertIn("inbound_port", module["evidence_tokens"])
        reasons = {u["source_path"]: u["reason"] for u in ledger["undecided"]}
        self.assertIn("core/main.go", reasons)
        self.assertTrue(all(u["sha256"] and u["line_start"] for u in ledger["undecided"]))


if __name__ == "__main__":
    unittest.main()
