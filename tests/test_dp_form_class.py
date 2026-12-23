"""P06-44: Unit and integration tests for DP-CLASS, DP-FORM, form fixity, and plan summary (SPEC_21 S21.3, S04.2, S18.3, S18.5-1)."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from unittest.mock import Mock
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.application.read_models.plan_summary import (
    build_plan_summary,
    format_forms_summary_line,
    plain_form_label,
    summarize_plan_forms,
)
from architect_framework.application.read_models import user_view as uv
from architect_framework.domain.conditions import PlanFacts
from architect_framework.domain.jev_cassette import cassette_question_key as _cassette_key
from architect_framework.application.stages.stage2_decision import (
    DP_CLASS_ID,
    DP_FORM_ID,
    QUESTION_CLASS_PREFIX,
    Stage2ClassDecision,
    Stage2FormDecision,
)
from architect_framework.application.stages.stage2_form_class import (
    MAX_FORM_EVIDENCE_QUOTES,
    CassetteJevTransport,
    CassetteMissError,
    assert_forms_fixed_for_approval,
    assert_page_form_fixed,
    cassette_question_key,
    collect_form_evidence_summary,
)
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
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


class TestDpFormAndClass(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = ContractRepository(REPO_ROOT)
        cls.catalog = dict(cls.repo.load("page-classes"))

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir()
        (self.ws / ".aaf").mkdir()
        self.eval_dir = self.base / "eval_dp"
        for dp_id in (DP_CLASS_ID, DP_FORM_ID):
            dst = self.eval_dir / dp_id
            dst.mkdir(parents=True, exist_ok=True)
            src = REPO_ROOT / "tests" / "eval" / "dp" / dp_id / "cases.jsonl"
            dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            rows = [
                json.dumps({"key": _cassette_key(dp_id, c["subject"], c["options"], seed=s), "choice": c["expected"], "confidence": 0.95})
                for c in load_eval_cases(src, expected_dp_id=dp_id)
                for s in (0, 1)
            ]
            dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def test_dp_class_and_dp_form_contracts_validate_against_schema(self) -> None:
        for dp_id, expected_unavail in ((DP_CLASS_ID, "block"), (DP_FORM_ID, "default")):
            doc = self.repo.load_file(f"dp/{dp_id}.yml")
            violations = list(self.repo.violations_against("schemas/policy.schema.json#/$defs/dp-contract", doc))
            self.assertEqual(violations, [], f"{dp_id} contract schema violations: {violations}")
            self.assertEqual(doc["decision_point_id"], dp_id)
            self.assertEqual(doc["stage_code"], "stage2")
            self.assertEqual(doc["on_unavailable"], expected_unavail)

    def test_dp_class_user_slot_rung2_jev_cassette_and_rung4_selection_per_leaf(self) -> None:
        slots = [
            {"path": "01-api/orders-endpoint.md", "checklist": ["Define REST routes and status codes"]},
            {"path": "01-api/orders-errors.md", "checklist": ["Document error envelope"]},
        ]
        # Rung 1 is none: without JEV/reviewer, escalates to Rung 4 (one SELECTION per leaf)
        dec_no_jev = Stage2ClassDecision(
            self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=UnifiedJevGateway()
        )
        r4 = dec_no_jev.resolve_leaf("custom-orders-leaf", "Orders API specialist", slots, catalog=self.catalog)
        self.assertEqual(r4["status"], "NEEDS_HUMAN")
        self.assertEqual(r4["dp_id"], DP_CLASS_ID)
        q = r4["question"]
        self.assertEqual(q["type"], "SELECTION")
        self.assertEqual(q["question_id"], f"{QUESTION_CLASS_PREFIX}:custom-orders-leaf")
        self.assertEqual(q["leaf_id"], "custom-orders-leaf")
        self.assertEqual(len(q["slots"]), 2)
        self.assertEqual(_s18_5_1_violations(q["prompt"]), [])

        # Rung 2 JEV via cassette settles the class when confidence >= min_confidence
        subject_payload = {
            "leaf_id": "custom-orders-leaf",
            "leaf_role": "Orders API specialist",
            "slot_paths": [s["path"] for s in slots],
            "slot_checklist": [item for s in slots for item in s["checklist"]],
        }
        options = sorted(self.catalog["page_classes"].keys())
        key = cassette_question_key(DP_CLASS_ID, subject_payload, options)
        cassette_ok = CassetteJevTransport({key: {"choice": "api_contract", "confidence": 0.91, "rationale": "REST routes"}})
        gw_ok = UnifiedJevGateway(transport_call=cassette_ok, rail_a=True, api_key="cassette")
        dec_jev = Stage2ClassDecision(self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=gw_ok, eval_dir=self.eval_dir)
        r2 = dec_jev.resolve_leaf("custom-orders-leaf", "Orders API specialist", slots, catalog=self.catalog)
        self.assertEqual(r2["status"], "DECIDED")
        self.assertEqual((r2["choice"], r2["rail"], r2["decision_source"]), ("api_contract", "rail_a", "rail_a"))

        # Low-confidence JEV suggestion is placed FIRST across 2-step base_class -> page_class selection (<= 64 options/turn)
        ws2 = self.base / "ws2"
        (ws2 / ".aaf").mkdir(parents=True)
        cassette_low = CassetteJevTransport({key: {"choice": "integration_contract", "confidence": 0.42, "rationale": "low conf"}})
        gw_low = UnifiedJevGateway(transport_call=cassette_low, rail_a=True, api_key="cassette")
        dec_low = Stage2ClassDecision(ws2, ws2 / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=gw_low, eval_dir=self.eval_dir)
        r4_sugg = dec_low.resolve_leaf("custom-orders-leaf", "Orders API specialist", slots, catalog=self.catalog)
        self.assertEqual(r4_sugg["status"], "NEEDS_HUMAN")
        self.assertLessEqual(len(r4_sugg["question"]["options"]), 64)
        self.assertEqual(r4_sugg["question"]["options"][0]["option_id"], "base_class:contract")
        r4_step2 = dec_low.accept_human("base_class:contract")
        self.assertEqual(r4_step2["status"], "NEEDS_HUMAN")
        self.assertLessEqual(len(r4_step2["question"]["options"]), 64)
        self.assertEqual(r4_step2["question"]["options"][0]["option_id"], "integration_contract")
        answered = dec_low.accept_human("api_contract")
        self.assertEqual((answered["status"], answered["choice"], answered["decision_source"]), ("DECIDED", "api_contract", "person"))

        # Cassette miss fails closed (never invents an answer)
        empty_cassette = CassetteJevTransport({})
        with self.assertRaises(ValueError) as miss:
            empty_cassette({"dp_id": DP_CLASS_ID, "subject": subject_payload, "options": options})
        self.assertIn("ERR-JEV-CASSETTE-MISS", str(miss.exception))

    def test_dp_form_rule_jev_cassette_reviewer_and_default(self) -> None:
        form_dec = Stage2FormDecision(
            self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=UnifiedJevGateway()
        )
        # 0) slot.form fixes form without running DP-FORM
        node_fixed = {"path": "architecture/02-domains/orders/api.md", "page_class": "api_contract", "title": "Orders Api", "context": "orders"}
        fixed = form_dec.resolve_page(node_fixed, slot={"path": "api.md", "form": "grpc_proto"}, catalog=self.catalog)
        self.assertEqual((fixed["status"], fixed["form"], fixed["decision_source"], fixed["dp_ran"]), ("DECIDED", "grpc_proto", "slot", False))
        with self.assertRaises(SchemaError) as bad_slot:
            form_dec.resolve_page(node_fixed, slot={"path": "api.md", "form": "nonexistent_form"}, catalog=self.catalog)
        self.assertEqual(bad_slot.exception.code, "ERR-FRAME-INVALID")

        # 1) Rung 1: exactly one conditional form's `when` holds
        node_data = {"path": "architecture/02-domains/orders/order-entity.md", "page_class": "data_entity", "title": "Order Entity", "context": "orders"}
        r1 = form_dec.resolve_page(node_data, facts=PlanFacts(1, frozenset({"sql_schema"}), "standard"), catalog=self.catalog)
        self.assertEqual((r1["status"], r1["form"], r1["rail"], r1["decision_source"], r1["assumption"]), ("DECIDED", "relational_ddl", "deterministic", "deterministic", False))

        # 2) Rung 2: ambiguous Rung 1 (two conditional forms hold) -> JEV cassette with <= 5 evidence quotes
        many_anchors = [{"kind": "sql_schema", "file": f"db/m{i}.sql", "line": i + 1, "quote": f"CREATE TABLE t{i} ();"} for i in range(10)]
        ledger_modules = {"orders": {"context_slug": "orders", "evidence_tokens": ["sql_schema", "document_store"], "anchors": many_anchors}}
        ev_summary = collect_form_evidence_summary(node_data, ledger_modules)
        self.assertLessEqual(len(ev_summary["evidence_facts"]), MAX_FORM_EVIDENCE_QUOTES)
        self.assertEqual(len(ev_summary["evidence_facts"]), 5)
        self.assertTrue(all("file" in f and "line" in f and "kind" in f for f in ev_summary["evidence_facts"]))

        data_forms = sorted(self.catalog["page_classes"]["data_entity"]["forms"].keys())
        cassette_key = cassette_question_key(DP_FORM_ID, ev_summary, data_forms)
        cassette = CassetteJevTransport({cassette_key: {"choice": "document_schema", "confidence": 0.88, "rationale": "JSON docs"}})
        form_dec_jev = Stage2FormDecision(
            self.ws,
            self.ws / ".aaf",
            contracts_repo=self.repo,
            reviewer_rail=False,
            jev_gateway=UnifiedJevGateway(transport_call=cassette, rail_a=True, api_key="cassette"),
            eval_dir=self.eval_dir,
        )
        r2 = form_dec_jev.resolve_page(
            node_data,
            facts=PlanFacts(1, frozenset({"sql_schema", "published_event"}), "standard"),
            ledger_modules=ledger_modules,
            catalog=self.catalog,
        )
        self.assertEqual((r2["status"], r2["form"], r2["rail"], r2["decision_source"], r2["assumption"]), ("DECIDED", "document_schema", "rail_a", "rail_a", False))

        # 3) Rung 3 Rail B reviewer: opens NEEDS_REVIEWER, and on abstain falls back to Rung 4 default (NEVER NEEDS_HUMAN)
        ws_rb = self.base / "ws_rb"
        (ws_rb / ".aaf").mkdir(parents=True)
        form_dec_rb = Stage2FormDecision(
            ws_rb, ws_rb / ".aaf", contracts_repo=self.repo, reviewer_rail=True, jev_gateway=UnifiedJevGateway()
        )
        r3_open = form_dec_rb.resolve_page(node_data, facts=PlanFacts(1, frozenset(), "standard"), catalog=self.catalog)
        self.assertEqual(r3_open["status"], "NEEDS_REVIEWER")
        r3_job_id = r3_open["job"]["job_id"]
        self.assertTrue(r3_job_id.startswith("decide:DP-FORM:"))
        abstained = form_dec_rb.accept_verdict(
            r3_job_id,
            "independent-reviewer",
            {
                "schema_version": "jev-verdict-contract/v16.4",
                "dp_id": DP_FORM_ID,
                "contract_hash": form_dec_rb.contract()["contract_hash"],
                "engine_kind": "harness_llm_subagent",
                "model_id": "test-reviewer",
                "verdicts": {
                    DP_FORM_ID: {
                        "question_id": DP_FORM_ID,
                        "choice": "abstain",
                        "confidence": 0.3,
                        "probabilities": {},
                        "abstained": True,
                        "low_confidence": True,
                        "evidence_quotes": [],
                        "rationale": "not sure",
                    }
                },
            },
        )
        self.assertEqual((abstained["status"], abstained["form"], abstained["decision_source"], abstained["assumption"]), ("DECIDED", "aggregate_invariants", "default", True))

        # 4) Rung 4 default directly when no conditional `when` holds and no JEV/reviewer
        r4 = form_dec.resolve_page(node_data, facts=PlanFacts(1, frozenset(), "standard"), catalog=self.catalog)
        self.assertEqual((r4["status"], r4["form"], r4["rail"], r4["decision_source"], r4["assumption"]), ("DECIDED", "aggregate_invariants", "default", "default", True))

    def test_edit_plan_reject_clarification_changes_form(self) -> None:
        form_dec = Stage2FormDecision(
            self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=UnifiedJevGateway()
        )
        nodes = [
            {"path": "architecture/02-domains/orders/order-entity.md", "page_class": "data_entity", "title": "Order Entity", "context": "orders"},
            {"path": "architecture/02-domains/billing/invoice-entity.md", "page_class": "data_entity", "title": "Invoice Entity", "context": "billing"},
        ]
        updated_before, assumptions_before, open_before = form_dec.resolve_plan_nodes(
            nodes, ledger_modules={}, level="standard", rejections=[], catalog=self.catalog
        )
        self.assertEqual(open_before, [])
        self.assertEqual(updated_before[0]["form"], "aggregate_invariants")
        self.assertTrue(updated_before[0]["form_assumption"])
        self.assertEqual(len(assumptions_before), 2)

        rejections = [{"request_id": "req-1", "rejected_digest": "d" * 64, "question_id": "approve_tree", "reason": "orders: use SQL"}]
        updated_after, assumptions_after, open_after = form_dec.resolve_plan_nodes(
            nodes, ledger_modules={}, level="standard", rejections=rejections, catalog=self.catalog
        )
        self.assertEqual(open_after, [])
        self.assertEqual((updated_after[0]["form"], updated_after[0]["form_source"], updated_after[0]["form_assumption"]), ("relational_ddl", "person", False))
        self.assertEqual((updated_after[1]["form"], updated_after[1]["form_source"], updated_after[1]["form_assumption"]), ("aggregate_invariants", "default", True))
        self.assertEqual(len(assumptions_after), 1)

    def test_no_page_committed_before_form_is_fixed(self) -> None:
        """AC2: neither approval nor Stage 3 / MCP page commit succeeds while a multi-form page has no fixed form."""
        plugin = make_plugin_root(self.base / "plugin")
        leaf_id = "orders-domain-leaf"
        leaf = add_domain_leaf(plugin, leaf_id, ["orders"], "Orders specialist")
        contract = leaf / "skill-contract.yml"
        contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", leaf_id), encoding="utf-8")
        tpl_path = leaf / "workspace-template.yml"
        tpl = yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
        tpl["slots"] = [{"path": "order-entity.md", "kind": "content", "page_class": "data_entity", "obligation": "mandatory", "when": "always"}]
        tpl_path.write_text(yaml.safe_dump(tpl, sort_keys=False), encoding="utf-8")

        ledger = layout_for(self.ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"modules": {"orders": {"context_slug": "orders", "evidence_tokens": []}}, "ledger_sha256": "abc"}), encoding="utf-8")

        planner = Stage2TreePlannerService(
            self.ws,
            asset_resolver=Mock(headings_for_slot=Mock(return_value=[])),
            contracts_repo=self.repo,
            frame_catalog=FrameCatalog(self.ws, plugin),
            jev_gateway=UnifiedJevGateway(),
            reviewer_rail=False,
        )
        passport = {"skills": [{"skill_id": leaf_id}], "decision": {"choice": "pass", "verified": True, "rail": "deterministic"}}
        preview = planner.plan_tree("run-ac2", passport, ["orders"])
        data_nodes = [n for n in preview.nodes if n.page_class == "data_entity"]
        self.assertTrue(data_nodes and all(n.form for n in data_nodes))

        # Strip `form` on the multi-form node to simulate an unfixed form before commit/approval
        preview_path = self.ws / ".aaf" / "tree-preview.json"
        raw = json.loads(preview_path.read_text(encoding="utf-8"))
        target_rel = data_nodes[0].path
        for n in raw["nodes"]:
            if n["path"] == target_rel:
                n["form"] = ""
        preview_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

        # 1) Approval check fails closed
        with self.assertRaises(SecurityError) as err_app:
            assert_forms_fixed_for_approval(raw, catalog=self.catalog)
        self.assertEqual(err_app.exception.code, "ERR-TREE-DECISION-OPEN")

        # 2) Direct page form fixity check fails closed
        with self.assertRaises(SecurityError) as err_fix:
            assert_page_form_fixed(self.ws, target_rel, "data_entity", catalog=self.catalog)
        self.assertEqual(err_fix.exception.code, "ERR-TREE-DECISION-OPEN")

        # 3) Stage 3 commit_job_output refuses to write page before its form is fixed
        from architect_framework.infrastructure.skills.asset_resolver import AssetResolver

        wave_svc = Stage3WaveAuthoringService(
            self.ws,
            asset_resolver=AssetResolver(self.ws, plugin_root=plugin),
            contracts_repo=self.repo,
            frame_catalog=FrameCatalog(self.ws, plugin),
        )
        jobs = wave_svc.prepare_wave(
            run_id="run-ac2",
            wave_id="W0",
            nodes=[{"path": target_rel, "owner_skill": leaf_id, "page_class": "data_entity", "source": "frame"}],
        )
        with self.assertRaises(SecurityError) as err_commit:
            wave_svc.commit_job_output(jobs[0], "# Order Entity\n\n## 3. Executable Boilerplate\n```sql\nCREATE TABLE orders (id INT);\n```\n")
        self.assertEqual(err_commit.exception.code, "ERR-TREE-DECISION-OPEN")
        self.assertFalse((self.ws / target_rel).exists(), "page must never be written to disk before its form is fixed")

        # 4) MCP architect_job_complete refuses to commit page before its form is fixed
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")
        lease = server.lease_manager.mint_lease(
            run_id="run-ac2",
            job_id="wave:W0:0",
            agent_id=leaf_id,
            charter_hash="c" * 64,
            write_scopes=[target_rel],
            duration_seconds=600.0,
        )
        from dataclasses import asdict

        with self.assertRaises(SecurityError) as err_mcp:
            server.architect_job_complete(
                job_id="wave:W0:0",
                agent_id=leaf_id,
                pages={target_rel: "# Order Entity\n\n## 3. Executable Boilerplate\n```sql\nCREATE TABLE orders (id INT);\n```\n"},
                lease_token=asdict(lease),
            )
        self.assertEqual(err_mcp.exception.code, "ERR-TREE-DECISION-OPEN")
        self.assertFalse((self.ws / target_rel).exists(), "MCP commit must not write page before its form is fixed")

    def test_plan_summary_groups_forms_and_passes_s18_5_1(self) -> None:
        """AC3: plan summary groups forms and assumed forms, and passes S18.5-1 (zero internal names)."""
        nodes = [
            {"path": f"architecture/02-domains/orders/api-{i}.md", "title": f"Orders API {i}", "page_class": "api_contract", "form": "rest_openapi", "form_source": "deterministic", "form_assumption": False, "section_count": 4}
            for i in range(3)
        ] + [
            {"path": "architecture/02-domains/orders/events-api.md", "title": "Events API", "page_class": "api_contract", "form": "async_event", "form_source": "rail_a", "form_assumption": False, "section_count": 4},
        ] + [
            {"path": f"architecture/02-domains/orders/table-{i}.md", "title": f"Table {i}", "page_class": "data_entity", "form": "relational_ddl", "form_source": "deterministic", "form_assumption": False, "section_count": 4}
            for i in range(4)
        ] + [
            {"path": "architecture/02-domains/orders/doc-store.md", "title": "Document Store", "page_class": "data_entity", "form": "document_schema", "form_source": "rail_a", "form_assumption": False, "section_count": 4},
            {"path": "architecture/03-cross-cutting/cache-mech.md", "title": "Cache Mechanism", "page_class": "mechanism", "form": "typed_service", "form_source": "default", "form_assumption": True, "section_count": 4},
            {"path": "architecture/03-cross-cutting/slo-check.md", "title": "SLO Verification", "page_class": "verification", "form": "slo_oracle", "form_source": "default", "form_assumption": True, "section_count": 4},
        ]
        forms = summarize_plan_forms(nodes)
        line = format_forms_summary_line(forms)
        self.assertIn("API pages: 3 OpenAPI, 1 AsyncAPI", line)
        self.assertIn("data pages: 4 SQL, 1 document", line)
        self.assertIn("2 forms assumed", line)
        self.assertEqual(forms["assumed_count"], 2)
        self.assertEqual(plain_form_label("relational_ddl"), "SQL")

        plan_dict = {
            "totals": {"pages": len(nodes), "sections": len(nodes) * 4},
            "by_folder": [{"folder": "02-domains", "pages": 9, "sections": 36}, {"folder": "03-cross-cutting", "pages": 2, "sections": 8}],
            "variants": [],
            "deferred": [],
            "unknowns": [],
            "decisions_taken": [
                {"what": "Page contract form", "choice": "AsyncAPI", "decided_by": "Rail A"},
            ],
            "reject_hint": "Choose reject with a reason to change it.",
            "pages": nodes,
            "forms": forms,
        }
        summary = build_plan_summary(plan_dict)
        self.assertIn("API pages: 3 OpenAPI, 1 AsyncAPI", summary["summary_text"])
        self.assertIn("2 forms assumed", summary["summary_text"])
        for text in _strings_in(summary):
            self.assertEqual(_s18_5_1_violations(text), [], f"S18.5-1 violation in plan summary text: {text!r}")

        # Verify through full user_view at STAGE2_AWAITING_TREE_APPROVAL
        (self.ws / "architecture").mkdir(exist_ok=True)
        (self.ws / ".aaf" / "pipeline-state.json").write_text(
            json.dumps({"state": "STAGE2_AWAITING_TREE_APPROVAL", "current_state": "STAGE2_AWAITING_TREE_APPROVAL", "state_revision": 4, "run_id": "run-1"}),
            encoding="utf-8",
        )
        (self.ws / ".aaf" / "tree-preview.json").write_text(
            json.dumps({"nodes": nodes, "totals": {"pages": len(nodes), "sections": len(nodes) * 4}, "decisions": []}),
            encoding="utf-8",
        )
        view = uv.build_user_view(self.ws, REPO_ROOT)
        self.assertIn("API pages: 3 OpenAPI, 1 AsyncAPI", view["progress"])
        self.assertIn("2 forms assumed", view["progress"])
        self.assertEqual(view["plan"]["forms"]["assumed_count"], 2)
        for text in [view["headline"], view["progress"], view["next"], *_strings_in(view["plan"])]:
            self.assertEqual(_s18_5_1_violations(text), [], f"S18.5-1 violation in APPROVAL user_view: {text!r}")

    def test_dp_class_multi_leaf_independent_selection(self) -> None:
        """F2/F6/F7: >=2 user leaves each get independent SELECTION, skip non-content/when-false slots, derive wave & allocate clauses."""
        import os
        from unittest import mock

        plugin = make_plugin_root(self.base / "plugin_multi")
        add_domain_leaf(plugin, "bundled-base", ["base"], "Bundled base")
        user_root = self.base / "user_multi"
        for lid, slot_path in (("leaf-a", "01-custom/a-spec.md"), ("leaf-b", "01-custom/b-spec.md")):
            leaf = add_domain_leaf(user_root, lid, ["orders"], f"{lid} specialist")
            contract = leaf / "skill-contract.yml"
            contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", lid), encoding="utf-8")
            tpl_path = leaf / "workspace-template.yml"
            tpl = yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
            tpl["slots"] = [
                {"path": slot_path, "kind": "content", "obligation": "mandatory", "when": "always", "wave": "w3", "checklist": [f"Check {lid}"]},
                {"path": "02-test/smoke.md", "kind": "test", "obligation": "optional", "when": "always"},
                {"path": "03-cond/absent.md", "kind": "content", "obligation": "optional", "when": "evidence.has('audit_trail')"},
            ]
            tpl_path.write_text(yaml.safe_dump(tpl, sort_keys=False), encoding="utf-8")

        ledger = layout_for(self.ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            json.dumps({
                "modules": {"orders": {"context_slug": "orders", "evidence_tokens": ["sql_schema"]}},
                "normative_clauses": [
                    {"clause_id": f"CL-{i:03d}", "context_slug": "orders", "text": f"Orders rule {i}"} for i in range(1, 13)
                ],
                "ledger_sha256": "ledger-multi",
            }),
            encoding="utf-8",
        )
        passport = {
            "skills": [{"skill_id": "leaf-a"}, {"skill_id": "leaf-b"}],
            "decision": {"choice": "pass", "verified": True, "rail": "deterministic"},
        }
        with mock.patch.dict(os.environ, {"AAF_SKILL_ROOTS": str(user_root / "exported_skills")}):
            planner = Stage2TreePlannerService(
                self.ws,
                asset_resolver=Mock(headings_for_slot=Mock(return_value=[])),
                contracts_repo=self.repo,
                frame_catalog=FrameCatalog(self.ws, plugin),
                jev_gateway=UnifiedJevGateway(),
                reviewer_rail=False,
            )
            p1 = planner.plan_tree("run-multi", passport, ["orders"], profile="standard")
            self.assertEqual(len(p1.decisions), 2)
            qids = [d["question"]["question_id"] for d in p1.decisions]
            self.assertEqual(qids, [f"{QUESTION_CLASS_PREFIX}:leaf-a", f"{QUESTION_CLASS_PREFIX}:leaf-b"])
            # F6: neither kind="test" nor when-false slot is included in DP-CLASS slots
            self.assertEqual(p1.decisions[0]["slots"], ["01-custom/a-spec.md"])
            self.assertEqual(p1.decisions[1]["slots"], ["01-custom/b-spec.md"])

            # Answer leaf-a only: leaf-b must remain open and leaf-a must stay DECIDED
            ans_a = planner.answer_decision("api_contract", question_id=f"{QUESTION_CLASS_PREFIX}:leaf-a")
            self.assertEqual((ans_a["status"], ans_a["choice"], ans_a["leaf_id"]), ("DECIDED", "api_contract", "leaf-a"))
            p2 = planner.plan_tree("run-multi", passport, ["orders"], profile="standard")
            self.assertEqual(len(p2.decisions), 1)
            self.assertEqual(p2.decisions[0]["question"]["question_id"], f"{QUESTION_CLASS_PREFIX}:leaf-b")

            # Answer leaf-b: both leaves settle cleanly with zero open decisions
            ans_b = planner.answer_decision("data_entity", question_id=f"{QUESTION_CLASS_PREFIX}:leaf-b")
            self.assertEqual((ans_b["status"], ans_b["choice"], ans_b["leaf_id"]), ("DECIDED", "data_entity", "leaf-b"))
            p3 = planner.plan_tree("run-multi", passport, ["orders"], profile="standard")
            self.assertEqual(p3.decisions, [])
            by_path = {n.path: n for n in p3.nodes}
            node_a = next(n for p, n in by_path.items() if p.endswith("leaf-a/01-custom/a-spec.md"))
            node_b = next(n for p, n in by_path.items() if p.endswith("leaf-b/01-custom/b-spec.md"))
            self.assertEqual((node_a.page_class, node_a.wave), ("api_contract", 3))
            self.assertEqual((node_b.page_class, node_b.wave), ("data_entity", 3))
            self.assertTrue(node_a.form and node_b.form)
            # F7: promoted nodes participated in rebalance_allocations (page_count includes them and both receive clauses)
            self.assertEqual(p3.plan_allocation["page_count"], len(p3.nodes))
            self.assertEqual(p3.plan_allocation["clause_count"], 12)
            self.assertGreater(node_a.clause_count, 0)
            self.assertGreater(node_b.clause_count, 0)
            self.assertFalse(any(p.endswith("02-test/smoke.md") or p.endswith("03-cond/absent.md") for p in by_path))

    def test_cassette_miss_fails_closed_in_form_and_class(self) -> None:
        """F3: CassetteJevTransport miss MUST propagate from resolve_page and resolve_leaf, never fall back to default."""
        gw_empty = UnifiedJevGateway(transport_call=CassetteJevTransport({}), rail_a=True, api_key="cassette")
        form_dec = Stage2FormDecision(self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=gw_empty, eval_dir=self.eval_dir)
        node_data = {"path": "architecture/02-domains/orders/order-entity.md", "page_class": "data_entity", "title": "Order Entity", "context": "orders"}
        with self.assertRaises(CassetteMissError) as form_miss:
            form_dec.resolve_page(node_data, facts=PlanFacts(1, frozenset(), "standard"), catalog=self.catalog)
        self.assertIn("ERR-JEV-CASSETTE-MISS", str(form_miss.exception))

        class_dec = Stage2ClassDecision(self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=False, jev_gateway=gw_empty, eval_dir=self.eval_dir)
        slots = [{"path": "01-api/orders.md", "checklist": ["Define endpoints"]}]
        with self.assertRaises(CassetteMissError) as class_miss:
            class_dec.resolve_leaf("custom-leaf", "Specialist", slots, catalog=self.catalog)
        self.assertIn("ERR-JEV-CASSETTE-MISS", str(class_miss.exception))

    def test_dp_class_rung3_low_confidence_suggestion_first(self) -> None:
        """F4: Rail B reviewer low-confidence suggestion is placed at options[0] on accept_verdict AND subsequent resolve_leaf."""
        slots = [{"path": "01-verify/slo.md", "checklist": ["Define latency SLOs"]}]
        dec = Stage2ClassDecision(self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=True, jev_gateway=UnifiedJevGateway())
        r3 = dec.resolve_leaf("slo-leaf", "Reliability specialist", slots, catalog=self.catalog)
        self.assertEqual(r3["status"], "NEEDS_REVIEWER")
        job_id = r3["job"]["job_id"]
        self.assertEqual(job_id, f"decide:{DP_CLASS_ID}:slo-leaf")

        escalated = dec.accept_verdict(
            job_id,
            "independent-reviewer",
            {
                "schema_version": "jev-verdict-contract/v16.4",
                "dp_id": DP_CLASS_ID,
                "contract_hash": dec.contract()["contract_hash"],
                "engine_kind": "harness_llm_subagent",
                "model_id": "test-reviewer",
                "verdicts": {
                    DP_CLASS_ID: {
                        "question_id": DP_CLASS_ID,
                        "choice": "verification",
                        "confidence": 0.4,
                        "probabilities": {"verification": 0.4},
                        "abstained": False,
                        "low_confidence": True,
                        "evidence_quotes": [{"doc_path": "docs/slo.md", "quote": "Define latency SLOs"}],
                        "rationale": "looks like verification",
                    }
                },
            },
        )
        self.assertEqual(escalated["status"], "NEEDS_HUMAN")
        self.assertLessEqual(len(escalated["question"]["options"]), 64)
        self.assertEqual(escalated["question"]["suggested"], "base_class:verification")
        self.assertEqual(escalated["question"]["options"][0]["option_id"], "base_class:verification")

        # Fresh Stage2ClassDecision instance reading persisted record keeps suggestion at options[0] in both steps
        dec_reload = Stage2ClassDecision(self.ws, self.ws / ".aaf", contracts_repo=self.repo, reviewer_rail=True, jev_gateway=UnifiedJevGateway())
        r4_again = dec_reload.resolve_leaf("slo-leaf", "Reliability specialist", slots, catalog=self.catalog)
        self.assertEqual(r4_again["status"], "NEEDS_HUMAN")
        self.assertEqual(r4_again["question"]["suggested"], "base_class:verification")
        self.assertEqual(r4_again["question"]["options"][0]["option_id"], "base_class:verification")
        r4_step2 = dec_reload.accept_human("base_class:verification", leaf_id="slo-leaf")
        self.assertEqual(r4_step2["status"], "NEEDS_HUMAN")
        self.assertEqual(r4_step2["question"]["suggested"], "verification")
        self.assertEqual(r4_step2["question"]["options"][0]["option_id"], "verification")

    def test_dp_form_multi_page_rail_b_and_planner_plumbing(self) -> None:
        """F5: Stage2TreePlannerService plumbs form_reviewer_rail and persists per-page DP-FORM Rail B state without clobbering."""
        plugin = make_plugin_root(self.base / "plugin_rb")
        leaf_id = "billing-rb-leaf"
        leaf = add_domain_leaf(plugin, leaf_id, ["billing"], "Billing specialist")
        contract = leaf / "skill-contract.yml"
        contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", leaf_id), encoding="utf-8")
        tpl_path = leaf / "workspace-template.yml"
        tpl = yaml.safe_load(tpl_path.read_text(encoding="utf-8"))
        tpl["slots"] = [
            {"path": "01-data/order-entity.md", "kind": "content", "page_class": "data_entity", "obligation": "mandatory", "when": "always"},
            {"path": "02-data/invoice-entity.md", "kind": "content", "page_class": "data_entity", "obligation": "mandatory", "when": "always"},
        ]
        tpl_path.write_text(yaml.safe_dump(tpl, sort_keys=False), encoding="utf-8")

        ledger = layout_for(self.ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"modules": {"billing": {"context_slug": "billing", "evidence_tokens": []}}, "ledger_sha256": "rb-multi"}), encoding="utf-8")

        planner = Stage2TreePlannerService(
            self.ws,
            asset_resolver=Mock(headings_for_slot=Mock(return_value=[])),
            contracts_repo=self.repo,
            frame_catalog=FrameCatalog(self.ws, plugin),
            jev_gateway=UnifiedJevGateway(),
            reviewer_rail=True,
            form_reviewer_rail=True,
        )
        self.assertTrue(planner.decision.form_decision.reviewer_rail)
        passport = {"skills": [{"skill_id": leaf_id}], "decision": {"choice": "pass", "verified": True, "rail": "deterministic"}}
        p1 = planner.plan_tree("run-rb", passport, ["billing"], profile="minimal")
        open_forms = [d for d in p1.decisions if d.get("dp_id") == DP_FORM_ID]
        self.assertGreaterEqual(len(open_forms), 2)
        job_ids = [d["job"]["job_id"] for d in open_forms]
        self.assertEqual(len(job_ids), len(set(job_ids)), "each page needing Rail B DP-FORM must have a unique job_id")

        contract_hash = planner.decision.form_decision.contract()["contract_hash"]
        # Settle first page via Rail B reviewer with document_schema, second page via abstain -> default
        first_dec = next(d for d in open_forms if str(d.get("path", "")).endswith("order-entity.md"))
        second_dec = next(d for d in open_forms if str(d.get("path", "")).endswith("invoice-entity.md"))
        v1 = planner.accept_decision_verdict(
            first_dec["job"]["job_id"],
            "independent-reviewer",
            {
                "schema_version": "jev-verdict-contract/v16.4",
                "dp_id": DP_FORM_ID,
                "contract_hash": contract_hash,
                "engine_kind": "harness_llm_subagent",
                "model_id": "test-reviewer",
                "verdicts": {
                    DP_FORM_ID: {
                        "question_id": DP_FORM_ID,
                        "choice": "document_schema",
                        "confidence": 0.92,
                        "probabilities": {"document_schema": 0.92},
                        "abstained": False,
                        "low_confidence": False,
                        "evidence_quotes": [{"doc_path": "db/orders.json", "quote": "Order entity uses JSON documents"}],
                        "rationale": "JSON document schema",
                    }
                },
            },
        )
        self.assertEqual((v1["status"], v1["form"], v1["decision_source"]), ("DECIDED", "document_schema", "rail_b"))

        # Replan after settling first page: second page is still open without clobbering first
        p2 = planner.plan_tree("run-rb", passport, ["billing"], profile="minimal")
        remaining_ids = {d["job"]["job_id"] for d in p2.decisions if d.get("dp_id") == DP_FORM_ID}
        self.assertNotIn(first_dec["job"]["job_id"], remaining_ids)
        self.assertIn(second_dec["job"]["job_id"], remaining_ids)

        # Settle all remaining open DP-FORM jobs by abstaining -> form_default
        for d in [x for x in p2.decisions if x.get("dp_id") == DP_FORM_ID]:
            res = planner.accept_decision_verdict(
                d["job"]["job_id"],
                "independent-reviewer",
                {
                    "schema_version": "jev-verdict-contract/v16.4",
                    "dp_id": DP_FORM_ID,
                    "contract_hash": contract_hash,
                    "engine_kind": "harness_llm_subagent",
                    "model_id": "test-reviewer",
                    "verdicts": {
                        DP_FORM_ID: {
                            "question_id": DP_FORM_ID,
                            "choice": "abstain",
                            "confidence": 0.2,
                            "probabilities": {},
                            "abstained": True,
                            "low_confidence": True,
                            "evidence_quotes": [],
                            "rationale": "not sure",
                        }
                    },
                },
            )
            self.assertEqual((res["status"], res["decision_source"], res["assumption"]), ("DECIDED", "default", True))

        p3 = planner.plan_tree("run-rb", passport, ["billing"], profile="minimal")
        self.assertEqual(p3.decisions, [])
        by_path = {n.path: n for n in p3.nodes}
        n1 = by_path[first_dec["path"]]
        n2 = by_path[second_dec["path"]]
        self.assertEqual((n1.form, n1.form_source, n1.form_assumption), ("document_schema", "rail_b", False))
        self.assertEqual((n2.form, n2.form_source, n2.form_assumption), ("aggregate_invariants", "default", True))

    def test_sql_ddl_requires_declared_form_evidence(self) -> None:
        from architect_framework.application.stages.stage1_parsers_sql import SqlDdlParser

        parsed = SqlDdlParser().parse("db/orders.sql", "CREATE TABLE orders (id BIGINT PRIMARY KEY);")
        tokens = frozenset(tok for item in parsed for tok in item.tokens)
        self.assertIn("persistence_requirement", tokens)
        self.assertIn("sql_schema", tokens)


if __name__ == "__main__":
    unittest.main()
