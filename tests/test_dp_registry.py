"""Tests for P08-02: SPEC_21 S21.4 DP contracts, DP-07 checklist verification, and zero dangling DP references."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.jev_cassette import cassette_question_key
from architect_framework.domain.models.isolated_prompt import IsolatedPrompt
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.jev_transport import DP_INSTRUCTIONS
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_PATH = ROOT / "tests" / "fixtures" / "dp" / "dp_cases.json"


def _passing_eval_dir(base: Path, dp_ids: tuple[str, ...]) -> Path:
    eval_root = base / "eval_dp"
    for dp_id in dp_ids:
        dst = eval_root / dp_id
        dst.mkdir(parents=True, exist_ok=True)
        src = ROOT / "tests" / "eval" / "dp" / dp_id / "cases.jsonl"
        dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        rows = [
            json.dumps({"key": cassette_question_key(dp_id, c["subject"], c["options"], seed=s), "choice": c["expected"], "confidence": 0.95})
            for c in load_eval_cases(src, expected_dp_id=dp_id)
            for s in (0, 1)
        ]
        dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return eval_root
TARGET_DPS = (
    "DP-01",
    "DP-05",
    "DP-TASK",
    "DP-CLASS",
    "DP-FORM",
    "DP-CLAUSE",
    "DP-CITE",
    "DP-COHERE",
    "DP-IMPACT",
    "DP-07",
)
DP_TOKEN_RE = re.compile(r"\bDP-(?:[0-9]{2}|TASK|CLASS|FORM|CLAUSE|CITE|COHERE|IMPACT|JUDGE)\b")
DP_RANGE_RE = re.compile(r"\bDP-([0-9]{2})\.\.([0-9]{2})\b")
DP_SLASH_RE = re.compile(r"\bDP-([0-9]{2})/([0-9]{2})\b")
SCAN_ROOTS = (
    "architect_framework",
    "contracts",
    "agents",
    "commands",
    "skills",
    "exported_skills",
    ".dsh",
    "scripts",
    "docs/operator",
    "docs/execution-paths.md",
)


class TestDpRegistry(unittest.TestCase):
    def test_all_s21_4_dps_exist_schema_caller_fixture_and_abstain(self) -> None:
        """AC1: Every S21.4 DP contract exists, validates schema, has a caller, fixture, and abstain behaviour."""
        from architect_framework.application import dp_registry

        repo = ContractRepository(ROOT)
        fixtures = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))["decision_points"]
        self.assertEqual(set(fixtures), set(TARGET_DPS))
        self.assertEqual(tuple(dp_registry.V1_DECISION_POINTS), TARGET_DPS)

        on_disk = {p.stem for p in (ROOT / "contracts" / "dp").glob("*.yml")}
        self.assertEqual(on_disk, set(TARGET_DPS))

        gateway_default = UnifiedJevGateway(rail_a=False)
        self.assertEqual(frozenset(gateway_default.VALID_DPS), frozenset(TARGET_DPS))
        for dp_id in TARGET_DPS:
            self.assertIn(dp_id, DP_INSTRUCTIONS, f"{dp_id} missing from jev_transport.DP_INSTRUCTIONS")

        with tempfile.TemporaryDirectory(prefix="aaf-dp-reg-") as tmp:
            ws = Path(tmp)
            eval_dir = _passing_eval_dir(ws, TARGET_DPS)
            for dp_id in TARGET_DPS:
                fx = fixtures[dp_id]
                rel = fx["contract_rel"]
                self.assertEqual(repo.violations_against("schemas/policy.schema.json#/$defs/dp-contract", repo.load_file(rel)), [])
                self.assertEqual(repo.validate(rel), [], f"Schema validation failed for {rel}")

                contract = dp_registry.load_dp_contract(repo, dp_id)
                self.assertEqual(contract["decision_point_id"], dp_id)
                self.assertEqual(contract["stage_code"], fx["stage_code"])
                self.assertEqual(contract["abstain_option"], "abstain")
                opt_keys = dp_registry.dp_option_keys(repo, dp_id)
                self.assertEqual(opt_keys, list(fx["expected_options"]))
                self.assertIn("abstain", opt_keys)

                policy = dp_registry.dp_policy(repo, dp_id, author_agent="system-architect-agent")
                self.assertEqual(policy.dp_id, dp_id)
                self.assertEqual(policy.contract_hash, contract["contract_hash"])

                # Caller + abstain behaviour when Rail A is off
                with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "b"}):
                    out_off = dp_registry.evaluate_dp_abstain(
                        ws / f"off_{dp_id}",
                        repo,
                        dp_id,
                        fx["abstain_subject"],
                        jev_gateway=gateway_default,
                    )
                self.assertEqual(out_off.status, "NEEDS_HUMAN")
                self.assertEqual(out_off.dp_id, dp_id)
                self.assertIsNotNone(out_off.question)

                # Caller + abstain behaviour when Rail A returns low confidence (< min_confidence)
                gw_low = UnifiedJevGateway(
                    transport_call=lambda _req, c=fx["positive_choice"]: {"choice": c, "confidence": 0.40},
                    rail_a=True,
                    api_key="test-key",
                )
                with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
                    out_low = dp_registry.evaluate_dp_abstain(
                        ws / f"low_{dp_id}",
                        repo,
                        dp_id,
                        fx["abstain_subject"],
                        jev_gateway=gw_low,
                        eval_dir=eval_dir,
                    )
                self.assertEqual(out_low.status, "NEEDS_HUMAN")
                self.assertEqual(out_low.rail_fallback_reason, "abstain")

            # Dangling/unknown DPs fail closed in both registry and gateway
            with self.assertRaises(SchemaError) as ctx:
                dp_registry.load_dp_contract(repo, "DP-02")
            self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

            transport_calls: list[dict[str, Any]] = []
            gw_spy = UnifiedJevGateway(
                transport_call=lambda req: (transport_calls.append(req) or {"choice": "pass", "confidence": 0.99}),
                rail_a=True,
                api_key="test-key",
            )
            bad_verdict = gw_spy.evaluate_decision("DP-02", {"text": "x"})
            self.assertEqual(bad_verdict.choice, "abstain")
            self.assertFalse(bad_verdict.verified)
            self.assertFalse(bad_verdict.is_pass)
            self.assertEqual(transport_calls, [])

    def test_dp07_per_item_checklist_behaviour(self) -> None:
        """Objective / AC1: Stage 4 evaluates DP-07 per checklist item (met/not_met/abstain) without executing validators."""
        from architect_framework.application.stages.stage4_verify import Stage4VerificationService

        repo = ContractRepository(ROOT)
        with tempfile.TemporaryDirectory(prefix="aaf-dp07-items-") as tmp:
            ws = Path(tmp)
            eval_dir = _passing_eval_dir(ws, ("DP-07",))
            page_rel = "architecture/02-domains/orders/api.md"
            page_path = ws / page_rel
            page_path.parent.mkdir(parents=True, exist_ok=True)
            page_path.write_text("# Orders API\n\n## 1. Overview\nOrder endpoints.\n", encoding="utf-8")

            checklist = [
                "Define request and response schemas for every endpoint.",
                "Specify idempotency key semantics on mutating endpoints.",
            ]
            completion_evidence = ["openapi_endpoint_table"]
            validators = ["python -c \"raise RuntimeError('validators must never execute')\""]

            # 1. Mixed Rail A responses: item 1 met, item 2 not_met, completion_evidence met
            def mixed_transport(req: dict[str, Any]) -> dict[str, Any]:
                subj = str(req.get("subject", ""))
                if "idempotency" in subj.lower():
                    return {"choice": "fail", "confidence": 0.91, "rationale": "Missing idempotency details"}
                return {"choice": "pass", "confidence": 0.93, "rationale": "Grounded"}

            svc_mixed = Stage4VerificationService(
                ws,
                contracts_repo=repo,
                gateway=UnifiedJevGateway(transport_call=mixed_transport, rail_a=True, api_key="test-key"),
                eval_dir=eval_dir,
            )
            with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
                res_mixed = svc_mixed.evaluate_dp07_checklist(
                    page_path,
                    slot_checklist=checklist,
                    completion_evidence=completion_evidence,
                    validators=validators,
                )
            self.assertEqual(res_mixed["dp_id"], "DP-07")
            self.assertEqual(res_mixed["validators_shown"], validators)
            self.assertEqual(len(res_mixed["items"]), 3)
            self.assertEqual(res_mixed["items"][0]["verdict"], "met")
            self.assertEqual(res_mixed["items"][1]["verdict"], "not_met")
            self.assertEqual(res_mixed["items"][2]["verdict"], "met")
            self.assertTrue(res_mixed["requires_reviewer"])
            self.assertEqual(len(res_mixed["findings"]), 1)
            self.assertIn("idempotency", res_mixed["findings"][0]["message"].lower())

            # 2. Rail A off -> every item abstains and requires_reviewer is True
            svc_off = Stage4VerificationService(
                ws,
                contracts_repo=repo,
                gateway=UnifiedJevGateway(rail_a=False),
            )
            with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "b"}):
                res_abstain = svc_off.evaluate_dp07_checklist(
                    page_path,
                    slot_checklist=checklist,
                    completion_evidence=completion_evidence,
                    validators=validators,
                )
            self.assertTrue(res_abstain["requires_reviewer"])
            self.assertTrue(all(item["verdict"] == "abstain" for item in res_abstain["items"]))

            # 3. All items met -> no findings, requires_reviewer False
            svc_pass = Stage4VerificationService(
                ws,
                contracts_repo=repo,
                gateway=UnifiedJevGateway(
                    transport_call=lambda _req: {"choice": "pass", "confidence": 0.95},
                    rail_a=True,
                    api_key="test-key",
                ),
                eval_dir=eval_dir,
            )
            with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
                res_pass = svc_pass.evaluate_dp07_checklist(
                    page_path,
                    slot_checklist=checklist,
                    completion_evidence=completion_evidence,
                    validators=validators,
                )
            self.assertFalse(res_pass["requires_reviewer"])
            self.assertEqual(res_pass["findings"], [])
            self.assertTrue(all(item["verdict"] == "met" for item in res_pass["items"]))

    def test_zero_dangling_or_prompt_only_dp_references(self) -> None:
        """AC2: Zero dangling or prompt-only DP ids remain in runtime, contracts, agents, skills, scripts, or docs."""
        offenders: dict[str, set[str]] = {}
        for entry in SCAN_ROOTS:
            base = ROOT / entry
            files = [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file())
            for path in files:
                rel = path.relative_to(ROOT).as_posix()
                if rel.startswith("architect_framework/console/") or "__pycache__" in path.parts:
                    continue
                if path.suffix.lower() not in {".py", ".md", ".yml", ".yaml", ".json", ".txt"}:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                found = set(DP_TOKEN_RE.findall(text))
                for start_s, end_s in DP_RANGE_RE.findall(text):
                    for num in range(int(start_s), int(end_s) + 1):
                        found.add(f"DP-{num:02d}")
                for left_s, right_s in DP_SLASH_RE.findall(text):
                    found.add(f"DP-{left_s}")
                    found.add(f"DP-{right_s}")
                dangling = sorted(found - set(TARGET_DPS))
                if dangling:
                    offenders[rel] = set(dangling)

        self.assertEqual(offenders, {}, f"Dangling/prompt-only DP references still present: {offenders}")

        # IsolatedPrompt boundary text names no DP id (SPEC_14 S14.12)
        isolated = IsolatedPrompt.build(system_instruction="Classify.", inputs={"a.md": "hello"})
        rendered = isolated.render()
        self.assertIsNone(DP_TOKEN_RE.search(rendered), f"IsolatedPrompt boundary must name no DP id: {rendered}")
        self.assertNotIn("DP_SCAN=", rendered)

        # Also validate contracts/dp/*.yml parses cleanly as YAML
        for dp_id in TARGET_DPS:
            data = yaml.safe_load((ROOT / "contracts" / "dp" / f"{dp_id}.yml").read_text(encoding="utf-8"))
            self.assertEqual(data["decision_point_id"], dp_id)


if __name__ == "__main__":
    unittest.main()
