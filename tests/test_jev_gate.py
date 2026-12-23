"""Offline tests for JEV eval corpus, cassette replay/miss, thresholds, limits, 429 retry, receipt, and doctor."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from unittest import mock

from tests.frame_support import bundled_skill_fixture
from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy, resolve_rail_a
from architect_framework.application.decision_rail import resolve_decision_model, write_decision_model, write_rail_setting
from architect_framework.application.dp_registry import V1_DECISION_POINTS, load_dp_contract
from architect_framework.application.jev_gate import (
    GATE_STATUS_FAIL,
    GATE_STATUS_PASS,
    GATE_STATUS_UNMEASURED,
    cluster_intervals,
    doctor_jev_gates,
    evaluate_dp_gate,
    load_eval_cases,
    stratified_sentence_sample,
    wilson,
)
from architect_framework.application.read_models.user_view import doctor_lines
from architect_framework.application.stages.stage1_dp_clause import classify_clauses_dp_clause
from architect_framework.application.stages.stage2_form_guards import evaluate_jev_choice
from architect_framework.application.stages.stage4_lineage import evidence_coverage
from architect_framework.application.stages.stage4_models import CompletionReceipt
from architect_framework.application.stages.stage4_receipt_helpers import (
    _decision_records,
    _rail_fallback_reason,
    _schema_tampered_fields,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.jev_cassette import (
    CassetteMissError,
    cassette_question_key,
    deterministic_option_order,
)
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm import decision_transport as dt
from architect_framework.infrastructure.llm.jev_transport import JevTransportError, TypesafeTransport
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from scripts.record_jev_answers import main as record_cli_main
from scripts.record_jev_answers import record_dp_cassette

ROOT = Path(__file__).resolve().parents[1]
REPO_EVAL_DIR = ROOT / "tests" / "eval" / "dp"
CONTRACTS = ContractRepository(ROOT)
BLANK_KEYS = {"JEV_API_KEY": "", "AAF_DECISION_API_KEY": "", "SDD_JUDGE_API_KEY": "", "JEV_KEY": ""}


def _write_cassette_from_cases(
    eval_dir: Path,
    dp_id: str,
    cases: list[dict[str, Any]],
    *,
    overrides_seed0: dict[str, tuple[str, float]] | None = None,
    overrides_seed1: dict[str, tuple[str, float]] | None = None,
) -> Path:
    rows: list[str] = []
    ov0, ov1 = overrides_seed0 or {}, overrides_seed1 or {}
    for case in cases:
        options = [str(o) for o in case["options"]]
        for seed, ov in ((0, ov0), (1, ov1)):
            choice, conf = ov.get(case["id"], (str(case["expected"]), 0.92))
            key = cassette_question_key(dp_id, case["subject"], options, seed=seed)
            rows.append(
                json.dumps(
                    {
                        "key": key,
                        "dp_id": dp_id,
                        "case_id": case["id"],
                        "seed": seed,
                        "options": deterministic_option_order(dp_id, options, seed=seed),
                        "choice": choice,
                        "confidence": conf,
                        "rationale": "offline test fixture",
                    },
                    sort_keys=True,
                )
            )
    out = eval_dir / dp_id / "jev_cassette.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return out


class JevGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-jev-gate-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_every_s21_4_dp_has_valid_cases_and_reports_not_measured_offline(self) -> None:
        self.assertEqual(len(V1_DECISION_POINTS), 10)
        for dp_id in V1_DECISION_POINTS:
            cases_path = REPO_EVAL_DIR / dp_id / "cases.jsonl"
            self.assertTrue(cases_path.is_file(), f"missing cases.jsonl for {dp_id}")
            cases = load_eval_cases(cases_path, expected_dp_id=dp_id)
            cats = {c["category"] for c in cases}
            self.assertEqual(cats, {"gold", "negative", "adversarial"}, dp_id)
            contract_opts = {str(o["key"]) for o in load_dp_contract(CONTRACTS, dp_id)["options"]}
            for case in cases:
                self.assertTrue(set(case["options"]) <= contract_opts, f"{dp_id} case options mismatch")
                self.assertIn(case["expected"], contract_opts)
                self.assertTrue(case["provenance"].get("source"))
            gate = evaluate_dp_gate(dp_id, eval_dir=REPO_EVAL_DIR, contracts_repo=CONTRACTS)
            self.assertEqual(gate["status"], GATE_STATUS_UNMEASURED)
            self.assertFalse(gate["rail_a_allowed"])
            self.assertIsNone(gate["accuracy"])
            self.assertIsNone(gate["abstain_rate"])

    def test_stratified_sampler_captures_late_high_risk_and_preserves_order(self) -> None:
        doc = (
            "## Overview\nShort intro line. Another simple overview note.\n"
            "## Transport\nClient sends JSON payload. Server returns status 200.\n"
            "## Resilience\n"
            "This critical policy requires twenty six or more explicit words across the distributed cluster so retry backoff terminates cleanly before dead letter storage overflow happens reliably.\n"
            "Must verify hmac; reject stale clock skew.\n"
            "Closing operational summary.\n"
        )
        sample = stratified_sentence_sample(doc, sections=("Overview", "Transport", "Resilience"), target_count=4, plain_terms=("hmac",))
        self.assertEqual(len(sample), 4)
        self.assertTrue(any("twenty six" in s for s in sample))
        self.assertTrue(any("hmac;" in s for s in sample))
        positions = [doc.index(s) for s in sample]
        self.assertEqual(positions, sorted(positions))

    def test_cassette_gate_thresholds_and_option_order_flip_rule(self) -> None:
        cases = load_eval_cases(REPO_EVAL_DIR / "DP-05" / "cases.jsonl", expected_dp_id="DP-05")
        (self.tmp / "DP-05").mkdir(parents=True)
        (self.tmp / "DP-05" / "cases.jsonl").write_text((REPO_EVAL_DIR / "DP-05" / "cases.jsonl").read_text(encoding="utf-8"), encoding="utf-8")

        _write_cassette_from_cases(self.tmp, "DP-05", cases)
        passed = evaluate_dp_gate("DP-05", eval_dir=self.tmp, contracts_repo=CONTRACTS)
        self.assertEqual(passed["status"], GATE_STATUS_PASS)
        self.assertTrue(passed["rail_a_allowed"])
        self.assertEqual(passed["accuracy"], 1.0)
        self.assertEqual(passed["abstain_rate"], 0.0)
        self.assertIsNotNone(passed["accuracy_ci_95"])
        self.assertEqual(wilson(9, 10)[0] < 0.9 < wilson(9, 10)[1], True)
        self.assertIsNotNone(cluster_intervals([{"id": "1", "source_group": "a", "verdict": "met", "expected": "met"}, {"id": "2", "source_group": "b", "verdict": "met", "expected": "met"}])["accuracy_bounds"])

        # Accuracy < 0.90 fails (2 wrong out of 10 -> 0.80)
        wrong = {cases[0]["id"]: ("omit_plane", 0.9), cases[1]["id"]: ("omit_plane", 0.9)}
        _write_cassette_from_cases(self.tmp, "DP-05", cases, overrides_seed0=wrong, overrides_seed1=wrong)
        low_acc = evaluate_dp_gate("DP-05", eval_dir=self.tmp, contracts_repo=CONTRACTS)
        self.assertEqual(low_acc["status"], GATE_STATUS_FAIL)
        self.assertFalse(low_acc["rail_a_allowed"])
        self.assertAlmostEqual(low_acc["accuracy"], 0.8)

        # Abstain > 0.20 fails: 3 flips between seed 0 and seed 1 count as abstain (0.30 > 0.20)
        flips = {cases[i]["id"]: ("omit_plane", 0.9) for i in range(3)}
        _write_cassette_from_cases(self.tmp, "DP-05", cases, overrides_seed1=flips)
        flipped = evaluate_dp_gate("DP-05", eval_dir=self.tmp, contracts_repo=CONTRACTS)
        self.assertEqual(flipped["status"], GATE_STATUS_FAIL)
        self.assertEqual(flipped["flips"], 3)
        self.assertAlmostEqual(flipped["abstain_rate"], 0.3)

    def test_recorder_and_cassette_replay_hit_and_miss_fail_closed(self) -> None:
        (self.tmp / "DP-07").mkdir(parents=True)
        (self.tmp / "DP-07" / "cases.jsonl").write_text((REPO_EVAL_DIR / "DP-07" / "cases.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
        cases = load_eval_cases(self.tmp / "DP-07" / "cases.jsonl", expected_dp_id="DP-07")
        expected_by_excerpt = {c["subject"]["page_excerpt"]: c["expected"] for c in cases}

        def fake_transport(payload: dict[str, Any]) -> dict[str, Any]:
            excerpt = payload["subject"]["page_excerpt"]
            return {"choice": expected_by_excerpt[excerpt], "confidence": 0.95, "rationale": "recorded"}

        summary = record_dp_cassette("DP-07", eval_dir=self.tmp, transport=fake_transport)
        self.assertEqual(summary["status"], GATE_STATUS_PASS)
        self.assertEqual(summary["recorded_entries"], len(cases) * 2)

        with mock.patch.dict(os.environ, BLANK_KEYS):
            replay = dt.build_decision_transport("jev", "", cassette_path=Path(summary["cassette_path"]))
            assert replay is not None
            hit = replay({"dp_id": "DP-07", "subject": cases[0]["subject"], "options": cases[0]["options"], "seed": 0})
            self.assertEqual(hit["choice"], cases[0]["expected"])
            with self.assertRaises(CassetteMissError) as ctx:
                replay({"dp_id": "DP-07", "subject": {"checklist_item": "unseen", "page_excerpt": "miss"}, "options": cases[0]["options"], "seed": 0})
            self.assertIn("ERR-JEV-CASSETTE-MISS", str(ctx.exception))

            # Truncated cassette fails closed when evaluating gate
            lines = Path(summary["cassette_path"]).read_text(encoding="utf-8").splitlines()
            Path(summary["cassette_path"]).write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
            with self.assertRaises(CassetteMissError):
                evaluate_dp_gate("DP-07", eval_dir=self.tmp)

            # CLI refuses cleanly without JEV_API_KEY
            self.assertEqual(record_cli_main(["--dp", "DP-07", "--eval-dir", str(self.tmp)]), 2)

    def test_runtime_gate_skips_unmeasured_jev_allows_measured_and_allows_non_jev(self) -> None:
        ws = self.tmp / "ws"
        ws.mkdir()
        home = self.tmp / "home"
        home.mkdir()
        write_rail_setting("a", ws, here=True, home=home)
        called = 0

        def stub_transport(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal called
            called += 1
            return {"choice": "pass", "confidence": 0.95, "rationale": "ok"}

        gw = UnifiedJevGateway(transport_call=stub_transport, api_key="k-test-123")
        with mock.patch.dict(os.environ, BLANK_KEYS):
            # Default repo DP-01 has no cassette -> rung 2 skipped cleanly with not_measured
            verified, reason = resolve_rail_a(ws, "DP-01", {"candidate": "rest_backend"}, min_confidence=0.6, pass_choice="rest_backend", valid_choices=["rest_backend"], jev_gateway=gw)
            self.assertIsNone(verified)
            self.assertEqual(reason, "not_measured")
            self.assertEqual(called, 0)

            ladder = DecisionLadder(layout_for(ws).path("decisions_dir"), DecisionPolicy("DP-01", "h1", 0.6, "phase0"), reviewer_rail=True, validate_verdict=lambda _: [])
            outcome = ladder.resolve("sub-1", [{"key": "rest_backend", "label": "REST"}], rail_fallback_reason=reason)
            self.assertEqual(outcome.status, "NEEDS_REVIEWER")
            self.assertEqual(outcome.rail_fallback_reason, "not_measured")
            self.assertEqual((ladder.record() or {}).get("rail_a"), "not_measured")

            # Also blocks DP-CLASS in evaluate_jev_choice and DP-CLAUSE when unmeasured
            ev_v, ev_fb, _ = evaluate_jev_choice(ws, "DP-CLASS", {"slot_path": "a.md"}, min_confidence=0.6, valid_choices=["select_class"], evidence=[], jev_gateway=gw)
            self.assertIsNone(ev_v)
            self.assertEqual(ev_fb, "not_measured")
            clause_res = classify_clauses_dp_clause([{"clause_id": "C1", "summary": "Prose requirement."}], contracts_repo=CONTRACTS, jev_gateway=gw, workspace_root=ws)
            self.assertEqual(clause_res["rail_b_queue"][0]["rail_fallback_reason"], "not_measured")
            self.assertEqual(called, 0)

            # Measured DP-01 cassette in tmp_path allows Rail A
            eval_dir = self.tmp / "eval"
            (eval_dir / "DP-01").mkdir(parents=True)
            (eval_dir / "DP-01" / "cases.jsonl").write_text((REPO_EVAL_DIR / "DP-01" / "cases.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
            dp01_cases = load_eval_cases(eval_dir / "DP-01" / "cases.jsonl", expected_dp_id="DP-01")
            _write_cassette_from_cases(eval_dir, "DP-01", dp01_cases)
            verified2, reason2 = resolve_rail_a(ws, "DP-01", {"candidate": "rest_backend"}, min_confidence=0.6, pass_choice="rest_backend", valid_choices=["rest_backend"], jev_gateway=gw, eval_dir=eval_dir)
            self.assertIsNotNone(verified2)
            self.assertIsNone(reason2)
            self.assertEqual(called, 1)

            # User openai-compatible model stays allowed even when JEV cassette is unmeasured, and is labeled unmeasured
            write_decision_model("openai-compatible", ws, base_url="http://127.0.0.1:9001/v1", model_id="local-qwen", here=True, home=home)
            dm = resolve_decision_model(ws, {})
            self.assertEqual(dm.kind, "openai-compatible")
            self.assertEqual(dm.label, "your model local-qwen, not measured")
            self.assertIn("not measured", dm.label)
            verified3, reason3 = resolve_rail_a(ws, "DP-01", {"candidate": "rest_backend"}, min_confidence=0.6, pass_choice="rest_backend", valid_choices=["rest_backend"], jev_gateway=gw)
            self.assertIsNotNone(verified3)
            self.assertIsNone(reason3)

    def test_constants_budget_limits_and_429_retry_after_once(self) -> None:
        self.assertEqual(dt.MAX_JEV_QUESTIONS_PER_REQUEST, 20)
        self.assertEqual(dt.MAX_JEV_CALLS_PER_RUN, 50)
        self.assertEqual(dt.max_jev_questions_per_request, 20)
        self.assertEqual(dt.max_jev_calls_per_run, 50)
        self.assertEqual(dt.RAIL_A_MIN_ACCURACY, 0.90)
        self.assertEqual(dt.RAIL_A_MAX_ABSTAIN, 0.20)
        self.assertEqual(dt.MAX_RETRY_AFTER_S, 10.0)

        budgeted = dt.BudgetedDecisionTransport(lambda p: {"choice": "pass", "confidence": 0.9, "rationale": "ok"}, max_questions_per_request=2, max_calls_per_run=2)
        with self.assertRaises(JevTransportError) as b_err:
            budgeted({"questions": [1, 2, 3]})
        self.assertEqual(b_err.exception.reason, "malformed")
        self.assertEqual(budgeted({"dp_id": "DP-01", "subject": "a"})["choice"], "pass")
        self.assertEqual(budgeted({"dp_id": "DP-01", "subject": "b"})["choice"], "pass")
        with self.assertRaises(JevTransportError) as cap_err:
            budgeted({"dp_id": "DP-01", "subject": "c"})
        self.assertEqual(cap_err.exception.reason, "budget")

        gw = UnifiedJevGateway(transport_call=lambda _p: {"choice": "pass", "confidence": 0.9, "rationale": "ok"}, api_key="k-1", max_calls_per_run=1)
        self.assertTrue(gw.evaluate_decision("DP-01", "x").verified)
        self.assertEqual(gw.evaluate_decision("DP-01", "y").rail_fallback_reason, "budget")

        # HTTP 429 sleeps Retry-After once (capped at 10s), then succeeds or fails with http_4xx on second 429
        sleeps: list[float] = []

        class FakeResp:
            def __init__(self, body: dict[str, Any]) -> None:
                self._body = json.dumps(body).encode("utf-8")
                self.status = 200

            def read(self) -> bytes:
                return self._body

            def __enter__(self) -> FakeResp:
                return self

            def __exit__(self, *_args: Any) -> None:
                return None

        attempts = 0

        def fake_urlopen_once(_req: Any, timeout: float = 60.0) -> FakeResp:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise urllib.error.HTTPError("https://api.typesafe.ai/v1/systemone", 429, "Too Many", {"Retry-After": "3"}, None)  # type: ignore[arg-type]
            return FakeResp({"model": "jev-1", "answers": {"verdict": {"noul": 0.85}}})

        tr = TypesafeTransport("k-test", sleep_fn=sleeps.append)
        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen_once):
            ans = tr({"dp_id": "DP-01", "subject": "ok"})
        self.assertEqual(ans["choice"], "pass")
        self.assertEqual(sleeps, [3.0])

        sleeps2: list[float] = []

        def fake_urlopen_always_429(_req: Any, timeout: float = 60.0) -> FakeResp:
            raise urllib.error.HTTPError("http://127.0.0.1:9001/v1/chat/completions", 429, "Too Many", {"Retry-After": "45"}, io.BytesIO(b"rate"))  # type: ignore[arg-type]

        tr_oa = dt.OpenAICompatibleTransport("k-test", "http://127.0.0.1:9001/v1", "m1", sleep_fn=sleeps2.append)
        with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen_always_429):
            with self.assertRaises(JevTransportError) as h_err:
                tr_oa({"dp_id": "DP-01", "subject": "ok"})
        self.assertEqual(h_err.exception.reason, "http_4xx")
        self.assertEqual(sleeps2, [10.0])

    def test_receipt_and_doctor_expose_gate_status(self) -> None:
        ws = self.tmp / "ws_obs"
        ws.mkdir()
        (ws / "architecture").mkdir()
        layout = layout_for(ws)
        ladder = DecisionLadder(layout.path("decisions_dir"), DecisionPolicy("DP-01", "h1", 0.6, "phase0"), reviewer_rail=True, validate_verdict=lambda _: [])
        ladder.resolve("sub-1", [{"key": "rest_backend", "label": "REST"}], verified={"choice": "rest_backend", "rail": "rail_b", "decision_source": "rail_b"}, rail_fallback_reason="not_measured")
        records = _decision_records(layout)
        self.assertEqual(records[0]["rail_a"], "not_measured")
        self.assertEqual(records[0]["rail_fallback_reason"], "not_measured")

        cov = evidence_coverage(ws, CONTRACTS)
        self.assertIn("rail_a_gates", cov)
        self.assertEqual(cov["rail_a_gates"]["DP-01"], "not_measured")
        receipt = CompletionReceipt(
            receipt_id="receipt-1",
            run_id="run-1",
            status="FINALIZED_DONE",
            attestation_level="L1",
            attestation_ceiling="L1",
            timestamp="2026-12-03T00:00:00+00:00",
            verified_pages=0,
            dag_status="PASS",
            core_assurance="PASS",
            specialist_assurance="NOT_CONFIGURED",
            dp_verdicts={},
            c1_to_c6_coverage={},
            unresolved_items=[],
            plan_digest="a" * 64,
            plan_file_digest="b" * 64,
            ledger_digest="c" * 64,
            lineage_digest="d" * 64,
            workspace_id="ws-1",
            decision_rail={"effective": "b", "source": "default"},
            decision_model={"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"},
            rail_fallback_reason="not_measured",
            decisions=records,
            report_sha256="e" * 64,
            hmac_signature="sig",
            rail_a_gates=cov["rail_a_gates"],
        ).to_dict()
        self.assertEqual(_schema_tampered_fields(receipt), [])
        tampered = {**receipt, "rail_a_gates": {**receipt["rail_a_gates"], "DP-01": "bogus"}}
        self.assertIn("rail_a_gates", _schema_tampered_fields(tampered))

        svc = mock.Mock(workspace_root=ws, gateway=UnifiedJevGateway(rail_a=False))
        self.assertEqual(_rail_fallback_reason(svc, {"effective": "b", "source": "default"}, records), "not_measured")

        with bundled_skill_fixture(), mock.patch.dict(os.environ, BLANK_KEYS):
            doc = ArchitectMcpServer(ws, contracts_dir=ROOT / "contracts").architect_doctor()
        self.assertEqual(doc["status"], "HEALTHY")
        self.assertEqual(doc["jev_gates"]["not_measured"], list(V1_DECISION_POINTS))
        self.assertTrue(any("not measured" in line.lower() for line in doc["lines"]))
        self.assertTrue(all(not line.startswith("DP-") for line in doc["lines"]))
        self.assertTrue(doctor_jev_gates(eval_dir=REPO_EVAL_DIR)["not_measured"])
        self.assertTrue(any(not ok for ok, _w, _f in doctor_lines(doc)))
