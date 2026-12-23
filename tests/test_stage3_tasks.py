"""Stage 3 task graph and waves, task envelopes and the write boundary, host dispatch strategies (tasks M4-02..M4-04)."""

from __future__ import annotations

import ast
import json
import random
import tempfile
import unittest
from pathlib import Path

import yaml

import architect_framework  # noqa: F401  (binds the contract repository)
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.dispatch_strategy import harness_descriptor, render_dispatch, run_scripted
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.stages.stage3_envelope import assemble_envelope, out_of_scope, snapshot
from architect_framework.application.stages.stage3_graph import build_task_graph, plan_waves
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

ROOT = Path(__file__).resolve().parent.parent
RULES = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))["dispatch"]["wave"][
    "task_graph"
]


def page(
    path: str, kind: str = "spec", context: str = "", source: str = "frame", owner: str = "skill-a"
) -> dict[str, str]:
    return {
        "path": path,
        "kind": kind,
        "context": context,
        "source": source,
        "owner_skill": owner,
        "page_class": "overview",
    }


def plan() -> list[dict[str, str]]:
    return [
        page("architecture/index.md", "overview", "", "skeleton"),
        page("architecture/risks.md", "spec", "", "skeleton"),
        page("architecture/orders/overview.md", "overview", "orders"),
        page("architecture/orders/api.md", "spec", "orders"),
        page("architecture/orders/data.md", "spec", "orders"),
        page("architecture/billing/overview.md", "overview", "billing"),
        page("architecture/billing/api.md", "spec", "billing"),
    ]


class TaskGraphTests(unittest.TestCase):
    def graph(self, pages: list[dict[str, str]] | None = None, deferred: list[dict[str, str]] | None = None):
        return {t.task_id: t for t in build_task_graph(pages or plan(), deferred or [], RULES)}

    def test_a_page_follows_the_prerequisite_pages_of_its_context_and_of_the_whole_plan(self) -> None:
        g = self.graph()
        self.assertEqual(g["architecture/index.md"].depends_on, ())
        self.assertEqual(g["architecture/risks.md"].depends_on, ("architecture/index.md",))
        self.assertEqual(g["architecture/orders/overview.md"].depends_on, ("architecture/index.md",))
        self.assertEqual(
            g["architecture/orders/api.md"].depends_on, ("architecture/index.md", "architecture/orders/overview.md")
        )
        self.assertNotIn("architecture/billing/overview.md", g["architecture/orders/api.md"].depends_on)

    def test_levels_are_the_longest_dependency_chain(self) -> None:
        g = self.graph()
        self.assertEqual(
            [
                g[p].level
                for p in ("architecture/index.md", "architecture/orders/overview.md", "architecture/orders/api.md")
            ],
            [0, 1, 2],
        )

    def test_the_waves_come_out_the_same_for_any_order_of_the_plan(self) -> None:
        shuffled = plan()
        random.Random(7).shuffle(shuffled)
        self.assertEqual(
            plan_waves(build_task_graph(plan(), [], RULES), 2, RULES),
            plan_waves(build_task_graph(shuffled, [], RULES), 2, RULES),
        )

    def test_no_batch_is_larger_than_the_concurrency_limit_and_every_dependency_comes_first(self) -> None:
        for limit in (1, 2, 3, 8):
            batches = plan_waves(build_task_graph(plan(), [], RULES), limit, RULES)
            self.assertTrue(all(b["page_count"] <= limit for b in batches), limit)
            self.assertEqual(sum(b["page_count"] for b in batches), len(plan()))
            done: set[str] = set()
            for batch in batches:
                for p in batch["pages"]:
                    self.assertLessEqual(set(p["depends_on"]), done, (limit, p["path"]))
                done |= {p["path"] for p in batch["pages"]}

    def test_the_limit_alone_changes_the_batches(self) -> None:
        graph = build_task_graph(plan(), [], RULES)
        self.assertEqual(len(plan_waves(graph, 1, RULES)), 7)
        self.assertLess(len(plan_waves(graph, 8, RULES)), 7)

    def test_a_limit_below_one_is_refused(self) -> None:
        with self.assertRaises(SchemaError):
            plan_waves(build_task_graph(plan(), [], RULES), 0, RULES)

    def test_an_empty_plan_gives_one_empty_wave(self) -> None:
        self.assertEqual(plan_waves([], 4, RULES)[0]["pages"], [])

    def test_a_page_twice_in_the_plan_is_refused(self) -> None:
        with self.assertRaises(SchemaError):
            build_task_graph([page("a.md"), page("a.md")], [], RULES)

    def test_a_deferred_slot_is_optional_and_waits_for_the_pages_of_its_owner(self) -> None:
        slot = {
            "path": "architecture/orders/source-map.yml",
            "owner": "skill-a",
            "reason": "left to the Stage 3 workers",
        }
        g = self.graph(deferred=[slot])
        task = g["architecture/orders/source-map.yml"]
        self.assertFalse(task.gating)
        self.assertEqual(
            set(task.depends_on),
            {"architecture/orders/overview.md", "architecture/orders/api.md", "architecture/orders/data.md"},
        )
        batches = plan_waves(g.values(), 4, RULES)
        self.assertNotIn(slot["path"], [p["path"] for b in batches for p in b["pages"]])

    def test_the_service_takes_the_limit_from_the_harness_descriptor(self) -> None:
        for harness, limit in (("claude", None), ("generic", 1)):
            with tempfile.TemporaryDirectory() as tmp:
                aaf = Path(tmp) / ".aaf"
                aaf.mkdir()
                (aaf / "tree-preview.json").write_text(json.dumps({"nodes": plan()}), encoding="utf-8")
                service = Stage3WaveAuthoringService(tmp, frame_catalog=FrameCatalog(tmp, plugin_root=ROOT), harness_id=harness)
                batches = service.coordinate_wave_batches()
            self.assertEqual(service.max_parallel, limit)
            if limit is not None:
                self.assertTrue(all(b["page_count"] <= limit for b in batches))
            self.assertEqual(len(batches) > 5, limit == 1)

    def test_no_wave_size_or_job_format_is_spelled_in_the_code(self) -> None:
        for rel in (
            "application/stages/stage3_wave.py",
            "application/stages/stage3_graph.py",
            "application/stages/stage2_tree.py",
        ):
            tree = ast.parse((ROOT / "architect_framework" / rel).read_text(encoding="utf-8"))
            text = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            self.assertFalse({s for s in text if s.startswith(("wave--", "batch_size"))}, rel)
            names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            self.assertNotIn("batch_size", names, rel)

    def test_the_rules_come_from_the_contract_and_a_missing_rule_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(DispatchPlan(layout_for(tmp)).task_rules("wave")["task_graph"], RULES)
            with self.assertRaises(SchemaError):
                DispatchPlan(layout_for(tmp)).task_rules("probe")


