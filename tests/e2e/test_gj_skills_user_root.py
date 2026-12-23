"""GJ-SKILLS-01: User root journey (SPEC_10 S10.4, S10.7, S10.10, S10.12, SPEC_11 S11.3, P04-16).

Verifies user root configuration, catalog derivation, domain/task candidate integration,
override precedence, interaction raising and person-provenance facts, receipt origins,
S10.12 descriptor coverage, byte-identical determinism, root removal, and mid-run drift.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.catalog_pin import (
    catalog_drift,
    leaf_origins,
    pin_catalog,
    pinned_catalog,
)
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.read_models.user_view import doctor_lines
from architect_framework.application.run_identity import new_run_id
from architect_framework.application.stages.stage0_decision import Stage0Decision
from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills import catalog_deriver, root_discovery, skill_roots
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

ROOT = Path(__file__).resolve().parents[2]
BUNDLED = ROOT / "exported_skills"
USER_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"


class TestGjSkillsUserRoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = ContractRepository(ROOT)
        cls.bundled_user_roots = skill_roots.resolve(BUNDLED, environ={"AAF_SKILL_ROOTS": str(USER_MIN)})
        cls.pre_derived = catalog_deriver.derive(cls.bundled_user_roots, ROOT)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-skills-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.project = self.tmp_dir / "project"
        self.project.mkdir(parents=True, exist_ok=True)
        self.user_root_copy = self.tmp_dir / "user_root_min"
        shutil.copytree(USER_MIN, self.user_root_copy)

        self._orig_env = os.environ.get("AAF_SKILL_ROOTS")
        os.environ["AAF_SKILL_ROOTS"] = str(self.user_root_copy)

        def restore_env() -> None:
            if self._orig_env is None:
                os.environ.pop("AAF_SKILL_ROOTS", None)
            else:
                os.environ["AAF_SKILL_ROOTS"] = self._orig_env

        self.addCleanup(restore_env)

    def test_ac1_green_in_fresh_processes(self) -> None:
        """AC1: User root journey runs green and integrates every S10.12 case."""
        catalog = FrameCatalog(self.project, ROOT)
        app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

        # 1. New domain appears in DP-01 candidates
        archetypes = catalog.load_domain_archetypes()
        arch_ids = [a["skill_id"] for a in archetypes["archetypes"]]
        self.assertIn("game-architect", arch_ids)
        self.assertIn("commercial-architect", arch_ids)
        self.assertIn("business-architect", arch_ids)

        decision_svc = Stage0Decision(
            self.project,
            self.project / ".aaf",
            contracts_repo=self.repo,
            frame_catalog=catalog,
            reviewer_rail=False,
        )
        cands = decision_svc.candidates({})
        cand_keys = [c["key"] for c in cands]
        self.assertIn("game-architect", cand_keys)
        self.assertIn("commercial-architect", cand_keys)

        # 2. Override wins and shows origin
        derived = catalog.derived()
        manifest = derived["manifest"]
        ba_leaf = next(l for l in manifest["leaves"] if l["key"] == "domain:01-business/business-architect")
        self.assertEqual(ba_leaf["origin_root"], str(self.user_root_copy))
        self.assertEqual(ba_leaf["overridden_origin"], str(BUNDLED))

        roots = skill_roots.resolve(BUNDLED, environ={"AAF_SKILL_ROOTS": str(self.user_root_copy)})
        leaf_rows = skill_roots.leaves(roots)
        ba_row = next(r for r in leaf_rows if r["id"] == "01-business/business-architect")
        self.assertEqual(ba_row["origin_root"], str(self.user_root_copy))
        self.assertEqual(ba_row["overridden"], [str(BUNDLED)])

        # 3. Task output page planned
        skeleton = derived["skeleton"]
        pci_task_key = "task:09-compliance/pci-scope-review"
        self.assertIn(pci_task_key, skeleton["tasks"])
        self.assertTrue(skeleton["tasks"][pci_task_key]["used_in_1_0_0"])

        # Plan with business-architect and pci-scope-review selected
        plan_inp = PlanInputs(
            frames=[
                {
                    "skill_id": "business-architect",
                    "kind": "domain",
                    "group_id": "01-business",
                    "role": "Business Architect",
                    "workspace": {"contribution": "defined"},
                    "availability": {"contract": "VALID"},
                    "compatible_task_families": ["09-compliance"],
                },
                {
                    "skill_id": "pci-scope-review",
                    "kind": "task",
                    "group_id": "09-compliance",
                    "family_id": "09-compliance",
                    "role": "PCI Scope Review",
                    "required_outputs": [
                        {
                            "path": "architecture/03-cross-cutting/05-compliance/pci-scope.md",
                            "page_class": "audit_report",
                            "obligation": "mandatory",
                        }
                    ],
                    "compatible_domain_clusters": ["01-business"],
                    "availability": {"contract": "VALID"},
                },
            ],
            skeleton=skeleton,
            role_tokens={},
            selected_skills=["business-architect", "pci-scope-review"],
            contexts=["core"],
            ledger_modules={},
            level="minimal",
            workspace_root=self.project,
        )
        solved = solve_plan(plan_inp)
        paths = [n["path"] for n in solved.nodes]
        self.assertIn("architecture/03-cross-cutting/05-compliance/pci-scope.md", paths)

        # 4. Worker job file points into the user leaf
        broker = SkillContextBroker()
        node = {
            "path": "architecture/03-cross-cutting/05-compliance/pci-scope.md",
            "owner_skill": "pci-scope-review",
            "kind": "task",
        }
        ctx = broker.resolve_leaf_context(node, self.project, frame_catalog=catalog, derived=derived)
        self.assertEqual(ctx["leaf_key"], pci_task_key)
        self.assertTrue(ctx["root"].replace("\\", "/").endswith("09-compliance/pci-scope-review"))

        # 5. Receipt records origins
        run_id = new_run_id()
        pin_catalog(self.project, run_id)
        origins = leaf_origins(self.project, run_id)
        self.assertIn("domain:01-business/business-architect", origins)
        self.assertEqual(origins["domain:01-business/business-architect"]["root"], str(self.user_root_copy))
        self.assertIn(pci_task_key, origins)
        self.assertEqual(origins[pci_task_key]["root"], str(self.user_root_copy))

        # 6. Interactions: raised only when selected, answer reaches facts as person provenance
        interaction_svc = InteractionService(self.project)
        leaves = [
            {
                "skill_id": "game-architect",
                "key": "domain:11-game-architecture/game-architect",
                "kind": "domain",
                "contract": {
                    "interactions": [
                        {
                            "id": "game-engine-clarification",
                            "type": "CLARIFICATION",
                            "when": "always",
                            "prompt_intent": "Which game engine is required?",
                        }
                    ]
                },
            }
        ]
        # Unselected -> raises nothing
        unselected_reqs = interaction_svc.raise_frame_interactions(
            leaves,
            selected_leaves=["business-architect"],
            run_id=run_id,
            workspace_id="ws-1",
            state_version=1,
        )
        self.assertEqual(len(unselected_reqs), 0)

        # Selected -> raises request
        selected_reqs = interaction_svc.raise_frame_interactions(
            leaves,
            selected_leaves=["game-architect"],
            run_id=run_id,
            workspace_id="ws-1",
            state_version=1,
        )
        self.assertEqual(len(selected_reqs), 1)
        req = selected_reqs[0]
        self.assertEqual(req["question_id"], "game-engine-clarification")

        # Answer reaches envelope as person-provenance fact
        interaction_svc.answer(
            req["request_id"],
            text="Unreal Engine 5",
            assurance="model_relayed",
            harness="dsh",
            state_version=1,
            current_subject_digest=req["subject_digest"],
        )
        facts = interaction_svc.answers_as_facts()
        self.assertTrue(len(facts) >= 1)
        game_fact = next(f for f in facts if f["question_id"] == "game-engine-clarification")
        self.assertEqual(game_fact["provenance"], "person")
        self.assertEqual(game_fact["value"], "Unreal Engine 5")

        leaf_facts = interaction_svc.facts_for_leaf("game-architect", derived["catalog"])
        self.assertTrue(len(leaf_facts) >= 1)
        self.assertEqual(leaf_facts[0]["value"], "Unreal Engine 5")

        # 7. S10.12 cases covered in fixture:
        discovered = root_discovery.discover(self.user_root_copy, ROOT)
        self.assertEqual(discovered["counts"]["rejected"], 0)
        self.assertEqual([s["folder"] for s in discovered["skipped"]], ["orchestration"])
        leaf_keys = [l["key"] for l in discovered["leaves"]]
        self.assertIn("domain:01-business/business-architect", leaf_keys)
        self.assertIn("domain:01-business/commercial-architect", leaf_keys)
        self.assertIn("domain:11-game-architecture/game-architect", leaf_keys)
        self.assertIn("task:09-compliance/pci-scope-review", leaf_keys)

        # One more leaf made with S10.12 minimal descriptors passes derivation unedited
        payments_dir = self.user_root_copy / "domains" / "12-payments" / "payments-core"
        payments_dir.mkdir(parents=True, exist_ok=True)
        (payments_dir / "skill-contract.yml").write_text(
            """schema_version: '2026.11'
