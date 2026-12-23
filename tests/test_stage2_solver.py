"""The Stage 2 plan solver (tasks M3-02, M3-03, M3-08): the plan follows the frames, the skeleton and the facts."""

from __future__ import annotations

import json
import tempfile
import unittest
from unittest.mock import Mock
from pathlib import Path

import yaml

from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, TreePreview
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.test_stage0_paid_skill_archetypes import REPO_ROOT, add_domain_leaf, make_plugin_root

LEAF = "alpha-ledger-architect"


def _slot(
    slot_id: str,
    path: str,
    *,
    kind: str = "content",
    page_class: str = "overview",
    diataxis_quadrant: str = "explanation",
    when: str = "always",
    **extra: object,
) -> dict[str, object]:
    return {
        "slot_id": slot_id,
        "path": path,
        "kind": kind,
        "page_class": page_class,
        "diataxis_quadrant": diataxis_quadrant,
        "template": "_shared/assets/output-template-overview.md",
        "id_prefix": "TEST",
        "obligation": "required",
        "when": when,
        **extra,
    }


SLOTS = [
    _slot("readme", "README.md", kind="structural"),
    _slot("gate", "gate.md", when="evidence.has('persisted_dataset')"),
    _slot("design", "{module}/design.md", page_class="mechanism", diataxis_quadrant="how-to", when="module_count >= 1", repeat="per_module"),
    _slot("mod-dir", "{module}/", kind="folder", repeat="per_module"),
    _slot("deep", "deep.md", when="workspace.level in ['maximal']"),
    _slot("rare", "rare.md", repeat="per_variant"),
]
LEDGER_MODULES = {
    "orders": {"context_slug": "sales", "evidence_tokens": ["persisted_dataset"]},
    "quotes": {"context_slug": "sales", "evidence_tokens": []},
    "ship": {"context_slug": "logistics", "evidence_tokens": []},
}


def tails(paths: list[str]) -> list[str]:
    return sorted(p.rsplit(f"{LEAF}/", 1)[1] for p in paths)


