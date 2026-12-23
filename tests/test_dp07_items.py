"""Offline tests for P08-26: DP-07 leaf checklist items judged by JEV first (SPEC_21 S21.4/S21.5)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.dispatch import DispatchPlan, assert_reviewer_not_leader
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage2_form_guards import CassetteJevTransport
from architect_framework.application.stages.stage4_dp07 import (
    apply_dp07_rework,
    build_dp07_checklist_items,
    dp07_settled_pages_passed,
    evaluate_dp07_checklist_items,
    evaluate_dp07_pages,
)
from architect_framework.application.stages.stage4_dp07_items import (
    MAX_EXCERPT_CHARS,
    extract_bounded_page_excerpt,
    resolve_leaf_dp07_spec,
)
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SecurityError
from architect_framework.domain.jev_cassette import CassetteMissError, cassette_question_key, deterministic_option_order
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_REST_BACKEND = REPO_ROOT / "tests" / "fixtures" / "projects" / "rest_backend"


class _Http429Error(RuntimeError):
    def __init__(self, retry_after: float) -> None:
        super().__init__("HTTP 429 Too Many Requests")
        self.status = 429
        self.reason = "http_4xx"
        self.retry_after = retry_after


def _make_passing_dp07_eval_dir(base_dir: Path) -> Path:
    """Create an offline DP-07 eval_dir whose cassette satisfies S21.5 accuracy/abstain thresholds."""
    eval_dir = base_dir / "eval_dp"
    dp_dir = eval_dir / "DP-07"
    dp_dir.mkdir(parents=True, exist_ok=True)
    src_cases = REPO_ROOT / "tests" / "eval" / "dp" / "DP-07" / "cases.jsonl"
    shutil.copy2(src_cases, dp_dir / "cases.jsonl")
    entries: list[str] = []
    for raw in src_cases.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        case = json.loads(raw)
        expected = str(case["expected"])
        opts = [str(o) for o in case["options"]]
        for seed in (0, 1):
            key = cassette_question_key("DP-07", case["subject"], opts, seed=seed)
            entries.append(json.dumps({"key": key, "choice": expected, "confidence": 0.92, "rationale": "eval replay"}))
    (dp_dir / "jev_cassette.jsonl").write_text("\n".join(entries) + "\n", encoding="utf-8")
    return eval_dir


def _page_text(title: str, *, extra: str = "") -> str:
    sections = [f"# {title}", ""]
    for idx in range(1, 9):
        sections.extend([f"## {idx}. Section {idx}", f"Verified details for {title} concern {idx}.", ""])
    if extra:
        sections.append(extra)
    return "\n".join(sections)


def _seed_workspace(ws: Path, pages: dict[str, str], *, extra_tree_nodes: list[dict[str, Any]] | None = None) -> None:
    (ws / ".aaf").mkdir(parents=True, exist_ok=True)
    (ws / "architecture").mkdir(parents=True, exist_ok=True)
    nodes = extra_tree_nodes or [
        {
            "path": rel,
            "source": "leaf",
            "leaf_skill_id": "skill.appendix",
            "checklist": ["Verify component ownership", "Confirm explicit failure boundary"],
            "completion_evidence": ["Referenced source symbols exist"],
            "validators": ["echo MUST_NEVER_RUN_VALIDATOR"],
        }
        for rel in sorted(pages)
    ]
    for rel, content in pages.items():
        target = ws / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (ws / ".aaf" / "tree-preview.json").write_text(json.dumps({"nodes": nodes}, indent=2), encoding="utf-8")


class TestDp07Items(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-dp07-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.ws = self.root / "ws"
        self.ws.mkdir(parents=True, exist_ok=True)
        self.repo = ContractRepository(REPO_ROOT)
        self.eval_dir = _make_passing_dp07_eval_dir(self.root)

    def test_leaf_checklist_and_completion_evidence_resolved_validators_never_executed(self) -> None:
        catalog = FrameCatalog(workspace_root=self.ws, plugin_root=REPO_ROOT)
        derived = catalog.derived()
        cat_leaves = [
            leaf
            for group in (derived.get("catalog") or {}).get("domains") or ()
            for leaf in (group.get("leaves") or ())
        ]
        appendix = next(leaf for leaf in cat_leaves if str(leaf.get("key", "")).endswith("appendix-architect"))
        sk_entry = derived["skeleton"]["domains"][appendix["key"]]
        skill_id = str(appendix["skill_id"])
        slot = next(s for s in sk_entry["slots"] if s.get("page_class") == "overview")
        rel = f"architecture/02-domains/10-documentation/core/appendix-architect/{slot['path'].lstrip('/')}"
        page_content = _page_text("Appendix Index")
        _seed_workspace(
            self.ws,
            {rel: page_content},
            extra_tree_nodes=[{"path": rel, "source": "leaf", "leaf_skill_id": skill_id, "page_class": slot["page_class"]}],
        )

        spec = resolve_leaf_dp07_spec(self.ws, rel, frame_catalog=catalog)
        self.assertTrue(spec["slot_checklist"])
        self.assertTrue(spec["completion_evidence"])
        self.assertTrue(spec["validators"])

        items = build_dp07_checklist_items(
            slot_checklist=spec["slot_checklist"],
            completion_evidence=spec["completion_evidence"],
        )
        self.assertTrue(any(i.kind == "slot_checklist" for i in items))
        self.assertTrue(any(i.kind == "completion_evidence" for i in items))

        def _batch_ok(payload: dict[str, Any]) -> dict[str, Any]:
            return {"results": [{"choice": "met", "confidence": 0.91} for _ in payload["questions"]]}

        gw = UnifiedJevGateway(transport_call=_batch_ok, rail_a=True, api_key="offline-test")
        with mock.patch("subprocess.run", side_effect=AssertionError("validators must never run")):
            report = evaluate_dp07_checklist_items(
                self.ws,
                self.repo,
                gw,
                self.ws / rel,
                environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
                eval_dir=self.eval_dir,
                frame_catalog=catalog,
            )
        self.assertEqual(report["effective_rail"], "rail_a")
        self.assertFalse(report["requires_reviewer"])
        self.assertEqual(report["validators_shown"], spec["validators"])

    def test_s12_bounded_redacted_excerpt_never_sends_whole_page_or_secrets(self) -> None:
        secret_a = "sk-" + "proj-secret_token_" + "1234567890abcdefghij"
        secret_b = "ghp_" + "abcdefghijklmnopqr" + "stuvwxyz1234567890"
        body = _page_text("Secrets Page", extra=f"## 9. Auth\nToken {secret_a} and {secret_b}.\n" + ("padding detail line\n" * 60))
        rel = "architecture/secrets.md"
        _seed_workspace(self.ws, {rel: body})

        excerpt = extract_bounded_page_excerpt(body, subject="Auth token check")
        self.assertLessEqual(len(excerpt), MAX_EXCERPT_CHARS)
        self.assertNotIn(secret_a, excerpt)
        self.assertNotIn(secret_b, excerpt)

        captured: list[dict[str, Any]] = []

        def _capture_batch(payload: dict[str, Any]) -> dict[str, Any]:
            captured.append(payload)
            return {"results": [{"choice": "met", "confidence": 0.9} for _ in payload["questions"]]}

        gw = UnifiedJevGateway(transport_call=_capture_batch, rail_a=True, api_key="offline-test")
        evaluate_dp07_checklist_items(
            self.ws,
            self.repo,
            gw,
            self.ws / rel,
            slot_checklist=["Auth check"],
            completion_evidence=["Boundary check"],
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
        )
        raw_outbound = json.dumps(captured)
        self.assertNotIn(secret_a, raw_outbound)
        self.assertNotIn(secret_b, raw_outbound)
        self.assertNotIn('"content"', raw_outbound)
        for q in captured[0]["questions"]:
            self.assertLessEqual(len(q["subject"]["excerpt"]), MAX_EXCERPT_CHARS)

    def test_batching_option_order_budget_429_retry_not_measured_and_cassette_miss(self) -> None:
        rel = "architecture/many.md"
        _seed_workspace(self.ws, {rel: _page_text("Many Checks")})
        checklist = [f"Requirement {idx:02d}" for idx in range(1, 26)]
        calls: list[dict[str, Any]] = []

        def _batch_transport(payload: dict[str, Any]) -> dict[str, Any]:
            calls.append(payload)
            return {"results": [{"choice": "met", "confidence": 0.9} for _ in payload["questions"]]}

        gw = UnifiedJevGateway(transport_call=_batch_transport, rail_a=True, api_key="offline-test")
        res = evaluate_dp07_checklist_items(
            self.ws,
            self.repo,
            gw,
            self.ws / rel,
            slot_checklist=checklist,
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
        )
        self.assertEqual([len(c["questions"]) for c in calls], [20, 5])
        self.assertEqual(res["effective_rail"], "rail_a")
        for c in calls:
            for q in c["questions"]:
                self.assertEqual(q["options"][-1], "abstain")
                self.assertEqual(set(q["options"]), {"met", "not_met", "abstain"})

        # Budget cap (max_calls_per_run=1 -> second chunk falls back to budget)
        gw_budget = UnifiedJevGateway(transport_call=_batch_transport, rail_a=True, api_key="offline-test", max_calls_per_run=1)
        res_budget = evaluate_dp07_checklist_items(
            self.ws,
            self.repo,
            gw_budget,
            self.ws / rel,
            slot_checklist=checklist,
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
        )
        self.assertEqual(res_budget["rail_fallback_reason"], "budget")
        self.assertTrue(res_budget["requires_reviewer"])

        # HTTP 429 retry once capped at 10.0s -> succeeds on retry
        attempts = {"count": 0}
        sleeps: list[float] = []

        def _flaky_429(payload: dict[str, Any]) -> dict[str, Any]:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise _Http429Error(retry_after=42.0)
            return {"choice": "met", "confidence": 0.9}

        gw_429 = UnifiedJevGateway(transport_call=_flaky_429, rail_a=True, api_key="offline-test")
        res_429 = evaluate_dp07_checklist_items(
            self.ws,
            self.repo,
            gw_429,
            self.ws / rel,
            slot_checklist=["Single item"],
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
            sleep_fn=sleeps.append,
        )
        self.assertEqual(sleeps, [10.0])
        self.assertEqual(res_429["effective_rail"], "rail_a")

        # Repeated 429 falls back cleanly to http_4xx
        def _always_429(_payload: dict[str, Any]) -> dict[str, Any]:
            raise _Http429Error(retry_after=0.0)

        gw_429_fail = UnifiedJevGateway(transport_call=_always_429, rail_a=True, api_key="offline-test")
        res_429_fail = evaluate_dp07_checklist_items(
            self.ws,
            self.repo,
            gw_429_fail,
            self.ws / rel,
            slot_checklist=["Single item"],
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
        )
        self.assertEqual(res_429_fail["rail_fallback_reason"], "http_4xx")
        self.assertEqual(res_429_fail["effective_rail"], "rail_b")

        # Missing eval cassette -> explicit not_measured
        empty_eval = self.root / "empty_eval"
        empty_eval.mkdir(parents=True, exist_ok=True)
        res_unmeasured = evaluate_dp07_checklist_items(
            self.ws,
            self.repo,
            gw,
            self.ws / rel,
            slot_checklist=["Single item"],
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=empty_eval,
        )
        self.assertEqual(res_unmeasured["rail_fallback_reason"], "not_measured")
        self.assertEqual(res_unmeasured["effective_rail"], "rail_b")

        # CassetteMissError must propagate
        cassette_gw = UnifiedJevGateway(transport_call=CassetteJevTransport({}), rail_a=True, api_key="")
        with self.assertRaises(CassetteMissError):
            evaluate_dp07_checklist_items(
                self.ws,
                self.repo,
                cassette_gw,
                self.ws / rel,
                slot_checklist=["Unrecorded item"],
                environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
                eval_dir=self.eval_dir,
            )

    def test_not_met_finding_verified_p08_03_section_rework_and_filtered_reviewer_dispatch(self) -> None:
        pages = {
            "architecture/overview.md": _page_text("Overview"),
            "architecture/api.md": _page_text("API Surface", extra="## 9. Failure Boundary\nEndpoint retry policy missing.\n"),
            "architecture/storage.md": _page_text("Storage Engine"),
        }
        _seed_workspace(self.ws, pages)

        def _mixed_transport(payload: dict[str, Any]) -> dict[str, Any]:
            results = []
            for q in payload["questions"]:
                path = q["subject"]["path"]
                if path.endswith("overview.md"):
                    results.append({"choice": "met", "confidence": 0.95})
                elif path.endswith("api.md") and q["item_id"] == "chk_01":
                    results.append({"choice": "not_met", "confidence": 0.91})
                elif path.endswith("api.md"):
                    results.append({"choice": "met", "confidence": 0.91})
                else:
                    results.append({"choice": "abstain", "confidence": 0.4})
            return {"results": results}

        gw = UnifiedJevGateway(transport_call=_mixed_transport, rail_a=True, api_key="offline-test")
        report = evaluate_dp07_pages(
            self.ws,
            self.repo,
            gw,
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
        )
        self.assertEqual(report["pages_met"], ["architecture/overview.md"])
        self.assertEqual(report["pages_not_met"], ["architecture/api.md"])
        self.assertEqual(report["pages_abstain"], ["architecture/storage.md"])
        self.assertEqual(report["reviewer_pages"], ["architecture/api.md", "architecture/storage.md"])
        self.assertNotIn("architecture/overview.md", report["reviewer_pages"])
        self.assertEqual(report["reviewer_job_count"], 1)
        self.assertEqual(report["reviewer_jobs"][0]["target_agent"], "spec-critic-agent")
        self.assertEqual(report["reviewer_jobs"][0]["executed_by"], "worker")
        self.assertEqual(len(report["findings"]), 1)

        finding = report["findings"][0]
        svc = Stage4VerificationService(self.ws, self.repo, gw, eval_dir=self.eval_dir)
        svc.verify_evidence(finding["evidence_quotes"][0], default_doc_path=finding["target_page"])

        rework = apply_dp07_rework(self.ws, report["findings"], run_id="run-dp07")
        self.assertEqual(rework["status"], "REWORK")
        self.assertEqual(len(rework["reopened"]), 1)
        self.assertIn("architecture/api.md", rework["target_sections"])
        self.assertTrue(rework["locked_sections"]["architecture/api.md"])
        rs_path = layout_for(self.ws).path("repair_state")
        repair_state = json.loads(rs_path.read_text(encoding="utf-8"))
        self.assertIn("architecture/api.md", repair_state["pending"])
        self.assertNotIn("architecture/overview.md", repair_state["pending"])

    def test_all_met_dispatches_zero_reviewer_jobs_and_leader_never_reviews(self) -> None:
        pages = {
            "architecture/overview.md": _page_text("Overview"),
            "architecture/orders.md": _page_text("Orders"),
        }
        _seed_workspace(self.ws, pages)

        with self.assertRaises(SecurityError) as ctx:
            assert_reviewer_not_leader("architect-leader")
        self.assertEqual(ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        # Author separation enforced by DispatchPlan
        plan = DispatchPlan(layout_for(self.ws), self.repo)
        with self.assertRaises(SecurityError):
            plan.review_subagent_jobs({"pages": ["architecture/orders.md"], "author_agent": "spec-critic-agent"})

        def _all_met(payload: dict[str, Any]) -> dict[str, Any]:
            return {"results": [{"choice": "met", "confidence": 0.94} for _ in payload["questions"]]}

        gw = UnifiedJevGateway(transport_call=_all_met, rail_a=True, api_key="offline-test")
        report = evaluate_dp07_pages(
            self.ws,
            self.repo,
            gw,
            environ={"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"},
            eval_dir=self.eval_dir,
        )
        self.assertEqual(report["effective_rail"], "rail_a")
        self.assertFalse(report["requires_reviewer"])
        self.assertEqual(report["reviewer_pages"], [])
        self.assertEqual(report["reviewer_job_count"], 0)
        self.assertEqual(report["reviewer_jobs"], [])
        self.assertTrue(dp07_settled_pages_passed(self.ws))
        self.assertEqual(CriticLineage(self.ws, self.repo).status()["state"], "PASSED")

    def test_rest_backend_fixture_reviewer_count_drops_with_cassette_vs_rail_b(self) -> None:
        self.assertTrue((FIXTURE_REST_BACKEND / "app" / "routes" / "orders.py").is_file())
        pages = {
            "architecture/overview.md": _page_text("Rest Backend Overview"),
            "architecture/orders.md": _page_text("Orders Route"),
            "architecture/db.md": _page_text("Database Layer"),
        }
        ws_off = self.root / "rest_off"
        ws_on = self.root / "rest_on"
        _seed_workspace(ws_off, pages)
        _seed_workspace(ws_on, pages)

        # Build deterministic CassetteJevTransport covering all checklist + completion_evidence items.
        cassette_entries: dict[str, dict[str, Any]] = {}
        for rel, content in pages.items():
            for idx, subj_text in enumerate(["Verify component ownership", "Confirm explicit failure boundary"], start=1):
                item_id = f"chk_{idx:02d}"
                subject = {
                    "path": rel,
                    "item_id": item_id,
                    "kind": "slot_checklist",
                    "item": subj_text,
                    "excerpt": extract_bounded_page_excerpt(content, subject=subj_text),
                }
                opts = deterministic_option_order(f"DP-07:{rel}:{item_id}", ("met", "not_met", "abstain"))
                key = cassette_question_key("DP-07", subject, opts)
                cassette_entries[key] = {"choice": "met", "confidence": 0.93, "rationale": "fixture cassette"}
            ev_text = "Referenced source symbols exist"
            ev_subj = {
                "path": rel,
                "item_id": "ev_01",
                "kind": "completion_evidence",
                "item": ev_text,
                "excerpt": extract_bounded_page_excerpt(content, subject=ev_text),
            }
            ev_opts = deterministic_option_order(f"DP-07:{rel}:ev_01", ("met", "not_met", "abstain"))
            cassette_entries[cassette_question_key("DP-07", ev_subj, ev_opts)] = {
                "choice": "met",
                "confidence": 0.93,
                "rationale": "fixture cassette",
            }

        gw_off = UnifiedJevGateway(rail_a=False)
        report_off = evaluate_dp07_pages(
            ws_off,
            self.repo,
            gw_off,
            environ={"AAF_DECISION_RAIL": "b"},
            eval_dir=self.eval_dir,
        )
        gw_on = UnifiedJevGateway(transport_call=CassetteJevTransport(cassette_entries), rail_a=True, api_key="")
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a", "AAF_DECISION_MODEL": "jev"}, clear=False):
            report_on = evaluate_dp07_pages(
                ws_on,
                self.repo,
                gw_on,
                eval_dir=self.eval_dir,
            )

        self.assertEqual(report_off["reviewer_job_count"], 1)
        self.assertEqual(len(report_off["reviewer_pages"]), 3)
        self.assertEqual(report_on["reviewer_job_count"], 0)
        self.assertEqual(report_on["reviewer_pages"], [])
        self.assertLess(report_on["reviewer_job_count"], report_off["reviewer_job_count"])


if __name__ == "__main__":
    unittest.main()
