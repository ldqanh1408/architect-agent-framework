"""GraphQL (graphql-core) and AsyncAPI (PyYAML) protocol DSL parser tests (P06-77, SPEC_25 S25.50)."""

from __future__ import annotations

import ast
import hashlib
import unittest
from pathlib import Path

from graphql.error import GraphQLSyntaxError
from graphql.language import Source, get_location, parse as parse_graphql

from architect_framework.application.stages.stage1_parsers import default_registry
from architect_framework.application.stages.stage1_parsers_graphql import GraphQLParser
from architect_framework.application.stages.stage1_parsers_schema import SchemaDocumentParser

PACKAGE_ROOT = Path(__file__).resolve().parent.parent / "architect_framework"


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".", 1)[0])
    return roots


def _sha_lines(text: str, start: int, end: int) -> str:
    lines = text.split("\n")
    return hashlib.sha256("\n".join(lines[start - 1 : end]).encode("utf-8")).hexdigest()


class ProtocolLibraryProbeTests(unittest.TestCase):
    """S25.50 section 6 item 1: library probe and import boundaries."""

    def test_graphql_core_parse_and_get_location_are_1_based(self) -> None:
        text = "type Query {\n  order(id: ID!): String\n}\n"
        source = Source(text)
        doc = parse_graphql(source)
        self.assertEqual(len(doc.definitions), 1)
        defn = doc.definitions[0]
        assert defn.loc is not None
        self.assertEqual(get_location(source, defn.loc.start).line, 1)
        self.assertEqual(get_location(source, defn.loc.end).line, 3)

        with self.assertRaises(GraphQLSyntaxError) as ctx:
            parse_graphql(Source('input Bad {\n  x: String = "unterminated\n}\n'))
        self.assertTrue(ctx.exception.locations)
        self.assertEqual(ctx.exception.locations[0].line, 2)

    def test_only_graphql_parser_module_imports_graphql(self) -> None:
        importers = [
            p.relative_to(PACKAGE_ROOT).as_posix()
            for p in sorted(PACKAGE_ROOT.rglob("*.py"))
            if "graphql" in _imported_roots(p)
        ]
        self.assertEqual(importers, ["application/stages/stage1_parsers_graphql.py"])

    def test_no_module_imports_grpc_tools(self) -> None:
        importers = [
            p.relative_to(PACKAGE_ROOT).as_posix()
            for p in sorted(PACKAGE_ROOT.rglob("*.py"))
            if "grpc_tools" in _imported_roots(p)
        ]
        self.assertEqual(importers, [])


class GraphQLParserUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = GraphQLParser()

    def test_custom_schema_root_extend_block_string_entities_and_enums(self) -> None:
        sdl = (
            "schema {\n"
            "  query: Root\n"
            "}\n\n"
            '"""\n'
            "Block string with { brace inside\n"
            '"""\n'
            "type Root {\n"
            "  order(id: ID!): Order\n"
            "}\n\n"
            "extend type Mutation {\n"
            "  pay(id: ID!): Order\n"
            "}\n\n"
            "type Query {\n"
            "  nonRootField: String\n"
            "}\n\n"
            "interface Node {\n"
            "  id: ID!\n"
            "}\n\n"
            "extend interface Node {\n"
            "  createdAt: String\n"
            "}\n\n"
            "input OrderInput {\n"
            "  total: Int\n"
            "}\n\n"
            "extend input OrderInput {\n"
            "  note: String\n"
            "}\n\n"
            "enum Status {\n"
            "  NEW\n"
            "  PAID\n"
            "}\n\n"
            "extend enum Status {\n"
            "  CANCELLED\n"
            "}\n\n"
            "scalar DateTime\n"
            "union SearchResult = Order\n"
            "directive @auth on FIELD_DEFINITION\n"
            "fragment OrderFields on Order { id }\n"
        )
        items = self.parser.parse("schema.graphql", sdl)
        summary = [(i.kind, i.name, i.tokens, i.members, i.undecided_reason) for i in items]
        self.assertEqual(
            summary,
            [
                ("endpoint", "QUERY order", ("inbound_port", "graphql_schema"), (), ""),
                ("endpoint", "MUTATION pay", ("inbound_port", "graphql_schema"), (), ""),
                ("entity", "Query", ("domain_entity", "graphql_schema"), ("nonRootField",), ""),
                ("entity", "Node", ("domain_entity", "graphql_schema"), ("id",), ""),
                ("entity", "Node", ("domain_entity", "graphql_schema"), ("createdAt",), ""),
                ("entity", "OrderInput", ("domain_entity", "graphql_schema"), ("total",), ""),
                ("entity", "OrderInput", ("domain_entity", "graphql_schema"), ("note",), ""),
                ("state_set", "Status", ("lifecycle_state", "graphql_schema"), ("NEW", "PAID"), ""),
                ("state_set", "Status", ("lifecycle_state", "graphql_schema"), ("CANCELLED",), ""),
            ],
        )
        for item in items:
            self.assertEqual(item.sha256, _sha_lines(sdl, item.line_start, item.line_end))

    def test_default_root_types_including_subscription(self) -> None:
        sdl = (
            "type Query { health: String }\n"
            "type Mutation { createOrder: ID! }\n"
            "type Subscription { orderUpdated: ID! }\n"
        )
        items = self.parser.parse("defaults.graphqls", sdl)
        self.assertEqual(
            [(i.kind, i.name, i.tokens, i.line_start, i.line_end) for i in items],
            [
                ("endpoint", "QUERY health", ("inbound_port", "graphql_schema"), 1, 1),
                ("endpoint", "MUTATION createOrder", ("inbound_port", "graphql_schema"), 2, 2),
                ("endpoint", "SUBSCRIPTION orderUpdated", ("inbound_port", "graphql_schema"), 3, 3),
            ],
        )

    def test_operations_named_and_shorthand(self) -> None:
        ops = (
            "query GetOrder($id: ID!) {\n"
            "  order(id: $id) { id }\n"
            "}\n"
            "mutation PayOrder {\n"
            "  pay { id }\n"
            "}\n"
            "subscription OnOrder {\n"
            "  orderUpdated { id }\n"
            "}\n"
            "{\n"
            "  me { id }\n"
            "}\n"
        )
        items = self.parser.parse("operations.gql", ops)
        self.assertEqual(
            [(i.kind, i.name, i.tokens, i.line_start, i.line_end) for i in items],
            [
                ("call", "QUERY GetOrder", ("backend_call",), 1, 3),
                ("call", "MUTATION PayOrder", ("backend_call",), 4, 6),
                ("call", "SUBSCRIPTION OnOrder", ("backend_call",), 7, 9),
                ("call", "QUERY me", ("backend_call",), 10, 12),
            ],
        )
        for item in items:
            self.assertEqual(item.sha256, _sha_lines(ops, item.line_start, item.line_end))

    def test_syntax_error_reports_single_error_item_naming_line(self) -> None:
        broken = 'input Broken {\n  note: String = "unterminated\n}\n'
        items = self.parser.parse("broken.graphql", broken)
        self.assertEqual(len(items), 1)
        err = items[0]
        self.assertEqual(err.kind, "parse_error")
        self.assertEqual(err.tokens, ())
        self.assertIn("line 2", err.undecided_reason)
        self.assertEqual(err.sha256, _sha_lines(broken, err.line_start, err.line_end))

    def test_line_offset_for_embedded_graphql_fence(self) -> None:
        snippet = "type Query {\n  ping: String\n}\n"
        items = self.parser.parse("api.md", snippet, line_offset=10)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0].line_start, items[0].line_end), (12, 12))

    def test_registry_handles_graphql_suffixes_and_fence_not_prisma(self) -> None:
        reg = default_registry()
        for path in ("schema.graphql", "schema.graphqls", "query.gql"):
            self.assertIsInstance(reg.for_path(path), GraphQLParser, path)
        self.assertIsInstance(reg.for_fence("graphql"), GraphQLParser)
        self.assertIsNone(reg.for_path("prisma/schema.prisma"))


class AsyncApiParserUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = SchemaDocumentParser()

    def test_asyncapi_v2_subscribe_publish_dual_channel_and_schemas(self) -> None:
        doc = (
            "asyncapi: 2.6.0\n"
            "info:\n"
            "  title: Orders\n"
            "  version: 1.0.0\n"
            "channels:\n"
            "  user/signedup:\n"
            "    subscribe:\n"
            "      summary: emit user signed up\n"
            "    publish:\n"
            "      summary: receive user signed up\n"
            "  order/paid:\n"
            "    publish:\n"
            "      summary: receive order paid\n"
            "components:\n"
            "  schemas:\n"
            "    OrderPaid:\n"
            "      type: object\n"
            "      properties:\n"
            "        orderId: {type: string}\n"
            "        status: {type: string, enum: [NEW, PAID]}\n"
        )
        items = self.parser.parse("events.yaml", doc)
        self.assertEqual(
            [(i.kind, i.name, i.tokens, i.members, bool(i.undecided_reason)) for i in items],
            [
                ("event", "user/signedup", ("published_event", "asyncapi"), (), False),
                ("event", "user/signedup", ("consumed_event", "asyncapi"), (), False),
                ("event", "order/paid", ("consumed_event", "asyncapi"), (), False),
                ("entity", "OrderPaid", ("domain_entity",), ("orderId", "status"), False),
                ("state_set", "OrderPaid.status", ("lifecycle_state",), ("NEW", "PAID"), False),
            ],
        )
        # Same channel with both subscribe and publish yields two distinct spans.
        self.assertNotEqual((items[0].line_start, items[0].line_end), (items[1].line_start, items[1].line_end))
        for item in items:
            self.assertEqual(item.sha256, _sha_lines(doc, item.line_start, item.line_end))

    def test_asyncapi_v3_ref_unescaping_inline_and_schemas(self) -> None:
        doc = (
            "asyncapi: 3.0.0\n"
            "info:\n"
            "  title: Orders\n"
            "  version: 1.0.0\n"
            "channels:\n"
            "  userSignedup:\n"
            "    address: user/signedup\n"
            "  order/paid:\n"
            "    description: slash in key and no address\n"
            "operations:\n"
            "  sendUserSignedup:\n"
            "    action: send\n"
            "    channel:\n"
            "      $ref: '#/channels/userSignedup'\n"
            "  receiveOrderPaid:\n"
            "    action: receive\n"
            "    channel:\n"
            "      $ref: '#/channels/order~1paid'\n"
            "  sendInline:\n"
            "    action: send\n"
            "    channel:\n"
            "      address: audit/logged\n"
            "  missingRef:\n"
            "    action: receive\n"
            "    channel:\n"
            "      $ref: '#/channels/doesNotExist'\n"
            "components:\n"
            "  schemas:\n"
            "    AuditLog:\n"
            "      type: object\n"
            "      properties:\n"
            "        actor: {type: string}\n"
        )
        items = self.parser.parse("events_v3.yaml", doc)
        self.assertEqual(
            [(i.kind, i.name, i.tokens, i.members, bool(i.undecided_reason)) for i in items],
            [
                ("event", "user/signedup", ("published_event", "asyncapi"), (), False),
                ("event", "order/paid", ("consumed_event", "asyncapi"), (), False),
                ("event", "audit/logged", ("published_event", "asyncapi"), (), False),
                ("event", "missingRef", (), (), True),
                ("entity", "AuditLog", ("domain_entity",), ("actor",), False),
            ],
        )
        for item in items:
            self.assertTrue(item.tokens or item.undecided_reason)
            self.assertEqual(item.sha256, _sha_lines(doc, item.line_start, item.line_end))

    def test_malformed_asyncapi_yaml_yields_parse_error(self) -> None:
        bad = "asyncapi: 3.0.0\nchannels:\n  broken: [unclosed\n"
        items = self.parser.parse("bad_asyncapi.yaml", bad)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].kind, "parse_error")
        self.assertTrue(items[0].undecided_reason)
        self.assertEqual(items[0].tokens, ())


if __name__ == "__main__":
    unittest.main()
