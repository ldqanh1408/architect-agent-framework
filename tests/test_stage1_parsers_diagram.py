"""Stage 1 Mermaid diagram parser tests (P08-11, SPEC_14 S14.2)."""

from __future__ import annotations

import builtins
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from architect_framework.application.stages.stage1_anchors import anchor_rehashes, make_anchor
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService, SuPartitioner
from architect_framework.application.stages.stage1_parsers import ParsedItem, default_registry


def _parse(path: str, text: str) -> list[ParsedItem]:
    parser = default_registry().for_path(path)
    assert parser is not None, f"missing parser for {path}"
    return parser.parse(path, text)


def _sha_lines(text: str, start: int, end: int) -> str:
    lines = text.splitlines()
    exact = "\n".join(lines[start - 1 : end])
    return hashlib.sha256(exact.encode("utf-8")).hexdigest()


def _assert_anchors_match(test: unittest.TestCase, path: str, text: str, items: list[ParsedItem]) -> None:
    lines = text.splitlines()
    test.assertTrue(items, path)
    for item in items:
        test.assertEqual(item.file, path)
        test.assertTrue(1 <= item.line_start <= item.line_end <= len(lines), (path, item))
        test.assertEqual(item.sha256, _sha_lines(text, item.line_start, item.line_end), (path, item))
        test.assertEqual(getattr(item, "anchor", None), f"{path}#L{item.line_start}", (path, item))


