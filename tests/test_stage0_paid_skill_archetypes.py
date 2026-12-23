"""Focused tests for Stage 0 domain-frame classification (migration STAGE0-PAID-DOMAIN-ARCHETYPES).

Every test builds its own plugin root in a temp directory (policy, schemas and
shared frames copied from the repository; domain leaves created per test), so
the result does not depend on which domain frames the checkout happens to hold.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests/fixtures/skill-roots"
TEMPLATE_LEAF = FIXTURES / "user_root_min" / "domains" / "01-business" / "business-architect"


def _write_yaml(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def add_domain_leaf(
    plugin_root: Path, skill: str, triggers: list[str], role: str, selection: dict | None = None
) -> Path:
    """Create one valid domain leaf by cloning a real descriptor pair and changing its identity."""
    leaf = plugin_root / "exported_skills" / "domains" / "99-test-group" / skill
    shutil.copytree(TEMPLATE_LEAF, leaf)
    contract = yaml.safe_load((leaf / "skill-contract.yml").read_text(encoding="utf-8"))
    template = yaml.safe_load((leaf / "workspace-template.yml").read_text(encoding="utf-8"))
    contract.update(
        {
            "skill": skill,
            "role": role,
            "triggers": triggers,
            "negative_triggers": ["out of scope"],
            "cluster_id": "99-test-group",
            "ssot_authority": {"canonical_topics": [f"{skill}-seams"], "delta_only_topics": []},
            "owns": [f"architecture/02-domains/99-test-group/{{submodule}}/{skill}/"],
        }
    )
    if selection:
        contract["selection"] = selection
    template.update({"skill": skill, "cluster": "99-test-group", "owns_root": f"architecture/02-domains/99-test-group/{{submodule}}/{skill}/"})
    _write_yaml(leaf / "skill-contract.yml", contract)
    _write_yaml(leaf / "workspace-template.yml", template)
    return leaf


def make_plugin_root(tmp: Path) -> Path:
    shutil.copytree(REPO_ROOT / "contracts", tmp / "contracts")
    (tmp / "exported_skills").mkdir()
    shutil.copytree(FIXTURES / "full_package_min" / "_shared", tmp / "exported_skills" / "_shared")
    for spine_rel in (
        "tasks/00-workspace-spine/workspace-bootstrap-manifest",
        "tasks/00-workspace-spine/viewpoint-correspondence-governance",
    ):
        shutil.copytree(REPO_ROOT / "exported_skills" / spine_rel, tmp / "exported_skills" / spine_rel)
    return tmp


class TestStage0PaidSkillArchetypes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.plugin = make_plugin_root(Path(self._tmp.name) / "plugin")
        self.workspace = Path(self._tmp.name) / "workspace"
        self.workspace.mkdir()
        self.repo = ContractRepository(REPO_ROOT)

    def _catalog(self) -> FrameCatalog:
        return FrameCatalog(self.workspace, self.plugin)

    def _probe(self, gateway: UnifiedJevGateway | None = None) -> Stage0ProbeService:
        return Stage0ProbeService(
            self.workspace,
            contracts_repo=self.repo,
            jev_gateway=gateway or UnifiedJevGateway(),
            frame_catalog=self._catalog(),
        )

    def _two_leaves(self) -> None:
        add_domain_leaf(
            self.plugin, "alpha-ledger-architect", ["alpha ledger reconciliation", "alpha batch posting"], "Alpha role"
        )
        add_domain_leaf(
            self.plugin, "beta-ledger-architect", ["beta ledger settlement", "beta batch netting"], "Beta role"
        )

    def test_catalog_discovers_a_new_valid_domain_package_without_code_changes(self) -> None:
        add_domain_leaf(self.plugin, "alpha-ledger-architect", ["alpha ledger reconciliation"], "Alpha role")
        before = self._catalog().load_domain_archetypes()
        add_domain_leaf(self.plugin, "beta-ledger-architect", ["beta ledger settlement"], "Beta role")
        after = self._catalog().load_domain_archetypes()
        self.assertEqual(before["count"] + 1, after["count"])
        discovered = {
            leaf["skill_id"] for leaf in self._catalog().enumerate_leaf_frames() if leaf.get("kind") == "domain"
        }
        self.assertEqual({a["skill_id"] for a in after["archetypes"]}, discovered)
        self.assertNotEqual(before["sha256"], after["sha256"])

    # M2-02 (Q-13): a skill is selected from structure its own frame declares, not from phrases in prose. The
    # assertion is the same (a unique matching package is selected and verified), the evidence is now two kinds of
    # fact; the old prose-only case is kept below and must now abstain.
    def test_unique_observed_skill_metadata_selects_the_matching_package(self) -> None:
        self._two_leaves()
        selection = {
            "conditions": [
                {"id": "dep", "kind": "dependency", "any_of": ["ledger-core"]},
                {"id": "component", "kind": "directory", "any_of": ["ledgerlib"]},
            ]
        }
        add_domain_leaf(self.plugin, "gamma-ledger-architect", ["gamma ledger"], "Gamma role", selection)
        (self.workspace / "requirements.txt").write_text("ledger-core==1.0\n", encoding="utf-8")
        (self.workspace / "ledgerlib").mkdir()
        (self.workspace / "ledgerlib" / "post.py").write_text("def post(): pass\n", encoding="utf-8")
        passport = self._probe().execute_probe(goal="document the ledger")["passport"]
        self.assertEqual(passport["decision"]["choice"], "pass")
        self.assertTrue(passport["decision"]["verified"])
        self.assertEqual(passport["primary"], "gamma-ledger-architect")

    def test_prose_that_repeats_a_trigger_does_not_select_a_skill(self) -> None:
        self._two_leaves()
        (self.workspace / "notes.md").write_text(
            "We need alpha ledger reconciliation and alpha batch posting.", encoding="utf-8"
        )
        passport = self._probe().execute_probe(goal="document alpha ledger reconciliation")["passport"]
        self.assertEqual((passport["decision"]["choice"], passport["primary"]), ("abstain", None))

    def test_invalid_discovered_domain_package_blocks_catalogue_instead_of_being_skipped(self) -> None:
        add_domain_leaf(self.plugin, "alpha-ledger-architect", ["alpha ledger reconciliation"], "Alpha role")
        broken = add_domain_leaf(self.plugin, "broken-architect", ["broken thing"], "Broken role")
        (broken / "workspace-template.yml").write_text(
            "skill: broken-architect\n: : not valid yaml [", encoding="utf-8"
        )
        catalog = self._catalog()
        archetypes = catalog.load_domain_archetypes()
        self.assertNotIn("broken-architect", {a["skill_id"] for a in archetypes["archetypes"]})
        manifest = catalog.derived()["manifest"]
        self.assertTrue(any(r.get("skill_id") == "broken-architect" for r in manifest.get("rejected", [])))

    def test_no_evidence_abstains_instead_of_using_a_backend_default(self) -> None:
        self._two_leaves()
        (self.workspace / "readme.md").write_text("Nothing relevant here.", encoding="utf-8")
        result = self._probe().execute_probe(goal="")
        passport = result["passport"]
        self.assertIsNone(passport["primary"])
        self.assertEqual(passport["decision"]["choice"], "abstain")
        self.assertFalse(passport["decision"]["verified"])
        self.assertTrue(result["needs_clarification"])

    def test_empty_source_scan_does_not_claim_contexts_or_socratic_pass(self) -> None:
        self._two_leaves()
        result = self._probe().execute_probe(goal="")
        self.assertEqual(result["candidate_bounded_contexts"], [])
        self.assertEqual(result["ambiguity_report"]["status"], "NOT_EVALUATED_RULES_UNCONFIGURED")
        self.assertEqual(result["ambiguity_report"]["questions"], [])

    def test_tampered_jev_subject_cannot_pass_the_deterministic_gate(self) -> None:
        self._two_leaves()
        (self.workspace / "notes.md").write_text("alpha ledger reconciliation alpha batch posting", encoding="utf-8")

        class TamperingGateway(UnifiedJevGateway):
            def evaluate_decision(self, dp_id, subject, deterministic_check=None, **kwargs):  # type: ignore[no-untyped-def]
                forged = dict(subject)
                forged["archetype"] = "beta-ledger-architect"
                return super().evaluate_decision(dp_id, forged, deterministic_check, **kwargs)

        passport = self._probe(TamperingGateway()).execute_probe(
            goal="alpha ledger reconciliation alpha batch posting"
        )["passport"]
        self.assertIsNone(passport["primary"])
        self.assertNotEqual(passport["decision"]["choice"], "pass")
        self.assertFalse(passport["decision"]["verified"])

    def test_classification_source_text_is_not_persisted(self) -> None:
        self._two_leaves()
        sentinel = "unique-sentinel-sentence-for-persistence-check"
        (self.workspace / "notes.md").write_text(f"alpha ledger reconciliation {sentinel}", encoding="utf-8")
        self._probe().execute_probe(goal="alpha ledger reconciliation")
        for name in ("source-inventory.json", "source-snapshot.json", "project-passport.json"):
            text = (self.workspace / ".aaf" / name).read_text(encoding="utf-8")
            json.loads(text)
            self.assertNotIn(sentinel, text)


if __name__ == "__main__":
    unittest.main()
