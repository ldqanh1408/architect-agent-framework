"""Tests for frame-declared interactions (SPEC_10 S10.10, SPEC_06 S06.3; task P04-14).

AC1: A frame declaring APPROVAL is rejected.
AC2: A declared clarification produces a request with a stable question_id.
AC3: An unselected leaf raises nothing.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import jsonschema

from architect_framework.application.interaction_service import InteractionService
from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.skills import catalog_deriver, skill_roots

ROOT = Path(__file__).resolve().parent.parent
FRAME_SCHEMA_PATH = ROOT / "contracts" / "schemas" / "skill-contract-frame.schema.json"
USER_ROOT_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"


class FrameInteractionsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-frame-int-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        self.service = InteractionService(self.ws)
        self.schema = json.loads(FRAME_SCHEMA_PATH.read_text(encoding="utf-8"))

    def test_frame_declaring_approval_rejected_by_schema(self) -> None:
        """AC1: A frame declaring APPROVAL in interactions violates schema."""
        bad_contract = {
            "schema_version": "2026.11",
            "contract_version": "2.2",
            "skill": "test-skill",
            "kind": "domain",
            "role": "Testing approval rejection",
            "owns": ["architecture/02-domains/01-test/**"],
            "required_outputs": [
                {
                    "path": "architecture/02-domains/01-test/test.md",
                    "page_class": "overview",
                    "diataxis_quadrant": "explanation",
                }
            ],
            "interactions": [
                {
                    "id": "bad-approval",
                    "type": "APPROVAL",
                    "when": "always",
                    "prompt_intent": "Should be rejected",
                }
            ],
        }
        validator = jsonschema.Draft202012Validator(self.schema)
        errors = list(validator.iter_errors(bad_contract))
        self.assertTrue(any("APPROVAL" in err.message for err in errors), errors)

    def test_frame_declaring_approval_rejected_by_deriver(self) -> None:
        """AC1: Deriver leaf check rejects any leaf with an APPROVAL interaction."""
        leaf = {
            "key": "domain:01_test/test-skill",
            "skill_id": "test-skill",
            "group_id": "01_test",
            "kind": "domain",
        }
        contract = {
            "required_outputs": [{"path": "architecture/02-domains/01_test/test.md", "page_class": "overview"}],
            "interactions": [
                {
                    "id": "bad-approval",
                    "type": "APPROVAL",
                    "when": "always",
                    "prompt_intent": "Reject this",
                }
            ],
        }
        reason = catalog_deriver._leaf_checks(leaf, contract, None, {"overview"})
        self.assertIsNotNone(reason)
        self.assertIn("APPROVAL", str(reason))

    def test_declared_clarification_produces_request_with_stable_question_id(self) -> None:
        """AC2: A declared clarification produces a request with a stable question_id."""
        leaves = [
            {
                "skill_id": "game-architect",
                "key": "domain:11_game_architecture/game-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "game-engine-target",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Which target game engine is required?",
                    }
                ],
            }
        ]
        requests = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["game-architect"],
            run_id="run-test-1",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(requests), 1)
        req = requests[0]
        self.assertEqual(req["type"], "CLARIFICATION")
        self.assertEqual(req["question_id"], "game-engine-target")
        self.assertEqual(req["status"], "OPEN")

        # Stable question_id: repeated call returns the exact same open request
        again = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["game-architect"],
            run_id="run-test-1",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(again), 1)
        self.assertEqual(again[0]["request_id"], req["request_id"])
        self.assertEqual(again[0]["question_id"], req["question_id"])

    def test_unselected_leaf_raises_nothing(self) -> None:
        """AC3: An unselected leaf raises nothing."""
        leaves = [
            {
                "skill_id": "game-architect",
                "key": "domain:11_game_architecture/game-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "game-engine-target",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Which target game engine is required?",
                    }
                ],
            },
            {
                "skill_id": "unselected-architect",
                "key": "domain:99_other/unselected-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "unselected-question",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Should never be asked",
                    }
                ],
            },
        ]
        # Only game-architect is selected
        requests = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["game-architect"],
            run_id="run-test-2",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["question_id"], "game-engine-target")
        # Nothing from unselected-architect
        self.assertNotIn("unselected-question", [r["question_id"] for r in requests])

        # Selected leaf with false 'when' condition also raises nothing
        leaves_false_condition = [
            {
                "skill_id": "game-architect",
                "key": "domain:11_game_architecture/game-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "game-engine-target",
                        "type": "CLARIFICATION",
                        "when": "not always",
                        "prompt_intent": "When is false",
                    }
                ],
            }
        ]
        no_reqs = self.service.raise_frame_interactions(
            leaves_false_condition,
            selected_leaves=["game-architect"],
            run_id="run-test-3",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(no_reqs), 0)

    def test_interactions_derived_into_catalog_json(self) -> None:
        """Deriver includes leaf interactions into catalog.json."""
        roots = skill_roots.resolve(ROOT / "exported_skills", environ={"AAF_SKILL_ROOTS": str(USER_ROOT_MIN)})
        derived = catalog_deriver.derive(roots, ROOT)
        catalog = json.loads(derived["files"]["catalog.json"].decode("utf-8"))

        game_leaf = None
        for domain in catalog.get("domains", []):
            if domain.get("cluster_id") == "11-game-architecture":
                for leaf in domain.get("leaves", []):
                    if leaf.get("skill_id") == "game-architect":
                        game_leaf = leaf
                        break
        self.assertIsNotNone(game_leaf, "game-architect leaf must exist in derived catalog")
        self.assertIn("interactions", game_leaf)
        self.assertTrue(len(game_leaf["interactions"]) > 0)
        self.assertEqual(game_leaf["interactions"][0]["id"], "game-engine-clarification")

    def test_answers_stored_as_facts_with_provenance_person(self) -> None:
        """Answers to frame interactions are stored as facts with provenance person."""
        leaves = [
            {
                "skill_id": "game-architect",
                "key": "domain:11_game_architecture/game-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "game-engine-target",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Which target game engine is required?",
                    }
                ],
            }
        ]
        requests = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["game-architect"],
            run_id="run-test-4",
            workspace_id="ws-test",
            state_version=1,
        )
        req = requests[0]

        # Answer the request
        answered = self.service.answer(
            req["request_id"],
            text="Unreal Engine 5",
            assurance="model_relayed",
            harness="dsh",
            state_version=1,
            current_subject_digest=req["subject_digest"],
        )
        self.assertEqual(answered["request"]["status"], "ANSWERED")

        # Check facts
        facts = self.service.answers_as_facts()
        self.assertTrue(len(facts) >= 1)
        fact = next(f for f in facts if f.get("question_id") == "game-engine-target")
        self.assertEqual(fact["provenance"], "person")
        self.assertEqual(fact["value"], "Unreal Engine 5")

        # Check leaf facts
        leaf_facts = self.service.facts_for_leaf("game-architect")
        self.assertTrue(len(leaf_facts) >= 1)
        self.assertEqual(leaf_facts[0]["provenance"], "person")

    def test_exact_leaf_selection_only(self) -> None:
        """AC4: interaction_service selects a leaf only when exact id or exact key is in selected set."""
        leaves = [
            {
                "skill_id": "game-architect",
                "key": "domain:11_game_architecture/game-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "game-engine-target",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Which target game engine is required?",
                    }
                ],
            }
        ]
        # 1. Suffix/partial key without domain: prefix must NOT select
        reqs_suffix = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["11_game_architecture/game-architect"],
            run_id="run-sel-1",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(reqs_suffix), 0)

        # 2. Substring/suffix of leaf_id must NOT select
        reqs_sub = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["architect"],
            run_id="run-sel-2",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(reqs_sub), 0)

        # 3. Exact skill_id selects
        reqs_id = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["game-architect"],
            run_id="run-sel-3",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(reqs_id), 1)

        # 4. Exact key selects
        reqs_key = self.service.raise_frame_interactions(
            leaves,
            selected_leaves=["domain:11_game_architecture/game-architect"],
            run_id="run-sel-4",
            workspace_id="ws-test",
            state_version=1,
        )
        self.assertEqual(len(reqs_key), 1)

    def test_ambiguous_bare_id_in_interactions_raises_err_frame_invalid(self) -> None:
        """AC2: Two leaves sharing skill_id looked up by bare id raise ERR-FRAME-INVALID naming both keys."""
        leaves = [
            {
                "skill_id": "shared-architect",
                "key": "domain:01_cluster_a/shared-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "q1",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Q1?",
                    }
                ],
            },
            {
                "skill_id": "shared-architect",
                "key": "domain:02_cluster_b/shared-architect",
                "kind": "domain",
                "interactions": [
                    {
                        "id": "q2",
                        "type": "CLARIFICATION",
                        "when": "always",
                        "prompt_intent": "Q2?",
                    }
                ],
            },
        ]
        # In raise_frame_interactions:
        with self.assertRaises(SchemaError) as ctx:
            self.service.raise_frame_interactions(
                leaves,
                selected_leaves=["shared-architect"],
                run_id="run-ambig",
                workspace_id="ws-test",
                state_version=1,
            )
        self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("domain:01_cluster_a/shared-architect", str(ctx.exception))
        self.assertIn("domain:02_cluster_b/shared-architect", str(ctx.exception))

        # In facts_for_leaf with catalog:
        catalog = {
            "domains": [
                {
                    "cluster_id": "01_cluster_a",
                    "leaves": [leaves[0]],
                },
                {
                    "cluster_id": "02_cluster_b",
                    "leaves": [leaves[1]],
                },
            ]
        }
        with self.assertRaises(SchemaError) as ctx2:
            self.service.facts_for_leaf("shared-architect", catalog=catalog)
        self.assertEqual(ctx2.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("domain:01_cluster_a/shared-architect", str(ctx2.exception))
        self.assertIn("domain:02_cluster_b/shared-architect", str(ctx2.exception))


if __name__ == "__main__":
    unittest.main()