contract_version: '2.2'
extends: _shared/contracts/base-skill-contract.yml
skill: payments-core
kind: domain
cluster_id: 12-payments
profile_pack: core
role: Payment flows, ledgers and settlement (fixture).
standards_refs: ['ISO/IEC/IEEE 42010:2022']
concerns: [Payments]
fast_exit_criteria: [settlement verified]
negative_triggers: [out of scope]
ssot_authority:
  canonical_topics: [payments-core-seams]
  delta_only_topics: []
owns: ["architecture/02-domains/12-payments/{submodule}/payments-core/"]
inputs:
- name: workspace
  type: md
  required: true
  source: workspace
required_outputs:
- path: 00-overview.md
  page_class: overview
  diataxis_quadrant: explanation
typed_handoffs:
  consumes: []
  produces: []
skill_blocking_conditions:
- code: MISSING-AUTHORITY
  when: Context missing
triggers: [payment, checkout, refund, settlement]
""",
            encoding="utf-8",
        )
        (payments_dir / "workspace-template.yml").write_text(
            """schema_version: '2026.11'
skill: payments-core
kind: domain
cluster: 12-payments
profile_pack: core
domain_role: specialist
owns_root: architecture/02-domains/12-payments/{submodule}/payments-core/
slots:
  - slot_id: overview
    path: 00-overview.md
    page_class: overview
    diataxis_quadrant: explanation
    template: _shared/assets/output-template-overview.md
    id_prefix: PAY
    obligation: required
    when: always
