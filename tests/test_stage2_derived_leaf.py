"""Stage 2 projects validated catalog fields and preserves computed frame values."""

from types import SimpleNamespace
import unittest

from architect_framework.application.stages.stage2_derived_plan import build_derived_frames


class DerivedLeafTests(unittest.TestCase):
    def test_domain_and_task_preserve_contract_fields_and_skeleton_precedence(self):
        domain = "root:cluster/domain"
        task = "root:family/task"
        metadata = {"review_cycle_days": 30, "provenance": {}, "concerns": ["security"]}
        defaults = {**metadata, "wave": "w9", "required_inputs": ["raw"], "required_outputs": []}
        skeleton = {
            "catalog": {
                "domains": [{"leaves": [{**defaults, "key": domain, "cluster_id": "old"}]}],
                "task_families": [{"leaves": [{**defaults, "key": task, "family_id": "old"}]}],
            },
            "domains": {domain: {"wave": "w3", "required_outputs": [{"path": "domain.md"}]}},
            "tasks": {task: {"outputs": [{"path": "task.md"}]}},
            "inputs": {"leaves": {key: {"inputs": ["resolved"]} for key in (domain, task)}},
        }

        frames = build_derived_frames(SimpleNamespace(skeleton=skeleton))
        for name, group, wave in (("domain", "cluster", "w3"), ("task", "family", 0)):
            with self.subTest(name=name):
                frame = frames[name]
                for field, value in metadata.items():
                    self.assertEqual(frame[field], value)
                self.assertEqual(frame["wave"], wave)
                self.assertEqual(frame[group + "_id"], group)
                self.assertEqual(frame["required_inputs"], ["resolved"])
                self.assertEqual(frame["required_outputs"], [{"path": f"{name}.md"}])
