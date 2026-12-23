"""GJ-FORMS-01: End-to-end journey for DP-CLASS, DP-FORM, form fixity, edit-plan form change, and S18.5-1 plan summary (SPEC_21 S21.3, S21.6, P06-44)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from typing import Any, Mapping

import yaml

from architect_framework.application import ports as app_ports
from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.application.stages.stage2_decision import DP_CLASS_ID, DP_FORM_ID, QUESTION_CLASS_PREFIX
from architect_framework.application.stages.stage2_form_class import (
    cassette_question_key,
    collect_form_evidence_summary,
)
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService
from architect_framework.application.stages.stage3_page_validation import check_page_form_fence
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.jev_cassette import cassette_question_key as _cassette_key
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.test_stage0_paid_skill_archetypes import REPO_ROOT, add_domain_leaf, make_plugin_root

FSM = yaml.safe_load((REPO_ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))


def _all_dp_ids() -> list[str]:
    ids: set[str] = set()
    for folder in (REPO_ROOT / "contracts", REPO_ROOT / "contracts" / "dp"):
        if folder.is_dir():
            for path in folder.glob("*.yml"):
                ids.update(re.findall(r"\bDP-[A-Z0-9]+\b", path.read_text(encoding="utf-8")))
    return sorted(ids)


def _s18_5_1_violations(text: str) -> list[str]:
    found = [name for name in [".aaf", *FSM["states"], *_all_dp_ids()] if name in text]
    if "wave--" in text or re.search(r"\b[0-9a-f]{12,}\b", text) or re.search(r"[{\[]\s*\"", text):
        found.append("job id, hex string or raw JSON")
    return found


def _strings_in(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings_in(v)]
    if isinstance(value, list):
        return [s for item in value for s in _strings_in(item)]
    return []


def _sample_body_for_form(page_class: str, form_id: str, catalog: Mapping[str, Any]) -> str:
    cdef = catalog["page_classes"][page_class]
    section = cdef.get("contract_section", "## 3. Executable Boilerplate")
    fence = cdef["forms"][form_id]["fence"]
    bodies = {
        "rest_openapi": "openapi: 3.1.0\ninfo:\n  title: Orders API\n  version: 1.0.0\npaths: {}",
        "async_event": "asyncapi: 3.0.0\ninfo:\n  title: Order Events\n  version: 1.0.0",
        "relational_ddl": "CREATE TABLE orders (id BIGINT PRIMARY KEY);",
        "document_schema": '{\n  "$schema": "https://json-schema.org/draft/2020-12/schema",\n  "type": "object"\n}',
        "state_machine": "stateDiagram-v2\n  [*] --> Created\n  Created --> Paid",
        "state": "stateDiagram-v2\n  [*] --> Open\n  Open --> Closed",
        "grpc_proto": 'syntax = "proto3";\nservice Orders {}',
        "graphql_schema": "type Query { order(id: ID!): String }",
        "iac_modules": 'resource "aws_s3_bucket" "archive" {}',
    }
    body = bodies.get(form_id, f"# contract for {form_id}")
    return (
        f"---\npage_class: {page_class}\nform: {form_id}\n---\n"
        f"# Sample {page_class}\n\n"
        f"## 1. Overview\nOverview text.\n\n"
        f"{section}\n"
        f"```{fence}\n"
        f"{body}\n"
        f"```\n"
    )


class TestGjForms01(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = ContractRepository(REPO_ROOT)
        cls.catalog = dict(cls.repo.load("page-classes"))
        cls._shared_tmp = tempfile.TemporaryDirectory()
        cls.shared_project = materialize("rest_backend", Path(cls._shared_tmp.name))
        seed_rest_backend_contract(cls.shared_project, if_codegraph_absent=True)
        contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
        cls.shared_driver = HostDriver(
            cls.shared_project,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": contexts, "depth": "standard"},
        )
        current = cls.shared_driver.call("architect_run_start", goal="document this REST backend")
        for _ in range(25):
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            if cls.shared_driver.respond(current.get("action") or {}) is None:
                break
            current = cls.shared_driver.call("architect_run_step")
        cls.shared_approval_result = current

    @classmethod
    def tearDownClass(cls) -> None:
        cls._shared_tmp.cleanup()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_gj_forms_01_rule_cassette_and_default_with_form_checks(self) -> None:
        """AC1 (GJ-FORMS-01): forms by rule, by JEV cassette, and by default are each seen; DP-CLASS resolves user slot; form checks pass."""
        plugin = make_plugin_root(self.base / "plugin")
        add_domain_leaf(plugin, "bundled-base-leaf", ["base"], "Bundled base specialist")
        user_root = self.base / "user_root"
        leaf_id = "commerce-forms-leaf"
        leaf = add_domain_leaf(user_root, leaf_id, ["orders"], "Commerce domain specialist")
        contract = leaf / "skill-contract.yml"
        contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", leaf_id), encoding="utf-8")
        tpl_path = leaf / "workspace-template.yml"
        tpl = yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
        gate_checklist = [
            f"{g['gate']}: {g['check']}" if g.get("gate") else str(g["check"])
            for g in (tpl.get("checklist_gates") or [])
            if isinstance(g, dict) and str(g.get("check") or "").strip()
        ]
        tpl["slots"] = [
            {"path": "01-data/order-entity.md", "kind": "content", "page_class": "data_entity", "obligation": "mandatory", "when": "always"},
            {"path": "02-api/orders-api.md", "kind": "content", "page_class": "api_contract", "obligation": "mandatory", "when": "always"},
            {"path": "03-mech/order-worker.md", "kind": "content", "page_class": "mechanism", "obligation": "mandatory", "when": "always"},
            {"path": "04-fixed/grpc-edge.md", "kind": "content", "page_class": "api_contract", "form": "grpc_proto", "obligation": "mandatory", "when": "always"},
            {"path": "05-custom/order-events.md", "kind": "content", "obligation": "mandatory", "when": "always", "checklist": ["Define event payloads"]},
        ]
        tpl_path.write_text(yaml.safe_dump(tpl, sort_keys=False), encoding="utf-8")

        ws = self.base / "ws_forms"
        ws.mkdir()
        ledger_modules = {
            "orders": {
                "context_slug": "orders",
                # sql_schema uniquely triggers Rung 1 (rule) for data_entity -> relational_ddl;
                # asyncapi + graphql_schema triggers ambiguous Rung 1 -> Rung 2 JEV cassette for api_contract -> async_event;
                # no mechanism evidence -> Rung 4 default for mechanism -> typed_service (assumed)!
                "evidence_tokens": ["sql_schema", "asyncapi", "graphql_schema"],
                "anchors": [
                    {"kind": "sql_schema", "file": "db/orders.sql", "line": 12, "quote": "CREATE TABLE orders (id BIGINT PRIMARY KEY);"},
                    {"kind": "asyncapi", "file": "events/orders.yaml", "line": 4, "quote": "asyncapi: 3.0.0"},
                ],
            }
        }
        ledger = layout_for(ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"modules": ledger_modules, "ledger_sha256": "ledger-gj-forms"}), encoding="utf-8")

        # Build deterministic JEV cassette entries for DP-CLASS (user slot) and DP-FORM (ambiguous api_contract)
        leaf_prefix = f"architecture/02-domains/99-test-group/orders/{leaf_id}"
        api_node_path = f"{leaf_prefix}/02-api/orders-api.md"
        class_subject = {
            "leaf_id": leaf_id,
            "leaf_role": "Commerce domain specialist",
            "slot_paths": ["05-custom/order-events.md"],
            "slot_checklist": ["Define event payloads"],
        }
        class_options = sorted(self.catalog["page_classes"].keys())
        class_key = cassette_question_key(DP_CLASS_ID, class_subject, class_options)

        api_ev = collect_form_evidence_summary(
            {"path": api_node_path, "page_class": "api_contract", "title": "Orders Api", "context": "orders"},
            ledger_modules,
            slot={"checklist": gate_checklist},
        )
        api_options = sorted(self.catalog["page_classes"]["api_contract"]["forms"].keys())
        api_key = cassette_question_key(DP_FORM_ID, api_ev, api_options)

        # Mechanism node has no specific evidence, so cassette returns abstain -> falls through to Rung 4 default assumption!
        mech_node_path = f"{leaf_prefix}/03-mech/order-worker.md"
        mech_ev = collect_form_evidence_summary(
            {"path": mech_node_path, "page_class": "mechanism", "title": "Order Worker", "context": "orders"},
            ledger_modules,
            slot={"checklist": gate_checklist},
        )
        mech_options = sorted(self.catalog["page_classes"]["mechanism"]["forms"].keys())
        mech_key = cassette_question_key(DP_FORM_ID, mech_ev, mech_options)

        # User slot resolved to event_message has no broker_native evidence -> abstain -> Rung 4 default assumption
        evt_node_path = f"{leaf_prefix}/05-custom/order-events.md"
        evt_ev = collect_form_evidence_summary(
            {"path": evt_node_path, "page_class": "event_message", "title": "Order Events", "context": "orders"},
            ledger_modules,
            slot={"checklist": ["Define event payloads"]},
        )
        evt_options = sorted(self.catalog["page_classes"]["event_message"]["forms"].keys())
        evt_key = cassette_question_key(DP_FORM_ID, evt_ev, evt_options)

        # Global skeleton multi-form nodes that may exist in minimal/standard plans: allow clean abstain -> default
        class _SelectiveCassette:
            is_cassette = True

            def __init__(self, entries: dict[str, dict[str, Any]]) -> None:
                self._entries = entries
                self.hits: list[str] = []

            def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
                k = cassette_question_key(str(payload["dp_id"]), payload["subject"], payload["options"])
                if k in self._entries:
                    self.hits.append(k)
                    return dict(self._entries[k])
                # Only allow default fallback for unrelated skeleton nodes; assert our target keys WERE hit!
                return {"choice": "abstain", "confidence": 0.0, "rationale": "no cassette verdict"}

        cassette = _SelectiveCassette(
            {
                class_key: {"choice": "event_message", "confidence": 0.93, "rationale": "event payloads"},
                api_key: {"choice": "async_event", "confidence": 0.91, "rationale": "asyncapi spec"},
                mech_key: {"choice": "abstain", "confidence": 0.2, "rationale": "ambiguous mechanism"},
                evt_key: {"choice": "abstain", "confidence": 0.2, "rationale": "default cloud events"},
            }
        )
        gw = UnifiedJevGateway(transport_call=cassette, rail_a=True, api_key="cassette")
        catalog_adapter = FrameCatalog(ws, plugin)
        import os
        from unittest import mock

        eval_dir = self.base / "eval_gj_forms"
        for dp_id in (DP_CLASS_ID, DP_FORM_ID):
            dst = eval_dir / dp_id
            dst.mkdir(parents=True, exist_ok=True)
            src = REPO_ROOT / "tests" / "eval" / "dp" / dp_id / "cases.jsonl"
            dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            rows = [
                json.dumps({"key": _cassette_key(dp_id, c["subject"], c["options"], seed=s), "choice": c["expected"], "confidence": 0.95})
                for c in load_eval_cases(src, expected_dp_id=dp_id)
                for s in (0, 1)
            ]
            dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")

        with mock.patch.dict(os.environ, {"AAF_SKILL_ROOTS": str(user_root / "exported_skills")}):
            planner = Stage2TreePlannerService(
                ws,
                contracts_repo=self.repo,
                frame_catalog=catalog_adapter,
                jev_gateway=gw,
                reviewer_rail=False,
                asset_resolver=AssetResolver(ws, REPO_ROOT),
                eval_dir=eval_dir,
            )
            passport = {"skills": [{"skill_id": leaf_id}], "decision": {"choice": "pass", "verified": True, "rail": "deterministic"}}
            preview = planner.plan_tree("run-gj-forms-01", passport, ["orders"], profile="standard")

        by_path = {n.path: n for n in preview.nodes}
        # Assert DP-CLASS resolved the classless user slot via JEV cassette
        self.assertIn(class_key, cassette.hits)
        self.assertIn(evt_node_path, by_path)
        self.assertEqual(by_path[evt_node_path].page_class, "event_message")

        # Assert all four sources seen: slot-fixed, rule (Rung 1), JEV cassette (Rung 2), and default (Rung 4 + assumption)
        self.assertEqual((by_path[f"{leaf_prefix}/04-fixed/grpc-edge.md"].form, by_path[f"{leaf_prefix}/04-fixed/grpc-edge.md"].form_source), ("grpc_proto", "slot"))
        self.assertEqual((by_path[f"{leaf_prefix}/01-data/order-entity.md"].form, by_path[f"{leaf_prefix}/01-data/order-entity.md"].form_source), ("relational_ddl", "deterministic"))
        self.assertIn(api_key, cassette.hits)
        self.assertEqual((by_path[api_node_path].form, by_path[api_node_path].form_source), ("async_event", "rail_a"))
        self.assertEqual((by_path[mech_node_path].form, by_path[mech_node_path].form_source, by_path[mech_node_path].form_assumption), ("typed_service", "default", True))

        sources_seen = {n.form_source for n in preview.nodes if n.form}
        self.assertTrue({"deterministic", "rail_a", "default"}.issubset(sources_seen), f"Expected rule, JEV cassette, and default; got {sources_seen}")
        self.assertTrue(any(a.get("recorded_by") == "form_default" and a.get("subject") == mech_node_path for a in preview.assumptions))

        # Verify form checks pass for every fixed form node and fail with ERR-PAGE-STRUCTURE on wrong fence
        for node in (
            by_path[f"{leaf_prefix}/01-data/order-entity.md"],
            by_path[api_node_path],
            by_path[mech_node_path],
            by_path[f"{leaf_prefix}/04-fixed/grpc-edge.md"],
            by_path[evt_node_path],
        ):
            good_md = _sample_body_for_form(node.page_class, node.form, self.catalog)
            res = check_page_form_fence(node.path, good_md, node.page_class, form=node.form, catalog=self.catalog)
            self.assertTrue(res.valid)
        with self.assertRaises(SchemaError) as bad_fence:
            check_page_form_fence(api_node_path, "# Bad\n\n## 3. Executable Boilerplate\n```python\nprint(1)\n```\n", "api_contract", form="async_event", catalog=self.catalog)
        self.assertEqual(bad_fence.exception.code, "ERR-PAGE-STRUCTURE")
        self.assertIn("async_event", bad_fence.exception.message)

    def test_page_commit_refused_before_form_fixed(self) -> None:
        """AC2 E2E: through MCP tools, no multi-form page can be committed before its form is fixed."""
        project = self.shared_project
        driver = self.shared_driver
        self.assertEqual(self.shared_approval_result.get("state"), "STAGE2_AWAITING_TREE_APPROVAL")

        preview_path = project / ".aaf" / "tree-preview.json"
        original_text = preview_path.read_text(encoding="utf-8")
        preview = json.loads(original_text)
        multi_nodes = [
            n for n in preview["nodes"]
            if len((self.catalog["page_classes"].get(n["page_class"]) or {}).get("forms") or {}) > 1
        ]
        self.assertTrue(multi_nodes, "rest_backend must plan at least one multi-form page")
        self.assertTrue(all(n.get("form") for n in multi_nodes), "every multi-form node must have its form fixed before APPROVAL")

        # Simulate unfixed form on one planned page and verify MCP commit refuses it without writing
        target = multi_nodes[0]
        target_rel = target["path"]
        original_form = target["form"]
        target["form"] = ""
        try:
            preview_path.write_text(json.dumps(preview, indent=2), encoding="utf-8")
            lease = driver.server.lease_manager.mint_lease(
                run_id=preview["run_id"],
                job_id="wave:W0:0",
                agent_id=target["owner_skill"],
                charter_hash="a" * 64,
                write_scopes=[target_rel],
                duration_seconds=600.0,
            )
            with self.assertRaises(ToolError) as err:
                driver.call(
                    "architect_job_complete",
                    job_id="wave:W0:0",
                    agent_id=target["owner_skill"],
                    pages={target_rel: _sample_body_for_form(target["page_class"], original_form, self.catalog)},
                    lease_token=asdict(lease),
                )
            self.assertIn("ERR-TREE-DECISION-OPEN", str(err.exception))
            self.assertFalse((project / target_rel).exists())
        finally:
            preview_path.write_text(original_text, encoding="utf-8")

    def test_gj_forms_01_plan_summary_and_edit_plan_changes_form(self) -> None:
        """AC3 + edit-plan E2E: APPROVAL plan summary groups forms, passes S18.5-1, keeps 3 options, and reject with reason changes a form."""
        project = self.shared_project
        driver = self.shared_driver
        current = self.shared_approval_result
        self.assertEqual(current.get("state"), "STAGE2_AWAITING_TREE_APPROVAL")

        # APPROVAL options stay strictly approve / reject / defer (no 4th option added)
        question = current["action"]["question"]
        self.assertEqual([o["option_id"] for o in question["options"]], ["approve", "reject", "defer"])

        # Plan summary at APPROVAL groups forms and passes S18.5-1
        view = current["user_view"]
        self.assertIn("plan", view)
        forms_block = view["plan"]["forms"]
        self.assertTrue(forms_block["groups"], "plan summary must group forms by class")
        self.assertTrue(forms_block["line"], "plan summary must format a plain-language forms line")
        self.assertIn(forms_block["line"], view["progress"])
        for text in [view["headline"], view["progress"], view["next"], *_strings_in(view["plan"])]:
            self.assertEqual(_s18_5_1_violations(text), [], f"S18.5-1 violation in APPROVAL view: {text!r}")

        # Pick a planned multi-form page and change its form via APPROVAL reject + reason
        preview_before = json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        candidate = next(
            n for n in preview_before["nodes"]
            if len((self.catalog["page_classes"].get(n["page_class"]) or {}).get("forms") or {}) > 1
        )
        old_form = candidate["form"]
        other_form = next(f for f in sorted(self.catalog["page_classes"][candidate["page_class"]]["forms"]) if f != old_form)
        target_stem = Path(candidate["path"]).stem

        rejected = driver.call(
            "architect_ask_user",
            request_id=question["request_id"],
            option_id="reject",
            text=f"{target_stem}: use {other_form}",
        )
        self.assertEqual(rejected["state"], "STAGE2_TREE_PROPOSED")

        # Step back to APPROVAL: Stage 2 replans using the recorded CLARIFICATION answer
        replanned = driver.call("architect_run_step")
        self.assertEqual(replanned["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        preview_after = json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertNotEqual(preview_after["digest"], preview_before["digest"])
        updated_node = next(n for n in preview_after["nodes"] if n["path"] == candidate["path"])
        self.assertEqual(updated_node["form"], other_form)
        self.assertEqual(updated_node["form_source"], "person")
        self.assertFalse(updated_node["form_assumption"])

        # Updated APPROVAL user_view still passes S18.5-1
        new_view = replanned["user_view"]
        for text in [new_view["headline"], new_view["progress"], new_view["next"], *_strings_in(new_view["plan"])]:
            self.assertEqual(_s18_5_1_violations(text), [], f"S18.5-1 violation after replan: {text!r}")

    def test_dp_class_rung4_selection_via_mcp_ask_user(self) -> None:
        """F1+F2 E2E MCP: user leaves with classless slots preserve DP-CLASS-SELECTION:<leaf_id> and settle via architect_ask_user."""
        import os
        import shutil
        from unittest import mock

        plugin = make_plugin_root(self.base / "plugin_mcp")
        shutil.copytree(REPO_ROOT / "exported_skills" / "_shared", plugin / "exported_skills" / "_shared", dirs_exist_ok=True)
        add_domain_leaf(plugin, "bundled-mcp-base", ["base"], "Bundled base")
        user_root = self.base / "user_mcp"
        for lid, slot_path in (("mcp-leaf-a", "01-custom/orders-api.md"), ("mcp-leaf-b", "01-custom/orders-data.md")):
            leaf = add_domain_leaf(user_root, lid, ["orders"], f"{lid} specialist")
            contract = leaf / "skill-contract.yml"
            contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", lid), encoding="utf-8")
            tpl_path = leaf / "workspace-template.yml"
            tpl = yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
            tpl["slots"] = [
                {"path": slot_path, "kind": "content", "obligation": "mandatory", "when": "always", "checklist": [f"Specify {lid}"]},
            ]
            tpl_path.write_text(yaml.safe_dump(tpl, sort_keys=False), encoding="utf-8")

        ws = self.base / "ws_mcp"
        ws.mkdir()
        (ws / "docs").mkdir()
        (ws / "docs" / "orders.md").write_text("# Orders\nREST orders domain.\n", encoding="utf-8")

        with mock.patch.dict(os.environ, {"AAF_SKILL_ROOTS": str(user_root / "exported_skills")}):
            prev_ports = app_ports.bind_ports()
            try:
                server = ArchitectMcpServer(ws, contracts_dir=plugin / "contracts", reviewer_rail=False)
                run_id = server.fsm.ensure_run_id()
                # Prepare Stage 0 & Stage 1 verified artifacts and advance FSM to STAGE2_TREE_PROPOSED
                lay = layout_for(ws)
                lay.path("source_inventory").parent.mkdir(parents=True, exist_ok=True)
                lay.path("source_inventory").write_text(json.dumps({"source_count": 1, "sources": ["docs/orders.md"]}), encoding="utf-8")
                lay.path("project_passport").write_text(
                    json.dumps({
                        "schema_version": "aaf-project-passport/v1",
                        "run_id": run_id,
                        "skills": [{"skill_id": "mcp-leaf-a"}, {"skill_id": "mcp-leaf-b"}],
                        "candidate_contexts": ["orders"],
                        "decision": {"choice": "pass", "verified": True, "rail": "deterministic", "confidence": 1.0},
                    }),
                    encoding="utf-8",
                )
                lay.path("canonical_ledger").write_text(
                    json.dumps({
                        "schema_version": "aaf-canonical-ledger/v1",
                        "modules": {"orders": {"context_slug": "orders", "evidence_tokens": ["sql_schema"]}},
                        "normative_clauses": [],
                        "ledger_sha256": "mcp-ledger-hash",
                    }),
                    encoding="utf-8",
                )
                server.stage_execution.decision.clarification.record_answer("contexts", "orders", "orders", value=["orders"])
                lay.path("coverage_ledger").write_text(
                    json.dumps({"schema_version": "aaf-coverage-ledger/v1", "status": "PASS", "metrics": {}}),
                    encoding="utf-8",
                )
                for nxt in ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED"):
                    server.fsm.transition_to(nxt, f"test advance to {nxt}", expected_version=server.fsm.state_version)

                step1 = server.architect_run_step()
                self.assertEqual(step1["state"], "STAGE2_TREE_PROPOSED")
                self.assertEqual(step1["action"]["action"], "ASK_USER")
                q1 = step1["action"]["question"]
                self.assertEqual(q1["type"], "SELECTION")
                self.assertEqual(q1["question_id"], f"{QUESTION_CLASS_PREFIX}:mcp-leaf-a")

                page_classes_map = server.contracts_repo.load("page-classes")["page_classes"]

                def _select_class(q: dict[str, Any], target_cls: str) -> dict[str, Any]:
                    option_ids = {o.get("option_id") or o.get("key") for o in (q.get("options") or ())}
                    if target_cls not in option_ids:
                        base_cls = str((page_classes_map.get(target_cls) or {}).get("base_class") or "other")
                        group_ans = server.architect_ask_user(
                            request_id=q["request_id"], option_id=f"base_class:{base_cls}"
                        )
                        self.assertEqual(group_ans["status"], "ANSWER_RECORDED")
                        self.assertEqual(group_ans["action"]["action"], "ASK_USER")
                        q = group_ans["action"]["question"]
                    return server.architect_ask_user(request_id=q["request_id"], option_id=target_cls)

                ans1 = _select_class(q1, "api_contract")
                self.assertEqual(ans1["status"], "ANSWER_RECORDED")
                self.assertEqual(ans1["state"], "STAGE2_TREE_PROPOSED")
                self.assertEqual(ans1["action"]["action"], "ASK_USER")
                q2 = ans1["action"]["question"]
                self.assertEqual(q2["type"], "SELECTION")
                self.assertEqual(q2["question_id"], f"{QUESTION_CLASS_PREFIX}:mcp-leaf-b")

                ans2 = _select_class(q2, "data_entity")
                self.assertEqual(ans2["status"], "ANSWER_RECORDED")
                self.assertEqual(ans2["state"], "STAGE2_AWAITING_TREE_APPROVAL")
                self.assertEqual(ans2["action"]["question"]["question_id"], "approve_tree")

                preview = json.loads((ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
                self.assertEqual(preview["decisions"], [])
                node_a = next(n for n in preview["nodes"] if n["path"].endswith("mcp-leaf-a/01-custom/orders-api.md"))
                node_b = next(n for n in preview["nodes"] if n["path"].endswith("mcp-leaf-b/01-custom/orders-data.md"))
                self.assertEqual(node_a["page_class"], "api_contract")
                self.assertEqual(node_b["page_class"], "data_entity")
                self.assertTrue(node_a["form"] and node_b["form"])
            finally:
                app_ports.bind_ports(**prev_ports)
        self.assertEqual(app_ports.get_contract_repo().root, REPO_ROOT.resolve())


if __name__ == "__main__":
    unittest.main()
