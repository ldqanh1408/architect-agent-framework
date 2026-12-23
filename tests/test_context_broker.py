"""Tests for SkillContextBroker (CTX-001..006, E2E-15)."""

import tempfile
import unittest
from pathlib import Path

from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.domain.errors import SchemaError, SecurityError


class TestSkillContextBroker(unittest.TestCase):
    def setUp(self) -> None:
        self.broker = SkillContextBroker()

    def test_section_aware_composition_and_selectors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "guide.md"
            src.write_text(
                "# Title\nIntro prose\n\n## Overview\nOverview content\n\n## Verification\nFitness checks\n\n## Internal Notes\nSecrets\n",
                encoding="utf-8",
            )
            pack = self.broker.compose_pack(
                job_id="probe:initial",
                agent_id="requirement-clarifier",
                sources={"guide": src},
                selectors=["overview", "verification"],
                token_budget=1000,
            )
            self.assertEqual(len(pack.sections), 2)
            sec_names = [s.name for s in pack.sections]
            self.assertIn("guide:overview", sec_names)
            self.assertIn("guide:verification", sec_names)
            self.assertNotIn("guide:internal_notes", sec_names)
            self.assertEqual(len(pack.omitted_sections), 0)

    def test_budget_omission_keeps_complete_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "large.md"
            src.write_text(
                "## Overview\nShort\n\n## Heavy Section\n" + ("long words " * 200),
                encoding="utf-8",
            )
            # Very small budget allowing only the short section
            pack = self.broker.compose_pack(
                job_id="job-1",
                agent_id="test-agent",
                sources={"doc": src},
                selectors=["overview", "heavy_section"],
                token_budget=10,
            )
            self.assertEqual(len(pack.sections), 1)
            self.assertEqual(pack.sections[0].name, "doc:overview")
            self.assertEqual(len(pack.omitted_sections), 1)
            self.assertIn("doc:heavy_section", pack.omitted_sections[0])

    def test_secret_in_source_blocks_composition(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src = Path(tmpdir) / "leaked.md"
            dummy_tok = "apikey_" + ("12345678" * 4)
            secret_line = f"SDD_JUDGE_API_KEY = '{dummy_tok}'"
            src.write_text(f"## Overview\n{secret_line}\n", encoding="utf-8")
            with self.assertRaises(SecurityError) as ctx:
                self.broker.compose_pack(
                    job_id="job-sec",
                    agent_id="test-agent",
                    sources={"leak": src},
                    selectors=["overview"],
                )
            self.assertEqual(ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")

    def test_ambiguous_bare_id_raises_err_frame_invalid(self) -> None:
        """AC2: Two leaves that share a skill_id looked up by bare id raise ERR-FRAME-INVALID naming both keys."""
        with tempfile.TemporaryDirectory() as tmpdir:
            derived = {
                "manifest": {
                    "leaves": [
                        {
                            "key": "domain:01_cluster_a/shared-leaf",
                            "skill_id": "shared-leaf",
                            "kind": "domain",
                            "origin_root": str(tmpdir),
                        },
                        {
                            "key": "domain:02_cluster_b/shared-leaf",
                            "skill_id": "shared-leaf",
                            "kind": "domain",
                            "origin_root": str(tmpdir),
                        },
                    ]
                }
            }
            node = {
                "path": "architecture/02-domains/01_cluster_a/shared-leaf/overview.md",
                "owner_skill": "shared-leaf",
                "kind": "domain",
            }
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
            self.assertIn("domain:01_cluster_a/shared-leaf", str(ctx.exception))
            self.assertIn("domain:02_cluster_b/shared-leaf", str(ctx.exception))

    def test_unmatched_owner_raises_or_empty_per_spec(self) -> None:
        """AC3: Unmatched owner raises ERR-FRAME-INVALID unless global page per S10.12/S04.6."""
        with tempfile.TemporaryDirectory() as tmpdir:
            derived = {
                "manifest": {
                    "leaves": [
                        {
                            "key": "domain:01_cluster_a/known-leaf",
                            "skill_id": "known-leaf",
                            "kind": "domain",
                            "origin_root": str(tmpdir),
                        }
                    ]
                }
            }
            # 1. Domain page with unknown leaf owner raises ERR-FRAME-INVALID (no cluster fallback)
            d_node = {
                "path": "architecture/02-domains/01_cluster_a/unknown-leaf/overview.md",
                "owner_skill": "unknown-leaf",
                "kind": "domain",
            }
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=d_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

            # 2. Task page with unknown leaf owner raises ERR-FRAME-INVALID
            t_node = {
                "path": "architecture/00-system-views/custom.md",
                "owner_skill": "missing-task",
                "kind": "task",
            }
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=t_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

            # 3. Global page with plugin agent gets no leaf context per S10.12/S04.6
            g_node = {
                "path": "architecture/00-plan/index.md",
                "owner_skill": "system-architect-agent",
            }
            g_ctx = self.broker.resolve_leaf_context(node=g_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(g_ctx["leaf_key"], "")
            self.assertEqual(g_ctx["always_load"], [])

            # 4. Global page with unknown owner that is not a plugin agent raises ERR-FRAME-INVALID
            bad_g_node = {
                "path": "architecture/00-plan/index.md",
                "owner_skill": "fake-skill",
            }
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=bad_g_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

    def test_exact_matching_no_suffix(self) -> None:
        """AC1: Match only exact id or key, never suffix."""
        with tempfile.TemporaryDirectory() as tmpdir:
            leaf_dir = Path(tmpdir) / "domains" / "01_cluster_a" / "my-leaf"
            leaf_dir.mkdir(parents=True, exist_ok=True)
            derived = {
                "manifest": {
                    "leaves": [
                        {
                            "key": "domain:01_cluster_a/my-leaf",
                            "skill_id": "my-leaf",
                            "kind": "domain",
                            "origin_root": str(tmpdir),
                        }
                    ]
                }
            }
            # Suffix of key without domain: prefix does NOT match
            suffix_node = {
                "path": "architecture/02-domains/01_cluster_a/my-leaf/overview.md",
                "owner_skill": "01_cluster_a/my-leaf",
                "kind": "domain",
            }
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=suffix_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

            # Exact key matches
            exact_node = {
                "path": "architecture/02-domains/01_cluster_a/my-leaf/overview.md",
                "owner_skill": "domain:01_cluster_a/my-leaf",
                "kind": "domain",
            }
            ctx_exact = self.broker.resolve_leaf_context(node=exact_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx_exact["leaf_key"], "domain:01_cluster_a/my-leaf")

    def test_ac2_owner_skill_validation_cases(self) -> None:
        """AC2 & AC5: empty owner, unknown owner, and bare system-architect raise ERR-FRAME-INVALID naming path; system-architect-agent gets no leaf context."""
        with tempfile.TemporaryDirectory() as tmpdir:
            derived = {
                "manifest": {
                    "leaves": [
                        {
                            "key": "domain:01_cluster_a/known-leaf",
                            "skill_id": "known-leaf",
                            "kind": "domain",
                            "origin_root": str(tmpdir),
                        }
                    ]
                }
            }
            page_path = "architecture/00-plan/index.md"

            # 1. Empty owner raises ERR-FRAME-INVALID naming page path
            empty_node = {"path": page_path, "owner_skill": ""}
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=empty_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
            self.assertIn(page_path, str(ctx.exception))

            # 2. Bare system-architect raises ERR-FRAME-INVALID naming page path
            bare_node = {"path": page_path, "owner_skill": "system-architect"}
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=bare_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
            self.assertIn(page_path, str(ctx.exception))

            # 3. Unknown owner raises ERR-FRAME-INVALID naming page path
            unknown_node = {"path": page_path, "owner_skill": "fake-skill"}
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=unknown_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
            self.assertIn(page_path, str(ctx.exception))

            # 4. system-architect-agent passes and gets no leaf context
            valid_node = {"path": page_path, "owner_skill": "system-architect-agent"}
            valid_ctx = self.broker.resolve_leaf_context(node=valid_node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(valid_ctx["leaf_key"], "")
            self.assertEqual(valid_ctx["always_load"], [])

    def test_ac3_no_leaf_key_fallback(self) -> None:
        """AC3: owner is read from owner_skill only, no leaf_key fallback."""
        with tempfile.TemporaryDirectory() as tmpdir:
            derived = {
                "manifest": {
                    "leaves": [
                        {
                            "key": "domain:01_cluster_a/known-leaf",
                            "skill_id": "known-leaf",
                            "kind": "domain",
                            "origin_root": str(tmpdir),
                        }
                    ]
                }
            }
            page_path = "architecture/00-plan/index.md"
            node = {
                "path": page_path,
                "leaf_key": "system-architect-agent",
            }
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
            self.assertIn(page_path, str(ctx.exception))

    def test_task_node_under_domain_folder_gets_leaf_context(self) -> None:
        """AC3/AC8: A task node under architecture/02-domains/ owned by an active task leaf gets that leaf's leaf_key."""
        with tempfile.TemporaryDirectory() as tmpdir:
            derived = {
                "manifest": {
                    "leaves": [
                        {
                            "key": "task:01_cluster_a/my-task-leaf",
                            "skill_id": "my-task-leaf",
                            "kind": "task",
                            "origin_root": str(tmpdir),
                        }
                    ]
                }
            }
            node = {
                "path": "architecture/02-domains/01_cluster_a/my-task-output.md",
                "owner_skill": "my-task-leaf",
                "kind": "task",
            }
            ctx = self.broker.resolve_leaf_context(node=node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx["leaf_key"], "task:01_cluster_a/my-task-leaf")

    def test_matched_leaf_without_origin_root_is_refused(self) -> None:
        """P05-24: a matched leaf with no origin root is refused, never resolved against the current directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            derived = {"manifest": {"leaves": [{"key": "task:01_cluster_a/no-origin", "skill_id": "no-origin", "kind": "task"}]}}
            node = {"path": "architecture/04-tasks/no-origin.md", "owner_skill": "no-origin", "kind": "task"}
            with self.assertRaises(SchemaError) as ctx:
                self.broker.resolve_leaf_context(node=node, workspace_root=tmpdir, derived=derived)
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

    def test_leaf_inputs_that_are_not_a_mapping_are_refused(self) -> None:
        """P05-24: derived leaf inputs come from disk; a non-mapping value is refused, not returned as a dict."""

        class _Catalog:
            def derived(self) -> dict:
                return {"inputs": {"leaves": {"task:x/y": ["not", "a", "mapping"]}}}

        with self.assertRaises(SchemaError) as ctx:
            SkillContextBroker.leaf_inputs("task:x/y", frame_catalog=_Catalog())
        self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")





if __name__ == "__main__":
    unittest.main()
