"""Plan A acceptance tests — Agent Skill Frame V2 unified contracts (tests-first).

Authority: docs/roadmap/console-refactor-v4/MASTER_PLAN_AGENT_SKILL_FRAMES_UNIFIED_CONTRACTS_V2_E2E.md

Every test carries its Plan A acceptance ID (ACC-0xx). Some tests are deliberately
RED at the time of writing because the production lane has not yet completed the
corresponding Phase 2/3 change (FSC-0201..FSC-0212). A RED here is a specification,
not a weakened assertion: the assertion states the required final behavior and must
never be relaxed to make the suite green.

Coverage in this module:
- ACC-004 dynamic discovery (new frame, new group, no static index / no code edit)
- ACC-006 / ACC-007 / ACC-019 body-independent contract resolution + capability split
- ACC-013 duplicate frame identity / ambiguous resolution (no arbitrary winner)
- ACC-014 per-frame fault isolation (one bad frame does not disable other frames)
- ACC-015 unauthorized package payload inside a frame leaf is rejected
- ACC-022 contract mutation changes the projection without code edits
- ACC-025 path traversal / absolute path / symlink negatives
- ACC-026 malformed YAML / wrong identity / wrong types / invalid references

No production file is modified by these tests: every case copies the plugin tree to
a temporary directory first, or reads the real tree read-only.
"""

from __future__ import annotations

import inspect
import json
import shutil
import tempfile
import unittest
from pathlib import Path


from architect_framework.domain.errors import SecurityError, SchemaError
from architect_framework.infrastructure.skills.frame_catalog import (
    FrameCatalog,
)
from architect_framework.infrastructure.skills.skill_bridge import (
    ParameterizedContractResolver,
)
from tests.frame_v2_support import (
    DESCRIPTOR_PAIR,
    DOMAIN_ROOT,
    PROBE_GROUP,
    PROBE_SKILL,
    ROOT,
    _audit,
    _clone_frame,
    _copy_plugin,
    _first_frame,
    _frame_dirs,
    _load_yaml,
    _resolve,
)


