"""Tests for P08-24 DP-CITE entailment audit wiring, ClassifierPort adapter, canaries, and run report counts."""

from __future__ import annotations

import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.read_models.run_report import (
    RUN_REPORT_REL,
    collect_run_report_records,
    render_run_report,
)
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.domain.models.decided import Decided, Origin
from architect_framework.domain.ports.classifier_port import (
    ClassificationQuestion,
    ClassificationRequest,
    ClassifierPort,
    OptionSpec,
)
from architect_framework.domain.specifications.task_specs import entailment as entailment_mod
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import (
    JevGatewayClassifierAdapter,
    UnifiedJevGateway,
)
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic
from tests.frame_support import pipeline_skill_fixture
from tests.test_user_view import forbidden

ROOT = Path(__file__).resolve().parents[1]
REPO = ContractRepository(ROOT)
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


def _write_page(ws: Path, rel: str, text: str) -> Path:
    target = ws / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _write_ledger(ws: Path, clauses: list[dict[str, Any]], **extra: Any) -> Path:
    aaf = ws / ".aaf"
    aaf.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema_version": "aaf-canonical-ledger/v1",
        "clauses": clauses,
        "normative_clauses": clauses,
        **extra,
    }
    path = aaf / "canonical-architecture-ledger.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _make_clause(cid: str, summary: str, file_rel: str = "docs/spec.md", line: int = 1) -> dict[str, Any]:
    return {
        "clause_id": cid,
        "summary": summary,
        "anchors": [{"file": file_rel, "line_start": line, "line_end": line, "sha256": "0" * 64}],
    }


def _page_with_claims(count: int, *, prefix: str = "FR", frontmatter: bool = False) -> str:
    lines: list[str] = []
    if frontmatter:
        lines.extend(["---", "title: Sample Architecture", "---"])
    lines.extend(["# Sample Architecture", ""])
    for i in range(1, count + 1):
        cid = f"{prefix}-{i:04d}"
        lines.append(f"The system MUST enforce constraint {i} [Derived: {cid}].")
    return "\n".join(lines) + "\n"


def _entailment_transport(
    claim_choices: dict[str, str] | None = None,
    *,
    canary_choice: str | None = None,
    calls: list[dict[str, Any]] | None = None,
):
    def _call(payload: dict[str, Any]) -> dict[str, Any]:
        if calls is not None:
            calls.append(dict(payload))
        qid = str(payload.get("question_id") or "")
        subject = str(payload.get("subject") or "")
        if qid == "canary_contradicts":
            return {"choice": canary_choice or "contradicts", "confidence": 0.95, "rationale": "canary"}
        if qid == "canary_unrelated":
            return {"choice": canary_choice or "unrelated", "confidence": 0.95, "rationale": "canary"}
        if claim_choices:
            for needle, chosen in claim_choices.items():
                if needle in subject:
                    return {"choice": chosen, "confidence": 0.92, "rationale": f"matched {needle}"}
        return {"choice": "entails", "confidence": 0.91, "rationale": "supported"}

    return _call


class TestDpCiteEntailmentAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-dp-cite-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()

    def test_dp_cite_contract_valid_and_conforms_to_policy_schema(self) -> None:
        contract_path = ROOT / "contracts" / "dp" / "DP-CITE.yml"
        self.assertTrue(contract_path.is_file(), "contracts/dp/DP-CITE.yml must exist")
        self.assertEqual(REPO.validate("dp/DP-CITE.yml"), [])
        data = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
        self.assertEqual(data["decision_point_id"], "DP-CITE")
        self.assertEqual(data["abstain_option"], "abstain")
        option_keys = [opt["key"] for opt in data["options"]]
        self.assertEqual(option_keys, ["entails", "contradicts", "unrelated", "abstain"])

    def test_classifier_port_adapter_over_jev_gateway_and_kernel_minting(self) -> None:
        calls: list[dict[str, Any]] = []
        gw = UnifiedJevGateway(
            transport_call=_entailment_transport({"MongoDB": "contradicts"}, calls=calls),
            rail_a=True,
            api_key="test-key",
        )
        adapter = JevGatewayClassifierAdapter(gw)
        self.assertIsInstance(adapter, ClassifierPort)
        self.assertIsInstance(gw, ClassifierPort)

        req = ClassificationRequest(
            decision_point_id="DP-CITE",
            state={"page": "architecture/p.md"},
            questions=(
                ClassificationQuestion(
                    question_id="entail_00",
                    prompt="Does quote 'No MongoDB' entail 'Uses MongoDB'?",
                    options=(
                        OptionSpec("entails", "entails"),
                        OptionSpec("contradicts", "contradicts"),
                        OptionSpec("unrelated", "unrelated"),
                        OptionSpec("abstain", "abstain"),
                    ),
                ),
            ),
            contract_hash="sha256:dp-cite-test",
        )
        decided = adapter.classify_closed_set(req)
        self.assertIsInstance(decided, Decided)
        self.assertEqual(decided.origin, Origin.JEV_CLASSIFIED)
        self.assertEqual(decided.value.verdicts["entail_00"].choice, "contradicts")
        self.assertTrue(decided.value.live_verified)
        self.assertEqual(len(calls), 1)
        self.assertEqual([o["id"] for o in calls[0]["options"]], ["entails", "contradicts", "unrelated", "abstain"])

        # Lazy resolution via app_ports.get_jev_gateway() works when gateway=None.
        prev = app_ports.bind_ports(jev_gateway=gw)
        try:
            lazy_adapter = JevGatewayClassifierAdapter()
            lazy_decided = lazy_adapter.classify_closed_set(req)
            self.assertEqual(lazy_decided.value.verdicts["entail_00"].choice, "contradicts")
        finally:
            app_ports.bind_ports(jev_gateway=prev.get("jev_gateway"))

        # Malformed choice outside closed options fails closed to abstain.
        bad_gw = UnifiedJevGateway(
            transport_call=lambda _p: {"choice": "pass", "confidence": 0.99},
            rail_a=True,
            api_key="test-key",
        )
        bad_decided = JevGatewayClassifierAdapter(bad_gw).classify_closed_set(req)
        self.assertEqual(bad_decided.value.verdicts["entail_00"].choice, "abstain")
        self.assertTrue(bad_decided.value.verdicts["entail_00"].abstained)
        self.assertEqual(bad_decided.value.calls[0]["rail_fallback_reason"], "malformed")

        # Kernel provenance boundary refuses non-kernel Decided instantiation.
        with self.assertRaises(PermissionError):
            Decided(
                value=decided.value,
                origin=Origin.JEV_CLASSIFIED,
                decision_point_id="DP-CITE",
                contract_hash="sha256:dp-cite-test",
                _mint_token=None,
            )

    def test_deterministic_hmac_sampling_per_run(self) -> None:
        clauses = [_make_clause(f"FR-{i:04d}", f"Source rule {i}.") for i in range(1, 13)]
        _write_ledger(self.ws, clauses)
        page = _write_page(self.ws, "architecture/01-global/overview.md", _page_with_claims(12))

        gw = UnifiedJevGateway(transport_call=_entailment_transport(), rail_a=True, api_key="test-key")
        svc1 = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw)
        svc2 = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw)

        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_a1 = svc1.audit_entailment([page], run_id="run-alpha")
            res_a2 = svc2.audit_entailment([page], run_id="run-alpha")
            self.assertEqual(res_a1["sampled_by_page"], res_a2["sampled_by_page"])
            sampled_alpha = res_a1["sampled_by_page"]["architecture/01-global/overview.md"]
            self.assertEqual(len(sampled_alpha), entailment_mod.ENTAILMENT_SAMPLE_SIZE)
            self.assertEqual(res_a1["claims_checked"], entailment_mod.ENTAILMENT_SAMPLE_SIZE)

            distinct_sets = {tuple(sampled_alpha)}
            for candidate_run in ("run-beta", "run-gamma", "run-delta", "run-epsilon"):
                other = svc1.audit_entailment([page], run_id=candidate_run)
                distinct_sets.add(tuple(other["sampled_by_page"]["architecture/01-global/overview.md"]))
            self.assertGreater(len(distinct_sets), 1, "HMAC sampling must vary across run IDs")

    def test_canary_injection_rate_and_missed_canary_discard_rail_b(self) -> None:
        clauses = [_make_clause(f"FR-{i:04d}", f"Source constraint {i}.") for i in range(1, 11)]
        _write_ledger(self.ws, clauses)
        pages = [
            _write_page(self.ws, f"architecture/02-domains/p{i:02d}.md", f"# Page {i}\n\nRule [Derived: FR-{i:04d}].\n")
            for i in range(1, 11)
        ]

        gw_ok = UnifiedJevGateway(transport_call=_entailment_transport(), rail_a=True, api_key="test-key")
        svc_ok = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_ok)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_default = svc_ok.audit_entailment(pages, run_id="run-can-1")
            expected_pages = math.ceil(10 * entailment_mod.CANARY_INJECTION_RATE)
            self.assertEqual(res_default["canary_injected"], expected_pages * 2)
            self.assertEqual(res_default["canary_caught"], expected_pages * 2)
            self.assertFalse(res_default["canary_missed"])
            self.assertEqual(res_default["effective_rail"], "rail_a")

            # Behavioural proof of CANARY_INJECTION_RATE constant (T11).
            with mock.patch("architect_framework.application.stages.stage4_entailment.CANARY_INJECTION_RATE", 0.50):
                with mock.patch.object(entailment_mod, "CANARY_INJECTION_RATE", 0.50):
                    res_half = svc_ok.audit_entailment(pages, run_id="run-can-1")
                    self.assertEqual(res_half["canary_injected"], 10)
            with mock.patch("architect_framework.application.stages.stage4_entailment.CANARY_INJECTION_RATE", 0.0):
                with mock.patch.object(entailment_mod, "CANARY_INJECTION_RATE", 0.0):
                    res_zero = svc_ok.audit_entailment(pages, run_id="run-can-1")
                    self.assertEqual(res_zero["canary_injected"], 0)

        # Missed canary: even if judge reported a real finding on another page, ALL DP-CITE answers are discarded!
        gw_rubber = UnifiedJevGateway(
            transport_call=_entailment_transport({"FR-0001": "contradicts"}, canary_choice="entails"),
            rail_a=True,
            api_key="test-key",
        )
        svc_rubber = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_rubber)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_missed = svc_rubber.audit_entailment(pages, run_id="run-can-miss")
        self.assertTrue(res_missed["canary_missed"])
        self.assertTrue(res_missed["answers_discarded"])
        self.assertEqual(res_missed["error_code"], "ERR-JUDGE-CANARY-MISSED")
        self.assertEqual(res_missed["effective_rail"], "rail_b")
        self.assertTrue(res_missed["requires_critic_job"])
        self.assertEqual(res_missed["findings"], [])
        self.assertEqual(res_missed["verdicts"], {})
        self.assertEqual(res_missed["claims_checked"], 0)

        decision_doc = json.loads((self.ws / ".aaf" / "decisions" / "DP-CITE.json").read_text(encoding="utf-8"))
        self.assertEqual(decision_doc["status"], "REVIEW_REQUESTED")
        self.assertEqual(decision_doc["error_code"], "ERR-JUDGE-CANARY-MISSED")
        self.assertTrue(decision_doc["canary_missed"])

    def test_confidence_boundary_comes_from_dp_or_explicit_override(self) -> None:
        _write_ledger(self.ws, [_make_clause("FR-0001", "Auth required.")])
        page = _write_page(self.ws, "architecture/auth.md", "# Auth\n\nAuth claim [Derived: FR-0001].\n")
        default = REPO.load_file("dp/DP-CITE.yml")["min_confidence"]
        for floor, score, rail in (
            (None, default - 0.01, "rail_b"),
            (None, default, "rail_a"),
            (None, default + 0.01, "rail_a"),
            (0.5, 0.55, "rail_a"),
            (0.9, 0.89, "rail_b"),
        ):
            with self.subTest(floor=floor, score=score), mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
                def transport(payload, confidence=score):
                    result = _entailment_transport()(payload)
                    if result["choice"] == "entails":
                        result["confidence"] = confidence
                    return result

                gateway = UnifiedJevGateway(transport_call=transport, rail_a=True, api_key="test-key")
                service = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gateway)
                result = service.audit_entailment([page], run_id="r-floor", min_confidence=floor)
                self.assertEqual(result["effective_rail"], rail)

    def test_abstain_and_transport_failures_fall_to_rail_b(self) -> None:
        _write_ledger(self.ws, [_make_clause("FR-0001", "Auth required.")])
        page = _write_page(self.ws, "architecture/auth.md", "# Auth\n\nAuth claim [Derived: FR-0001].\n")

        # 1. Mode b skips Rail A completely with zero transport calls.
        calls: list[dict[str, Any]] = []
        gw_b = UnifiedJevGateway(transport_call=_entailment_transport(calls=calls), rail_a=True, api_key="test-key")
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "b"}):
            res_b = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_b).audit_entailment([page], run_id="r-b")
        self.assertEqual(calls, [])
        self.assertEqual(res_b["effective_rail"], "rail_b")
        self.assertTrue(res_b["requires_critic_job"])
        self.assertFalse(res_b["canary_missed"])

        # 2. Mode a with missing key -> key_missing fallback to Rail B.
        gw_nokey = UnifiedJevGateway(transport_call=None, rail_a=True, api_key=None)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_nk = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_nokey).audit_entailment([page], run_id="r-nk")
        self.assertEqual(res_nk["effective_rail"], "rail_b")
        self.assertEqual(res_nk["rail_fallback_reason"], "key_missing")
        self.assertTrue(res_nk["requires_critic_job"])
        self.assertFalse(res_nk["canary_missed"])

        # 3. Transport timeout -> timeout fallback to Rail B, NOT ERR-JUDGE-CANARY-MISSED.
        def _timeout(_payload: dict[str, Any]) -> dict[str, Any]:
            raise TimeoutError("judge timeout")

        gw_to = UnifiedJevGateway(transport_call=_timeout, rail_a=True, api_key="test-key")
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_to = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_to).audit_entailment([page], run_id="r-to")
        self.assertEqual(res_to["effective_rail"], "rail_b")
        self.assertEqual(res_to["rail_fallback_reason"], "timeout")
        self.assertTrue(res_to["requires_critic_job"])
        self.assertFalse(res_to["canary_missed"])

        # 4. Judge abstains on real claim -> abstain fallback to Rail B, NOT ERR-JUDGE-CANARY-MISSED.
        gw_abs = UnifiedJevGateway(
            transport_call=_entailment_transport({"Auth required": "abstain"}),
            rail_a=True,
            api_key="test-key",
        )
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_abs = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_abs).audit_entailment([page], run_id="r-abs")
        self.assertEqual(res_abs["effective_rail"], "rail_b")
        self.assertEqual(res_abs["rail_fallback_reason"], "abstain")
        self.assertTrue(res_abs["requires_critic_job"])
        self.assertFalse(res_abs["canary_missed"])

    def test_findings_with_page_line_quote_counted_in_run_report(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        docs_spec = self.ws / "docs" / "spec.md"
        docs_spec.parent.mkdir(parents=True, exist_ok=True)
        docs_spec.write_text(
            "Line 1\n"
            "The system MUST NOT use MongoDB.\n"
            "Line 3\n"
            "Wire protocol is gRPC over HTTP/2.\n",
            encoding="utf-8",
        )
        _write_ledger(
            self.ws,
            [
                _make_clause("FR-0001", "The system MUST NOT use MongoDB.", "docs/spec.md", 2),
                _make_clause("FR-0002", "Wire protocol is gRPC over HTTP/2.", "docs/spec.md", 4),
            ],
        )
        rel_page = "architecture/02-domains/core/persistence.md"
        page = _write_page(
            self.ws,
            rel_page,
            "\n".join(
                [
                    "---",
                    "title: Persistence",
                    "---",
                    "# Persistence",
                    "",
                    "Primary datastore is MongoDB [Derived: FR-0001].",
                    "Transport uses raw FTP (docs/spec.md#L4).",
                ]
            )
            + "\n",
        )

        gw = UnifiedJevGateway(
            transport_call=_entailment_transport(
                {
                    "The system MUST NOT use MongoDB.": "contradicts",
                    "Wire protocol is gRPC over HTTP/2.": "unrelated",
                }
            ),
            rail_a=True,
            api_key="test-key",
        )
        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res = svc.resolve_verification_rail([page], dp_id="DP-CITE")

        self.assertEqual(res["effective_rail"], "rail_a")
        self.assertEqual(res["claims_checked"], 2)
        self.assertEqual(len(res["findings"]), 2)

        by_line = {f["line"]: f for f in res["findings"]}
        self.assertEqual(set(by_line), {6, 7})
        self.assertEqual(by_line[6]["page"], rel_page)
        self.assertEqual(by_line[6]["quote"], "The system MUST NOT use MongoDB.")
        self.assertEqual(by_line[6]["verdict"], "contradicts")
        self.assertEqual(by_line[7]["page"], rel_page)
        self.assertEqual(by_line[7]["quote"], "Wire protocol is gRPC over HTTP/2.")
        self.assertEqual(by_line[7]["verdict"], "unrelated")

        records = collect_run_report_records(self.ws, verified=False, failure_reason="entailment mismatch")
        self.assertEqual(records["checks"]["claims_checked"], 2)
        self.assertEqual(len(records["findings"]["open"]), 2)
        rendered = render_run_report(records)
        self.assertEqual(forbidden(rendered), [], rendered)
        self.assertIn("Claims checked against their quotes | 2 |", rendered)
        self.assertIn("(line 6)", rendered)
        self.assertIn("(line 7)", rendered)
        self.assertIn("The system MUST NOT use MongoDB.", rendered)

        # Re-auditing after fixing claims moves fixed findings into fixed_total.
        _write_page(
            self.ws,
            rel_page,
            "\n".join(
                [
                    "---",
                    "title: Persistence",
                    "---",
                    "# Persistence",
                    "",
                    "The system forbids MongoDB [Derived: FR-0001].",
                    "Wire protocol is gRPC over HTTP/2 (docs/spec.md#L4).",
                ]
            )
            + "\n",
        )
        gw_clean = UnifiedJevGateway(transport_call=_entailment_transport(), rail_a=True, api_key="test-key")
        svc_clean = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw_clean)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            res_fixed = svc_clean.audit_entailment([page], run_id=res["run_id"])
        self.assertEqual(res_fixed["findings"], [])
        self.assertEqual(res_fixed["claims_checked"], 2)
        fixed_records = collect_run_report_records(self.ws)
        self.assertEqual(fixed_records["findings"]["fixed_total"], 2)
        self.assertEqual(fixed_records["findings"]["open"], [])
        self.assertEqual(fixed_records["checks"]["claims_checked"], 2)

    def test_end_to_end_stage4_handler_and_finalize_run_report(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        gw = UnifiedJevGateway(transport_call=_entailment_transport(), rail_a=True, api_key="test-key")
        with (
            mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}),
            pipeline_skill_fixture(self.ws) as (fc, resolver),
        ):
            materialize_valid_pipeline_evidence(
                self.ws,
                contracts_repo=REPO,
                jev_gateway=gw,
                frame_catalog=fc,
                asset_resolver=resolver,
                run_id="run-s4-e2e",
            )
            runner = StageExecutionService(self.ws, contracts_repo=REPO, jev_gateway=gw)
            stage4_out = runner.execute_current_stage("STAGE4_VERIFICATION_AND_JEV", run_id="run-s4-e2e")
            self.assertIn("dp_cite", stage4_out)
            self.assertGreater(stage4_out["dp_cite"]["claims_checked"], 0)
            self.assertEqual(stage4_out["dp_cite"]["effective_rail"], "rail_a")

            pass_critic(self.ws, REPO)
            svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=gw)
            receipt = svc.finalize_and_sign_receipt("run-s4-e2e")
            self.assertEqual(receipt.status, "FINALIZED_DONE")
            self.assertEqual(svc.verify_completion_receipt()["status"], "VERIFIED")
            report_text = (self.ws / RUN_REPORT_REL).read_text(encoding="utf-8")
            self.assertIn(f"| Claims checked against their quotes | {stage4_out['dp_cite']['claims_checked']} |", report_text)

    def test_fail_closed_on_missing_escaping_pages_and_corrupt_ledger(self) -> None:
        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=UnifiedJevGateway(rail_a=False))
        with self.assertRaises(SchemaError) as missing_exc:
            svc.audit_entailment([self.ws / "architecture" / "missing.md"])
        self.assertEqual(missing_exc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        with self.assertRaises(SecurityError) as escape_exc:
            svc.audit_entailment(["../outside.md"])
        self.assertEqual(escape_exc.exception.code, "ERR-UNAUTHORIZED-WRITE")

        page = _write_page(self.ws, "architecture/p.md", "# P\n\nClaim [Derived: FR-0001].\n")
        (self.ws / ".aaf").mkdir(parents=True, exist_ok=True)
        (self.ws / ".aaf" / "canonical-architecture-ledger.json").write_text("{corrupt", encoding="utf-8")
        with self.assertRaises(SchemaError) as ledger_exc:
            svc.audit_entailment([page])
        self.assertEqual(ledger_exc.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        (self.ws / ".aaf" / "canonical-architecture-ledger.json").unlink()
        esc_page = _write_page(self.ws, "architecture/esc.md", "# Esc\n\nSee ../../secret.md#L1.\n")
        with self.assertRaises(SecurityError) as src_esc_exc:
            svc.audit_entailment([esc_page])
        self.assertEqual(src_esc_exc.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_injected_classifier_enforces_dp_confidence_and_closed_choices(self) -> None:
        from architect_framework.application.kernel.decision_mint import mint_decided
        from architect_framework.domain.ports.classifier_port import ClassifiedVerdict, QuestionVerdict

        _write_ledger(self.ws, [_make_clause("FR-0001", "Auth required.")])
        page = _write_page(self.ws, "architecture/auth.md", "# Auth\n\nAuth claim [Derived: FR-0001].\n")
        dp_floor = float(REPO.load_file("dp/DP-CITE.yml")["min_confidence"])
        seen_floors: list[float | None] = []

        class _InjectedClassifier:
            def __init__(self, claim_choice: str, claim_conf: Any) -> None:
                self._choice = claim_choice
                self._conf = claim_conf

            def classify_closed_set(self, request: ClassificationRequest) -> Decided[ClassifiedVerdict]:
                seen_floors.append(request.min_confidence)
                verdicts: dict[str, QuestionVerdict] = {}
                for q in request.questions:
                    if q.question_id == "canary_contradicts":
                        verdicts[q.question_id] = QuestionVerdict(q.question_id, "contradicts", 0.95, {"contradicts": 0.95}, False, False, "jev_live")
                    elif q.question_id == "canary_unrelated":
                        verdicts[q.question_id] = QuestionVerdict(q.question_id, "unrelated", 0.95, {"unrelated": 0.95}, False, False, "jev_live")
                    else:
                        verdicts[q.question_id] = QuestionVerdict(q.question_id, self._choice, self._conf, {self._choice: 1.0}, False, False, "jev_live")
                return mint_decided(
                    ClassifiedVerdict(decision_point_id=request.decision_point_id, verdicts=verdicts, live_verified=True),
                    origin=Origin.JEV_CLASSIFIED,
                    decision_point_id=request.decision_point_id,
                    contract_hash=request.contract_hash,
                    confidence=0.95,
                )

        svc = Stage4VerificationService(self.ws, contracts_repo=REPO, gateway=UnifiedJevGateway(rail_a=False))
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_DECISION_RAIL": "a"}):
            # Below DP-CITE floor is downgraded to abstain -> rail_b even if injected classifier did not mark abstained.
            low = svc.audit_entailment([page], run_id="r-inj-low", classifier=_InjectedClassifier("entails", dp_floor - 0.01))
            self.assertEqual(low["effective_rail"], "rail_b")
            self.assertEqual(low["claims_checked"], 0)

            # Out-of-set choice from injected classifier is downgraded to abstain -> rail_b.
            bad_choice = svc.audit_entailment([page], run_id="r-inj-bad", classifier=_InjectedClassifier("pass", 0.99))
            self.assertEqual(bad_choice["effective_rail"], "rail_b")
            self.assertEqual(bad_choice["claims_checked"], 0)

            # Valid choice at exact DP-CITE floor passes on rail_a.
            at_floor = svc.audit_entailment([page], run_id="r-inj-ok", classifier=_InjectedClassifier("entails", dp_floor))
            self.assertEqual(at_floor["effective_rail"], "rail_a")
            self.assertEqual(at_floor["claims_checked"], 1)

        self.assertEqual(seen_floors, [dp_floor, dp_floor, dp_floor])

    def test_verify_review_defaults_min_confidence_from_dp_contract(self) -> None:
        from architect_framework.application.stages.stage4_review_evidence import verify_review

        src = _write_page(self.ws, "docs/spec.md", "The system MUST enforce auth.\n")
        payload = {
            "dp_id": "DP-CITE",
            "verdicts": {
                "DP-CITE": {
                    "choice": "entails",
                    "confidence": 0.62,
                    "evidence_quotes": [{"path": str(src.relative_to(self.ws)), "line_start": 1, "line_end": 1, "quote": "The system MUST enforce auth."}],
                }
            },
        }
        # DP-CITE min_confidence is 0.65, so 0.62 fails when min_confidence is omitted.
        res_cite = verify_review(self.ws, payload, dp_id="DP-CITE")
        self.assertFalse(res_cite["valid"])
        # Same confidence passes for DP-07 (min_confidence 0.60).
        payload_dp07 = {
            "dp_id": "DP-07",
            "verdicts": {"DP-07": payload["verdicts"]["DP-CITE"]},
        }
        res_dp07 = verify_review(self.ws, payload_dp07, dp_id="DP-07")
        self.assertTrue(res_dp07["valid"], res_dp07["problems"])

    def test_utf16le_cited_source_decoded_cleanly(self) -> None:
        from architect_framework.application.stages.stage4_entailment_claims import extract_page_claims

        src = self.ws / "docs" / "requirements-utf16.md"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_bytes(b"\xff\xfe" + "Yêu cầu bảo mật hệ thống.\nDòng thứ hai.\n".encode("utf-16-le"))
        page_text = "# Yêu cầu\n\nHệ thống tuân thủ yêu cầu bảo mật (docs/requirements-utf16.md#L1).\n"
        claims = extract_page_claims(self.ws, "architecture/req.md", page_text, {}, None)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["quote"], "Yêu cầu bảo mật hệ thống.")
        self.assertEqual(claims[0]["evidence_ref"].doc_path, "docs/requirements-utf16.md")


if __name__ == "__main__":
    unittest.main()
