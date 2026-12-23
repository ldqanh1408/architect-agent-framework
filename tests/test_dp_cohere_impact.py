"""Tests for P08-25: DP-COHERE, DP-IMPACT, and S08.6 step 1a impact SELECTION (SPEC_21 S21.4, SPEC_08 S08.6)."""

from __future__ import annotations

import email.message
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application import ports as app_ports
from architect_framework.application.change import impact as impact_mod
from architect_framework.application.change.drift import detect_drift
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages import stage4_dag
from architect_framework.application.stages.repair_impact import pending_pages, record_page_lineage
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.stages.stage2_form_guards import (
    CassetteJevTransport,
    CassetteMissError,
    cassette_question_key,
    deterministic_option_order,
)
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic

REPO_ROOT = Path(__file__).resolve().parents[1]
BLANK_JEV_ENV = {"JEV_API_KEY": "", "SDD_JUDGE_API_KEY": "", "JEV_KEY": "", "AAF_DECISION_API_KEY": "", "AAF_DECISION_RAIL": ""}


def _ten_section_page(title: str, body_lines: list[str]) -> str:
    sections = "\n\n".join(f"## {i}. Section {i}\nDetail {i} for {title}." for i in range(1, 11))
    return f"---\ntitle: {title}\ncontext: orders\n---\n# {title}\n\n" + "\n".join(body_lines) + "\n\n" + sections + "\n"


def _make_cohere_ws(root: Path, pages: dict[str, str], ledger: dict[str, Any]) -> None:
    layout = layout_for(root)
    layout.aaf_dir.mkdir(parents=True, exist_ok=True)
    for rel, text in pages.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    layout.path("canonical_ledger").write_text(json.dumps(ledger), encoding="utf-8", newline="\n")
    nodes = [{"path": rel, "owner_skill": "backend-architect", "context": "billing" if "/billing/" in rel else "orders"} for rel in sorted(pages)]
    layout.path("tree_preview").write_text(json.dumps({"digest": "plan-cohere", "nodes": nodes}), encoding="utf-8", newline="\n")


def _make_impact_ws(root: Path, extra_units: int = 0) -> None:
    (root / "docs").mkdir(parents=True, exist_ok=True)
    for folder in ("orders", "billing"):
        (root / "architecture" / folder).mkdir(parents=True, exist_ok=True)
    orders_lines = ["Orders MUST reserve stock.", "Orders MUST emit OrderCreated."]
    orders_lines.extend(f"Orders MUST keep rule {i}." for i in range(extra_units))
    (root / "docs" / "orders.md").write_text("\n".join(orders_lines) + "\n", encoding="utf-8", newline="\n")
    (root / "docs" / "deleted.md").write_text("Deleted policy FR-DEL-1 applies.\n", encoding="utf-8", newline="\n")
    (root / "docs" / "billing.md").write_text("Billing MUST issue invoices.\n", encoding="utf-8", newline="\n")

    extra_refs = [f"Implements FR-EX-{i}." for i in range(extra_units)]
    pages = {
        "architecture/orders/api.md": _ten_section_page("Orders API", ["Implements FR-ORD-1 and FR-DEL-1.", *extra_refs]),
        "architecture/orders/events.md": _ten_section_page("Orders Events", ["Consumes FR-ORD-2."]),
        "architecture/orders/downstream.md": _ten_section_page("Orders Downstream", ["Depends on [Orders API](api.md)."]),
        "architecture/billing/invoice.md": _ten_section_page("Billing Invoice", ["Implements FR-BIL-1."]),
        "architecture/billing/overview.md": _ten_section_page("Billing Overview", ["General overview without citations."]),
    }
    for rel, text in pages.items():
        (root / rel).write_text(text, encoding="utf-8", newline="\n")

    layout = layout_for(root)
    layout.aaf_dir.mkdir(parents=True, exist_ok=True)
    layout.path("source_inventory").write_text(json.dumps(SourceInventoryScanner(root).scan()), encoding="utf-8", newline="\n")
    nodes = [{"path": rel, "owner_skill": "backend-architect", "context": "billing" if "/billing/" in rel else "orders"} for rel in sorted(pages)]
    layout.path("tree_preview").write_text(json.dumps({"digest": "plan-impact", "nodes": nodes}), encoding="utf-8", newline="\n")
    clauses = [
        {"clause_id": "FR-ORD-1", "context_slug": "orders", "summary": "Orders MUST reserve stock.", "source_unit_ids": ["SU-0001"], "anchors": [{"file": "docs/orders.md", "line_start": 1, "line_end": 1, "sha256": "a" * 64}]},
        {"clause_id": "FR-ORD-2", "context_slug": "orders", "summary": "Orders MUST emit OrderCreated.", "source_unit_ids": ["SU-0002"], "anchors": [{"file": "docs/orders.md", "line_start": 2, "line_end": 2, "sha256": "b" * 64}]},
        {"clause_id": "FR-DEL-1", "context_slug": "orders", "summary": "Deleted policy FR-DEL-1 applies.", "source_unit_ids": ["SU-0003"], "anchors": [{"file": "docs/deleted.md", "line_start": 1, "line_end": 1, "sha256": "c" * 64}]},
        {"clause_id": "FR-BIL-1", "context_slug": "billing", "summary": "Billing MUST issue invoices.", "source_unit_ids": ["SU-0004"], "anchors": [{"file": "docs/billing.md", "line_start": 1, "line_end": 1, "sha256": "d" * 64}]},
    ]
    for i in range(extra_units):
        clauses.append({"clause_id": f"FR-EX-{i}", "context_slug": "orders", "summary": f"Extra rule {i}", "source_unit_ids": [f"SU-EX-{i}"], "anchors": [{"file": "docs/orders.md", "line_start": 3 + i, "line_end": 3 + i, "sha256": "e" * 64}]})
    layout.path("canonical_ledger").write_text(json.dumps({"normative_clauses": clauses}), encoding="utf-8", newline="\n")
    record_page_lineage(root)