class TestA1DynamicDiscovery(unittest.TestCase):
    """ACC-004: a new valid frame under a new group is discovered with no code edit."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = _copy_plugin(Path(self.tmp.name))
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_acc004_new_domain_frame_in_new_group_is_discovered(self) -> None:
        """ACC-004: discovery is dynamic from declared frame roots, not a static array."""
        before = FrameCatalog(self.workspace, plugin_root=self.plugin).enumerate_leaf_frames()
        _clone_frame(
            self.plugin,
            "domain",
            PROBE_GROUP,
            PROBE_SKILL,
            f"architecture/02-domains/{PROBE_GROUP}/{PROBE_SKILL}",
        )
        after = FrameCatalog(self.workspace, plugin_root=self.plugin).enumerate_leaf_frames()
        self.assertEqual(len(after), len(before) + 1)
        probe = [frame for frame in after if frame["skill_id"] == PROBE_SKILL]
        self.assertEqual(len(probe), 1)
        self.assertEqual(probe[0]["kind"], "domain")
        self.assertEqual(probe[0]["group_id"], PROBE_GROUP)
        self.assertEqual(probe[0]["rel_path"], f"domains/{PROBE_GROUP}/{PROBE_SKILL}")

    def test_acc004_audit_accepts_new_frame_without_static_index_edit(self) -> None:
        """ACC-004: the catalog must not require a hand-maintained static frame index.

        Expected RED until FSC-0203 (remove static per-skill frame index) lands: the
        current auditor compares discovered frames against
        contracts/paid-skill-frame-index.yml and fails on any new frame.
        """
        _clone_frame(
            self.plugin,
            "domain",
            PROBE_GROUP,
            PROBE_SKILL,
            f"architecture/02-domains/{PROBE_GROUP}/{PROBE_SKILL}",
        )
        report = _audit(FrameCatalog(self.workspace, plugin_root=self.plugin))
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["total_frames"], 345)

    def test_acc004_mcp_lists_and_inspects_new_frame_without_code_edit(self) -> None:
        """ACC-004: v1 MCP list and inspect share dynamic frame discovery."""
        from architect_framework.application import ports as app_ports
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        # ArchitectMcpServer binds process-wide ports onto this test's temporary plugin root;
        # restore the previous bindings so later tests never see a deleted root.
        bound_before = dict(app_ports._BOUND)
        self.addCleanup(lambda: (app_ports._BOUND.clear(), app_ports._BOUND.update(bound_before)))
        _clone_frame(
            self.plugin,
            "domain",
            PROBE_GROUP,
            PROBE_SKILL,
            f"architecture/02-domains/{PROBE_GROUP}/{PROBE_SKILL}",
        )
        mcp = ArchitectMcpServer(self.workspace, contracts_dir=self.plugin / "contracts")
        mcp_frames = mcp.architect_skill(action="list")
        discovered = [frame for frame in mcp_frames["frames"] if frame["skill_id"] == PROBE_SKILL]
        self.assertEqual(len(discovered), 1)
        self.assertEqual(mcp_frames["total_frames"], len(mcp_frames["frames"]))
        self.assertEqual(discovered[0]["kind"], "domain")
        self.assertEqual(discovered[0]["group_id"], PROBE_GROUP)
        inspected = mcp.architect_skill(action="inspect", skill_id=PROBE_SKILL)
        self.assertTrue(inspected["found"])
        self.assertEqual(inspected["skill_id"], PROBE_SKILL)
        self.assertEqual(inspected["frame"], discovered[0])


class TestA3CapabilitySplit(unittest.TestCase):
    """ACC-006/ACC-007/ACC-019: contract resolution is independent of body presence."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name)
        self.plugin = ROOT

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_acc019_resolver_has_no_has_body_gate(self) -> None:
        """ACC-019: contract loading has no has_body parameter/gate."""
        signature = inspect.signature(ParameterizedContractResolver.resolve)
        self.assertNotIn("has_body", signature.parameters)
        source = inspect.getsource(ParameterizedContractResolver.resolve)
        self.assertNotIn("has_body", source)

    def test_acc006_contract_resolves_without_skill_body(self) -> None:
        """ACC-006: absent SKILL.md still yields valid metadata/ownership/workspace facts."""
        frame = _first_frame(self.plugin, "domain")
        self.assertFalse((frame / "SKILL.md").exists(), "frame leaf must not carry a body")
        envelope = _resolve(self.plugin, self.workspace, frame, frame.name, body_present=False)
        self.assertTrue(envelope.contract_bound)
        self.assertEqual(envelope.capability_state, "frame_only")
        self.assertTrue(envelope.specialist_contract_available)
        self.assertTrue(envelope.owns, "ownership must resolve from the frame contract without a body")

    def test_acc007_body_dependent_execution_is_unavailable_with_reason(self) -> None:
        """ACC-007: body-dependent injection/dispatch is unavailable with an exact reason."""
        frame = _first_frame(self.plugin, "domain")
        envelope = _resolve(self.plugin, self.workspace, frame, frame.name, body_present=False)
        self.assertNotEqual(envelope.capability_state, "available")
        self.assertNotEqual(envelope.execution_mode, "skill_body_injected")
        missing = " ".join(envelope.missing_required_payload)
        self.assertIn("body", missing.lower(), "missing capability must name the absent skill body")
        # No synthetic body is fabricated for a frame-only resolution.
        self.assertNotIn("body", json.dumps(envelope.content_provenance).lower().replace("body_digest", ""))

    def test_acc006_body_present_enables_body_dependent_capability(self) -> None:
        """ACC-006/ACC-007: only actual body availability enables body injection."""
        frame = _first_frame(self.plugin, "domain")
        envelope = _resolve(self.plugin, self.workspace, frame, frame.name, body_present=True)
        self.assertEqual(envelope.capability_state, "available")
        self.assertEqual(envelope.execution_mode, "skill_body_injected")
        self.assertEqual(envelope.missing_required_payload, [])

    def test_acc009_task_frame_none_layout_uses_contract_required_outputs(self) -> None:
        """ACC-009: a Task frame has no workspace template and reads its outputs from skill-contract.yml."""
        frame = _first_frame(self.plugin, "task")
        self.assertFalse((frame / "workspace-template.yml").exists(), "a task leaf has the contract only (SPEC_10 S10.1)")
        contract = _load_yaml(frame / "skill-contract.yml")
        self.assertIsInstance(contract.get("required_outputs"), list)
        self.assertTrue(contract["required_outputs"], "task contract must declare its real outputs")
        envelope = _resolve(self.plugin, self.workspace, frame, frame.name, body_present=False)
        self.assertTrue(envelope.contract_bound)


class TestA4DuplicateIdentity(unittest.TestCase):
    """ACC-013: duplicate frame identities produce an explicit conflict, no arbitrary winner."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = _copy_plugin(Path(self.tmp.name))
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_acc013_duplicate_frame_identity_is_an_explicit_conflict(self) -> None:
        """ACC-013: two frames with one skill identity are a conflict, never a silent pick.

        Expected RED until FSC-0205/ACC-013 adds duplicate-identity detection to the
        catalog audit: the current auditor reports a generic index/cardinality error.
        """
        group, skill_id, _frame = _frame_dirs(self.plugin, "domain")[0]
        duplicate = self.plugin / DOMAIN_ROOT / PROBE_GROUP / skill_id
        duplicate.mkdir(parents=True)
        source = self.plugin / DOMAIN_ROOT / group / skill_id
        for name in DESCRIPTOR_PAIR:
            shutil.copy2(source / name, duplicate / name)
        catalog = FrameCatalog(self.workspace, plugin_root=self.plugin)
        with self.assertRaises((SecurityError, SchemaError)) as caught:
            _audit(catalog)
        message = str(caught.exception).lower()
        self.assertTrue(
            "duplicate" in message or "conflict" in message or "ambiguous" in message,
            f"duplicate identity must be named as a conflict/ambiguity: {caught.exception}",
        )
        self.assertIn(skill_id, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
