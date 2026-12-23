"""Tests for P04-07: Pin the derived catalog to the run (SPEC_10 S10.7, SPEC_08 S08.1, S08.3)."""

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
    pin_catalog,
    pinned_catalog,
    pinned_digest,
)
from architect_framework.application.read_models.user_view import doctor_lines
from architect_framework.application.run_identity import RunIndex, new_run_id
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.catalog_deriver import derive
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.infrastructure.skills.skill_roots import SkillRoot
from tests.e2e.critic_support import finalized_project

ROOT = Path(__file__).resolve().parents[1]
BUNDLED = ROOT / "exported_skills"
USER_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"


def make_user_leaf(root: Path, leaf_id: str = "vr-architect") -> Path:
    import re

    src = root / "domains" / "11-game-architecture" / "game-architect"
    dest = root / "domains" / "11-game-architecture" / leaf_id
    shutil.copytree(src, dest)
    pattern = re.compile(r"(?<![a-z0-9-])game-architect(?![a-z0-9-])")
    sc = (dest / "skill-contract.yml").read_text(encoding="utf-8")
    (dest / "skill-contract.yml").write_text(pattern.sub(leaf_id, sc), encoding="utf-8")
    wt = (dest / "workspace-template.yml").read_text(encoding="utf-8")
    (dest / "workspace-template.yml").write_text(pattern.sub(leaf_id, wt), encoding="utf-8")
    return dest


class CatalogPinningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Pre-derive bundled once to warm cache
        cls.repo = ContractRepository(ROOT)
        cls.bundled_derived = derive([SkillRoot(str(BUNDLED), "bundled", None)], ROOT)

    def test_run_start_pins_catalog_digest_in_run_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            layout = layout_for(ws)
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)
            run_id = new_run_id()
            digest = pin_catalog(ws, run_id)
            self.assertIsNotNone(digest)
            self.assertEqual(digest, pinned_digest(ws, run_id))
            entry = RunIndex(layout.path("run_index")).entry(run_id)
            self.assertIsNotNone(entry)
            self.assertEqual(entry.get("catalog_digest"), digest)
            derived_folder = layout.path("derived_dir") / digest
            self.assertTrue(derived_folder.is_dir())
            for name in ("manifest.json", "catalog.json", "skeleton.json", "inputs.json", "outputs.json"):
                self.assertTrue((derived_folder / name).is_file())

    def test_leaf_added_mid_run_keeps_plan(self) -> None:
        """AC1: Adding a leaf to a root mid-run does not change that run's plan."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            user_root = tmp_path / "user_skills"
            shutil.copytree(USER_MIN, user_root)

            environ = {"AAF_SKILL_ROOTS": str(user_root)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)
            run_id = new_run_id()

            # Start run and pin catalog
            digest1 = pin_catalog(ws, run_id, environ=environ)
            cat1 = pinned_catalog(ws, run_id, environ=environ)
            self.assertIsNotNone(cat1)
            d11_leaves_before = next(d["leaves"] for d in cat1["catalog"]["domains"] if d["cluster_id"] == "11-game-architecture")
            self.assertNotIn("vr-architect", [x["id"] for x in d11_leaves_before])

            # Mid-run: add a new leaf to the user root
            make_user_leaf(user_root, "vr-architect")

            # Mid-run query: the run's plan / derived catalog remains the pinned snapshot
            cat_mid = pinned_catalog(ws, run_id, environ=environ)
            self.assertEqual(cat_mid["catalog_digest"], digest1)
            d11_leaves_mid = next(d["leaves"] for d in cat_mid["catalog"]["domains"] if d["cluster_id"] == "11-game-architecture")
            self.assertNotIn("vr-architect", [x["id"] for x in d11_leaves_mid])
            self.assertEqual(cat_mid["catalog"], cat1["catalog"])

    def test_doctor_shows_drift_warning_when_root_changes(self) -> None:
        """AC2: doctor shows the drift warning."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            user_root = tmp_path / "user_skills"
            shutil.copytree(USER_MIN, user_root)

            environ = {"AAF_SKILL_ROOTS": str(user_root)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)
            run_id = new_run_id()

            # Pin the run
            pin_catalog(ws, run_id, environ=environ)

            # Before adding leaf: matching pin -> no drift
            drift_before = catalog_drift(ws, run_id, environ=environ)
            self.assertIsNotNone(drift_before)
            self.assertFalse(drift_before["drift"])
            lines_ok = doctor_lines({"catalog": drift_before})
            self.assertTrue(any(ok and "installed skill frames match" in what for ok, what, _ in lines_ok))

            # Add leaf to user root
            make_user_leaf(user_root, "vr-architect")

            # After adding leaf: drift detected
            drift_after = catalog_drift(ws, run_id, environ=environ)
            self.assertIsNotNone(drift_after)
            self.assertTrue(drift_after["drift"])
            self.assertNotEqual(drift_after["pinned_digest"], drift_after["current_digest"])

            # Doctor lines shows warning (ok=False)
            lines_drift = doctor_lines({"catalog": drift_after})
            failing = [(what, fix) for ok, what, fix in lines_drift if not ok]
            self.assertTrue(len(failing) >= 1)
            self.assertTrue(any("drift" in fix.lower() or "differ" in fix.lower() for _, fix in failing))

    def test_doctor_without_pin_has_no_line(self) -> None:
        """Regression guard: doctor adds a line only when a pinned run exists."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=FrameCatalog(ws, ROOT))
            drift_info = catalog_drift(ws)
            self.assertIsNone(drift_info)
            lines = doctor_lines({"catalog": drift_info})
            self.assertFalse(any("installed skill frames match" in what for _, what, _ in lines))

    def test_new_run_picks_up_new_leaf(self) -> None:
        """AC3: new run picks it up."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            user_root = tmp_path / "user_skills"
            shutil.copytree(USER_MIN, user_root)

            environ = {"AAF_SKILL_ROOTS": str(user_root)}
            catalog = FrameCatalog(ws, ROOT)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=catalog)

            # Run 1
            run_1 = new_run_id()
            digest1 = pin_catalog(ws, run_1, environ=environ)

            # Add leaf
            make_user_leaf(user_root, "vr-architect")

            # Run 2 starts after leaf added
            run_2 = new_run_id()
            digest2 = pin_catalog(ws, run_2, environ=environ)

            self.assertNotEqual(digest1, digest2)
            cat2 = pinned_catalog(ws, run_2, environ=environ)
            d11_leaves_new = next(d["leaves"] for d in cat2["catalog"]["domains"] if d["cluster_id"] == "11-game-architecture")
            self.assertIn("vr-architect", [x["id"] for x in d11_leaves_new])

    def test_receipt_verify_fails_if_catalog_digest_is_altered(self) -> None:
        """AC4: receipt verify fails if catalog_digest is altered."""
        driver, project = finalized_project()
        service = Stage4VerificationService(project, key_provider=driver.server.key_provider)

        # Baseline: verifies
        self.assertEqual(service.verify_completion_receipt()["status"], "VERIFIED")

        receipt_path = project / ".aaf" / "completion-receipt.json"
        raw = json.loads(receipt_path.read_text(encoding="utf-8"))
        original_digest = raw.get("catalog_digest", "")

        # Alter catalog_digest in receipt
        raw["catalog_digest"] = "tampered_catalog_digest_000000000000"
        receipt_path.write_text(json.dumps(raw), encoding="utf-8")

        # Signature mismatch
        result = service.verify_completion_receipt()
        self.assertEqual(result["status"], "INVALID_SIGNATURE")

        # Restore
        raw["catalog_digest"] = original_digest
        receipt_path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(service.verify_completion_receipt()["status"], "VERIFIED")

    def test_receipt_verify_stale_if_pinned_catalog_changes(self) -> None:
        """When evidence covers catalog_digest and the pinned catalog moves, receipt is STALE_GATE."""
        driver, project = finalized_project()
        service = Stage4VerificationService(project, key_provider=driver.server.key_provider)
        self.assertEqual(service.verify_completion_receipt()["status"], "VERIFIED")

        # Change the pinned catalog in run_index
        layout = layout_for(project)
        run_index = RunIndex(layout.path("run_index"))
        runs = run_index.runs()
        if runs:
            run_id = runs[-1]["run_id"]
            run_index.upsert(run_id, runs[-1]["state"], catalog_digest="different_digest_111111111111")

            result = service.verify_completion_receipt()
            self.assertEqual(result["status"], "STALE_GATE")
            self.assertIn("catalog_digest", result.get("changed", []))

    def test_resume_keeps_pinned_catalog(self) -> None:
        """S10.7: Resuming an existing run keeps the pinned catalog."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=FrameCatalog(ws, ROOT))
            run_id = new_run_id()
            digest = pin_catalog(ws, run_id)
            # Re-pinning or resuming preserves the exact digest
            resumed = pin_catalog(ws, run_id)
            self.assertEqual(resumed, digest)

    def test_derivation_failure_blocks_run_start(self) -> None:
        """S10.11: A derivation exception blocks run start with ERR-CATALOG-DERIVATION-FAILED."""
        from architect_framework.domain.errors import SchemaError

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)

            class FailingCatalog:
                def derived(self, *args, **kwargs):
                    raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", "corrupt tree")

            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=FailingCatalog())
            with self.assertRaises(SchemaError) as caught:
                pin_catalog(ws, new_run_id())
            self.assertEqual(caught.exception.code, "ERR-CATALOG-DERIVATION-FAILED")

    def test_unreadable_passport_stops_run_with_schema_validation_failed(self) -> None:
        """AC1/AC3: Unreadable or corrupt project passport stops run start with ERR-SCHEMA-VALIDATION-FAILED."""
        from architect_framework.domain.errors import SchemaError

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            layout = layout_for(ws)
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=FrameCatalog(ws, ROOT))
            passport_file = layout.path("project_passport")
            passport_file.parent.mkdir(parents=True, exist_ok=True)
            passport_file.write_text("{corrupt: json[", encoding="utf-8")

            with self.assertRaises(SchemaError) as caught:
                pin_catalog(ws, new_run_id())
            self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
            self.assertIn(str(passport_file), str(caught.exception))

    def test_selected_user_leaf_with_mismatched_skill_stops_run_start(self) -> None:
        """AC2: A user root whose leaf folder is game-architect with skill: other-skill in its skill-contract.yml,
        and a passport that selects game-architect, stops run start with ERR-FRAME-INVALID naming that leaf's path.
        """
        from architect_framework.domain.errors import SchemaError

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            layout = layout_for(ws)

            user_root = tmp_path / "user_root"
            shutil.copytree(USER_MIN, user_root)

            contract_path = user_root / "domains" / "11-game-architecture" / "game-architect" / "skill-contract.yml"
            text = contract_path.read_text(encoding="utf-8")
            contract_path.write_text(text.replace("skill: game-architect", "skill: other-skill", 1), encoding="utf-8")

            passport_file = layout.path("project_passport")
            passport_file.parent.mkdir(parents=True, exist_ok=True)
            passport_file.write_text(
                json.dumps({"skills": [{"skill_id": "game-architect"}]}),
                encoding="utf-8",
            )

            environ = {"AAF_SKILL_ROOTS": str(user_root)}
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=FrameCatalog(ws, ROOT))
            with self.assertRaises(SchemaError) as caught:
                pin_catalog(ws, new_run_id(), environ=environ)
            self.assertEqual(caught.exception.code, "ERR-FRAME-INVALID")
            norm_err = str(caught.exception).replace("\\", "/")
            self.assertIn("game-architect", norm_err)
            self.assertIn("domains/11-game-architecture/game-architect", norm_err)

    def test_two_roots_different_folder_names_one_rejected_other_selected_starts_run(self) -> None:
        """AC3: Two roots hold leaves with different folder names, one rejected and not selected, the other selected."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "workspace"
            ws.mkdir()
            layout = layout_for(ws)

            # Root 1: valid leaf in folder game-architect under 11-game-architecture, skill_id is game-architect
            root1 = tmp_path / "root1"
            shutil.copytree(USER_MIN, root1)

            # Root 2: invalid leaf in folder rejected-task-leaf under 09-compliance, with mismatched skill
            root2 = tmp_path / "root2"
            root2_leaf = root2 / "tasks" / "09-compliance" / "rejected-task-leaf"
            root2_leaf.mkdir(parents=True, exist_ok=True)
            (root2_leaf / "skill-contract.yml").write_text(
                """schema_version: '2026.11'
contract_version: '2.2'
extends: _shared/contracts/base-skill-contract.yml
skill: rejected-task-skill
kind: task
family_id: 09-compliance
profile_pack: core
role: Mismatched skill identity rejected leaf.
standards_refs:
- ISO/IEC/IEEE 42010:2022
concerns:
- compliance
fast_exit_criteria:
- verified
negative_triggers:
- none
ssot_authority:
  canonical_topics: [compliance]
  delta_only_topics: []
owns:
- architecture/03-cross-cutting/**/audit.md
inputs:
- name: workspace
  type: md
  required: true
  source: workspace
required_outputs:
- path: architecture/03-cross-cutting/05-compliance/audit.md
  page_class: audit_report
  diataxis_quadrant: reference
typed_handoffs:
  consumes: []
  produces: []
skill_blocking_conditions:
- code: MISSING-AUTHORITY
  when: Context missing
compatible_domain_clusters:
- 01-business
triggers:
- audit
""",
                encoding="utf-8",
            )

            passport_file = layout.path("project_passport")
            passport_file.parent.mkdir(parents=True, exist_ok=True)
            passport_file.write_text(
                json.dumps({"skills": [{"skill_id": "game-architect"}]}),
                encoding="utf-8",
            )

            environ = {"AAF_SKILL_ROOTS": f"{root1}{os.pathsep}{root2}"}
            app_ports.bind_ports(contract_repo=self.repo, frame_catalog=FrameCatalog(ws, ROOT))
            run_id = new_run_id()
            digest = pin_catalog(ws, run_id, environ=environ)
            self.assertIsNotNone(digest)
            self.assertEqual(digest, pinned_digest(ws, run_id))

            manifest_path = layout.path("derived_dir") / digest / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            rejected = manifest.get("rejected", [])
            self.assertTrue(any(r.get("skill_id") == "rejected-task-leaf" for r in rejected))

    def test_changing_a_bundled_leaf_changes_catalog_digest(self) -> None:
        """AC2 (P05-18 / P04-07): changing a bundled leaf changes catalog_digest and flags drift."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plugin_root = tmp_path / "plugin"
            shutil.copytree(ROOT / "contracts", plugin_root / "contracts")
            shutil.copytree(BUNDLED, plugin_root / "exported_skills")
            ws = tmp_path / "workspace"
            ws.mkdir()

            environ = {"AAF_SKILL_ROOTS": ""}
            app_ports.bind_ports(contract_repo=ContractRepository(plugin_root), frame_catalog=FrameCatalog(ws, plugin_root))

            run_1 = new_run_id()
            digest_before = pin_catalog(ws, run_1, environ=environ, home=tmp_path)
            self.assertIsNotNone(digest_before)

            bundled_leaf = (
                plugin_root
                / "exported_skills"
                / "domains"
                / "01-business"
                / "business-architect"
                / "skill-contract.yml"
            )
            bundled_leaf.write_text(
                bundled_leaf.read_text(encoding="utf-8").replace("role: ", "role: updated ", 1),
                encoding="utf-8",
            )

            drift = catalog_drift(ws, run_1, environ=environ, home=tmp_path)
            self.assertIsNotNone(drift)
            self.assertTrue(drift["drift"])
            self.assertEqual(drift["pinned_digest"], digest_before)
            self.assertNotEqual(drift["current_digest"], digest_before)

            run_2 = new_run_id()
            digest_after = pin_catalog(ws, run_2, environ=environ, home=tmp_path)
            self.assertIsNotNone(digest_after)
            self.assertEqual(digest_after, drift["current_digest"])
            self.assertNotEqual(digest_before, digest_after)


if __name__ == "__main__":
    unittest.main()
