"""Cross-contract vocabulary & SSOT drift sweep (Phase 4: zero tolerance).

Enforces zero drift across:
1. Stage 1 emitted/derived evidence tokens vs `document-tree.yml`, `page-classes.yml` forms, and SkillRoots `when:` clauses.
2. Derived skeleton bands & `allowed_paths` vs bundled task `required_outputs`, plus role-token owners.
3. `base-skill-contract.yml` `page_class_enum` vs `catalog_deriver` & `stage3_blueprint`, `document-tree.yml`, and `CATEGORY_PAGE_CLASSES`.
4. `DP-*.yml` / `harnesses/*.yml` / `tasks/*/task.yml` vs Python option tuples, labels, and task maps.
5. `DP-01.yml` `fact_vocabulary.suffixes` vs `stage1_parsers._SYNTAX_BY_SUFFIX` vs `onboard_check.KINDS`.
6. Zero hardcoded `"architecture"` path literals in `architect_framework/`.
"""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

import yaml

from architect_framework.application import ports as app_ports
from architect_framework.application.change.dp_impact import IMPACT_OPTIONS
from architect_framework.application.dp_registry import V1_DECISION_POINTS, dp_option_keys
from architect_framework.application.evidence_vocabulary import DERIVED_EVIDENCE_KINDS, EMITTED_EVIDENCE_KINDS, EVIDENCE_KINDS
from architect_framework.application.job_check_runners import _TASK_DIR_BY_KIND
from architect_framework.application.read_models.run_report_records import DP_PLAIN_LABELS, _HARNESS_NAMES
from architect_framework.application.stages import stage1_parsers, stage1_parsers_base
from architect_framework.application.stages.stage1_dp_clause import CLAUSE_CATEGORIES
from architect_framework.application.stages.stage2_clause_alloc import CATEGORY_PAGE_CLASSES
from architect_framework.application.stages.stage2_preview_summary import _DP_LABELS
from architect_framework.application.stages.stage4_cohere import COHERE_OPTIONS
from architect_framework.application.stages.stage4_dp07_client import DP07_OPTIONS
from architect_framework.domain.conditions import condition_evidence_kinds
from architect_framework.infrastructure.skills.catalog_deriver import _base_skill_contract_page_classes, derive
from architect_framework.infrastructure.skills.skill_roots import SkillRoot
from architect_framework.interfaces.cli import onboard_check

REPO_ROOT = Path(__file__).resolve().parents[1]
_BUNDLED = REPO_ROOT / "exported_skills"
SKILL_ROOT = _BUNDLED if _BUNDLED.is_dir() else REPO_ROOT / "tests/fixtures/skill-roots/full_package_min"