class TestStage2Solver(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.plugin = make_plugin_root(base / "plugin")
        self.workspace = base / "ws"
        self.workspace.mkdir()
        self.leaf = add_domain_leaf(self.plugin, LEAF, ["alpha"], "Alpha role")
        contract_path = self.leaf / "skill-contract.yml"
        contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
        contract["required_outputs"] = [
            {"path": "00-overview/alpha-ledger-architect-overview.md", "page_class": "overview", "diataxis_quadrant": "explanation"},
            {"path": "README.md", "page_class": "overview", "diataxis_quadrant": "explanation"},
            {"path": "verification/fitness-self-check.md", "page_class": "verification", "diataxis_quadrant": "reference"},
        ]
        contract_path.write_text(yaml.safe_dump(contract, sort_keys=False), encoding="utf-8")
        self.set_slots(SLOTS)
        path = layout_for(self.workspace).path("canonical_ledger")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"modules": LEDGER_MODULES, "ledger_sha256": "x"}), encoding="utf-8")

    def set_slots(self, slots: list[dict]) -> None:
        path = self.leaf / "workspace-template.yml"
        template = yaml.safe_load(path.read_text(encoding="utf-8"))
        template["slots"] = slots
        path.write_text(yaml.safe_dump(template, sort_keys=False), encoding="utf-8")

    def plan(
        self, skills: list[str] | None = None, contexts: list[str] | None = None, profile: str = "standard"
    ) -> TreePreview:
        planner = Stage2TreePlannerService(
            self.workspace,
            asset_resolver=Mock(headings_for_slot=Mock(return_value=[])),
            contracts_repo=ContractRepository(REPO_ROOT),
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(self.workspace, self.plugin),
        )
        chosen = [LEAF] if skills is None else skills
        passport = {
            "skills": [{"skill_id": s} for s in chosen],
            "decision": {"choice": "pass", "verified": True, "rail": "rail_a"},
        }
        return planner.plan_tree("r1", passport, ["sales", "logistics"] if contexts is None else contexts, profile)

    @staticmethod
    def frame_paths(preview: TreePreview) -> list[str]:
        return [n.path for n in preview.nodes if n.source == "frame"]

    def test_conditions_repeats_and_contexts_resolve_from_facts(self) -> None:
        paths = self.frame_paths(self.plan())
        sales = tails([p for p in paths if "/sales/" in p])
        logistics = tails([p for p in paths if "/logistics/" in p])
        required = ["00-overview/alpha-ledger-architect-overview.md", "README.md", "verification/fitness-self-check.md"]
        self.assertEqual(sales, sorted(required + ["gate.md", "orders/design.md", "quotes/design.md"]))
        self.assertEqual(logistics, sorted(required + ["ship/design.md"]))

    def test_level_condition_and_unknown_repeat_are_reported(self) -> None:
        self.assertTrue(any(p.endswith("/deep.md") for p in self.frame_paths(self.plan(profile="maximal"))))
        standard = self.plan()
        self.assertFalse(any(p.endswith("/deep.md") for p in self.frame_paths(standard)))
        self.assertTrue(any("per_variant" in s["reason"] for s in standard.skipped))

    def test_unselected_and_missing_frames_contribute_nothing(self) -> None:
        self.assertEqual(self.frame_paths(self.plan(skills=[])), [])
        preview = self.plan(skills=["no-such-frame"])
        self.assertEqual(self.frame_paths(preview), [])
        self.assertTrue(any(s["source"] == "no-such-frame" for s in preview.skipped))

    def test_required_outputs_come_from_the_contract(self) -> None:
        self.set_slots([{**SLOTS[1], "when": "evidence.has('access_control')"}])
        paths = self.frame_paths(self.plan(contexts=["sales"]))
        self.assertTrue(paths and all("/sales/" in p for p in paths))
        self.assertTrue(any(p.endswith("/README.md") for p in paths))

    def test_changing_a_frame_changes_the_plan_without_code(self) -> None:
        before = self.plan()
        self.set_slots([SLOTS[0], {**SLOTS[2], "path": "{module}/renamed.md"}])
        after = self.plan()
        self.assertNotEqual(before.digest, after.digest)
        self.assertTrue(any(p.endswith("orders/renamed.md") for p in self.frame_paths(after)))
        self.assertFalse(any(p.endswith("orders/design.md") for p in self.frame_paths(after)))

    def test_adding_a_frame_adds_its_nodes_and_owner(self) -> None:
        one = self.plan()
        add_domain_leaf(self.plugin, "beta-ledger-architect", ["beta"], "Beta role")
        two = self.plan(skills=[LEAF, "beta-ledger-architect"])
        self.assertGreater(len(two.nodes), len(one.nodes))
        self.assertIn("beta-ledger-architect", {n.owner_skill for n in two.nodes})

    def test_skeleton_gives_global_nodes_and_respects_level(self) -> None:
        standard = self.plan(skills=[])
        self.assertTrue(standard.nodes)
        self.assertTrue(
            all(n.source == "skeleton" and n.owner_skill and "{" not in n.owner_skill for n in standard.nodes)
        )
        self.assertLess(len(self.plan(skills=[], profile="seed").nodes), len(standard.nodes))

    def test_plan_levels_come_from_the_skeleton_contract(self) -> None:
        from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
        from architect_framework.domain.models.agent_roles import ROLE_TOKENS

        skeleton = FrameCatalog(self.workspace, self.plugin).derived()["skeleton"]
        tokens = dict(ROLE_TOKENS)
        inputs = PlanInputs([], skeleton, tokens, [], [], {}, "standard")
        self.assertTrue(solve_plan(inputs).nodes)
        with self.assertRaises(ValueError):
            solve_plan(PlanInputs([], {**skeleton, "levels": ["only"]}, {}, [], [], {}, "standard"))

    def test_plan_is_deterministic_and_context_order_free(self) -> None:
        a = self.plan(contexts=["sales", "logistics"])
        b = self.plan(contexts=["logistics", "sales"])
        self.assertEqual([n.path for n in a.nodes], [n.path for n in b.nodes])
        self.assertEqual(a.digest, b.digest)

    def test_no_contexts_means_no_domain_pages(self) -> None:
        self.assertEqual(self.frame_paths(self.plan(contexts=[])), [])

    def test_a_context_without_ledger_modules_is_its_own_module(self) -> None:
        paths = self.frame_paths(self.plan(contexts=["solo"]))
        self.assertTrue(any(p.endswith(f"/solo/{LEAF}/solo/design.md") for p in paths))

    def _derived_inputs(self, **overrides: object) -> object:
        from architect_framework.application.stages.stage2_solver import PlanInputs
        from architect_framework.domain.models.agent_roles import ROLE_TOKENS

        derived = FrameCatalog(self.workspace, self.plugin).derived()
        skeleton = {**derived["skeleton"], "catalog": derived["catalog"], "inputs": derived["inputs"]}
        kwargs: dict[str, object] = {
            "frames": [],
            "skeleton": skeleton,
            "role_tokens": dict(ROLE_TOKENS),
            "selected_skills": [LEAF],
            "contexts": ["sales"],
            "ledger_modules": LEDGER_MODULES,
            "level": "standard",
            "workspace_root": None,
            "catalog_digest": derived["catalog_digest"],
        }
        kwargs.update(overrides)
        return PlanInputs(**kwargs)  # type: ignore[arg-type]

    def test_same_inputs_and_catalog_digest_yield_same_plan_digest(self) -> None:
        from architect_framework.application.stages.stage2_solver import solve_plan

        plan_a = solve_plan(self._derived_inputs())
        plan_b = solve_plan(self._derived_inputs())
        self.assertTrue(plan_a.digest)
        self.assertEqual(plan_a.digest, plan_b.digest)
        self.assertEqual(plan_a.catalog_digest, self._derived_inputs().catalog_digest)  # type: ignore[attr-defined]

        plan_diff_cat = solve_plan(self._derived_inputs(catalog_digest="different-catalog-digest"))
        self.assertNotEqual(plan_a.digest, plan_diff_cat.digest)

        plan_diff_level = solve_plan(self._derived_inputs(level="maximal"))
        self.assertNotEqual(plan_a.digest, plan_diff_level.digest)

    def test_every_node_has_valid_kind_and_owner_skill(self) -> None:
        from architect_framework.application.stages.stage2_solver import solve_plan

        task_dir = self.plugin / "exported_skills" / "tasks" / "01-discovery" / "sample-task"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / "skill-contract.yml").write_text(
            yaml.safe_dump(
                {
                    "schema_version": "2026.11",
                    "contract_version": "2.2",
                    "extends": "_shared/contracts/base-skill-contract.yml",
                    "skill": "sample-task",
                    "kind": "task",
                    "family_id": "01-discovery",
                    "profile_pack": "core",
                    "role": "Sample task",
                    "standards_refs": ["ISO/IEC/IEEE 42010:2022"],
                    "concerns": ["Discovery"],
                    "fast_exit_criteria": ["sample deliverable verified"],
                    "negative_triggers": ["out of scope"],
                    "ssot_authority": {"canonical_topics": ["sample-task-deliverable"], "delta_only_topics": []},
                    "triggers": ["sample"],
                    "inputs": [{"name": "workspace", "type": "md", "required": True, "source": "workspace"}],
                    "owns": ["architecture/01-global-strategy/00-context/sample-task.md"],
                    "required_outputs": [
                        {
                            "path": "architecture/01-global-strategy/00-context/sample-task.md",
                            "page_class": "requirement",
                            "diataxis_quadrant": "reference",
                        }
                    ],
                    "typed_handoffs": {"consumes": [], "produces": []},
                    "skill_blocking_conditions": [{"code": "MISSING-AUTHORITY", "when": "Context missing"}],
                    "compatible_domain_clusters": ["99-test-group"],
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan = solve_plan(self._derived_inputs(selected_skills=[LEAF, "sample-task"]))
        kinds = {n["kind"] for n in plan.nodes}
        self.assertEqual(kinds, {"global", "domain", "task"})
        for node in plan.nodes:
            self.assertIn(node["kind"], ("global", "domain", "task"))
            self.assertTrue(node.get("owner_skill"))
            self.assertNotIn("{", node["owner_skill"])
            for req_key in ("path", "page_class", "owner_skill", "kind", "obligation", "wave", "template", "inputs"):
                self.assertIn(req_key, node)
            self.assertIsInstance(node["inputs"], list)

    def test_solve_plan_reads_only_derived_skeleton_not_frames_or_disk(self) -> None:
        from architect_framework.application.stages.stage2_solver import solve_plan

        inputs = self._derived_inputs()
        baseline = solve_plan(inputs)
        # Mutate workspace-template.yml on disk and pass stale/contradictory frames: solve_plan must ignore both
        self.set_slots([_slot("mutated", "mutated-on-disk.md")])
        stale_frame = {
            "skill_id": LEAF,
            "kind": "domain",
            "availability": {"contract": "VALID"},
            "ownership": {"owns": [f"<output_root>/architecture/02-domains/99-test-group/{{submodule}}/{LEAF}/**"]},
            "workspace": {
                "contribution": "defined",
                "slots": [{"path": "from-stale-frame.md", "kind": "content", "page_class": "overview", "obligation": "mandatory", "when": "always"}],
            },
        }
        re_solved = solve_plan(self._derived_inputs(frames=[stale_frame], skeleton=inputs.skeleton, catalog_digest=inputs.catalog_digest))  # type: ignore[attr-defined]
        paths = [n["path"] for n in re_solved.nodes]
        self.assertEqual(paths, [n["path"] for n in baseline.nodes])
        self.assertFalse(any(p.endswith("mutated-on-disk.md") or p.endswith("from-stale-frame.md") for p in paths))

    def test_solve_plan_expands_variants_and_detects_conflicts(self) -> None:
        from architect_framework.application.stages.stage2_solver import solve_plan
        from architect_framework.domain.errors import SchemaError

        self.set_slots([
            _slot("api-var", "{variant}/api.md", variant_key="version", variant_default="v1")
        ])
        variants = {"version": {"key": "version", "values": ["v1", "v2"], "evidence": {}, "assumption": False}}
        plan = solve_plan(self._derived_inputs(variants=variants))
        variant_nodes = [n for n in plan.nodes if n["kind"] == "domain" and n["path"].endswith("/api.md")]
        self.assertEqual([n.get("variant") for n in variant_nodes], ["v1", "v2"])

        assumed = solve_plan(self._derived_inputs(variants={}))
        assumed_nodes = [n for n in assumed.nodes if n["kind"] == "domain" and n["path"].endswith("/api.md")]
        self.assertEqual(len(assumed_nodes), 1)
        self.assertEqual(assumed_nodes[0].get("variant"), "v1")
        self.assertTrue(assumed_nodes[0].get("assumption"))

        self.set_slots([
            _slot("dup-var", "{variant}/dup.md", variant_key="version", variant_default="v1"),
            _slot("dup-v1", "v1/dup.md"),
        ])
        with self.assertRaises(SchemaError) as ctx:
            solve_plan(self._derived_inputs(variants=variants))
        self.assertEqual(ctx.exception.code, "ERR-VARIANT-CONFLICT")


if __name__ == "__main__":
    unittest.main()
