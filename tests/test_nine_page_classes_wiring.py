"""Stage 1 bound surface emitters and document-tree 9-class slot wiring (P08-22, SPEC_21 S21.1-S21.2)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from architect_framework.application.ports import CodeFile, CodeIndexResult, CodeNode
from architect_framework.application.stages.stage1_bindings import framework_items
from architect_framework.application.stages.stage1_code_index import astgrep_layer
from architect_framework.application.stages.stage1_models_surfaces import (
    AIRFLOW_DAG,
    ARGPARSE_COMMAND,
    CLIENT_STATE,
    DERIVED_DATASET,
    SOURCE_FEED,
    TOOL_SURFACE,
    ZUSTAND_STORE,
)
from architect_framework.application.stages.stage1_parsers_sql import SqlDdlParser
from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
from architect_framework.domain.models.agent_roles import ROLE_TOKENS
from architect_framework.infrastructure.skills.catalog_deriver import derive
from architect_framework.infrastructure.skills.skill_roots import SkillRoot
from tests.test_page_class_catalog import NINE_APPROVED_CLASSES

REPO_ROOT = Path(__file__).resolve().parents[1]


def _fake_index(rel_path: str, language: str, imports: tuple[str, ...]) -> CodeIndexResult:
    nodes = tuple(
        CodeNode(id=f"imp:{i}", kind="import", name=imp, qualified_name=imp, file_path=rel_path, language=language, start_line=1, end_line=1)
        for i, imp in enumerate(imports)
    )
    return CodeIndexResult(
        available=True,
        binary="fake",
        version="1.6.5",
        files=(CodeFile(rel_path, language, len(nodes) + 1, ""),),
        nodes=nodes,
        edges=(),
    )


class NinePageClassesStage1Tests(unittest.TestCase):
    def test_zustand_argparse_airflow_bound_models_positive_and_unbound(self) -> None:
        ts_text = 'import { create } from "zustand";\nexport const useOrders = create<State>((set) => ({}));\n'
        z_items = framework_items(_fake_index("src/store.ts", "typescript", ("zustand",)), "src/store.ts", ts_text, [ZUSTAND_STORE])
        self.assertEqual([(m.item.name, m.item.tokens, m.item.undecided_reason) for m in z_items], [("useOrders", (CLIENT_STATE,), "")])
        self.assertEqual(framework_items(_fake_index("src/store.ts", "typescript", ()), "src/store.ts", ts_text, [ZUSTAND_STORE]), [])

        cli_text = 'import argparse\np = argparse.ArgumentParser()\nsub = p.add_subparsers()\nsub.add_parser("summarize")\n'
        c_items = framework_items(_fake_index("cli.py", "python", ("argparse",)), "cli.py", cli_text, [ARGPARSE_COMMAND])
        self.assertEqual([(m.item.name, m.item.tokens, m.item.undecided_reason) for m in c_items], [("summarize", (TOOL_SURFACE,), "")])
        self.assertEqual(framework_items(_fake_index("cli.py", "python", ()), "cli.py", cli_text, [ARGPARSE_COMMAND]), [])

        dag_text = 'from airflow import DAG\nwith DAG("nightly_orders", schedule="0 2 * * *") as dag:\n    pass\n'
        d_items = framework_items(_fake_index("dag.py", "python", ("airflow",)), "dag.py", dag_text, [AIRFLOW_DAG])
        self.assertEqual([(m.item.name, m.item.tokens, m.item.undecided_reason) for m in d_items], [("nightly_orders", (SOURCE_FEED, DERIVED_DATASET), "")])
        self.assertEqual(framework_items(_fake_index("dag.py", "python", ()), "dag.py", dag_text, [AIRFLOW_DAG]), [])

    def test_non_literal_cli_and_dag_arguments_stay_undecided(self) -> None:
        cli_dyn = "import argparse\nsub.add_parser(cmd_name)\n"
        c_items = framework_items(_fake_index("cli.py", "python", ("argparse",)), "cli.py", cli_dyn, [ARGPARSE_COMMAND])
        self.assertEqual(len(c_items), 1)
        self.assertTrue(c_items[0].item.undecided_reason)

        dag_dyn = "from airflow import DAG\nwith DAG(dag_name) as dag:\n    pass\n"
        d_items = framework_items(_fake_index("dag.py", "python", ("airflow",)), "dag.py", dag_dyn, [AIRFLOW_DAG])
        self.assertEqual(len(d_items), 1)
        self.assertTrue(d_items[0].item.undecided_reason)

    def test_python_dunder_all_literal_list_emits_exported_symbol(self) -> None:
        good = '"""Public API."""\n__all__ = ["MetricEngine", "SeriesReport"]\n'
        items = astgrep_layer("pkg/__init__.py", good, [])
        exports = [it for it in items if it.kind == "exports"]
        self.assertEqual(len(exports), 1)
        self.assertEqual(exports[0].tokens, ("exported_symbol",))
        self.assertEqual(exports[0].members, ("MetricEngine", "SeriesReport"))
        self.assertEqual(exports[0].undecided_reason, "")

        dynamic = "__all__ = BASE + ['Extra']\n"
        self.assertEqual([it for it in astgrep_layer("pkg/__init__.py", dynamic, []) if it.kind == "exports"], [])

    def test_sql_create_view_emits_derived_dataset(self) -> None:
        sql = "CREATE TABLE fact_orders (id BIGINT PRIMARY KEY);\nCREATE VIEW daily_revenue AS SELECT 1;\n"
        items = SqlDdlParser().parse("sql/warehouse.sql", sql)
        by_kind = {it.kind: it.tokens for it in items}
        self.assertEqual(by_kind["table"], ("persistence_requirement", "sql_schema"))
        self.assertEqual(by_kind["view"], ("persistence_requirement", DERIVED_DATASET, "sql_schema"))


class NinePageClassesDocumentTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        derived = derive([SkillRoot(path=str(REPO_ROOT / "exported_skills"), origin="bundled", reason=None)], REPO_ROOT)
        cls.skeleton = {**json.loads(derived["files"]["skeleton.json"]), "catalog": json.loads(derived["files"]["catalog.json"])}
        cls.roles = {str(k): str(v) for k, v in ROLE_TOKENS.items()}

    def _plan_classes(self, tokens: list[str], *, context: str = "default") -> tuple[list[str], set[str]]:
        plan = solve_plan(
            PlanInputs(
                frames=[],
                skeleton=self.skeleton,
                role_tokens=self.roles,
                selected_skills=[],
                contexts=[context],
                ledger_modules={context: {"context_slug": context, "evidence_tokens": tokens}},
                level="standard",
                workspace_root=REPO_ROOT,
            )
        )
        return sorted(n["path"] for n in plan.nodes), {str(n.get("page_class") or "") for n in plan.nodes}

    def test_every_approved_class_plans_with_evidence_and_orders_gj1_unchanged(self) -> None:
        kind_tokens = {
            "frontend_app": ["backend_call", "client_state", "domain_entity"],
            "cli_library": ["domain_entity", "exported_symbol", "tool_surface"],
            "data_pipeline": ["derived_dataset", "persistence_requirement", "source_feed"],
            "infra_only": ["deployable_unit", "managed_resource"],
            "monorepo_services": ["deployable_unit", "domain_entity", "exported_symbol", "inbound_port", "outbound_call"],
            "event_driven": ["consumed_event", "domain_entity", "outbound_call", "published_event"],
            "documents_only_brief": [],
        }
        planned: set[str] = set()
        planned_paths: set[str] = set()
        for tokens in kind_tokens.values():
            paths, classes = self._plan_classes(tokens)
            planned |= classes
            planned_paths.update(paths)
        # SHARED-EXTERNAL-CONTRACTS uses api_contract per upstream external-provider-contract/references/output-contract.md.
        self.assertEqual(sorted((NINE_APPROVED_CLASSES - {"integration_contract"}) - planned), [])
        self.assertTrue(any(p.endswith("external-provider-contracts.md") for p in planned_paths))

        orders_paths, orders_classes = self._plan_classes(["inbound_port", "persistence_requirement"], context="orders")
        self.assertIn("glossary", orders_classes)
        self.assertEqual(orders_classes & (NINE_APPROVED_CLASSES - {"glossary"}), set())

        gj1 = json.loads((REPO_ROOT / "tests" / "e2e" / "golden" / "gj1.json").read_text(encoding="utf-8"))
        gj1_pages = next(
            step["response"]["action"]["details"]["input"]["pages"]
            for step in gj1
            if step.get("response", {}).get("action", {}).get("job_id") == "review:critic"
            and isinstance(step.get("response", {}).get("action", {}).get("details", {}).get("input"), dict)
        )
        self.assertEqual(orders_paths, sorted(p for p in gj1_pages if "/aggregate-architect/" not in p))


if __name__ == "__main__":
    unittest.main()
