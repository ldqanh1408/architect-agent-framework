"""Stage 2 mutation and no-hardcode tests (task M3-08).

The plan is a function of the frames, the skeleton and the facts. Every mutation here edits data in a temporary plugin
root and asserts that the plan and what is persisted for the console change with no code edit; a scan proves that the
Stage 2 modules carry no skill, cluster or context name of the catalog.
"""

from __future__ import annotations

import ast
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, TreePreview
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.corpus import load_corpus
from tests.test_stage0_paid_skill_archetypes import REPO_ROOT, add_domain_leaf, make_plugin_root
from tests.test_stage2_solver import LEAF, LEDGER_MODULES, SLOTS

VERIFIED = {"choice": "pass", "verified": True, "rail": "rail_a"}
STAGES = REPO_ROOT / "architect_framework" / "application" / "stages"


class TestStage2Mutation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.plugin = make_plugin_root(base / "plugin")
        self.ws = base / "ws"
        self.ws.mkdir()
        self.leaf = self.add_leaf(LEAF)
        ledger = layout_for(self.ws).path("canonical_ledger")
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(json.dumps({"modules": LEDGER_MODULES, "ledger_sha256": "x"}), encoding="utf-8")

    def add_leaf(self, name: str) -> Path:
        leaf = add_domain_leaf(self.plugin, name, [name.split("-")[0]], f"{name} role")
        contract = leaf / "skill-contract.yml"
        contract.write_text(contract.read_text(encoding="utf-8").replace("business-architect", name), encoding="utf-8")
        self.edit(leaf / "workspace-template.yml", lambda t: t.update(slots=SLOTS))
        return leaf

    @staticmethod
    def edit(path: Path, change) -> None:  # noqa: ANN001
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def set_slot(self, slot_path: str, **changes: Any) -> None:
        def change(template: dict[str, Any]) -> None:
            for slot in template["slots"]:
                if slot["path"] == slot_path:
                    slot.update(changes)

        self.edit(self.leaf / "workspace-template.yml", change)

    def plan(self, skills: list[str] | None = None, repo_root: Path = REPO_ROOT) -> TreePreview:
        planner = Stage2TreePlannerService(
            self.ws,
            contracts_repo=ContractRepository(repo_root),
            jev_gateway=UnifiedJevGateway(),
            frame_catalog=FrameCatalog(self.ws, self.plugin),
        )
        chosen = [LEAF] if skills is None else skills
        return planner.plan_tree(
            "r1", {"skills": [{"skill_id": s} for s in chosen], "decision": VERIFIED}, ["sales", "logistics"]
        )

    def persisted(self) -> dict[str, Any]:
        """What the console projects: the preview file the planner wrote."""
        return json.loads((self.ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]

    def paths(self, preview: TreePreview) -> set[str]:
        return {n.path for n in preview.nodes if n.source == "frame"}

    # -- the plan follows the data ---------------------------------------------------------------
    def test_adding_a_frame_changes_the_plan_and_the_projection(self) -> None:
        before = self.plan()
        self.add_leaf("beta-ledger-architect")
        after = self.plan(skills=[LEAF, "beta-ledger-architect"])
        self.assertNotEqual(before.digest, after.digest)
        self.assertEqual(
            self.paths(before),
            {p for p in self.paths(after) if f"/{LEAF}/" in p or p.endswith(f"/{LEAF}-overview.md")} | set(),
        )
        persisted = {n["owner_skill"] for n in self.persisted()["nodes"]}
        self.assertIn("beta-ledger-architect", persisted)
        frames = {f["skill_id"] for f in FrameCatalog(self.ws, self.plugin).frame_projection()["frames"]}
        self.assertIn("beta-ledger-architect", frames)

    def test_changing_a_slot_changes_the_plan_and_the_projection(self) -> None:
        before = self.plan()
        self.set_slot("{module}/design.md", path="{module}/renamed.md")
        after = self.plan()
        self.assertNotEqual(before.digest, after.digest)
        self.assertTrue(any(p.endswith("/orders/renamed.md") for p in self.paths(after)))
        self.assertFalse(any(p.endswith("/orders/design.md") for p in self.paths(after)))
        self.assertTrue(any(n["path"].endswith("/orders/renamed.md") for n in self.persisted()["nodes"]))

    def test_changing_the_owner_root_of_a_frame_moves_its_pages(self) -> None:
        before = self.plan()
        moved = self.leaf.parent.parent / "99-moved" / self.leaf.name
        moved.parent.mkdir(parents=True, exist_ok=True)
        self.leaf.rename(moved)
        self.leaf = moved
        moved_root = f"architecture/02-domains/99-moved/{{submodule}}/{LEAF}/"
        self.edit(self.leaf / "skill-contract.yml", lambda c: c.update(cluster_id="99-moved", owns=[moved_root]))
        self.edit(
            self.leaf / "workspace-template.yml",
            lambda t: t.update(cluster="99-moved", owns_root=moved_root),
        )
        after = self.plan()
        self.assertNotEqual(before.digest, after.digest)
        self.assertIn(f"architecture/02-domains/99-moved/sales/{LEAF}/orders/design.md", self.paths(after))
        self.assertFalse(any(p.endswith("/orders/design.md") and "99-moved" not in p for p in self.paths(after)))
        self.assertTrue(all(n["owner_skill"] == LEAF for n in self.persisted()["nodes"] if n["source"] == "frame"))

    def test_changing_the_owner_of_a_skeleton_slot_changes_the_plan(self) -> None:
        before = self.plan(skills=[], repo_root=self.plugin)
        spine_contract = (
            self.plugin / "exported_skills" / "tasks" / "00-workspace-spine" / "workspace-bootstrap-manifest" / "skill-contract.yml"
        )
        self.edit(
            spine_contract,
            lambda c: [slot.update(owner="stage4-verification-agent") for slot in c.get("document_tree_slots", [])],
        )
        after = self.plan(skills=[], repo_root=self.plugin)
        self.assertNotEqual(before.digest, after.digest)
        self.assertNotEqual([n.owner_skill for n in before.nodes], [n.owner_skill for n in after.nodes])

    def test_changing_a_condition_changes_the_plan_and_the_digest(self) -> None:
        before = self.plan()
        self.assertEqual([p for p in self.paths(before) if "logistics" in p and p.endswith("/gate.md")], [])
        self.set_slot("gate.md", when="always")
        after = self.plan()
        self.assertTrue([p for p in self.paths(after) if "logistics" in p and p.endswith("/gate.md")])
        self.assertNotEqual(before.digest, after.digest)
        self.assertNotEqual(before.digest, self.persisted()["digest"])

    def test_changing_a_repeat_changes_the_plan_and_the_digest(self) -> None:
        before = self.plan()
        self.assertTrue(any(p.endswith("/orders/design.md") for p in self.paths(before)))
        self.set_slot("{module}/design.md", repeat="per_unknown_thing")
        after = self.plan()
        self.assertFalse(any(p.endswith("/orders/design.md") for p in self.paths(after)))
        self.assertNotEqual(before.digest, after.digest)
        self.assertTrue(any("per_unknown_thing" in s["reason"] for s in after.skipped))

    def test_the_same_data_gives_the_same_digest(self) -> None:
        self.assertEqual(self.plan().digest, self.plan().digest)


# -- no hard-coded catalog names in the Stage 2 modules -----------------------------------------------
def string_constants(path: Path) -> list[str]:
    """Every string literal of a module except docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


def forbidden_names() -> set[str]:
    """Skill ids, cluster ids and the context names of the labelled corpus, all read from the catalog at test time."""
    with tempfile.TemporaryDirectory() as tmp:
        catalog = FrameCatalog(Path(tmp), plugin_root=REPO_ROOT)
        names: set[str] = set()
        for frame in catalog.frame_projection()["frames"]:
            names.update((str(frame["skill_id"]), str(frame["group_id"])))
        for archetype in catalog.load_domain_archetypes()["archetypes"]:
            names.add(str(archetype.get("cluster_id") or ""))
    for project in load_corpus():
        names.update(str(c) for c in project.contexts)
    return {n for n in names if len(n) > 2}


class TestNoHardcodedCatalogNames(unittest.TestCase):
    def test_the_forbidden_set_comes_from_the_catalog_and_is_not_trivial(self) -> None:
        names = forbidden_names()
        self.assertGreater(len(names), 100)
        self.assertIn("business-architect", names)

    def test_no_skill_cluster_or_context_name_is_a_literal_in_stage2_or_the_runner(self) -> None:
        names = forbidden_names()
        pattern = re.compile(
            r"(?<![\w-])(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![\w-])"
        )
        modules = sorted(STAGES.glob("stage2_*.py")) + [STAGES / "stage_runner.py"]
        self.assertGreaterEqual(len(modules), 5)
        found = {
            f"{module.name}: {match.group(1)!r} in {literal!r}"
            for module in modules
            for literal in string_constants(module)
            for match in pattern.finditer(literal)
        }
        self.assertEqual(found, set())

    def test_the_scan_catches_a_hardcoded_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / "stage2_fake.py"
            module.write_text('"""doc business-architect"""\nOWNER = "business-architect"\n', encoding="utf-8")
            literals = string_constants(module)
        self.assertEqual(literals, ["business-architect"])


if __name__ == "__main__":
    unittest.main()
