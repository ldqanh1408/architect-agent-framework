"""Stage 0 decision and two-step archetype selection under S04.4 (AC1, AC2)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import jsonschema

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.stage0_decision import SKILL_QUESTION_ID, Stage0Decision
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

REPO_ROOT = Path(__file__).resolve().parent.parent
INTERACTION_SCHEMA = json.loads(
    (REPO_ROOT / "contracts" / "schemas" / "user-interaction-request.schema.json").read_text(encoding="utf-8")
)
PASSPORT_SCHEMA = "schemas/policy.schema.json#/$defs/project-passport"


class TestStage0Decision(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-test-stage0-dec-")
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name) / "workspace"
        self.workspace.mkdir()
        self.repo = ContractRepository(REPO_ROOT)
        self.catalog = FrameCatalog(self.workspace, REPO_ROOT)

    def _decision(self) -> Stage0Decision:
        return Stage0Decision(
            self.workspace,
            self.workspace / ".aaf",
            contracts_repo=self.repo,
            frame_catalog=self.catalog,
            reviewer_rail=False,
        )

    def test_systemic_failure_in_split_batch_stops_remaining_requests(self) -> None:
        decision = self._decision()
        decision.frame_catalog = Mock()
        decision.frame_catalog.load_domain_archetypes.return_value = {
            "archetypes": [
                {"skill_id": f"skill-{i}", "cluster_id": f"cluster-{i % 2}"}
                for i in range(4)
            ]
        }
        with (
            patch("architect_framework.application.stages.stage0_decision.prepare_rail_a_call", return_value=(object(), False, None)),
            patch("architect_framework.application.stages.stage0_decision.resolve_rail_a", side_effect=[
                (None, "http_4xx"), (None, "http_4xx"), (None, "timeout")
            ]) as resolve,
            patch("architect_framework.application.stages.stage0_decision.isolate_rail_a_subject", return_value={}),
            patch("architect_framework.application.stages.evidence_digest.spec_excerpt_chunks_from_workspace", return_value=["excerpt"]),
            patch.object(decision, "_source_evidence_digest", return_value={}),
        ):
            result = decision._resolve_rail_a_domains({"candidates": [{"key": "skill-0"}]}, [{"key": "skill-0"}])
        self.assertEqual(result, (None, "timeout"))
        self.assertEqual(resolve.call_count, 3)

    def test_empty_signals_presents_domain_options_under_schema_cap(self) -> None:
        """AC1 & AC2: with bundled catalog and no matched signal, options <= 64, schema-valid, business-architect reachable."""
        (self.workspace / "README.md").write_text("Generic unclassified project with no domain keywords.\n", encoding="utf-8")
        probe = Stage0ProbeService(
            self.workspace,
            contracts_repo=self.repo,
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=self.catalog,
        )
        res = probe.execute_probe(goal="analyze generic project")
        self.assertTrue(res["needs_clarification"])
        self.assertIsNone(res["passport"]["primary"])

        dec = self._decision()
        outcome = dec.settle(res)
        self.assertEqual(outcome.status, "NEEDS_HUMAN")

        # Step 1: Question 1 offers domain clusters + none_of_these
        q1 = dec.ladder().open_question()
        self.assertIsNotNone(q1)
        self.assertLessEqual(len(q1["options"]), 64)
        self.assertEqual(len(q1["options"]), 10)  # 9 bundled domains + none_of_these
        self.assertIn("none_of_these", [o["option_id"] for o in q1["options"]])
        self.assertIn("01-business", [o["option_id"] for o in q1["options"]])

        # Interaction request created and stored by InteractionService satisfies schema and has status OPEN (AC2)
        interactions = InteractionService(self.workspace)
        req1 = interactions.raise_for_question(res["clarification_question"], run_id="run-1", workspace_id=str(self.workspace), state_version=1)
        self.assertEqual(req1["status"], "OPEN")
        self.assertLessEqual(len(req1["options"]), 64)
        jsonschema.validate(req1, INTERACTION_SCHEMA)

        # Step 2: User selects domain '01-business'
        ans1 = dec.answer_question(SKILL_QUESTION_ID, "01-business")
        self.assertIsNotNone(ans1)
        self.assertEqual(ans1["status"], "ANSWER_RECORDED")

        # Question 2 offers the leaves of 01-business + none_of_these
        q2 = dec.ladder().open_question()
        self.assertIsNotNone(q2)
        self.assertLessEqual(len(q2["options"]), 64)
        self.assertEqual(len(q2["options"]), 11)  # 10 leaves in 01-business + none_of_these
        self.assertIn("business-architect", [o["option_id"] for o in q2["options"]])
        self.assertIn("none_of_these", [o["option_id"] for o in q2["options"]])

        # Interaction request for question 2 created and stored (AC2)
        req2 = interactions.raise_for_question(ans1["question"], run_id="run-1", workspace_id=str(self.workspace), state_version=2)
        self.assertEqual(req2["status"], "OPEN")
        self.assertLessEqual(len(req2["options"]), 64)
        jsonschema.validate(req2, INTERACTION_SCHEMA)

        # Step 3: User selects 'business-architect'
        ans2 = dec.answer_question(SKILL_QUESTION_ID, "business-architect")
        self.assertIsNotNone(ans2)
        self.assertEqual(ans2["status"], "ANSWER_RECORDED")
        # Decision is settled; next_questions moves on (or returns None if no contexts needed)
        record = dec.ladder().record()
        self.assertEqual(record["status"], "DECIDED")
        self.assertEqual(record["choice"], "business-architect")
        self.assertEqual(record["rail"], "human_gate")

        passport_file = self.workspace / ".aaf" / "project-passport.json"
        self.assertTrue(passport_file.is_file())
        passport = json.loads(passport_file.read_text(encoding="utf-8"))
        self.assertEqual(passport["primary"], "business-architect")
        self.assertEqual(passport["decision"]["choice"], "pass")
        self.assertEqual(passport["decision"]["rail"], "human_gate")
        self.assertEqual(self.repo.violations_against(PASSPORT_SCHEMA, passport), [])

    def test_direct_leaf_selection_on_first_question_settles_immediately(self) -> None:
        """A client answering directly with a leaf ID on step 1 settles without error."""
        dec = self._decision()
        probe = Stage0ProbeService(
            self.workspace,
            contracts_repo=self.repo,
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=self.catalog,
        )
        res = probe.execute_probe(goal="")
        dec.settle(res)

        ans = dec.answer_question(SKILL_QUESTION_ID, "business-architect")
        self.assertIsNotNone(ans)
        self.assertEqual(ans["status"], "ANSWER_RECORDED")
        record = dec.ladder().record()
        self.assertEqual(record["status"], "DECIDED")
        self.assertEqual(record["choice"], "business-architect")

    def test_none_of_these_selection_abstains_cleanly(self) -> None:
        """Choosing none_of_these at domain selection settles DP-01 as abstain."""
        dec = self._decision()
        probe = Stage0ProbeService(
            self.workspace,
            contracts_repo=self.repo,
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=self.catalog,
        )
        res = probe.execute_probe(goal="")
        dec.settle(res)

        dec.answer_question(SKILL_QUESTION_ID, "none_of_these")
        record = dec.ladder().record()
        self.assertEqual(record["status"], "DECIDED")
        self.assertEqual(record["choice"], "none_of_these")
        passport = json.loads((self.workspace / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        self.assertIsNone(passport["primary"])
        self.assertEqual(passport["decision"]["choice"], "abstain")


if __name__ == "__main__":
    unittest.main()
