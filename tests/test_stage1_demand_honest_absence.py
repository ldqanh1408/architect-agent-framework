"""Stage 1 honest absence: a demand is absent_established only when its basis itself was fully read (S25.36, CF-36)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage1_anchors import structural_clauses
from architect_framework.application.stages.stage1_coverage import calculate_coverage
from architect_framework.application.stages.stage1_demand_policy import applicable_predicates, classify_demand_state
from architect_framework.application.stages.stage1_ledger import _structural_facts
from architect_framework.application.stages.stage1_parsers_base import ParsedItem, make_item
from architect_framework.application.stages.stage1_units import HarvestDemand, SourceUnit, SuPartitioner

ESTABLISHED = "absent_established"
UNESTABLISHED = "absent_unestablished"


def _demand(predicate: str, ctx: str = "orders") -> HarvestDemand:
    return HarvestDemand(
        demand_id="DEM-0001", context_slug=ctx, field_path=f"modules.{ctx}.{predicate}", predicate=predicate,
    )  # fmt: skip


def _item(kind: str, name: str, tokens: list[str] | None = None, undecided: str = "") -> dict:
    return {
        "kind": kind, "file": "app.py", "name": name, "line_start": 1, "line_end": 1, "sha256": "0" * 64,
        "tokens": tokens or [], "members": [], "undecided_reason": undecided,
    }  # fmt: skip


def _unit(path: str, structure: list[dict] | None = None, heading: str = "h") -> SourceUnit:
    return SourceUnit(
        unit_id="SU-00001", source_path=path, unit_type="code", heading=heading, line_start=1, line_end=1,
        content="x", digest="d", tier_role="code", evidence_tokens=[], disposition="harvested",
        structure=structure or [],
    )  # fmt: skip


class _CandidateParser:
    """One decided entity and one undecided endpoint that carries the candidate token it would have if decided."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        lines = text.splitlines()
        return [
            make_item(file, lines, 1, 1, "entity", "Order", tokens=("domain_entity",)),
            make_item(file, lines, 2, 2, "endpoint", "add_api_route", tokens=("inbound_port",), undecided="unbound"),
        ]


class _CandidateRegistry:
    def for_path(self, path: str) -> _CandidateParser:
        return _CandidateParser()


class ClassifyByBasisTests(unittest.TestCase):
    def _state(self, predicate: str, basis: str | None, modules: dict | None = None) -> str:
        return classify_demand_state(_demand(predicate), modules or {"orders": {}}, False, basis=basis)

    def test_dependency_basis_is_unestablished(self) -> None:
        self.assertEqual(self._state("inbound_api_surface", "dependency:fastapi"), UNESTABLISHED)

    def test_heading_basis_is_unestablished(self) -> None:
        basis = applicable_predicates([_unit("docs/a.md", heading="Order lifecycle")], [])["lifecycle_state_machine"]
        self.assertEqual(basis, "heading:Order lifecycle")
        self.assertEqual(self._state("lifecycle_state_machine", basis), UNESTABLISHED)

    def test_schema_object_basis_is_unestablished(self) -> None:
        facts = [{"kind": "schema_object", "value": "sql:orders", "path": "db/orders.sql"}]
        basis = applicable_predicates([], facts)["persistence_schema"]
        self.assertEqual(basis, "schema_object:sql:orders")
        self.assertEqual(self._state("persistence_schema", basis), UNESTABLISHED)

    def test_entity_without_table_leaves_persistence_unestablished(self) -> None:
        units = [_unit("app.py", [_item("entity", "Order", ["persistence_requirement"])])]
        basis = applicable_predicates(units, [])["persistence_schema"]
        self.assertEqual(basis, "structure:persistence_requirement")
        modules = {"orders": {"tables": [], "evidence_tokens": ["persistence_requirement"]}}
        self.assertEqual(self._state("persistence_schema", basis, modules), UNESTABLISHED)

    def test_decided_kind_structure_basis_is_established(self) -> None:
        units = [_unit("db/schema.sql", [_item("table", "orders")])]
        basis = applicable_predicates(units, [])["persistence_schema"]
        self.assertEqual(basis, "structure:table")
        self.assertEqual(self._state("persistence_schema", basis, {"orders": {"tables": []}}), ESTABLISHED)
        self.assertEqual(self._state("inbound_api_surface", "structure:endpoint"), ESTABLISHED)

    def test_file_basis_read_in_full_is_established(self) -> None:
        basis = applicable_predicates([_unit("openapi.yaml")], [])["inbound_api_surface"]
        self.assertEqual(basis, "file:openapi.yaml")
        self.assertEqual(self._state("inbound_api_surface", basis), ESTABLISHED)

    def test_no_basis_keeps_todays_answer(self) -> None:
        self.assertEqual(classify_demand_state(_demand("inbound_api_surface"), {}, False), ESTABLISHED)
        self.assertEqual(classify_demand_state(_demand("inbound_api_surface"), {}, True), UNESTABLISHED)

    def test_unread_sources_stay_unestablished_whatever_the_basis(self) -> None:
        state = classify_demand_state(_demand("inbound_api_surface"), {}, True, basis="file:openapi.yaml")
        self.assertEqual(state, UNESTABLISHED)

    def test_a_satisfied_demand_stays_satisfied_whatever_the_basis(self) -> None:
        modules = {"orders": {"endpoints": ["GET /orders"]}}
        self.assertEqual(self._state("inbound_api_surface", "dependency:fastapi", modules), "satisfied")


class CandidateTokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.units = [_unit("app.py", [_item("endpoint", "add_api_route", ["inbound_port"], undecided="unbound")])]

    def test_candidate_token_makes_the_demand_apply_but_not_established(self) -> None:
        basis = applicable_predicates(self.units, [])["inbound_api_surface"]
        self.assertEqual(basis, "structure:inbound_port")
        state = classify_demand_state(_demand("inbound_api_surface"), {"orders": {}}, False, basis=basis)
        self.assertEqual(state, UNESTABLISHED)

    def test_candidate_token_never_reaches_ledger_evidence(self) -> None:
        tables, endpoints, _states, tokens = _structural_facts(self.units)
        self.assertNotIn("inbound_port", tokens)
        self.assertEqual((tables, endpoints), ([], []))

    def test_candidate_token_never_becomes_a_structural_clause(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unanchored: list[dict] = []
            clauses, counter = structural_clauses(Path(tmp), "orders", self.units, 1, unanchored)
        self.assertEqual((clauses, counter, unanchored), ([], 1, []))

    def test_candidate_token_never_reaches_unit_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            text = "class Order: ...\napp.add_api_route('/orders', list_orders)\n"
            units = SuPartitioner(tmp, registry=_CandidateRegistry()).partition_document("app.py", text, "code")
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0].evidence_tokens, ["domain_entity"])
        self.assertIn(["inbound_port"], [it["tokens"] for it in units[0].structure])


class CoverageRecomputesBasisTests(unittest.TestCase):
    def test_fastapi_project_without_parsed_routes_is_unestablished(self) -> None:
        facts = [
            {"kind": "dependency", "value": "fastapi", "path": "requirements.txt"},
            {"kind": "import", "value": "fastapi", "path": "app.py"},
            {"kind": "language", "value": "python", "path": "app.py"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            aaf = Path(tmp)
            (aaf / "source-facts.json").write_text(json.dumps({"facts": facts}), encoding="utf-8")
            coverage = calculate_coverage(
                aaf,
                {"files": [{"disposition": "included"}]},
                [_unit("app.py")],
                [_demand("inbound_api_surface")],
                {"modules": {"orders": {"endpoints": []}}, "normative_clauses": []},
            )
        self.assertEqual(coverage["demand_states"]["DEM-0001"], UNESTABLISHED)
        c5 = coverage["metrics"]["C5_demand_satisfaction"]
        self.assertEqual((c5["numerator"], c5["denominator"]), (0, 1))
        self.assertEqual(coverage["schema_version"], "aaf-coverage-ledger/v1")


if __name__ == "__main__":
    unittest.main()