class EnvelopeTests(unittest.TestCase):
    CLAUSES = [
        {
            "clause_id": "FR-1",
            "context_slug": "orders",
            "summary": "Orders must be paid",
            "source_unit_ids": ["u1"],
            "anchors": ["x"],
        },
        {"clause_id": "FR-2", "context_slug": "billing", "summary": "Invoices are monthly", "source_unit_ids": ["u2"]},
    ]

    def envelope(self, node: dict[str, str], budget: int = 8000, contract: str | None = "owns: orders"):
        return assemble_envelope(
            job_id="j",
            node=node,
            template_identity="t.md",
            write_scopes=["architecture/orders/api.md"],
            clauses=self.CLAUSES,
            frame_contract=contract,
            budget=budget,
        )

    def test_a_page_carries_its_own_context_its_frame_contract_its_template_and_its_scope(self) -> None:
        env = self.envelope(page("architecture/orders/api.md", context="orders"))
        self.assertEqual([c["clause_id"] for c in env["sources"]], ["FR-1"])
        self.assertNotIn("anchors", env["sources"][0])
        self.assertEqual(env["frame_contract"], "owns: orders")
        self.assertEqual(env["template"]["identity"], "t.md")
        self.assertEqual(env["write_scopes"], ["architecture/orders/api.md"])

    def test_the_envelope_never_exceeds_the_token_budget(self) -> None:
        global_clauses = [
            {"clause_id": "GLB-1", "context_slug": "", "summary": "Global rule one", "source_unit_ids": ["u1"]},
            {"clause_id": "GLB-2", "context_slug": "", "summary": "Global rule two", "source_unit_ids": ["u2"]},
        ]
        env = assemble_envelope(
            job_id="j",
            node=page("architecture/index.md"),
            template_identity="t.md",
            write_scopes=["architecture/index.md"],
            clauses=global_clauses,
            frame_contract="owns: global",
            budget=30,
        )
        self.assertLessEqual(env["tokens"], 30)
        self.assertEqual(len(env["sources"]) + env["omitted_sources"], 2)
        self.assertGreater(env["omitted_sources"], 0)

    def test_a_frame_contract_that_does_not_fit_is_left_out_whole(self) -> None:
        env = self.envelope(page("architecture/orders/api.md", context="orders"), budget=4, contract="x" * 400)
        self.assertIsNone(env["frame_contract"])

    def test_prepare_wave_writes_an_envelope_beside_each_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = layout_for(tmp).path("canonical_ledger")
            ledger.parent.mkdir(parents=True, exist_ok=True)
            ledger.write_text(json.dumps({"normative_clauses": self.CLAUSES}), encoding="utf-8")
            service = Stage3WaveAuthoringService(
                tmp,
                lease_mgr=LeaseManager(KeyProvider.get_run_key()),
                frame_catalog=FrameCatalog(tmp, plugin_root=ROOT),
                max_parallel=2,
            )
            service.resolve_template_identity = lambda *a, **kw: "t.md"  # type: ignore[assignment]
            jobs = service.prepare_wave("run", "batch_0", [page("architecture/orders/api.md", context="orders", owner="system-architect-agent")])
            env = json.loads(
                (Path(tmp) / ".aaf" / "jobs" / jobs[0].job_id / "task_envelope.json").read_text(encoding="utf-8")
            )
        self.assertEqual(env["job_id"], jobs[0].job_id)
        self.assertEqual([c["clause_id"] for c in env["sources"]], ["FR-1"])
        self.assertEqual(env["write_scopes"], jobs[0].write_scopes)
        self.assertEqual(jobs[0].job_id, "wave--batch_0--job-00")


class WriteBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "architecture").mkdir()
        (self.root / "architecture" / "keep.md").write_text("keep", encoding="utf-8")
        (self.root / ".git").mkdir()

    def test_writes_inside_the_scope_pass_and_writes_outside_are_named(self) -> None:
        before = snapshot(self.root, RULES["audit_ignore"])
        (self.root / "architecture" / "a.md").write_text("page", encoding="utf-8")
        (self.root / ".git" / "HEAD").write_text("x", encoding="utf-8")
        self.assertEqual(out_of_scope(self.root, before, ["architecture/a.md"], RULES["audit_ignore"]), [])
        (self.root / "architecture" / "b.md").write_text("stray", encoding="utf-8")
        (self.root / "elsewhere.txt").write_text("stray", encoding="utf-8")
        (self.root / "architecture" / "keep.md").unlink()
        self.assertEqual(
            out_of_scope(self.root, before, ["architecture/a.md"], RULES["audit_ignore"]),
            ["architecture/b.md", "architecture/keep.md", "elsewhere.txt"],
        )

    def test_the_service_refuses_the_completion_of_a_wave_that_wrote_outside_its_scopes(self) -> None:
        service = Stage3WaveAuthoringService(
            self.root,
            lease_mgr=LeaseManager(KeyProvider.get_run_key()),
            frame_catalog=FrameCatalog(self.root, plugin_root=ROOT),
            max_parallel=2,
        )
        service.resolve_template_identity = lambda *a, **kw: "t.md"  # type: ignore[assignment]
        jobs = service.prepare_wave("run", "batch_0", [page("architecture/a.md", owner="system-architect-agent"), page("architecture/b.md", owner="system-architect-agent")])
        before = service.snapshot_workspace()
        (self.root / "architecture" / "a.md").write_text("page", encoding="utf-8")
        (self.root / "architecture" / "b.md").write_text("page", encoding="utf-8")
        service.audit_write_scopes(jobs, before)  # every write is a leased page
        (self.root / "sdd-workspace.yml").write_text("hijacked", encoding="utf-8")
        with self.assertRaises(SecurityError) as ctx:
            service.audit_write_scopes(jobs, before)
        self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertIn("sdd-workspace.yml", str(ctx.exception))


