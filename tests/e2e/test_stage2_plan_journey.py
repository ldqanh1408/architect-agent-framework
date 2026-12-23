"""Stage 2 from frames to a materialized plan through the public MCP tools (tasks M3-02 to M3-06 wiring, tier T2).

The host is scripted (``tests/e2e/host_driver.py``). The plan of each sample project is derived from its frames; an open
DP-05 decision stops the run with a usable question (or a reviewer job), and the run resumes after the answer.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Mapping

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, plan_digest
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver, extract_template_headings
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.e2e.projects import PROJECT_NAMES, materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS, tree_of
from tests.test_user_view import forbidden, user_texts

QUESTION = "DP-05-CLARIFICATION"


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _grounded_quote(project: Path) -> list[dict[str, str]]:
    """Return one verbatim non-empty line from a real non-control file in ``project``."""
    for path in sorted(project.rglob('*')):
        rel = path.relative_to(project).as_posix()
        if not path.is_file() or rel.startswith((".aaf/", "architecture/", ".")):
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip() and any(ch.isalnum() for ch in line):
                return [{"doc_path": rel, "quote": line.strip()}]
    return [{"doc_path": "goal", "quote": "document this project"}]


def reviewer_verdict(choice: str, *, abstain: bool = False):
    """A scripted DP-05 reviewer that picks ``choice`` with one verbatim quote, or abstains."""

    def work(action: Mapping[str, Any], project: Path) -> WorkerResult:
        job_input = action["details"]["input"]
        entry = {
            "question_id": job_input["dp_id"],
            "choice": "abstain" if abstain else choice,
            "confidence": 0.95,
            "probabilities": {choice: 0.95},
            "abstained": abstain,
            "low_confidence": False,
            "evidence_quotes": [] if abstain else _grounded_quote(project),
            "rationale": "scripted reviewer",
        }
        return WorkerResult(
            payload={
                "schema_version": "jev-verdict-contract/v16.4",
                "dp_id": job_input["dp_id"],
                "contract_hash": job_input["contract_hash"],
                "engine_kind": "harness_llm_subagent",
                "model_id": "scripted-reviewer",
                "verdicts": {job_input["dp_id"]: entry},
            }
        )

    return work


Stop = Callable[[Mapping[str, Any]], bool]


class JourneyBase(unittest.TestCase):
    sample = ""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = materialize(self.sample, Path(self._tmp.name))
        self.contexts = scripted_contexts(next(p for p in load_corpus() if p.id == self.sample))

    def driver(self, *, abstain: bool = False, **options: Any) -> HostDriver:
        workers = {**WORKERS, "decide:DP-05": reviewer_verdict("activate_plane", abstain=abstain)}
        answers = {"approve_tree": "approve", "contexts": self.contexts}
        return HostDriver(self.project, workers=workers, answers=answers, **options)

    @staticmethod
    def advance(driver: HostDriver, stop: Stop, response: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Follow the server's envelopes until ``stop`` holds for a response or the host has nothing to do."""
        current = dict(response or driver.call("architect_run_start", goal="document this project", profile="standard"))
        for _ in range(30):
            if stop(current) or driver.respond(current.get("action") or {}) is None:
                return current
            current = driver.call("architect_run_step")
        raise AssertionError(f"no stop after 30 steps; last {current.get('state')}")

    def preview(self) -> dict[str, Any]:
        return read_json(self.project / ".aaf" / "tree-preview.json")

    def frame_nodes(self) -> list[dict[str, Any]]:
        return [n for n in self.preview()["nodes"] if n["source"] == "frame"]


