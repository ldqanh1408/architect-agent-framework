"""Stage 2 capability-level behaviour (task M3-07): no body, optional payload, and per-frame fault isolation."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, TreePreview
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.test_stage0_paid_skill_archetypes import REPO_ROOT, add_domain_leaf, make_plugin_root
from tests.test_stage2_solver import LEAF, LEDGER_MODULES, SLOTS

BETA = "beta-ledger-architect"
VERIFIED = {"choice": "pass", "verified": True, "rail": "rail_a"}


class TestStage2Capability(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.plugin = make_plugin_root(base / "plugin")
        self.ws = base / "ws"
        self.ws.mkdir()
        self.leaves = {name: self.leaf(name) for name in (LEAF, BETA)}
        ledger = layout_for(self.ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"modules": LEDGER_MODULES, "ledger_sha256": "x"}), encoding="utf-8")

    def leaf(self, name: str) -> Path:
        leaf = add_domain_leaf(self.plugin, name, [name.split("-")[0]], f"{name} role")
        contract = leaf / "skill-contract.yml"
        contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", name), encoding="utf-8")
        template = yaml.safe_load((leaf / "workspace-template.yml").read_text(encoding="utf-8"))
        template["slots"] = SLOTS
        (leaf / "workspace-template.yml").write_text(yaml.safe_dump(template, sort_keys=False), encoding="utf-8")
        return leaf

    def plan(self, skills: list[str] | None = None) -> TreePreview:
        planner = Stage2TreePlannerService(
            self.ws,
            contracts_repo=ContractRepository(REPO_ROOT),
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(self.ws, self.plugin),
        )
        chosen = [LEAF, BETA] if skills is None else skills
        return planner.plan_tree("r1", {"skills": [{"skill_id": s} for s in chosen], "decision": VERIFIED}, ["sales"])

    def nodes_of(self, preview: TreePreview, skill: str) -> list[Any]:
        return [n for n in preview.nodes if n.source == "frame" and n.owner_skill == skill]

    def add_body(self, root: str, skill: str) -> None:
        body = self.ws / root / skill
        body.mkdir(parents=True)
        (body / "SKILL.md").write_text("# body\n", encoding="utf-8")

    # -- a contract without a body ---------------------------------------------------------------
    def test_a_contract_without_a_body_plans_its_pages_with_the_fallback(self) -> None:
        nodes = self.nodes_of(self.plan(), LEAF)
        self.assertTrue(nodes)
        self.assertEqual({(n.owner_skill_state, n.capability_state) for n in nodes}, {("EMPTY_FRAME", "fallback")})
        self.assertEqual(
            {(n.required_specialist_level, n.fallback_mode) for n in nodes}, {("L1", "neutral_b_template")}
        )

    # -- an optional payload, absent or present --------------------------------------------------
    def test_a_present_payload_marks_the_owner_as_specialist_without_changing_the_layout(self) -> None:
        absent = self.plan()
        self.add_body("skills", LEAF)
        present = self.plan()
        self.assertEqual({n.fallback_mode for n in self.nodes_of(present, LEAF)}, {"specialist_pack"})
        self.assertEqual({n.required_specialist_level for n in self.nodes_of(present, LEAF)}, {"L2"})
        self.assertEqual([n.path for n in absent.nodes], [n.path for n in present.nodes])
        self.assertNotEqual(absent.digest, present.digest)
        beta = self.nodes_of(present, BETA)
        self.assertEqual(
            {n.capability_state for n in beta}, {"fallback"}
        )  # the payload of another skill changes nothing

    def test_an_ambiguous_payload_is_never_a_specialist(self) -> None:
        self.add_body("skills", LEAF)
        self.add_body(".claude/skills", LEAF)
        self.assertEqual({n.capability_state for n in self.nodes_of(self.plan(), LEAF)}, {"fallback"})

    # -- per-frame fault isolation ---------------------------------------------------------------
    def test_a_broken_contract_is_reported_with_its_cause_and_does_not_abort_the_others(self) -> None:
        (self.leaves[BETA] / "skill-contract.yml").write_text("skill: [unclosed\n", encoding="utf-8")
        preview = self.plan()
        self.assertTrue(self.nodes_of(preview, LEAF))
        self.assertEqual(self.nodes_of(preview, BETA), [])
        (fault,) = [s for s in preview.skipped if s.get("source") == BETA]
        self.assertIn("no valid frame", fault["reason"])
        self.assertTrue(fault.get("cause"), fault)

    def test_a_broken_template_is_reported_and_does_not_abort_the_others(self) -> None:
        (self.leaves[BETA] / "workspace-template.yml").write_text("slots: [unclosed\n", encoding="utf-8")
        preview = self.plan()
        self.assertTrue(self.nodes_of(preview, LEAF))
        self.assertEqual(self.nodes_of(preview, BETA), [])
        self.assertTrue(any(s.get("source") == BETA and s.get("cause") for s in preview.skipped), preview.skipped)

    def test_a_frame_that_fails_while_it_is_solved_is_isolated(self) -> None:
        from architect_framework.domain.models.agent_roles import ROLE_TOKENS

        catalog = FrameCatalog(self.ws, self.plugin)
        skeleton = catalog.derived()["skeleton"]
        skeleton["domains"][f"domain:99-test-group/{BETA}"]["slots"] = ["not a mapping", 7]
        inputs = PlanInputs(
            [],
            skeleton,
            dict(ROLE_TOKENS),
            [LEAF, BETA],
            ["sales"],
            LEDGER_MODULES,
            "standard",
        )
        solved = solve_plan(inputs)
        self.assertTrue([n for n in solved.nodes if n["owner_skill"] == LEAF])
        self.assertEqual([n for n in solved.nodes if n["owner_skill"] == BETA], [])
        (fault,) = [s for s in solved.skipped if s.get("source") == BETA]
        self.assertIn("frame fault", fault["reason"])
        self.assertTrue(fault["cause"])

    def test_a_fault_changes_the_digest_so_it_cannot_be_approved_unseen(self) -> None:
        healthy = self.plan()
        (self.leaves[BETA] / "skill-contract.yml").write_text("skill: [unclosed\n", encoding="utf-8")
        self.assertNotEqual(self.plan().digest, healthy.digest)


if __name__ == "__main__":
    unittest.main()