output_module_resolution:
  archetype: payments-core
  basis: named-archetype
  basis_note: Test fixture
output_modules:
  - module_id: overview
    path: 00-overview.md
    page_class: overview
    diataxis_quadrant: explanation
    template: _shared/assets/output-template-overview.md
    id_prefix: PAY
    obligation: required
    when: always
  - module_id: detail
    path: 01-detail.md
    page_class: component_specification
    diataxis_quadrant: reference
    template: _shared/assets/output-template-overview.md
    id_prefix: DETAIL
    obligation: conditional
    when: always
forbidden_slots: []
checklist_gates:
  - gate: structure
    check: Required overview present
""",
            encoding="utf-8",
        )
        new_roots = skill_roots.resolve(BUNDLED, environ={"AAF_SKILL_ROOTS": str(self.user_root_copy)})
        new_derived = catalog_deriver.derive(new_roots, ROOT)
        new_manifest = json.loads(new_derived["files"]["manifest.json"].decode("utf-8"))
        self.assertEqual(len(new_manifest.get("rejected", [])), 0)
        self.assertIn("domain:12-payments/payments-core", [l["key"] for l in new_manifest["leaves"]])

    def test_ac2_derived_files_byte_identical(self) -> None:
        """AC2: derived files are byte-identical across two runs."""
        derived1 = self.pre_derived
        derived2 = catalog_deriver.derive(self.bundled_user_roots, ROOT)

        self.assertEqual(derived1["catalog_digest"], derived2["catalog_digest"])
        for name in catalog_deriver.FILES:
            self.assertEqual(derived1["files"][name], derived2["files"][name], f"{name} differed across derivations")

    def test_ac3_remove_root_returns_to_bundled(self) -> None:
        """AC3: removing the root and starting a new run returns to the bundled leaf."""
        # Config addition
        user_home = self.tmp_dir / "home"
        user_home.mkdir(parents=True, exist_ok=True)
        skill_roots.add_root(str(USER_MIN), home=user_home)

        roots_with = skill_roots.resolve(BUNDLED, environ={}, home=user_home)
        self.assertTrue(any(r.path == str(USER_MIN) for r in roots_with))
        manifest_with = json.loads(self.pre_derived["files"]["manifest.json"].decode("utf-8"))
        ba_with = next(l for l in manifest_with["leaves"] if l["key"] == "domain:01-business/business-architect")
        self.assertEqual(ba_with["origin_root"], str(USER_MIN))

        # Config removal
        skill_roots.remove_root(str(USER_MIN), home=user_home)
        roots_without = skill_roots.resolve(BUNDLED, environ={}, home=user_home)
        self.assertFalse(any(r.path == str(USER_MIN) for r in roots_without))

        catalog_without = catalog_deriver.derive(roots_without, ROOT)
        manifest_without = json.loads(catalog_without["files"]["manifest.json"].decode("utf-8"))
        ba_without = next(l for l in manifest_without["leaves"] if l["key"] == "domain:01-business/business-architect")
        self.assertEqual(ba_without["origin_root"], str(BUNDLED))
        self.assertNotIn("domain:11-game-architecture/game-architect", [l["key"] for l in manifest_without["leaves"]])

    def test_ac4_add_leaf_mid_run_drift(self) -> None:
        """AC4: adding a leaf mid-run leaves that run's plan unchanged, doctor warns, next run picks it up."""
        import re

        ws = self.tmp_dir / "ws_ac4"
        ws.mkdir(parents=True, exist_ok=True)
        catalog = FrameCatalog(ws, ROOT)
        app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

        run_1 = new_run_id()
        digest_1 = pin_catalog(ws, run_1)
        self.assertIsNotNone(digest_1)

        # Current doctor check shows no drift
        drift_1 = catalog_drift(ws, run_1)
        self.assertIsNotNone(drift_1)
        self.assertFalse(drift_1["drift"])

        # Add a leaf mid-run to the user root
        pattern = re.compile(r"(?<![a-z0-9-])game-architect(?![a-z0-9-])")
        mid_leaf_dir = self.user_root_copy / "domains" / "11-game-architecture" / "vr-architect"
        mid_leaf_dir.mkdir(parents=True, exist_ok=True)
        (mid_leaf_dir / "skill-contract.yml").write_text(
            pattern.sub(
                "vr-architect",
                (self.user_root_copy / "domains" / "11-game-architecture" / "game-architect" / "skill-contract.yml").read_text(encoding="utf-8"),
            ),
            encoding="utf-8",
        )
        (mid_leaf_dir / "workspace-template.yml").write_text(
            pattern.sub(
                "vr-architect",
                (self.user_root_copy / "domains" / "11-game-architecture" / "game-architect" / "workspace-template.yml").read_text(encoding="utf-8"),
            ),
            encoding="utf-8",
        )

        # Run 1 plan/digest is unchanged
        pinned_1 = pinned_catalog(ws, run_1)
        self.assertEqual(pinned_1["catalog_digest"], digest_1)
        self.assertNotIn("domain:11-game-architecture/vr-architect", [l["key"] for l in pinned_1["manifest"]["leaves"]])

        # Doctor warns of drift
        drift_2 = catalog_drift(ws, run_1)
        self.assertTrue(drift_2["drift"])
        report = {"catalog": drift_2}
        lines = doctor_lines(report)
        drift_line = next((l for l in lines if "Installed skill frames have drifted" in l[2]), None)
        self.assertIsNotNone(drift_line, f"doctor_lines must warn of drift: {lines}")
        self.assertFalse(drift_line[0], "drift check must be marked False")

        # Next run picks up the new leaf
        run_2 = new_run_id()
        digest_2 = pin_catalog(ws, run_2)
        self.assertNotEqual(digest_1, digest_2)
        pinned_2 = pinned_catalog(ws, run_2)
        self.assertIn("domain:11-game-architecture/vr-architect", [l["key"] for l in pinned_2["manifest"]["leaves"]])


if __name__ == "__main__":
    unittest.main()