class OpenDecisionJourney(JourneyBase):
    sample = "rest_backend"

    def at_decision(self, driver: HostDriver) -> dict[str, Any]:
        """Run to the start of Stage 1, take away the verification of the Stage 0 decision, run on to Stage 2."""
        response = self.advance(driver, lambda r: r.get("state") == "STAGE1_HARVESTING")
        path = self.project / ".aaf" / "project-passport.json"
        passport = read_json(path)
        passport["decision"] = {**passport["decision"], "verified": False}
        path.write_text(json.dumps(passport, indent=2), encoding="utf-8")
        return self.advance(
            driver,
            lambda r: (
                r.get("state") == "STAGE2_TREE_PROPOSED"
                and r["action"]["action"] == "DISPATCH"
                and r["action"].get("job_id") == "decide:DP-05"
            ),
            response,
        )

    def asked(self, driver: HostDriver) -> dict[str, Any]:
        """The reviewer abstains, so the same decision goes to the person."""
        dispatched = self.at_decision(driver)
        self.assertEqual(driver.run_worker(dispatched["action"])["decision"]["status"], "NEEDS_HUMAN")
        return driver.call("architect_run_step")

    def test_an_unverified_decision_stops_the_run_with_a_usable_question(self) -> None:
        stopped = self.asked(self.driver(abstain=True))
        self.assertEqual((stopped["status"], stopped["state"]), ("AWAITING_USER", "STAGE2_TREE_PROPOSED"))
        question = stopped["action"]["question"]
        self.assertEqual((stopped["action"]["action"], question["question_id"]), ("ASK_USER", QUESTION))
        self.assertEqual([o["option_id"] for o in question["options"]], ["activate_plane", "omit_plane"])
        self.assertFalse(self.preview()["approved"])
        self.assertEqual(self.frame_nodes(), [])

    def test_a_wrong_answer_is_rejected_and_the_answer_resumes_the_run_to_approval(self) -> None:
        driver = self.driver(abstain=True)
        self.asked(driver)
        again = driver.call("architect_run_step")
        self.assertEqual((again["state"], again["action"]["question"]["question_id"]), ("STAGE2_TREE_PROPOSED", QUESTION))
        with self.assertRaises(ToolError) as wrong:  # an option the request does not list never reaches the stage
            driver.reply(QUESTION, "maybe")
        self.assertIn("ERR-INTERACTION-OPTION-UNKNOWN", str(wrong.exception))
        right = driver.reply(QUESTION, "activate_plane")
        self.assertEqual(
            (right["state"], right["action"]["question"]["question_id"]), ("STAGE2_AWAITING_TREE_APPROVAL", "approve_tree")
        )
        self.assertEqual([d["status"] for d in self.preview()["decisions"]], ["DECIDED"])
        self.assertTrue(self.frame_nodes())
        driver.answer(right["action"]["question"])
        approved = self.preview()
        self.assertTrue(approved["approved"])
        answer = approved["approval_answer"]
        self.assertEqual((approved["approval_method"], answer["option_ids"]), ("interaction_answer", ["approve"]))
        self.assertEqual(answer["assurance"], "model_relayed")
        self.assertEqual(approved["approval_request_id"], answer["request_id"])

    def test_a_reviewer_job_is_dispatched_with_a_lease_and_its_verdict_resumes_the_run(self) -> None:
        driver = self.driver()
        action = self.at_decision(driver)["action"]
        self.assertEqual((action["action"], action["job_id"]), ("DISPATCH", "decide:DP-05"))
        self.assertTrue(action["lease"]["signature"])
        self.assertEqual(driver.run_worker(action)["decision"]["status"], "DECIDED")
        resumed = driver.call("architect_run_step")
        self.assertEqual(
            (resumed["state"], resumed["action"]["question"]["question_id"]), ("STAGE2_AWAITING_TREE_APPROVAL", "approve_tree")
        )
        self.assertTrue(self.frame_nodes())


