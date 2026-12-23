"""Stage 1 context assignment by content and demand applicability by project facts (task K1)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage1_context import assign_units, normalise
from architect_framework.application.stages.stage1_coverage import calculate_coverage
from architect_framework.application.stages.stage1_demand_policy import applicable_predicates
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage1_units import SourceUnit


def _unit(uid: str, path: str, content: str = "x", heading: str = "h", structure: list | None = None) -> SourceUnit:
    return SourceUnit(
        unit_id=uid, source_path=path, unit_type="code", heading=heading, line_start=1, line_end=1,
        content=content, digest="d", tier_role="code", evidence_tokens=[], disposition="harvested",
        structure=structure or [],
    )  # fmt: skip


def _item(kind: str, name: str, tokens: list[str] | None = None) -> dict:
    return {"kind": kind, "file": "f", "name": name, "tokens": tokens or [], "members": [], "undecided_reason": ""}


class ContextAssignmentTests(unittest.TestCase):
    def test_normalise_splits_camel_and_snake_and_stems_plurals(self) -> None:
        self.assertEqual(normalise("OrderItems"), normalise("order_item"))

    def test_entity_name_in_structure_assigns_with_anchor(self) -> None:
        unit = _unit("SU-1", "src/api/client.ts", structure=[_item("entity", "Order")])
        units, reasons = assign_units("orders", [unit])
        self.assertEqual(units, [unit])
        self.assertIn({"anchor": "structure:entity", "value": "Order"}, reasons["SU-1"])

    def test_table_name_snake_case_matches(self) -> None:
        unit = _unit("SU-1", "warehouse.sql", structure=[_item("table", "fact_orders")])
        self.assertTrue(assign_units("order", [unit])[0])

    def test_whole_word_in_prose_assigns_and_substring_does_not(self) -> None:
        prose = _unit("SU-1", "docs/brief.md", content="Patients book appointments online.")
        other = _unit("SU-2", "docs/other.md", content="The disappointments were many.")
        units, reasons = assign_units("appointments", [prose, other])
        self.assertEqual([u.unit_id for u in units], ["SU-1"])
        self.assertEqual(reasons["SU-1"][0]["anchor"], "text")

    def test_a_unit_may_join_several_contexts(self) -> None:
        unit = _unit("SU-1", "src/billing/orders.py")
        self.assertTrue(assign_units("billing", [unit])[0])
        self.assertTrue(assign_units("orders", [unit])[0])

    def test_a_name_found_nowhere_assigns_nothing(self) -> None:
        unit = _unit("SU-1", "src/a.py", content="def f(): pass", heading="intro", structure=[_item("entity", "User")])
        self.assertEqual(assign_units("shipments", [unit]), ([], {}))


class DemandApplicabilityTests(unittest.TestCase):
    def test_terraform_like_project_raises_no_demand(self) -> None:
        facts = [{"kind": "infra_resource", "value": "aws_s3_bucket", "path": "main.tf"}]
        applicable = applicable_predicates(
            [_unit("SU-1", "main.tf", structure=[_item("resource", "aws_s3_bucket")])], facts
        )
        self.assertFalse(any(applicable.values()))

    def test_dependencies_and_structure_make_predicates_apply(self) -> None:
        facts = [
            {"kind": "dependency", "value": "fastapi"},
            {"kind": "dependency", "value": "SQLAlchemy"},
            {"kind": "language", "value": "csharp"},
        ]
        units = [_unit("SU-1", "a.py", structure=[_item("state_set", "Status"), _item("entity", "Order")])]
        applicable = applicable_predicates(units, facts)
        for predicate in (
            "inbound_api_surface",
            "persistence_schema",
            "lifecycle_state_machine",
            "domain_entity_model",
        ):
            self.assertTrue(applicable[predicate], predicate)
        self.assertIsNone(applicable["outbound_integrations"])

    def test_a_declared_dependency_nothing_imports_does_not_apply(self) -> None:
        deps = [{"kind": "dependency", "value": "httpx"}, {"kind": "language", "value": "python"}]
        self.assertIsNone(applicable_predicates([], deps)["outbound_integrations"])
        self.assertTrue(
            applicable_predicates([], deps + [{"kind": "import", "value": "httpx"}])["outbound_integrations"]
        )
        unread = [{"kind": "dependency", "value": "httpx"}, {"kind": "language", "value": "csharp"}]
        self.assertTrue(applicable_predicates([], unread)["outbound_integrations"])

    def test_jvm_and_renamed_python_dependencies_apply_with_their_imports(self) -> None:
        def applicable(*facts: tuple[str, str]) -> dict:
            return applicable_predicates([], [{"kind": k, "value": v} for k, v in facts])

        pom = applicable(("dependency", "spring-boot-starter-web"), ("language", "java"), ("import", "org.springframework"))
        self.assertEqual(pom["inbound_api_surface"], "dependency:spring-boot-starter-web")
        gradle = applicable(
            ("dependency", "org.springframework.boot.spring-boot-starter-web"),
            ("language", "kotlin"),
            ("import", "org.springframework"),
        )
        self.assertEqual(gradle["inbound_api_surface"], "dependency:spring-boot-starter-web")
        mysql = applicable(("dependency", "mysqlclient"), ("language", "python"), ("import", "mysqldb"))
        self.assertEqual(mysql["persistence_schema"], "dependency:mysqlclient")
        kafka = applicable(("dependency", "confluent-kafka"), ("language", "python"), ("import", "confluent_kafka"))
        self.assertEqual(kafka["outbound_integrations"], "dependency:confluent-kafka")
        express = applicable(("dependency", "express"), ("language", "typescript"), ("import", "express"))
        self.assertEqual(express["inbound_api_surface"], "dependency:express")
        pg = applicable(("dependency", "pg"), ("language", "typescript"), ("import", "pg"))
        self.assertEqual(pg["persistence_schema"], "dependency:pg")

    def test_go_applies_by_module_path_prefix_never_by_a_shared_fragment(self) -> None:
        gin = [
            {"kind": "dependency", "value": "github.com/gin-gonic/gin", "path": "go.mod"},
            {"kind": "language", "value": "go"},
        ]
        used = gin + [{"kind": "import", "value": "github.com/gin-gonic/gin/binding"}]
        self.assertEqual(applicable_predicates([], used)["inbound_api_surface"], "dependency:gin")
        local = gin + [{"kind": "import", "value": "example.com/app/internal/gin"}]
        self.assertIsNone(applicable_predicates([], local)["inbound_api_surface"])

    def test_rust_declarations_count_alone(self) -> None:
        facts = [{"kind": "dependency", "value": "actix-web", "path": "Cargo.toml"}, {"kind": "language", "value": "rust"}]
        self.assertEqual(applicable_predicates([], facts)["inbound_api_surface"], "dependency:actix-web")

    def test_unread_imports_switch_the_filter_off(self) -> None:
        facts = [{"kind": "dependency", "value": "httpx"}, {"kind": "language", "value": "python"}]
        self.assertIsNone(applicable_predicates([], facts)["outbound_integrations"])
        unread = facts + [{"kind": "file_role", "value": "imports_unread", "path": "legacy.py"}]
        self.assertEqual(applicable_predicates([], unread)["outbound_integrations"], "dependency:httpx")

    def test_web_sdk_laravel_and_psycopg2_binary_make_their_demands_apply(self) -> None:
        from architect_framework.application.stages.stage0_facts import FactExtractor

        def manifest(rel: str, text: str) -> list[dict]:
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / rel).write_text(text, encoding="utf-8")
                return [f.to_dict() for f in FactExtractor(tmp).extract([rel])]

        csproj = manifest("api.csproj", '<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup /></Project>')
        csproj.append({"kind": "language", "value": "csharp"})
        self.assertEqual(applicable_predicates([], csproj)["inbound_api_surface"], "dependency:microsoft.net.sdk.web")
        composer = manifest("composer.json", '{"require": {"php": "^8.2", "laravel/framework": "^11"}}')
        composer.append({"kind": "language", "value": "php"})
        self.assertEqual(applicable_predicates([], composer)["inbound_api_surface"], "dependency:laravel/framework")
        python = manifest("requirements.txt", "psycopg2-binary==2.9.9\n") + [{"kind": "language", "value": "python"}]
        self.assertIsNone(applicable_predicates([], python)["persistence_schema"])
        python.append({"kind": "import", "value": "psycopg2"})
        self.assertEqual(applicable_predicates([], python)["persistence_schema"], "dependency:psycopg2-binary")
        mysql = manifest("requirements.txt", "mysql-connector-python\n")
        mysql += [{"kind": "language", "value": "python"}, {"kind": "import", "value": "mysql"}]
        self.assertEqual(applicable_predicates([], mysql)["persistence_schema"], "dependency:mysql-connector-python")

    def test_every_renamed_import_is_a_vocabulary_dependency(self) -> None:
        from architect_framework.application.stages import stage1_demand_policy as policy

        vocabulary = policy.WEB_DEPENDENCIES | policy.DB_DEPENDENCIES | policy.HTTP_CLIENT_DEPENDENCIES
        self.assertLessEqual(set(policy._IMPORT_NAME), vocabulary)
        self.assertFalse(hasattr(policy, "IMPORT_LANGUAGES"))

    def test_service_lists_not_applicable_demands_with_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = Stage1HarvestService(tmp)
            (Path(tmp) / ".aaf" / "source-facts.json").write_text(
                json.dumps({"facts": [{"kind": "dependency", "value": "requests", "path": "r.txt"}]}), encoding="utf-8"
            )
            demands = service.plan_harvest_demands(["orders"], [_unit("SU-1", "a.py")])
            self.assertEqual([d.field_path for d in demands], ["modules.orders.outbound_integrations"])
            self.assertEqual(len(service.not_applicable_demands), 4)
            coverage = service.calculate_coverage(
                {"files": []}, [_unit("SU-1", "a.py")], demands, {"normative_clauses": []}
            )
            self.assertEqual(len(coverage["not_applicable_demands"]), 4)
            self.assertTrue(all(r["reason"] for r in coverage["not_applicable_demands"]))

    def test_nothing_applies_and_nothing_extracted_fails_c5(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            na = [{"context_slug": "core", "predicate": "persistence_schema", "reason": "r"}]
            c5 = calculate_coverage(
                Path(tmp), {"files": []}, [_unit("SU-1", "a.md")], [], {"normative_clauses": []}, not_applicable=na
            )
        c5 = c5["metrics"]["C5_demand_satisfaction"]
        self.assertEqual((c5["numerator"], c5["score"], c5["status"]), (0, 0.0, "SCORED"))

    def test_nothing_applies_but_clauses_extracted_is_not_applicable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            na = [{"context_slug": "core", "predicate": "persistence_schema", "reason": "r"}]
            clause = {"clause_id": "FR-1", "summary": "s", "source_unit_ids": ["SU-1"]}
            cov = calculate_coverage(
                Path(tmp),
                {"files": []},
                [_unit("SU-1", "a.md")],
                [],
                {"normative_clauses": [clause]},
                not_applicable=na,
            )
        self.assertEqual(cov["metrics"]["C5_demand_satisfaction"]["status"], "NOT_APPLICABLE")


if __name__ == "__main__":
    unittest.main()
