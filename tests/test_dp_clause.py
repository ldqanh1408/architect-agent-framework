"""P06-45 tests: DP-CLAUSE prose classification, JEV batching, and Stage 2 clause allocation (SPEC_21 S21.4, SPEC_14 S14.5, SPEC_03 S03.1)."""

from __future__ import annotations

import email.message
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import Any

from architect_framework.application.stages.stage1_anchors import anchored_clauses, structural_clauses
from architect_framework.application.stages.stage1_coverage import (
    CLAUSE_CATEGORIES,
    DP_CLAUSE_ID,
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    apply_rail_b_verdicts,
    classify_clauses_dp_clause,
    is_parser_typed_clause,
    load_dp_clause_contract,
)
from architect_framework.application.stages.stage1_units import SourceUnit, SuPartitioner
from architect_framework.application.stages.stage2_allocation import load_plan_allocation, write_plan_allocation
from architect_framework.application.stages.stage2_clause_alloc import (
    ASYNC_API_FORMS,
    CATEGORY_PAGE_CLASSES,
    MAX_ITEMS_PER_PAGE,
    allocate_clauses_to_plan,
    allocation_preview_summary,
    page_accepts_category,
    replication_cap_for,
)
from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
from architect_framework.application.stages.stage2_tree import PlannedNode, TreePreview
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.contracts.repository import ContractRepository

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_prose_clause(cid: str, text: str, *, ctx: str = "billing", line: int = 1) -> dict[str, Any]:
    return {
        "clause_id": cid,
        "context_slug": ctx,
        "summary": text,
        "source_unit_ids": [f"SU-{line:05d}"],
        "anchors": [{"file": "docs/spec.md", "line_start": line, "line_end": line, "sha256": f"sha-{cid}"}],
    }


def _make_node(
    path: str,
    page_class: str,
    *,
    context: str = "billing",
    owner: str = "backend-architect",
    wave: int = 4,
    form: str | None = None,
) -> dict[str, Any]:
    node: dict[str, Any] = {
        "path": path,
        "owner_skill": owner,
        "page_class": page_class,
        "obligation": "M",
        "kind": "domain",
        "wave": wave,
        "template": f"output-template-{page_class.replace('_', '-')}.md",
        "inputs": ["workspace", "output_root"],
        "context": context,
        "module": context,
        "source": "frame",
    }
    if form is not None:
        node["form"] = form
    return node