class MermaidSyntaxTests(unittest.TestCase):
    def test_registry_registers_mermaid_files_and_fence_and_excludes_rendered_assets(self) -> None:
        reg = default_registry()
        self.assertIsNotNone(reg.for_fence("mermaid"))
        self.assertIsNotNone(reg.for_path("diagrams/arch.mmd"))
        self.assertIsNotNone(reg.for_path("diagrams/arch.mermaid"))
        for asset in ("diagrams/arch.png", "diagrams/arch.svg", "diagrams/arch.jpg"):
            self.assertIsNone(reg.for_path(asset), asset)

    def test_flowchart_nodes_edges_and_subgraphs(self) -> None:
        flow_text = (
            "flowchart TD\n"
            "  %% Main request flow\n"
            "  subgraph Core [Core Services]\n"
            "    gw[API Gateway] -->|HTTP| api([Order API])\n"
            "    api -. persist .-> db[(OrdersDB)]\n"
            "  end\n"
            "  worker[[AuditWorker]]\n"
        )
        items = _parse("flow.mmd", flow_text)
        _assert_anchors_match(self, "flow.mmd", flow_text, items)

        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        self.assertEqual(set(nodes), {"gw", "api", "db", "worker"})
        self.assertEqual((nodes["gw"].line_start, nodes["gw"].shape), (4, "rect"))
        self.assertEqual((nodes["api"].line_start, nodes["api"].shape), (4, "stadium"))
        self.assertEqual((nodes["db"].line_start, nodes["db"].shape), (5, "cylinder"))
        self.assertEqual((nodes["worker"].line_start, nodes["worker"].shape), (7, "subroutine"))
        self.assertTrue(all(n.diagram_kind == "flowchart" for n in nodes.values()))  # type: ignore[attr-defined]

        edges = [i for i in items if i.kind == "diagram_edge"]
        self.assertEqual([(e.members, e.line_start) for e in edges], [(("gw", "api", "HTTP"), 4), (("api", "db", "persist"), 5)])

        groups = [i for i in items if i.kind == "diagram_group"]
        self.assertEqual(len(groups), 1)
        self.assertEqual((groups[0].name, groups[0].line_start, groups[0].line_end), ("Core Services", 3, 6))
        self.assertEqual(groups[0].shape, "subgraph")  # type: ignore[attr-defined]
        self.assertEqual(set(groups[0].members), {"gw", "api", "db"})

        graph_text = 'graph LR\n  Client["Web [v2]"] ==> Edge((CDN)) --> Store[(Cache)]\n'
        g_items = _parse("edge.mermaid", graph_text)
        _assert_anchors_match(self, "edge.mermaid", graph_text, g_items)
        g_nodes = {i.name: i for i in g_items if i.kind == "diagram_node"}
        self.assertEqual((g_nodes["Client"].shape, g_nodes["Client"].members), ("rect", ("Web [v2]",)))  # type: ignore[attr-defined]
        self.assertEqual(g_nodes["Edge"].shape, "circle")  # type: ignore[attr-defined]
        self.assertEqual(g_nodes["Store"].shape, "cylinder")  # type: ignore[attr-defined]
        self.assertEqual(g_nodes["Client"].diagram_kind, "graph")  # type: ignore[attr-defined]
        g_edges = [i for i in g_items if i.kind == "diagram_edge"]
        self.assertEqual([e.members for e in g_edges], [("Client", "Edge"), ("Edge", "Store")])

    def test_flowchart_inline_edge_labels_trapezoids_and_crlf(self) -> None:
        inline_text = (
            "flowchart TD\n"
            "  A -- calls --> B\n"
            "  B -- two words --> C\n"
            "  C == sync ==> D\n"
            "  D == two words ==> E -- next --> F\n"
            "  F -.-> G -.-> H\n"
            "  H -.- I -.-> J\n"
        )
        items = _parse("inline.mmd", inline_text)
        _assert_anchors_match(self, "inline.mmd", inline_text, items)
        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        self.assertEqual(set(nodes), {"A", "B", "C", "D", "E", "F", "G", "H", "I", "J"})
        edges = [(e.members, e.line_start) for e in items if e.kind == "diagram_edge"]
        self.assertEqual(
            edges,
            [
                (("A", "B", "calls"), 2),
                (("B", "C", "two words"), 3),
                (("C", "D", "sync"), 4),
                (("D", "E", "two words"), 5),
                (("E", "F", "next"), 5),
                (("F", "G"), 6),
                (("G", "H"), 6),
                (("H", "I"), 7),
                (("I", "J"), 7),
            ],
        )
        (bad_dash,) = _parse("bad_dash.mmd", "flowchart TD\n  A -- broken\n")
        self.assertEqual((bad_dash.kind, bad_dash.line_start), ("parse_error", 2))

        (t1,) = _parse("trap1.mmd", "flowchart TD\n  A[/Trap\\]\n")
        self.assertEqual((t1.kind, t1.name, t1.shape, t1.members), ("diagram_node", "A", "trapezoid", ("Trap",)))  # type: ignore[attr-defined]
        (t2,) = _parse("trap2.mmd", "flowchart TD\n  B[\\Alt/]\n")
        self.assertEqual((t2.kind, t2.name, t2.shape, t2.members), ("diagram_node", "B", "trapezoid", ("Alt",)))  # type: ignore[attr-defined]

        mixed = (
            "flowchart TD\n"
            "  A[/Trap\\] --> B[\\Alt/]\n"
            "  P[/Para/] --> T[/Trap2\\]\n"
            "  T2[\\Alt2/] --> P2[\\Para2\\]\n"
            "  C(( (x) )) --> D([ (y) ])\n"
        )
        m_items = _parse("shapes.mmd", mixed)
        _assert_anchors_match(self, "shapes.mmd", mixed, m_items)
        m_nodes = {i.name: i for i in m_items if i.kind == "diagram_node"}
        self.assertEqual((m_nodes["A"].shape, m_nodes["A"].members), ("trapezoid", ("Trap",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["B"].shape, m_nodes["B"].members), ("trapezoid", ("Alt",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["P"].shape, m_nodes["P"].members), ("parallelogram", ("Para",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["T"].shape, m_nodes["T"].members), ("trapezoid", ("Trap2",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["T2"].shape, m_nodes["T2"].members), ("trapezoid", ("Alt2",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["P2"].shape, m_nodes["P2"].members), ("parallelogram", ("Para2",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["C"].shape, m_nodes["C"].members), ("circle", ("(x)",)))  # type: ignore[attr-defined]
        self.assertEqual((m_nodes["D"].shape, m_nodes["D"].members), ("stadium", ("(y)",)))  # type: ignore[attr-defined]
        m_edges = [(e.members, e.line_start) for e in m_items if e.kind == "diagram_edge"]
        self.assertEqual(m_edges, [(("A", "B"), 2), (("P", "T"), 3), (("T2", "P2"), 4), (("C", "D"), 5)])

        (bad_trap,) = _parse("bad_trap.mmd", "flowchart TD\n  Bad[/unclosed\n")
        self.assertEqual((bad_trap.kind, bad_trap.line_start), ("parse_error", 2))

        crlf_text = "flowchart TD\r\n  A[/Trap\\] -- calls --> B\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "crlf.mmd").write_bytes(crlf_text.encode("utf-8"))
            crlf_items = _parse("crlf.mmd", crlf_text)
            _assert_anchors_match(self, "crlf.mmd", crlf_text, crlf_items)
            for item in crlf_items:
                self.assertTrue(anchor_rehashes(root, make_anchor(item.file, item.line_start, item.line_end, item.sha256)), item)

    def test_sequence_diagram_participants_and_messages(self) -> None:
        seq_text = (
            "sequenceDiagram\n"
            "  actor C as Customer\n"
            "  participant API as OrderAPI\n"
            "  participant AuditLog\n"
            "  C->>API: place order\n"
            "  API-->>C: order confirmed\n"
        )
        items = _parse("seq.mmd", seq_text)
        _assert_anchors_match(self, "seq.mmd", seq_text, items)

        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        self.assertEqual(set(nodes), {"C", "API", "AuditLog"})
        self.assertEqual((nodes["C"].line_start, nodes["C"].shape, nodes["C"].members), (2, "actor", ("Customer",)))  # type: ignore[attr-defined]
        self.assertEqual((nodes["API"].line_start, nodes["API"].shape, nodes["API"].members), (3, "participant", ("OrderAPI",)))  # type: ignore[attr-defined]
        # Standalone participant with no arrows is still emitted.
        self.assertEqual((nodes["AuditLog"].line_start, nodes["AuditLog"].shape), (4, "participant"))  # type: ignore[attr-defined]

        edges = [i for i in items if i.kind == "diagram_edge"]
        self.assertEqual(
            [(e.members, e.line_start, e.diagram_kind) for e in edges],  # type: ignore[attr-defined]
            [
                (("C", "API", "place order"), 5, "sequenceDiagram"),
                (("API", "C", "order confirmed"), 6, "sequenceDiagram"),
            ],
        )

    def test_c4_context_container_component_elements_and_rel(self) -> None:
        c4_ctx = (
            "C4Context\n"
            '  Person(user, "Buyer", "Places orders")\n'
            '  System_Boundary(core, "Core") {\n'
            '    System(shop, "Shop", "Order platform")\n'
            "  }\n"
            '  System_Ext(stripe, "Stripe", "Card gateway")\n'
            '  Rel(user, shop, "Submits", "HTTPS")\n'
            '  Rel(shop, stripe, "Charges")\n'
        )
        ctx_items = _parse("ctx.mmd", c4_ctx)
        _assert_anchors_match(self, "ctx.mmd", c4_ctx, ctx_items)
        ctx_nodes = {i.name: i for i in ctx_items if i.kind == "diagram_node"}
        self.assertEqual(ctx_nodes["user"].shape, "Person")  # type: ignore[attr-defined]
        self.assertEqual(ctx_nodes["shop"].shape, "System")  # type: ignore[attr-defined]
        self.assertEqual(ctx_nodes["stripe"].shape, "System_Ext")  # type: ignore[attr-defined]
        self.assertEqual((ctx_nodes["stripe"].line_start, ctx_nodes["stripe"].diagram_kind), (6, "C4Context"))  # type: ignore[attr-defined]
        ctx_groups = [i for i in ctx_items if i.kind == "diagram_group"]
        self.assertEqual([(g.name, g.line_start, g.line_end, g.members) for g in ctx_groups], [("core", 3, 5, ("shop",))])
        ctx_edges = [i for i in ctx_items if i.kind == "diagram_edge"]
        self.assertEqual([(e.members, e.line_start) for e in ctx_edges], [(("user", "shop", "Submits"), 7), (("shop", "stripe", "Charges"), 8)])

        c4_cnt = (
            "C4Container\n"
            '  Container(web, "Web App", "TS")\n'
            '  ContainerDb(pg, "Orders DB", "Postgres")\n'
            '  Rel(web, pg, "Reads")\n'
        )
        cnt_items = _parse("cnt.mmd", c4_cnt)
        _assert_anchors_match(self, "cnt.mmd", c4_cnt, cnt_items)
        cnt_nodes = {i.name: i for i in cnt_items if i.kind == "diagram_node"}
        self.assertEqual((cnt_nodes["web"].shape, cnt_nodes["web"].diagram_kind), ("Container", "C4Container"))  # type: ignore[attr-defined]
        self.assertEqual((cnt_nodes["pg"].shape, cnt_nodes["pg"].line_start), ("ContainerDb", 3))  # type: ignore[attr-defined]

        c4_cmp = (
            "C4Component\n"
            '  Component(ctrl, "OrderController", "FastAPI")\n'
            '  Component(repo, "OrderRepo", "SQLAlchemy")\n'
            '  Rel(ctrl, repo, "Persists")\n'
        )
        cmp_items = _parse("cmp.mmd", c4_cmp)
        _assert_anchors_match(self, "cmp.mmd", c4_cmp, cmp_items)
        cmp_nodes = {i.name: i for i in cmp_items if i.kind == "diagram_node"}
        self.assertEqual((cmp_nodes["ctrl"].shape, cmp_nodes["ctrl"].diagram_kind), ("Component", "C4Component"))  # type: ignore[attr-defined]
        cmp_edges = [i for i in cmp_items if i.kind == "diagram_edge"]
        self.assertEqual([(e.members, e.line_start) for e in cmp_edges], [(("ctrl", "repo", "Persists"), 4)])

    def test_class_er_and_state_diagrams(self) -> None:
        cls_text = (
            "classDiagram\n"
            "  class Order {\n"
            "    +String id\n"
            "    +pay()\n"
            "  }\n"
            "  class Money\n"
            '  Customer "1" --> "*" Order : places\n'
        )
        cls_items = _parse("cls.mmd", cls_text)
        _assert_anchors_match(self, "cls.mmd", cls_text, cls_items)
        cls_nodes = {i.name: i for i in cls_items if i.kind == "diagram_node"}
        self.assertEqual(set(cls_nodes), {"Order", "Money", "Customer"})
        self.assertEqual((cls_nodes["Order"].line_start, cls_nodes["Order"].line_end), (2, 5))
        self.assertEqual(cls_nodes["Order"].members, ("id", "pay"))
        self.assertEqual(cls_nodes["Money"].line_start, 6)
        cls_edges = [i for i in cls_items if i.kind == "diagram_edge"]
        self.assertEqual([(e.members, e.line_start, e.diagram_kind) for e in cls_edges], [(("Customer", "Order", "places"), 7, "classDiagram")])  # type: ignore[attr-defined]

        er_text = (
            "erDiagram\n"
            "  ORDER {\n"
            "    string id PK\n"
            "    string status\n"
            "  }\n"
            "  ORDER ||--o{ LINE_ITEM : contains\n"
        )
        er_items = _parse("er.mmd", er_text)
        _assert_anchors_match(self, "er.mmd", er_text, er_items)
        er_nodes = {i.name: i for i in er_items if i.kind == "diagram_node"}
        self.assertEqual(set(er_nodes), {"ORDER", "LINE_ITEM"})
        self.assertEqual((er_nodes["ORDER"].line_start, er_nodes["ORDER"].line_end), (2, 5))
        self.assertEqual(er_nodes["ORDER"].members, ("id", "status"))
        er_edges = [i for i in er_items if i.kind == "diagram_edge"]
        self.assertEqual([(e.members, e.line_start, e.diagram_kind) for e in er_edges], [(("ORDER", "LINE_ITEM", "contains"), 6, "erDiagram")])  # type: ignore[attr-defined]

        state_text = (
            "stateDiagram-v2\n"
            '  state "Pending Payment" as pending\n'
            "  [*] --> pending\n"
            "  pending --> paid: pay\n"
            "  paid --> refunded: refund\n"
        )
        st_items = _parse("state.mmd", state_text)
        _assert_anchors_match(self, "state.mmd", state_text, st_items)
        st_nodes = {i.name: i for i in st_items if i.kind == "diagram_node"}
        self.assertEqual(set(st_nodes), {"pending", "paid", "refunded"})
        self.assertEqual(st_nodes["pending"].line_start, 2)
        st_edges = [i for i in st_items if i.kind == "diagram_edge"]
        self.assertEqual(
            [(e.members, e.line_start, e.diagram_kind) for e in st_edges],  # type: ignore[attr-defined]
            [
                (("[*]", "pending"), 3, "stateDiagram-v2"),
                (("pending", "paid", "pay"), 4, "stateDiagram-v2"),
                (("paid", "refunded", "refund"), 5, "stateDiagram-v2"),
            ],
        )

        st_v1 = "stateDiagram\n  state Active {\n    idle --> busy: start\n  }\n"
        v1_items = _parse("state_v1.mmd", st_v1)
        _assert_anchors_match(self, "state_v1.mmd", st_v1, v1_items)
        v1_groups = [i for i in v1_items if i.kind == "diagram_group"]
        self.assertEqual([(g.name, g.line_start, g.line_end, g.members, g.diagram_kind) for g in v1_groups], [("Active", 2, 4, ("idle", "busy"), "stateDiagram")])  # type: ignore[attr-defined]

    def test_no_keyword_decides_meaning_shape_only_from_syntax(self) -> None:
        text = (
            "C4Container\n"
            '  System_Ext(ext_api, "REST endpoint JWT auth", "External billing")\n'
            '  ContainerDb(orders_db, "PostgreSQL Table", "Persisted state")\n'
            '  System(core_sys, "Kafka event bus", "Internal")\n'
            '  Rel(core_sys, orders_db, "SQL query")\n'
        )
        items = _parse("keywords.mmd", text)
        self.assertTrue(items)
        for item in items:
            self.assertEqual(item.tokens, (), item)
            self.assertEqual(item.undecided_reason, "", item)
        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        self.assertEqual(nodes["ext_api"].shape, "System_Ext")  # type: ignore[attr-defined]
        self.assertEqual(nodes["orders_db"].shape, "ContainerDb")  # type: ignore[attr-defined]
        self.assertEqual(nodes["core_sys"].shape, "System")  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "arch.mmd").write_text(text, encoding="utf-8")
            units = SuPartitioner(root).partition_document("arch.mmd", text, "tier1_authority")
        self.assertTrue(units)
        self.assertTrue(all(u.evidence_tokens == [] for u in units))

    def test_unknown_diagram_type_gives_undecided_diagram_item(self) -> None:
        text = 'pie title Order Distribution\n  "Paid" : 80\n  "Refunded" : 20\n'
        items = _parse("chart.mmd", text)
        _assert_anchors_match(self, "chart.mmd", text, items)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.kind, "diagram")
        self.assertEqual(item.diagram_kind, "pie")  # type: ignore[attr-defined]
        self.assertEqual(item.tokens, ())
        self.assertTrue(item.undecided_reason)

    def test_parse_errors_yield_error_item_with_line_never_exception(self) -> None:
        unclosed_subgraph = "flowchart TD\n  subgraph Core\n    A --> B\n"
        sub_items = _parse("bad_sub.mmd", unclosed_subgraph)
        self.assertEqual([i.kind for i in sub_items], ["diagram_node", "diagram_node", "diagram_edge", "parse_error"])
        err1 = sub_items[-1]
        self.assertEqual(err1.kind, "parse_error")
        self.assertEqual((err1.line_start, err1.line_end), (2, 3))
        self.assertEqual(err1.anchor, "bad_sub.mmd#L2")  # type: ignore[attr-defined]
        self.assertIn("2", err1.undecided_reason)
        self.assertEqual(err1.tokens, ())

        bad_state = "stateDiagram-v2\n  pending --> paid: pay\n  broken arrow >>> ??? !!!\n"
        state_items = _parse("bad_state.mmd", bad_state)
        self.assertEqual([i.kind for i in state_items], ["diagram_node", "diagram_node", "diagram_edge", "parse_error"])
        err2 = state_items[-1]
        self.assertEqual(err2.kind, "parse_error")
        self.assertEqual(err2.line_start, 3)
        self.assertEqual(err2.anchor, "bad_state.mmd#L3")  # type: ignore[attr-defined]
        self.assertIn("3", err2.undecided_reason)

        bad_c4 = 'C4Context\n  System(ok, "OK")\n  Rel(only_one_arg)\n'
        c4_items = _parse("bad_c4.mmd", bad_c4)
        self.assertEqual([(i.kind, i.name) for i in c4_items[:-1]], [("diagram_node", "ok")])
        err3 = c4_items[-1]
        self.assertEqual(err3.kind, "parse_error")
        self.assertEqual(err3.line_start, 3)
        self.assertIn("3", err3.undecided_reason)

        (err4,) = _parse("empty.mmd", "%% only comment\n   \n")
        self.assertEqual(err4.kind, "parse_error")
        self.assertEqual(err4.line_start, 1)

        bad_md = "# Title\n\n```mermaid\nflowchart TD\n  A[unclosed\n```\n"
        md_errs = [i for i in _parse("docs/bad.md", bad_md) if i.kind == "parse_error"]
        self.assertEqual(len(md_errs), 1)
        self.assertEqual(md_errs[0].line_start, 5)
        self.assertEqual(md_errs[0].anchor, "docs/bad.md#L5")  # type: ignore[attr-defined]
        self.assertIn("5", md_errs[0].undecided_reason)

    def test_markdown_mermaid_fence_and_harvest_anchors(self) -> None:
        md = (
            "# Architecture\n"
            "\n"
            "The system diagram uses Mermaid.\n"
            "\n"
            "```mermaid\n"
            "C4Container\n"
            '  Container(api, "Orders API", "Python")\n'
            '  ContainerDb(db, "Orders DB", "Postgres")\n'
            '  Rel(api, db, "Persists")\n'
            "```\n"
        )
        mmd = "stateDiagram-v2\n  pending --> paid: pay\n"
        items = _parse("docs/arch.md", md)
        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        edges = [i for i in items if i.kind == "diagram_edge"]
        self.assertEqual((nodes["api"].line_start, nodes["api"].anchor), (7, "docs/arch.md#L7"))  # type: ignore[attr-defined]
        self.assertEqual((nodes["db"].line_start, nodes["db"].anchor, nodes["db"].shape), (8, "docs/arch.md#L8", "ContainerDb"))  # type: ignore[attr-defined]
        self.assertEqual((edges[0].line_start, edges[0].anchor, edges[0].members), (9, "docs/arch.md#L9", ("api", "db", "Persists")))  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "arch.md").write_text(md, encoding="utf-8")
            (root / "docs" / "orders.mermaid").write_text(mmd, encoding="utf-8")
            inventory = [
                {"path": "docs/arch.md", "rel_path": "docs/arch.md", "tier_role": "tier1_authority", "disposition": "included"},
                {"path": "docs/orders.mermaid", "rel_path": "docs/orders.mermaid", "tier_role": "tier1_authority", "disposition": "included"},
            ]
            Stage1HarvestService(root).execute_harvest(["orders"], source_inventory=inventory, self_audit=False)
            units_data = json.loads((root / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
            diagram_structs = [
                s
                for u in units_data
                for s in u["structure"]
                if s["kind"] in ("diagram_node", "diagram_edge")
            ]
            self.assertTrue(diagram_structs)
            for s in diagram_structs:
                self.assertEqual(s["anchor"], f"{s['file']}#L{s['line_start']}")
                self.assertTrue(anchor_rehashes(root, make_anchor(s["file"], s["line_start"], s["line_end"], s["sha256"])))


class PlantUmlSyntaxTests(unittest.TestCase):
    def test_registry_registers_plantuml_files_and_fences_and_excludes_assets(self) -> None:
        reg = default_registry()
        for tag in ("plantuml", "puml", "PlantUML"):
            self.assertIsNotNone(reg.for_fence(tag), tag)
        for path in ("diagrams/arch.puml", "diagrams/arch.plantuml", "diagrams/common.iuml"):
            self.assertIsNotNone(reg.for_path(path), path)
        for asset in ("diagrams/arch.png", "diagrams/arch.svg", "diagrams/arch.jpg"):
            self.assertIsNone(reg.for_path(asset), asset)

    def test_standalone_declarations_emit_diagram_nodes_without_arrows(self) -> None:
        # Exact v4 defect case: standalone `actor Customer` with no arrows must yield a diagram_node.
        v4_items = _parse("v4_defect.puml", "@startuml\nactor Customer\n@enduml\n")
        _assert_anchors_match(self, "v4_defect.puml", "@startuml\nactor Customer\n@enduml\n", v4_items)
        self.assertEqual(len(v4_items), 1)
        self.assertEqual((v4_items[0].kind, v4_items[0].name, v4_items[0].line_start), ("diagram_node", "Customer", 2))
        self.assertEqual((v4_items[0].shape, v4_items[0].diagram_kind, v4_items[0].tokens), ("actor", "plantuml", ()))  # type: ignore[attr-defined]

        bare_items = _parse("fragment.iuml", "participant OrderService\n")
        self.assertEqual(len(bare_items), 1)
        self.assertEqual((bare_items[0].kind, bare_items[0].name, bare_items[0].shape), ("diagram_node", "OrderService", "participant"))  # type: ignore[attr-defined]

        text = (
            "@startuml\n"
            "actor Customer\n"
            'actor "External Admin" as admin <<Admin>>\n'
            "participant OrderService\n"
            'participant "Auth Gateway" as auth\n'
            "component BillingEngine\n"
            "node WorkerCluster\n"
            "database OrdersDB\n"
            "queue EventBus\n"
            "boundary ApiBoundary\n"
            "control FlowCtrl\n"
            "entity OrderEntity\n"
            "collections BatchItems\n"
            "@enduml\n"
        )
        items = _parse("decls.puml", text)
        _assert_anchors_match(self, "decls.puml", text, items)
        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        expected = {
            "Customer": (2, "actor", ()),
            "admin": (3, "actor", ("External Admin",)),
            "OrderService": (4, "participant", ()),
            "auth": (5, "participant", ("Auth Gateway",)),
            "BillingEngine": (6, "component", ()),
            "WorkerCluster": (7, "node", ()),
            "OrdersDB": (8, "database", ()),
            "EventBus": (9, "queue", ()),
            "ApiBoundary": (10, "boundary", ()),
            "FlowCtrl": (11, "control", ()),
            "OrderEntity": (12, "entity", ()),
            "BatchItems": (13, "collections", ()),
        }
        self.assertEqual(set(nodes), set(expected))
        for nid, (ln, shp, mems) in expected.items():
            node = nodes[nid]
            self.assertEqual((node.line_start, node.shape, node.members), (ln, shp, mems), nid)  # type: ignore[attr-defined]
            self.assertEqual((node.diagram_kind, node.tokens), ("plantuml", ()), nid)  # type: ignore[attr-defined]

    def test_plantuml_arrows_labels_groups_comments_and_notes(self) -> None:
        text = (
            "@startuml order_flow\n"
            "' Single-line comment with ignored -> arrow\n"
            "/' Multi-line\n"
            "   block comment with actor Ghost '/\n"
            "skinparam componentStyle rectangle\n"
            "actor Customer\n"
            "note left of Customer : primary buyer\n"
            'package "Core Domain" {\n'
            "  component OrderService\n"
            "  database OrdersDB\n"
            "}\n"
            'rectangle "Messaging" {\n'
            "  queue EventBus\n"
            "}\n"
            "note over OrderService, OrdersDB\n"
            "  transactional write\n"
            "end note\n"
            "Customer -> OrderService : place order\n"
            "OrderService --> OrdersDB : persist\n"
            "OrderService ..> EventBus : publish event\n"
            "Customer <-- OrderService : confirmation\n"
            "BillingEngine ---> PaymentAPI : charge\n"
            "OrderService .right.> AuditLog\n"
            "@enduml\n"
        )
        items = _parse("orders.puml", text)
        _assert_anchors_match(self, "orders.puml", text, items)

        nodes = {i.name: i for i in items if i.kind == "diagram_node"}
        self.assertNotIn("Ghost", nodes)
        self.assertEqual(set(nodes), {"Customer", "OrderService", "OrdersDB", "EventBus", "BillingEngine", "PaymentAPI", "AuditLog"})
        self.assertEqual(nodes["Customer"].shape, "actor")  # type: ignore[attr-defined]
        self.assertEqual(nodes["OrderService"].shape, "component")  # type: ignore[attr-defined]
        self.assertEqual(nodes["OrdersDB"].shape, "database")  # type: ignore[attr-defined]
        self.assertEqual(nodes["EventBus"].shape, "queue")  # type: ignore[attr-defined]

        groups = {g.name: g for g in items if g.kind == "diagram_group"}
        self.assertEqual(set(groups), {"Core Domain", "Messaging"})
        self.assertEqual((groups["Core Domain"].shape, groups["Core Domain"].line_start, groups["Core Domain"].line_end), ("package", 8, 11))  # type: ignore[attr-defined]
        self.assertEqual(set(groups["Core Domain"].members), {"OrderService", "OrdersDB"})
        self.assertEqual((groups["Messaging"].shape, groups["Messaging"].line_start, groups["Messaging"].line_end), ("rectangle", 12, 14))  # type: ignore[attr-defined]
        self.assertEqual(set(groups["Messaging"].members), {"EventBus"})

        edges = [(e.members, e.line_start, e.diagram_kind) for e in items if e.kind == "diagram_edge"]  # type: ignore[attr-defined]
        self.assertEqual(
            edges,
            [
                (("Customer", "OrderService", "place order"), 18, "plantuml"),
                (("OrderService", "OrdersDB", "persist"), 19, "plantuml"),
                (("OrderService", "EventBus", "publish event"), 20, "plantuml"),
                (("OrderService", "Customer", "confirmation"), 21, "plantuml"),
                (("BillingEngine", "PaymentAPI", "charge"), 22, "plantuml"),
                (("OrderService", "AuditLog"), 23, "plantuml"),
            ],
        )

        comp_text = (
            "[Web App] --> [API Gateway] : HTTPS\n"
            "Customer -> (Place Order) : submits\n"
            "class Order {\n"
            "  +String id\n"
            "  +pay()\n"
            "}\n"
        )
        c_items = _parse("components.plantuml", comp_text)
        _assert_anchors_match(self, "components.plantuml", comp_text, c_items)
        c_nodes = {i.name: i for i in c_items if i.kind == "diagram_node"}
        self.assertEqual(c_nodes["Web App"].shape, "component")  # type: ignore[attr-defined]
        self.assertEqual(c_nodes["Place Order"].shape, "usecase")  # type: ignore[attr-defined]
        self.assertEqual((c_nodes["Order"].shape, c_nodes["Order"].line_start, c_nodes["Order"].line_end, c_nodes["Order"].members), ("class", 3, 6, ("id", "pay")))  # type: ignore[attr-defined]

    def test_include_directives_recorded_without_reading_external_files(self) -> None:
        puml = (
            "@startuml\n"
            "!include ../secret.txt\n"
            "!include_once /etc/passwd\n"
            '!include_many "shared/common.iuml"\n'
            "!includesub base.puml!MAIN\n"
            "actor Customer\n"
            "Customer -> OrderService : place order\n"
            "@enduml\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            (ws / "docs").mkdir(parents=True)
            (ws / "docs" / "arch.puml").write_text(puml, encoding="utf-8")
            (root / "secret.txt").write_text("@startuml\nactor SecretActor\n@enduml\n", encoding="utf-8")

            opened: list[object] = []
            real_open = builtins.open
            real_read_text = Path.read_text

            def spy_open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
                opened.append(file)
                return real_open(file, *args, **kwargs)

            def spy_read_text(self_path: Path, *args, **kwargs) -> str:
                opened.append(self_path)
                return real_read_text(self_path, *args, **kwargs)

            parser = default_registry().for_path("docs/arch.puml")
            self.assertIsNotNone(parser)
            with patch("builtins.open", side_effect=spy_open), patch.object(Path, "read_text", spy_read_text):
                items = parser.parse("docs/arch.puml", puml)  # type: ignore[union-attr]
            self.assertEqual(opened, [])

            _assert_anchors_match(self, "docs/arch.puml", puml, items)
            includes = [i for i in items if i.kind == "diagram_include"]
            self.assertEqual(
                [(i.name, i.shape, i.line_start, i.tokens) for i in includes],  # type: ignore[attr-defined]
                [
                    ("../secret.txt", "!include", 2, ()),
                    ("/etc/passwd", "!include_once", 3, ()),
                    ("shared/common.iuml", "!include_many", 4, ()),
                    ("base.puml!MAIN", "!includesub", 5, ()),
                ],
            )
            self.assertNotIn("SecretActor", [i.name for i in items])

            inventory = [{"path": "docs/arch.puml", "rel_path": "docs/arch.puml", "tier_role": "tier1_authority", "disposition": "included"}]
            Stage1HarvestService(ws).execute_harvest(["orders"], source_inventory=inventory, self_audit=False)
            units_data = json.loads((ws / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
            persisted_includes = [s for u in units_data for s in u["structure"] if s["kind"] == "diagram_include"]
            self.assertEqual([s["name"] for s in persisted_includes], ["../secret.txt", "/etc/passwd", "shared/common.iuml", "base.puml!MAIN"])
            for s in persisted_includes:
                self.assertEqual(s["anchor"], f"{s['file']}#L{s['line_start']}")
                self.assertTrue(anchor_rehashes(ws, make_anchor(s["file"], s["line_start"], s["line_end"], s["sha256"])))

    def test_plantuml_crlf_anchors_and_markdown_fences(self) -> None:
        crlf_text = "@startuml\r\nactor Customer\r\nCustomer -> API : place order\r\n@enduml\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "crlf.puml").write_bytes(crlf_text.encode("utf-8"))
            crlf_items = _parse("crlf.puml", crlf_text)
            _assert_anchors_match(self, "crlf.puml", crlf_text, crlf_items)
            for item in crlf_items:
                self.assertTrue(anchor_rehashes(root, make_anchor(item.file, item.line_start, item.line_end, item.sha256)), item)

            md = (
                "# Orders Architecture\n"
                "\n"
                "```plantuml\n"
                "actor Buyer\n"
                "database OrdersDB\n"
                "Buyer -> OrdersDB : query\n"
                "```\n"
                "\n"
                "```puml\n"
                "queue Events\n"
                "OrderWorker ..> Events : emit\n"
                "```\n"
            )
            md_items = _parse("docs/orders.md", md)
            nodes = {i.name: i for i in md_items if i.kind == "diagram_node"}
            edges = [i for i in md_items if i.kind == "diagram_edge"]
            self.assertEqual((nodes["Buyer"].line_start, nodes["Buyer"].anchor, nodes["Buyer"].shape), (4, "docs/orders.md#L4", "actor"))  # type: ignore[attr-defined]
            self.assertEqual((nodes["OrdersDB"].line_start, nodes["OrdersDB"].shape), (5, "database"))  # type: ignore[attr-defined]
            self.assertEqual((nodes["Events"].line_start, nodes["Events"].anchor, nodes["Events"].shape), (10, "docs/orders.md#L10", "queue"))  # type: ignore[attr-defined]
            self.assertEqual([(e.line_start, e.members) for e in edges], [(6, ("Buyer", "OrdersDB", "query")), (11, ("OrderWorker", "Events", "emit"))])

            (root / "docs").mkdir()
            (root / "docs" / "orders.md").write_text(md, encoding="utf-8")
            inventory = [{"path": "docs/orders.md", "rel_path": "docs/orders.md", "tier_role": "tier1_authority", "disposition": "included"}]
            Stage1HarvestService(root).execute_harvest(["orders"], source_inventory=inventory, self_audit=False)
            units_data = json.loads((root / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
            structs = [s for u in units_data for s in u["structure"] if s["kind"] in ("diagram_node", "diagram_edge")]
            self.assertTrue(structs)
            for s in structs:
                self.assertEqual(s["diagram_kind"], "plantuml")
                self.assertEqual(s["anchor"], f"{s['file']}#L{s['line_start']}")
                self.assertTrue(anchor_rehashes(root, make_anchor(s["file"], s["line_start"], s["line_end"], s["sha256"])))

    def test_plantuml_unknown_empty_fallbacks_parse_errors_and_zero_keywords(self) -> None:
        mindmap = "@startmindmap\n* Root\n** Branch\n@endmindmap\n"
        (mm_item,) = _parse("mm.puml", mindmap)
        _assert_anchors_match(self, "mm.puml", mindmap, [mm_item])
        self.assertEqual((mm_item.kind, mm_item.diagram_kind, mm_item.tokens), ("diagram", "mindmap", ()))  # type: ignore[attr-defined]
        self.assertTrue(mm_item.undecided_reason)

        (empty_uml,) = _parse("empty_uml.puml", "@startuml\n@enduml\n")
        self.assertEqual((empty_uml.kind, empty_uml.diagram_kind, empty_uml.tokens), ("diagram", "plantuml", ()))  # type: ignore[attr-defined]
        self.assertTrue(empty_uml.undecided_reason)

        bad_cases = [
            ("unclosed_start.puml", "@startuml\nactor A\n", 1),
            ("stray_end.puml", "@enduml\n", 1),
            ("stray_brace.puml", "@startuml\n}\n@enduml\n", 2),
            ("unclosed_comment.puml", "/' block comment\nactor A\n", 1),
            ("unclosed_quote.puml", 'actor "Customer\n', 1),
            ("bad_include.puml", "@startuml\n!include\n@enduml\n", 2),
            ("bad_stmt.puml", "@startuml\nbroken >>> ??? !!!\n@enduml\n", 2),
        ]
        for fname, bad_src, exp_line in bad_cases:
            (err,) = _parse(fname, bad_src)
            self.assertEqual((err.kind, err.line_start, err.tokens), ("parse_error", exp_line, ()), fname)
            self.assertEqual(err.anchor, f"{fname}#L{exp_line}", fname)  # type: ignore[attr-defined]
            self.assertIn(str(exp_line), err.undecided_reason, fname)

        pkg_items = _parse("unclosed_pkg.puml", '@startuml\npackage "Core" {\n  actor A\n@enduml\n')
        self.assertEqual([(i.kind, i.line_start, i.line_end) for i in pkg_items], [("diagram_node", 3, 3), ("parse_error", 2, 4)])
        self.assertEqual(pkg_items[1].anchor, "unclosed_pkg.puml#L2")  # type: ignore[attr-defined]
        self.assertIn("2", pkg_items[1].undecided_reason)

        bad_md = "# Doc\n\n```plantuml\nbroken >>> ??? !!!\n```\n"
        md_errs = [i for i in _parse("docs/bad.md", bad_md) if i.kind == "parse_error"]
        self.assertEqual(len(md_errs), 1)
        self.assertEqual((md_errs[0].line_start, md_errs[0].anchor), (4, "docs/bad.md#L4"))  # type: ignore[attr-defined]
        self.assertIn("4", md_errs[0].undecided_reason)

        kw_text = (
            "@startuml\n"
            'database "PostgreSQL Table" as pg\n'
            'queue "Kafka Event Bus" as bus\n'
            'component "REST endpoint JWT auth" as api\n'
            "api --> pg : SQL query\n"
            "api ..> bus : publish event\n"
            "@enduml\n"
        )
        kw_items = _parse("keywords.puml", kw_text)
        self.assertTrue(kw_items)
        for item in kw_items:
            self.assertEqual(item.tokens, (), item)
            self.assertEqual(item.undecided_reason, "", item)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "keywords.puml").write_text(kw_text, encoding="utf-8")
            units = SuPartitioner(root).partition_document("keywords.puml", kw_text, "tier1_authority")
        self.assertTrue(units)
        self.assertTrue(all(u.evidence_tokens == [] for u in units))

    def test_identifier_prefixes_and_apostrophes_in_edges(self) -> None:
        # Exact F1 probes: arrow endpoints starting with directive words must emit nodes and edges.
        single_cases = [
            ("@startuml\nstart_service -> db : init\n@enduml\n", ("start_service", "db", "init")),
            ("@startuml\nreturn_api -> client : ack\n@enduml\n", ("return_api", "client", "ack")),
            ("@startuml\nstop_worker -> queue : drain\n@enduml\n", ("stop_worker", "queue", "drain")),
        ]
        for idx, (src, exp_edge) in enumerate(single_cases):
            items = _parse(f"prefix_{idx}.puml", src)
            _assert_anchors_match(self, f"prefix_{idx}.puml", src, items)
            self.assertEqual([i.name for i in items if i.kind == "diagram_node"], [exp_edge[0], exp_edge[1]])
            self.assertEqual([i.members for i in items if i.kind == "diagram_edge"], [exp_edge])  # type: ignore[attr-defined]

        combined = (
            "@startuml\n"
            "' leading comment should_skip -> never_emit : nope\n"
            "  ' indented comment also_skip -> never_emit : nope\n"
            "autonumber\n"
            "autonumber 10 10\n"
            "left to right direction\n"
            "top to bottom direction\n"
            "allowmixing\n"
            "allow_mixing\n"
            "newpage\n"
            "newpage Section Two\n"
            "title Order's Flow\n"
            "start_service -> db : init\n"
            "return_api -> client : ack\n"
            "stop_worker -> queue : drain\n"
            "kill_job -> dead_letter : dead\n"
            "detach_proc -> bus : emit\n"
            "autonumber_svc -> seq : next\n"
            "newpage_handler -> ui : render\n"
            "allowmixing_cfg -> app : flag\n"
            "allow_mixing_cfg -> app : flag\n"
            "return -> caller : ok\n"
            "Customer -> OrderService : user's order\n"
            "Customer -> OrderService : admin's order /' inline comment '/\n"
            "return response\n"
            "return\n"
            "detach\n"
            "kill\n"
            "stop\n"
            "start\n"
            "@enduml\n"
        )
        items = _parse("f1_f2_regression.puml", combined)
        _assert_anchors_match(self, "f1_f2_regression.puml", combined, items)
        nodes = {i.name for i in items if i.kind == "diagram_node"}
        self.assertNotIn("should_skip", nodes)
        self.assertNotIn("also_skip", nodes)
        self.assertNotIn("response", nodes)
        self.assertEqual(
            [i.members for i in items if i.kind == "diagram_edge"],  # type: ignore[attr-defined]
            [
                ("start_service", "db", "init"),
                ("return_api", "client", "ack"),
                ("stop_worker", "queue", "drain"),
                ("kill_job", "dead_letter", "dead"),
                ("detach_proc", "bus", "emit"),
                ("autonumber_svc", "seq", "next"),
                ("newpage_handler", "ui", "render"),
                ("allowmixing_cfg", "app", "flag"),
                ("allow_mixing_cfg", "app", "flag"),
                ("return", "caller", "ok"),
                ("Customer", "OrderService", "user's order"),
                ("Customer", "OrderService", "admin's order"),
            ],
        )


def _undecided(items: list[ParsedItem]) -> list[tuple[int, int]]:
    return [(i.line_start, i.line_end) for i in items if i.undecided_reason]


def _shape_view(items: list[ParsedItem]) -> list[tuple[str, str, tuple[str, ...], str]]:
    return sorted((i.kind, i.name, i.members, getattr(i, "shape", "")) for i in items if i.kind != "diagram_include")


class StatementRecoveryTests(unittest.TestCase):
    """P06-54 (SPEC_25 S25.17): one bad statement costs one line; structural errors stay in their block."""

    def test_flowchart_unknown_line_costs_only_that_line(self) -> None:
        text = (
            "flowchart LR\n"
            "  A[Order] --> B[Payment]\n"
            "  A -x-> B\n"
            "  B --> C[Ledger]\n"
            "  D --> E -x F\n"
        )
        items = _parse("unknown.mmd", text)
        _assert_anchors_match(self, "unknown.mmd", text, items)
        self.assertEqual({i.name for i in items if i.kind == "diagram_node"}, {"A", "B", "C"})
        self.assertEqual([(e.members, e.line_start) for e in items if e.kind == "diagram_edge"], [(("A", "B"), 2), (("B", "C"), 4)])
        errors = [i for i in items if i.undecided_reason]
        self.assertEqual([(e.kind, e.line_start, e.line_end) for e in errors], [("parse_error", 3, 3), ("parse_error", 5, 5)])
        self.assertIn("`A -x-> B`", errors[0].undecided_reason)
        self.assertIn("`D --> E -x F`", errors[1].undecided_reason)

    def test_every_mermaid_dialect_keeps_the_lines_around_a_bad_statement(self) -> None:
        cases = [
            ("seq.mmd", "sequenceDiagram\n  participant A\n  A ->> B: hi\n  ??? nonsense\n  B -->> A: ok\n", 4, 2),
            ("cls.mmd", "classDiagram\n  class Order\n  Order : +id\n  ??? nonsense\n  Customer --> Order\n", 4, 1),
            ("er.mmd", "erDiagram\n  ORDER ||--o{ LINE : has\n  ??? nonsense\n  LINE }o--|| SKU : of\n", 3, 2),
            ("st.mmd", "stateDiagram-v2\n  a --> b\n  broken arrow >>> ??? !!!\n  b --> c\n", 3, 2),
            ("c4.mmd", 'C4Context\n  System(ok, "OK")\n  Rel(only_one_arg)\n  System(two, "Two")\n  Rel(ok, two, "Calls")\n', 3, 1),
        ]
        for fname, text, bad_line, n_edges in cases:
            items = _parse(fname, text)
            _assert_anchors_match(self, fname, text, items)
            self.assertEqual(_undecided(items), [(bad_line, bad_line)], fname)
            bad = text.splitlines()[bad_line - 1].strip()
            self.assertIn(f"`{bad}`", next(i.undecided_reason for i in items if i.undecided_reason), fname)
            self.assertEqual(len([i for i in items if i.kind == "diagram_edge"]), n_edges, fname)
            self.assertTrue(any(not i.undecided_reason and i.line_start > bad_line for i in items), fname)

    def test_stray_closer_is_undecided_at_its_line(self) -> None:
        cases = [
            ("flow.mmd", "flowchart TD\n  A --> B\n  end\n  B --> C\n", 3),
            ("seq.mmd", "sequenceDiagram\n  A ->> B: hi\n  end\n  B ->> C: go\n", 3),
            ("c4.mmd", 'C4Context\n  System(a, "A")\n  }\n  System(b, "B")\n  Rel(a, b, "x")\n', 3),
            ("cls.mmd", "classDiagram\n  A --> B\n  }\n  B --> C\n", 3),
            ("st.mmd", "stateDiagram-v2\n  a --> b\n  }\n  b --> c\n", 3),
            ("blk.puml", "@startuml\nA -> B : hi\n}\nB -> C : go\n@enduml\n", 3),
        ]
        for fname, text, bad_line in cases:
            items = _parse(fname, text)
            _assert_anchors_match(self, fname, text, items)
            self.assertEqual(_undecided(items), [(bad_line, bad_line)], fname)
            self.assertTrue(any(i.kind == "diagram_edge" and i.line_start > bad_line for i in items), fname)

    def test_unclosed_group_is_a_parse_error_from_its_opening_line_to_the_end(self) -> None:
        cases = [
            ("flow.mmd", "flowchart TD\n  A --> B\n  subgraph Core\n    B --> C\n", (3, 4), {"A", "B", "C"}),
            ("seq.mmd", "sequenceDiagram\n  A ->> B: hi\n  loop every minute\n    B ->> C: poll\n", (3, 4), {"A", "B", "C"}),
            ("c4.mmd", 'C4Context\n  System(a, "A")\n  System_Boundary(core, "Core") {\n    System(b, "B")\n', (3, 4), {"a", "b"}),
            ("cls.mmd", "classDiagram\n  A --> B\n  namespace Shop {\n    class C\n", (3, 4), {"A", "B", "C"}),
            ("st.mmd", "stateDiagram-v2\n  a --> b\n  state Busy {\n    b --> c\n", (3, 4), {"a", "b", "c"}),
            ("pkg.puml", '@startuml\nactor A\npackage "Core" {\n  actor B\n@enduml\n', (3, 5), {"A", "B"}),
        ]
        for fname, text, span, nodes in cases:
            items = _parse(fname, text)
            _assert_anchors_match(self, fname, text, items)
            errors = [i for i in items if i.undecided_reason]
            self.assertEqual([(e.kind, e.line_start, e.line_end) for e in errors], [("parse_error", *span)], fname)
            self.assertEqual({i.name for i in items if i.kind == "diagram_node"}, nodes, fname)
            self.assertNotIn("diagram_group", {i.kind for i in items}, fname)

    def test_broken_plantuml_block_keeps_the_other_blocks_items(self) -> None:
        text = (
            "@startuml\n"
            "actor Buyer\n"
            "Buyer -> Shop : order\n"
            "@enduml\n"
            "@startuml\n"
            'package "Billing" {\n'
            "  component Invoicer\n"
            "@enduml\n"
            "@startuml\n"
            "Shop -> Bank : pay\n"
            "broken >>> ??? !!!\n"
            "Bank -> Shop : ok\n"
            "@enduml\n"
        )
        items = _parse("two.puml", text)
        _assert_anchors_match(self, "two.puml", text, items)
        self.assertEqual({i.name for i in items if i.kind == "diagram_node"}, {"Buyer", "Shop", "Invoicer", "Bank"})
        self.assertEqual(
            [(e.members, e.line_start) for e in items if e.kind == "diagram_edge"],
            [(("Buyer", "Shop", "order"), 3), (("Shop", "Bank", "pay"), 10), (("Bank", "Shop", "ok"), 12)],
        )
        errors = [i for i in items if i.undecided_reason]
        self.assertEqual([(e.kind, e.line_start, e.line_end) for e in errors], [("parse_error", 6, 8), ("parse_error", 11, 11)])
        self.assertIn("`broken >>> ??? !!!`", errors[1].undecided_reason)

    def test_c4_plantuml_yields_the_same_items_as_mermaid_c4(self) -> None:
        body = (
            'Person(user, "Buyer", "Places orders")\n'
            'System_Boundary(s, "Shop") {\n'
            '  Container(web, "Web App", "TypeScript")\n'
            '  ContainerDb(db, "Orders DB", "Postgres")\n'
            "}\n"
            'Rel(user, web, "Uses", "HTTPS")\n'
            'Rel_R(web, db, "Reads")\n'
        )
        mermaid = _parse("c4.mmd", "C4Container\n" + body)
        for include in ("!include <C4/C4_Container>", "!include stdlib/C4-PlantUML/C4_Container.puml"):
            puml_text = "@startuml\n" + include + "\n" + body + "Lay_R(web, db)\nSHOW_LEGEND()\nLAYOUT_WITH_LEGEND()\nHIDE_STEREOTYPE()\n@enduml\n"
            puml = _parse("c4.puml", puml_text)
            _assert_anchors_match(self, "c4.puml", puml_text, puml)
            self.assertEqual(_shape_view(puml), _shape_view(mermaid), include)
            self.assertEqual(_undecided(puml), [], include)
            self.assertEqual([i.kind for i in puml if i.kind == "diagram_include"], ["diagram_include"], include)
            self.assertFalse([i for i in puml if i.line_start >= 10 and i.kind != "diagram_include"], include)

    def test_c4_plantuml_other_macro_is_undecided_and_needs_the_c4_include(self) -> None:
        tagged = '@startuml\n!include <C4/C4_Context>\nAddElementTag("legacy")\nPerson(user, "Buyer")\n@enduml\n'
        items = _parse("tag.puml", tagged)
        self.assertEqual(_undecided(items), [(3, 3)])
        self.assertIn('`AddElementTag("legacy")`', next(i.undecided_reason for i in items if i.undecided_reason))
        self.assertEqual([(i.name, getattr(i, "shape", "")) for i in items if i.kind == "diagram_node"], [("user", "Person")])

        plain = '@startuml\nPerson(user, "Buyer")\nactor Clerk\n@enduml\n'
        plain_items = _parse("plain.puml", plain)
        self.assertEqual(_undecided(plain_items), [(2, 2)])
        self.assertEqual([i.name for i in plain_items if i.kind == "diagram_node"], ["Clerk"])

    def test_plantuml_activity_block_is_one_undecided_item(self) -> None:
        for fname, text, span in (
            ("act.puml", "@startuml\nstart\n:a;\nif (paid?) then (yes)\n  :ship;\nendif\nstop\n@enduml\n", (1, 8)),
            ("act2.puml", "@startuml\n:receive order;\n:ship;\n@enduml\n", (1, 4)),
        ):
            items = _parse(fname, text)
            _assert_anchors_match(self, fname, text, items)
            self.assertEqual(len(items), 1, fname)
            (item,) = items
            self.assertEqual((item.kind, item.line_start, item.line_end, item.tokens), ("diagram", *span, ()), fname)
            self.assertEqual(item.undecided_reason, "PlantUML activity diagram; not read in 1.0.0", fname)


if __name__ == "__main__":
    unittest.main()
