"""Stage 2 DP-05 honesty (task M3-04): an unverified plane decision goes through the ladder and blocks approval."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, TreePreview
from architect_framework.domain.errors import SecurityError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.interaction_support import record_approval
from tests.test_stage0_paid_skill_archetypes import REPO_ROOT, add_domain_leaf, make_plugin_root
from tests.test_stage2_solver import LEAF, LEDGER_MODULES, SLOTS

from architect_framework.application.workspace_layout import layout_for

UNVERIFIED = {"skills": [{"skill_id": LEAF}], "decision": {"choice": "abstain", "verified": False}}
VERIFIED = {"skills": [{"skill_id": LEAF}], "decision": {"choice": "pass", "verified": True, "rail": "rail_a"}}


class TestStage2Decision(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.plugin = make_plugin_root(base / "plugin")
        self.ws = base / "ws"
        self.ws.mkdir()
        leaf = add_domain_leaf(self.plugin, LEAF, ["alpha"], "Alpha role")
        contract = leaf / "skill-contract.yml"
        contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", LEAF), encoding="utf-8")
        import yaml

        template_path = leaf / "workspace-template.yml"
        template = yaml.safe_load(template_path.read_text(encoding="utf-8"))
        template["slots"] = SLOTS
        template_path.write_text(yaml.safe_dump(template, sort_keys=False), encoding="utf-8")
        ledger = layout_for(self.ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"modules": LEDGER_MODULES, "ledger_sha256": "x"}), encoding="utf-8")

    def planner(self, *, reviewer_rail: bool = False) -> Stage2TreePlannerService:
        return Stage2TreePlannerService(
            self.ws,
            contracts_repo=ContractRepository(REPO_ROOT),
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(self.ws, self.plugin),
            reviewer_rail=reviewer_rail,
        )

    def plan(self, passport: dict[str, Any], **options: Any) -> TreePreview:
        return self.planner(**options).plan_tree("r1", passport, ["sales"])

    @staticmethod
    def frame_nodes(preview: TreePreview) -> list[str]:
        return [n.path for n in preview.nodes if n.source == "frame"]

    def test_a_verified_passport_needs_no_decision(self) -> None:
        preview = self.plan(VERIFIED)
        self.assertEqual(preview.decisions, [])
        self.assertTrue(self.frame_nodes(preview))

    def test_unverified_planes_are_blocked_not_defaulted_to_pass(self) -> None:
        preview = self.plan(UNVERIFIED)
        (decision,) = preview.decisions
        self.assertEqual((decision["dp_id"], decision["status"]), ("DP-05", "NEEDS_HUMAN"))
        self.assertEqual([o["key"] for o in decision["question"]["options"]], ["activate_plane", "omit_plane"])
        self.assertEqual(self.frame_nodes(preview), [])
        self.assertTrue(any(s.get("source") == LEAF and "DP-05" in s["reason"] for s in preview.skipped))

    def test_a_reviewer_job_is_requested_when_a_reviewer_can_be_dispatched(self) -> None:
        (decision,) = self.plan(UNVERIFIED, reviewer_rail=True).decisions
        self.assertEqual(decision["status"], "NEEDS_REVIEWER")
        self.assertEqual(decision["job"]["job_id"], "decide:DP-05")
        self.assertEqual(decision["job"]["input"]["planes"], [LEAF])

    def test_an_invalid_reviewer_verdict_escalates_to_the_person(self) -> None:
        planner = self.planner(reviewer_rail=True)
        planner.plan_tree("r1", UNVERIFIED, ["sales"])
        outcome = planner.accept_decision_verdict("decide:DP-05", "some-reviewer", {"dp_id": "DP-05"})
        self.assertEqual(outcome["status"], "NEEDS_HUMAN")
        self.assertTrue(outcome["reasons"])

    def test_approval_is_refused_while_a_decision_is_open(self) -> None:
        planner = self.planner()
        planner.plan_tree("r1", UNVERIFIED, ["sales"])
        stored = json.loads((self.ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        with self.assertRaises(SecurityError) as ctx:
            planner.handle_approval_action("approve", approval_answer=record_approval(self.ws, stored))
        self.assertEqual(ctx.exception.code, "ERR-TREE-DECISION-OPEN")
        self.assertIn("Recovery:", ctx.exception.message)

    def test_the_person_activates_the_planes(self) -> None:
        planner = self.planner()
        planner.plan_tree("r1", UNVERIFIED, ["sales"])
        self.assertEqual(planner.answer_decision("activate_plane")["status"], "DECIDED")
        preview = planner.plan_tree("r1", UNVERIFIED, ["sales"])
        self.assertEqual(preview.decisions[0]["status"], "DECIDED")
        self.assertTrue(self.frame_nodes(preview))

    def test_the_person_omits_the_planes(self) -> None:
        planner = self.planner()
        planner.plan_tree("r1", UNVERIFIED, ["sales"])
        planner.answer_decision("omit_plane")
        preview = planner.plan_tree("r1", UNVERIFIED, ["sales"])
        self.assertEqual((preview.decisions[0]["status"], self.frame_nodes(preview)), ("DECIDED", []))

    def test_an_answer_that_is_not_an_option_is_rejected(self) -> None:
        planner = self.planner()
        planner.plan_tree("r1", UNVERIFIED, ["sales"])
        outcome = planner.answer_decision("yes")
        self.assertEqual(outcome["status"], "NEEDS_HUMAN")
        self.assertEqual(planner.plan_tree("r1", UNVERIFIED, ["sales"]).decisions[0]["status"], "NEEDS_HUMAN")

    def test_the_decision_is_part_of_the_plan_digest(self) -> None:
        planner = self.planner()
        blocked = planner.plan_tree("r1", UNVERIFIED, ["sales"])
        planner.answer_decision("activate_plane")
        self.assertNotEqual(planner.plan_tree("r1", UNVERIFIED, ["sales"]).digest, blocked.digest)


if __name__ == "__main__":
    unittest.main()
