"""P06-09: Stage 0 passport sections (facts_ref, assumptions, unknowns, decisions) with provenance.

Proves that facts, assumptions, unknowns, and decisions stay distinct in the persisted
passport with provenance, and that a missing load-bearing fact ends with an unknown
and a CLARIFICATION request rather than a synthesized default.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.gates import stage_gate
from architect_framework.application.stages.stage0_clarification import Stage0Clarification
from architect_framework.application.stages.stage0_evidence import (
    PassportAssumption,
    PassportDecisionRecord,
    PassportUnknown,
    build_decision_record,
    detect_load_bearing_unknowns,
    resolve_unknown_as_assumption,
)
from architect_framework.application.stages.stage0_facts import FactExtractor, FactsRef, facts_ref_for
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.test_stage0_paid_skill_archetypes import add_domain_leaf, make_plugin_root

REPO_ROOT = Path(__file__).resolve().parent.parent
PASSPORT_SCHEMA = "schemas/policy.schema.json#/$defs/project-passport"


class TestStage0Passport(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-test-stage0-passport-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = ContractRepository(REPO_ROOT)

    def _make_single_match_plugin(self) -> Path:
        plugin = make_plugin_root(self.root / "plugin")
        sel = {"conditions": [{"id": "dep", "kind": "dependency", "any_of": ["ledger-core"]}]}
        add_domain_leaf(plugin, "alpha-ledger-architect", ["ledger"], "Ledger role", sel)
        return plugin

    def _server_with_plugin(self, ws: Path, plugin: Path) -> ArchitectMcpServer:
        server = ArchitectMcpServer(ws, harness="dsh", reviewer_rail=False)
        catalog = FrameCatalog(ws, plugin)
        server.frame_catalog = catalog
        server.stage_execution.frame_catalog = catalog
        app_ports.bind_ports(
            contract_repo=server.contracts_repo,
            jev_gateway=server.jev_gateway,
            scanner=SecretScanner(),
            frame_catalog=catalog,
            asset_resolver=server.asset_resolver,
            harness_registry=server.harness_registry,
        )
        return server

    def test_passport_sections_are_distinct_with_provenance(self) -> None:
        plugin = self._make_single_match_plugin()
        ws = self.root / "ws-full"
        (ws / "src" / "billing").mkdir(parents=True)
        (ws / "src" / "billing" / "__init__.py").write_text("", encoding="utf-8")
        (ws / "docs").mkdir(parents=True)
        (ws / "docs" / "billing.md").write_text("# Billing\nCore billing context.\n", encoding="utf-8")
        (ws / "requirements.txt").write_text("ledger-core==1.0\n", encoding="utf-8")

        service = Stage0ProbeService(
            ws,
            contracts_repo=self.repo,
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(ws, plugin),
        )
        res = service.execute_probe(goal="document the ledger architecture")
        passport = res["passport"]
        written = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        facts_doc = json.loads((ws / ".aaf" / "source-facts.json").read_text(encoding="utf-8"))

        self.assertEqual(self.repo.violations_against(PASSPORT_SCHEMA, written), [])
        self.assertEqual(set(written["decision"]), {"choice", "verified", "origin", "confidence", "rail"})

        # Separate top-level sections
        self.assertIn("facts_ref", written)
        self.assertIn("assumptions", written)
        self.assertIn("unknowns", written)
        self.assertIn("decisions", written)

        # facts_ref carries digest & provenance pointing to source-facts.json
        facts_ref = written["facts_ref"]
        self.assertEqual(facts_ref["path"], ".aaf/source-facts.json")
        self.assertEqual(facts_ref["fact_count"], len(facts_doc["facts"]))
        expected_sha = hashlib.sha256((ws / ".aaf" / "source-facts.json").read_bytes()).hexdigest()
        self.assertEqual(facts_ref["facts_sha256"], expected_sha)
        self.assertEqual(facts_ref["provenance"]["extractor"], "FactExtractor")

        # Each extracted fact carries provenance
        self.assertTrue(all("provenance" in f and f["provenance"]["extractor"] == "FactExtractor" for f in facts_doc["facts"]))

        # decisions section is distinct from decision summary and carries provenance
        self.assertIsInstance(written["decisions"], list)
        self.assertEqual(len(written["decisions"]), 1)
        dec0 = written["decisions"][0]
        self.assertEqual(dec0["decision_point"], "DP-01")
        self.assertEqual(dec0["choice"], "alpha-ledger-architect")
        self.assertTrue(dec0["provenance"]["fact_ids"])
        self.assertEqual(dec0["provenance"]["source_snapshot_sha256"], written["source_snapshot_sha256"])

        # With confirmed context (module + heading) and decided primary, no unresolved unknowns or fabricated assumptions
        self.assertEqual(written["assumptions"], [])
        self.assertEqual(written["unknowns"], [])
        self.assertEqual(passport["primary"], "alpha-ledger-architect")

    def test_missing_load_bearing_fact_ends_with_unknown_and_clarification_not_default(self) -> None:
        # Case A: Fixture has a manifest matching a skill, but is missing load-bearing bounded contexts.
        plugin = self._make_single_match_plugin()
        ws = self.root / "ws-missing-context"
        ws.mkdir(parents=True)
        (ws / "requirements.txt").write_text("ledger-core==1.0\n", encoding="utf-8")

        server = self._server_with_plugin(ws, plugin)
        started = server.architect_run_start(goal="document the ledger service")
        self.assertEqual(started["state"], "STAGE0_AWAITING_CLARIFICATION")
        self.assertEqual(started["action"]["action"], "ASK_USER")
        self.assertEqual(started["action"]["question"]["type"], "CLARIFICATION")

        passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        self.assertEqual(self.repo.violations_against(PASSPORT_SCHEMA, passport), [])
        self.assertEqual(passport["assumptions"], [])
        self.assertTrue(passport["unknowns"])
        ctx_unknown = next(u for u in passport["unknowns"] if u["id"] == "UNK-STAGE0-CONTEXTS")
        self.assertTrue(ctx_unknown["load_bearing"])
        self.assertFalse(ctx_unknown["resolved"])
        self.assertTrue(ctx_unknown["provenance"]["searched"])

        # Case B: Fixture has NO structural facts and NO domain evidence at all -> never defaulted.
        ws_empty = self.root / "ws-no-facts"
        ws_empty.mkdir(parents=True)
        (ws_empty / "notes.txt").write_text("Initial rough notes with no structure.\n", encoding="utf-8")
        probe = Stage0ProbeService(
            ws_empty,
            contracts_repo=self.repo,
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(ws_empty, plugin),
        )
        res = probe.execute_probe(goal="")
        passport_b = res["passport"]
        self.assertIsNone(passport_b["primary"])
        self.assertEqual(passport_b["decision"]["choice"], "abstain")
        self.assertEqual(passport_b["assumptions"], [])
        unknown_ids = {u["id"] for u in passport_b["unknowns"]}
        self.assertIn("UNK-DP01-PRIMARY", unknown_ids)
        self.assertIn("UNK-STAGE0-STRUCTURE", unknown_ids)
        self.assertTrue(res["needs_clarification"])

        # Clarification plan produces CLARIFICATION requests for missing load-bearing unknowns
        clar = Stage0Clarification(ws_empty, self.repo)
        plan = clar.pending(None, candidates=[], unknowns=passport_b["unknowns"])
        self.assertTrue(any(q.kind == "unknown" for q in plan.questions))
        req = InteractionService(ws_empty).raise_for_question(
            plan.questions[0].to_dict(), run_id="run-empty", workspace_id="ws", state_version=1
        )
        self.assertEqual(req["type"], "CLARIFICATION")
        self.assertTrue(req["allow_text"])

    def test_answering_unknown_clarification_records_explicit_assumption(self) -> None:
        plugin = self._make_single_match_plugin()
        ws = self.root / "ws-answer-unknown"
        ws.mkdir(parents=True)
        (ws / "requirements.txt").write_text("ledger-core==1.0\n", encoding="utf-8")

        server = self._server_with_plugin(ws, plugin)
        started = server.architect_run_start(goal="document the ledger service")
        req = started["action"]["question"]
        self.assertEqual(req["type"], "CLARIFICATION")

        answered = server.architect_ask_user(request_id=req["request_id"], text="billing, ledger")
        self.assertEqual(answered["status"], "ANSWER_RECORDED")

        passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        self.assertEqual(self.repo.violations_against(PASSPORT_SCHEMA, passport), [])
        self.assertTrue(passport["assumptions"])
        asm = passport["assumptions"][0]
        self.assertEqual(asm["unknown_id"], "UNK-STAGE0-CONTEXTS")
        self.assertEqual(asm["recorded_by"], "human")
        self.assertEqual(asm["value"], "billing, ledger")
        self.assertTrue(asm["provenance"]["subject_sha256"])

        ctx_unknown = next(u for u in passport["unknowns"] if u["id"] == "UNK-STAGE0-CONTEXTS")
        self.assertTrue(ctx_unknown["resolved"])
        self.assertEqual(ctx_unknown["resolution_assumption_id"], asm["id"])

    def test_evidence_helpers_build_provenance_and_refuse_defaults(self) -> None:
        ws = self.root / "ws-helpers"
        ws.mkdir(parents=True)
        (ws / "README.md").write_text("plain text without headings\n", encoding="utf-8")
        facts = FactExtractor(ws, self.repo).extract(["README.md"], goal="")
        ref = facts_ref_for(facts, rel_path="source-facts.json", source_snapshot_sha256="ab" * 32)
        self.assertIsInstance(FactsRef(**ref), FactsRef)
        self.assertEqual(ref["fact_count"], len(facts))

        unknowns = detect_load_bearing_unknowns(
            facts, primary=None, ranked=[], contexts=[], searched_paths=["README.md"]
        )
        self.assertGreaterEqual(len(unknowns), 2)
        for item in unknowns:
            self.assertIsInstance(PassportUnknown(**item), PassportUnknown)
            self.assertTrue(item["load_bearing"])
            self.assertFalse(item["resolved"])
            self.assertIn("README.md", item["provenance"]["searched"])

        dec = build_decision_record(
            decision_point="DP-01",
            choice="abstain",
            verified=False,
            origin="abstained",
            confidence=0.0,
            rail="abstained",
            fact_ids=[f.id for f in facts],
            catalog_sha256="cd" * 32,
            source_snapshot_sha256="ab" * 32,
        )
        self.assertIsInstance(PassportDecisionRecord(**dec), PassportDecisionRecord)

        updated_unknowns, assumptions = resolve_unknown_as_assumption(
            unknowns,
            [],
            unknown_id="UNK-STAGE0-STRUCTURE",
            value="Core API monolith",
            recorded_by="human",
            reason="Explicit user clarification",
            subject_sha256="ef" * 32,
        )
        self.assertEqual(len(assumptions), 1)
        self.assertIsInstance(PassportAssumption(**assumptions[0]), PassportAssumption)
        resolved = next(u for u in updated_unknowns if u["id"] == "UNK-STAGE0-STRUCTURE")
        self.assertTrue(resolved["resolved"])
        self.assertEqual(resolved["resolution_assumption_id"], assumptions[0]["id"])

    def test_resume_preserves_clarified_assumptions_and_marks_changed_sources_stale(self) -> None:
        plugin = self._make_single_match_plugin()
        ws = self.root / "ws-resume"
        ws.mkdir(parents=True)
        (ws / "notes.txt").write_text("Initial rough notes without structural facts.\n", encoding="utf-8")

        server = self._server_with_plugin(ws, plugin)
        res = server.architect_run_start(goal="document the service", profile="standard")
        self.assertEqual(res["state"], "STAGE0_AWAITING_CLARIFICATION")

        for _ in range(6):
            action = res.get("action") or {}
            if action.get("action") != "ASK_USER":
                break
            req = action["question"]
            qid = req["question_id"]
            if qid == "DP-01-CLARIFICATION":
                res = server.architect_ask_user(request_id=req["request_id"], option_id="none_of_these")
            elif qid == "contexts":
                res = server.architect_ask_user(request_id=req["request_id"], text="billing, ledger")
            elif qid == "document_language":
                res = server.architect_ask_user(request_id=req["request_id"], option_id="en")
            else:
                res = server.architect_ask_user(request_id=req["request_id"], text="Core API monolith")

        self.assertEqual(res["state"], "STAGE1_HARVESTING")
        before_gate = stage_gate(server.stage_execution, "stage0")
        self.assertTrue(before_gate["allowed"], before_gate)

        before_passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        self.assertEqual(len(before_passport["unknowns"]), 3)
        self.assertTrue(all(u["resolved"] for u in before_passport["unknowns"]))
        self.assertEqual({a["unknown_id"] for a in before_passport["assumptions"]}, {
            "UNK-DP01-PRIMARY",
            "UNK-STAGE0-CONTEXTS",
            "UNK-STAGE0-STRUCTURE",
        })

        # Unchanged sources: architect_run_start resume must preserve all 3 resolved unknowns & assumptions
        resumed = server.architect_run_start(goal="document the service")
        self.assertEqual(resumed["status"], "RESUMED")
        after_passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        self.assertEqual(self.repo.violations_against(PASSPORT_SCHEMA, after_passport), [])
        self.assertEqual(len(after_passport["unknowns"]), 3)
        self.assertTrue(all(u["resolved"] for u in after_passport["unknowns"]), after_passport["unknowns"])
        self.assertEqual(
            {a["unknown_id"] for a in after_passport["assumptions"]},
            {"UNK-DP01-PRIMARY", "UNK-STAGE0-CONTEXTS", "UNK-STAGE0-STRUCTURE"},
        )
        after_gate = stage_gate(server.stage_execution, "stage0")
        self.assertTrue(after_gate["allowed"], after_gate)

        # Changed sources (extra unparsed file): UNK-STAGE0-STRUCTURE answer becomes stale and re-opens
        (ws / "extra.txt").write_text("Additional unparsed notes.\n", encoding="utf-8")
        resumed_extra = server.architect_run_start(goal="document the service")
        self.assertEqual(resumed_extra["status"], "RESUMED")
        extra_passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        extra_by_id = {u["id"]: u for u in extra_passport["unknowns"]}
        self.assertFalse(extra_by_id["UNK-STAGE0-STRUCTURE"]["resolved"])
        self.assertFalse(extra_by_id["UNK-DP01-PRIMARY"]["resolved"])
        self.assertFalse(stage_gate(server.stage_execution, "stage0")["allowed"])

        # Changed sources (new unconfirmed module context): contexts answer becomes stale and re-opens
        (ws / "src" / "orders").mkdir(parents=True)
        (ws / "src" / "orders" / "__init__.py").write_text("", encoding="utf-8")
        resumed_changed = server.architect_run_start(goal="document the service")
        self.assertEqual(resumed_changed["status"], "RESUMED")

        changed_passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        by_id = {u["id"]: u for u in changed_passport["unknowns"]}
        self.assertIn("UNK-DP01-PRIMARY", by_id)
        self.assertFalse(by_id["UNK-DP01-PRIMARY"]["resolved"])
        self.assertIn("UNK-STAGE0-CONTEXTS", by_id)
        self.assertFalse(by_id["UNK-STAGE0-CONTEXTS"]["resolved"])
        changed_gate = stage_gate(server.stage_execution, "stage0")
        self.assertFalse(changed_gate["allowed"])
        self.assertEqual(changed_gate["code"], "ERR-STAGE-PRECONDITION-FAILED")

        clar_rows = [
            json.loads(line)
            for line in (ws / ".aaf" / "clarifications.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        stale_qids = {r["question_id"] for r in clar_rows if r.get("record") == "stale"}
        self.assertIn("UNK-STAGE0-STRUCTURE", stale_qids)
        self.assertIn("contexts", stale_qids)


if __name__ == "__main__":
    unittest.main()
