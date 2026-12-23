"""Stage 4 rail-driven verification, bounded rework, and SELECTION exhaustion tests (P06-27, S03.4, S06.3)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import architect_framework  # noqa: F401
from architect_framework.application.decision_ladder import resolve_rail_a
from architect_framework.application.fsm.blocked_resolution import step_blocked_response
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.application.stages.repair_impact import pending_pages
from architect_framework.application.stages.stage4_lineage import CriticLineage, MAX_EXTRA_ROUNDS, MAX_HEAL_ROUNDS
from architect_framework.application.stages.stage4_verify import (
    MAX_HEAL_ROUNDS as VERIFY_MAX_HEAL_ROUNDS,
    REWORK_EXHAUSTED_OPTIONS,
    REWORK_EXHAUSTED_QUESTION_ID,
    Stage4VerificationService,
    resolve_rework_exhausted,
    rework_exhausted_question,
)
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError, StateCorruptError
from architect_framework.domain.jev_cassette import cassette_question_key
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import JevVerdict, UnifiedJevGateway

ROOT = Path(__file__).resolve().parents[1]
REPO = ContractRepository(ROOT)
PAGE_A = "architecture/00-plan/concern-inventory.md"
PAGE_B = "architecture/01-global-strategy/system-overview.md"


def _write_page(ws: Path, rel: str, text: str) -> Path:
    path = ws / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _valid_page_body(title: str = "Concern Inventory") -> str:
    sections = "\n".join(f"## {i}. Section {i}\nContent for {title} section {i}.\n" for i in range(1, 11))
    return f"# {title}\n\n{sections}\n"


def _critic_payload(verdict: str, pages: list[str]) -> dict[str, Any]:
    findings = [
        {
            "severity": "major",
            "error_code": "ERR-SPINE-INCOMPLETE",
            "message": f"Missing required evidence in {p}",
            "target_page": p,
        }
        for p in pages
    ]
    return {
        "schema_version": "ReviewCriticResult/v1",
        "status": "COMPLETED",
        "target_page": "architecture/",
        "verdict": verdict,
        "findings": findings,
    }


class TestStage4RailVerification(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        self.page_a = _write_page(self.ws, PAGE_A, _valid_page_body("Page A"))
        self.page_b = _write_page(self.ws, PAGE_B, _valid_page_body("Page B"))
        self.eval_dir = self.ws / "eval_dp07"
        dst = self.eval_dir / "DP-07"
        dst.mkdir(parents=True, exist_ok=True)
        src = ROOT / "tests" / "eval" / "dp" / "DP-07" / "cases.jsonl"
        dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        rows = [
            json.dumps({"key": cassette_question_key("DP-07", c["subject"], c["options"], seed=s), "choice": c["expected"], "confidence": 0.95})
            for c in load_eval_cases(src, expected_dp_id="DP-07")
            for s in (0, 1)
        ]
        dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def test_rail_b_skips_rail_a_gateway_completely(self) -> None:
        calls: list[dict[str, Any]] = []

        def fake_transport(req: dict[str, Any]) -> dict[str, Any]:
            calls.append(req)
            return {"choice": "pass", "confidence": 0.95}

        gw = UnifiedJevGateway(transport_call=fake_transport, rail_a=True, api_key="test-key")
        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw, eval_dir=self.eval_dir)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "b"}):
            res = svc.resolve_verification_rail([self.page_a, self.page_b])
        self.assertEqual(calls, [])
        self.assertEqual(res["configured_mode"], "b")
        self.assertEqual(res["effective_rail"], "rail_b")
        self.assertEqual(res["rail_fallback_reason"], "")
        self.assertTrue(res["requires_critic_job"])

    def test_auto_mode_without_key_uses_rail_b_with_no_fallback_error(self) -> None:
        gw = UnifiedJevGateway(transport_call=None, rail_a=True, api_key=None)
        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "auto"}):
            res = svc.resolve_verification_rail([self.page_a])
        self.assertEqual(res["configured_mode"], "auto")
        self.assertEqual(res["effective_rail"], "rail_b")
        self.assertEqual(res["rail_fallback_reason"], "")
        self.assertTrue(res["requires_critic_job"])

    def test_rail_a_verified_verdict_is_used_when_configured(self) -> None:
        def fake_transport(req: dict[str, Any]) -> dict[str, Any]:
            return {"choice": "pass", "confidence": 0.91, "rationale": "verified"}

        gw = UnifiedJevGateway(transport_call=fake_transport, rail_a=True, api_key="test-key")
        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw, eval_dir=self.eval_dir)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            res = svc.resolve_verification_rail([self.page_a])
        self.assertEqual(res["configured_mode"], "a")
        self.assertEqual(res["effective_rail"], "rail_a")
        self.assertEqual(res["rail_fallback_reason"], "")
        self.assertFalse(res["requires_critic_job"])
        self.assertEqual(res["verdicts"][PAGE_A]["choice"], "pass")
        self.assertEqual(res["verdicts"][PAGE_A]["rail"], "rail_a")

    def test_rail_a_missing_key_or_transport_error_falls_back_to_rail_b_never_pass(self) -> None:
        # 1) Mode 'a' without key -> key_missing
        gw_no_key = UnifiedJevGateway(transport_call=None, rail_a=True, api_key=None)
        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_no_key)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            res = svc.resolve_verification_rail([self.page_a])
        self.assertEqual(res["effective_rail"], "rail_b")
        self.assertEqual(res["rail_fallback_reason"], "key_missing")
        self.assertTrue(res["requires_critic_job"])
        self.assertNotEqual(res["verdicts"].get(PAGE_A, {}).get("choice"), "pass")

        # 2) Transport timeout -> timeout fallback, never pass
        def timeout_transport(_req: dict[str, Any]) -> dict[str, Any]:
            raise TimeoutError("judge timed out")

        gw_timeout = UnifiedJevGateway(transport_call=timeout_transport, rail_a=True, api_key="test-key")
        svc_t = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_timeout, eval_dir=self.eval_dir)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            res_t = svc_t.resolve_verification_rail([self.page_a])
        self.assertEqual(res_t["effective_rail"], "rail_b")
        self.assertEqual(res_t["rail_fallback_reason"], "timeout")
        self.assertTrue(res_t["requires_critic_job"])

        # 3) Low confidence (< 0.60) -> abstain fallback, never pass
        def low_conf_transport(_req: dict[str, Any]) -> dict[str, Any]:
            return {"choice": "pass", "confidence": 0.42}

        gw_low = UnifiedJevGateway(transport_call=low_conf_transport, rail_a=True, api_key="test-key")
        svc_l = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_low, eval_dir=self.eval_dir)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "auto"}):
            res_l = svc_l.resolve_verification_rail([self.page_a])
        self.assertEqual(res_l["effective_rail"], "rail_b")
        self.assertEqual(res_l["rail_fallback_reason"], "abstain")
        self.assertTrue(res_l["requires_critic_job"])

    def test_resolve_rail_a_classifies_direct_gateway_exceptions_and_missing_key(self) -> None:
        class ExplodingGateway:
            rail_a = True
            api_key = "k"

            def evaluate_decision(self, *_args: Any, **_kwargs: Any) -> JevVerdict:
                raise TimeoutError("socket timeout")

        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            verified, reason = resolve_rail_a(
                self.ws,
                "DP-07",
                {"page": PAGE_A},
                min_confidence=0.60,
                pass_choice="pass",
                valid_choices=("pass", "fail"),
                jev_gateway=ExplodingGateway(),
                eval_dir=self.eval_dir,
            )
            self.assertIsNone(verified)
            self.assertEqual(reason, "timeout")

            gw_disabled = UnifiedJevGateway(rail_a=False, api_key=None)
            verified2, reason2 = resolve_rail_a(
                self.ws,
                "DP-07",
                {"page": PAGE_A},
                min_confidence=0.60,
                pass_choice="pass",
                valid_choices=("pass", "fail"),
                jev_gateway=gw_disabled,
            )
            self.assertIsNone(verified2)
            self.assertEqual(reason2, "key_missing")

    def test_rail_b_skips_gateway_while_rail_a_invokes_gateway(self) -> None:
        calls: list[str] = []

        class RecordingGateway:
            rail_a = True
            api_key = "test-key"

            def evaluate_decision(self, dp_id: str, *_args: Any, **_kwargs: Any) -> JevVerdict:
                calls.append(dp_id)
                return JevVerdict(decision_point=dp_id, choice="pass", confidence=0.92, verified=True, rail="rail_a")

        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=RecordingGateway(), eval_dir=self.eval_dir)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "b"}):
            res_b = svc.resolve_verification_rail([self.page_a])
        self.assertEqual(calls, [])
        self.assertEqual(res_b["effective_rail"], "rail_b")
        self.assertTrue(res_b["requires_critic_job"])

        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            res_a = svc.resolve_verification_rail([self.page_a])
        self.assertEqual(calls, ["DP-07"])
        self.assertEqual(res_a["effective_rail"], "rail_a")
        self.assertFalse(res_a["requires_critic_job"])
        self.assertEqual(svc.evaluate_specialist_rubrics([self.page_a]), {PAGE_A: "pass"})
        self.assertFalse(hasattr(svc, "last_rail_fallback_reasons"))

    def test_resolve_verification_rail_fails_closed_on_empty_missing_and_escaping_pages(self) -> None:
        gw_no_key = UnifiedJevGateway(transport_call=None, rail_a=True, api_key=None)
        svc_no_key = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_no_key)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            res_a = svc_no_key.resolve_verification_rail([])
        self.assertEqual(res_a["effective_rail"], "rail_b")
        self.assertEqual(res_a["rail_fallback_reason"], "key_missing")
        self.assertTrue(res_a["requires_critic_job"])

        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "auto"}):
            res_auto = svc_no_key.resolve_verification_rail([])
        self.assertEqual(res_auto["effective_rail"], "rail_b")
        self.assertEqual(res_auto["rail_fallback_reason"], "")
        self.assertTrue(res_auto["requires_critic_job"])

        gw_with_key = UnifiedJevGateway(
            transport_call=lambda _req: {"choice": "pass", "confidence": 0.95},
            rail_a=True,
            api_key="test-key",
        )
        svc_key = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_with_key)
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            res_empty_keyed = svc_key.resolve_verification_rail([])
        self.assertEqual(res_empty_keyed["effective_rail"], "rail_b")
        self.assertEqual(res_empty_keyed["rail_fallback_reason"], "abstain")
        self.assertTrue(res_empty_keyed["requires_critic_job"])

        # Missing page file must raise SchemaError, never silently verify empty string
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            with self.assertRaises(SchemaError) as missing_exc:
                svc_key.resolve_verification_rail([self.ws / "architecture/missing.md"])
        self.assertEqual(missing_exc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        # Directory instead of regular file must raise SchemaError
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            with self.assertRaises(SchemaError) as dir_exc:
                svc_key.resolve_verification_rail([self.ws / "architecture"])
        self.assertEqual(dir_exc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        # Escaping relative or outside absolute path must raise SecurityError
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        outside_file = Path(outside.name) / "escape.md"
        outside_file.write_text("# Escape\n", encoding="utf-8")
        for bad_path in ("../escape.md", outside_file):
            with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
                with self.assertRaises(SecurityError) as sec_exc:
                    svc_key.resolve_verification_rail([bad_path])
            self.assertEqual(sec_exc.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_resolve_rail_a_classifies_unknown_choice_as_malformed(self) -> None:
        class WeirdChoiceGateway:
            rail_a = True
            api_key = "test-key"

            def __init__(self, choice: str) -> None:
                self._choice = choice

            def evaluate_decision(self, dp_id: str, *_args: Any, **_kwargs: Any) -> JevVerdict:
                return JevVerdict(decision_point=dp_id, choice=self._choice, confidence=0.95, verified=True, rail="rail_a")

        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            verified, reason = resolve_rail_a(
                self.ws,
                "DP-07",
                {"page": PAGE_A},
                min_confidence=0.60,
                pass_choice="pass",
                valid_choices=("pass", "fail"),
                jev_gateway=WeirdChoiceGateway("maybe"),
                eval_dir=self.eval_dir,
            )
            self.assertIsNone(verified)
            self.assertEqual(reason, "malformed")

            verified_abs, reason_abs = resolve_rail_a(
                self.ws,
                "DP-07",
                {"page": PAGE_A},
                min_confidence=0.60,
                pass_choice="pass",
                valid_choices=("pass", "fail"),
                jev_gateway=WeirdChoiceGateway("abstain"),
                eval_dir=self.eval_dir,
            )
            self.assertIsNone(verified_abs)
            self.assertEqual(reason_abs, "abstain")


class TestStage4Rework(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        _write_page(self.ws, PAGE_A, _valid_page_body("Page A"))
        _write_page(self.ws, PAGE_B, _valid_page_body("Page B"))

    def _exhaust_lineage(self) -> CriticLineage:
        lineage = CriticLineage(self.ws, REPO)
        for idx in range(1, MAX_HEAL_ROUNDS + 2):
            _write_page(self.ws, PAGE_A, _valid_page_body(f"Page A rev {idx}"))
            out = lineage.accept("review:critic", "spec-critic-agent", _critic_payload("FAIL", [PAGE_A]))
            if idx <= MAX_HEAL_ROUNDS:
                self.assertEqual(out["status"], "REWORK")
                self.assertEqual(out["reopen"], [PAGE_A])
            else:
                self.assertEqual(out["status"], "EXHAUSTED")
                self.assertEqual(out["reopen"], [])
        return lineage

    def test_round4_exhaustion_raises_selection_without_accept_option(self) -> None:
        self.assertEqual(VERIFY_MAX_HEAL_ROUNDS, 3)
        self.assertEqual(MAX_HEAL_ROUNDS, 3)
        self.assertEqual(MAX_EXTRA_ROUNDS, 1)
        lineage = CriticLineage(self.ws, REPO)
        with self.assertRaises(SchemaError) as caught:
            lineage.accept(
                "review:critic",
                "spec-critic-agent",
                {
                    "schema_version": "ReviewCriticResult/v1",
                    "status": "COMPLETED",
                    "verdict": "FAIL",
                    "findings": [{"severity": "major", "error_code": "ERR-SPINE-INCOMPLETE", "message": "missing target"}],
                },
            )
        self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        lineage = self._exhaust_lineage()
        st = lineage.status()
        self.assertEqual(st["state"], "EXHAUSTED")
        self.assertEqual(st["failing_pages"], [PAGE_A])
        q = rework_exhausted_question(
            st["failing_pages"],
            attempt=4,
            rounds_used=MAX_HEAL_ROUNDS,
            findings=[{"finding_id": "F-1", "target_page": PAGE_A, "issue_code": "ERR-SPINE-INCOMPLETE"}],
        )
        self.assertEqual(q["id"], REWORK_EXHAUSTED_QUESTION_ID)
        self.assertEqual(q["type"], "SELECTION")
        option_ids = [o["option_id"] for o in q["options"]]
        self.assertEqual(tuple(option_ids), REWORK_EXHAUSTED_OPTIONS)
        self.assertNotIn("accept", option_ids)
        self.assertNotIn("accept_with_findings", option_ids)
        self.assertNotIn(".aaf/", q["prompt"])

    def test_rework_exhausted_question_shape(self) -> None:
        q = rework_exhausted_question([PAGE_A], attempt=4, rounds_used=3)
        self.assertEqual(q["type"], "SELECTION")
        self.assertEqual(q["id"], REWORK_EXHAUSTED_QUESTION_ID)
        self.assertEqual([o["option_id"] for o in q["options"]], ["extra_round", "stop"])

    def test_resolve_rework_exhausted_stop_records_person_decision_and_recovery(self) -> None:
        self._exhaust_lineage()
        fsm = RunFSM(ROOT / "contracts", self.ws)
        fsm.transition_to("BLOCKED_NEEDS_HUMAN", "rework exhausted", expected_version=fsm.state_version)
        res = resolve_rework_exhausted(self.ws, "stop", contracts_repo=REPO, fsm=fsm)
        self.assertEqual(res["decision"], "stop")
        self.assertEqual(res["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertTrue(res["recovery"]["next_command"])
        self.assertEqual(fsm.current_state, "BLOCKED_NEEDS_HUMAN")
        self.assertEqual(pending_pages(self.ws), [])
        status = CriticLineage(self.ws, REPO).status()
        self.assertEqual(status["exhaustion_decision"], "stop")
        self.assertFalse(status["can_grant_extra_round"])
        dec = json.loads((self.ws / ".aaf" / "decisions" / "rework-exhausted-attempt-4.json").read_text(encoding="utf-8"))
        self.assertEqual((dec["choice"], dec["decision_source"], dec["status"]), ("stop", "person", "DECIDED"))

    def test_resolve_rework_exhausted_extra_round_grants_only_one_round_and_reopens_only_failing_pages(self) -> None:
        lineage = self._exhaust_lineage()
        fsm = RunFSM(ROOT / "contracts", self.ws)
        fsm.transition_to("BLOCKED_NEEDS_HUMAN", "rework exhausted", expected_version=fsm.state_version)

        res = resolve_rework_exhausted(self.ws, "extra_round", contracts_repo=REPO, fsm=fsm)
        self.assertEqual(res["decision"], "extra_round")
        self.assertEqual(res["reopened_pages"], [PAGE_A])
        self.assertEqual(res["extra_rounds_granted"], 1)
        self.assertEqual(res["remaining_extra_rounds"], 0)
        self.assertEqual(fsm.current_state, "STAGE3_WAVE_AUTHORING")
        self.assertEqual(pending_pages(self.ws), [PAGE_A])
        self.assertNotIn(PAGE_B, pending_pages(self.ws))

        dec = json.loads((self.ws / ".aaf" / "decisions" / "rework-exhausted-attempt-4.json").read_text(encoding="utf-8"))
        self.assertEqual((dec["choice"], dec["decision_source"], dec["status"]), ("extra_round", "person", "DECIDED"))

        # Extra round fails again -> immediately EXHAUSTED, no 2nd extra round permitted
        _write_page(self.ws, PAGE_A, _valid_page_body("Page A rev 5"))
        out5 = lineage.accept("review:critic", "spec-critic-agent", _critic_payload("FAIL", [PAGE_A]))
        self.assertEqual(out5["status"], "EXHAUSTED")
        self.assertEqual(out5["reopen"], [])
        st5 = lineage.status()
        self.assertEqual(st5["state"], "EXHAUSTED")
        self.assertEqual(st5["extra_rounds_granted"], 1)
        self.assertFalse(st5["can_grant_extra_round"])
        with self.assertRaises(PipelineError) as caught:
            lineage.grant_extra_round()
        self.assertEqual(caught.exception.code, "ERR-CRITIC-REWORK-EXHAUSTED")

    def test_resolve_rework_exhausted_rejects_unknown_option(self) -> None:
        self._exhaust_lineage()
        with self.assertRaises(PipelineError) as caught:
            resolve_rework_exhausted(self.ws, "accept_with_findings", contracts_repo=REPO)
        self.assertEqual(caught.exception.code, "ERR-INTERACTION-OPTION-UNKNOWN")

    def test_critic_lineage_fails_closed_on_tampered_extra_rounds_and_decisions(self) -> None:
        lineage = self._exhaust_lineage()
        lineage_file = self.ws / ".aaf" / "reviews" / "critic-lineage.json"
        base_doc = json.loads(lineage_file.read_text(encoding="utf-8"))

        for bad_extra in (2, 99, True, -5, "1", 1.5):
            tampered = dict(base_doc, extra_rounds_granted=bad_extra)
            lineage_file.write_text(json.dumps(tampered), encoding="utf-8")
            with self.assertRaises(StateCorruptError) as caught:
                lineage.extra_rounds_granted()
            self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")
            with self.assertRaises(StateCorruptError) as caught_st:
                lineage.status()
            self.assertEqual(caught_st.exception.code, "ERR-STATE-CORRUPT")

        # Raw NaN JSON token
        nan_json = json.dumps(base_doc)[:-1] + ', "extra_rounds_granted": NaN}'
        lineage_file.write_text(nan_json, encoding="utf-8")
        with self.assertRaises(StateCorruptError) as caught_nan:
            lineage.extra_rounds_granted()
        self.assertEqual(caught_nan.exception.code, "ERR-STATE-CORRUPT")

        # Tampered exhaustion_decisions: non-list and list with non-mapping item
        for bad_decisions in ("corrupt", {"decision": "stop"}, ["stop"]):
            tampered_dec = dict(base_doc, exhaustion_decisions=bad_decisions)
            lineage_file.write_text(json.dumps(tampered_dec), encoding="utf-8")
            with self.assertRaises(StateCorruptError) as caught_dec:
                lineage.exhaustion_decisions()
            self.assertEqual(caught_dec.exception.code, "ERR-STATE-CORRUPT")
            with self.assertRaises(StateCorruptError) as caught_dec_st:
                lineage.status()
            self.assertEqual(caught_dec_st.exception.code, "ERR-STATE-CORRUPT")

    def test_critic_lineage_rejects_empty_findings_and_traversal_targets(self) -> None:
        lineage = CriticLineage(self.ws, REPO)
        with self.assertRaises(SchemaError) as empty_exc:
            lineage.accept(
                "review:critic",
                "spec-critic-agent",
                {
                    "schema_version": "ReviewCriticResult/v1",
                    "status": "COMPLETED",
                    "verdict": "FAIL",
                    "findings": [],
                },
            )
        self.assertEqual(empty_exc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        with self.assertRaises(SecurityError) as trav_exc:
            lineage.accept(
                "review:critic",
                "spec-critic-agent",
                {
                    "schema_version": "ReviewCriticResult/v1",
                    "status": "COMPLETED",
                    "verdict": "FAIL",
                    "findings": [
                        {
                            "finding_id": "F-esc",
                            "target_page": "../escape.md",
                            "severity": "major",
                            "error_code": "ERR-SPINE-INCOMPLETE",
                            "message": "x",
                        }
                    ],
                },
            )
        self.assertEqual(trav_exc.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_step_blocked_response_reports_three_of_three_rework_rounds(self) -> None:
        lineage = self._exhaust_lineage()
        fsm = RunFSM(ROOT / "contracts", self.ws)
        fsm.transition_to("BLOCKED_NEEDS_HUMAN", "rework exhausted", expected_version=fsm.state_version)

        class _Envelope:
            def __init__(self, question: dict[str, Any]) -> None:
                self._q = question

            def to_dict(self) -> dict[str, Any]:
                return {"action": "ASK_USER", "question": self._q}

        class _FakeLeader:
            def ask(self, _stage: str, question: dict[str, Any]) -> _Envelope:
                return _Envelope(question)

        class _FakeStageExec:
            def __init__(self, critic: CriticLineage) -> None:
                self.critic = critic

            def artifacts_summary(self) -> dict[str, Any]:
                return {}

        class _FakeRunService:
            def __init__(self) -> None:
                self.stage_execution = _FakeStageExec(lineage)
                self.leader = _FakeLeader()
                self.contracts_repo = REPO
                self.fsm = fsm

        resp = step_blocked_response(_FakeRunService(), selected_harness="dsh")
        self.assertEqual(resp["status"], "AWAITING_USER")
        question = resp["action"]["question"]
        self.assertEqual(question["rounds_used"], MAX_HEAL_ROUNDS)
        self.assertIn("after 3 of 3 rework rounds", question["prompt"])
        self.assertNotIn("after 4 of 3", question["prompt"])

    def test_critic_lineage_fails_closed_on_filesystem_tampering(self) -> None:
        lineage = self._exhaust_lineage()
        self.assertEqual(lineage.status()["state"], "EXHAUSTED")
        lineage_file = self.ws / ".aaf" / "reviews" / "critic-lineage.json"
        reviews_dir = lineage_file.parent

        # 1. Directory replacing critic-lineage.json must fail closed (never reset to NEEDS_CRITIC)
        lineage_file.unlink()
        lineage_file.mkdir()
        try:
            for call in (
                lineage.status,
                lineage.attempts,
                lineage.extra_rounds_granted,
                lineage.exhaustion_decisions,
                lineage.last_failing_pages,
            ):
                with self.assertRaises(StateCorruptError) as caught:
                    call()
                self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")
        finally:
            lineage_file.rmdir()

        # 2. NTFS junction (Windows) or symlink (POSIX) replacing critic-lineage.json or .aaf/reviews
        with tempfile.TemporaryDirectory() as external_tmp:
            ext_dir = Path(external_tmp) / "ext_reviews"
            ext_dir.mkdir()
            forged = ext_dir / "critic-lineage.json"
            forged.write_text(json.dumps({"schema_version": "aaf-critic-lineage/v1", "attempts": []}), encoding="utf-8")

            def _make_dir_link(link_path: Path, target_dir: Path) -> None:
                if os.name == "nt":
                    proc = subprocess.run(
                        ["cmd", "/c", "mklink", "/J", str(link_path), str(target_dir)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
                else:
                    os.symlink(target_dir, link_path, target_is_directory=True)

            # 2a. Junction/symlink at critic-lineage.json itself
            _make_dir_link(lineage_file, ext_dir)
            try:
                with self.assertRaises(StateCorruptError) as caught_j:
                    lineage.status()
                self.assertEqual(caught_j.exception.code, "ERR-STATE-CORRUPT")
                with self.assertRaises(StateCorruptError) as caught_ja:
                    lineage.attempts()
                self.assertEqual(caught_ja.exception.code, "ERR-STATE-CORRUPT")
            finally:
                if os.name == "nt":
                    os.rmdir(lineage_file)
                else:
                    lineage_file.unlink()

            # 2b. Junction/symlink at parent .aaf/reviews pointing to external dir with forged JSON
            shutil.rmtree(reviews_dir)
            _make_dir_link(reviews_dir, ext_dir)
            try:
                with self.assertRaises(StateCorruptError) as caught_pj:
                    lineage.status()
                self.assertEqual(caught_pj.exception.code, "ERR-STATE-CORRUPT")
            finally:
                if os.name == "nt":
                    os.rmdir(reviews_dir)
                else:
                    reviews_dir.unlink()

            # 2c. Parent .aaf/reviews replaced with a regular file
            reviews_dir.write_text("not a dir", encoding="utf-8")
            try:
                with self.assertRaises(StateCorruptError) as caught_pf:
                    lineage.status()
                self.assertEqual(caught_pf.exception.code, "ERR-STATE-CORRUPT")
            finally:
                reviews_dir.unlink()
                reviews_dir.mkdir()

            # 2d. File symlink (when supported by OS/privileges)
            symlink_created = False
            try:
                os.symlink(forged, lineage_file)
                symlink_created = True
            except OSError as exc:
                self.assertEqual(os.name, "nt", f"unexpected symlink failure on POSIX: {exc}")
            if symlink_created:
                try:
                    with self.assertRaises(StateCorruptError) as caught_sym:
                        lineage.status()
                    self.assertEqual(caught_sym.exception.code, "ERR-STATE-CORRUPT")
                finally:
                    lineage_file.unlink()

    def test_critic_lineage_fails_closed_on_tampered_attempts_and_fields(self) -> None:
        lineage = self._exhaust_lineage()
        lineage_file = self.ws / ".aaf" / "reviews" / "critic-lineage.json"
        base_doc = json.loads(lineage_file.read_text(encoding="utf-8"))

        # 1. Tampered root / attempts container shapes
        bad_docs: list[Any] = [
            [],
            "corrupt",
            42,
            {},
            {"schema_version": 123, "attempts": base_doc["attempts"]},
            {"schema_version": "bogus/v9", "attempts": base_doc["attempts"]},
            dict(base_doc, attempts="corrupt"),
            dict(base_doc, attempts=123),
            dict(base_doc, attempts={"bad": 1}),
            dict(base_doc, attempts=True),
            dict(base_doc, attempts=None),
            dict(base_doc, attempts=["not-a-dict"]),
            dict(base_doc, attempts=[123]),
            dict(base_doc, extra_rounds_granted=None),
            dict(base_doc, exhaustion_decisions=None),
        ]
        for idx, doc in enumerate(bad_docs):
            lineage_file.write_text(json.dumps(doc), encoding="utf-8")
            with self.subTest(case=f"root_{idx}"):
                with self.assertRaises(StateCorruptError) as caught:
                    lineage.status()
                self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")

        # 2. Tampered per-attempt fields (never untyped KeyError/TypeError)
        base_attempt = dict(base_doc["attempts"][-1])
        tampered_attempts: list[dict[str, Any]] = [
            {k: v for k, v in base_attempt.items() if k != "attempt"},
            dict(base_attempt, attempt=True),
            dict(base_attempt, attempt=0),
            dict(base_attempt, attempt="4"),
            {k: v for k, v in base_attempt.items() if k != "verdict"},
            dict(base_attempt, verdict="BOGUS"),
            dict(base_attempt, verdict=123),
            dict(base_attempt, verdict=["PASS"]),
            {k: v for k, v in base_attempt.items() if k != "pages_digest"},
            dict(base_attempt, pages_digest=123),
            dict(base_attempt, pages_digest=""),
            {k: v for k, v in base_attempt.items() if k != "findings"},
            dict(base_attempt, findings="corrupt"),
            dict(base_attempt, findings=123),
            dict(base_attempt, findings={"target_page": PAGE_A}),
            dict(base_attempt, findings=None),
            dict(base_attempt, findings=["bad"]),
            dict(base_attempt, findings=[{"target_page": 123}]),
            dict(base_attempt, parent_attempt=True),
            dict(base_attempt, parent_attempt=0),
            dict(base_attempt, agent_id=123),
            dict(base_attempt, triggered_by="corrupt"),
        ]
        for idx, bad_att in enumerate(tampered_attempts):
            doc = dict(base_doc, attempts=[*base_doc["attempts"][:-1], bad_att])
            lineage_file.write_text(json.dumps(doc), encoding="utf-8")
            with self.subTest(case=f"attempt_{idx}"):
                with self.assertRaises(StateCorruptError) as caught_s:
                    lineage.status()
                self.assertEqual(caught_s.exception.code, "ERR-STATE-CORRUPT")
                with self.assertRaises(StateCorruptError) as caught_p:
                    lineage.last_failing_pages()
                self.assertEqual(caught_p.exception.code, "ERR-STATE-CORRUPT")

        # 3. Tampered exhaustion_decisions entry fields
        valid_dec = {
            "attempt": base_attempt["attempt"],
            "decision": "stop",
            "pages_digest": base_attempt["pages_digest"],
        }
        bad_decisions = [
            [dict(valid_dec, attempt=True)],
            [dict(valid_dec, attempt=0)],
            [dict(valid_dec, decision="accept_with_findings")],
            [dict(valid_dec, decision=123)],
            [dict(valid_dec, pages_digest="")],
            [dict(valid_dec, pages_digest=123)],
            [dict(valid_dec, reopened_pages="corrupt")],
            [dict(valid_dec, reopened_pages=[123])],
            [dict(valid_dec, reopened_pages=None)],
        ]
        for idx, decs in enumerate(bad_decisions):
            doc = dict(base_doc, exhaustion_decisions=decs)
            lineage_file.write_text(json.dumps(doc), encoding="utf-8")
            with self.subTest(case=f"decision_{idx}"):
                with self.assertRaises(StateCorruptError) as caught_d:
                    lineage.exhaustion_decisions()
                self.assertEqual(caught_d.exception.code, "ERR-STATE-CORRUPT")
                with self.assertRaises(StateCorruptError) as caught_ds:
                    lineage.status()
                self.assertEqual(caught_ds.exception.code, "ERR-STATE-CORRUPT")


if __name__ == "__main__":
    unittest.main()
