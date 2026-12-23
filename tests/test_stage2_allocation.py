"""P08-15: Stage 2 clause cap per page with overflow pages, replication cap, no-context fix, and DTG-04 ownership (SPEC_14 S14.5)."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.stages import stage2_allocation
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage2_allocation import (
    MAX_CLAUSES_PER_PAGE,
    load_plan_allocation,
    rebalance_allocations,
    replication_cap,
)
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService, plan_digest
from architect_framework.application.stages.stage3_envelope import assemble_envelope
from architect_framework.application.stages.stage3_page_structure import (
    _find_derived_slot,
    check_page_structure,
    is_non_prose_node,
)
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import BridgeError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.security.secret_scanner import SecretScanner
from tests.e2e_support import materialize_valid_pipeline_evidence
from tests.frame_support import pipeline_skill_fixture
from tests.interaction_support import record_approval

REPO_ROOT = Path(__file__).resolve().parents[1]


def _clause(cid: str, ctx: str = "", summary: str | None = None) -> dict[str, Any]:
    return {
        "clause_id": cid,
        "context_slug": ctx,
        "summary": summary or f"Requirement {cid} must hold for {ctx or 'global'}.",
        "source_unit_ids": [f"su-{cid}"],
    }


def _node(
    path: str,
    *,
    context: str = "",
    page_class: str = "spec",
    owner_skill: str = "system-architect-agent",
    clause_ids: list[str] | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "path": path,
        "owner_skill": owner_skill,
        "page_class": page_class,
        "obligation": "M",
        "kind": "domain" if context else "global",
        "context": context,
        "module": "",
        "source": "skeleton",
        "wave": 2,
        "template": "output-template-spec.md",
        "inputs": [],
    }
    if clause_ids is not None:
        entry["clause_ids"] = list(clause_ids)
    return entry


class _ForbiddenGateway:
    """Fails the test if Stage 2 allocation attempts any routing model call (S14.5)."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"Stage 2 allocation must not invoke routing model method {name!r}")


