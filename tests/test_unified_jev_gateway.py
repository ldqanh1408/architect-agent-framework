"""Tests for UnifiedJevGateway and Decision Resolution Ladder (JEV-001..008)."""

import unittest

from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway


class TestUnifiedJevGateway(unittest.TestCase):
    def setUp(self) -> None:
        self.gateway = UnifiedJevGateway()

    def test_step1_deterministic_rule_pass(self) -> None:
        verdict = self.gateway.evaluate_decision(
            dp_id="DP-01",
            subject={"valid": True},
            deterministic_check=lambda s: s.get("valid") is True,
        )
        self.assertTrue(verdict.is_pass)
        self.assertEqual(verdict.rail, "deterministic")
        self.assertEqual(verdict.confidence, 1.0)

    def test_step1_deterministic_rule_fail(self) -> None:
        verdict = self.gateway.evaluate_decision(
            dp_id="DP-01",
            subject={"valid": False},
            deterministic_check=lambda s: s.get("valid") is True,
        )
        self.assertFalse(verdict.is_pass)
        self.assertEqual(verdict.choice, "fail")
        self.assertEqual(verdict.rail, "deterministic")

    def test_abstain_is_valid_non_decision_escalates_to_human(self) -> None:
        # Without live judge or deterministic rule, ladder returns abstain
        verdict = self.gateway.evaluate_decision(
            dp_id="DP-05",
            subject="ambiguous text",
            deterministic_check=lambda s: None,
        )
        self.assertTrue(verdict.is_abstain)
        self.assertFalse(verdict.is_pass)
        self.assertFalse(verdict.verified)
        self.assertEqual(verdict.rail, "human_gate")


if __name__ == "__main__":
    unittest.main()
