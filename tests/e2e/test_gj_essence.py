"""GJ-ESSENCE-01: v4 essence end-to-end journey on extended documents_only_brief (SPEC_14 S14.10, P08-20, tier T2)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Mapping
from unittest import mock

from architect_framework.application.change.rework import reopen_for_findings
from architect_framework.application.change.section_patch import parse_sections
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage1_anchors import anchor_rehashes, make_anchor
from architect_framework.application.stages.stage2_allocation import MAX_CLAUSES_PER_PAGE
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.stages.stage_runner import clear_stage_execution
from architect_framework.interfaces.cli.main import main as cli_main
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.e2e.projects import materialize
from tests.e2e.test_decision_ladder_flow import verdict_worker
from tests.e2e.test_gj1_fresh_project_to_finalized import SECTIONS, _TOPIC_WORDS, _section_prose
from tests.e2e.test_stage1_audit_flow import audit_worker

CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "documents_only_brief"))
PAGE_CIT02 = "architecture/01-global-strategy/00-context/problem-brief-and-goals.md"
PAGE_CIT03 = "architecture/01-global-strategy/01-requirements/quality-attributes.md"
PAGE_DUP_A = "architecture/02-domains/01-business/appointments/solution-architect/00-overview.md"
PAGE_DUP_B = "architecture/02-domains/01-business/reminders/solution-architect/00-overview.md"


def _dup_section_prose(sec_idx: int, ctx: str) -> str:
    """Unique per-section prose parameterized only by `ctx`, yielding >=0.85 Jaccard between renamed module copies."""
    sentences: list[str] = []
    n_words = len(_TOPIC_WORDS)
    for j in range(6):
        w = [_TOPIC_WORDS[(sec_idx * 13 + j * 5 + k * 3) % n_words] for k in range(8)]
        sentences.append(
            f"Rule {sec_idx}.{j + 1} in {ctx} coordinates {w[0]} {w[1]} {w[2]} transitions, "
            f"enforces {w[3]} {w[4]} boundaries across {ctx}, and verifies {w[5]} {w[6]} {w[7]} state invariants."
        )
    return " ".join(sentences)


class _ProgressCheckingDriver(HostDriver):
    """HostDriver verifying every run tool result matches `architect_runs_observe` progress."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.progress_checks: list[tuple[str, str]] = []

    def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        res = super().call(tool, **arguments)
        if tool in {
            "architect_run_start",
            "architect_run_step",
            "architect_job_complete",
            "architect_ask_user",
            "architect_run_finalize",
        }:
            view = res.get("user_view") or {}
            line = view.get("progress")
            assert isinstance(line, str) and line.strip(), f"{tool} missing user_view.progress: {res}"
            obs = super().call("architect_runs_observe")
            obs_line = (obs.get("user_view") or {}).get("progress")
            assert line == obs_line, f"{tool} progress {line!r} != observe {obs_line!r}"
            if "progress" in res and "progress" in obs:
                assert res["progress"] == obs["progress"], f"{tool} structured progress mismatch"
            self.progress_checks.append((tool, line))
        return res


def _build_page(
    path: str,
    *,
    clauses: list[Mapping[str, Any]],
    alloc: Mapping[str, Any],
    rework_mode: bool = False,
    purpose_override: str | None = None,
    overrides: Mapping[int, str] = (),
) -> str:
    owned = set(alloc.get("by_page", {}).get(path) or [])
    picked = [c for c in clauses if c["clause_id"] in owned] or clauses[:1]
    evidence = "\n".join(f"- {c['clause_id']}: {c['summary']}" for c in picked)
    blocks: list[str] = []
    for idx, title in enumerate(SECTIONS, 1):
        if idx in overrides:
            body = overrides[idx]
        elif idx == 1 and purpose_override is not None:
            body = purpose_override
        else:
            body = _section_prose(path, title)
        blocks.append(f"## {idx}. {title}\n\n{body}\n")
    tag = "reworked" if rework_mode else "initial"
    return f"# Page ({tag}): {path}\n\n" + "\n".join(blocks) + f"\n### Evidence\n\n{evidence}\n"


