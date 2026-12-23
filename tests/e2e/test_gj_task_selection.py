"""GJ-TASK-01: Task selection and task pages (DP-TASK, D-23, SPEC_11 S11.3)."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService

QUESTION = "DP-TASK-CLARIFICATION"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


class TestGjTaskSelection(unittest.TestCase):
    sample = "rest_backend"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = materialize(self.sample, Path(self._tmp.name))
        seed_rest_backend_contract(self.project, if_codegraph_absent=True)
        self.contexts = scripted_contexts(next(p for p in load_corpus() if p.id == self.sample))

        # Setup "rest_backend with tasks" containing an undecided task conflict:
        # A custom task declaring duplicate output path with rest-api-design.
        orig_inputs = Stage2TreePlannerService._solver_inputs

        def patched_inputs(svc: Stage2TreePlannerService, *args: Any, **kwargs: Any) -> Any:
            inp = orig_inputs(svc, *args, **kwargs)
            conflicting = {
                "skill_id": "custom-rest-api",
                "kind": "task",
                "group_id": "08-api-design",
                "role": "Alternative REST API Design",
                "triggers": ["requested work is RESTful API Design"],
                "required_outputs": [
                    {
                        "path": "architecture/02-domains/_shared-contracts/02-apis/api-endpoint-catalog.md",
                        "page_class": "overview",
                    }
                ],
                "availability": {"contract": "VALID"},
            }
            outside_task = {
                "skill_id": "outside-tree-demo",
                "kind": "task",
                "group_id": "08-api-design",
                "role": "Synthetic task outside all bands",
                "triggers": ["unused"],
                "required_outputs": [
                    {
                        "path": "architecture/_unmapped_band/orphan.md",
                        "page_class": "overview",
                    }
                ],
                "availability": {"contract": "VALID"},
            }
            tasks_key = "tasks:08-api-design/custom-rest-api"
            outside_key = "tasks:08-api-design/outside-tree-demo"
            skeleton = dict(inp.skeleton or {})
            tasks = {
                **(skeleton.get("tasks") or {}),
                tasks_key: {"outputs": conflicting["required_outputs"]},
                outside_key: {"outputs": outside_task["required_outputs"]},
            }
            catalog = dict(skeleton.get("catalog") or {})
            cat_leaf = {
                "key": tasks_key,
                "id": "custom-rest-api",
                "skill_id": "custom-rest-api",
                "role": conflicting["role"],
                "triggers": conflicting["triggers"],
                "compatible_domain_clusters": [],
            }
            out_leaf = {
                "key": outside_key,
                "id": "outside-tree-demo",
                "skill_id": "outside-tree-demo",
                "role": outside_task["role"],
                "triggers": outside_task["triggers"],
                "compatible_domain_clusters": [],
            }
            families: list[dict[str, Any]] = []
            added = False
            for fam in catalog.get("task_families") or []:
                fam_copy = dict(fam)
                if fam_copy.get("id") == "08-api-design" and not added:
                    fam_copy["leaves"] = [*(fam_copy.get("leaves") or []), cat_leaf, out_leaf]
                    added = True
                families.append(fam_copy)
            if not added:
                families.append({"id": "08-api-design", "leaves": [cat_leaf, out_leaf]})
            skeleton.update({"tasks": tasks, "catalog": {**catalog, "task_families": families}})
            return replace(inp, frames=[*inp.frames, conflicting, outside_task], skeleton=skeleton)

        Stage2TreePlannerService._solver_inputs = patched_inputs  # type: ignore[assignment]
        self.addCleanup(setattr, Stage2TreePlannerService, "_solver_inputs", orig_inputs)

    def preview(self) -> dict[str, Any]:
        return read_json(self.project / ".aaf" / "tree-preview.json")

    def test_gj_task_selection_flow(self) -> None:
        """GJ-TASK-01: clear tasks chosen at rung 1, undecided asked once as multi-select, dropped listed with reasons."""
        driver = HostDriver(
            self.project,
            workers=dict(WORKERS),
            answers={
                "approve_tree": "approve",
                "contexts": self.contexts,
                QUESTION: ["rest-api-design"],
            },
        )
        current = driver.call("architect_run_start", goal="document this project", profile="standard")
        asked_task_decision = False
        for _ in range(30):
            action = current.get("action") or {}
            qid = action.get("question", {}).get("question_id", "")
            if action.get("action") == "ASK_USER" and "DP-TASK" in qid:
                asked_task_decision = True
                self.assertTrue(action["question"].get("select_many", False))
                options = [o["option_id"] for o in action["question"]["options"]]
                self.assertIn("rest-api-design", options)
                self.assertIn("custom-rest-api", options)
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(action)
            current = driver.call("architect_run_step")

        self.assertTrue(asked_task_decision, "Should have asked user for DP-TASK multi-select decision")
        preview = self.preview()
        task_nodes = [n for n in preview.get("nodes", []) if n.get("kind") == "task"]
        self.assertTrue(len(task_nodes) > 0, "Preview should contain planned task pages")
        owners = {n["owner_skill"] for n in task_nodes}

        # Clear task chosen at rung 1 without being asked
        self.assertIn("schema-design", owners)
        # Undecided task selected via DP-TASK
        self.assertIn("rest-api-design", owners)
        # Unchosen conflicting task omitted
        self.assertNotIn("custom-rest-api", owners)

        # Dropped tasks listed with reasons in preview.skipped
        skipped = preview.get("skipped", [])
        reasons_found = {s.get("source"): s.get("reason", "") for s in skipped if isinstance(s, dict)}
        self.assertTrue(any("outside the tree" in r or "not used in 1.0.0" in r for r in reasons_found.values()))
        self.assertTrue(any("incompatible domain" in r for r in reasons_found.values()))
        self.assertEqual(reasons_found.get("custom-rest-api"), "omitted by human")


if __name__ == "__main__":
    unittest.main()
