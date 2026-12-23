"""GJ-NEG-10: invalid user leaf selected vs unselected (SPEC_10 S10.11, SPEC_11 S11.3, P04-16).

An invalid leaf in a user root is listed in `manifest.json rejected[]` and named by doctor.
When unselected, the run proceeds normally.
When selected, run start stops with `ERR-FRAME-INVALID` naming the file.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
USER_MIN = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"


class TestGjNegInvalidUserLeaf(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-neg10-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.project = self.tmp_dir / "project"
        self.project.mkdir(parents=True, exist_ok=True)
        (self.project / "app.py").write_text("print('hello')\n", encoding="utf-8")
        self.contexts = "core"

        # Create a user root with valid leaves + one invalid task leaf
        self.user_root = self.tmp_dir / "user_root"
        shutil.copytree(USER_MIN, self.user_root)

        # Add an invalid task leaf: a task leaf must not have workspace-template.yml (SPEC_10 S10.1, S10.11)
        invalid_task_dir = self.user_root / "tasks" / "09-compliance" / "invalid-pci-task"
        invalid_task_dir.mkdir(parents=True, exist_ok=True)
        (invalid_task_dir / "skill-contract.yml").write_text(
            """schema_version: '2026.11'
contract_version: '2.2'
extends: _shared/contracts/base-skill-contract.yml
skill: invalid-pci-task
kind: task
family_id: 09-compliance
profile_pack: core
role: Invalid PCI task leaf for GJ-NEG-10 fixture.
standards_refs: ['ISO/IEC/IEEE 42010:2022']
concerns: [Compliance]
fast_exit_criteria: [verified]
negative_triggers: [out of scope]
ssot_authority:
  canonical_topics: [pci-scope-review]
  delta_only_topics: []
owns:
- architecture/03-cross-cutting/**/invalid-pci.md
inputs:
- name: workspace
  type: md
  required: true
  source: workspace
required_outputs:
- path: architecture/03-cross-cutting/05-compliance/invalid-pci.md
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
- invalid task test
""",
            encoding="utf-8",
        )
        # Forbidden workspace-template in a task leaf -> ERR-FRAME-INVALID
        (invalid_task_dir / "workspace-template.yml").write_text(
            """schema_version: '2026.11'
skill: invalid-pci-task
cluster: 09-compliance
kind: domain
profile_pack: core
domain_role: specialist
owns_root: architecture/03-cross-cutting/
slots:
- slot_id: invalid-pci
  path: invalid-pci.md
  page_class: audit_report
  diataxis_quadrant: reference
  template: _shared/assets/output-template-task.md
  id_prefix: PCI
  obligation: required
  when: always
""",
            encoding="utf-8",
        )

        # Set env for the user root
        self._orig_env = os.environ.get("AAF_SKILL_ROOTS")
        os.environ["AAF_SKILL_ROOTS"] = str(self.user_root)

        def restore_env() -> None:
            if self._orig_env is None:
                os.environ.pop("AAF_SKILL_ROOTS", None)
            else:
                os.environ["AAF_SKILL_ROOTS"] = self._orig_env

        self.addCleanup(restore_env)

    def test_gj_neg_10_unselected_invalid_leaf_allows_run_to_proceed(self) -> None:
        """GJ-NEG-10 unselected: invalid user leaf is in manifest rejected[], run start proceeds."""
        driver = HostDriver(
            self.project,
            workers=dict(WORKERS),
            answers={"approve_tree": "approve", "contexts": self.contexts},
        )
        started = driver.call("architect_run_start", goal="document rest_backend")
        self.assertEqual(started["status"], "STARTED")

        # Pinned manifest records the rejected leaf with ERR-FRAME-INVALID
        derived_dir = self.project / ".aaf" / "derived"
        manifest_files = list(derived_dir.glob("*/manifest.json"))
        self.assertTrue(len(manifest_files) >= 1)
        manifest = json.loads(manifest_files[0].read_text(encoding="utf-8"))
        rejected = manifest.get("rejected", [])
        self.assertTrue(len(rejected) >= 1)
        bad_leaf = next((r for r in rejected if "invalid-pci-task" in r.get("path", "")), None)
        self.assertIsNotNone(bad_leaf)
        self.assertEqual(bad_leaf["code"], "ERR-FRAME-INVALID")
        self.assertIn("workspace-template.yml", bad_leaf["reason"])

    def test_gj_neg_10_selected_invalid_leaf_stops_run_start(self) -> None:
        """GJ-NEG-10 selected: invalid user leaf selected -> run start stops with ERR-FRAME-INVALID naming the file."""
        aaf_dir = self.project / ".aaf"
        aaf_dir.mkdir(parents=True, exist_ok=True)
        passport_file = aaf_dir / "project-passport.json"
        passport_file.write_text(
            json.dumps({"skills": [{"skill_id": "invalid-pci-task"}]}, indent=2),
            encoding="utf-8",
        )

        driver = HostDriver(
            self.project,
            workers=dict(WORKERS),
            answers={"approve_tree": "approve", "contexts": self.contexts},
        )
        started = driver.call("architect_run_start", goal="document rest_backend")
        self.assertEqual(started["status"], "BLOCKED")
        self.assertEqual(started["code"], "ERR-FRAME-INVALID")
        self.assertIn("workspace-template.yml", started["blocked_reason"])
        self.assertIn("invalid-pci-task", started["blocked_reason"])

    def test_gj_neg_10_selected_invalid_leaf_mismatched_skill_stops_run_start(self) -> None:
        """AC2: user root with leaf folder game-architect and skill: other-skill, passport selects game-architect -> ERR-FRAME-INVALID."""
        contract_path = self.user_root / "domains" / "11-game-architecture" / "game-architect" / "skill-contract.yml"
        text = contract_path.read_text(encoding="utf-8")
        contract_path.write_text(text.replace("skill: game-architect", "skill: other-skill", 1), encoding="utf-8")

        aaf_dir = self.project / ".aaf"
        aaf_dir.mkdir(parents=True, exist_ok=True)
        passport_file = aaf_dir / "project-passport.json"
        passport_file.write_text(
            json.dumps({"skills": [{"skill_id": "game-architect"}]}, indent=2),
            encoding="utf-8",
        )

        driver = HostDriver(
            self.project,
            workers=dict(WORKERS),
            answers={"approve_tree": "approve", "contexts": self.contexts},
        )
        started = driver.call("architect_run_start", goal="document rest_backend")
        self.assertEqual(started["status"], "BLOCKED")
        self.assertEqual(started["code"], "ERR-FRAME-INVALID")
        self.assertIn("game-architect", started["blocked_reason"])
        self.assertIn("other-skill", started["blocked_reason"])


if __name__ == "__main__":
    unittest.main()
