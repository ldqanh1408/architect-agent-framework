"""M3-01: Frames phases 1 to 3 hold on the current tree (two-file leaves, neutral catalog, discovery, no central maps)."""

from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

ROOT = Path(__file__).resolve().parent.parent
EXPORTED = ROOT / "exported_skills"
PAIR = {"skill-contract.yml", "workspace-template.yml"}
LEAF_ROOTS = ("domains", "tasks")


def _leaves() -> list[Path]:
    return sorted(
        p.parent for p in EXPORTED.rglob("skill-contract.yml") if p.relative_to(EXPORTED).parts[0] in LEAF_ROOTS
    )


class TwoFileLeafTests(unittest.TestCase):
    def test_every_leaf_is_exactly_its_descriptors(self) -> None:
        leaves = _leaves()
        self.assertGreater(len(leaves), 100)
        for leaf in leaves:
            self.assertEqual({p.name for p in leaf.iterdir()}, PAIR if "domains" in leaf.parts else {"skill-contract.yml"}, str(leaf))

    def test_every_workspace_template_has_a_contract_next_to_it(self) -> None:
        for template in EXPORTED.rglob("workspace-template.yml"):
            if template.relative_to(EXPORTED).parts[0] in LEAF_ROOTS:
                self.assertTrue((template.parent / "skill-contract.yml").is_file(), str(template))


class NeutralCatalogTests(unittest.TestCase):
    def test_python_sources_name_no_exported_skill_id(self) -> None:
        ids = {leaf.name for leaf in _leaves()}
        offenders = []
        for path in (ROOT / "architect_framework").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for skill_id in ids:
                if re.search(r"""["']""" + re.escape(skill_id) + r"""["']""", text):
                    offenders.append(f"{path.relative_to(ROOT)}: {skill_id}")
        self.assertEqual(offenders, [])

    def test_no_python_module_reads_the_central_archetype_vocabulary(self) -> None:
        for path in (ROOT / "architect_framework").rglob("*.py"):
            self.assertNotIn("archetype-vocabulary", path.read_text(encoding="utf-8"), str(path))


class DiscoveryTests(unittest.TestCase):
    @staticmethod
    def _rename(leaf: Path, skill: str) -> None:
        owns_root = "architecture/02-domains/99-test-group/{submodule}/%s/" % skill
        for name, extra in (
            ("skill-contract.yml", {"cluster_id": "99-test-group", "owns": [owns_root]}),
            ("workspace-template.yml", {"cluster": "99-test-group", "owns_root": owns_root}),
        ):
            data = yaml.safe_load((leaf / name).read_text(encoding="utf-8"))
            data.update({"skill": skill, **extra})
            (leaf / name).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def test_a_new_valid_leaf_is_found_with_no_code_edit(self) -> None:
        template_leaf = next(leaf for leaf in _leaves() if "domains" in leaf.parts)
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / "plugin"
            shutil.copytree(ROOT / "contracts", plugin / "contracts")
            (plugin / "exported_skills").mkdir(parents=True)
            shutil.copytree(EXPORTED / "_shared", plugin / "exported_skills" / "_shared")
            for spine_rel in (
                "tasks/00-workspace-spine/workspace-bootstrap-manifest",
                "tasks/00-workspace-spine/viewpoint-correspondence-governance",
            ):
                shutil.copytree(EXPORTED / spine_rel, plugin / "exported_skills" / spine_rel)
            seed = plugin / "exported_skills" / "domains" / "99-test-group" / "zz-seed-architect"
            shutil.copytree(template_leaf, seed)
            self._rename(seed, "zz-seed-architect")
            before = {f["skill_id"] for f in FrameCatalog(plugin, plugin).load_domain_archetypes()["archetypes"]}
            leaf = plugin / "exported_skills" / "domains" / "99-test-group" / "zz-new-architect"
            shutil.copytree(template_leaf, leaf)
            self._rename(leaf, "zz-new-architect")
            after = {f["skill_id"] for f in FrameCatalog(plugin, plugin).load_domain_archetypes()["archetypes"]}
        self.assertEqual(before, {"zz-seed-architect"})
        self.assertEqual(after - before, {"zz-new-architect"})


if __name__ == "__main__":
    unittest.main()
