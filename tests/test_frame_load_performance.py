"""Behaviour tests for the frame-load fast path (task M0-06): schema checked once per content, libyaml loader."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import jsonschema
import yaml

from architect_framework.domain.errors import SecurityError
from architect_framework.infrastructure.skills import frame_catalog
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.test_stage0_paid_skill_archetypes import add_domain_leaf, make_plugin_root


class TestFrameLoadFastPath(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.plugin = make_plugin_root(Path(self._tmp.name) / "plugin")
        for index in range(4):
            add_domain_leaf(self.plugin, f"leaf-{index}-architect", [f"trigger {index}"], f"Role {index}")
        frame_catalog._VALIDATORS.clear()
        frame_catalog._DESCRIPTORS.clear()
        frame_catalog._PARSED_YAML.clear()

    def _inspect(self) -> dict:
        return FrameCatalog(self.plugin, self.plugin).inspect_frames()

    def test_each_schema_is_checked_once_not_once_per_descriptor(self) -> None:
        with mock.patch.object(
            jsonschema.Draft202012Validator, "check_schema", wraps=jsonschema.Draft202012Validator.check_schema
        ) as spy:
            report = self._inspect()
        domain = [f for f in report["frames"] if f.get("kind") == "domain"]
        self.assertEqual(len(domain), 4)
        self.assertTrue(all(f["state"] == "valid" for f in domain))
        # 4 leaves x 2 descriptors = 8 validations; the schema set is small and fixed.
        self.assertLessEqual(spy.call_count, 4)

    def test_cached_validator_still_rejects_an_invalid_descriptor(self) -> None:
        self._inspect()  # warm the cache
        leaf = self.plugin / "exported_skills" / "domains" / "99-test-group" / "leaf-0-architect"
        contract = yaml.safe_load((leaf / "skill-contract.yml").read_text(encoding="utf-8"))
        contract["unexpected_top_level_key_for_schema"] = True
        contract.pop("skill")
        (leaf / "skill-contract.yml").write_text(yaml.safe_dump(contract), encoding="utf-8")
        states = {f["skill_id"]: f["state"] for f in self._inspect()["frames"] if f.get("kind") == "domain"}
        self.assertNotEqual(states["leaf-0-architect"], "valid")
        self.assertEqual(states["leaf-1-architect"], "valid")

    def test_changing_the_schema_file_changes_the_verdict_with_no_code_edit(self) -> None:
        self._inspect()
        schema_path = self.plugin / "contracts" / "schemas" / "skill-contract-frame.schema.json"
        if not schema_path.is_file():
            schema_name = next(iter(self._schema_names()))
            schema_path = self.plugin / "contracts" / "schemas" / schema_name
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        schema["required"] = [*schema.get("required", []), "field_that_no_descriptor_has"]
        schema_path.write_text(json.dumps(schema), encoding="utf-8")
        states = [f["state"] for f in self._inspect()["frames"] if f.get("kind") == "domain"]
        self.assertNotIn("valid", states)

    def _schema_names(self) -> list[str]:
        return [frame_catalog.frame_catalog_io.SCHEMA_FILES["skill-contract.yml"]]

    def test_yaml_loader_is_libyaml_when_available_and_parses_identically(self) -> None:
        if not yaml.__with_libyaml__:
            self.skipTest("libyaml not available in this interpreter")
        self.assertIs(frame_catalog.YAML_LOADER, yaml.CSafeLoader)
        sample = self.plugin / "contracts" / "pipeline-fsm.yml"
        text = sample.read_text(encoding="utf-8")
        self.assertEqual(yaml.load(text, Loader=yaml.CSafeLoader), yaml.safe_load(text))

    def test_load_yaml_still_reports_unparseable_files_as_security_error(self) -> None:
        bad = self.plugin / "bad.yml"
        bad.write_text("a: [unclosed", encoding="utf-8")
        with self.assertRaises(SecurityError):
            frame_catalog._load_yaml(bad, "bad")

    def test_reloading_unchanged_frames_does_not_parse_or_validate_again(self) -> None:
        self._inspect()
        with (
            mock.patch.object(frame_catalog.yaml, "load", wraps=frame_catalog.yaml.load) as parse_spy,
            mock.patch.object(
                jsonschema.Draft202012Validator,
                "validate",
                autospec=True,
                side_effect=jsonschema.Draft202012Validator.validate,
            ) as validate_spy,
        ):
            report = self._inspect()
        self.assertTrue(all(f["state"] == "valid" for f in report["frames"] if f.get("kind") == "domain"))
        self.assertEqual(parse_spy.call_count, 0)
        self.assertEqual(validate_spy.call_count, 0)

    def test_editing_one_descriptor_reparses_only_that_frame_and_reflects_the_edit(self) -> None:
        before = {f["skill_id"]: f for f in self._inspect()["frames"] if f.get("kind") == "domain"}
        leaf = self.plugin / "exported_skills" / "domains" / "99-test-group" / "leaf-2-architect"
        contract = yaml.safe_load((leaf / "skill-contract.yml").read_text(encoding="utf-8"))
        contract["role"] = "A role that was edited after the first load"
        (leaf / "skill-contract.yml").write_text(yaml.safe_dump(contract), encoding="utf-8")
        after = {f["skill_id"]: f for f in self._inspect()["frames"] if f.get("kind") == "domain"}
        edited = after["leaf-2-architect"]["descriptors"]["skill-contract.yml"]
        self.assertEqual(edited["parsed"]["role"], "A role that was edited after the first load")
        self.assertNotEqual(edited["sha256"], before["leaf-2-architect"]["descriptors"]["skill-contract.yml"]["sha256"])
        self.assertEqual(
            after["leaf-1-architect"]["descriptors"]["skill-contract.yml"]["sha256"],
            before["leaf-1-architect"]["descriptors"]["skill-contract.yml"]["sha256"],
        )

    def test_discover_slots_inspects_the_frame_tree_once_not_once_per_skill(self) -> None:
        from architect_framework.infrastructure.skills.skill_bridge import SkillBridge

        workspace = Path(self._tmp.name) / "workspace"
        workspace.mkdir()
        bridge = SkillBridge(workspace_root=workspace, plugin_root=self.plugin)
        with mock.patch.object(
            FrameCatalog, "inspect_frames", autospec=True, side_effect=FrameCatalog.inspect_frames
        ) as spy:
            slots = bridge.discover_slots()
        # 4 domain leaves added in setUp + 2 workspace-spine task skills seeded by make_plugin_root.
        self.assertEqual(slots["total_slots"], 6)
        self.assertLessEqual(spy.call_count, 1)
        self.assertEqual({s["state"] for s in slots["slots"].values()}, {"EMPTY_FRAME"})


if __name__ == "__main__":
    unittest.main()
