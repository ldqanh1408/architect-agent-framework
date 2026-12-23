"""P04-06: the run-time deriver (SPEC_10 S10.6, S10.7, S10.11)."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.skills import catalog_deriver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.infrastructure.skills.skill_roots import SkillRoot

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ROOT / "exported_skills"
USER_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"
DOMAIN = "domains/01-business/business-architect"
TASK = next(p for p in sorted((BUNDLED / "tasks").glob("*/*")) if p.is_dir()).relative_to(BUNDLED).as_posix()


def roots(*user: Path) -> list[SkillRoot]:
    return [SkillRoot(str(BUNDLED), "bundled", None), *[SkillRoot(str(p), "config", None) for p in user]]


def catalog_of(derived: dict) -> dict:
    return json.loads(derived["files"]["catalog.json"])


class BundledDerivationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.derived = catalog_deriver.derive(roots(), ROOT)

    def test_nine_real_domains_95_archetypes_and_249_tasks_no_phantom_frontend_cluster(self) -> None:
        catalog = catalog_of(self.derived)
        self.assertEqual(len(catalog["domains"]), 9)
        self.assertEqual(sum(len(g["leaves"]) for g in catalog["domains"]), 95)
        self.assertNotIn("01_frontend_architecture", [g["cluster_id"] for g in catalog["domains"]])
        self.assertEqual(sum(len(g["leaves"]) for g in catalog["task_families"]), 249)
        self.assertEqual([g["number"] for g in catalog["domains"]], sorted(g["number"] for g in catalog["domains"]))

    def test_same_inputs_twice_give_identical_bytes_and_digest(self) -> None:
        again = catalog_deriver.derive(roots(), ROOT)
        self.assertEqual(again["catalog_digest"], self.derived["catalog_digest"])
        self.assertEqual(again["files"], self.derived["files"])
        self.assertTrue(all(b.endswith(b"\n") and b"\r" not in b for b in self.derived["files"].values()))

    def test_cluster_facts_are_derived_from_the_folder_and_the_leaves(self) -> None:
        first = catalog_of(self.derived)["domains"][0]
        self.assertEqual((first["cluster_id"], first["title"]), ("01-business", "Business"))
        self.assertTrue(first["iso_aspects"])
        self.assertEqual({m["leaf"] for m in first["members"]}, {x["id"] for x in first["leaves"]})
        self.assertTrue(all(m["role"] for m in first["members"]))

    def test_eight_task_leaves_are_not_used_in_1_0_0(self) -> None:
        unused = [x["id"] for g in catalog_of(self.derived)["task_families"] for x in g["leaves"] if not x["used_in_1_0_0"]]
        self.assertEqual(unused, [])

    def test_universal_inputs_are_merged_into_every_leaf_and_the_tree_does_not_carry_them(self) -> None:
        inputs = json.loads(self.derived["files"]["inputs.json"])
        self.assertEqual(inputs["universal"], ["workspace", "output_root", "source_paths", "active_phase", "scope"])
        self.assertEqual(len(inputs["leaves"]), 344)
        self.assertTrue(all(v["inputs"][:5] == inputs["universal"] for v in inputs["leaves"].values()))
        self.assertNotIn("universal_inputs", json.loads(self.derived["files"]["skeleton.json"])["global"])

    def test_the_skeleton_has_global_slots_domain_slot_templates_and_task_pages(self) -> None:
        skeleton = json.loads(self.derived["files"]["skeleton.json"])
        slot_paths = [s["path"] for b in skeleton["global"]["bands"] for s in b["slots"]]
        self.assertIn("00-system-views/01-context/c1-system-context.md", slot_paths)
        self.assertEqual(len(skeleton["domains"]), 95)
        self.assertEqual(len(skeleton["tasks"]), 249)
        self.assertIn("evidence_vocabulary", skeleton)
        from architect_framework.application.evidence_vocabulary import EVIDENCE_KINDS

        vocabulary = skeleton["evidence_vocabulary"]
        references = set(vocabulary["tree"] + vocabulary["forms"] + vocabulary["skills"])
        self.assertEqual(vocabulary["unbacked_tokens"], sorted(references - EVIDENCE_KINDS))
        template = skeleton["domains"]["domain:01-business/business-architect"]
        self.assertIn("{submodule}", template["owns_root"])
        self.assertEqual(template["wave"], "w4")

    def test_the_manifest_lists_roots_leaves_and_no_rejection(self) -> None:
        manifest = json.loads(self.derived["files"]["manifest.json"])
        self.assertEqual(manifest["catalog_digest"], self.derived["catalog_digest"])
        self.assertEqual((len(manifest["leaves"]), manifest["rejected"]), (344, []))
        self.assertEqual(manifest["roots"][0]["priority"], 0)


class ChangeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_one_descriptor_byte_changed_gives_a_new_digest(self) -> None:
        user = self.tmp / "user"
        shutil.copytree(USER_MIN, user)
        before = catalog_deriver.derive(roots(user), ROOT)["catalog_digest"]
        path = user / "domains/11-game-architecture/game-architect/skill-contract.yml"
        path.write_text(path.read_text(encoding="utf-8").replace("role: ", "role: x ", 1), encoding="utf-8")
        self.assertNotEqual(before, catalog_deriver.derive(roots(user), ROOT)["catalog_digest"])

    def test_a_user_root_adds_a_domain_with_its_title_and_aspects_and_no_other_file(self) -> None:
        derived = catalog_deriver.derive(roots(USER_MIN), ROOT)
        catalog = catalog_of(derived)
        game = next(g for g in catalog["domains"] if g["cluster_id"] == "11-game-architecture")
        self.assertEqual(game["title"], "Game Architecture")
        self.assertTrue(game["iso_aspects"])
        self.assertEqual([m["leaf"] for m in game["members"]], ["game-architect"])
        self.assertEqual(catalog["domains"][-1]["cluster_id"], "11-game-architecture")
        manifest = json.loads(derived["files"]["manifest.json"])
        override = next(x for x in manifest["leaves"] if x["key"] == "domain:01-business/business-architect")
        self.assertEqual(override["origin_root"], str(USER_MIN))
        self.assertEqual(override["overridden_origin"], str(BUNDLED))

    def test_an_unknown_page_class_rejects_the_leaf_and_lists_it(self) -> None:
        user = self.tmp / "user"
        shutil.copytree(USER_MIN, user)
        path = user / "domains/11-game-architecture/game-architect/skill-contract.yml"
        text = path.read_text(encoding="utf-8")
        self.assertIn("page_class: repository_documentation", text)
        path.write_text(text.replace("page_class: repository_documentation", "page_class: not_a_class", 1), encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT)
        manifest = json.loads(derived["files"]["manifest.json"])
        self.assertEqual([r["code"] for r in manifest["rejected"]], ["ERR-FRAME-INVALID"])
        self.assertIn("not_a_class", manifest["rejected"][0]["reason"])
        self.assertNotIn("11-game-architecture", [g["cluster_id"] for g in catalog_of(derived)["domains"]])

    def test_rejection_from_discovery_carries_folder_name_as_skill_id(self) -> None:
        """AC1/AC4: Discovery rejection carries leaf folder name as skill_id, not contract value."""
        user = self.tmp / "user_discovery"
        shutil.copytree(USER_MIN, user)
        path = user / "domains/11-game-architecture/game-architect/skill-contract.yml"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("skill: game-architect", "skill: other-skill", 1), encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT)
        manifest = json.loads(derived["files"]["manifest.json"])
        self.assertEqual(len(manifest["rejected"]), 1)
        self.assertEqual(manifest["rejected"][0]["code"], "ERR-FRAME-INVALID")
        self.assertEqual(manifest["rejected"][0].get("skill_id"), "game-architect")

    def test_rejection_from_leaf_checks_carries_folder_name_as_skill_id(self) -> None:
        """AC4: Leaf check rejection carries leaf folder name as skill_id."""
        user = self.tmp / "user_leaf_checks"
        shutil.copytree(USER_MIN, user)
        path = user / "domains/11-game-architecture/game-architect/skill-contract.yml"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("page_class: repository_documentation", "page_class: not_a_class", 1), encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT)
        manifest = json.loads(derived["files"]["manifest.json"])
        self.assertEqual(len(manifest["rejected"]), 1)
        self.assertEqual(manifest["rejected"][0].get("skill_id"), "game-architect")

    def test_rejection_from_wave_conflicts_carries_folder_name_as_skill_id(self) -> None:
        """AC4: Wave conflicts rejection carries leaf folder name as skill_id."""
        import re

        user = self.tmp / "user_wave_conflicts"
        shutil.copytree(USER_MIN, user)
        pattern = re.compile(r"(?<![a-z0-9-])game-architect(?![a-z0-9-])")
        for leaf, wave in (("game-architect", "w2"), ("level-architect", "w3")):
            folder = user / "domains/11-game-architecture" / leaf
            if leaf != "game-architect":
                shutil.copytree(user / "domains/11-game-architecture/game-architect", folder)
                for name in ("skill-contract.yml", "workspace-template.yml"):
                    (folder / name).write_text(pattern.sub(leaf, (folder / name).read_text(encoding="utf-8")), encoding="utf-8")
            path = folder / "workspace-template.yml"
            text = path.read_text(encoding="utf-8")
            text = text.replace("\nwave: w2", f"\nwave: {wave}", 1) if "\nwave:" in text else text.replace("kind: domain", f"kind: domain\nwave: {wave}", 1)
            path.write_text(text, encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT)
        manifest = json.loads(derived["files"]["manifest.json"])
        self.assertEqual(len(manifest["rejected"]), 2)
        rejected_skills = sorted(r.get("skill_id") for r in manifest["rejected"])
        self.assertEqual(rejected_skills, ["game-architect", "level-architect"])

    def test_a_conflicting_domain_wave_rejects_the_whole_domain(self) -> None:
        import re

        user = self.tmp / "user"
        shutil.copytree(USER_MIN, user)
        pattern = re.compile(r"(?<![a-z0-9-])game-architect(?![a-z0-9-])")
        for leaf, wave in (("game-architect", "w2"), ("level-architect", "w3")):
            folder = user / "domains/11-game-architecture" / leaf
            if leaf != "game-architect":
                shutil.copytree(user / "domains/11-game-architecture/game-architect", folder)
                for name in ("skill-contract.yml", "workspace-template.yml"):
                    (folder / name).write_text(pattern.sub(leaf, (folder / name).read_text(encoding="utf-8")), encoding="utf-8")
            path = folder / "workspace-template.yml"
            text = path.read_text(encoding="utf-8")
            text = text.replace("\nwave: w2", f"\nwave: {wave}", 1) if "\nwave:" in text else text.replace("kind: domain", f"kind: domain\nwave: {wave}", 1)
            path.write_text(text, encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT)
        manifest = json.loads(derived["files"]["manifest.json"])
        reasons = [r["reason"] for r in manifest["rejected"]]
        self.assertTrue(any("domain wave conflict" in r for r in reasons), manifest["rejected"])
        self.assertNotIn("11-game-architecture", [g["cluster_id"] for g in catalog_of(derived)["domains"]])

    def test_a_tree_with_a_bad_when_fails_closed_and_writes_nothing(self) -> None:
        import yaml

        base = catalog_deriver.assemble_document_tree_from_root(BUNDLED, ROOT / "contracts" / "schemas" / "document-tree.schema.json")
        base["bands"][0]["slots"][0]["when"] = "whenever you like"
        tree = self.tmp / "document-tree.yml"
        tree.write_text(yaml.safe_dump(base, sort_keys=False), encoding="utf-8")
        shutil.copytree(ROOT / "contracts" / "schemas", self.tmp / "schemas")
        out = self.tmp / "derived"
        with self.assertRaises(SchemaError) as ctx:
            catalog_deriver.derive_and_write(out, roots(), ROOT, tree_path=tree)
        self.assertEqual(ctx.exception.code, "ERR-CATALOG-DERIVATION-FAILED")
        self.assertFalse(out.exists())

    def test_a_missing_bundled_root_fails_closed(self) -> None:
        with self.assertRaises(SchemaError) as ctx:
            catalog_deriver.derive([SkillRoot(str(USER_MIN), "config", None)], ROOT)
        self.assertEqual(ctx.exception.code, "ERR-CATALOG-DERIVATION-FAILED")

    def test_leaf_with_declared_page_class_without_template_is_accepted(self) -> None:
        user = self.tmp / "user_declared"
        shutil.copytree(USER_MIN, user)
        path = user / "domains/11-game-architecture/game-architect/skill-contract.yml"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("page_class: repository_documentation", "page_class: fixture_custom_class", 1), encoding="utf-8")
        import yaml

        base_pc = catalog_deriver.assemble_page_classes_from_root(
            BUNDLED, ROOT / "contracts" / "schemas" / "page-classes.schema.json"
        )
        base_pc["page_classes"]["fixture_custom_class"] = {"template": "output-template-overview.md", "base_class": "overview"}
        fixture_classes = self.tmp / "declared_page_classes.yml"
        fixture_classes.write_text(yaml.safe_dump(base_pc, sort_keys=False), encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT, page_classes_path=fixture_classes)
        manifest = json.loads(derived["files"]["manifest.json"])
        rejections = [r for r in manifest["rejected"] if r.get("skill_id") == "game-architect"]
        self.assertEqual(rejections, [])
        leaf_keys = [leaf["key"] for leaf in manifest["leaves"]]
        self.assertIn("domain:11-game-architecture/game-architect", leaf_keys)

    def test_leaf_with_page_class_removed_from_page_classes_is_rejected(self) -> None:
        user = self.tmp / "user_removed"
        shutil.copytree(USER_MIN, user)
        path = user / "domains/11-game-architecture/game-architect/skill-contract.yml"
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("page_class: repository_documentation", "page_class: fixture_custom_class", 1), encoding="utf-8")
        derived = catalog_deriver.derive(roots(user), ROOT)
        manifest = json.loads(derived["files"]["manifest.json"])
        rejections = [r for r in manifest["rejected"] if r.get("skill_id") == "game-architect"]
        self.assertEqual(len(rejections), 1)
        self.assertEqual(rejections[0]["code"], "ERR-FRAME-INVALID")
        self.assertIn("unknown page_class 'fixture_custom_class'", rejections[0]["reason"])

    def test_fixture_page_classes_without_page_classes_mapping_raises_derivation_failed(self) -> None:
        bad_classes = self.tmp / "empty_page_classes.yml"
        bad_classes.write_text("schema_version: aaf-page-classes/v1.0\ndescription: missing page_classes\n", encoding="utf-8")
        with self.assertRaises(SchemaError) as ctx:
            catalog_deriver.derive(roots(), ROOT, page_classes_path=bad_classes)
        self.assertEqual(ctx.exception.code, "ERR-CATALOG-DERIVATION-FAILED")
        self.assertIn("empty_page_classes.yml", str(ctx.exception.message))

    def test_policy_schema_has_no_page_classes_def(self) -> None:
        policy_schema = json.loads((ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("page-classes", policy_schema.get("$defs", {}))


class WriteTests(unittest.TestCase):
    def test_written_once_per_digest_and_never_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first, derived = catalog_deriver.derive_and_write(Path(tmp) / "derived", roots(USER_MIN), ROOT)
            self.assertEqual(first.name, derived["catalog_digest"])
            self.assertEqual(sorted(p.name for p in first.iterdir()), sorted(catalog_deriver.FILES))
            marker = first / "marker.txt"
            marker.write_text("kept", encoding="utf-8")
            second, _ = catalog_deriver.derive_and_write(Path(tmp) / "derived", roots(USER_MIN), ROOT)
            self.assertEqual(second, first)
            self.assertTrue(marker.exists())
            self.assertEqual([p.name for p in first.parent.iterdir()], [first.name])

    def test_the_port_derives_and_a_pinned_digest_is_read_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog = FrameCatalog(tmp, ROOT)
            first = catalog.derived(None, derived_root=Path(tmp) / "d", environ={"AAF_SKILL_ROOTS": ""}, home=Path(tmp))
            self.assertEqual(len(first["catalog"]["domains"]), 9)
            again = catalog.derived({"catalog_digest": first["catalog_digest"]}, derived_root=Path(tmp) / "d")
            self.assertEqual(again["catalog_digest"], first["catalog_digest"])


if __name__ == "__main__":
    unittest.main()