class DispatchStrategyTests(unittest.TestCase):
    JOBS = [{"job_id": f"j{i}", "label": f"j{i}", "prompt": f"do {i}"} for i in range(6)]

    def plan(self, harness: str):
        chosen, descriptor = harness_descriptor(harness)
        return render_dispatch(chosen, descriptor, self.JOBS), descriptor

    def test_claude_code_gets_one_task_call_per_job_in_groups_of_its_limit(self) -> None:
        plan, descriptor = self.plan("claude")
        self.assertEqual((plan.tool, plan.max_parallel), ("Task", descriptor["dispatch_strategy"]["max_parallel"]))
        self.assertEqual(len(plan.args["calls"]), 6)
        self.assertEqual(
            plan.args["calls"][2], {"subagent_type": "general-purpose", "description": "j2", "prompt": "do 2"}
        )
        seen: list[tuple[str, str]] = []
        results = run_scripted(plan, lambda tool, args: seen.append((tool, args["prompt"])) or args["prompt"])
        self.assertEqual(seen, [("Task", f"do {i}") for i in range(6)])
        self.assertEqual(results, [f"do {i}" for i in range(6)])

    def test_dsh_gets_one_workflow_call_that_carries_every_job(self) -> None:
        plan, descriptor = self.plan("dsh")
        self.assertEqual(plan.tool, "workflow")
        self.assertEqual(plan.args["args"]["batches"], [{"id": f"j{i}", "p": f"do {i}"} for i in range(6)])
        self.assertEqual(plan.script, descriptor["dispatch_strategy"]["script_template"])
        self.assertIn("parallel(", plan.args["code"])
        calls: list[tuple[str, dict]] = []
        run_scripted(plan, lambda tool, args: calls.append((tool, args)))
        self.assertEqual([c[0] for c in calls], ["workflow"])

    def test_the_strategy_follows_the_call_shape_of_the_descriptor_not_the_host_name(self) -> None:
        _, descriptor = harness_descriptor("dsh")
        as_claude = {
            **descriptor,
            "dispatch_strategy": {
                **descriptor["dispatch_strategy"],
                "call_shape": "per_job",
                "call_args": {"prompt": "{prompt}"},
            },
        }
        self.assertEqual(len(render_dispatch("dsh", as_claude, self.JOBS).args["calls"]), 6)
        with self.assertRaises(SchemaError):
            render_dispatch("dsh", {**descriptor, "dispatch_strategy": {"call_shape": "carrier_pigeon"}}, self.JOBS)

    def test_the_limit_is_the_descriptors_and_must_be_positive(self) -> None:
        _, descriptor = harness_descriptor("claude")
        bad = {**descriptor, "dispatch_strategy": {**descriptor["dispatch_strategy"], "max_parallel": 0}}
        with self.assertRaises(SchemaError):
            render_dispatch("claude", bad, self.JOBS)

    def test_the_stage_hands_the_host_its_calls_for_the_jobs_it_prepared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = Stage3WaveAuthoringService(
                tmp,
                harness_id="claude",
                lease_mgr=LeaseManager(KeyProvider.get_run_key()),
                frame_catalog=FrameCatalog(tmp, plugin_root=ROOT),
            )
            service.resolve_template_identity = lambda *a, **kw: "t.md"  # type: ignore[assignment]
            jobs = service.prepare_wave("run", "batch_0", [page("architecture/a.md", owner="system-architect-agent"), page("architecture/b.md", owner="system-architect-agent")])
            host = service.host_dispatch(jobs, "Author the page.")
        self.assertEqual(host["tool"], "Task")
        self.assertEqual([c["description"] for c in host["args"]["calls"]], [j.job_id for j in jobs])
        self.assertIn("task_envelope.json", host["args"]["calls"][0]["prompt"])

    def test_no_host_tool_or_name_is_spelled_in_the_strategy_code(self) -> None:
        tree = ast.parse(
            (ROOT / "architect_framework" / "application" / "dispatch_strategy.py").read_text(encoding="utf-8")
        )
        text = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertFalse(text & {"Task", "workflow", "spawn_agent", "claude", "dsh", "general-purpose"})