class MaterializeTests:
    def test_the_plan_is_derived_from_frames_and_materializes_once(self) -> None:
        driver = self.driver()
        self.advance(driver, lambda r: r.get("state") == "STAGE3_WAVE_AUTHORING")
        preview = self.preview()
        self.assertTrue(self.frame_nodes(), "the plan must come from the selected frames")
        self.assertTrue(preview["approved"] and preview["inputs"]["skills"])
        server = driver.server
        planner = Stage2TreePlannerService(
            self.project,
            contracts_repo=server.contracts_repo,
            frame_catalog=server.frame_catalog,
            jev_gateway=server.jev_gateway,
        )
        before = tree_of(self.project)
        first = planner.materialize_approved()
        receipt_path = self.project / ".aaf" / "materialization.json"
        receipt = read_json(receipt_path)
        self.assertEqual((first["status"], receipt["plan_digest"]), ("MATERIALIZED", preview["digest"]))
        self.assertTrue(receipt["owned"] and all((self.project / p).is_file() for p in receipt["owned"]))
        settled = tree_of(self.project)
        self.assertNotEqual(before, settled)
        again = planner.materialize_approved()
        self.assertEqual((again["materialized_nodes"], tree_of(self.project)), ([], settled))
        self.assertEqual(read_json(receipt_path), receipt)

    def test_the_slots_without_a_page_class_reach_the_stage3_workers_as_optional_work(self) -> None:
        driver = self.driver()
        stopped = self.advance(driver, lambda r: r.get("state") == "STAGE3_WAVE_AUTHORING")
        job = driver.call("architect_run_step")["action"]["details"]["input"]
        deferred = [
            s["path"] for s in self.preview()["skipped"] if "left to the Stage 3 workers" in s.get("reason", "")
        ]
        self.assertEqual(stopped["state"], "STAGE3_WAVE_AUTHORING")
        self.assertEqual(sorted(d["path"] for d in job["deferred_slots"]), sorted(deferred))
        self.assertTrue(all(d["owner"] and d["reason"] for d in job["deferred_slots"]))
        self.assertTrue(job["pages"] and not set(deferred) & set(job["pages"]))  # optional, never a gate on the pages


def _strings_in(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings_in(v)]
    if isinstance(value, list):
        return [s for item in value for s in _strings_in(item)]
    return []


