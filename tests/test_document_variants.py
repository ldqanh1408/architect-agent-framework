"""Tests for document variants (SPEC_10 S10.9, SPEC_03 S03.0, P04-12)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from architect_framework.application.stages.stage0_variants import (
    expand_variant_slots,
    extract_variants,
)
from architect_framework.application.stages.stage2_materialize import (
    expand_variant_nodes,
    materialize_nodes,
)
from architect_framework.domain.errors import SchemaError

ROOT = Path(__file__).resolve().parents[1]
VERSIONED_API = ROOT / "tests" / "fixtures" / "projects" / "versioned_api"
TREE_SCHEMA = ROOT / "contracts" / "schemas" / "document-tree.schema.json"
FRAME_SCHEMA = ROOT / "contracts" / "schemas" / "workspace-template-frame.schema.json"
ERROR_CATALOG = ROOT / "contracts" / "error-catalog.yml"


class DocumentVariantsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)

    def test_document_tree_schema_accepts_variant_fields(self) -> None:
        schema = json.loads(TREE_SCHEMA.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        doc: dict[str, Any] = {
            "schema_version": "aaf-document-tree/v1",
            "waves": [{"id": "w1", "name": "global"}],
            "domain_wave": "w1",
            "bands": [
                {
                    "id": "root",
                    "path": "",
                    "from_level": "seed",
                    "slots": [
                        {
                            "id": "API-SPEC",
                            "path": "api/{variant}/spec.md",
                            "page_class": "api_contract",
                            "obligation": "M",
                            "when": "always",
                            "from_level": "seed",
                            "wave": "w1",
                            "owner": "system-architect-agent",
                            "variant_key": "version",
                            "variant_default": "v1",
                        }
                    ],
                }
            ],
            "module_slots": [
                {
                    "id": "MOD-SPEC",
                    "path": "mod/{variant}/spec.md",
                    "page_class": "overview",
                    "obligation": "M",
                    "when": "always",
                    "owner": "system-architect-agent",
                    "variant_key": "environment",
                    "variant_default": "dev",
                }
            ],
        }
        errors = list(validator.iter_errors(doc))
        self.assertEqual(errors, [], [e.message for e in errors])

    def test_workspace_template_schema_accepts_variant_fields(self) -> None:
        schema = json.loads(FRAME_SCHEMA.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        doc: dict[str, Any] = {
            "schema_version": "2026.11",
            "skill": "api-architect",
            "cluster": "08-api-design",
            "kind": "domain",
            "profile_pack": "core",
            "domain_role": "specialist",
            "owns_root": "architecture/02-domains/08-api-design/{submodule}/api-architect/",
            "slots": [
                {
                    "path": "api/{variant}/spec.md",
                    "kind": "page",
                    "page_class": "api_contract",
                    "diataxis_quadrant": "reference",
                    "template": "_shared/assets/output-template-api-contract.md",
                    "id_prefix": "API",
                    "obligation": "required",
                    "when": "always",
                    "variant_key": "version",
                    "variant_default": "v1",
                }
            ],
            "output_module_resolution": {
                "archetype": "api-architect",
                "basis": "named-archetype",
                "basis_note": "API variant test fixture",
            },
            "output_modules": [
                {
                    "module_id": "api-spec",
                    "path": "api/{variant}/spec.md",
                    "page_class": "api_contract",
                    "diataxis_quadrant": "reference",
                    "template": "_shared/assets/output-template-api-contract.md",
                    "id_prefix": "API",
                    "obligation": "required",
                    "when": "always",
                },
                {
                    "module_id": "fitness-check",
                    "path": "99-fitness.md",
                    "page_class": "verification",
                    "diataxis_quadrant": "reference",
                    "template": "_shared/assets/output-template-fitness.md",
                    "id_prefix": "FIT",
                    "obligation": "required",
                    "when": "always",
                },
            ],
            "forbidden_slots": [],
            "checklist_gates": [{"gate": "WT-01", "check": "API spec authored"}],
        }
        errors = list(validator.iter_errors(doc))
        self.assertEqual(errors, [], [e.message for e in errors])

    def test_extract_version_variants_from_versioned_api(self) -> None:
        """Extracts version variant values with evidence anchors from versioned_api."""
        result = extract_variants(VERSIONED_API, "version")
        self.assertEqual(result["key"], "version")
        self.assertEqual(result["values"], ["v1", "v2"])
        self.assertFalse(result["assumption"])

        # Anchors should be captured for both v1 and v2
        evidence = result["evidence"]
        self.assertIn("v1", evidence)
        self.assertIn("v2", evidence)

        # v1 anchor points to app/server.py where /v1/books is routed
        v1_files = [a["file"] for a in evidence["v1"]]
        self.assertTrue(any("app/server.py" in f for f in v1_files))

        # v2 anchor points to openapi.yaml (version 2.1.0) and app/server.py
        v2_files = [a["file"] for a in evidence["v2"]]
        self.assertTrue(any("openapi.yaml" in f for f in v2_files))
        self.assertTrue(any("app/server.py" in f for f in v2_files))

        # Check anchor shape
        first_anchor = evidence["v1"][0]
        self.assertIn("file", first_anchor)
        self.assertIn("line_start", first_anchor)
        self.assertIn("line_end", first_anchor)
        self.assertIn("sha256", first_anchor)

    def test_extract_environment_variants(self) -> None:
        """Extracts dev/staging/prod from config names and environments/ directories."""
        workspace = self.tmp_path / "env_proj"
        workspace.mkdir()
        (workspace / "settings.dev.json").write_text("{}", encoding="utf-8")
        (workspace / "config.prod.yaml").write_text("{}", encoding="utf-8")
        env_staging = workspace / "environments" / "staging"
        env_staging.mkdir(parents=True)
        (env_staging / "readme.txt").write_text("staging config", encoding="utf-8")

        result = extract_variants(workspace, "environment")
        self.assertEqual(result["key"], "environment")
        self.assertEqual(result["values"], ["dev", "prod", "staging"])
        self.assertFalse(result["assumption"])
        self.assertIn("dev", result["evidence"])
        self.assertIn("prod", result["evidence"])
        self.assertIn("staging", result["evidence"])

    def test_unknown_variant_key_uses_only_default(self) -> None:
        """S10.9: an unknown key uses only variant_default."""
        result = extract_variants(VERSIONED_API, "region", default="us-east-1")
        self.assertEqual(result["key"], "region")
        self.assertEqual(result["values"], ["us-east-1"])
        self.assertTrue(result["assumption"])
        self.assertEqual(result["evidence"], {})

        # Without default, values is empty
        no_def = extract_variants(VERSIONED_API, "unknown_dim")
        self.assertEqual(no_def["values"], [])
        self.assertFalse(no_def["assumption"])

    def test_none_found_uses_variant_default_and_marks_assumption(self) -> None:
        """When no evidence is found, variant_default is used and marked assumption (S10.9)."""
        empty_ws = self.tmp_path / "empty_ws"
        empty_ws.mkdir()
        result = extract_variants(empty_ws, "version", default="v1")
        self.assertEqual(result["values"], ["v1"])
        self.assertTrue(result["assumption"])

        slots = [
            {"id": "API-SPEC", "path": "api/{variant}/spec.md", "variant_key": "version", "variant_default": "v1"}
        ]
        expanded = expand_variant_slots(slots, {"version": result})
        self.assertEqual(len(expanded), 1)
        self.assertEqual(expanded[0]["path"], "api/v1/spec.md")
        self.assertTrue(expanded[0]["assumption"])
        self.assertEqual(expanded[0]["variant"], "v1")

    def test_expansion_creates_one_folder_per_value(self) -> None:
        """S10.9: Expansion: one folder per value."""
        slots = [
            {
                "id": "API-SPEC",
                "path": "api/{variant}/spec.md",
                "variant_key": "version",
                "variant_default": "v1",
                "page_class": "api_contract",
            }
        ]
        variants_map = {
            "version": {
                "key": "version",
                "values": ["v1", "v2"],
                "evidence": {"v1": [{"file": "f1"}], "v2": [{"file": "f2"}]},
                "assumption": False,
            }
        }
        expanded = expand_variant_slots(slots, variants_map)
        self.assertEqual(len(expanded), 2)
        paths = [s["path"] for s in expanded]
        self.assertEqual(paths, ["api/v1/spec.md", "api/v2/spec.md"])
        self.assertEqual(expanded[0]["variant"], "v1")
        self.assertEqual(expanded[1]["variant"], "v2")
        self.assertNotIn("assumption", expanded[0])

    def test_two_slots_expanding_to_same_path_raises_err_variant_conflict(self) -> None:
        """S10.9: Two slots that expand to the same path -> ERR-VARIANT-CONFLICT."""
        slots = [
            {
                "id": "SLOT-VAR",
                "path": "api/{variant}/spec.md",
                "variant_key": "version",
                "variant_default": "v1",
            },
            {
                "id": "SLOT-STATIC",
                "path": "api/v1/spec.md",
            },
        ]
        variants_map = {
            "version": {"key": "version", "values": ["v1"], "evidence": {}, "assumption": True}
        }
        with self.assertRaises(SchemaError) as ctx:
            expand_variant_slots(slots, variants_map)
        self.assertIn("ERR-VARIANT-CONFLICT", str(ctx.exception))

    def test_materialize_nodes_with_variants_creates_sibling_folders(self) -> None:
        """Stage 2 materialization creates sibling folders for variant values."""
        staging = self.tmp_path / "staging"
        staging.mkdir()
        ws = self.tmp_path / "ws"
        ws.mkdir()

        nodes = [
            {"path": "api/{variant}/spec.md", "variant_key": "version", "page_class": "api_contract"}
        ]
        variants_map = {
            "version": {"values": ["v1", "v2"], "evidence": {}, "assumption": False}
        }
        expanded = expand_variant_nodes(nodes, variants_map=variants_map)
        created, preserved = materialize_nodes(ws, expanded, staging)

        self.assertEqual(sorted(created), ["api/v1/spec.md", "api/v2/spec.md"])
        self.assertEqual(preserved, [])
        self.assertTrue((ws / "api" / "v1" / "spec.md").is_file())
        self.assertTrue((ws / "api" / "v2" / "spec.md").is_file())

    def test_change_loop_adds_sibling_folders_without_moving_existing_ones(self) -> None:
        """S10.9: Change loop: a new value adds sibling pages; existing variant pages keep path and bytes."""
        staging = self.tmp_path / "staging"
        staging.mkdir()
        ws = self.tmp_path / "ws"
        ws.mkdir()

        # Step 1: Materialize v1 and v2
        nodes_round1 = [
            {"path": "api/v1/spec.md", "page_class": "api_contract"},
            {"path": "api/v2/spec.md", "page_class": "api_contract"},
        ]
        created1, preserved1 = materialize_nodes(ws, nodes_round1, staging)
        self.assertEqual(len(created1), 2)

        # Write custom content and record byte hash of v1 and v2
        v1_path = ws / "api" / "v1" / "spec.md"
        v2_path = ws / "api" / "v2" / "spec.md"
        v1_path.write_text("# API v1 Custom Content\n\n*Page Class: api_contract*\n", encoding="utf-8")
        v2_path.write_text("# API v2 Custom Content\n\n*Page Class: api_contract*\n", encoding="utf-8")
        v1_sha = hashlib.sha256(v1_path.read_bytes()).hexdigest()
        v2_sha = hashlib.sha256(v2_path.read_bytes()).hexdigest()

        # Step 2: Change loop adds v3
        nodes_round2 = [
            {"path": "api/v1/spec.md", "page_class": "api_contract"},
            {"path": "api/v2/spec.md", "page_class": "api_contract"},
            {"path": "api/v3/spec.md", "page_class": "api_contract"},
        ]
        created2, preserved2 = materialize_nodes(ws, nodes_round2, staging)

        # v3 was created
        self.assertEqual(created2, ["api/v3/spec.md"])
        self.assertEqual(sorted(preserved2), ["api/v1/spec.md", "api/v2/spec.md"])
        self.assertTrue((ws / "api" / "v3" / "spec.md").is_file())

        # Existing v1 and v2 bytes, links, and content are completely unchanged
        self.assertEqual(hashlib.sha256(v1_path.read_bytes()).hexdigest(), v1_sha)
        self.assertEqual(hashlib.sha256(v2_path.read_bytes()).hexdigest(), v2_sha)
        self.assertIn("API v1 Custom Content", v1_path.read_text(encoding="utf-8"))

    def test_error_catalog_declares_err_variant_conflict(self) -> None:
        """ERR-VARIANT-CONFLICT is registered in contracts/error-catalog.yml."""
        catalog = yaml.safe_load(ERROR_CATALOG.read_text(encoding="utf-8"))
        entry = catalog.get("errors", {}).get("ERR-VARIANT-CONFLICT")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["severity"], "error")
        self.assertFalse(entry["retryable"])
        self.assertIn("recovery", entry)


if __name__ == "__main__":
    unittest.main()