def _essence_wave_worker(state: dict[str, Any]) -> Any:
    def _work(action: Mapping[str, Any], project: Path) -> WorkerResult:
        job_input = action["details"]["input"]
        ledger = json.loads((project / job_input["ledger"]).read_text(encoding="utf-8"))
        alloc = json.loads((project / ".aaf" / "plan-allocation.json").read_text(encoding="utf-8"))
        clauses = ledger["normative_clauses"]
        rework = bool(state["rework"])
        pages: dict[str, str] = {}
        for rel in job_input["pages"]:
            overrides: dict[int, str] = {}
            purpose_ov = "TAMPERED NON-TARGET PURPOSE BY WORKER." if rework and rel in (PAGE_CIT02, PAGE_CIT03) else None
            if rel == PAGE_CIT02:
                origin_ref = "docs/requirements.md#L3" if rework else "SRC-X.md#L9"
                overrides[4] = (
                    "Traceability table for booking rules.\n\n"
                    "| Rule | Origin |\n"
                    "| --- | --- |\n"
                    f"| Free slot check | {origin_ref} |"
                )
            elif rel == PAGE_CIT03:
                metric_note = "[Target Budget: booking_p95_ms]" if rework else "p95 target"
                overrides[8] = (
                    "Latency budgets for booking operations.\n\n"
                    "| Metric | Value | Notes |\n"
                    "| --- | --- | --- |\n"
                    f"| Booking latency | 200 ms | {metric_note} |"
                )
            elif rel in (PAGE_DUP_A, PAGE_DUP_B) and (rel == PAGE_DUP_B or not rework):
                ctx_name = "appointments" if rel == PAGE_DUP_A else "reminders"
                for sec_idx in range(1, 11):
                    overrides[sec_idx] = _dup_section_prose(sec_idx, ctx_name)
            pages[rel] = _build_page(
                rel,
                clauses=clauses,
                alloc=alloc,
                rework_mode=rework,
                purpose_override=purpose_ov,
                overrides=overrides,
            )
        return WorkerResult(
            pages=pages,
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(pages)},
        )

    return _work


def _locked_section_bytes(text: str, *, excluded_id: str) -> dict[str, bytes]:
    return {
        sec.section_id: sec.text.encode("utf-8")
        for sec in parse_sections(text)
        if sec.section_id != excluded_id
    }


class GjEssenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-essence-")
        self.addCleanup(self._tmp.cleanup)
        self.key_store = Path(self._tmp.name) / "key-store"
        self.project = materialize("documents_only_brief", Path(self._tmp.name), variant="essence")
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)

    def test_gj_essence_01_full_journey_per_job(self) -> None:
        with mock.patch.dict(os.environ, {"AAF_KEY_STORE": str(self.key_store)}):
            KeyProvider.install(RunKeyStore(self.project).durable_run_key())
            self._assert_journey()

    def _assert_journey(self) -> None:
        state = {"rework": False}

        def _decide_solution_architect(action: Mapping[str, Any], project: Path) -> WorkerResult:
            cands = action["details"]["input"].get("candidates") or []
            pick = next((i for i, c in enumerate(cands) if c.get("key") == "solution-architect"), 0)
            return verdict_worker(pick=pick)(action, project)

        workers = {
            "decide": _decide_solution_architect,
            "audit": audit_worker(),
            "wave": _essence_wave_worker(state),
            "review": critic_worker(),
        }
        driver = _ProgressCheckingDriver(
            self.project,
            workers=workers,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="per_job",
        )

        # Drive through Stage 0, Stage 1, and Stage 2 up to approval gate.
        steps_s2 = driver.drive(
            goal="document clinic booking",
            profile="seed",
            max_steps=25,
            stop_states=("STAGE2_AWAITING_TREE_APPROVAL",),
        )
        self.assertEqual(steps_s2[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")

        # Step 1 (Stage 1): diagrams (incl. PlantUML actor) + table rows with line-exact anchors.
        units = json.loads((self.project / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
        items = [it for u in units for it in u["structure"]]
        mermaid_nodes = {it["name"]: it for it in items if it["kind"] == "diagram_node" and it.get("diagram_kind") == "C4Container"}
        mermaid_edges = [it for it in items if it["kind"] == "diagram_edge" and it.get("diagram_kind") == "C4Container"]
        self.assertEqual(set(mermaid_nodes), {"patient", "booking_web", "booking_api", "booking_db"})
        self.assertEqual(len(mermaid_edges), 3)

        puml_nodes = {it["name"]: it for it in items if it["kind"] == "diagram_node" and it.get("diagram_kind") == "plantuml"}
        puml_edges = [it for it in items if it["kind"] == "diagram_edge" and it.get("diagram_kind") == "plantuml"]
        self.assertEqual(puml_nodes["Patient"]["shape"], "actor")
        self.assertEqual(puml_nodes["FrontDesk"]["shape"], "actor")
        self.assertEqual(puml_nodes["BookingAPI"]["shape"], "participant")
        self.assertEqual(len(puml_edges), 2)

        table_rows = [it for it in items if it["kind"] == "table_row"]
        self.assertEqual(len(table_rows), 4)
        for anchored in [*mermaid_nodes.values(), *mermaid_edges, *puml_nodes.values(), *puml_edges, *table_rows]:
            self.assertEqual(anchored["anchor"], f"{anchored['file']}#L{anchored['line_start']}")
            self.assertTrue(anchor_rehashes(self.project, make_anchor(anchored["file"], anchored["line_start"], anchored["line_end"], anchored["sha256"])))

        # Step 2 (Stage 2): overflowing page split into -part-02, 0 unallocated, preview counts match.
        preview = json.loads((self.project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        alloc = json.loads((self.project / ".aaf" / "plan-allocation.json").read_text(encoding="utf-8"))
        overflow_nodes = [n for n in preview["nodes"] if n.get("overflow_of")]
        self.assertTrue(any(n["path"].endswith("-part-02.md") for n in overflow_nodes), overflow_nodes)
        self.assertTrue(all(len(n["clause_ids"]) <= MAX_CLAUSES_PER_PAGE for n in preview["nodes"]))
        self.assertEqual(alloc["unallocated_count"], 0)
        self.assertEqual(preview["totals"]["unallocated"], 0)
        self.assertEqual(preview["totals"]["clauses"], alloc["clause_count"])
        approve_view = next(
            t["response"]["user_view"]
            for t in reversed(driver.transcript)
            if isinstance(t.get("response"), dict) and (t["response"].get("user_view") or {}).get("plan")
        )
        self.assertEqual(approve_view["plan"]["totals"]["pages"], preview["totals"]["pages"])

        # Step 3 (Stage 3, Round 1): drive to STAGE4_VERIFICATION_AND_JEV on per_job (Task calls).
        steps_s3 = driver.drive_on(max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps_s3[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        self.assertTrue(driver.host_calls)
        self.assertEqual({tool for tool, _ in driver.host_calls}, {"Task"})

        # Step 4 (Stage 4, Round 1): CIT-02, CIT-03, and DTG-08 near-duplicate findings with lines.
        stage4_r1 = driver.call("architect_run_step")
        self.assertEqual(stage4_r1["stage_output"]["status"], "VERIFICATION_FAILED")
        self.assertEqual(stage4_r1["stage_output"]["dag_status"], "FAIL")
        with self.assertRaises(ToolError):
            driver.call("architect_run_finalize")

        dag_r1 = Stage4VerificationService(self.project).verify_dag()
        self.assertEqual(dag_r1.status, "FAIL")
        self.assertFalse(dag_r1.checks["DTG-09_no_reference_leaks"]["passed"])
        self.assertFalse(dag_r1.checks["DTG-08_no_clones"]["passed"])
        cit02_hit = next(v for v in dag_r1.violations if "CIT-02" in v and PAGE_CIT02 in v)
        cit03_hit = next(v for v in dag_r1.violations if "CIT-03" in v and PAGE_CIT03 in v)
        dtg08_hit = next(v for v in dag_r1.violations if v.startswith("DTG-08 ") and PAGE_DUP_A in v and PAGE_DUP_B in v)
        self.assertIn("SRC-X.md#L9", cit02_hit)
        self.assertIn("200 ms", cit03_hit)
        self.assertTrue(dtg08_hit)
        dtg08_finding = next(f for f in dag_r1.findings if f["check_id"] == "DTG-08")
        self.assertEqual(dtg08_finding["page"], PAGE_DUP_A)

        cit02_line = int(re.search(rf"{re.escape(PAGE_CIT02)}:(\d+)", cit02_hit).group(1))  # type: ignore[union-attr]
        cit03_line = int(re.search(rf"{re.escape(PAGE_CIT03)}:(\d+)", cit03_hit).group(1))  # type: ignore[union-attr]

        # Step 5 (Rework): non-target section bytes stay identical while targets are fixed; Round 2 PASS -> VERIFIED.
        pre_p1 = (self.project / PAGE_CIT02).read_bytes().decode("utf-8")
        pre_p2 = (self.project / PAGE_CIT03).read_bytes().decode("utf-8")
        locked_p1 = _locked_section_bytes(pre_p1, excluded_id="4-responsibilities")
        locked_p2 = _locked_section_bytes(pre_p2, excluded_id="8-quality")

        reopen_plan = reopen_for_findings(
            self.project,
            [
                {"target_page": PAGE_CIT02, "line": cit02_line, "severity": "major", "error_code": "CIT-02", "message": "Fix Origin"},
                {"target_page": PAGE_CIT03, "line": cit03_line, "severity": "major", "error_code": "CIT-03", "message": "Fix 200 ms"},
                {"target_page": dtg08_finding["page"], "severity": "major", "error_code": "DTG-08", "message": "De-duplicate page"},
            ],
            run_id=driver.server.fsm.ensure_run_id(),
        )
        self.assertEqual(reopen_plan["target_sections"][PAGE_CIT02], ["4-responsibilities"])
        self.assertEqual(reopen_plan["target_sections"][PAGE_CIT03], ["8-quality"])
        clear_stage_execution(self.project)
        driver.server.fsm.transition_to(
            "STAGE3_WAVE_AUTHORING",
            "Reopen failing sections for Stage 4 rework",
            expected_version=driver.server.fsm.state_version,
        )

        state["rework"] = True
        steps_rework = driver.drive_on(max_steps=15, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps_rework[-1].state, "STAGE4_VERIFICATION_AND_JEV")

        post_p1_bytes = (self.project / PAGE_CIT02).read_bytes()
        post_p2_bytes = (self.project / PAGE_CIT03).read_bytes()
        post_p1 = post_p1_bytes.decode("utf-8")
        post_p2 = post_p2_bytes.decode("utf-8")
        self.assertNotIn("TAMPERED NON-TARGET PURPOSE", post_p1)
        self.assertNotIn("TAMPERED NON-TARGET PURPOSE", post_p2)
        self.assertEqual(_locked_section_bytes(post_p1, excluded_id="4-responsibilities"), locked_p1)
        self.assertEqual(_locked_section_bytes(post_p2, excluded_id="8-quality"), locked_p2)
        self.assertIn("docs/requirements.md#L3", post_p1)
        self.assertIn("[Target Budget: booking_p95_ms]", post_p2)

        finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self.assertEqual(finalized["core_assurance"], "PASS")
        self.assertTrue(driver.progress_checks)

        # Offline verify CLI (with KeyProvider reset to force durable key reload) returns exit code 0 and VERIFIED.
        KeyProvider.reset()
        out = io.StringIO()
        with redirect_stdout(out):
            exit_code = cli_main(["verify", str(self.project)])
        self.assertEqual(exit_code, 0, out.getvalue())
        verify_doc = json.loads(out.getvalue())
        self.assertEqual(verify_doc["status"], "VERIFIED")
        self.assertEqual(verify_doc["receipt"]["status"], "VERIFIED")
        self.assertEqual(hashlib.sha256(post_p1_bytes).hexdigest(), hashlib.sha256((self.project / PAGE_CIT02).read_bytes()).hexdigest())
        self.assertEqual(hashlib.sha256(post_p2_bytes).hexdigest(), hashlib.sha256((self.project / PAGE_CIT03).read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
