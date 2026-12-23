"""Tests for v4 E-17 JEV deterministic option ordering, order-inclusive cassette keys, and order-sensitivity eval (P08-28)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.decision_rail import write_rail_setting
from architect_framework.application.jev_gate import (
    GATE_STATUS_FAIL,
    GATE_STATUS_PASS,
    evaluate_dp_gate,
    load_eval_cases,
    prepare_rail_a_call,
)
from architect_framework.domain.jev_cassette import (
    RAIL_A_MAX_ABSTAIN,
    CassetteMissError,
    cassette_question_key,
    deterministic_option_order,
)
from architect_framework.infrastructure.llm.decision_transport import (
    CassetteReplayTransport,
    build_decision_payload,
)
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from scripts.record_jev_answers import record_dp_cassette

ROOT = Path(__file__).resolve().parents[1]
REPO_EVAL_DIR = ROOT / "tests" / "eval" / "dp"
BLANK_KEYS = {"JEV_API_KEY": "", "AAF_DECISION_API_KEY": "", "SDD_JUDGE_API_KEY": "", "JEV_KEY": ""}


def _expected_v4_order(question_id: str, options: list[str], *, seed: int = 0) -> list[str]:
    unique = list(dict.fromkeys(options))
    non_abstain = [opt for opt in unique if opt != "abstain"]
    ordered = sorted(
        non_abstain,
        key=lambda opt: hashlib.sha256(f"{question_id}:{seed}:{opt}".encode("utf-8")).hexdigest(),
    )
    if "abstain" in unique:
        ordered.append("abstain")
    return ordered


class JevOptionOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-jev-order-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_ac1_order_depends_only_on_question_id_and_option_keys_with_abstain_last(self) -> None:
        options_a = ["abstain", "gamma", "alpha", "beta", "alpha"]
        options_b = ["beta", "alpha", "gamma", "abstain"]
        expected = _expected_v4_order("DP-CLAUSE", options_b, seed=0)

        ordered_a = deterministic_option_order("DP-CLAUSE", options_a)
        ordered_b = deterministic_option_order("DP-CLAUSE", options_b)
        self.assertEqual(ordered_a, expected)
        self.assertEqual(ordered_b, expected)
        self.assertEqual(ordered_a[-1], "abstain")

        # Changing question_id changes the hash sort key (demonstrated across distinct ids)
        orders_by_qid = {
            tuple(deterministic_option_order(f"Q-{idx}", ["alpha", "beta", "gamma", "delta", "abstain"]))
            for idx in range(8)
        }
        self.assertGreater(len(orders_by_qid), 1)

        # Mapping options preserve payloads while following exact deterministic key order with abstain last
        mapping_opts = [
            {"id": "abstain", "label": "Not sure"},
            {"id": "gamma", "label": "Gamma"},
            {"id": "alpha", "label": "Alpha"},
            {"id": "beta", "label": "Beta"},
        ]
        ordered_maps = UnifiedJevGateway.order_options("DP-CLAUSE", mapping_opts)
        self.assertEqual([item["id"] for item in ordered_maps], expected)
        self.assertEqual(ordered_maps[-1]["id"], "abstain")

    def test_ac1_gateway_rail_a_uses_fixed_order_and_asks_once_in_normal_run(self) -> None:
        seen_payloads: list[dict[str, Any]] = []

        def fake_transport(payload: dict[str, Any]) -> dict[str, Any]:
            seen_payloads.append(dict(payload))
            first_opt = payload["options"][0]
            choice = first_opt["id"] if isinstance(first_opt, dict) else first_opt
            return {"choice": choice, "confidence": 0.91, "rationale": "ok"}

        gw = UnifiedJevGateway(transport_call=fake_transport, api_key="k-order-test")
        opts = ["abstain", "omit_plane", "activate_plane"]
        verdict1 = gw.evaluate_decision("DP-05", {"plane": "security", "n": 1}, options=opts)
        verdict2 = gw.evaluate_decision("DP-05", {"plane": "storage", "n": 2}, options=list(reversed(opts)))

        self.assertTrue(verdict1.verified)
        self.assertTrue(verdict2.verified)
        self.assertEqual(verdict1.rail, "rail_a")
        self.assertEqual(gw.calls_used, 2)  # exactly 1 call per normal evaluate_decision
        self.assertEqual(len(seen_payloads), 2)
        expected_order = _expected_v4_order("DP-05", opts, seed=0)
        self.assertEqual(seen_payloads[0]["options"], expected_order)
        self.assertEqual(seen_payloads[1]["options"], expected_order)
        self.assertEqual(seen_payloads[0]["seed"], 0)
        self.assertEqual(seen_payloads[0]["options"][-1], "abstain")

        # OpenAI-compatible payload builder also preserves string options in the fixed order
        user_text, option_ids = build_decision_payload(seen_payloads[0], "k-order-test")
        self.assertEqual(option_ids, expected_order)
        parsed = json.loads(user_text)
        self.assertEqual([o["id"] for o in parsed["options"]], expected_order)

    def test_ac2_cassette_key_includes_option_order(self) -> None:
        subject = {"plane": "security", "snippet": "JWT verification present."}
        opts = ["activate_plane", "omit_plane", "abstain"]

        order0 = deterministic_option_order("DP-05", opts, seed=0)
        order1 = deterministic_option_order("DP-05", opts, seed=1)
        self.assertNotEqual(order0, order1)
        self.assertEqual(order0[-1], "abstain")
        self.assertEqual(order1[-1], "abstain")

        k0 = cassette_question_key("DP-05", subject, opts, seed=0)
        k0_reordered_input = cassette_question_key("DP-05", subject, ["abstain", "omit_plane", "activate_plane"], seed=0)
        k1 = cassette_question_key("DP-05", subject, opts, seed=1)

        self.assertEqual(k0, k0_reordered_input)
        self.assertNotEqual(k0, k1)

        # CassetteReplayTransport resolves seed=0 and seed=1 independently and fails closed on miss
        replay = CassetteReplayTransport(
            {
                k0: {"key": k0, "choice": "activate_plane", "confidence": 0.94, "rationale": "s0"},
                k1: {"key": k1, "choice": "omit_plane", "confidence": 0.93, "rationale": "s1"},
            }
        )
        ans0 = replay({"dp_id": "DP-05", "subject": subject, "options": opts, "seed": 0})
        ans1 = replay({"dp_id": "DP-05", "subject": subject, "options": opts, "seed": 1})
        self.assertEqual(ans0["choice"], "activate_plane")
        self.assertEqual(ans0["option_order"], order0)
        self.assertEqual(ans1["choice"], "omit_plane")
        self.assertEqual(ans1["option_order"], order1)

        replay_seed0_only = CassetteReplayTransport(
            {k0: {"key": k0, "choice": "activate_plane", "confidence": 0.94, "rationale": "s0"}}
        )
        with self.assertRaises(CassetteMissError) as ctx:
            replay_seed0_only({"dp_id": "DP-05", "subject": subject, "options": opts, "seed": 1})
        self.assertIn("ERR-JEV-CASSETTE-MISS", str(ctx.exception))

    def test_ac3_order_sensitive_fixture_dp_reported_not_measured_by_order(self) -> None:
        dp_dir = self.tmp / "DP-05"
        dp_dir.mkdir(parents=True)
        src_cases = REPO_EVAL_DIR / "DP-05" / "cases.jsonl"
        (dp_dir / "cases.jsonl").write_text(src_cases.read_text(encoding="utf-8"), encoding="utf-8")
        cases = load_eval_cases(dp_dir / "cases.jsonl", expected_dp_id="DP-05")
        seen_seeds: list[int] = []

        # Order-sensitive fixture transport: always picks the first listed option, so seed 0 != seed 1.
        def order_sensitive_transport(payload: dict[str, Any]) -> dict[str, Any]:
            seen_seeds.append(int(payload["seed"]))
            first_choice = str(payload["options"][0])
            return {"choice": first_choice, "confidence": 0.95, "rationale": f"picked-first:{first_choice}"}

        report = record_dp_cassette("DP-05", eval_dir=self.tmp, transport=order_sensitive_transport)
        self.assertEqual(report["recorded_entries"], len(cases) * 2)
        self.assertEqual(report["order_seeds"], [0, 1])
        self.assertEqual(seen_seeds.count(0), len(cases))
        self.assertEqual(seen_seeds.count(1), len(cases))
        self.assertEqual(report["flips"], len(cases))
        self.assertEqual(report["abstained"], len(cases))
        self.assertGreater(report["abstain_rate"], RAIL_A_MAX_ABSTAIN)
        self.assertFalse(report["passed"])
        self.assertFalse(report["rail_a_allowed"])
        self.assertEqual(report["status"], GATE_STATUS_FAIL)
        self.assertEqual(report["rail_a"], "not_measured-by-order")
        self.assertEqual(report["reason"], "not_measured-by-order")

        # Re-evaluating from the recorded cassette reproduces not_measured-by-order and keeps DP off Rail A
        eval_report = evaluate_dp_gate("DP-05", eval_dir=self.tmp)
        self.assertEqual(eval_report["rail_a"], "not_measured-by-order")
        self.assertEqual(eval_report["reason"], "not_measured-by-order")
        self.assertFalse(eval_report["rail_a_allowed"])

        ws = self.tmp / "ws"
        ws.mkdir()
        home = self.tmp / "home"
        home.mkdir()
        write_rail_setting("a", ws, here=True, home=home)
        gw = UnifiedJevGateway(transport_call=order_sensitive_transport, api_key="k-order-test")
        with mock.patch.dict(os.environ, BLANK_KEYS):
            chosen_gw, _is_cassette, preflight_reason = prepare_rail_a_call(
                ws, "DP-05", jev_gateway=gw, eval_dir=self.tmp
            )
        self.assertIsNone(chosen_gw)
        self.assertEqual(preflight_reason, "not_measured")

        # Contrast: an order-invariant transport passes the gate cleanly
        expected_by_plane = {c["subject"]["plane"]: c["expected"] for c in cases}

        def order_invariant_transport(payload: dict[str, Any]) -> dict[str, Any]:
            plane = payload["subject"]["plane"]
            return {"choice": expected_by_plane[plane], "confidence": 0.95, "rationale": "invariant"}

        ok_report = record_dp_cassette("DP-05", eval_dir=self.tmp, transport=order_invariant_transport)
        self.assertEqual(ok_report["status"], GATE_STATUS_PASS)
        self.assertEqual(ok_report["rail_a"], "allowed")
        self.assertEqual(ok_report["reason"], "")
        self.assertEqual(ok_report["flips"], 0)
        self.assertTrue(ok_report["rail_a_allowed"])


if __name__ == "__main__":
    unittest.main()