def collect_stage1_emitted_tokens() -> set[str]:
    """Collect every evidence token emitted by Stage 1 parsers, models, anchors, and code index."""
    emitted: set[str] = set()
    emitted.update(value for name, value in vars(stage1_parsers_base).items() if name.isupper() and isinstance(value, str))

    stage1_dir = REPO_ROOT / "architect_framework" / "application" / "stages"
    skip = {"stage1_units.py", "stage1_coverage.py", "stage1_demand_policy.py", "stage1_dp_clause.py"}
    for path in sorted(stage1_dir.glob("stage1_*.py")):
        if path.name in skip:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        constants = {
            target.id: node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            for target in node.targets if isinstance(target, ast.Name)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in EVIDENCE_KINDS:
                emitted.add(node.value)
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg in ("tokens", "absolute_tokens", "relative_tokens", "augment", "augment_remove"):
                        if isinstance(kw.value, (ast.Tuple, ast.List)):
                            for elt in kw.value.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    emitted.add(elt.value)
                                elif isinstance(elt, ast.Name) and elt.id in constants:
                                    emitted.add(constants[elt.id])
    return emitted


def _load_yaml(rel: str) -> dict:
    return yaml.safe_load((REPO_ROOT / rel).read_text(encoding="utf-8")) or {}


def _skill_when_tokens(root: Path) -> set[str]:
    tokens: set[str] = set()
    for yml in sorted(root.rglob("workspace-template.yml")):
        if "_compiled" in yml.parts:
            continue
        doc = yaml.safe_load(yml.read_text(encoding="utf-8")) or {}
        for section in ("slots", "output_modules"):
            for item in doc.get(section) or []:
                if isinstance(item, dict) and item.get("when") is not None:
                    tokens.update(condition_evidence_kinds(str(item["when"])))
    for yml in sorted(root.rglob("skill-contract.yml")):
        if "_compiled" in yml.parts:
            continue
        doc = yaml.safe_load(yml.read_text(encoding="utf-8")) or {}
        for item in doc.get("interactions") or []:
            if isinstance(item, dict) and item.get("when") is not None:
                tokens.update(condition_evidence_kinds(str(item["when"])))
    return tokens


def _count_arch_literals() -> int:
    total = 0
    for path in sorted((REPO_ROOT / "architect_framework").rglob("*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel.startswith("architect_framework/console/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value
                if val == "architecture" or val == "architecture/" or val.startswith("architecture/"):
                    total += 1
    return total


class TestCrossContractVocabularySweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.derived = derive(
            [SkillRoot(path=str(SKILL_ROOT), origin="bundled", reason=None)],
            REPO_ROOT,
        )
        cls.skeleton = json.loads(cls.derived["files"]["skeleton.json"])

    def test_emitted_vs_tree_forms_and_skills(self) -> None:
        emitted = collect_stage1_emitted_tokens()
        self.assertEqual(emitted, set(EMITTED_EVIDENCE_KINDS))
        self.assertEqual(EVIDENCE_KINDS, EMITTED_EVIDENCE_KINDS | DERIVED_EVIDENCE_KINDS)
        vocabulary = self.skeleton["evidence_vocabulary"]

        tree = app_ports.get_contract_repo().load("document-tree")
        tree_tokens: set[str] = set()
        for band in tree.get("bands") or []:
            for slot in band.get("slots") or []:
                tree_tokens.update(condition_evidence_kinds(str(slot["when"])))
        for slot in tree.get("module_slots") or []:
            tree_tokens.update(condition_evidence_kinds(str(slot["when"])))
        self.assertEqual(vocabulary["tree"], sorted(tree_tokens))
        self.assertEqual(sorted(tree_tokens - EVIDENCE_KINDS), [])

        pc = app_ports.get_contract_repo().load("page-classes")["page_classes"]
        form_tokens: set[str] = set()
        for cdata in pc.values():
            for fdata in (cdata.get("forms") or {}).values():
                if fdata.get("when"):
                    form_tokens.update(condition_evidence_kinds(str(fdata["when"])))
        self.assertEqual(vocabulary["forms"], sorted(form_tokens))
        self.assertEqual(sorted(form_tokens - EMITTED_EVIDENCE_KINDS), [])

        skill_tokens = _skill_when_tokens(SKILL_ROOT)
        self.assertTrue(skill_tokens)
        self.assertEqual(vocabulary["skills"], sorted(skill_tokens))
        referenced = tree_tokens | form_tokens | skill_tokens
        self.assertEqual(vocabulary["unbacked_tokens"], sorted(referenced - EVIDENCE_KINDS))

    def test_document_tree_bands_vs_task_outputs_and_owners(self) -> None:
        tree = app_ports.get_contract_repo().load("document-tree")
        sk_bands = (self.skeleton.get("global") or {}).get("bands") or []
        band_prefixes = tuple(str(b["path"]) for b in sk_bands if b.get("path"))
        allowed_paths = {
            str(ap).removeprefix("<output_root>/").lstrip("/")
            for b in sk_bands
            for ap in (b.get("allowed_paths") or ())
        }
        unmapped: list[str] = []
        for path in sorted((SKILL_ROOT / "tasks").rglob("skill-contract.yml")):
            doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for item in doc.get("required_outputs") or []:
                pv = item.get("path", "") if isinstance(item, dict) else str(item)
                rel = pv.removeprefix("architecture/")
                if not any(rel.startswith(prefix) for prefix in band_prefixes) and rel not in allowed_paths and pv not in allowed_paths:
                    unmapped.append(pv)
        self.assertEqual(unmapped, [])

        owners = {
            str(slot.get("owner") or "")
            for band in tree.get("bands") or []
            for slot in band.get("slots") or []
        } | {str(slot.get("owner") or "") for slot in tree.get("module_slots") or []}
        self.assertEqual(sorted(o for o in owners if o.endswith("-agent")), [])

    def test_page_classes_vs_base_skill_contract_and_categories(self) -> None:
        pc = set(app_ports.get_contract_repo().load("page-classes")["page_classes"].keys())
        shared = SKILL_ROOT / "_shared"
        bsc = yaml.safe_load((shared / "contracts/base-skill-contract.yml").read_text(encoding="utf-8"))
        bsc_enum = set(bsc.get("output_contract_standard", {}).get("page_class_enum") or [])
        self.assertEqual(bsc_enum, _base_skill_contract_page_classes([shared]))

        stage3_src = (REPO_ROOT / "architect_framework" / "application" / "stages" / "stage3_blueprint.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("base-skill-contract.yml", stage3_src)
        self.assertIn("page_class_enum", stage3_src)

        tree = app_ports.get_contract_repo().load("document-tree")
        tree_pcs = {
            str(slot["page_class"])
            for band in tree.get("bands") or []
            for slot in band.get("slots") or []
            if slot.get("page_class")
        } | {str(slot["page_class"]) for slot in tree.get("module_slots") or [] if slot.get("page_class")}
        self.assertEqual(sorted(tree_pcs - pc), [])

        cat_pcs = {c for pcs in CATEGORY_PAGE_CLASSES.values() for c in pcs}
        self.assertEqual(sorted(pc - cat_pcs), [])

    def test_dp_harness_and_task_registries_derived_from_contracts(self) -> None:
        repo = app_ports.get_contract_repo()
        self.assertEqual(CLAUSE_CATEGORIES, tuple(dp_option_keys(repo, "DP-CLAUSE", include_abstain=False)))
        self.assertEqual(IMPACT_OPTIONS, tuple(dp_option_keys(repo, "DP-IMPACT", include_abstain=True)))
        self.assertEqual(COHERE_OPTIONS, tuple(dp_option_keys(repo, "DP-COHERE", include_abstain=True)))
        self.assertEqual(DP07_OPTIONS, tuple(dp_option_keys(repo, "DP-07", include_abstain=True)))
        self.assertEqual(set(V1_DECISION_POINTS) - set(DP_PLAIN_LABELS.keys()), set())
        self.assertEqual(set(V1_DECISION_POINTS) - set(_DP_LABELS.keys()), set())

        harness_ids = {p.stem for p in (REPO_ROOT / "contracts" / "harnesses").glob("*.yml")}
        self.assertEqual(harness_ids - set(_HARNESS_NAMES.keys()), set())

        task_kinds = {
            str((yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("task_kind") or p.parent.name)
            for p in (REPO_ROOT / "contracts" / "tasks").glob("*/task.yml")
        }
        self.assertEqual(task_kinds - set(_TASK_DIR_BY_KIND.keys()), set())

    def test_dp01_suffixes_vs_parsers_and_onboard_check(self) -> None:
        dp01_suffixes = set(_load_yaml("contracts/dp/DP-01.yml")["fact_vocabulary"]["suffixes"].keys())
        parser_suffixes = set(stage1_parsers._SYNTAX_BY_SUFFIX.keys())
        onboard_suffixes = set().union(*onboard_check.KINDS.values())

        self.assertEqual(sorted(parser_suffixes - dp01_suffixes), [])
        self.assertEqual(sorted(onboard_suffixes - dp01_suffixes), [])
        self.assertEqual(sorted(dp01_suffixes - onboard_suffixes), [])

    def test_hardcoded_architecture_path_literals(self) -> None:
        self.assertEqual(_count_arch_literals(), 0)


if __name__ == "__main__":
    unittest.main()
