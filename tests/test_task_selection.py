"""Unit tests for task selection and task pages (DP-TASK, D-23, SPEC_04 S04.5, SPEC_10 S10.2)."""

from __future__ import annotations

import unittest
from pathlib import Path

from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
from architect_framework.domain.errors import SchemaError

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestTaskSelection(unittest.TestCase):
    def test_task_frames_contribute_nothing_removed(self) -> None:
        """AC2: 'task frames contribute nothing' removed from stage2_solver."""
        solver_code = (REPO_ROOT / "architect_framework" / "application" / "stages" / "stage2_solver.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("task frames contribute nothing", solver_code.lower())
        self.assertNotIn("task frames and frames that declare no layout contribute nothing", solver_code.lower())

    def test_dp_task_contract_exists_and_valid(self) -> None:
        """contracts/dp/DP-TASK.yml exists and has required DP fields."""
        import yaml

        contract_path = REPO_ROOT / "contracts" / "dp" / "DP-TASK.yml"
        self.assertTrue(contract_path.is_file(), "contracts/dp/DP-TASK.yml must exist")
        data = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("decision_point_id"), "DP-TASK")
        self.assertEqual(data.get("stage_code"), "stage2")
        self.assertIn("options", data)

    def test_clear_task_selected_at_rung_1(self) -> None:
        """Clear task with score >= 1, >= 1 anchored evidence, no anti-trigger is selected."""
        domain_frame = {
            "skill_id": "core-domain",
            "kind": "domain",
            "group_id": "01_business_architecture",
            "cluster_id": "01_business_architecture",
            "compatible_task_families": ["01_discovery"],
            "availability": {"contract": "VALID"},
            "workspace": {"contribution": "defined"},
            "ownership": {"owns": ["<output_root>/architecture/02-domains/01_business_architecture/{submodule}/core-domain/**"]},
        }
        task_frame = {
            "skill_id": "assumption-discovery",
            "kind": "task",
            "group_id": "01_discovery",
            "family_id": "01_discovery",
            "role": "Surface underlying assumptions",
            "triggers": ["assumption"],
            "anti_triggers": ["prohibited_marker"],
            "required_inputs": ["problem_brief"],
            "required_outputs": [
                {
                    "path": "architecture/01-global-strategy/00-context/assumption-log.md",
                    "page_class": "requirement",
                }
            ],
            "availability": {"contract": "VALID"},
        }
        skeleton = {
            "global": {
                "bands": [
                    {"id": "01-global-strategy", "path": "01-global-strategy/", "from_level": "seed"}
                ]
            }
        }
        ledger_modules = {
            "core": {"context_slug": "core", "evidence_tokens": ["assumption", "problem_brief"]}
        }
        inputs = PlanInputs(
            frames=[domain_frame, task_frame],
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["core-domain"],
            contexts=["core"],
            ledger_modules=ledger_modules,
            level="standard",
        )
        plan = solve_plan(inputs)
        task_nodes = [n for n in plan.nodes if n["kind"] == "task"]
        self.assertEqual(len(task_nodes), 1)
        self.assertEqual(task_nodes[0]["owner_skill"], "assumption-discovery")
        self.assertEqual(task_nodes[0]["path"], "architecture/01-global-strategy/00-context/assumption-log.md")

    def test_task_dropped_reasons(self) -> None:
        """Dropped tasks listed with reason (level, anti-trigger, incompatible domain, outside tree with leaf reason)."""
        domain_frame = {
            "skill_id": "core-domain",
            "kind": "domain",
            "group_id": "01_business_architecture",
            "compatible_task_families": ["01_discovery", "07_system_modeling"],
            "availability": {"contract": "VALID"},
            "workspace": {"contribution": "defined"},
            "ownership": {"owns": ["<output_root>/architecture/02-domains/01_business_architecture/{submodule}/core-domain/**"]},
        }
        outside_tree_task = {
            "skill_id": "code-diagram",
            "kind": "task",
            "group_id": "07_system_modeling",
            "role": "Code diagrams",
            "triggers": ["code"],
            "required_outputs": [
                {
                    "path": "architecture/tasks/{run-id}/code-diagram/c4-code-diagram.md",
                    "page_class": "diagram",
                    "refused_slot": "§4.1a: C4 has four levels and this tree builds three.",
                }
            ],
            "availability": {"contract": "VALID"},
        }
        anti_trigger_task = {
            "skill_id": "anti-task",
            "kind": "task",
            "group_id": "01_discovery",
            "role": "Anti task",
            "triggers": ["discovery"],
            "anti_triggers": ["bad_token"],
            "required_outputs": [
                {"path": "architecture/01-global-strategy/anti.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        incompat_domain_task = {
            "skill_id": "incompat-task",
            "kind": "task",
            "group_id": "01_discovery",
            "compatible_domain_clusters": ["99_other_domain"],
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/01-global-strategy/incompat.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        level_task = {
            "skill_id": "high-level-task",
            "kind": "task",
            "group_id": "01_discovery",
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/04-delivery/high.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        skeleton = {
            "global": {
                "bands": [
                    {"id": "01-global-strategy", "path": "01-global-strategy/", "from_level": "seed"},
                    {"id": "04-delivery", "path": "04-delivery/", "from_level": "portfolio"},
                ]
            }
        }
        ledger_modules = {
            "core": {"context_slug": "core", "evidence_tokens": ["discovery", "code", "bad_token"]}
        }
        inputs = PlanInputs(
            frames=[domain_frame, outside_tree_task, anti_trigger_task, incompat_domain_task, level_task],
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["core-domain"],
            contexts=["core"],
            ledger_modules=ledger_modules,
            level="minimal",
        )
        plan = solve_plan(inputs)
        skipped_map = {s["source"]: s["reason"] for s in plan.skipped}
        self.assertIn("code-diagram", skipped_map)
        self.assertTrue("outside the tree" in skipped_map["code-diagram"] or "not used in 1.0.0" in skipped_map["code-diagram"])
        self.assertIn("§4.1a", skipped_map["code-diagram"])

        self.assertIn("anti-task", skipped_map)
        self.assertIn("anti-trigger", skipped_map["anti-task"])

        self.assertIn("incompat-task", skipped_map)
        self.assertIn("incompatible domain", skipped_map["incompat-task"])

        self.assertIn("high-level-task", skipped_map)
        self.assertIn("level", skipped_map["high-level-task"])

    def test_output_outside_active_domains_raises_frame_invalid(self) -> None:
        """Output under architecture/02-domains/ for an inactive domain raises ERR-FRAME-INVALID."""
        domain_frame = {
            "skill_id": "core-domain",
            "kind": "domain",
            "group_id": "01_business_architecture",
            "compatible_task_families": ["01_discovery"],
            "availability": {"contract": "VALID"},
            "workspace": {"contribution": "defined"},
            "ownership": {"owns": ["<output_root>/architecture/02-domains/01_business_architecture/{submodule}/core-domain/**"]},
        }
        invalid_task = {
            "skill_id": "invalid-output-task",
            "kind": "task",
            "group_id": "01_discovery",
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/02-domains/99_inactive_domain/output.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        skeleton = {
            "global": {
                "bands": [
                    {"id": "02-domains", "path": "02-domains/", "from_level": "seed"}
                ]
            }
        }
        inputs = PlanInputs(
            frames=[domain_frame, invalid_task],
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["core-domain", "invalid-output-task"],
            contexts=["core"],
            ledger_modules={"core": {"context_slug": "core", "evidence_tokens": ["discovery"]}},
            level="standard",
        )
        with self.assertRaises(SchemaError) as cm:
            solve_plan(inputs)
        self.assertEqual(cm.exception.code, "ERR-FRAME-INVALID")

    def test_undecided_task_creates_dp_task_decision(self) -> None:
        """Undecided tasks go up the ladder as DP-TASK decision (multi-select SELECTION)."""
        domain_frame = {
            "skill_id": "core-domain",
            "kind": "domain",
            "group_id": "01_business_architecture",
            "compatible_task_families": ["01_discovery"],
            "availability": {"contract": "VALID"},
            "workspace": {"contribution": "defined"},
            "ownership": {"owns": ["<output_root>/architecture/02-domains/01_business_architecture/{submodule}/core-domain/**"]},
        }
        undecided_task = {
            "skill_id": "maybe-task",
            "kind": "task",
            "group_id": "01_discovery",
            "role": "Ambiguous discovery task",
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/01-global-strategy/maybe.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        alt_task = {
            "skill_id": "alt-task",
            "kind": "task",
            "group_id": "01_discovery",
            "role": "Alternative discovery task",
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/01-global-strategy/maybe.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        skeleton = {
            "global": {
                "bands": [
                    {"id": "01-global-strategy", "path": "01-global-strategy/", "from_level": "seed"}
                ]
            }
        }
        inputs = PlanInputs(
            frames=[domain_frame, undecided_task, alt_task],
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["core-domain"],
            contexts=["core"],
            ledger_modules={"core": {"context_slug": "core", "evidence_tokens": ["discovery"]}},
            level="standard",
        )
        plan = solve_plan(inputs)
        self.assertEqual(len(plan.decisions), 1)
        dec = plan.decisions[0]
        self.assertEqual(dec["dp_id"], "DP-TASK")
        self.assertEqual(dec["status"], "NEEDS_HUMAN")
        self.assertTrue(dec["question"]["select_many"])
        self.assertIn("maybe-task", [o["option_id"] for o in dec["question"]["options"]])

    def test_duplicate_path_conflict_triggers_selection(self) -> None:
        """Two task leaves declaring the same path is a conflict -> SELECTION."""
        domain_frame = {
            "skill_id": "core-domain",
            "kind": "domain",
            "group_id": "01_business_architecture",
            "compatible_task_families": ["01_discovery"],
            "availability": {"contract": "VALID"},
            "workspace": {"contribution": "defined"},
            "ownership": {"owns": ["<output_root>/architecture/02-domains/01_business_architecture/{submodule}/core-domain/**"]},
        }
        task_a = {
            "skill_id": "task-a",
            "kind": "task",
            "group_id": "01_discovery",
            "role": "Task A",
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/01-global-strategy/same.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        task_b = {
            "skill_id": "task-b",
            "kind": "task",
            "group_id": "01_discovery",
            "role": "Task B",
            "triggers": ["discovery"],
            "required_outputs": [
                {"path": "architecture/01-global-strategy/same.md", "page_class": "overview"}
            ],
            "availability": {"contract": "VALID"},
        }
        skeleton = {
            "global": {
                "bands": [
                    {"id": "01-global-strategy", "path": "01-global-strategy/", "from_level": "seed"}
                ]
            }
        }
        inputs = PlanInputs(
            frames=[domain_frame, task_a, task_b],
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["core-domain"],
            contexts=["core"],
            ledger_modules={"core": {"context_slug": "core", "evidence_tokens": ["discovery"]}},
            level="standard",
        )
        plan = solve_plan(inputs)
        # Both conflicting tasks are moved to undecided
        task_nodes = [n for n in plan.nodes if n["kind"] == "task"]
        self.assertEqual(len(task_nodes), 0, "Conflicting tasks should not be chosen automatically")
        self.assertEqual(len(plan.decisions), 1)
        self.assertIn("task-a", plan.decisions[0]["tasks"])
        self.assertIn("task-b", plan.decisions[0]["tasks"])


if __name__ == "__main__":
    unittest.main()
