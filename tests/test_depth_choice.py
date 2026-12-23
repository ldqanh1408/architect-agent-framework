"""P06-39: Stage 0 depth choice with dry Stage 2 counts and APPROVAL plan summary (SPEC_03 S03.0, SPEC_18 S18.3, SPEC_06 S06.4)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from architect_framework.application import ports as app_ports
from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.document_language import write_document_language
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.read_models.plan_summary import (
    count_plan_work,
    format_depth_detail,
    format_plan_summary_sentence,
)
from architect_framework.application.stages.stage0_clarification import (
    DEPTH_PROMPT,
    DEPTH_QUESTION_ID,
    depth_question,
)
from architect_framework.application.stages.stage2_dry_solve import dry_solve_all_levels
from architect_framework.application.stages.stage2_solver import LEVELS
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.host_driver import HostDriver
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.test_user_view import forbidden, user_texts


def _tree_snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _arch_files(root: Path) -> list[str]:
    arch = root / "architecture"
    if not arch.exists():
        return []
    return sorted(p.relative_to(root).as_posix() for p in arch.rglob("*") if p.is_file())


class DepthChoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = seed_rest_backend_contract(
            materialize("rest_backend", Path(self._tmp.name) / "rest_backend"),
            if_codegraph_absent=True,
        )
        write_document_language("en", self.project)
        self.contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))

    def _prepare_stage0_ready(self, *, profile: str | None = None) -> tuple[HostDriver, dict[str, Any]]:
        driver = HostDriver(
            self.project,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": self.contexts},
        )
        kwargs: dict[str, Any] = {"goal": "document this project"}
        if profile is not None:
            kwargs["profile"] = profile
        res = driver.call("architect_run_start", **kwargs)
        for _ in range(10):
            if res.get("state") == "STAGE1_HARVESTING":
                break
            action = res.get("action") or {}
            if action.get("action") == "ASK_USER" and (action.get("question") or {}).get("question_id") == "contexts":
                res = driver.reply("contexts", self.contexts)
                continue
            if action.get("action") == "DISPATCH":
                driver.run_worker(action)
                res = driver.call("architect_run_step")
                continue
            break
        return driver, res

    def test_dry_solve_writes_zero_files(self) -> None:
        driver, _ = self._prepare_stage0_ready(profile="standard")
        passport = json.loads((self.project / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        contexts = [c.strip() for c in self.contexts.split(",") if c.strip()]
        before = _tree_snapshot(self.project)
        counts = dry_solve_all_levels(
            self.project,
            passport=passport,
            contexts=contexts,
            contracts_repo=driver.server.contracts_repo,
            frame_catalog=driver.server.frame_catalog,
            harness_id=driver.server.active_harness_id,
        )
        after = _tree_snapshot(self.project)
        self.assertEqual(after, before, "dry Stage 2 solve must write zero files anywhere in the workspace")
        self.assertEqual(_arch_files(self.project), [])
        self.assertEqual(tuple(counts.keys()), LEVELS)
        for level in LEVELS:
            self.assertGreater(counts[level]["pages"], 0, level)
            self.assertGreater(counts[level]["jobs"], 0, level)
            self.assertGreater(counts[level]["waves"], 0, level)

    def test_dry_solve_counts_match_real_stage2_plan_for_every_level(self) -> None:
        driver, res = self._prepare_stage0_ready(profile="standard")
        self.assertEqual(res["state"], "STAGE1_HARVESTING")
        passport = json.loads((self.project / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        contexts = [c.strip() for c in self.contexts.split(",") if c.strip()]

        dry = dry_solve_all_levels(
            self.project,
            passport=passport,
            contexts=contexts,
            contracts_repo=driver.server.contracts_repo,
            frame_catalog=driver.server.frame_catalog,
            harness_id=driver.server.active_harness_id,
        )

        # Advance through Stage 1 (including audit) so real Stage 2 runs against the real harvested ledger.
        current = driver.call("architect_run_step")
        for _ in range(10):
            if current.get("state") == "STAGE2_TREE_PROPOSED":
                break
            driver.respond(current.get("action") or {})
            current = driver.call("architect_run_step")
        self.assertEqual(current.get("state"), "STAGE2_TREE_PROPOSED")

        planner = driver.server.stage_execution.stage2_planner()
        wave_svc = Stage3WaveAuthoringService(
            self.project,
            contracts_repo=driver.server.contracts_repo,
            asset_resolver=driver.server.asset_resolver,
            frame_catalog=driver.server.frame_catalog,
            harness_id=driver.server.active_harness_id,
        )
        page_series: list[int] = []
        for level in LEVELS:
            preview = planner.plan_tree(
                run_id=driver.server.fsm.ensure_run_id(),
                passport=passport,
                candidate_contexts=contexts,
                profile=level,
            )
            data = preview.to_dict()
            batches = wave_svc.coordinate_wave_batches(run_id=driver.server.fsm.ensure_run_id())
            non_empty_batches = [b for b in batches if b.get("pages")]
            stage3_jobs = sum(int(b.get("page_count") or len(b.get("pages") or ())) for b in non_empty_batches)
            stage3_waves = len(non_empty_batches)

            self.assertEqual(dry[level]["pages"], len(data["nodes"]), f"pages mismatch at {level}")
            self.assertEqual(dry[level]["pages"], data["totals"]["pages"], f"totals.pages mismatch at {level}")
            self.assertEqual(dry[level]["jobs"], data["totals"]["jobs"], f"totals.jobs mismatch at {level}")
            self.assertEqual(dry[level]["jobs"], stage3_jobs, f"Stage 3 jobs mismatch at {level}")
            self.assertEqual(dry[level]["waves"], data["totals"]["waves"], f"totals.waves mismatch at {level}")
            self.assertEqual(dry[level]["waves"], stage3_waves, f"Stage 3 waves mismatch at {level}")
            page_series.append(dry[level]["pages"])

        self.assertEqual(page_series, sorted(page_series), f"expected monotonic pages across {LEVELS}: {page_series}")
        self.assertLess(page_series[0], page_series[-1])
        self.assertEqual(_arch_files(self.project), [])

    def test_depth_question_shape_and_selection_validation(self) -> None:
        sample_counts = {
            lvl: {"level": lvl, "pages": 10 + i * 5, "jobs": 10 + i * 5, "waves": 2 + i}
            for i, lvl in enumerate(LEVELS)
        }
        q = depth_question(sample_counts)
        self.assertEqual(q.id, DEPTH_QUESTION_ID)
        self.assertEqual(q.prompt, DEPTH_PROMPT)
        self.assertEqual(q.prompt, "How deep should the documents go?")
        self.assertEqual([o["option_id"] for o in q.options or ()], list(LEVELS))
        for i, opt in enumerate(q.options or ()):
            expected_detail = format_depth_detail(10 + i * 5, 10 + i * 5)
            self.assertEqual(opt["detail"], expected_detail)
            self.assertEqual(forbidden(opt["label"]), [])
            self.assertEqual(forbidden(opt["detail"]), [])
        self.assertEqual(forbidden(q.prompt), [])

        interactions = InteractionService(self.project)
        req = interactions.raise_for_question(
            q.to_dict(),
            run_id="run-depth-01",
            workspace_id="ws-depth-01",
            state_version=2,
        )
        self.assertEqual(req["type"], "SELECTION")
        self.assertEqual(req["question_id"], DEPTH_QUESTION_ID)
        self.assertFalse(req["select_many"])
        self.assertFalse(req["allow_text"])
        self.assertEqual([o["option_id"] for o in req["options"]], list(LEVELS))

        with self.assertRaises(PipelineError) as bad_opt:
            interactions.answer(req["request_id"], option_ids=["ultra"])
        self.assertEqual(bad_opt.exception.code, "ERR-INTERACTION-OPTION-UNKNOWN")

        with self.assertRaises(PipelineError) as bad_text:
            interactions.answer(req["request_id"], text="minimal")
        self.assertEqual(bad_text.exception.code, "ERR-INTERACTION-TEXT-NOT-ALLOWED")

        accepted = interactions.answer(req["request_id"], option_ids=["minimal"])
        self.assertEqual(accepted["answer"]["option_ids"], ["minimal"])

    def test_explicit_profile_skips_depth_selection(self) -> None:
        driver, res = self._prepare_stage0_ready(profile="minimal")
        self.assertEqual(res["state"], "STAGE1_HARVESTING")
        requests = list(InteractionService(self.project)._views().values())
        self.assertNotIn(DEPTH_QUESTION_ID, {r["question_id"] for r in requests})

        current = driver.call("architect_run_step")
        for _ in range(15):
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(current.get("action") or {})
            current = driver.call("architect_run_step")
        self.assertEqual(current.get("state"), "STAGE2_AWAITING_TREE_APPROVAL")
        preview = json.loads((self.project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertEqual(preview["profile"], "minimal")
        self.assertEqual(_arch_files(self.project), [])

    def test_plan_summary_includes_pages_jobs_and_waves_without_internal_names(self) -> None:
        driver, _ = self._prepare_stage0_ready(profile="seed")
        current = driver.call("architect_run_step")
        for _ in range(15):
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(current.get("action") or {})
            current = driver.call("architect_run_step")
        self.assertEqual(current.get("state"), "STAGE2_AWAITING_TREE_APPROVAL")
        preview = json.loads((self.project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        pinned = pinned_digest(self.project)
        derived = driver.server.frame_catalog.derived(run={"catalog_digest": pinned}) if pinned else driver.server.frame_catalog.derived()
        counts = count_plan_work(
            preview["nodes"],
            preview.get("skipped") or (),
            derived=derived,
            contracts_repo=driver.server.contracts_repo,
            workspace_root=self.project,
            harness_id=driver.server.active_harness_id,
        )
        view = current["user_view"]
        plan = view["plan"]
        self.assertEqual(plan["totals"]["pages"], counts["pages"])
        self.assertEqual(plan["totals"]["jobs"], counts["jobs"])
        self.assertEqual(plan["totals"]["waves"], counts["waves"])
        sentence = format_plan_summary_sentence(plan)
        self.assertIn(f"{counts['pages']} ", sentence)
        self.assertIn(f"{counts['jobs']} ", sentence)
        self.assertIn(f"{counts['waves']} ", sentence)
        self.assertTrue(re.search(r"\bpages?\b", sentence))
        self.assertTrue(re.search(r"\bjobs?\b", sentence))
        self.assertTrue(re.search(r"\bwaves?\b", sentence))
        self.assertIn(sentence, view["progress"])
        for text in user_texts(view):
            self.assertEqual(forbidden(text), [], text)

    def test_plan_summary_resolves_harness_profile_and_fails_on_corrupt_json(self) -> None:
        plugin_root = Path(__file__).resolve().parents[1]
        repo = ContractRepository(plugin_root)
        registry = HarnessRegistry(plugin_root, self.project)
        app_ports.bind_ports(contract_repo=repo, harness_registry=registry)
        nodes = [
            {"path": f"architecture/02-domains/core/page-{i}.md", "page_class": "overview", "wave": 2, "owner_skill": "solution-architect"}
            for i in range(10)
        ]
        hp = layout_for(self.project).path("harness_profile")
        hp.parent.mkdir(parents=True, exist_ok=True)
        hp.write_text(json.dumps({"schema_version": "aaf-harness-profile/v1", "harness": "claude"}), encoding="utf-8")

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE_", "DSH_"))}
        with patch.dict("os.environ", clean_env, clear=True):
            profile_counts = count_plan_work(
                nodes, derived={"skeleton": {}, "catalog": {}}, contracts_repo=repo, workspace_root=self.project, harness_id=None
            )
            claude_counts = count_plan_work(
                nodes, derived={"skeleton": {}, "catalog": {}}, contracts_repo=repo, workspace_root=self.project, harness_id="claude"
            )
            generic_counts = count_plan_work(
                nodes, derived={"skeleton": {}, "catalog": {}}, contracts_repo=repo, workspace_root=self.project, harness_id="generic"
            )
        self.assertEqual(profile_counts, claude_counts)
        self.assertEqual(profile_counts["waves"], 3)
        self.assertEqual(generic_counts["waves"], 10)

        with patch(
            "architect_framework.application.read_models.plan_summary.harness_descriptor",
            side_effect=SchemaError("ERR-HARNESS-AMBIGUOUS", "ambiguous"),
        ):
            ambiguous_counts = count_plan_work(
                nodes, derived={"skeleton": {}, "catalog": {}}, contracts_repo=repo, workspace_root=self.project, harness_id=None
            )
        self.assertEqual(ambiguous_counts["waves"], 10)

        hp.write_text("{not valid json", encoding="utf-8")
        with self.assertRaises(ValueError):
            count_plan_work(
                nodes, derived={"skeleton": {}, "catalog": {}}, contracts_repo=repo, workspace_root=self.project, harness_id=None
            )

    def test_dry_solve_resolves_per_slot_variant_defaults_without_collision(self) -> None:
        class _FakeCatalog:
            def derived(self, run: Any = None) -> dict[str, Any]:
                return {
                    "catalog_digest": "d" * 64,
                    "catalog": {},
                    "skeleton": {
                        "levels": list(LEVELS),
                        "global": {
                            "bands": [
                                {
                                    "id": "00-plan",
                                    "slots": [
                                        {
                                            "id": "env-prod",
                                            "path": "00-plan/env-{variant}.md",
                                            "page_class": "overview",
                                            "band": "00-plan",
                                            "from_level": "seed",
                                            "wave": "w1",
                                            "owner": "solution-architect",
                                            "variant_key": "env",
                                            "variant_default": "prod",
                                        },
                                        {
                                            "id": "env-staging",
                                            "path": "00-plan/env-{variant}.md",
                                            "page_class": "overview",
                                            "band": "00-plan",
                                            "from_level": "seed",
                                            "wave": "w1",
                                            "owner": "solution-architect",
                                            "variant_key": "env",
                                            "variant_default": "staging",
                                        },
                                    ],
                                }
                            ]
                        },
                        "domains": {},
                        "tasks": {},
                    },
                }

            def frame_projection(self) -> dict[str, Any]:
                return {"frames": []}

        plugin_root = Path(__file__).resolve().parents[1]
        repo = ContractRepository(plugin_root)
        before = _tree_snapshot(self.project)
        counts = dry_solve_all_levels(
            self.project,
            passport={"skills": []},
            contexts=["core"],
            contracts_repo=repo,
            frame_catalog=_FakeCatalog(),
            harness_id="claude",
            levels=("seed",),
        )
        self.assertEqual(_tree_snapshot(self.project), before)
        self.assertEqual(counts["seed"]["pages"], 2)


if __name__ == "__main__":
    unittest.main()
