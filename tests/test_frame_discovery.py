"""P04-03: frame discovery by kind with the minimum files (SPEC_10 S10.1-S10.3, S10.11)."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from architect_framework.infrastructure.skills.root_discovery import discover

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ROOT / "exported_skills"
OWNER_REPO = Path(os.environ.get("AAF_OWNER_SKILLS_REPO") or (ROOT / "__aaf_external_owner_skills_unset__"))
DOMAIN = "domains/01-business/business-architect"
TASK = next(p for p in sorted((BUNDLED / "tasks").glob("*/*")) if p.is_dir()).relative_to(BUNDLED).as_posix()


class BundledRootTests(unittest.TestCase):
    def test_the_bundled_root_gives_95_domain_and_249_task_leaves_and_no_task_template(self) -> None:
        found = discover(BUNDLED, ROOT)
        self.assertEqual(found["counts"], {"domain": 95, "task": 249, "rejected": 0})
        self.assertEqual(found["skipped"], [])
        self.assertEqual(list((BUNDLED / "tasks").glob("*/*/workspace-template.yml")), [], "task leaves have no workspace-template")

    @unittest.skipUnless(OWNER_REPO.is_dir(), "the owner's authoring repository is not on this machine")
    def test_a_full_package_root_is_discovered_with_no_rejection_and_orchestration_is_named(self) -> None:
        found = discover(OWNER_REPO, ROOT)
        self.assertEqual(found["counts"], {"domain": 95, "task": 249, "rejected": 0}, found["rejected"][:2])
        self.assertEqual([s["folder"] for s in found["skipped"]], ["orchestration"])


class MutationTests(unittest.TestCase):
    """Each mutation is made on a copy of one bundled leaf and is rejected with ERR-FRAME-INVALID naming the file."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "root"
        for rel in (DOMAIN, TASK):
            shutil.copytree(BUNDLED / rel, self.root / rel)

    def only_rejection(self, rel: str) -> dict[str, str]:
        found = discover(self.root, ROOT)
        bad = [r for r in found["rejected"] if r["rel_path"] == rel]
        self.assertEqual(len(bad), 1, found)
        self.assertEqual(bad[0]["code"], "ERR-FRAME-INVALID", bad[0])
        return bad[0]

    def edit(self, rel: str, name: str, old: str, new: str) -> Path:
        path = self.root / rel / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")
        return path

    def test_the_untouched_copies_are_accepted(self) -> None:
        found = discover(self.root, ROOT)
        self.assertEqual((found["counts"]["domain"], found["counts"]["task"], found["rejected"]), (1, 1, []))

    def test_a_domain_leaf_without_a_workspace_template(self) -> None:
        (self.root / DOMAIN / "workspace-template.yml").unlink()
        self.assertIn("workspace-template.yml", self.only_rejection(DOMAIN)["message"])

    def test_a_task_leaf_with_a_workspace_template(self) -> None:
        shutil.copy(BUNDLED / DOMAIN / "workspace-template.yml", self.root / TASK / "workspace-template.yml")
        self.assertIn("workspace-template.yml", self.only_rejection(TASK)["message"])

    def test_a_wrong_cluster_id(self) -> None:
        contract = (self.root / DOMAIN / "skill-contract.yml").read_text(encoding="utf-8")
        self.assertIn("cluster_id:", contract)
        text = contract.replace('cluster_id: "01-business"', 'cluster_id: "02-domain"', 1)
        self.assertNotEqual(text, contract)
        (self.root / DOMAIN / "skill-contract.yml").write_text(text, encoding="utf-8")
        found = self.only_rejection(DOMAIN)
        self.assertIn("skill-contract.yml", found["message"])
        self.assertIn("cluster_id", found["message"])

    def test_a_skill_that_does_not_match_its_folder(self) -> None:
        self.edit(DOMAIN, "skill-contract.yml", 'skill: "business-architect"', 'skill: "someone-else"')
        self.assertIn("skill", self.only_rejection(DOMAIN)["message"])

    def test_an_owns_root_that_does_not_match_the_path(self) -> None:
        template = (self.root / DOMAIN / "workspace-template.yml").read_text(encoding="utf-8")
        line = next(l for l in template.splitlines() if l.startswith("owns_root:"))
        (self.root / DOMAIN / "workspace-template.yml").write_text(template.replace(line, 'owns_root: "architecture/02-domains/elsewhere/{submodule}/{module}/"', 1), encoding="utf-8")
        self.assertIn("owns_root", self.only_rejection(DOMAIN)["message"])

    def test_a_duplicate_yaml_key(self) -> None:
        path = self.root / DOMAIN / "skill-contract.yml"
        path.write_text(path.read_text(encoding="utf-8") + "\nrole: a second role\nrole: and a third\n", encoding="utf-8")
        found = self.only_rejection(DOMAIN)
        self.assertIn("duplicate key", found["message"])

    def test_a_when_the_runtime_cannot_parse(self) -> None:
        template = (self.root / DOMAIN / "workspace-template.yml").read_text(encoding="utf-8")
        marker = next(l for l in template.splitlines() if l.strip().startswith("when:"))
        (self.root / DOMAIN / "workspace-template.yml").write_text(template.replace(marker, marker.split("when:")[0] + "when: this is not a condition", 1), encoding="utf-8")
        found = self.only_rejection(DOMAIN)
        self.assertIn("when", found["message"])

    def test_package_files_and_root_level_files_are_ignored_never_rejected(self) -> None:
        (self.root / DOMAIN / "SKILL.md").write_text("# a package file\n", encoding="utf-8")
        (self.root / DOMAIN / "references").mkdir()
        (self.root / DOMAIN / "references" / "notes.md").write_text("notes\n", encoding="utf-8")
        (self.root / DOMAIN / "package.yml").write_text(": : not yaml at all\n", encoding="utf-8")
        for name in ("agent.md", "release-manifest.yml", "sbom.cdx.json", "provenance.intoto.jsonl", "README.md"):
            (self.root / name).write_text("x\n", encoding="utf-8")
        (self.root / "orchestration" / "router").mkdir(parents=True)
        found = discover(self.root, ROOT)
        self.assertEqual((found["counts"]["domain"], found["counts"]["rejected"]), (1, 0))
        self.assertEqual([s["folder"] for s in found["skipped"]], ["orchestration"])


if __name__ == "__main__":
    unittest.main()
