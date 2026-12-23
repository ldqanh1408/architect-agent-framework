"""The Stage 2 condition grammar (task M3-02): parsed, never evaluated as code."""

from __future__ import annotations

import unittest

from architect_framework.domain.conditions import (
    ConditionError,
    PlanFacts,
    evaluate_condition,
    parse_condition,
)

FACTS = PlanFacts(module_count=2, evidence=frozenset({"inbound_port", "domain_fact"}), level="standard")


class TestConditions(unittest.TestCase):
    def test_atoms(self) -> None:
        cases = {
            "always": True,
            "module_count >= 1": True,
            "module_count >= 3": False,
            "module_count == 2": True,
            "module_count != 2": False,
            "module_count < 2": False,
            "evidence.has('inbound_port')": True,
            'evidence.has("outbound_call")': False,
            "workspace.level in ['maximal', 'portfolio']": False,
            "workspace.level in ['standard']": True,
            "workspace.level not in ['maximal']": True,
            "workspace.level == 'standard'": True,
            "workspace.level != 'standard'": False,
        }
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertIs(evaluate_condition(text, FACTS), expected)

    def test_connectives_and_precedence(self) -> None:
        has = "evidence.has"
        self.assertTrue(evaluate_condition(f"{has}('x') or {has}('inbound_port')", FACTS))
        self.assertFalse(evaluate_condition(f"{has}('x') or {has}('y') and always", FACTS))
        self.assertTrue(evaluate_condition(f"not {has}('x') and module_count >= 1", FACTS))
        self.assertTrue(evaluate_condition(f"({has}('x') or always) and module_count == 2", FACTS))
        self.assertFalse(evaluate_condition(f"not ({has}('x') or always)", FACTS))

    def test_outside_the_grammar_is_an_error_never_a_guess(self) -> None:
        for text in (
            "",
            "maybe",
            "__import__('os')",
            "module_count >=",
            "module_count >= one",
            "evidence.has(x)",
            "workspace.level < 'a'",
            "always always",
            "workspace.level in 'a'",
            "(always",
            "module_count ! 1",
        ):
            with self.subTest(text), self.assertRaises(ConditionError):
                evaluate_condition(text, FACTS)

    def test_unknown_reference_cannot_declare_itself(self) -> None:
        from architect_framework.domain.conditions import validate_condition_against
        from architect_framework.domain.errors import SchemaError
        from architect_framework.infrastructure.skills.catalog_deriver import _check_when, _extract_vocabulary
        from architect_framework.infrastructure.skills.frame_catalog_validation import FrameCatalogValidation

        typo = {"when": "evidence.has('inboud_port')"}
        for section in ("slots", "output_modules"):
            template = {section: [typo]}
            vocab = _extract_vocabulary({}, {}, [{"template": template}])
            self.assertEqual(vocab.unbacked_tokens, {"inboud_port"})
            with self.assertRaisesRegex(ConditionError, "inboud_port"):
                validate_condition_against(typo["when"], vocab)
        with self.assertRaisesRegex(SchemaError, "inboud_port"):
            _check_when("contracts/document-tree.yml", typo["when"])
        with self.assertRaisesRegex(SchemaError, "inboud_port"):
            FrameCatalogValidation._check_when({"rel_path": "sample"}, typo, allowed=vocab)

    def test_parser_to_condition_requires_exact_evidence(self) -> None:
        from architect_framework.application.stages.stage1_units import SuPartitioner

        units = SuPartitioner(".").partition_document("orders.sql", "CREATE TABLE orders (id INT);", "code")
        facts = PlanFacts(1, frozenset(t for unit in units for t in unit.evidence_tokens), "standard")
        self.assertTrue(evaluate_condition("evidence.has('persistence_requirement')", facts))
        self.assertTrue(evaluate_condition("evidence.has('sql_schema')", facts))
        self.assertFalse(evaluate_condition("evidence.has('grpc_proto')", facts))

    def test_partitioner_rejects_undeclared_parser_signal(self) -> None:
        from architect_framework.application.stages.stage1_units import SuPartitioner

        partitioner = SuPartitioner(".", evidence_vocabulary=frozenset())
        with self.assertRaisesRegex(ValueError, "undeclared parser evidence"):
            partitioner.partition_document("orders.sql", "CREATE TABLE orders (id INT);", "code")

    def test_parse_is_pure_data(self) -> None:
        self.assertEqual(parse_condition("always"), ("always",))
        self.assertEqual(parse_condition("module_count >= 1"), ("count", ">=", 1))


if __name__ == "__main__":
    unittest.main()