class Stage3WaveTemplateResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)

    def test_derivation_failure_raises_catalog_derivation_failed(self) -> None:
        """AC3/AC5: A derivation failure in _get_derived or resolve_template_identity raises SchemaError ERR-CATALOG-DERIVATION-FAILED."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import SchemaError

        mock_catalog = MagicMock()
        mock_catalog.derived.side_effect = RuntimeError("derivation crash")

        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog)

        with self.assertRaises(SchemaError) as ctx1:
            service._get_derived()
        self.assertEqual(ctx1.exception.code, "ERR-CATALOG-DERIVATION-FAILED")

        service_fresh = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog)
        with self.assertRaises(SchemaError) as ctx2:
            service_fresh.resolve_template_identity("overview", leaf_skill_id="business-architect")
        self.assertEqual(ctx2.exception.code, "ERR-CATALOG-DERIVATION-FAILED")

        # AC2: Port error propagation in __init__ when asset_resolver port is not configured
        from unittest.mock import patch
        with patch("architect_framework.application.ports.get_asset_resolver", side_effect=RuntimeError("resolver unconfigured")):
            with self.assertRaises(RuntimeError):
                Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog)

        # AC2: _get_derived raises SchemaError when get_frame_catalog raises
        service_no_fc = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=None, asset_resolver=MagicMock())
        with patch("architect_framework.application.ports.get_frame_catalog", side_effect=RuntimeError("catalog unconfigured")):
            with self.assertRaises(SchemaError) as ctx3:
                service_no_fc._get_derived()
            self.assertEqual(ctx3.exception.code, "ERR-CATALOG-DERIVATION-FAILED")

    def test_resolve_template_identity_exact_slot_and_no_fallback(self) -> None:
        """AC1/AC3: Template comes from leaf slot matched by exact path or page_class; no invented names; fail-closed."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import BridgeError

        mock_catalog = MagicMock()
        mock_catalog.derived.return_value = {
            "skeleton": {
                "domains": {
                    "domain:01_business_architecture/business-architect": {
                        "skill_id": "business-architect",
                        "owns_root": "architecture/02-domains/01_business_architecture/{submodule}/business-architect/",
                        "slots": [
                            {
                                "path": "00-overview/business-architect-overview.md",
                                "page_class": "overview",
                                "template": "_shared/assets/output-template-domain.md",
                            },
                            {
                                "path": "architecture/invalid.md",
                            },
                            {
                                "path": "README.md",
                                "kind": "structural",
                            },
                        ],
                    }
                }
            }
        }
        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog)

        # 1. Exact slot path matches leaf's slot (business-architect overview -> output-template-domain.md)
        tmpl = service.resolve_template_identity(
            "overview",
            leaf_skill_id="business-architect",
            rel_path="architecture/02-domains/01_business_architecture/sub/business-architect/00-overview/business-architect-overview.md",
        )
        self.assertEqual(tmpl, "output-template-domain.md")

        # 2. When no rel_path is given, matches by page_class
        tmpl_no_rel = service.resolve_template_identity("overview", leaf_skill_id="business-architect")
        self.assertEqual(tmpl_no_rel, "output-template-domain.md")

        # 3. Missing leaf_skill_id raises BridgeError ERR-FRAME-INVALID (invented name fallback deleted)
        with self.assertRaises(BridgeError) as ctx_no_leaf:
            service.resolve_template_identity("overview")
        self.assertEqual(ctx_no_leaf.exception.code, "ERR-FRAME-INVALID")

        # 4. Slot with no template and no page_class raises ERR-FRAME-INVALID
        with self.assertRaises(BridgeError) as ctx:
            service.resolve_template_identity(
                "",
                leaf_skill_id="business-architect",
                rel_path="architecture/invalid.md",
            )
        self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

        # 5. No basename matching: an arbitrary unrelated path raises BridgeError ERR-FRAME-INVALID
        unrelated_path = "architecture/00-plan/business-architect-overview.md"
        with self.assertRaises(BridgeError) as ctx_unrelated:
            service.resolve_template_identity(
                "overview",
                leaf_skill_id="business-architect",
                rel_path=unrelated_path,
            )
        self.assertEqual(ctx_unrelated.exception.code, "ERR-FRAME-INVALID")

        # 6. Leaf not in catalog raises BridgeError ERR-FRAME-INVALID
        with self.assertRaises(BridgeError) as ctx_unknown:
            service.resolve_template_identity("overview", leaf_skill_id="nonexistent-leaf")
        self.assertEqual(ctx_unknown.exception.code, "ERR-FRAME-INVALID")

        # 7. Structural/folder/graph/test slot raises ERR-FRAME-INVALID
        with self.assertRaises(BridgeError) as ctx_structural:
            service.resolve_template_identity(
                "overview",
                leaf_skill_id="business-architect",
                rel_path="README.md",
            )
        self.assertEqual(ctx_structural.exception.code, "ERR-FRAME-INVALID")

        # 8. Slot template does not exist raises ERR-ASSET-NOT-FOUND from AssetResolver
        mock_catalog_missing = MagicMock()
        mock_catalog_missing.derived.return_value = {
            "skeleton": {
                "domains": {
                    "domain:01_business_architecture/business-architect": {
                        "skill_id": "business-architect",
                        "slots": [
                            {
                                "path": "missing.md",
                                "page_class": "overview",
                                "template": "nonexistent-template-file.md",
                            }
                        ],
                    }
                }
            }
        }
        service_missing = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog_missing)
        with self.assertRaises(BridgeError) as ctx_missing:
            service_missing.resolve_template_identity(
                "overview",
                leaf_skill_id="business-architect",
                rel_path="missing.md",
            )
        self.assertEqual(ctx_missing.exception.code, "ERR-ASSET-NOT-FOUND")

    def test_leaf_exact_skill_id_and_duplicate_detection(self) -> None:
        """AC3: Exact skill_id matching; duplicate skill_id raises ERR-FRAME-INVALID naming both keys."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import BridgeError

        mock_catalog = MagicMock()
        mock_catalog.derived.return_value = {
            "skeleton": {
                "domains": {
                    "domain:01_arch/leaf-a": {"skill_id": "dup-id", "slots": []},
                    "domain:02_arch/leaf-b": {"skill_id": "dup-id", "slots": []},
                }
            },
            "manifest": {
                "leaves": [
                    {"key": "domain:01_arch/leaf-a", "skill_id": "dup-id"},
                    {"key": "domain:02_arch/leaf-b", "skill_id": "dup-id"},
                ]
            },
        }
        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog)
        with self.assertRaises(BridgeError) as ctx:
            service.resolve_template_identity("overview", leaf_skill_id="dup-id")
        self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("domain:01_arch/leaf-a", str(ctx.exception))
        self.assertIn("domain:02_arch/leaf-b", str(ctx.exception))

        with self.assertRaises(BridgeError) as ctx_contract:
            service._frame_contract("dup-id")
        self.assertEqual(ctx_contract.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("domain:01_arch/leaf-a", str(ctx_contract.exception))
        self.assertIn("domain:02_arch/leaf-b", str(ctx_contract.exception))

    def test_prepare_wave_missing_owner_or_page_class_raises(self) -> None:
        """AC4: Node without owner_skill or page_class raises ERR-FRAME-INVALID naming the node path."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import BridgeError

        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=MagicMock())
        # Missing owner_skill
        node_no_owner = {"path": "architecture/test.md", "page_class": "overview"}
        with self.assertRaises(BridgeError) as ctx1:
            service.prepare_wave("run", "w1", [node_no_owner])
        self.assertEqual(ctx1.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("architecture/test.md", str(ctx1.exception))

        # Missing page_class
        node_no_pc = {"path": "architecture/test2.md", "owner_skill": "business-architect"}
        with self.assertRaises(BridgeError) as ctx2:
            service.prepare_wave("run", "w1", [node_no_pc])
        self.assertEqual(ctx2.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("architecture/test2.md", str(ctx2.exception))

    def test_skeleton_node_template_resolution(self) -> None:
        """AC2/AC3/AC4/AC14: A skeleton node gets its template from global skeleton slot via AssetResolver."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            service = Stage3WaveAuthoringService(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=ROOT))
            node = {
                "path": "architecture/index.md",
                "owner_skill": "system-architect-agent",
                "page_class": "overview",
                "source": "skeleton",
            }
            tmpl = service.resolve_template_identity("overview", rel_path=node["path"], node=node)
            self.assertEqual(tmpl, "output-template-overview.md")

            # Test per_context placeholder {context}
            ctx_node = {
                "path": "architecture/00-system-views/03-structure/classes/billing/uml-class-diagram.md",
                "owner_skill": "system-architect-agent",
                "page_class": "diagram",
                "source": "skeleton",
            }
            ctx_tmpl = service.resolve_template_identity("diagram", rel_path=ctx_node["path"], node=ctx_node)
            self.assertEqual(ctx_tmpl, "output-template-diagram.md")

            # Test through prepare_wave
            jobs = service.prepare_wave("run-test", "w1", [node])
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].template_identity, "output-template-overview.md")

    def test_skeleton_node_slot_matching_errors(self) -> None:
        """AC5/AC11/AC12: No match or duplicate match raises ERR-FRAME-INVALID naming the node path."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import BridgeError

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            service = Stage3WaveAuthoringService(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=ROOT))
            # AC11: Unmatched skeleton node path
            unmatched_node = {
                "path": "architecture/nonexistent-skeleton-page.md",
                "owner_skill": "system-architect-agent",
                "page_class": "overview",
                "source": "skeleton",
            }
            with self.assertRaises(BridgeError) as ctx_unmatched:
                service.resolve_template_identity("overview", rel_path=unmatched_node["path"], node=unmatched_node)
            self.assertEqual(ctx_unmatched.exception.code, "ERR-FRAME-INVALID")
            self.assertIn("architecture/nonexistent-skeleton-page.md", str(ctx_unmatched.exception))

        # AC12: Duplicate matching slots
        mock_cat = MagicMock()
        mock_cat.derived.return_value = {
            "skeleton": {
                "slots": [
                    {"path": "architecture/dup.md", "page_class": "overview", "template": "output-template-overview.md"},
                    {"path": "dup.md", "page_class": "overview", "template": "output-template-overview.md"},
                ]
            }
        }
        dup_service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_cat)
        dup_node = {
            "path": "architecture/dup.md",
            "owner_skill": "system-architect-agent",
            "page_class": "overview",
            "source": "skeleton",
        }
        with self.assertRaises(BridgeError) as ctx_dup:
            dup_service.resolve_template_identity("overview", rel_path=dup_node["path"], node=dup_node)
        self.assertEqual(ctx_dup.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("architecture/dup.md", str(ctx_dup.exception))

    def test_skeleton_node_structural_slot_raises(self) -> None:
        """AC7/AC13: Structural frame node or slot resolving to None raises ERR-FRAME-INVALID naming node path."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import BridgeError

        # AC13: Structural frame node
        mock_catalog = MagicMock()
        mock_catalog.derived.return_value = {
            "skeleton": {
                "domains": {
                    "domain:01_business_architecture/business-architect": {
                        "skill_id": "business-architect",
                        "slots": [{"path": "README.md", "kind": "structural", "page_class": "overview"}],
                    }
                }
            }
        }
        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_catalog)
        structural_frame_node = {
            "path": "README.md",
            "owner_skill": "business-architect",
            "page_class": "overview",
            "source": "frame",
            "kind": "structural",
        }
        with self.assertRaises(BridgeError) as ctx_struct:
            service.resolve_template_identity("overview", leaf_skill_id="business-architect", rel_path="README.md", node=structural_frame_node)
        self.assertEqual(ctx_struct.exception.code, "ERR-FRAME-INVALID")

        with self.assertRaises(BridgeError) as ctx_pw:
            service.prepare_wave("run-test", "w1", [structural_frame_node])
        self.assertEqual(ctx_pw.exception.code, "ERR-FRAME-INVALID")

        # AC7: Skeleton node whose matched slot resolves to None (structural)
        mock_skel = MagicMock()
        mock_skel.derived.return_value = {
            "skeleton": {
                "slots": [{"path": "architecture/struct.md", "kind": "structural", "page_class": "overview"}]
            }
        }
        skel_service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_skel)
        skel_struct_node = {
            "path": "architecture/struct.md",
            "owner_skill": "system-architect-agent",
            "page_class": "overview",
            "source": "skeleton",
        }
        with self.assertRaises(BridgeError) as ctx_skel_struct:
            skel_service.resolve_template_identity("overview", rel_path=skel_struct_node["path"], node=skel_struct_node)
        self.assertEqual(ctx_skel_struct.exception.code, "ERR-FRAME-INVALID")
        self.assertIn("architecture/struct.md", str(ctx_skel_struct.exception))

    def test_prepare_wave_no_invented_fallback(self) -> None:
        """AC1: prepare_wave has no BridgeError fallback to invented template names."""
        from unittest.mock import MagicMock
        from architect_framework.domain.errors import BridgeError

        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=MagicMock())
        service.resolve_template_identity = MagicMock(side_effect=BridgeError("ERR-FRAME-INVALID", "test failure"))
        node = {"path": "architecture/custom.md", "owner_skill": "system-architect-agent", "page_class": "overview", "source": "skeleton"}
        with self.assertRaises(BridgeError) as ctx:
            service.prepare_wave("run", "w1", [node])
        self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")

    def test_catalog_leaf_ids_skill_id_only(self) -> None:
        """AC8: _catalog_leaf_ids reads skill_id only; no id fallback. prepare_wave_jobs deleted."""
        from unittest.mock import MagicMock
        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=MagicMock())
        self.assertFalse(hasattr(service, "prepare_wave_jobs"))
        derived = {
            "catalog": {
                "domains": [
                    {"leaves": [{"key": "dom:leaf-1", "id": "fallback-id"}]}
                ],
                "task_families": [
                    {"leaves": [{"key": "task:leaf-2", "skill_id": "real-skill", "id": "task-id"}]}
                ],
            }
        }
        mapping = service._catalog_leaf_ids(derived)
        self.assertEqual(mapping.get("dom:leaf-1"), "")
        self.assertEqual(mapping.get("task:leaf-2"), "real-skill")

    def test_prepare_wave_skeleton_owner_system_architect_raises(self) -> None:
        """AC2/AC6: A skeleton node whose owner_skill is system-architect raises ERR-FRAME-INVALID naming node path."""
        from architect_framework.domain.errors import SchemaError, BridgeError

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            service = Stage3WaveAuthoringService(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=ROOT))
            node = {
                "path": "architecture/index.md",
                "owner_skill": "system-architect",
                "page_class": "overview",
                "source": "skeleton",
            }
            with self.assertRaises((SchemaError, BridgeError)) as ctx:
                service.prepare_wave("run-test-sysarch", "w1", [node])
            self.assertEqual(ctx.exception.code, "ERR-FRAME-INVALID")
            self.assertIn("architecture/index.md", str(ctx.exception))

    def test_prepare_wave_skeleton_owner_system_architect_agent_gets_job(self) -> None:
        """AC2/AC7: A skeleton node owned by system-architect-agent gets a job with package_status: absent."""
        import json

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            service = Stage3WaveAuthoringService(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=ROOT))
            node = {
                "path": "architecture/index.md",
                "owner_skill": "system-architect-agent",
                "page_class": "overview",
                "source": "skeleton",
            }
            jobs = service.prepare_wave("run-test-agent", "w1", [node])
            self.assertEqual(len(jobs), 1)
            job_envelope_path = service.jobs_dir / jobs[0].job_id / "task_envelope.json"
            task_envelope = json.loads(job_envelope_path.read_text(encoding="utf-8"))
            self.assertEqual(task_envelope["context"]["package_status"], "absent")
            self.assertEqual(task_envelope["context"]["leaf_key"], "")

    def test_frame_node_with_02_apis_placeholder_resolves_template(self) -> None:
        """AC4/AC9: A frame node whose slot path holds a 02-apis/{name}/ placeholder still resolves its template."""
        from unittest.mock import MagicMock

        mock_cat = MagicMock()
        mock_cat.derived.return_value = {
            "skeleton": {
                "tasks": {
                    "task:08-api-design/rest-api-design": {
                        "skill_id": "rest-api-design",
                        "outputs": [
                            {
                                "path": "architecture/02-domains/_shared-contracts/02-apis/{api}/openapi-3-1-specification.md",
                                "page_class": "api_contract",
                                "template": "output-template-api-contract.md",
                            }
                        ],
                    }
                }
            }
        }
        service = Stage3WaveAuthoringService(workspace_root=self.ws, frame_catalog=mock_cat)
        node = {
            "path": "architecture/02-domains/_shared-contracts/02-apis/openapi-3-1-specification.md",
            "owner_skill": "rest-api-design",
            "page_class": "api_contract",
            "source": "frame",
        }
        tmpl = service.resolve_template_identity("api_contract", leaf_skill_id="rest-api-design", rel_path=node["path"], node=node)
        self.assertEqual(tmpl, "output-template-api-contract.md")

    def test_coordinate_wave_batches_skips_domain_node_with_structural_catalog_slot(self) -> None:
        """After P06-15 node.kind became ownership tier, structural catalog slots still skip wave authoring."""
        import os
        from unittest.mock import patch

        user_root = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"AAF_SKILL_ROOTS": str(user_root)}):
            ws = Path(tmp)
            service = Stage3WaveAuthoringService(workspace_root=ws, frame_catalog=FrameCatalog(ws, plugin_root=ROOT))
            readme = "architecture/02-domains/11-game-architecture/orders/game-architect/README.md"
            overview = "architecture/02-domains/11-game-architecture/orders/game-architect/00-overview/game-architect-overview.md"
            (service.aaf_dir / "tree-preview.json").write_text(
                json.dumps(
                    {
                        "nodes": [
                            {"path": readme, "owner_skill": "game-architect", "page_class": "repository_documentation", "kind": "domain", "source": "frame"},
                            {"path": overview, "owner_skill": "game-architect", "page_class": "overview", "kind": "domain", "source": "frame"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            batches = service.coordinate_wave_batches("run-structural-filter")
            scheduled_paths = {node.task_id for node in service.task_graph}
            self.assertNotIn(readme, scheduled_paths)
            self.assertIn(overview, scheduled_paths)
            self.assertTrue(batches)



if __name__ == "__main__":
    unittest.main()