class PlanPreviewContentTests(JourneyBase):
    sample = "rest_backend"

    def _to_approval(self, driver: HostDriver) -> dict[str, Any]:
        return self.advance(driver, lambda r: r.get("state") == "STAGE2_AWAITING_TREE_APPROVAL")

    def test_rest_backend_preview_contains_every_section(self) -> None:
        driver = self.driver()
        step = self._to_approval(driver)
        preview = self.preview()
        self.assertEqual(preview["schema_version"], "aaf-tree-preview/v1")
        self.assertEqual(len(preview["catalog_digest"]), 64)
        self.assertEqual(preview["digest"], plan_digest(preview))
        self.assertTrue(preview["nodes"])
        self.assertTrue(all(n.get("title") and isinstance(n.get("sections"), list) and "section_count" in n for n in preview["nodes"]))
        self.assertEqual(preview["totals"]["pages"], len(preview["nodes"]))
        self.assertEqual(preview["totals"]["sections"], sum(n["section_count"] for n in preview["nodes"]))
        self.assertGreater(preview["totals"]["sections"], 0)
        for key in ("deferred", "alternatives", "selected_tasks", "dropped_tasks", "variants", "assumptions", "unresolved"):
            self.assertIn(key, preview)
        self.assertTrue(preview["alternatives"], "ranked domain alternatives should appear in preview")
        selected_alts = {a["skill_id"]: a for a in preview["alternatives"] if a.get("selected")}
        passport = read_json(self.project / ".aaf" / "project-passport.json")
        for skill in passport.get("skills") or []:
            if skill.get("role") == "supporting" and skill.get("skill_id") in selected_alts:
                self.assertEqual(selected_alts[skill["skill_id"]]["reason"], "supporting")
        self.assertTrue(preview["selected_tasks"] and all(t["pages"] for t in preview["selected_tasks"]))
        self.assertTrue(preview["dropped_tasks"] and all(t["reason"] for t in preview["dropped_tasks"]))
        dropped_ids = {t["skill_id"] for t in preview["dropped_tasks"]}
        active_domains = {str(s) for s in preview["inputs"]["skills"]}
        selected_tasks = {t["skill_id"] for t in preview["selected_tasks"]}
        self.assertEqual(dropped_ids & active_domains, set(), f"active domains must not be in dropped_tasks: {preview['dropped_tasks']}")
        self.assertEqual(dropped_ids & selected_tasks, set(), f"selected tasks must not be in dropped_tasks: {preview['dropped_tasks']}")
        self.assertEqual(step["action"]["question"]["subject_digest"], preview["digest"])

    def test_changing_input_changes_digest_and_expires_open_approval(self) -> None:
        driver = self.driver()
        step = self._to_approval(driver)
        first_preview = self.preview()
        first_req = step["action"]["question"]
        self.assertEqual(first_req["subject_digest"], first_preview["digest"])

        passport = read_json(self.project / ".aaf" / "project-passport.json")
        planner = Stage2TreePlannerService(
            self.project,
            contracts_repo=driver.server.contracts_repo,
            frame_catalog=driver.server.frame_catalog,
            jev_gateway=driver.server.jev_gateway,
            asset_resolver=driver.server.asset_resolver,
        )
        second = planner.plan_tree(
            run_id=first_preview["run_id"],
            passport=passport,
            candidate_contexts=self.contexts,
            profile="maximal",
        )
        self.assertNotEqual(second.digest, first_preview["digest"])
        interactions = InteractionService(self.project)
        self.assertEqual(interactions.get(first_req["request_id"])["status"], "EXPIRED")
        with self.assertRaises(ToolError) as err:
            driver.call("architect_ask_user", request_id=first_req["request_id"], option_id="approve")
        self.assertIn("ERR-INTERACTION-EXPIRED", str(err.exception))

        reasked = driver.call("architect_run_step")
        fresh_req = reasked["action"]["question"]
        self.assertNotEqual(fresh_req["request_id"], first_req["request_id"])
        self.assertEqual(fresh_req["subject_digest"], second.digest)

    def test_approval_user_view_shows_summary_and_matches_preview_totals(self) -> None:
        driver = self.driver()
        step = self._to_approval(driver)
        passport_path = self.project / ".aaf" / "project-passport.json"
        passport = read_json(passport_path)
        passport["unknowns"] = [
            {"id": "UNK-RETENTION", "subject": "data retention", "question": "Retention period?", "reason": "not in sources", "load_bearing": True, "resolved": False}
        ]
        passport_path.write_text(json.dumps(passport, indent=2), encoding="utf-8")
        planner = Stage2TreePlannerService(
            self.project,
            contracts_repo=driver.server.contracts_repo,
            frame_catalog=driver.server.frame_catalog,
            jev_gateway=driver.server.jev_gateway,
            asset_resolver=driver.server.asset_resolver,
        )
        planner.plan_tree(run_id=self.preview()["run_id"], passport=passport, candidate_contexts=self.contexts, profile="standard")
        step = driver.call("architect_run_step")
        preview = self.preview()
        view = step["user_view"]
        plan = view["plan"]

        self.assertEqual(plan["totals"]["pages"], preview["node_count"])
        self.assertEqual(plan["totals"]["sections"], preview["section_count"])
        self.assertEqual(sum(f["pages"] for f in plan["by_folder"]), preview["node_count"])
        self.assertEqual(sum(f["sections"] for f in plan["by_folder"]), preview["section_count"])
        self.assertTrue(all(f["first_titles"] for f in plan["by_folder"]))
        self.assertEqual(len(plan["deferred"]), len(preview["deferred"]))
        self.assertEqual([u["subject"] for u in plan["unknowns"]], ["data retention"])
        self.assertTrue(plan["decisions_taken"])
        self.assertTrue(all(d.get("decided_by") in ("rule", "Rail A", "Rail B") for d in plan["decisions_taken"]))
        self.assertIn("reject", plan["reject_hint"].lower())
        self.assertIn("reason", plan["reject_hint"].lower())
        for text in user_texts(view):
            self.assertEqual(forbidden(text), [], text)
        for text in _strings_in(plan):
            self.assertEqual(forbidden(text), [], text)

        from architect_framework.application.stages.stage2_preview_summary import build_user_plan_view
        from architect_framework.application.workspace_layout import layout_for

        variant_preview = {
            **preview,
            "variants": {"version": {"values": ["v1", "v2"], "assumption": False}},
            "nodes": [
                *preview["nodes"],
                {"path": "architecture/api/v1/api-spec.md", "page_class": "api_contract", "section_count": 4, "variant": "v1"},
                {"path": "architecture/api/v2/api-spec.md", "page_class": "api_contract", "section_count": 4, "variant": "v2"},
            ],
            "totals": {"pages": preview["node_count"] + 2, "sections": preview["section_count"] + 8},
        }
        vplan = build_user_plan_view(layout_for(self.project), variant_preview, passport)
        self.assertEqual(vplan["variants"], [{"key": "version", "values": ["v1", "v2"], "folders": ["api/v1/", "api/v2/"], "assumption": False}])

    def test_approval_user_view_plan_pages_holds_full_list(self) -> None:
        driver = self.driver()
        step = self._to_approval(driver)
        preview = self.preview()
        pages = step["user_view"]["plan"]["pages"]
        self.assertEqual([p["path"] for p in pages], [n["path"] for n in preview["nodes"]])

    def test_user_root_template_override_governs_preview_and_user_view_sections(self) -> None:
        user_root = Path(__file__).resolve().parents[1] / "fixtures" / "skill-roots" / "full_package_min"
        expected_api_headings = extract_template_headings(user_root / "_shared" / "assets" / "output-template-api-contract.md")
        self.assertNotIn("3. Executable Boilerplate", expected_api_headings)

        prev_env = os.environ.get("AAF_SKILL_ROOTS")
        os.environ["AAF_SKILL_ROOTS"] = str(user_root)
        try:
            driver = self.driver()
            step = self._to_approval(driver)
        finally:
            if prev_env is None:
                os.environ.pop("AAF_SKILL_ROOTS", None)
            else:
                os.environ["AAF_SKILL_ROOTS"] = prev_env

        preview = self.preview()
        api_nodes = [n for n in preview["nodes"] if n.get("owner_skill") == "rest-api-design" and n.get("page_class") == "api_contract"]
        self.assertTrue(api_nodes, "rest-api-design api_contract node must be planned under full_package_min")
        for node in api_nodes:
            self.assertEqual(node["sections"], expected_api_headings)
            self.assertEqual(node["section_count"], len(expected_api_headings))
        self.assertEqual(preview["totals"]["sections"], sum(n["section_count"] for n in preview["nodes"]))
        self.assertEqual(step["user_view"]["plan"]["totals"]["sections"], preview["totals"]["sections"])

        custom_resolver = AssetResolver(self.project, external_package_root=user_root, plugin_root=driver.server.plugin_root)
        runner = StageExecutionService(
            self.project,
            contracts_repo=driver.server.contracts_repo,
            jev_gateway=driver.server.jev_gateway,
            frame_catalog=driver.server.frame_catalog,
            asset_resolver=custom_resolver,
        )
        self.assertIs(runner.stage2_planner().asset_resolver, custom_resolver)


def _case(name: str) -> type[JourneyBase]:
    class Case(MaterializeTests, JourneyBase):
        sample = name

    Case.__name__ = Case.__qualname__ = f"Sample_{name}_Stage2PlanTests"
    return Case


for _name in PROJECT_NAMES:
    globals()[f"Sample_{_name}_Stage2PlanTests"] = _case(_name)

if __name__ == "__main__":
    unittest.main()
