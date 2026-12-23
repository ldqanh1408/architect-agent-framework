"""Tests for AssetResolver and Contract Origin Ledger (BRG-001..006, SBR-07..09).

Ensures genuine behavioral checks: zero assertTrue(True), zero shallow file.exists() without inspection.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from architect_framework.domain.errors import BridgeError, SecurityError
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.skill_bridge import (
    ContractOriginLedger,
    ParameterizedContractResolver,
    ResolvedNodeContractEnvelope,
    SharedTemplateAndAssetResolver,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestAssetResolver(unittest.TestCase):
    def setUp(self) -> None:
        self.resolver = AssetResolver(REPO_ROOT)

    def test_resolve_plugin_shared_template(self) -> None:
        resolved = self.resolver.resolve_template("output-template-standard-entry", asset_class="frame_safe")
        self.assertEqual(resolved.origin, "plugin_shared")
        self.assertEqual(resolved.fallback_used, False)
        # Verify content instead of shallow exists()
        content = Path(resolved.resolved_path).read_text(encoding="utf-8")
        self.assertGreater(len(content), 50)
        self.assertIn("primary_layer: content", content)
        self.assertIn("## Summary", content)

    def test_required_asset_fails_closed_when_external_resource_is_absent(self) -> None:
        # Required resources never fall back to plugin-shared assets.
        with self.assertRaises(BridgeError) as ctx:
            self.resolver.resolve_template("custom-required-template", asset_class="required")
        self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_origin_ledger_recording(self) -> None:
        self.resolver.resolve_template("output-template-standard-entry", asset_class="frame_safe")
        self.assertGreaterEqual(len(self.resolver.origin_ledger), 1)
        entry = self.resolver.origin_ledger[-1]
        self.assertEqual(entry.asset_id, "output-template-standard-entry")
        self.assertEqual(entry.origin, "plugin_shared")

    def test_path_traversal_template_name_rejected(self) -> None:
        with self.assertRaises((BridgeError, SecurityError)):
            self.resolver.resolve_template("../../etc/shadow")

    def test_brg_001_parameterized_contract_resolver_field_classes(self) -> None:
        expected_classes = {
            "plugin_control",
            "topology",
            "frame_safe",
            "required_resource",
            "observed_input",
            "derived_value",
        }
        self.assertEqual(set(ParameterizedContractResolver.FIELD_CLASSES.keys()), expected_classes)
        self.assertIn("specialist_rubrics", ParameterizedContractResolver.FIELD_CLASSES["required_resource"])
        self.assertIn("universal_output_contract", ParameterizedContractResolver.FIELD_CLASSES["plugin_control"])
        self.assertIn("page_class", ParameterizedContractResolver.FIELD_CLASSES["frame_safe"])

    def test_brg_002_required_resource_never_falls_back_to_plugin_shared(self) -> None:
        # required resources never fall back across root or identity.
        with self.assertRaises(BridgeError) as ctx:
            self.resolver.resolve_template("custom-required-template", asset_class="required")
        self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        # frame_safe resolves from the canonical plugin-shared asset root.
        resolved = self.resolver.resolve_template("output-template-standard-entry", asset_class="frame_safe")
        self.assertEqual(resolved.origin, "plugin_shared")
        self.assertFalse(resolved.fallback_used)

    def test_brg_003_resolved_node_contract_envelope_fields(self) -> None:
        envelope = ResolvedNodeContractEnvelope(
            artifact_id="test_art",
            page_path="architecture/test.md",
            page_class="overview",
            owner_skill_id="test-skill",
            skill_state="ACTIVE",
            capability_state="available",
            execution_mode="skill_body_injected",
            content_provenance={"pkg": "test"},
            asset_provenance=[],
            specialist_contract_available=True,
            missing_required_payload=[],
            core_assurance={"10_section_spine": True},
            specialist_assurance={"dp_rubrics": ["DP-07"]},
        )
        self.assertEqual(envelope.artifact_id, "test_art")
        self.assertEqual(envelope.skill_state, "ACTIVE")
        self.assertEqual(envelope.capability_state, "available")
        self.assertEqual(envelope.execution_mode, "skill_body_injected")
        self.assertTrue(envelope.specialist_contract_available)
        self.assertEqual(envelope["page_class"], "overview")
        d = envelope.to_dict()
        self.assertEqual(d["owner_skill_id"], "test-skill")

    def test_brg_004_origin_ledger_secret_containment(self) -> None:
        ledger = ContractOriginLedger()
        ledger.record(
            field_or_asset="test_field",
            origin="test_origin",
            origin_path="path/to/contract.yml",
            sha256="abc123sha",
            asset_class="frame_safe",
            identity="test_identity",
        )
        data = ledger.to_dict()
        self.assertIn("test_field", data)
        entry = data["test_field"]
        self.assertEqual(entry["sha256"], "abc123sha")
        self.assertEqual(entry["origin"], "test_origin")
        self.assertNotIn("prompt", entry)
        self.assertNotIn("secret", entry)
        self.assertNotIn("api_key", entry)

    def test_brg_005_shared_template_and_asset_resolver_path_safety(self) -> None:
        resolver = SharedTemplateAndAssetResolver(REPO_ROOT.parent, REPO_ROOT)
        with self.assertRaises(SecurityError):
            resolver.resolve("../evil/path")
        with self.assertRaises(SecurityError):
            resolver.resolve("path/with/slashes")

    def test_brg_006_neutral_descriptor_rejected_for_runtime_asset(self) -> None:
        resolver = SharedTemplateAndAssetResolver(REPO_ROOT.parent, REPO_ROOT)
        with self.assertRaises(BridgeError) as ctx:
            resolver.resolve("README")
        self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
        self.assertIn("canonical shared content", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