class TestDpCohere(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = ContractRepository(REPO_ROOT)

    def test_pairs_only_from_shared_ledger_ids_and_entities(self) -> None:
        """AC1: Code selects pairs ONLY from shared ledger ids or entity names; unrelated or ungrounded pairs are excluded."""
        ledger = {
            "entities": ["OrderAggregate", "InvoiceRecord"],
            "normative_clauses": [
                {"clause_id": "FR-0001", "context_slug": "orders", "summary": "Order rule"},
                {"clause_id": "FR-0002", "context_slug": "billing", "summary": "Invoice rule"},
                {"clause_id": "FR-0003", "context_slug": "shared", "summary": "Shared id rule"},
            ],
        }
        pages = {
            "architecture/a.md": _ten_section_page("Page A", ["OrderAggregate enforces FR-0001 and UNKNOWN-999 service."]),
            "architecture/b.md": _ten_section_page("Page B", ["API exposes OrderAggregate schema and FR-0003."]),
            "architecture/c.md": _ten_section_page("Page C", ["Billing tracks InvoiceRecord for FR-0002 and UNKNOWN-999 service."]),
            "architecture/d.md": _ten_section_page("Page D", ["Settlement references FR-0003 and service."]),
            "architecture/RUN-REPORT.md": "# Report\nOrderAggregate FR-0001 FR-0003\n",
        }
        pair_map = {(p["page_a"], p["page_b"]): p for p in stage4_dag.cohere_candidate_pairs(pages, ledger)}
        self.assertEqual(set(pair_map), {("architecture/a.md", "architecture/b.md"), ("architecture/b.md", "architecture/d.md")})
        self.assertEqual(pair_map[("architecture/a.md", "architecture/b.md")]["shared_ids"], ["OrderAggregate"])
        self.assertEqual(pair_map[("architecture/b.md", "architecture/d.md")]["shared_ids"], ["FR-0003"])
        self.assertNotIn(("architecture/a.md", "architecture/c.md"), pair_map)
        self.assertNotIn(("architecture/a.md", "architecture/d.md"), pair_map)

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{corrupt", encoding="utf-8")
            with self.assertRaises(SchemaError) as err:
                stage4_dag.load_ledger_cohere_tokens(bad)
            self.assertEqual(err.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_dp_cohere_jev_drift_finding_and_verify_dag_isolation(self) -> None:
        """AC1 + S21.4 + S12.1 #20: cassette drift finding names both pages; verify_dag stays offline unless opted in."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "cohere"
            ws.mkdir()
            secret = "PRIVATE_UNEXPORTED_FULL_PAGE_BODY_MARKER " + ("sk-" + "proj-" + "A" * 26 + "123456")
            pages = {
                "architecture/orders/entity.md": _ten_section_page("Order Entity", ["ENT-ORDER-01 defines order_id as UUIDv7.", secret]),
                "architecture/orders/api.md": _ten_section_page("Order API", ["ENT-ORDER-01 formats order_id as integer.", "Unrelated local detail."]),
                "architecture/billing/ledger.md": _ten_section_page("Billing Ledger", ["ENT-BILL-01 uses decimal cents."]),
            }
            ledger = {"entities": ["ENT-ORDER-01", "ENT-BILL-01"], "normative_clauses": []}
            _make_cohere_ws(ws, pages, ledger)

            pair = stage4_dag.cohere_candidate_pairs(pages, ledger)[0]
            subject = {"shared_ids": pair["shared_ids"], "page_a": {"path": pair["page_a"], "quotes": pair["quotes_a"]}, "page_b": {"path": pair["page_b"], "quotes": pair["quotes_b"]}}
            ordered = deterministic_option_order("DP-COHERE", ["coherent", "drift", "abstain"])
            self.assertEqual(ordered[-1], "abstain")
            key = cassette_question_key("DP-COHERE", subject, ordered)
            gw = UnifiedJevGateway(transport_call=CassetteJevTransport({key: {"choice": "drift", "confidence": 0.92, "rationale": "UUIDv7 vs integer"}}), rail_a=True, api_key="cassette")

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res = stage4_dag.evaluate_dp_cohere(ws, contracts_repo=self.repo, jev_gateway=gw)
            finding = res["findings"][0]
            self.assertEqual(res["counts"]["drift"], 1)
            self.assertEqual(finding["target_pages"], ["architecture/orders/api.md", "architecture/orders/entity.md"])
            self.assertIn("architecture/orders/api.md", finding["message"])
            self.assertIn("architecture/orders/entity.md", finding["message"])
            self.assertIn("ENT-ORDER-01", finding["message"])
            serialized = json.dumps(subject)
            self.assertNotIn("PRIVATE_UNEXPORTED_FULL_PAGE_BODY_MARKER", serialized)
            self.assertNotIn("sk-proj-", serialized)
            self.assertNotIn("Detail 5 for Order Entity", serialized)

            gw_empty = UnifiedJevGateway(transport_call=CassetteJevTransport({}), rail_a=True, api_key="cassette")
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                with self.assertRaises(CassetteMissError):
                    stage4_dag.evaluate_dp_cohere(ws, contracts_repo=self.repo, jev_gateway=gw_empty)

            # verify_dag stays offline/deterministic by default; include_cohere=True flags drift in violations/checks
            dag_ws = Path(tmp) / "dag_ws"
            dag_ws.mkdir()
            KeyProvider.reset()
            self.addCleanup(KeyProvider.reset)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(Path(tmp) / "keys")}):
                KeyProvider.install(RunKeyStore(dag_ws).durable_run_key())
                fc_dag = FrameCatalog(dag_ws, REPO_ROOT)
                prev_dag = app_ports.bind_ports(frame_catalog=fc_dag)
                try:
                    materialize_valid_pipeline_evidence(dag_ws, contracts_repo=self.repo, jev_gateway=UnifiedJevGateway(rail_a=False), frame_catalog=fc_dag, asset_resolver=AssetResolver(dag_ws, REPO_ROOT))
                finally:
                    if prev_dag.get("frame_catalog") is not None:
                        app_ports.bind_ports(frame_catalog=prev_dag["frame_catalog"])
                svc = Stage4VerificationService(dag_ws, contracts_repo=self.repo, gateway=UnifiedJevGateway(rail_a=False))
                offline = stage4_dag.verify_dag(svc)
                self.assertEqual(offline.status, "PASS")
                self.assertNotIn("DP-COHERE_coherence", offline.checks)

                def drift_batch(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
                    return {q["pair_id"]: {"choice": "drift", "confidence": 0.89, "rationale": "contradictory SLA"} for q in payload["questions"]}

                with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
                    cohere_rep = stage4_dag.verify_dag(svc, include_cohere=True, cohere_transport=drift_batch)
                self.assertEqual(cohere_rep.status, "FAIL")
                self.assertFalse(cohere_rep.checks["DP-COHERE_coherence"]["passed"])
                self.assertTrue(any(v.startswith("DP-COHERE ") for v in cohere_rep.violations))

    def test_dp_cohere_batching_budget_429_and_rail_b_consistency_auditor(self) -> None:
        """S21.4: batching <= 20, run budget -> budget, HTTP 429 Retry-After <= 10s -> http_4xx, Rail B drift finding."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            pages = {f"architecture/p{i}.md": _ten_section_page(f"Page {i}", [f"Implements FR-0001 for unit {i}."]) for i in range(8)}
            _make_cohere_ws(ws, pages, {"normative_clauses": [{"clause_id": "FR-0001", "context_slug": "orders", "summary": "Rule"}]})

            calls: list[dict[str, Any]] = []

            def batch_ok(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
                calls.append(payload)
                return {q["pair_id"]: {"choice": "coherent", "confidence": 0.90, "rationale": "aligned"} for q in payload["questions"]}

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res_batch = stage4_dag.evaluate_dp_cohere(ws, contracts_repo=self.repo, batch_transport=batch_ok)
            self.assertEqual([len(c["questions"]) for c in calls], [20, 8])
            self.assertEqual(res_batch["counts"]["coherent"], 28)

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res_budget = stage4_dag.evaluate_dp_cohere(ws, contracts_repo=self.repo, batch_transport=batch_ok, max_calls_per_run=1)
            self.assertEqual(res_budget["counts"]["rail_a_decided"], 20)
            self.assertEqual(res_budget["counts"]["rail_b_escalated"], 8)
            self.assertTrue(all(x["rail_fallback_reason"] == "budget" for x in res_budget["rail_b_queue"]))

            msg = email.message.Message()
            msg["Retry-After"] = "30"
            slept: list[float] = []
            attempts = {"n": 0}

            def batch_429(payload: dict[str, Any]) -> dict[str, Any]:
                attempts["n"] += 1
                raise urllib.error.HTTPError("https://api.typesafe.ai/v1/systemone", 429, "Rate limit", msg, None)

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res_429 = stage4_dag.evaluate_dp_cohere(ws, contracts_repo=self.repo, batch_transport=batch_429, max_calls_per_run=2, sleep_fn=slept.append)
            self.assertEqual(slept, [10.0, 10.0])
            self.assertEqual(attempts["n"], 4)
            self.assertTrue(all(x["rail_fallback_reason"] == "http_4xx" for x in res_429["rail_b_queue"]))

            first = res_429["rail_b_queue"][0]
            updated = stage4_dag.apply_cohere_rail_b_verdicts(res_429, {first["pair_id"]: {"choice": "drift", "rationale": "conflict"}})
            self.assertEqual(updated["counts"]["drift"], 1)
            self.assertIn(first["page_a"], updated["findings"][0]["message"])
            self.assertIn(first["page_b"], updated["findings"][0]["message"])


class TestDpImpact(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = ContractRepository(REPO_ROOT)

    def test_deleted_source_unit_is_breaking_by_rule_without_calling_jev(self) -> None:
        """S21.4: a deleted source unit is classified 'breaking' by rule and never sent to JEV."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            _make_impact_ws(ws)
            (ws / "docs" / "deleted.md").unlink()
            drift = detect_drift(ws)
            calls: list[dict[str, Any]] = []
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                report = impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, batch_transport=lambda p: (calls.append(p), {})[1])
            self.assertEqual(calls, [])
            item = report["unit_classifications"][0]
            self.assertEqual((item["unit_id"], item["page"], item["classification"], item["classified_by"]), ("FR-DEL-1", "architecture/orders/api.md", "breaking", "rule"))
            self.assertIn("architecture/orders/api.md", report["pages"])
            self.assertIn("architecture/orders/downstream.md", report["pages"])
            self.assertNotIn("architecture/billing/invoice.md", report["pages"])
            self.assertNotIn("architecture/billing/overview.md", report["pages"])

    def test_impact_never_widens_beyond_lineage(self) -> None:
        """AC2: DP-IMPACT candidate pairs and reopened pages never widen beyond citing pages and their lineage dependents."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            _make_impact_ws(ws)
            (ws / "docs" / "orders.md").write_text("Orders MUST reserve stock with TTL.\nOrders MUST emit OrderCreated v2.\n", encoding="utf-8")
            drift = detect_drift(ws)
            seen_pairs: list[tuple[str, str]] = []

            def transport(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
                answers = {q["question_id"]: {"choice": "local" if q["unit_id"] == "FR-ORD-1" else "none", "confidence": 0.91, "rationale": "ok"} for q in payload["questions"]}
                seen_pairs.extend((q["unit_id"], q["citing_page"]) for q in payload["questions"])
                answers["ROGUE::architecture/billing/invoice.md"] = {"choice": "breaking", "confidence": 0.99, "rationale": "rogue"}
                return answers

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                report = impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, batch_transport=transport)
            self.assertEqual(sorted(seen_pairs), [("FR-ORD-1", "architecture/orders/api.md"), ("FR-ORD-2", "architecture/orders/events.md")])
            self.assertEqual(report["pages"], ["architecture/orders/api.md"])
            self.assertEqual(sorted(report["all_citing_pages"]), ["architecture/orders/api.md", "architecture/orders/downstream.md", "architecture/orders/events.md"])
            self.assertNotIn("architecture/billing/invoice.md", report["pages"])

    def test_dp_impact_batching_budget_429_redaction_abstain_and_rail_b(self) -> None:
        """S21.4 + S12.1 #20: <=20 batching, budget escalation, 429 retry cap, quote redaction, and abstain/Rail B fail-closed."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            _make_impact_ws(ws, extra_units=23)  # 25 non-deleted pairs -> [20, 5]
            orders_text = (ws / "docs" / "orders.md").read_text(encoding="utf-8")
            (ws / "docs" / "orders.md").write_text(orders_text + "\nUpdated tolerance.\n", encoding="utf-8")
            (ws / "architecture" / "orders" / "api.md").write_text(
                (ws / "architecture" / "orders" / "api.md").read_text(encoding="utf-8") + "\nSecret " + ("sk-" + "proj-" + "A" * 26 + "123456") + "\n",
                encoding="utf-8",
            )
            drift = detect_drift(ws)

            calls: list[dict[str, Any]] = []

            def batch_none(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
                calls.append(payload)
                return {q["question_id"]: {"choice": "none", "confidence": 0.90, "rationale": "ok"} for q in payload["questions"]}

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res_batch = impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, batch_transport=batch_none)
            self.assertEqual([len(c["questions"]) for c in calls], [20, 5])
            self.assertNotIn("sk-proj-", json.dumps(calls))
            self.assertEqual(res_batch["pages"], [])

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res_budget = impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, batch_transport=batch_none, max_calls_per_run=1)
            self.assertEqual(res_budget["counts"]["rail_a_decided"], 20)
            self.assertEqual(res_budget["counts"]["rail_b_escalated"], 5)
            self.assertTrue(all(x["rail_fallback_reason"] == "budget" for x in res_budget["rail_b_queue"]))

            # Abstain/Rail B promotion to breaking cascades to dependent downstream.md and recomputes subject_digest
            rb_target = res_budget["rail_b_queue"][0]["question_id"]
            promoted = impact_mod.apply_impact_rail_b_verdicts(ws, res_budget, {rb_target: {"choice": "breaking", "rationale": "schema break"}})
            self.assertIn("architecture/orders/api.md", promoted["pages"])
            self.assertIn("architecture/orders/downstream.md", promoted["pages"])
            self.assertNotEqual(promoted["subject_digest"], res_budget["subject_digest"])

            msg = email.message.Message()
            msg["Retry-After"] = "25"
            slept: list[float] = []

            def batch_429(_: dict[str, Any]) -> dict[str, Any]:
                raise urllib.error.HTTPError("https://api.typesafe.ai/v1/systemone", 429, "Rate limit", msg, None)

            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                res_429 = impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, batch_transport=batch_429, max_calls_per_run=2, sleep_fn=slept.append)
            self.assertEqual(slept, [10.0, 10.0])
            self.assertTrue(all(x["rail_fallback_reason"] == "http_4xx" for x in res_429["rail_b_queue"]))

            gw_empty = UnifiedJevGateway(transport_call=CassetteJevTransport({}), rail_a=True, api_key="cassette")
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                with self.assertRaises(CassetteMissError):
                    impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, jev_gateway=gw_empty)

    def test_s086_step1a_selection_reopen_listed_all_citing_and_not_now(self) -> None:
        """AC4 + S08.6 step 1a: SELECTION shows folder view + classifier and routes reopen_listed, reopen_all_citing, not_now."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws_selection"
            ws.mkdir()
            _make_impact_ws(ws)
            (ws / "docs" / "deleted.md").unlink()
            (ws / "docs" / "orders.md").write_text("Orders MUST reserve stock carefully.\nOrders MUST emit OrderCreated v2.\n", encoding="utf-8")
            drift = detect_drift(ws)

            ordered_opts = deterministic_option_order("DP-IMPACT", ["breaking", "local", "none", "abstain"])
            self.assertEqual(ordered_opts[-1], "abstain")
            cassette_entries: dict[str, dict[str, Any]] = {}
            for u in impact_mod.changed_units_for_drift(ws, drift):
                if u["deleted"]:
                    continue
                for p in u["citing_pages"]:
                    subj = {"unit_id": u["unit_id"], "source_file": u["source_file"], "change_kind": u["change_kind"], "unit_quote": u["unit_quote"], "citing_page": p, "page_quote": u["page_quotes"][p]}
                    choice = "local" if u["unit_id"] == "FR-ORD-1" else "none"
                    cassette_entries[cassette_question_key("DP-IMPACT", subj, ordered_opts)] = {"choice": choice, "confidence": 0.91, "rationale": f"classified {choice}"}
            gw = UnifiedJevGateway(transport_call=CassetteJevTransport(cassette_entries), rail_a=True, api_key="cassette")
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                impact_report = impact_mod.evaluate_dp_impact(ws, drift, contracts_repo=self.repo, jev_gateway=gw)

            sel = impact_mod.open_impact_selection(ws, impact_report, run_id="run-e2e", state_version=1)
            req = sel["request"]
            self.assertEqual((req["type"], req["subject_kind"], req["subject_digest"]), ("SELECTION", "operation", impact_report["subject_digest"]))
            self.assertFalse(req["select_many"])
            self.assertFalse(req["allow_text"])
            self.assertEqual([o["option_id"] for o in req["options"]], ["reopen_listed", "reopen_all_citing", "not_now"])
            orders_folder = sel["by_folder"]["architecture/orders"]
            self.assertEqual({e["page"]: e["classified_by"] for e in orders_folder["reopen"]}, {"architecture/orders/api.md": "rule", "architecture/orders/downstream.md": "rule"})
            self.assertEqual({e["page"]: e["classified_by"] for e in orders_folder["keep"]}, {"architecture/orders/events.md": "jev"})

            not_now_res = impact_mod.resolve_impact_selection(ws, drift, impact_report, "not_now", request_id=req["request_id"], state_version=1)
            self.assertEqual((not_now_res["status"], not_now_res["reopened"], not_now_res["receipt_status"]), ("DEFERRED", [], "STALE"))
            self.assertEqual(pending_pages(ws), [])

            with self.assertRaises(PipelineError) as bad_opt:
                impact_mod.resolve_impact_selection(ws, drift, impact_report, "bogus_option")
            self.assertEqual(bad_opt.exception.code, "ERR-INTERACTION-OPTION-UNKNOWN")

            stale_sel = impact_mod.open_impact_selection(ws, impact_report, run_id="run-e2e", state_version=2)
            with self.assertRaises(PipelineError) as stale_err:
                impact_mod.resolve_impact_selection(ws, drift, {**impact_report, "subject_digest": "0" * 64}, "reopen_listed", request_id=stale_sel["request"]["request_id"], state_version=2)
            self.assertEqual(stale_err.exception.code, "ERR-INTERACTION-STALE")

            sel2 = impact_mod.open_impact_selection(ws, impact_report, run_id="run-e2e", state_version=2)
            listed_res = impact_mod.resolve_impact_selection(ws, drift, impact_report, "reopen_listed", request_id=sel2["request"]["request_id"], state_version=2)
            self.assertEqual(listed_res["reopened"], ["architecture/orders/api.md", "architecture/orders/downstream.md"])
            self.assertNotIn("architecture/orders/events.md", listed_res["reopened"])
            self.assertNotIn("architecture/billing/invoice.md", listed_res["reopened"])

            sel3 = impact_mod.open_impact_selection(ws, impact_report, run_id="run-e2e", state_version=3)
            all_res = impact_mod.resolve_impact_selection(ws, drift, impact_report, "reopen_all_citing", request_id=sel3["request"]["request_id"], state_version=3)
            self.assertEqual(all_res["reopened"], ["architecture/orders/api.md", "architecture/orders/downstream.md", "architecture/orders/events.md"])
            self.assertNotIn("architecture/billing/invoice.md", all_res["reopened"])
            self.assertNotIn("architecture/billing/overview.md", all_res["reopened"])

            # Verify signed completion receipt becomes STALE on source drift and stays STALE under not_now
            ws_r = base / "ws_receipt"
            ws_r.mkdir()
            KeyProvider.reset()
            self.addCleanup(KeyProvider.reset)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(base / "keys")}):
                KeyProvider.install(RunKeyStore(ws_r).durable_run_key())
                gw_b = UnifiedJevGateway(rail_a=False)
                fc = FrameCatalog(ws_r, REPO_ROOT)
                prev_ports = app_ports.bind_ports(frame_catalog=fc)
                try:
                    materialize_valid_pipeline_evidence(ws_r, contracts_repo=self.repo, jev_gateway=gw_b, frame_catalog=fc, asset_resolver=AssetResolver(ws_r, REPO_ROOT))
                finally:
                    if prev_ports.get("frame_catalog") is not None:
                        app_ports.bind_ports(frame_catalog=prev_ports["frame_catalog"])
                pass_critic(ws_r, self.repo)
                svc = Stage4VerificationService(ws_r, contracts_repo=self.repo, gateway=gw_b)
                svc.finalize_and_sign_receipt("run-e2e")
                self.assertEqual(svc.verify_completion_receipt()["verdict"], "VERIFIED")
                (ws_r / "requirements" / "core-system-brief.md").write_text("# Changed Brief\nCore authentication changed.\n", encoding="utf-8")
                r_drift = detect_drift(ws_r)
                r_report = impact_mod.evaluate_dp_impact(ws_r, r_drift, contracts_repo=self.repo, jev_gateway=gw_b)
                r_sel = impact_mod.open_impact_selection(ws_r, r_report, run_id="run-e2e", state_version=1)
                r_defer = impact_mod.resolve_impact_selection(ws_r, r_drift, r_report, "not_now", request_id=r_sel["request"]["request_id"], state_version=1)
                self.assertEqual((r_defer["status"], r_defer["receipt_status"], pending_pages(ws_r)), ("DEFERRED", "STALE", []))
                self.assertEqual(svc.verify_completion_receipt()["verdict"], "STALE")


if __name__ == "__main__":
    unittest.main()
