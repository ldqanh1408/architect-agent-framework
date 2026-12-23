"""Compatibility and trust boundaries for the packaged agent skills schemas."""

import json
from pathlib import Path
import tempfile
import unittest

from architect_framework.domain.errors import SecurityError
from architect_framework.infrastructure.skills import frame_catalog_io as io


class SkillSchemaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.frame = self.root / "tasks" / "family" / "leaf"
        self.frame.mkdir(parents=True)
        self.loader = io.FrameDescriptorLoader(self.frame, Path(__file__).resolve().parents[1])
        self.schema = self.root / "_shared" / "schemas" / "skill-contract.schema.json"
        self.schema.parent.mkdir(parents=True)
        self.schema.write_bytes(Path(io.__file__).with_name(self.schema.name).read_bytes())

    def test_untrusted_schema_cannot_replace_the_validator(self):
        name, trusted = self.loader._schema_bytes(io.CONTRACT_FILE)
        self.assertEqual(name, self.schema.name)
        self.assertEqual(trusted, self.schema.read_bytes())
        self.schema.write_text("{}", encoding="utf-8")
        name, trusted = self.loader._schema_bytes(io.CONTRACT_FILE)
        self.assertEqual(name, io.SCHEMA_FILES[io.CONTRACT_FILE])
        self.assertTrue(json.loads(trusted))

    def test_only_base_policy_is_projected(self):
        schema = json.loads(self.schema.read_bytes())
        base = {"base_anti_triggers": ["A", "B"], "profile_packs": ["base-only"]}
        leaf = {"anti_triggers": ["B", "C"], "review_cycle_days": 30, "unknown": True}
        merged = io._merge_skill_contract(base, leaf, schema)
        self.assertEqual(merged["anti_triggers"], ["A", "B", "C"])
        self.assertNotIn("profile_packs", merged)
        self.assertEqual(merged["review_cycle_days"], 30)
        self.assertIn("unknown", merged)
        self.assertEqual(base["base_anti_triggers"], ["A", "B"])
        self.assertEqual(leaf["anti_triggers"], ["B", "C"])

    def test_invalid_leaf_is_rejected_after_merge(self):
        base = self.root / "_shared" / "contracts" / "base-skill-contract.yml"
        base.parent.mkdir()
        base.write_text("{}", encoding="utf-8")
        leaf = {"schema_version": "2026.11", "contract_version": "2.2", "unexpected_leaf_key": True}
        (self.frame / io.CONTRACT_FILE).write_text(json.dumps(leaf), encoding="utf-8")
        with self.assertRaisesRegex(SecurityError, "unexpected_leaf_key"):
            self.loader.load_descriptors()
