"""Archetype selection among a domain's leaves (DP-01, SPEC_04 S04.1, S04.4, SPEC_10 S10.3)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy
from architect_framework.application.interaction_service import spec_for_question
from architect_framework.application.stages.stage0_facts import Fact
from architect_framework.application.stages.stage0_select import SelectionPolicy, rank, rule_choice

REPO_ROOT = Path(__file__).resolve().parents[1]
POLICY = SelectionPolicy(minimum_evidence_kinds=2, minimum_margin=1)


def make_frame(
    skill_id: str,
    role: str = "",
    triggers: list[str] | None = None,
    anti_triggers: list[str] | None = None,
    required_inputs: list[str] | None = None,
    conditions: list[dict[str, Any]] | None = None,
    output_module_resolution: dict[str, Any] | None = None,
) -> dict[str, Any]:
    frame: dict[str, Any] = {
        "skill_id": skill_id,
        "role": role or f"Role for {skill_id}",
        "triggers": list(triggers or []),
        "anti_triggers": list(anti_triggers or []),
        "required_inputs": list(required_inputs or []),
    }
    if conditions is not None:
        frame["selection"] = {"conditions": list(conditions)}
    if output_module_resolution is not None:
        frame["output_module_resolution"] = output_module_resolution
    return frame


class ArchetypeSelectionTests(unittest.TestCase):
    def test_clear_evidence_selects_at_rung_1(self) -> None:
        """AC1: Clear-evidence fixture selects at rung 1 with recorded evidence."""
        facts = [
            Fact("F-0001", "import", "stripe", "src/billing.py", 10),
            Fact("F-0002", "schema_object", "billing_account", "schema.sql", 5),
            Fact("F-0003", "heading", "Billing Engine", "README.md", 1),
        ]
        billing = make_frame(
            "billing-architect",
            role="Manages billing domain architecture.",
            triggers=["*billing*"],
            required_inputs=["billing_account"],
            conditions=[{"id": "c-stripe", "kind": "import", "any_of": ["stripe"]}],
        )
        invoice = make_frame(
            "invoice-architect",
            role="Manages invoice generation.",
            triggers=["*invoice*"],
            anti_triggers=["*stripe*"],
        )
        ranked = rank(facts, [billing, invoice])
        self.assertEqual(len(ranked), 2)
        top = ranked[0]
        self.assertEqual(top.skill_id, "billing-architect")
        self.assertEqual(top.score, 3)  # +1 trigger, +1 required_input, +1 condition
        self.assertGreaterEqual(len(top.kinds), 2)
        self.assertIn("F-0001", top.fact_ids)
        self.assertIn("F-0002", top.fact_ids)
        self.assertIn("F-0003", top.fact_ids)

        chosen = rule_choice(ranked, POLICY)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.skill_id, "billing-architect")
        self.assertEqual(chosen.fact_ids, top.fact_ids)

    def test_scoring_breakdown_triggers_anti_inputs_conditions(self) -> None:
        """Rung 1 score formula: +1 trigger, -2 anti-trigger, +1 required input found, conditions."""
        facts = [
            Fact("F-0001", "dependency", "boto3", "requirements.txt", 1),
            Fact("F-0002", "infra_resource", "aws_s3_bucket", "main.tf", 10),
            Fact("F-0003", "import", "deprecated_sdk", "legacy.py", 3),
        ]
        leaf = make_frame(
            "cloud-architect",
            triggers=["boto3"],
            anti_triggers=["deprecated_sdk"],
            required_inputs=["aws_s3_bucket"],
            conditions=[{"id": "s3-res", "kind": "infra_resource", "any_of": ["aws_*"]}],
        )
        # triggers (+1) - anti_triggers (-2) + required_inputs (+1) + conditions (+1) = 1
        ranked = rank(facts, [leaf])
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0].score, 1)
        self.assertEqual(ranked[0].triggers_matched, ["boto3"])
        self.assertEqual(ranked[0].anti_triggers_matched, ["deprecated_sdk"])
        self.assertEqual(ranked[0].required_inputs_matched, ["aws_s3_bucket"])
        self.assertEqual(ranked[0].satisfied, ["s3-res"])

    def test_ambiguous_fixture_goes_to_rail_then_selection(self) -> None:
        """AC2: Ambiguous fixture goes to configured rail, then SELECTION with none_of_these."""
        facts = [Fact("F-0001", "heading", "Generic Architecture", "README.md", 1)]
        # Two leaves with identical thin score: neither wins rung 1
        leaf_a = make_frame("alpha-architect", role="Alpha role", triggers=["*architecture*"])
        leaf_b = make_frame("beta-architect", role="Beta role", triggers=["*architecture*"])
        ranked = rank(facts, [leaf_a, leaf_b])
        # Only 1 evidence kind ('heading'), and margin is 0 (tie) -> rule_choice is None
        self.assertIsNone(rule_choice(ranked, POLICY))

        # Decision ladder under DP-01
        policy = DecisionPolicy("DP-01", "test_hash", 0.6, "author")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Without reviewer rail -> escalates directly to human
            ladder = DecisionLadder(tmp_path, policy, reviewer_rail=False, validate_verdict=lambda _: [])
            candidates = [
                {
                    "key": "alpha-architect",
                    "option_id": "alpha-architect",
                    "label": "alpha-architect",
                    "detail": "Alpha role",
                    "role": "Alpha role",
                    "score": 1,
                    "evidence": ["heading:Generic Architecture"],
                },
                {
                    "key": "beta-architect",
                    "option_id": "beta-architect",
                    "label": "beta-architect",
                    "detail": "Beta role",
                    "role": "Beta role",
                    "score": 1,
                    "evidence": ["heading:Generic Architecture"],
                },
            ]
            outcome = ladder.resolve("subject_123", candidates)
            self.assertEqual(outcome.status, "NEEDS_HUMAN")
            question = outcome.question
            self.assertIsNotNone(question)

            # S04.4: Options list candidates with role line and none_of_these
            opt_ids = [o["option_id"] for o in question["options"]]
            self.assertIn("alpha-architect", opt_ids)
            self.assertIn("beta-architect", opt_ids)
            self.assertIn("none_of_these", opt_ids)

            none_opt = next(o for o in question["options"] if o["option_id"] == "none_of_these")
            self.assertEqual(none_opt["detail"], "domain not applicable")

            # Interaction service converts question to SELECTION request
            req = spec_for_question(question)
            self.assertEqual(req["type"], "SELECTION")
            req_opt_ids = [o["option_id"] for o in req["options"]]
            self.assertIn("alpha-architect", req_opt_ids)
            self.assertIn("beta-architect", req_opt_ids)
            self.assertIn("none_of_these", req_opt_ids)

            # Answering none_of_these is accepted
            human_outcome = ladder.accept_human("none_of_these")
            self.assertEqual(human_outcome.status, "DECIDED")
            self.assertEqual(human_outcome.choice, "none_of_these")

    def test_user_added_domain_scored_same_way(self) -> None:
        """AC3: A user-added domain is scored the same way as bundled domains."""
        facts = [
            Fact("F-0001", "import", "pygame", "src/main.py", 1),
            Fact("F-0002", "schema_object", "game_state", "models.py", 10),
        ]
        # Custom / user-added domain leaf
        game_leaf = make_frame(
            "game-architect",
            role="Designs game loops and mechanics.",
            triggers=["*game*"],
            required_inputs=["game_state"],
            conditions=[{"id": "pygame-import", "kind": "import", "any_of": ["pygame"]}],
        )
        other_leaf = make_frame(
            "narrative-architect",
            role="Designs game narrative trees.",
            triggers=["*narrative*"],
        )
        ranked = rank(facts, [game_leaf, other_leaf])
        chosen = rule_choice(ranked, POLICY)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.skill_id, "game-architect")
        self.assertEqual(chosen.score, 3)

    def test_output_module_resolution_basis_never_picks_leaf(self) -> None:
        """AC4: output_module_resolution.basis never picks a leaf (D-21, S10.3)."""
        facts = [Fact("F-0001", "heading", "Unrelated Readme", "README.md", 1)]
        leaf_with_default = make_frame(
            "default-labelled-architect",
            role="Labeled as cluster default.",
            triggers=["*something_unrelated*"],
            output_module_resolution={"basis": "cluster-default"},
        )
        ranked = rank(facts, [leaf_with_default])
        # No evidence matches triggers or conditions -> ranked is empty or score is 0
        self.assertIsNone(rule_choice(ranked, POLICY))


if __name__ == "__main__":
    unittest.main()
