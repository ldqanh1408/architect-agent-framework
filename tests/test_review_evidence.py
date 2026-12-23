"""Tests for P08-03: Stage 0 and Stage 4 review evidence-quote verification and anti-rubber-stamp checks."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.stages.stage0_decision import Stage0Decision
from architect_framework.application.stages.stage0_evidence import ranking_problems, verify_evidence_quotes
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage4_verify import (
    Stage4VerificationService,
    verify_evidence,
    verify_review,
)
from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACTS_REPO = ContractRepository(REPO_ROOT)
PACKET_DOC = "Header line\nOrder service guarantees idempotent checkout.\nSource rule: MUST validate stock."


def _write_text(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _valid_page_body(title: str, extra: str = "") -> str:
    sections = "\n".join(f"## {i}. Section {i}\nContent for {title} section {i}.\n" for i in range(1, 11))
    return f"# {title}\n\n{extra}\n{sections}\n"


def _make_stage0_project(root: Path) -> None:
    _write_text(
        root,
        "README.md",
        "# Order Service\n\n---\n\n| Key | Value |\n|---|---|\n| Port | 8080 |\n\nHandles order checkout.\n",
    )
    _write_text(root, "requirements.txt", "fastapi==0.115.0\nuvicorn==0.30.0\n")


def _verdict_payload(
    dp_id: str,
    contract_hash: str,
    choice: str,
    quotes: list[dict[str, Any]],
    *,
    abstained: bool = False,
    confidence: float = 0.9,
) -> dict[str, Any]:
    return {
        "schema_version": "jev-verdict-contract/v16.4",
        "dp_id": dp_id,
        "contract_hash": contract_hash,
        "engine_kind": "harness_llm_subagent",
        "model_id": "reviewer-model",
        "verdicts": {
            dp_id: {
                "question_id": dp_id,
                "choice": choice,
                "confidence": confidence,
                "probabilities": {choice: confidence},
                "abstained": abstained,
                "low_confidence": False,
                "evidence_quotes": quotes,
                "rationale": "Grounded review verdict.",
            }
        },
    }


def _critic_payload(
    page_rel: str,
    verdict: str,
    *,
    quotes: list[dict[str, Any]] | None = None,
    findings: list[dict[str, Any]] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema_version": "ReviewCriticResult/v1",
        "status": "COMPLETED",
        "target_page": page_rel,
        "verdict": verdict,
        "findings": list(findings) if findings is not None else [],
        **extra,
    }
    if quotes is not None:
        payload["evidence_quotes"] = quotes
    return payload


def _make_packet(
    doc_text: str = PACKET_DOC, *, obligations: list[dict[str, Any]] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    packet = {
        "packet_digest": "pkt-123",
        "obligations": (
            [{"id": "OBL-1", "source": "SRC-1", "consumers": ["PAGE-1"]}] if obligations is None else obligations
        ),
        "documents": [
            {"artifact_id": "PAGE-1", "revision": "rev-1", "side": "candidate", "offset": 0, "text": doc_text}
        ],
        "required_evidence_ids": ["PAGE-1"],
        "required_baseline_pairs": [],
    }
    start = doc_text.index("Order service guarantees")
    end = start + len("Order service guarantees idempotent checkout.")
    good_ev = {"artifact_id": "PAGE-1", "revision": "rev-1", "start": start, "end": end, "quote": doc_text[start:end]}
    return packet, good_ev


def _packet_resp(
    coverage: list[dict[str, Any]], findings: list[dict[str, Any]] | None = None, **extra: Any
) -> dict[str, Any]:
    return {
        "packet_digest": "pkt-123",
        "completion": "complete",
        "coverage": coverage,
        "findings": [] if findings is None else findings,
        **extra,
    }


class ReviewEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        _make_stage0_project(self.root)
        self.role_of = FactExtractor(self.root, CONTRACTS_REPO).role_of

    def test_stage0_refuses_missing_or_fabricated_quote(self) -> None:
        """AC1: Stage 0 refuses fabricated quotes, missing files, traversal, and invalid goal quotes."""
        p_text, _ = verify_evidence_quotes(
            self.root, [{"doc_path": "README.md", "quote": "NONEXISTENT_PHRASE"}], goal="document order checkout"
        )
        self.assertTrue(any("does not appear" in p for p in p_text))

        p_goal, _ = verify_evidence_quotes(
            self.root, [{"doc_path": "goal", "quote": "missing goal text"}], goal="document order checkout"
        )
        self.assertTrue(any("goal quote" in p for p in p_goal))

        p_escape, _ = verify_evidence_quotes(
            self.root, [{"doc_path": "../outside.md", "quote": "anything"}], goal="document order checkout"
        )
        self.assertTrue(any("not a project file" in p for p in p_escape))

        catalog = FrameCatalog(self.root, REPO_ROOT)
        skill_choice = [a["skill_id"] for a in catalog.load_domain_archetypes()["archetypes"]][0]
        aaf_dir = self.root / ".aaf"
        aaf_dir.mkdir(parents=True, exist_ok=True)
        (aaf_dir / "source-facts.json").write_text(
            json.dumps({"facts": [{"kind": "goal", "value": "Handles order checkout"}]}), encoding="utf-8"
        )
        decision = Stage0Decision(
            self.root, aaf_dir, contracts_repo=CONTRACTS_REPO, frame_catalog=catalog, reviewer_rail=True
        )
        cands = [{"key": skill_choice, "label": skill_choice, "score": 1, "matched_signals": []}]
        decision.ladder().resolve("subj-sha", cands)
        dp01_hash = str(CONTRACTS_REPO.load_file("dp/DP-01.yml")["contract_hash"])
        req_quote = {"doc_path": "requirements.txt", "quote": "fastapi==0.115.0"}
        bad_payload = _verdict_payload(
            "DP-01", dp01_hash, skill_choice, [{"doc_path": "README.md", "quote": "FABRICATED_QUOTE"}, req_quote]
        )
        outcome = decision.accept_verdict("decide:DP-01", "reviewer-agent", bad_payload)
        self.assertEqual(outcome.status, "NEEDS_HUMAN")
        self.assertTrue(any("does not appear" in r for r in outcome.reasons))

        good_payload = _verdict_payload(
            "DP-01",
            dp01_hash,
            skill_choice,
            [{"doc_path": "README.md", "quote": "Handles order checkout."}, req_quote],
        )
        decision.ladder().resolve("subj-sha-2", cands)
        ok_outcome = decision.accept_verdict("decide:DP-01", "reviewer-agent", good_payload)
        self.assertEqual(ok_outcome.status, "DECIDED")
        self.assertEqual(ok_outcome.rail, "rail_b")

    def test_stage0_refuses_rubber_stamp_no_evidence_or_markup_quote(self) -> None:
        """AC2 & F5: Stage 0 refuses empty evidence/generator, Mapping quotes, whitespace/markup quotes, and abstains."""
        bad_inputs: list[Any] = [
            [],
            (x for x in []),
            {},
            {"doc_path": "README.md", "quote": "Handles order checkout."},
            [{"doc_path": "README.md", "quote": "   "}],
            [{"doc_path": "README.md", "quote": "|---|---|"}],
            [{"doc_path": "README.md", "quote": "---"}],
        ]
        for raw_quotes in bad_inputs:
            problems = ranking_problems(
                self.root,
                {"choice": "alpha", "evidence_quotes": raw_quotes},
                minimum_kinds=0,
                skills={"alpha"},
                role_of=self.role_of,
                goal="order service",
            )
            self.assertTrue(problems, f"expected refusal for {raw_quotes!r}")

        for mapping_quotes in ({}, {"doc_path": "README.md", "quote": "Handles order checkout."}):
            mapping_probs, _ = verify_evidence_quotes(self.root, mapping_quotes, require_non_empty=False)
            self.assertTrue(any("sequence of quote mappings" in p for p in mapping_probs))

        abstained = ranking_problems(
            self.root,
            {
                "choice": "alpha",
                "abstained": True,
                "evidence_quotes": [
                    {"doc_path": "README.md", "quote": "Handles order checkout."},
                    {"doc_path": "requirements.txt", "quote": "fastapi==0.115.0"},
                ],
            },
            minimum_kinds=1,
            skills={"alpha"},
            role_of=self.role_of,
            goal="order service",
        )
        self.assertTrue(abstained)

    def test_stage4_refuses_fabricated_quote_in_rail_b_and_critic_finding(self) -> None:
        """AC1: Stage 4 refuses fabricated quotes in Rail B verdicts, critic findings, and packet reviews."""
        page_rel = "architecture/00-plan/system-overview.md"
        _write_text(self.root, page_rel, _valid_page_body("System Overview", "The checkout service validates order totals."))
        svc = Stage4VerificationService(self.root, contracts_repo=CONTRACTS_REPO)

        with self.assertRaises(SchemaError) as bad_ev:
            svc.verify_evidence({"doc_path": page_rel, "quote": "NOT_IN_THE_PAGE"})
        self.assertEqual(bad_ev.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        dp07_hash = str(CONTRACTS_REPO.load_file("dp/DP-07.yml")["contract_hash"])
        bad_rail_b = _verdict_payload(
            "DP-07", dp07_hash, "met", [{"doc_path": page_rel, "quote": "INVENTED_SPAN_TEXT"}], confidence=0.91
        )
        rail_b_res = svc.verify_review(bad_rail_b, dp_id="DP-07")
        self.assertFalse(rail_b_res["valid"])
        self.assertNotEqual(rail_b_res["verdict"], "PASS")
        self.assertEqual(rail_b_res["status"], "INVALID")

        bad_critic_finding = _critic_payload(
            page_rel,
            "FAIL",
            findings=[
                {
                    "severity": "major",
                    "error_code": "ERR-SPINE-INCOMPLETE",
                    "message": "Contradiction detected.",
                    "target_page": page_rel,
                    "evidence_quotes": [{"doc_path": page_rel, "quote": "PHANTOM_CRITIC_QUOTE"}],
                }
            ],
        )
        critic_res = svc.verify_review(bad_critic_finding)
        self.assertFalse(critic_res["valid"])
        self.assertNotEqual(critic_res["verdict"], "PASS")
        self.assertTrue(any("does not appear" in p for p in critic_res["problems"]))

        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "b"}):
            rail_check = svc.resolve_verification_rail([self.root / page_rel], rail_b_verdict=bad_rail_b)
        self.assertFalse(rail_check["verdict_valid"])
        self.assertTrue(rail_check["requires_critic_job"])

        ok_critic = verify_review(
            self.root,
            _critic_payload(
                page_rel, "PASS", quotes=[{"doc_path": page_rel, "quote": "The checkout service validates order totals."}]
            ),
        )
        self.assertTrue(ok_critic["valid"])
        self.assertEqual(ok_critic["verdict"], "PASS")

    def test_stage4_refuses_rubber_stamp_verdict_with_no_evidence(self) -> None:
        """AC2 & F3: Stage 4 refuses rubber-stamp Rail B/critic verdicts and non-finite or out-of-range confidence."""
        page_rel = "architecture/00-plan/concern-inventory.md"
        _write_text(
            self.root, page_rel, _valid_page_body("Concern Inventory", "Order consistency invariant is documented.\n\n---")
        )
        svc = Stage4VerificationService(self.root, contracts_repo=CONTRACTS_REPO)

        for payload in (
            _critic_payload(page_rel, "PASS"),
            _critic_payload(page_rel, "PASS", quotes=[{"doc_path": page_rel, "quote": "---"}]),
            _critic_payload(
                page_rel,
                "FAIL",
                findings=[{"severity": "major", "error_code": "ERR-SPINE-INCOMPLETE", "message": "No quote.", "target_page": page_rel}],
            ),
        ):
            res = svc.verify_review(payload)
            self.assertFalse(res["valid"])
            self.assertEqual(res["status"], "INVALID")
            self.assertNotEqual(res["verdict"], "PASS")

        dp07_hash = str(CONTRACTS_REPO.load_file("dp/DP-07.yml")["contract_hash"])
        res_rail_b = svc.verify_review(_verdict_payload("DP-07", dp07_hash, "met", []), dp_id="DP-07")
        self.assertFalse(res_rail_b["valid"])
        self.assertNotEqual(res_rail_b["verdict"], "PASS")

        valid_quote = [{"doc_path": page_rel, "quote": "Order consistency invariant is documented."}]
        for bad_conf in (float("nan"), float("inf"), float("-inf"), 1.01, -0.1, 0.59):
            res_conf = svc.verify_review(
                _verdict_payload("DP-07", dp07_hash, "met", valid_quote, confidence=bad_conf),
                dp_id="DP-07",
                min_confidence=0.60,
            )
            self.assertFalse(res_conf["valid"], f"expected refusal for confidence={bad_conf!r}")
            self.assertEqual(res_conf["status"], "INVALID")
            self.assertEqual(res_conf["verdict"], "INVALID")
        for ok_conf in (0.60, 1.0):
            res_ok = svc.verify_review(
                _verdict_payload("DP-07", dp07_hash, "met", valid_quote, confidence=ok_conf),
                dp_id="DP-07",
                min_confidence=0.60,
            )
            self.assertTrue(res_ok["valid"], f"expected valid for confidence={ok_conf!r}")

        self_review = svc.verify_review(
            _critic_payload(page_rel, "PASS", quotes=valid_quote, agent_id="writer-1"), author_agent="writer-1"
        )
        self.assertFalse(self_review["valid"])
        self.assertTrue(any("author" in p for p in self_review["problems"]))

    def test_stage4_packet_review_checks_spans_and_verdict_consistency(self) -> None:
        """v4 sdd_core/review verify_evidence/verify_review semantics: span offset, pass-without-evidence, contradiction."""
        packet, good_ev = _make_packet()
        verify_evidence(self.root, good_ev, packet=packet)

        with self.assertRaises(SchemaError):
            verify_evidence(self.root, {**good_ev, "quote": "WRONG_TEXT"}, packet=packet)

        bad_res = verify_review(
            self.root, _packet_resp([{"obligation_id": "OBL-1", "status": "pass", "evidence": []}]), packet=packet
        )
        self.assertFalse(bad_res["valid"])
        self.assertNotEqual(bad_res["verdict"], "PASS")

        ok_res = verify_review(
            self.root, _packet_resp([{"obligation_id": "OBL-1", "status": "pass", "evidence": [good_ev]}]), packet=packet
        )
        self.assertTrue(ok_res["valid"])
        self.assertEqual(ok_res["verdict"], "PASS")

        conflict_res = verify_review(
            self.root,
            _packet_resp(
                [{"obligation_id": "OBL-1", "status": "pass", "evidence": [good_ev]}],
                [{"obligation_id": "OBL-1", "kind": "contradiction", "severity": "blocker", "inspected_ids": ["PAGE-1"], "evidence": [good_ev]}],
            ),
            packet=packet,
        )
        self.assertFalse(conflict_res["valid"])
        self.assertNotEqual(conflict_res["verdict"], "PASS")
        self.assertTrue(any("CONTRADICTION_ONE_SIDED" in p for p in conflict_res["problems"]))
        self.assertTrue(any("VERDICT_CONFLICT" in p for p in conflict_res["problems"]))

        fail_no_finding = verify_review(
            self.root, _packet_resp([{"obligation_id": "OBL-1", "status": "fail", "evidence": [good_ev]}]), packet=packet
        )
        self.assertFalse(fail_no_finding["valid"])
        self.assertTrue(any("FAIL_WITHOUT_FINDING" in p for p in fail_no_finding["problems"]))

        src_start = PACKET_DOC.index("Source rule:")
        src_ev = {"artifact_id": "PAGE-1", "revision": "rev-1", "start": src_start, "end": len(PACKET_DOC), "quote": PACKET_DOC[src_start:]}
        valid_fail = verify_review(
            self.root,
            _packet_resp(
                [{"obligation_id": "OBL-1", "status": "fail", "evidence": [good_ev]}],
                [{"obligation_id": "OBL-1", "kind": "contradiction", "severity": "major", "inspected_ids": ["PAGE-1"], "evidence": [good_ev, src_ev]}],
            ),
            packet=packet,
        )
        self.assertTrue(valid_fail["valid"])
        self.assertEqual(valid_fail["verdict"], "FAIL")

    def test_stage4_packet_review_fail_closed_hardening(self) -> None:
        """F1/F2/F4: Packet review refuses invalid coverage status, empty obligations, self-review, and non-list fields."""
        packet, good_ev = _make_packet()

        for bad_status in ("PASS", "ok", "skipped", None, 123):
            res = verify_review(
                self.root, _packet_resp([{"obligation_id": "OBL-1", "status": bad_status, "evidence": []}]), packet=packet
            )
            self.assertFalse(res["valid"], f"expected refusal for status={bad_status!r}")
            self.assertEqual(res["status"], "INVALID")
            self.assertEqual(res["verdict"], "INVALID")
            self.assertTrue(any("COVERAGE_STATUS_INVALID" in p for p in res["problems"]))

        empty_obl_packet, _ = _make_packet(obligations=[])
        empty_obl_res = verify_review(self.root, _packet_resp([]), packet=empty_obl_packet)
        self.assertFalse(empty_obl_res["valid"])
        self.assertEqual(empty_obl_res["status"], "INVALID")
        self.assertNotEqual(empty_obl_res["verdict"], "PASS")

        for key, val in (("agent_id", "writer-1"), ("reviewer", "WRITER-1")):
            self_res = verify_review(
                self.root,
                _packet_resp([{"obligation_id": "OBL-1", "status": "pass", "evidence": [good_ev]}], **{key: val}),
                packet=packet,
                author_agent="writer-1",
            )
            self.assertFalse(self_res["valid"])
            self.assertEqual(self_res["status"], "INVALID")
            self.assertTrue(any("author" in p for p in self_res["problems"]))

        for bad_val in (123, "not-a-list", {"artifact_id": "PAGE-1"}):
            cov_bad = verify_review(
                self.root, _packet_resp([{"obligation_id": "OBL-1", "status": "pass", "evidence": bad_val}]), packet=packet
            )
            self.assertFalse(cov_bad["valid"])
            self.assertEqual(cov_bad["status"], "INVALID")
            find_ev_bad = verify_review(
                self.root,
                _packet_resp(
                    [{"obligation_id": "OBL-1", "status": "fail", "evidence": [good_ev]}],
                    [{"obligation_id": "OBL-1", "kind": "missing", "severity": "major", "inspected_ids": ["PAGE-1"], "evidence": bad_val}],
                ),
                packet=packet,
            )
            self.assertFalse(find_ev_bad["valid"])
            self.assertEqual(find_ev_bad["status"], "INVALID")

        for bad_inspected in (123, "PAGE-1", {"PAGE-1": True}, [{"bad": 1}]):
            insp_bad = verify_review(
                self.root,
                _packet_resp(
                    [{"obligation_id": "OBL-1", "status": "fail", "evidence": [good_ev]}],
                    [{"obligation_id": "OBL-1", "kind": "missing", "severity": "major", "inspected_ids": bad_inspected, "evidence": [good_ev]}],
                ),
                packet=packet,
            )
            self.assertFalse(insp_bad["valid"])
            self.assertEqual(insp_bad["status"], "INVALID")

    def test_stage0_and_stage4_crlf_quotes_verified_against_disk_files(self) -> None:
        """LF-normalized quote comparison matches CRLF files and CRLF quotes cleanly."""
        crlf_path = self.root / "docs" / "crlf.md"
        crlf_path.parent.mkdir(parents=True, exist_ok=True)
        crlf_path.write_bytes(b"# CRLF Spec\r\nLine one.\r\nLine two.\r\n")

        problems, roles = verify_evidence_quotes(
            self.root, [{"doc_path": "docs/crlf.md", "quote": "Line one.\r\nLine two."}], role_of=self.role_of
        )
        self.assertEqual(problems, [])
        self.assertIn("document", roles)

        res = verify_review(
            self.root,
            _critic_payload("docs/crlf.md", "PASS", quotes=[{"doc_path": "docs/crlf.md", "quote": "Line one.\r\nLine two."}]),
        )
        self.assertTrue(res["valid"])
        self.assertEqual(res["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main()