class TestStage2Allocation(unittest.TestCase):
    def test_v4_probe_40_clauses_rebalance_into_3_pages_with_part_02(self) -> None:
        """AC1: 40 clauses (30 on a.md, 10 on b.md) rebalance into 3 pages <= 18 each with a-part-02.md and 0 unowned."""
        clauses = [_clause(f"S-{i:02d}", ctx="orders") for i in range(40)]
        nodes = [
            _node("architecture/02-domains/orders/a.md", context="orders", clause_ids=[f"S-{i:02d}" for i in range(30)]),
            _node("architecture/02-domains/orders/b.md", context="orders", clause_ids=[f"S-{i:02d}" for i in range(30, 40)]),
        ]
        rebalanced, alloc = rebalance_allocations(nodes, clauses)

        paths = [n["path"] for n in rebalanced]
        self.assertEqual(len(rebalanced), 3)
        self.assertIn("architecture/02-domains/orders/a-part-02.md", paths)
        for nd in rebalanced:
            self.assertLessEqual(len(nd["clause_ids"]), MAX_CLAUSES_PER_PAGE)
            self.assertEqual(nd["clause_count"], len(nd["clause_ids"]))

        part2 = next(n for n in rebalanced if n["path"] == "architecture/02-domains/orders/a-part-02.md")
        self.assertEqual(part2["overflow_of"], "architecture/02-domains/orders/a.md")
        self.assertEqual(part2["owner_skill"], "system-architect-agent")
        self.assertEqual(part2["page_class"], "spec")
        self.assertEqual(part2["context"], "orders")

        owned = {cid for nd in rebalanced for cid in nd["clause_ids"]}
        expected = {f"S-{i:02d}" for i in range(40)}
        self.assertEqual(owned, expected)
        self.assertEqual(alloc["unallocated_count"], 0)
        self.assertEqual(alloc["unallocated"], [])
        self.assertEqual(alloc["page_count"], 3)
        self.assertEqual(alloc["clause_count"], 40)

    def test_multi_shard_overflow_creates_sequential_parts_without_dropping(self) -> None:
        """Overflow > 36 clauses on a single slot creates -part-02 and -part-03 sequentially with 0 dropped."""
        clauses = [_clause(f"S-{i:02d}", ctx="orders") for i in range(40)]
        nodes = [_node("architecture/02-domains/orders/a.md", context="orders")]
        rebalanced, alloc = rebalance_allocations(nodes, clauses)

        self.assertEqual(
            [n["path"] for n in rebalanced],
            [
                "architecture/02-domains/orders/a.md",
                "architecture/02-domains/orders/a-part-02.md",
                "architecture/02-domains/orders/a-part-03.md",
            ],
        )
        self.assertEqual([len(n["clause_ids"]) for n in rebalanced], [18, 18, 4])
        self.assertEqual(alloc["unallocated_count"], 0)
        self.assertEqual({cid for nd in rebalanced for cid in nd["clause_ids"]}, {f"S-{i:02d}" for i in range(40)})

    def test_replication_cap_holds_for_small_and_large_plans(self) -> None:
        """AC2: replication cap max(3, ceil(0.05 * pages)) holds for small (cap=3) and large (cap=4,5) plans with 0 dropped."""
        # Small plan: 10 pages, cap = max(3, ceil(0.5)) = 3
        self.assertEqual(replication_cap(10), 3)
        clauses_small = [_clause(f"R-{i:02d}", ctx="orders") for i in range(5)]
        nodes_small = [_node(f"architecture/orders/p{i:02d}.md", context="orders") for i in range(10)]
        rebalanced_small, alloc_small = rebalance_allocations(nodes_small, clauses_small)
        self.assertEqual(alloc_small["replication_cap"], 3)
        self.assertEqual(alloc_small["unallocated_count"], 0)
        for cid, holders in alloc_small["by_clause"].items():
            self.assertGreaterEqual(len(holders), 1, cid)
            self.assertLessEqual(len(holders), 3, cid)

        # Single shared clause on 10 pages: cap still strictly enforced without dropping the clause
        one_clause = [_clause("SOLO-01", ctx="orders")]
        nodes_solo = [_node(f"architecture/orders/s{i:02d}.md", context="orders") for i in range(10)]
        _, alloc_solo = rebalance_allocations(nodes_solo, one_clause)
        self.assertEqual(len(alloc_solo["by_clause"]["SOLO-01"]), 3)
        self.assertEqual(alloc_solo["unallocated_count"], 0)

        # Large plans: 61 pages -> cap = 4; 100 pages -> cap = 5
        for n_pages in (61, 100):
            expected_cap = max(3, math.ceil(0.05 * n_pages))
            self.assertEqual(replication_cap(n_pages), expected_cap)
            clauses_big = [_clause(f"L-{i:02d}", ctx="orders") for i in range(3)]
            nodes_big = [_node(f"architecture/orders/n{i:03d}.md", context="orders") for i in range(n_pages)]
            _, alloc_big = rebalance_allocations(nodes_big, clauses_big)
            self.assertEqual(alloc_big["replication_cap"], expected_cap)
            self.assertEqual(alloc_big["unallocated_count"], 0)
            for cid, holders in alloc_big["by_clause"].items():
                self.assertGreaterEqual(len(holders), 1, cid)
                self.assertLessEqual(len(holders), expected_cap, cid)

    def test_no_context_page_gets_only_no_context_clauses(self) -> None:
        """AC3: a page with no context receives only no-context clauses in both Stage 2 allocation and Stage 3 envelope."""
        clauses = [
            _clause("ORD-1", ctx="orders"),
            _clause("ORD-2", ctx="orders"),
            _clause("BIL-1", ctx="billing"),
            _clause("GLB-1", ctx=""),
            _clause("GLB-2", ctx=""),
        ]
        nodes = [
            _node("architecture/index.md", context="", page_class="index"),
            _node("architecture/global-overview.md", context="", page_class="overview"),
            _node("architecture/orders/spec.md", context="orders"),
            _node("architecture/billing/spec.md", context="billing"),
        ]
        rebalanced, alloc = rebalance_allocations(nodes, clauses)
        by_path = {n["path"]: n["clause_ids"] for n in rebalanced}
        self.assertEqual(set(by_path["architecture/global-overview.md"]), {"GLB-1", "GLB-2"})
        self.assertEqual(set(by_path["architecture/index.md"]), {"GLB-1", "GLB-2"})
        self.assertEqual(set(by_path["architecture/orders/spec.md"]), {"ORD-1", "ORD-2"})
        self.assertEqual(set(by_path["architecture/billing/spec.md"]), {"BIL-1"})
        self.assertEqual(alloc["unallocated_count"], 0)

        # Direct assemble_envelope without pre-allocated clause_ids also fixes the v5 bug:
        env = assemble_envelope(
            job_id="wave--w1--job-00",
            node=_node("architecture/global-overview.md", context=""),
            template_identity="output-template-overview.md",
            write_scopes=["architecture/global-overview.md"],
            clauses=clauses,
            frame_contract=None,
            budget=4000,
        )
        self.assertEqual([c["clause_id"] for c in env["sources"]], ["GLB-1", "GLB-2"])

        # When there are zero no-context clauses, a no-context page gets zero clauses from direct envelope assembly:
        env_empty = assemble_envelope(
            job_id="wave--w1--job-01",
            node=_node("architecture/global-overview.md", context=""),
            template_identity="output-template-overview.md",
            write_scopes=["architecture/global-overview.md"],
            clauses=[_clause("ORD-1", ctx="orders"), _clause("BIL-1", ctx="billing")],
            frame_contract=None,
            budget=4000,
        )
        self.assertEqual(env_empty["sources"], [])
        self.assertEqual(env_empty["omitted_sources"], 0)

    def test_stage2_persists_plan_allocation_binds_digest_and_no_routing_llm_call(self) -> None:
        """Stage 2 writes plan_allocation under layout key, binds it to plan_digest, shows unallocated=0, makes no LLM call."""
        with tempfile.TemporaryDirectory() as tmp, pipeline_skill_fixture(Path(tmp)) as (fc, resolver):
            ws = Path(tmp)
            ledger_path = layout_for(ws).path("canonical_ledger")
            ledger_path.parent.mkdir(parents=True, exist_ok=True)
            clauses = [_clause(f"FR-{i:03d}", ctx="orders") for i in range(25)] + [_clause("GLB-001", ctx="")]
            ledger_path.write_text(
                json.dumps({"ledger_sha256": "a" * 64, "normative_clauses": clauses, "modules": {"orders": {"files": ["orders.py"]}}}),
                encoding="utf-8",
            )
            planner = Stage2TreePlannerService(
                ws,
                contracts_repo=ContractRepository(REPO_ROOT),
                frame_catalog=fc,
                jev_gateway=_ForbiddenGateway(),  # type: ignore[arg-type]
                asset_resolver=resolver,
            )
            preview = planner.plan_tree(run_id="run-alloc", candidate_contexts=["orders"], profile="standard")
            stored_preview = json.loads(layout_for(ws).path("tree_preview").read_text(encoding="utf-8"))
            alloc_path = layout_for(ws).path("plan_allocation")
            self.assertTrue(alloc_path.is_file())
            stored_alloc = json.loads(alloc_path.read_text(encoding="utf-8"))

            self.assertEqual(stored_preview["plan_allocation"], stored_alloc)
            self.assertEqual(stored_alloc["unallocated_count"], 0)
            self.assertEqual(stored_alloc["unallocated"], [])
            self.assertEqual(stored_alloc["clause_count"], 26)
            self.assertEqual(stored_preview["totals"]["unallocated"], 0)
            self.assertEqual(stored_preview["totals"]["clauses"], 26)
            self.assertEqual(stored_preview["digest"], plan_digest(stored_preview))

            for nd in stored_preview["nodes"]:
                self.assertIn("clause_ids", nd)
                self.assertIn("clause_count", nd)
                self.assertEqual(nd["clause_count"], len(nd["clause_ids"]))
                self.assertLessEqual(nd["clause_count"], MAX_CLAUSES_PER_PAGE)

            # Mutating plan_allocation changes plan_digest so approval covers allocation
            mutated = dict(stored_preview)
            mutated["plan_allocation"] = {**stored_alloc, "unallocated_count": 1}
            self.assertNotEqual(plan_digest(mutated), stored_preview["digest"])

            # Deterministic repeat produces identical allocation and digest
            preview_again = planner.plan_tree(run_id="run-alloc", candidate_contexts=["orders"], profile="standard")
            self.assertEqual(preview_again.digest, preview.digest)
            self.assertEqual(preview_again.plan_allocation, preview.plan_allocation)

    def test_envelope_carries_every_owned_clause_with_pointers_over_budget(self) -> None:
        """S03.3/S14.5: envelope carries every owned clause (pointer when over budget); only non-owned refs count in omitted_sources."""
        owned_clauses = [_clause(f"S-{i:02d}", ctx="orders", summary=f"Detailed architectural constraint {i:02d} " + "x" * 60) for i in range(18)]
        ref_clauses = [_clause("REF-1", ctx="billing", summary="External billing reference " + "y" * 80)]
        node = _node(
            "architecture/02-domains/orders/a.md",
            context="orders",
            clause_ids=[c["clause_id"] for c in owned_clauses],
        )

        # Tight budget: cannot fit all 18 full clauses inline, yet all 18 owned clauses are carried with 0 omitted_sources
        env = assemble_envelope(
            job_id="wave--w1--job-00",
            node=node,
            template_identity="output-template-spec.md",
            write_scopes=["architecture/02-domains/orders/a.md"],
            clauses=owned_clauses,
            frame_contract=None,
            budget=80,
        )
        self.assertEqual([c["clause_id"] for c in env["sources"]], [f"S-{i:02d}" for i in range(18)])
        self.assertTrue(any(c.get("pointer") is True for c in env["sources"]))
        self.assertLessEqual(env["tokens"], 80)
        self.assertEqual(env["omitted_sources"], 0)

        # Non-owned references that exceed budget DO count in omitted_sources
        env_with_refs = assemble_envelope(
            job_id="wave--w1--job-01",
            node=node,
            template_identity="output-template-spec.md",
            write_scopes=["architecture/02-domains/orders/a.md"],
            clauses=owned_clauses,
            frame_contract=None,
            budget=80,
            reference_clauses=ref_clauses,
        )
        self.assertEqual([c["clause_id"] for c in env_with_refs["sources"]], [f"S-{i:02d}" for i in range(18)])
        self.assertEqual(env_with_refs["omitted_sources"], 1)

    def test_dtg04_requires_owner_page_citation_and_fails_closed_on_corrupt_allocation(self) -> None:
        """DTG-04 verifies each clause is cited by an owner page and fails closed if plan_allocation is corrupt or tampered."""
        with tempfile.TemporaryDirectory() as tmp, pipeline_skill_fixture(Path(tmp)) as (fc, resolver):
            ws = Path(tmp)
            repo = ContractRepository(REPO_ROOT)
            gw = UnifiedJevGateway()
            prev = app_ports.bind_ports(frame_catalog=fc)
            try:
                materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=repo,
                    jev_gateway=gw,
                    frame_catalog=fc,
                    asset_resolver=resolver,
                    run_id="dtg04-alloc",
                )
            finally:
                if prev.get("frame_catalog") is not None:
                    app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
            verifier = Stage4VerificationService(ws, contracts_repo=repo, gateway=gw)
            baseline = verifier.verify_dag()
            self.assertEqual(baseline.status, "PASS", baseline.violations)

            alloc_path = layout_for(ws).path("plan_allocation")
            alloc = json.loads(alloc_path.read_text(encoding="utf-8"))
            self.assertEqual(alloc["unallocated_count"], 0)

            # Pick a clause and remove it from ALL of its owner pages (while keeping it on non-owner pages
            # and keeping other clause citations on the owner pages so only owner-page coverage breaks).
            target_cid, owners = next((cid, pgs) for cid, pgs in alloc["by_clause"].items() if pgs)
            saved_texts: dict[Path, str] = {}
            for rel in owners:
                p = ws / rel
                original = p.read_text(encoding="utf-8")
                saved_texts[p] = original
                stripped = "\n".join(line for line in original.splitlines() if target_cid not in line)
                p.write_text(stripped + "\n", encoding="utf-8")

            report_missing_owner = verifier.verify_dag()
            self.assertEqual(report_missing_owner.status, "FAIL")
            self.assertFalse(report_missing_owner.checks["DTG-04_clauses_covered"]["passed"])
            self.assertGreaterEqual(report_missing_owner.checks["DTG-04_clauses_covered"]["uncovered_count"], 1)

            # Restore owner pages and confirm PASS returns
            for p, original in saved_texts.items():
                p.write_text(original, encoding="utf-8")
            self.assertEqual(verifier.verify_dag().status, "PASS")

            # Tampered plan-allocation.json (diverges from approved tree-preview.json) must FAIL closed
            tampered_alloc = {**alloc, "by_clause": {k: [] for k in alloc["by_clause"]}}
            alloc_path.write_text(json.dumps(tampered_alloc), encoding="utf-8")
            report_tampered = verifier.verify_dag()
            self.assertEqual(report_tampered.status, "FAIL")
            self.assertFalse(report_tampered.checks["DTG-04_clauses_covered"]["passed"])

            # Corrupt JSON plan-allocation.json must FAIL closed
            alloc_path.write_text("{corrupt-json", encoding="utf-8")
            report_corrupt = verifier.verify_dag()
            self.assertEqual(report_corrupt.status, "FAIL")
            self.assertFalse(report_corrupt.checks["DTG-04_clauses_covered"]["passed"])

    def test_stage2_to_stage3_prepare_wave_check_page_structure_and_stage4_overflow(self) -> None:
        """F1 E2E: Stage 2 -> Stage 3 prepare_wave -> check_page_structure -> Stage 4 passes on skeleton & frame -part-02.md."""
        contexts = ["orders"] + [f"ctx{i}" for i in range(17)]
        with tempfile.TemporaryDirectory() as tmp, pipeline_skill_fixture(Path(tmp)) as (fc, resolver):
            ws = Path(tmp)
            brief = ws / "requirements" / "orders-brief.md"
            brief.parent.mkdir(parents=True, exist_ok=True)
            brief_lines = ["# Orders Service Requirements", ""]
            for i in range(49):
                brief_lines.extend([
                    f"## Orders Rule {i:02d}",
                    f"The orders component MUST enforce rule orders-{i:02d} across authoritative writes.",
                    "",
                ])
            brief.write_text("\n".join(brief_lines), encoding="utf-8")
            for ctx in contexts:
                sql = ws / "schema" / f"{ctx}.sql"
                sql.parent.mkdir(parents=True, exist_ok=True)
                sql.write_text(
                    "\n".join(f"CREATE TABLE {ctx}_tbl_{j:02d} (id INT PRIMARY KEY);" for j in range(25)) + "\n",
                    encoding="utf-8",
                )

            KeyProvider.get_run_key()
            repo = ContractRepository(REPO_ROOT)
            gw = UnifiedJevGateway()
            ar = resolver
            scanner = SecretScanner()

            probe = Stage0ProbeService(ws, contracts_repo=repo, jev_gateway=gw, scanner=scanner, frame_catalog=fc)
            self.assertEqual(probe.execute_probe(goal="Architect orders domain and system views", assume_defaults=True)["status"], "PROBED")
            harvest = Stage1HarvestService(ws, contracts_repo=repo, jev_gateway=gw)
            self.assertEqual(harvest.execute_harvest(candidate_contexts=contexts, run_id="r-ov")["status"], "HARVESTED")

            ledger = json.loads(layout_for(ws).path("canonical_ledger").read_text(encoding="utf-8"))
            clauses_by_id = {c["clause_id"]: c for c in ledger.get("clauses", []) if isinstance(c, dict) and c.get("clause_id")}

            planner = Stage2TreePlannerService(ws, contracts_repo=repo, frame_catalog=fc, jev_gateway=gw, asset_resolver=ar)
            passport = {"skills": [{"skill_id": "backend-service-architect"}]}
            preview = planner.plan_tree(run_id="r-ov", passport=passport, candidate_contexts=["orders"], profile="minimal")
            if preview.decisions and preview.decisions[0].get("choice") != "activate_plane":
                planner.answer_decision("activate_plane")
                preview = planner.plan_tree(run_id="r-ov", passport=passport, candidate_contexts=["orders"], profile="minimal")

            node_dicts = [n.to_dict() for n in preview.nodes]
            skel_overflow = [n for n in node_dicts if n.get("source") == "skeleton" and n.get("overflow_of")]
            frame_overflow = [n for n in node_dicts if n.get("source") != "skeleton" and n.get("overflow_of")]
            self.assertTrue(skel_overflow, "Expected >= 1 skeleton -part-02.md overflow page")
            self.assertTrue(frame_overflow, "Expected >= 1 frame -part-02.md overflow page")
            self.assertTrue(any(n["path"].endswith("-part-02.md") for n in skel_overflow))
            self.assertTrue(any(n["path"].endswith("-part-02.md") for n in frame_overflow))

            approval = planner.handle_approval_action("approve", approval_answer=record_approval(ws, preview.to_dict(), run_id="r-ov"))
            self.assertEqual(approval["status"], "APPROVED")

            author = Stage3WaveAuthoringService(
                ws,
                lease_mgr=LeaseManager(KeyProvider.get_run_key()),
                contracts_repo=repo,
                context_broker=SkillContextBroker(scanner=scanner),
                asset_resolver=ar,
                frame_catalog=fc,
            )
            batches = author.coordinate_wave_batches(run_id="r-ov")
            self.assertTrue(batches)
            derived = fc.derived()
            for ov_node in (skel_overflow[0], frame_overflow[0]):
                self.assertIsNotNone(_find_derived_slot(derived, ov_node))
                self.assertFalse(is_non_prose_node(ov_node, derived))

            jobs = [
                job
                for batch in batches
                for job in author.prepare_wave(run_id="r-ov", wave_id=str(batch["batch_id"]), nodes=batch["pages"])
            ]
            scheduled_paths = {j.target_path for j in jobs}
            self.assertIn(skel_overflow[0]["path"], scheduled_paths)
            self.assertIn(frame_overflow[0]["path"], scheduled_paths)
            jobs_by_path = {j.target_path: j for j in jobs}
            ov_by_path = {n["path"]: n for n in (skel_overflow[0], frame_overflow[0])}
            for ov_path, ov_node in ov_by_path.items():
                ov_job = jobs_by_path[ov_path]
                self.assertTrue(ov_job.template_identity)
                self.assertIn(ov_path, ov_job.write_scopes)
                env_file = layout_for(ws).path("jobs_dir") / ov_job.job_id / "task_envelope.json"
                env_data = json.loads(env_file.read_text(encoding="utf-8"))
                self.assertEqual([s["clause_id"] for s in env_data["sources"]], ov_node["clause_ids"])

            alloc = json.loads(layout_for(ws).path("plan_allocation").read_text(encoding="utf-8"))
            fallback_clause = next(iter(clauses_by_id.values()))
            topic_words = (
                "ingress", "quorum", "ledger", "snapshot", "dispatch", "throttle", "circuit", "replica",
                "topology", "partition", "codec", "backoff", "gateway", "horizon", "conduit", "lattice",
            )
            for idx, job in enumerate(jobs):
                tag = f"ovtag{chr(97 + idx // 26)}{chr(97 + idx % 26)}"
                w_a = topic_words[idx % len(topic_words)]
                w_b = topic_words[(idx * 5 + 3) % len(topic_words)]
                headings = ar.headings_for_slot({"page_class": job.page_class, "template": job.template_identity})
                lines = [
                    f"# {Path(job.target_path).stem}",
                    "",
                    f"Document {job.target_path} owned by {job.agent_id} governs {tag} {w_a} and {w_b} isolation.",
                    "",
                ]
                for h_idx, h in enumerate(headings):
                    lines.extend([f"## {h}", f"Section {tag}h{h_idx} binds {job.page_class} {w_a} contract {h}."])
                for s_idx in range(1, 11):
                    lines.extend([
                        f"## {s_idx}. Section {s_idx}",
                        f"Spine {tag}sec{s_idx} enforces {w_a} invariant transitions across {w_b} boundary {s_idx}.",
                    ])
                owned_cids = alloc["by_page"].get(job.target_path) or [fallback_clause["clause_id"]]
                lines.extend(["", "## Source evidence anchors"])
                for cid in owned_cids:
                    cl = clauses_by_id[cid]
                    lines.append(f"- {cid}: {cl['summary']}")
                lines.extend(["", "```mermaid", "flowchart TD", "  A[Source] --> B[Target]", "```", ""])
                content = "\n".join(lines)
                check_page_structure(
                    job.target_path,
                    content,
                    slot={"page_class": job.page_class, "template": job.template_identity},
                    asset_resolver=ar,
                )
                author.commit_job_output(job, content)

            # Non-prose structural pages (e.g. README.md) are excluded from wave batches by coordinate_wave_batches
            for np_idx, nd in enumerate(node_dicts):
                if nd["path"] not in jobs_by_path:
                    np_target = ws / nd["path"]
                    np_target.parent.mkdir(parents=True, exist_ok=True)
                    owned_cids = alloc["by_page"].get(nd["path"]) or [fallback_clause["clause_id"]]
                    np_lines = [f"# {Path(nd['path']).stem}", ""]
                    for s_idx in range(1, 11):
                        np_lines.extend([f"## {s_idx}. Structural Section {s_idx}", f"Nonprose entry np{np_idx}s{s_idx} documents {nd['path']}."])
                    np_lines.extend(["", "## Source evidence anchors"])
                    for cid in owned_cids:
                        np_lines.append(f"- {cid}: {clauses_by_id[cid]['summary']}")
                    np_target.write_text("\n".join(np_lines) + "\n", encoding="utf-8")

            report = Stage4VerificationService(ws, contracts_repo=repo, gateway=gw).verify_dag()
            self.assertEqual(report.status, "PASS", report.violations)
            self.assertTrue(report.checks["DTG-04_clauses_covered"]["passed"])
            self.assertTrue(report.checks["DTG-01_no_orphans"]["passed"])

    def test_slot_lookup_path_and_stage3_fail_closed_on_invalid_overflow_of(self) -> None:
        """F1 negative: slot_lookup_path and Stage 3 reject non-sibling, part<02, non-overflow, and non-str overflow_of."""
        valid_skel = {"path": "architecture/00-plan/source-manifest-part-02.md", "overflow_of": "architecture/00-plan/source-manifest.md"}
        self.assertEqual(stage2_allocation.slot_lookup_path(valid_skel), "architecture/00-plan/source-manifest.md")
        self.assertEqual(
            stage2_allocation.slot_lookup_path(
                {"path": "architecture/00-plan/source-manifest-part-10.md", "overflow_of": "architecture/00-plan/source-manifest.md"}
            ),
            "architecture/00-plan/source-manifest.md",
        )
        invalid_cases = [
            ({"path": "architecture/other/source-manifest-part-02.md", "overflow_of": "architecture/00-plan/source-manifest.md"}, "architecture/other/source-manifest-part-02.md"),
            ({"path": "architecture/00-plan/wrong-stem-part-02.md", "overflow_of": "architecture/00-plan/source-manifest.md"}, "architecture/00-plan/wrong-stem-part-02.md"),
            ({"path": "architecture/00-plan/source-manifest-part-01.md", "overflow_of": "architecture/00-plan/source-manifest.md"}, "architecture/00-plan/source-manifest-part-01.md"),
            ({"path": "architecture/00-plan/source-manifest-part-00.md", "overflow_of": "architecture/00-plan/source-manifest.md"}, "architecture/00-plan/source-manifest-part-00.md"),
            ({"path": "architecture/00-plan/source-manifest-part-2.md", "overflow_of": "architecture/00-plan/source-manifest.md"}, "architecture/00-plan/source-manifest-part-2.md"),
            ({"path": "architecture/00-plan/source-manifest.md", "overflow_of": "architecture/00-plan/concern-inventory.md"}, "architecture/00-plan/source-manifest.md"),
            ({"path": "architecture/00-plan/source-manifest-part-02.txt", "overflow_of": "architecture/00-plan/source-manifest.md"}, "architecture/00-plan/source-manifest-part-02.txt"),
            ({"path": "architecture/00-plan/source-manifest-part-02.md", "overflow_of": 123}, "architecture/00-plan/source-manifest-part-02.md"),
        ]
        for node, expected_path in invalid_cases:
            self.assertEqual(stage2_allocation.slot_lookup_path(node), expected_path, node)

        with tempfile.TemporaryDirectory() as tmp, pipeline_skill_fixture(Path(tmp)) as (fc, resolver):
            ws = Path(tmp)
            service = Stage3WaveAuthoringService(
                ws,
                contracts_repo=ContractRepository(REPO_ROOT),
                asset_resolver=resolver,
                frame_catalog=fc,
            )
            derived = fc.derived()

            bad_skel = {
                "path": "architecture/00-plan/rogue-part-02.md",
                "overflow_of": "architecture/00-plan/source-manifest.md",
                "owner_skill": "system-architect-agent",
                "page_class": "overview",
                "source": "skeleton",
            }
            with self.assertRaises(BridgeError) as skel_ctx:
                service.resolve_template_identity("overview", rel_path=bad_skel["path"], node=bad_skel)
            self.assertEqual(skel_ctx.exception.code, "ERR-FRAME-INVALID")
            with self.assertRaises(BridgeError) as skel_pw:
                service.prepare_wave("run-neg", "W0", [bad_skel])
            self.assertEqual(skel_pw.exception.code, "ERR-FRAME-INVALID")
            self.assertIsNone(_find_derived_slot(derived, bad_skel))

            bad_frame = {
                "path": "architecture/02-domains/01-business/orders/backend-service-architect/rogue-part-02.md",
                "overflow_of": "architecture/02-domains/01-business/orders/backend-service-architect/00-overview.md",
                "owner_skill": "backend-service-architect",
                "page_class": "overview",
                "source": "frame",
            }
            with self.assertRaises(BridgeError) as frm_ctx:
                service.resolve_template_identity("overview", leaf_skill_id="backend-service-architect", rel_path=bad_frame["path"], node=bad_frame)
            self.assertEqual(frm_ctx.exception.code, "ERR-FRAME-INVALID")
            with self.assertRaises(BridgeError) as frm_pw:
                service.prepare_wave("run-neg", "W0", [bad_frame])
            self.assertEqual(frm_pw.exception.code, "ERR-FRAME-INVALID")
            self.assertIsNone(_find_derived_slot(derived, bad_frame))

            struct_derived = {"skeleton": {"slots": [{"path": "architecture/struct.md", "kind": "structural", "page_class": "overview"}]}}
            good_struct_ov = {"path": "architecture/struct-part-02.md", "overflow_of": "architecture/struct.md", "source": "skeleton"}
            bad_struct_ov = {"path": "architecture/other-part-02.md", "overflow_of": "architecture/struct.md", "source": "skeleton"}
            self.assertIsNotNone(_find_derived_slot(struct_derived, good_struct_ov))
            self.assertTrue(is_non_prose_node(good_struct_ov, struct_derived))
            self.assertIsNone(_find_derived_slot(struct_derived, bad_struct_ov))
            self.assertFalse(is_non_prose_node(bad_struct_ov, struct_derived))

    def test_load_plan_allocation_and_dag_fail_closed_on_non_list_and_empty_preview(self) -> None:
        """F2: load_plan_allocation rejects non-list/non-str values and verify_dag treats empty {} preview allocation as present."""
        with tempfile.TemporaryDirectory() as tmp, pipeline_skill_fixture(Path(tmp)) as (fc, resolver):
            ws = Path(tmp)
            repo = ContractRepository(REPO_ROOT)
            gw = UnifiedJevGateway()
            prev = app_ports.bind_ports(frame_catalog=fc)
            try:
                materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=repo,
                    jev_gateway=gw,
                    frame_catalog=fc,
                    asset_resolver=resolver,
                    run_id="f2-nonlist",
                )
            finally:
                if prev.get("frame_catalog") is not None:
                    app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
            alloc_path = layout_for(ws).path("plan_allocation")
            verifier = Stage4VerificationService(ws, contracts_repo=repo, gateway=gw)

            for bad_payload in (
                {"by_page": {}, "by_clause": {"C1": 123}},
                {"by_page": {}, "by_clause": {"C1": "NOT_A_LIST"}},
                {"by_page": {"a.md": [123]}, "by_clause": {}},
                {"by_page": {"a.md": "C1"}, "by_clause": {}},
            ):
                alloc_path.write_text(json.dumps(bad_payload), encoding="utf-8")
                with self.assertRaises(SchemaError) as ctx:
                    load_plan_allocation(ws)
                self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

                report = verifier.verify_dag()
                self.assertEqual(report.status, "FAIL")
                self.assertFalse(report.checks["DTG-04_clauses_covered"]["passed"])
                self.assertFalse(report.checks["DTG-04_clauses_covered"]["allocation_valid"])

            # Empty {} preview plan_allocation must not be skipped by truthiness in stage4_dag
            preview_path = layout_for(ws).path("tree_preview")
            preview_data = json.loads(preview_path.read_text(encoding="utf-8"))
            preview_data["plan_allocation"] = {}
            preview_path.write_text(json.dumps(preview_data, indent=2), encoding="utf-8")
            valid_nonempty = {"by_page": {"architecture/index.md": ["CL-1"]}, "by_clause": {"CL-1": ["architecture/index.md"]}}
            alloc_path.write_text(json.dumps(valid_nonempty), encoding="utf-8")
            report_empty_preview = verifier.verify_dag()
            self.assertEqual(report_empty_preview.status, "FAIL")
            self.assertFalse(report_empty_preview.checks["DTG-04_clauses_covered"]["passed"])
            self.assertFalse(report_empty_preview.checks["DTG-04_clauses_covered"]["allocation_valid"])


if __name__ == "__main__":
    unittest.main()