def _batch_responder(mapping: dict[str, tuple[str, float]]):
    calls: list[dict[str, Any]] = []

    def transport(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
        calls.append(payload)
        answers: dict[str, dict[str, Any]] = {}
        for q in payload["questions"]:
            cid = q["clause_id"]
            choice, conf = mapping.get(cid, ("functional", 0.91))
            answers[cid] = {"choice": choice, "confidence": conf, "rationale": f"matched {choice}"}
        return answers

    return transport, calls


class TestDpClauseContract(unittest.TestCase):
    def test_dp_clause_contract_loads_and_matches_schema(self) -> None:
        repo = ContractRepository(REPO_ROOT)
        contract = load_dp_clause_contract(repo)
        self.assertEqual(contract["decision_point_id"], DP_CLAUSE_ID)
        option_keys = [opt["key"] for opt in contract["options"]]
        self.assertEqual(option_keys, [*CLAUSE_CATEGORIES, "abstain"])
        self.assertEqual(contract["abstain_option"], "abstain")
        self.assertGreater(float(contract["min_confidence"]), 0.0)
        self.assertLessEqual(float(contract["min_confidence"]), 1.0)
        self.assertEqual(repo.validate("dp/DP-CLAUSE.yml"), [])

    def test_load_dp_clause_contract_fails_closed_on_missing_option(self) -> None:
        class _BadRepo:
            def load_file(self, rel_path: str) -> dict[str, Any]:
                return {
                    "decision_point_id": DP_CLAUSE_ID,
                    "min_confidence": 0.6,
                    "abstain_option": "abstain",
                    "options": [{"key": "functional"}, {"key": "abstain"}],
                }

        with self.assertRaises(PipelineError) as ctx:
            load_dp_clause_contract(_BadRepo())
        self.assertEqual(ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")


class TestDpClauseClassification(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = ContractRepository(REPO_ROOT)

    def test_typed_units_bypass_jev_completely(self) -> None:
        """AC1: parser-typed units (table rows, diagram nodes/edges, schema items) NEVER reach JEV."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "db").mkdir()

            md_text = (
                "# Use Cases\n\n"
                "| ID | Action |\n"
                "| --- | --- |\n"
                "| UC-01 | The billing service SHALL issue an invoice |\n"
                "| UC-02 | The ledger SHALL record payment |\n\n"
                "```mermaid\n"
                "flowchart LR\n"
                "  API[Gateway] --> DB[OrdersDB]\n"
                "```\n"
            )
            sql_text = "CREATE TABLE invoices (\n  id UUID PRIMARY KEY,\n  amount_cents INT NOT NULL\n);\n"
            (root / "docs" / "req.md").write_text(md_text, encoding="utf-8")
            (root / "db" / "schema.sql").write_text(sql_text, encoding="utf-8")

            partitioner = SuPartitioner(root, self.repo)
            units: list[SourceUnit] = []
            units.extend(partitioner.partition_document("docs/req.md", md_text, "tier1_authority", start_index=1))
            units.extend(
                partitioner.partition_document("db/schema.sql", sql_text, "tier2_implementation", start_index=len(units) + 1)
            )

            unanchored: list[dict[str, Any]] = []
            table_clauses, counter = anchored_clauses(
                root, "billing", units, 1, unanchored, table_classes={"docs/req.md#L3": "use_case"}
            )
            struct_clauses, counter = structural_clauses(root, "billing", units, counter, unanchored)
            diagram_clauses = [
                {
                    "clause_id": f"DG-{idx:04d}",
                    "context_slug": "billing",
                    "summary": str(item["name"]),
                    "source_unit_ids": [u.unit_id],
                    "anchors": [
                        {
                            "file": item["file"],
                            "line_start": item["line_start"],
                            "line_end": item["line_end"],
                            "sha256": item["sha256"],
                        }
                    ],
                }
                for u in units
                for idx, item in enumerate(u.structure, start=1)
                if item.get("kind") in ("diagram_node", "diagram_edge")
            ]
            all_typed = [*table_clauses, *struct_clauses, *diagram_clauses]
            self.assertGreaterEqual(len(table_clauses), 2)
            self.assertGreaterEqual(len(struct_clauses), 1)
            self.assertGreaterEqual(len(diagram_clauses), 3)

            struct_kinds = {c.get("fact_kind") for c in struct_clauses}
            diag_kinds = {
                item.get("kind")
                for u in units
                for item in u.structure
                if item.get("kind") in ("diagram_node", "diagram_edge")
            }
            self.assertEqual(diag_kinds, {"diagram_node", "diagram_edge"})
            self.assertIn("table", struct_kinds)

            transport, calls = _batch_responder({})
            result = classify_clauses_dp_clause(
                all_typed,
                units,
                wave="stage1",
                contracts_repo=self.repo,
                batch_transport=transport,
            )

            self.assertEqual(calls, [], "Parser-typed units must NEVER invoke JEV")
            self.assertEqual(result["jev_calls_made"], 0)
            self.assertEqual(result["jev_requests"], [])
            self.assertEqual(len(result["typed_bypassed"]), len(all_typed))
            self.assertEqual(result["counts"]["parser_typed"], len(all_typed))
            self.assertEqual(result["counts"]["rail_a_decided"], 0)
            for c in result["clauses"]:
                self.assertEqual(c["category_source"], "parser")
                self.assertEqual(c["rail"], "deterministic")
                self.assertIn(c["category"], CLAUSE_CATEGORIES)
            by_kind = {c.get("fact_kind"): c["category"] for c in result["clauses"] if c.get("fact_kind")}
            self.assertEqual(by_kind["table"], "data")
            by_summary = {c["summary"]: c["category"] for c in result["clauses"]}
            self.assertTrue(any(cat == "integration_event" for s, cat in by_summary.items() if "->" in s))

    def test_mixed_markdown_table_rows_bypass_while_prose_hits_jev(self) -> None:
        """AC1 + S12.1 #20: table rows bypass JEV while prose clauses in the same file reach JEV with quote-only payload."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            secret_page_body = "Background prose context that stays local and is never shipped as a full page body.\n" * 4
            md_text = (
                "# Billing Rules\n"
                "The checkout service SHALL maintain p99 latency under 150ms.\n\n"
                f"{secret_page_body}\n"
                "| ID | Requirement |\n"
                "| --- | --- |\n"
                "| R-1 | Payments SHALL be stored in ledger_entries |\n\n"
                "The architecture team MUST choose PostgreSQL over MongoDB for ACID transactions.\n"
            )
            (root / "docs" / "billing.md").write_text(md_text, encoding="utf-8")

            partitioner = SuPartitioner(root, self.repo)
            units = partitioner.partition_document("docs/billing.md", md_text, "tier1_authority", start_index=1)
            unanchored: list[dict[str, Any]] = []
            clauses, _ = anchored_clauses(root, "billing", units, 1, unanchored)
            self.assertEqual(len(clauses), 3)

            unit_map = {u.unit_id: u for u in units}
            typed_flags = [is_parser_typed_clause(c, unit_map) for c in clauses]
            self.assertEqual(typed_flags, [False, True, False])

            transport, calls = _batch_responder(
                {
                    clauses[0]["clause_id"]: ("quality", 0.93),
                    clauses[2]["clause_id"]: ("decision", 0.88),
                }
            )
            result = classify_clauses_dp_clause(
                clauses,
                units,
                wave="w1",
                contracts_repo=self.repo,
                batch_transport=transport,
            )

            self.assertEqual(len(calls), 1)
            sent_ids = [q["clause_id"] for q in calls[0]["questions"]]
            self.assertEqual(sent_ids, [clauses[0]["clause_id"], clauses[2]["clause_id"]])
            self.assertNotIn(clauses[1]["clause_id"], sent_ids)
            self.assertEqual(result["typed_bypassed"], [clauses[1]["clause_id"]])

            serialized_req = json.dumps(calls[0])
            self.assertNotIn("Background prose context that stays local", serialized_req)
            for q in calls[0]["questions"]:
                self.assertEqual(set(q.keys()), {"clause_id", "question", "options", "quote", "anchor"})

            by_id = {c["clause_id"]: c for c in result["clauses"]}
            self.assertEqual(by_id[clauses[0]["clause_id"]]["category"], "quality")
            self.assertEqual(by_id[clauses[0]["clause_id"]]["rail"], "rail_a")
            self.assertEqual(by_id[clauses[1]["clause_id"]]["category_source"], "parser")
            self.assertEqual(by_id[clauses[2]["clause_id"]]["category"], "decision")

    def test_one_request_per_wave_within_max_questions_and_chunking(self) -> None:
        """AC2: one request per wave per DP within max_jev_questions_per_request (20), chunked cleanly when > cap."""
        prose_12 = [_make_prose_clause(f"FR-{i:04d}", f"Service SHALL process order {i}.", line=i) for i in range(1, 13)]
        transport_1, calls_1 = _batch_responder({})
        res_1 = classify_clauses_dp_clause(
            prose_12,
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=transport_1,
        )
        self.assertEqual(len(calls_1), 1)
        self.assertEqual(res_1["jev_calls_made"], 1)
        self.assertEqual(calls_1[0]["dp_id"], DP_CLAUSE_ID)
        self.assertEqual(calls_1[0]["wave"], "w1")
        self.assertEqual(len(calls_1[0]["questions"]), 12)
        self.assertLessEqual(len(calls_1[0]["questions"]), MAX_JEV_QUESTIONS_PER_REQUEST)

        prose_45 = [_make_prose_clause(f"FR-{i:04d}", f"Service SHALL enforce rule {i}.", line=i) for i in range(1, 46)]
        transport_2, calls_2 = _batch_responder({})
        res_2 = classify_clauses_dp_clause(
            prose_45,
            wave="w2",
            contracts_repo=self.repo,
            batch_transport=transport_2,
        )
        self.assertEqual(len(calls_2), 3)
        self.assertEqual([len(c["questions"]) for c in calls_2], [20, 20, 5])
        self.assertTrue(all(c["wave"] == "w2" and c["dp_id"] == DP_CLAUSE_ID for c in calls_2))
        self.assertEqual(res_2["counts"]["rail_a_decided"], 45)

        transport_3, calls_3 = _batch_responder({})
        classify_clauses_dp_clause(
            prose_12,
            wave="w3",
            contracts_repo=self.repo,
            batch_transport=transport_3,
            max_questions_per_request=5,
        )
        self.assertEqual([len(c["questions"]) for c in calls_3], [5, 5, 2])

        with self.assertRaises(ValueError):
            classify_clauses_dp_clause(prose_12, contracts_repo=self.repo, max_questions_per_request=0)
        with self.assertRaises(ValueError):
            classify_clauses_dp_clause(prose_12, contracts_repo=self.repo, max_questions_per_request=True)  # type: ignore[arg-type]

    def test_run_call_budget_and_abstain_escalate_to_rail_b(self) -> None:
        """AC2 + S21.4: abstain, low confidence, malformed responses, and run budget exhaustion route to Rail B."""
        clauses = [
            _make_prose_clause("FR-0001", "Order total MUST equal sum of line items.", line=1),
            _make_prose_clause("FR-0002", "System SHOULD emit OrderPlaced event on checkout.", line=2),
            _make_prose_clause("FR-0003", "Ambiguous statement SHALL be handled.", line=3),
            _make_prose_clause("FR-0004", "Low confidence clause MAY apply.", line=4),
            _make_prose_clause("FR-0005", "Invalid choice test clause SHALL fail closed.", line=5),
        ]
        transport, calls = _batch_responder(
            {
                "FR-0001": ("invariant", 0.92),
                "FR-0002": ("integration/event", 0.85),
                "FR-0003": ("abstain", 0.95),
                "FR-0004": ("quality", 0.42),
                "FR-0005": ("invented_category", 0.99),
            }
        )
        res = classify_clauses_dp_clause(
            clauses,
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=transport,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(res["counts"]["rail_a_decided"], 2)
        self.assertEqual(res["counts"]["rail_b_escalated"], 3)

        rb = {item["clause_id"]: item for item in res["rail_b_queue"]}
        self.assertEqual(set(rb), {"FR-0003", "FR-0004", "FR-0005"})
        self.assertEqual(rb["FR-0003"]["rail_fallback_reason"], "abstain")
        self.assertEqual(rb["FR-0004"]["rail_fallback_reason"], "abstain")
        self.assertEqual(rb["FR-0005"]["rail_fallback_reason"], "malformed")

        resolved = apply_rail_b_verdicts(
            res,
            {"FR-0003": "functional", "FR-0004": "quality", "FR-0005": "decision"},
        )
        self.assertEqual(resolved["rail_b_queue"], [])
        by_id = {c["clause_id"]: c for c in resolved["clauses"]}
        self.assertEqual(by_id["FR-0003"]["category"], "functional")
        self.assertEqual(by_id["FR-0003"]["rail"], "rail_b")
        self.assertEqual(by_id["FR-0004"]["category"], "quality")
        self.assertEqual(by_id["FR-0005"]["category"], "decision")

        with self.assertRaises(ValueError):
            apply_rail_b_verdicts(res, {"FR-0003": "bogus_category"})

        clauses_25 = [_make_prose_clause(f"FR-{i:04d}", f"Rule {i} SHALL hold.", line=i) for i in range(1, 26)]
        t_budget, calls_budget = _batch_responder({})
        res_budget = classify_clauses_dp_clause(
            clauses_25,
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=t_budget,
            max_calls_per_run=1,
        )
        self.assertEqual(len(calls_budget), 1)
        self.assertEqual(res_budget["jev_calls_made"], 1)
        self.assertEqual(res_budget["counts"]["rail_a_decided"], 20)
        self.assertEqual(res_budget["counts"]["rail_b_escalated"], 5)
        self.assertTrue(all(x["rail_fallback_reason"] == "budget" for x in res_budget["rail_b_queue"]))
        self.assertGreater(MAX_JEV_CALLS_PER_RUN, 1)

        # S21.4 HTTP 429: retry once with Retry-After capped at 10s, then fall back with http_4xx
        class _RateLimitedError(RuntimeError):
            code = 429
            retry_after = 30

        slept: list[float] = []
        attempts = {"n": 0}

        def _always_429(payload: dict[str, Any]) -> dict[str, Any]:
            attempts["n"] += 1
            raise _RateLimitedError("ERR-JEV-HTTP-429: rate limited")

        res_429 = classify_clauses_dp_clause(
            clauses[:2],
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=_always_429,
            sleep_fn=slept.append,
        )
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(slept, [10.0])
        self.assertEqual(len(res_429["rail_b_queue"]), 2)
        self.assertTrue(all(x["rail_fallback_reason"] == "http_4xx" for x in res_429["rail_b_queue"]))

        # OpenAPI / schema parser-typed items bypass JEV directly
        schema_clauses = [
            {"clause_id": "SC-1", "kind": "structural", "fact_kind": "schema", "summary": "Order schema"},
            {"clause_id": "SC-2", "kind": "structural", "fact_kind": "webhooks", "summary": "order.paid webhook"},
            {"clause_id": "SC-3", "kind": "structural", "fact_kind": "security_scheme", "summary": "bearerAuth"},
        ]
        t_schema, calls_schema = _batch_responder({})
        res_schema = classify_clauses_dp_clause(
            schema_clauses,
            wave="stage1",
            contracts_repo=self.repo,
            batch_transport=t_schema,
        )
        self.assertEqual(calls_schema, [])
        self.assertEqual(
            {c["clause_id"]: c["category"] for c in res_schema["clauses"]},
            {"SC-1": "data", "SC-2": "integration_event", "SC-3": "quality"},
        )

    def test_http429_stdlib_retry_after_and_zero_header(self) -> None:
        """F1 + S21.4: stdlib urllib.error.HTTPError Retry-After and 0-second headers are honored cleanly."""
        clause = _make_prose_clause("FR-429", "Gateway SHALL enforce rate limits.", line=1)

        msg = email.message.Message()
        msg["Retry-After"] = "7"
        slept_stdlib: list[float] = []
        attempts = {"n": 0}

        def _stdlib_429(payload: dict[str, Any]) -> dict[str, Any]:
            attempts["n"] += 1
            raise urllib.error.HTTPError("https://jev.example/v1", 429, "Too Many Requests", msg, None)

        res_stdlib = classify_clauses_dp_clause(
            [clause],
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=_stdlib_429,
            sleep_fn=slept_stdlib.append,
        )
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(slept_stdlib, [7.0])
        self.assertEqual(res_stdlib["rail_b_queue"][0]["rail_fallback_reason"], "http_4xx")

        for headers, expected_sleep in (
            ({"Retry-After": 0}, 0.0),
            ({"retry-after": "0"}, 0.0),
            ({"RETRY-AFTER": "4.5"}, 4.5),
            ({"Retry-After": -3}, 0.0),
            ({"Retry-After": 99}, 10.0),
            ({"Retry-After": True}, 1.0),
            ({"Retry-After": "nan"}, 1.0),
            ({"Retry-After": "inf"}, 1.0),
            ({"Retry-After": "invalid"}, 1.0),
        ):
            slept_case: list[float] = []

            class _Hdr429(RuntimeError):
                code = 429

            def _raise_hdr(payload: dict[str, Any], hdrs: dict[str, Any] = headers) -> dict[str, Any]:
                err = _Hdr429("HTTP-429")
                err.headers = hdrs  # type: ignore[attr-defined]
                raise err

            classify_clauses_dp_clause(
                [clause],
                wave="w1",
                contracts_repo=self.repo,
                batch_transport=_raise_hdr,
                sleep_fn=slept_case.append,
            )
            self.assertEqual(slept_case, [expected_sleep], f"headers={headers!r}")

    def test_non_finite_and_out_of_range_confidence_fail_closed(self) -> None:
        """F2 + T10: non-finite (inf/nan) and out-of-range (>1.0, <0.0) confidences escalate as malformed."""
        clauses = [
            _make_prose_clause("FR-INF", "Service SHALL handle inf.", line=1),
            _make_prose_clause("FR-NAN", "Service SHALL handle nan.", line=2),
            _make_prose_clause("FR-BIG", "Service SHALL handle big.", line=3),
            _make_prose_clause("FR-NEG", "Service SHALL handle neg.", line=4),
            _make_prose_clause("FR-OK", "Service SHALL keep invariant.", line=5),
        ]
        transport, _ = _batch_responder(
            {
                "FR-INF": ("quality", float("inf")),
                "FR-NAN": ("data", float("nan")),
                "FR-BIG": ("data", 5.0),
                "FR-NEG": ("functional", -0.5),
                "FR-OK": ("invariant", 0.75),
            }
        )
        res = classify_clauses_dp_clause(
            clauses,
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=transport,
        )
        by_id = {c["clause_id"]: c for c in res["clauses"]}
        for bad_id in ("FR-INF", "FR-NAN", "FR-BIG", "FR-NEG"):
            self.assertEqual(by_id[bad_id]["rail"], "rail_b", bad_id)
            self.assertEqual(by_id[bad_id]["category"], "abstain", bad_id)
            self.assertTrue(by_id[bad_id]["needs_rail_b"], bad_id)
            self.assertEqual(by_id[bad_id]["rail_fallback_reason"], "malformed", bad_id)
        self.assertEqual(by_id["FR-OK"]["rail"], "rail_a")
        self.assertEqual(by_id["FR-OK"]["category"], "invariant")
        self.assertEqual(res["counts"]["rail_a_decided"], 1)
        self.assertEqual(res["counts"]["rail_b_escalated"], 4)

    def test_outbound_jev_quote_redacts_secrets(self) -> None:
        """F3 + S21.4 + S12.1 #20: secrets in prose clauses are redacted before leaving the machine."""
        aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
        gh_tok = "ghp_" + "1234567890abcdefghijklmnopqrstuvwxyz1234"
        clauses = [
            _make_prose_clause("FR-SEC-1", f"Service MUST rotate {aws_key} daily.", line=1),
            _make_prose_clause("FR-SEC-2", f"Worker SHALL not log {gh_tok} anywhere.", line=2),
        ]
        transport, calls = _batch_responder(
            {"FR-SEC-1": ("quality", 0.9), "FR-SEC-2": ("quality", 0.9)}
        )
        classify_clauses_dp_clause(
            clauses,
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=transport,
        )
        self.assertEqual(len(calls), 1)
        serialized = json.dumps(calls[0])
        self.assertNotIn(aws_key, serialized)
        self.assertNotIn(gh_tok, serialized)
        quotes = [q["quote"] for q in calls[0]["questions"]]
        self.assertTrue(all("[REDACTED]" in q for q in quotes))

    def test_cross_file_and_empty_anchor_prose_do_not_bypass_jev(self) -> None:
        """F4 + S21.4 + T10: cross-file line collisions and empty-anchor prose never falsely bypass JEV."""
        units = [
            {
                "unit_id": "SU-MD",
                "source_path": "docs/req.md",
                "structure": [],
            },
            {
                "unit_id": "SU-SQL",
                "source_path": "db/schema.sql",
                "structure": [
                    {"kind": "table", "file": "db/schema.sql", "line_start": 1, "line_end": 4, "name": "invoices"}
                ],
            },
            {
                "unit_id": "SU-TBL",
                "source_path": "docs/spec.md",
                "structure": [
                    {"kind": "table_row", "file": "docs/spec.md", "line_start": 5, "line_end": 5, "name": "R-1"}
                ],
            },
        ]
        unit_map = {u["unit_id"]: u for u in units}
        cross_file_prose = {
            "clause_id": "FR-CROSS",
            "context_slug": "billing",
            "summary": "Checkout SHALL complete within 200ms.",
            "source_unit_ids": ["SU-MD", "SU-SQL"],
            "anchors": [{"file": "docs/req.md", "line_start": 2, "line_end": 2}],
        }
        empty_anchor_prose = {
            "clause_id": "FR-EMPTY",
            "context_slug": "billing",
            "summary": "Billing MUST audit refunds.",
            "source_unit_ids": ["SU-TBL"],
            "anchors": [],
        }
        same_file_win_sep = {
            "clause_id": "SQL-WIN",
            "context_slug": "billing",
            "summary": "invoices",
            "source_unit_ids": ["SU-SQL"],
            "anchors": [{"file": r"db\schema.sql", "line_start": 2, "line_end": 2}],
        }
        self.assertFalse(is_parser_typed_clause(cross_file_prose, unit_map))
        self.assertFalse(is_parser_typed_clause(empty_anchor_prose, unit_map))
        self.assertTrue(is_parser_typed_clause(same_file_win_sep, unit_map))

        transport, calls = _batch_responder({"FR-CROSS": ("quality", 0.9), "FR-EMPTY": ("invariant", 0.88)})
        res = classify_clauses_dp_clause(
            [cross_file_prose, empty_anchor_prose, same_file_win_sep],
            units,
            wave="w1",
            contracts_repo=self.repo,
            batch_transport=transport,
        )
        self.assertEqual(res["typed_bypassed"], ["SQL-WIN"])
        self.assertEqual(len(calls), 1)
        self.assertEqual([q["clause_id"] for q in calls[0]["questions"]], ["FR-CROSS", "FR-EMPTY"])

    def test_clause_mapping_validation_stripped_id_and_gateway_modes(self) -> None:
        """F6 + F7: non-mapping raises ValueError, stripped clause_id is consistent, rail_a=False leaves reason empty, evaluate_batch works without transport_call."""
        with self.assertRaises(ValueError):
            classify_clauses_dp_clause(["not-a-mapping"], contracts_repo=self.repo)  # type: ignore[list-item]
        with self.assertRaises(ValueError):
            is_parser_typed_clause("not-a-mapping")  # type: ignore[arg-type]

        padded = _make_prose_clause("  FR-PAD  ", "Service SHALL strip ids.", line=1)
        transport, calls = _batch_responder({"FR-PAD": ("functional", 0.92)})
        res_pad = classify_clauses_dp_clause([padded], wave="w1", contracts_repo=self.repo, batch_transport=transport)
        self.assertEqual(calls[0]["questions"][0]["clause_id"], "FR-PAD")
        self.assertEqual(res_pad["jev_requests"][0]["clause_ids"], ["FR-PAD"])
        self.assertEqual(res_pad["clauses"][0]["rail"], "rail_a")
        self.assertEqual(res_pad["clauses"][0]["category"], "functional")

        class _RailBGateway:
            rail_a = False
            api_key = None
            transport_call = None

        res_rb = classify_clauses_dp_clause(
            [_make_prose_clause("FR-RB", "Rule SHALL run in Rail B.", line=2)],
            wave="w1",
            contracts_repo=self.repo,
            jev_gateway=_RailBGateway(),
        )
        self.assertEqual(res_rb["jev_calls_made"], 0)
        self.assertEqual(res_rb["rail_b_queue"][0]["rail_fallback_reason"], "")

        batch_calls: list[dict[str, Any]] = []

        class _BatchOnlyGateway:
            rail_a = True
            api_key = None
            transport_call = None

            def evaluate_batch(self, payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
                batch_calls.append(payload)
                return {q["clause_id"]: {"choice": "decision", "confidence": 0.9} for q in payload["questions"]}

        res_gw = classify_clauses_dp_clause(
            [_make_prose_clause("FR-GW", "Team MUST select SQLite.", line=3)],
            wave="w1",
            contracts_repo=self.repo,
            jev_gateway=_BatchOnlyGateway(),
        )
        self.assertEqual(len(batch_calls), 1)
        self.assertEqual(res_gw["clauses"][0]["rail"], "rail_a")
        self.assertEqual(res_gw["clauses"][0]["category"], "decision")


class TestClauseAllocation(unittest.TestCase):
    def test_allocation_preview_counts_equal_solved_plan(self) -> None:
        """AC3: category-to-page-class routing and allocation preview counts match the solved plan exactly."""
        skeleton = {
            "levels": ["seed", "minimal", "standard", "maximal", "portfolio"],
            "bands": {"00-plan": {}, "01-global-strategy": {}, "02-domains": {}, "03-cross-cutting": {}},
            "slots": [
                {"id": "req", "band": "00-plan", "path": "architecture/00-plan/requirements.md", "page_class": "requirement", "from_level": "seed", "wave": "w1", "owner": "architect"},
                {"id": "ver", "band": "03-cross-cutting", "path": "architecture/03-cross-cutting/verification.md", "page_class": "verification", "from_level": "seed", "wave": "w3", "owner": "architect"},
                {"id": "adr", "band": "01-global-strategy", "path": "architecture/01-global-strategy/adr-001.md", "page_class": "adr", "from_level": "seed", "wave": "w2", "owner": "architect"},
                {"id": "evt", "band": "02-domains", "path": "architecture/02-domains/{context}/events.md", "page_class": "event_message", "cardinality": "per_context", "from_level": "seed", "wave": "w4", "owner": "architect"},
                {"id": "dat", "band": "02-domains", "path": "architecture/02-domains/{context}/entities.md", "page_class": "data_entity", "cardinality": "per_context", "from_level": "seed", "wave": "w4", "owner": "architect"},
                {"id": "mec", "band": "02-domains", "path": "architecture/02-domains/{context}/invariants.md", "page_class": "mechanism", "cardinality": "per_context", "from_level": "seed", "wave": "w4", "owner": "architect"},
            ],
        }
        clauses = [
            {"clause_id": "C-FUNC", "context_slug": "", "category": "functional", "summary": "User SHALL create orders."},
            {"clause_id": "C-QUAL", "context_slug": "", "category": "quality", "summary": "Latency SHALL stay under 100ms."},
            {"clause_id": "C-DEC", "context_slug": "", "category": "decision", "summary": "Team MUST use Postgres."},
            {"clause_id": "C-EVT", "context_slug": "billing", "category": "integration/event", "summary": "Billing SHALL publish InvoiceIssued."},
            {"clause_id": "C-DATA", "context_slug": "billing", "category": "data", "summary": "Invoice table SHALL store currency."},
            {"clause_id": "C-INV", "context_slug": "billing", "category": "invariant", "summary": "Balance MUST never be negative."},
        ]
        inputs = PlanInputs(
            frames=[],
            skeleton=skeleton,
            role_tokens={"architect": "solution-architect"},
            selected_skills=[],
            contexts=["billing"],
            ledger_modules={"billing": {"context_slug": "billing", "evidence_tokens": []}},
            level="standard",
            clauses=clauses,
        )
        plan = solve_plan(inputs)
        alloc = plan.allocation
        preview = allocation_preview_summary(plan)

        self.assertIn("C-FUNC", alloc["by_page"]["architecture/00-plan/requirements.md"])
        self.assertIn("C-QUAL", alloc["by_page"]["architecture/03-cross-cutting/verification.md"])
        self.assertIn("C-DEC", alloc["by_page"]["architecture/01-global-strategy/adr-001.md"])
        self.assertIn("C-EVT", alloc["by_page"]["architecture/02-domains/billing/events.md"])
        self.assertIn("C-DATA", alloc["by_page"]["architecture/02-domains/billing/entities.md"])
        self.assertIn("C-INV", alloc["by_page"]["architecture/02-domains/billing/invariants.md"])

        async_api = _make_node("architecture/02-domains/billing/async-api.md", "api_contract", form="async_event")
        rest_api = _make_node("architecture/02-domains/billing/rest-api.md", "api_contract", form="rest_openapi")
        default_api = _make_node("architecture/02-domains/billing/default-api.md", "api_contract")
        self.assertTrue(page_accepts_category(async_api, "integration_event"))
        self.assertTrue(page_accepts_category(async_api, "integration/event"))
        self.assertFalse(page_accepts_category(rest_api, "integration_event"))
        self.assertFalse(page_accepts_category(default_api, "integration_event"))
        self.assertTrue(page_accepts_category(rest_api, "functional"))

        # Every page class in CATEGORY_PAGE_CLASSES and every async form exists in skill-assembled page-classes
        pc_doc = ContractRepository(REPO_ROOT).load("page-classes")
        declared_classes = set((pc_doc.get("page_classes") or {}).keys())
        for cat, classes in CATEGORY_PAGE_CLASSES.items():
            self.assertTrue(set(classes).issubset(declared_classes), f"unknown class for {cat}: {set(classes) - declared_classes}")
        api_forms = set(((pc_doc.get("page_classes") or {}).get("api_contract") or {}).get("forms", {}).keys())
        self.assertTrue(ASYNC_API_FORMS.issubset(api_forms))

        expected_per_page = {path: len(ids) for path, ids in sorted(alloc["by_page"].items())}
        self.assertEqual(preview["per_page"], expected_per_page)
        self.assertEqual(preview["pages"], len(plan.nodes))
        self.assertEqual(preview["total_clauses"], len(clauses))
        self.assertEqual(preview["allocated_clauses"], len(clauses))
        self.assertEqual(preview["unallocated"], 0)
        self.assertEqual(alloc["unallocated"], [])
        self.assertEqual(alloc["unallocated_count"], 0)

        plan_empty = solve_plan(
            PlanInputs(
                frames=[],
                skeleton=skeleton,
                role_tokens={"architect": "solution-architect"},
                selected_skills=[],
                contexts=["billing"],
                ledger_modules={"billing": {"context_slug": "billing", "evidence_tokens": []}},
                level="standard",
            )
        )
        self.assertNotEqual(plan.digest, plan_empty.digest)

    def test_category_allocation_overflow_and_zero_unallocated(self) -> None:
        """AC4 + S14.5: 40 clauses (30 on a.md, 10 on b.md) -> 3 pages <= 18 each with a-part-02.md and 0 unallocated."""
        nodes = [
            _make_node("architecture/02-domains/billing/a.md", "data_entity", context="billing"),
            _make_node("architecture/02-domains/billing/b.md", "verification", context="billing"),
        ]
        clauses = [
            *[{"clause_id": f"S-{i:02d}", "context_slug": "billing", "category": "data"} for i in range(30)],
            *[{"clause_id": f"S-{i:02d}", "context_slug": "billing", "category": "quality"} for i in range(30, 40)],
        ]
        alloc = allocate_clauses_to_plan(nodes, clauses)

        self.assertEqual(MAX_ITEMS_PER_PAGE, 18)
        self.assertEqual(alloc["unallocated"], [])
        self.assertEqual(alloc["unallocated_count"], 0)
        self.assertEqual(len(alloc["nodes"]), 3)
        self.assertEqual(alloc["overflow_pages"], ["architecture/02-domains/billing/a-part-02.md"])

        counts = alloc["page_counts"]
        self.assertEqual(counts["architecture/02-domains/billing/a.md"], 18)
        self.assertEqual(counts["architecture/02-domains/billing/a-part-02.md"], 12)
        self.assertEqual(counts["architecture/02-domains/billing/b.md"], 10)
        self.assertTrue(all(cnt <= MAX_ITEMS_PER_PAGE for cnt in counts.values()))

        owned = {cid for cids in alloc["by_page"].values() for cid in cids}
        self.assertEqual(owned, {f"S-{i:02d}" for i in range(40)})

        part2 = next(n for n in alloc["nodes"] if n["path"] == "architecture/02-domains/billing/a-part-02.md")
        self.assertEqual(part2["page_class"], "data_entity")
        self.assertEqual(part2["context"], "billing")
        self.assertEqual(part2["overflow_of"], "architecture/02-domains/billing/a.md")
        self.assertEqual(part2["part_index"], 2)

        unmatched_alloc = allocate_clauses_to_plan(
            [_make_node("architecture/02-domains/billing/a.md", "data_entity", context="billing")],
            [{"clause_id": "D-01", "context_slug": "billing", "category": "decision"}],
        )
        self.assertEqual(unmatched_alloc["unallocated_count"], 0)
        self.assertEqual(unmatched_alloc["by_page"]["architecture/02-domains/billing/a.md"], ["D-01"])

    def test_no_context_isolation_replication_cap_and_empty_plan_fail_closed(self) -> None:
        """AC4 + S14.5: no-context pages get only no-context clauses; replication cap holds; invalid inputs fail closed."""
        nodes = [
            _make_node("architecture/00-plan/overview.md", "overview", context=""),
            _make_node("architecture/02-domains/billing/data.md", "data_entity", context="billing"),
        ]
        clauses = [
            {"clause_id": "CTX-1", "context_slug": "billing", "category": "functional"},
            {"clause_id": "CTX-2", "context_slug": "billing", "category": "data"},
            {"clause_id": "GLOBAL-1", "context_slug": "", "category": "functional"},
        ]
        alloc = allocate_clauses_to_plan(nodes, clauses)
        self.assertEqual(alloc["unallocated_count"], 0)
        self.assertEqual(alloc["by_page"]["architecture/00-plan/overview.md"], ["GLOBAL-1"])
        self.assertEqual(sorted(alloc["by_page"]["architecture/02-domains/billing/data.md"]), ["CTX-1", "CTX-2"])

        self.assertEqual(replication_cap_for(10), 3)
        self.assertEqual(replication_cap_for(80), 4)
        ten_req_nodes = [
            _make_node(f"architecture/02-domains/billing/req-{i:02d}.md", "requirement", context="billing")
            for i in range(10)
        ]
        rep_alloc = allocate_clauses_to_plan(
            ten_req_nodes,
            [{"clause_id": "F-01", "context_slug": "billing", "category": "functional"}],
        )
        owners = [p for p, cids in rep_alloc["by_page"].items() if "F-01" in cids]
        self.assertEqual(len(owners), 3)

        self.assertEqual(set(CATEGORY_PAGE_CLASSES.keys()), set(CLAUSE_CATEGORIES))

        with self.assertRaises(PipelineError) as ctx:
            allocate_clauses_to_plan([], [{"clause_id": "X-1", "context_slug": "billing", "category": "data"}])
        self.assertEqual(ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")

        with self.assertRaises(PipelineError) as ctx_abstain:
            allocate_clauses_to_plan(nodes, [{"clause_id": "X-2", "context_slug": "billing", "category": "abstain"}])
        self.assertEqual(ctx_abstain.exception.code, "ERR-STAGE-PRECONDITION-FAILED")

        with self.assertRaises(ValueError):
            allocate_clauses_to_plan(nodes, [{"clause_id": "X-3", "context_slug": "billing", "category": "unknown_cat"}])

        with self.assertRaises(ValueError):
            allocate_clauses_to_plan(
                nodes,
                [
                    {"clause_id": "DUP-1", "context_slug": "billing", "category": "data"},
                    {"clause_id": "DUP-1", "context_slug": "billing", "category": "quality"},
                ],
            )

    def test_by_clause_tree_preview_compat_and_node_mismatch_fail_closed(self) -> None:
        """F5 + S14.5: allocate_clauses_to_plan emits by_clause compatible with load_plan_allocation; allocation_preview_summary supports TreePreview.plan_allocation and fails closed on node divergence."""
        nodes = [
            _make_node("architecture/02-domains/billing/a.md", "requirement", context="billing"),
            _make_node("architecture/02-domains/billing/b.md", "use_case", context="billing"),
            _make_node("architecture/02-domains/billing/c.md", "data_entity", context="billing"),
        ]
        clauses = [
            {"clause_id": "C-01", "context_slug": "billing", "category": "functional"},
            {"clause_id": "C-02", "context_slug": "billing", "category": "data"},
        ]
        alloc = allocate_clauses_to_plan(nodes, clauses)
        self.assertIn("by_clause", alloc)
        self.assertEqual(
            alloc["by_clause"],
            {
                "C-01": ["architecture/02-domains/billing/a.md", "architecture/02-domains/billing/b.md"],
                "C-02": ["architecture/02-domains/billing/c.md"],
            },
        )

        # Round-trip through stage2_allocation.write_plan_allocation / load_plan_allocation (DTG-04 contract)
        with tempfile.TemporaryDirectory() as tmp:
            write_plan_allocation(tmp, alloc)
            loaded = load_plan_allocation(tmp)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["by_clause"], alloc["by_clause"])
            self.assertEqual(loaded["by_page"], alloc["by_page"])

        # TreePreview with plan_allocation (stage2_allocation layout: clause_count + dict overflow_pages)
        preview_obj = TreePreview(
            run_id="run-f5",
            profile="standard",
            nodes=[
                PlannedNode(
                    path="architecture/02-domains/billing/a.md",
                    owner_skill="backend-architect",
                    page_class="requirement",
                    clause_ids=["C-01", "C-02"],
                    clause_count=2,
                ),
                PlannedNode(
                    path="architecture/02-domains/billing/a-part-02.md",
                    owner_skill="backend-architect",
                    page_class="requirement",
                    clause_ids=["C-03"],
                    clause_count=1,
                    overflow_of="architecture/02-domains/billing/a.md",
                ),
            ],
            plan_allocation={
                "schema_version": "aaf-plan-allocation/v1",
                "clause_count": 3,
                "unallocated_count": 0,
                "unallocated": [],
                "by_page": {
                    "architecture/02-domains/billing/a.md": ["C-01", "C-02"],
                    "architecture/02-domains/billing/a-part-02.md": ["C-03"],
                },
                "by_clause": {
                    "C-01": ["architecture/02-domains/billing/a.md"],
                    "C-02": ["architecture/02-domains/billing/a.md"],
                    "C-03": ["architecture/02-domains/billing/a-part-02.md"],
                },
                "overflow_pages": [
                    {
                        "overflow_of": "architecture/02-domains/billing/a.md",
                        "path": "architecture/02-domains/billing/a-part-02.md",
                        "part": 2,
                    }
                ],
            },
        )
        for candidate in (preview_obj, preview_obj.to_dict()):
            summary = allocation_preview_summary(candidate)
            self.assertEqual(summary["pages"], 2)
            self.assertEqual(summary["total_clauses"], 3)
            self.assertEqual(summary["allocated_clauses"], 3)
            self.assertEqual(summary["unallocated"], 0)
            self.assertEqual(
                summary["per_page"],
                {
                    "architecture/02-domains/billing/a.md": 2,
                    "architecture/02-domains/billing/a-part-02.md": 1,
                },
            )
            self.assertEqual(summary["overflow_pages"], ["architecture/02-domains/billing/a-part-02.md"])

        # Fail closed when plan.nodes clause_ids or clause_count diverge from by_page
        bad_ids = preview_obj.to_dict()
        bad_ids["nodes"][0]["clause_ids"] = ["C-01", "C-999"]
        with self.assertRaises(ValueError):
            allocation_preview_summary(bad_ids)

        bad_count = preview_obj.to_dict()
        bad_count["nodes"][0]["clause_count"] = 99
        with self.assertRaises(ValueError):
            allocation_preview_summary(bad_count)

        missing_node = preview_obj.to_dict()
        missing_node["nodes"] = [missing_node["nodes"][0]]
        with self.assertRaises(ValueError):
            allocation_preview_summary(missing_node)

        orphan_node_claims = {
            "nodes": [{"path": "a.md", "clause_ids": ["C-01"], "clause_count": 1}],
            "allocation": {},
        }
        with self.assertRaises(ValueError):
            allocation_preview_summary(orphan_node_claims)


if __name__ == "__main__":
    unittest.main()
