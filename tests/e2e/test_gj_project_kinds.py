"""GJ-KINDS-01 (P08-22): every kind of project through FINALIZED_DONE with VERIFIED receipt (SPEC_03, SPEC_11, SPEC_21)."""

from __future__ import annotations

from collections import Counter
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.document_language import write_document_language
from architect_framework.application.stages.stage1_anchors import anchor_rehashes
from architect_framework.application.stages.stage2_derived_plan import build_derived_frames, expand_slot_variants
from architect_framework.application.stages.stage2_solver import (
    PlanInputs, _evidence_of, _fill, _modules_of, _owns_root, resolve_slot_path,
)
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.conditions import PlanFacts, evaluate_condition
from architect_framework.domain.models.agent_roles import ROLE_TOKENS
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver, WorkerResult
from tests.e2e.projects import KIND_PROJECTS, materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.test_page_class_catalog import NINE_APPROVED_CLASSES

GOLDEN_KINDS_DIR = Path(__file__).resolve().parent / "golden" / "kinds"
CORPUS_BY_ID = {p.id: p for p in load_corpus()}
SCRIPTED_KIND_CONTEXTS = {
    "versioned_api": "books",
    "monorepo_services": "orders-api, billing-worker",
    "cli_library": "metricflow",
    "data_pipeline": "orders",
    "infra_only": "platform",
    "event_driven": "payments",
    "empty_idea": "reading_list",
    "vietnamese_brief": "booking, requirements, glossary",
}
EXPECTED_CLASS_EVIDENCE_KINDS: dict[str, tuple[str, ...]] = {
    "ui_screen_flow": ("frontend_app",),
    "cli_command": ("cli_library",),
    "library_api": ("cli_library", "monorepo_services"),
    "data_pipeline": ("data_pipeline",),
    "infrastructure_topology": ("infra_only", "monorepo_services"),
    "operations_runbook": ("infra_only", "monorepo_services"),
    "integration_contract": ("monorepo_services", "event_driven"),
    "data_classification": ("data_pipeline", "monorepo_services", "event_driven", "vietnamese_brief"),
    "glossary": ("documents_only_brief", "monorepo_services", "vietnamese_brief"),
}
_VIETNAMESE_DIACRITIC_RE = re.compile(r"[^\x00-\x7F]")

# Shared per-session cache so full-suite execution runs each of the 11 project journeys once,
# keeping every individual test well within pytest's 240s per-test timeout.
_RUN_CACHE: dict[str, dict[str, Any]] = {}


def golden_path_for(kind: str) -> Path:
    return GOLDEN_KINDS_DIR / f"{kind}.json"


def read_golden_kind(kind: str) -> dict[str, Any]:
    return dict(json.loads(golden_path_for(kind).read_text(encoding="utf-8")))


def _pick_answer(kind: str, question: Mapping[str, Any]) -> str:
    qid = str(question.get("question_id") or "")
    if qid == "approve_tree":
        return "approve"
    if qid == "document_language":
        return "vi" if kind == "vietnamese_brief" else "en"
    if qid == "contexts":
        if kind in CORPUS_BY_ID:
            return scripted_contexts(CORPUS_BY_ID[kind])
        return SCRIPTED_KIND_CONTEXTS[kind]
    options = question.get("options") or []
    for option in options:
        option_id = str(option.get("option_id") or "")
        if option_id and option_id != "none_of_these":
            return option_id
    return str(options[0]["option_id"]) if options else f"{kind} clarification"


def _evaluate_plan_when_conditions(
    workspace: Path, tree: Mapping[str, Any], passport: Mapping[str, Any], ledger: Mapping[str, Any],
) -> tuple[int, list[dict[str, str]], list[str]]:
    """Re-evaluate every planned node's slot `when` condition against that project's evidence."""
    layout = layout_for(workspace)
    derived_root = layout.path("derived_dir")
    catalog_digest = str(tree.get("catalog_digest") or "")
    derived_dir = derived_root / catalog_digest if catalog_digest else next(d for d in sorted(derived_root.iterdir()) if d.is_dir())
    skeleton = json.loads((derived_dir / "skeleton.json").read_text(encoding="utf-8"))
    catalog = json.loads((derived_dir / "catalog.json").read_text(encoding="utf-8"))

    contexts = sorted(set(str(c) for c in ((tree.get("inputs") or {}).get("contexts") or [])))
    level = str(tree.get("profile") or "standard")
    inputs = PlanInputs(
        frames=[],
        skeleton={**skeleton, "catalog": catalog},
        role_tokens={str(k): str(v) for k, v in ROLE_TOKENS.items()},
        selected_skills=[str(s["skill_id"]) for s in (passport.get("skills") or []) if isinstance(s, Mapping) and s.get("skill_id")],
        contexts=contexts,
        ledger_modules=ledger.get("modules") or {},
        level=level,
        workspace_root=workspace,
        variants=passport.get("variants") if isinstance(passport.get("variants"), dict) else None,
        catalog_digest=catalog_digest,
    )
    global_facts = PlanFacts(len(contexts), _evidence_of(inputs, contexts), level)
    by_id = build_derived_frames(inputs)

    global_cfg = skeleton.get("global") or {}
    if global_cfg:
        raw_skeleton_slots = [s for b in (global_cfg.get("bands") or []) for s in (b.get("slots") or [])]
    else:
        raw_skeleton_slots = list(skeleton.get("slots") or [])
    skeleton_slots: dict[tuple[str, str], tuple[str, PlanFacts]] = {}
    for slot in raw_skeleton_slots:
        raw_path = str(slot.get("path") or "")
        path_tmpl = raw_path if (not global_cfg or raw_path.startswith("architecture/")) else f"architecture/{raw_path}"
        when_expr = str(slot.get("when") if slot.get("when") is not None else "always")
        cardinality = slot.get("cardinality")
        ctxs = contexts if cardinality == "per_context" else [""]
        for expanded in expand_slot_variants({**slot, "path": path_tmpl}, inputs, inputs.variants or {}):
            for ctx in ctxs:
                resolved = _fill(str(expanded.get("path") or ""), {"context": ctx} if ctx else {})
                if resolved is None:
                    continue
                facts = PlanFacts(len(_modules_of(inputs, ctx)), _evidence_of(inputs, [ctx]), level) if ctx else global_facts
                skeleton_slots.setdefault((resolved, ctx), (when_expr, facts))

    frame_slots: dict[tuple[str, str, str], tuple[str, PlanFacts]] = {}
    for skill_id, frame in by_id.items():
        if frame.get("kind") != "domain":
            continue
        root = _owns_root(frame)
        if not root:
            continue
        slots = ((frame.get("workspace") or {}).get("slots") or []) if isinstance(frame.get("workspace"), Mapping) else []
        for ctx in contexts:
            mods = _modules_of(inputs, ctx)
            ctx_facts = PlanFacts(len(mods), _evidence_of(inputs, [ctx]), level)
            for slot in slots:
                when_expr = str(slot.get("when") if slot.get("when") is not None else "always")
                repeat = slot.get("repeat")
                mod_list = mods if repeat == "per_module" else [None]
                for expanded in expand_slot_variants(slot, inputs, inputs.variants or {}):
                    exp_rel = str(expanded.get("path") or "")
                    for mod in mod_list:
                        values = {"submodule": ctx, **({"module": mod} if mod else {})}
                        resolved = _fill(f"{root}/{exp_rel}", values)
                        if resolved is not None:
                            frame_slots.setdefault((skill_id, resolved, ctx), (when_expr, ctx_facts))
            for output in frame.get("required_outputs") or []:
                resolved = _fill(str(output.get("path") or ""), {"submodule": ctx})
                if resolved is not None:
                    when_expr = str(output.get("when") if output.get("when") is not None else "always")
                    frame_slots.setdefault((skill_id, resolved, ctx), (when_expr, ctx_facts))

    task_slots: dict[tuple[str, str], tuple[str, PlanFacts]] = {}
    for skill_id, frame in by_id.items():
        if frame.get("kind") != "task":
            continue
        for raw_output in frame.get("required_outputs") or []:
            for output in expand_slot_variants(raw_output, inputs, inputs.variants or {}):
                resolved = resolve_slot_path(str(output.get("path") or ""), inputs)
                when_expr = str(output.get("when") if output.get("when") is not None else "always")
                task_slots.setdefault((skill_id, resolved), (when_expr, global_facts))

    checked = 0
    false_when_nodes: list[dict[str, str]] = []
    unmatched_nodes: list[str] = []
    for node in tree.get("nodes") or []:
        path = str(node.get("overflow_of") or node.get("path") or "")
        src = str(node.get("source") or "")
        ctx = str(node.get("context") or "")
        owner = str(node.get("owner_skill") or "")
        match: tuple[str, PlanFacts] | None = None
        if src == "skeleton":
            match = skeleton_slots.get((path, ctx)) or skeleton_slots.get((path, ""))
        elif src == "frame":
            match = frame_slots.get((owner, path, ctx))
        elif src == "task":
            match = task_slots.get((owner, path))
        if match is None:
            unmatched_nodes.append(f"{src}:{owner}:{path}")
            continue
        when_expr, facts = match
        checked += 1
        if not evaluate_condition(when_expr, facts):
            false_when_nodes.append({"path": path, "owner_skill": owner, "when": when_expr})

    return checked, false_when_nodes, unmatched_nodes


def _run_kind_to_finalized(kind: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"aaf-gj-kinds-{kind}-") as tmp:
        project = materialize(kind, Path(tmp))
        layout = layout_for(project)
        if kind != "vietnamese_brief":
            write_document_language("en", project)

        driver = HostDriver(project, workers=WORKERS, answers={"approve_tree": "approve"})
        pre_plan_asks: list[dict[str, Any]] = []
        orig_answer = driver.answer

        def scripted_answer(question: Mapping[str, Any]) -> dict[str, Any]:
            qid = str(question.get("question_id") or "")
            if not layout.path("tree_preview").exists():
                pre_plan_asks.append({
                    "question_id": qid, "type": str(question.get("type") or ""),
                    "tree_preview_exists": layout.path("tree_preview").exists(),
                    "architecture_exists": (project / "architecture").exists(),
                })
            driver.answers[qid] = _pick_answer(kind, question)
            return orig_answer(question)

        driver.answer = scripted_answer  # type: ignore[method-assign]
        steps = driver.drive(
            goal=f"Document the {kind.replace('_', ' ')} project", profile="standard",
            max_steps=45, stop_states=("STAGE4_VERIFICATION_AND_JEV", "FINALIZED_DONE"),
        )
        if steps[-1].state == "STAGE4_VERIFICATION_AND_JEV":
            final_res = finalize_after_critic(driver)
            final_state = str(final_res.get("state") or "")
        else:
            final_state = str(steps[-1].state or "")

        receipt_exists = layout.path("completion_receipt").is_file()
        receipt_verify = Stage4VerificationService(project).verify_completion_receipt() if receipt_exists else {"status": "MISSING", "verdict": "MISSING"}

        dp01_path = layout.path("decisions_dir") / "DP-01.json"
        dp01 = json.loads(dp01_path.read_text(encoding="utf-8")) if dp01_path.is_file() else {}
        passport = json.loads(layout.path("project_passport").read_text(encoding="utf-8"))
        ledger = json.loads(layout.path("canonical_ledger").read_text(encoding="utf-8"))
        tree = json.loads(layout.path("tree_preview").read_text(encoding="utf-8"))

        checked_when, false_when, unmatched_nodes = _evaluate_plan_when_conditions(project, tree, passport, ledger)

        clauses = list(ledger.get("normative_clauses") or [])
        clause_checks = [
            {
                "clause_id": c.get("clause_id"), "summary": str(c.get("summary") or ""),
                "anchors": list(c.get("anchors") or []),
                "anchors_rehash": bool(c.get("anchors")) and all(anchor_rehashes(project, a) for a in (c.get("anchors") or [])),
            }
            for c in clauses
        ]
        nodes = list(tree.get("nodes") or [])
        skipped_when_paths = [str(s.get("path") or "") for s in (tree.get("skipped") or []) if str(s.get("reason") or "").startswith("when: ")]
        selected_domains = [str(s["skill_id"]) for s in (passport.get("skills") or []) if isinstance(s, Mapping) and s.get("skill_id")]
        golden = {
            "kind": kind, "primary_skill": str(passport.get("primary") or ""), "selected_domains": selected_domains,
            "page_count": len(nodes),
            "page_counts_by_class": dict(sorted(Counter(str(n.get("page_class") or "") for n in nodes).items())),
            "page_counts_by_wave": dict(sorted(Counter(str(n.get("wave", 0)) for n in nodes).items())),
        }
        summary = {
            "kind": kind, "final_state": final_state, "receipt_exists": receipt_exists,
            "receipt_verify": receipt_verify, "pre_plan_asks": pre_plan_asks, "dp01": dp01,
            "passport_decision": dict(passport.get("decision") or {}),
            "planned_classes": sorted({str(n.get("page_class") or "") for n in nodes}),
            "planned_paths": [str(n.get("path") or "") for n in nodes],
            "skipped_when_paths": skipped_when_paths, "checked_when_count": checked_when,
            "false_when_nodes": false_when, "unmatched_nodes": unmatched_nodes, "clause_checks": clause_checks,
            "evidence_tokens": sorted({str(t) for m in (ledger.get("modules") or {}).values() if isinstance(m, Mapping) for t in (m.get("evidence_tokens") or [])}),
            "golden": golden,
        }
        _RUN_CACHE[kind] = summary
        return summary


def ensure_kind_run(kind: str) -> dict[str, Any]:
    if kind not in _RUN_CACHE:
        return _run_kind_to_finalized(kind)
    return _RUN_CACHE[kind]


class ProjectKindsPerKindTests(unittest.TestCase):
    """Run each of the 11 project kinds to FINALIZED_DONE and verify per-kind ACs under the 240s test budget."""

    def _assert_kind_passes_per_kind_acs(self, kind: str) -> dict[str, Any]:
        run = ensure_kind_run(kind)
        self.assertEqual(run["final_state"], "FINALIZED_DONE", f"{kind} did not finalize")
        self.assertTrue(run["receipt_exists"], f"{kind} missing completion receipt")
        self.assertEqual(run["receipt_verify"].get("status"), "VERIFIED", f"{kind} receipt: {run['receipt_verify']}")
        self.assertEqual(run["receipt_verify"].get("verdict"), "VERIFIED", f"{kind} verdict: {run['receipt_verify']}")

        dp01 = run["dp01"]
        src = str(dp01.get("decision_source") or "")
        self.assertIn(src, ("deterministic", "rail_a", "rail_b", "person"), f"{kind} dp01 source={src!r}")
        self.assertNotEqual(src, "default", f"{kind} DP-01 must never default")
        self.assertNotEqual((run["passport_decision"] or {}).get("origin"), "default")
        if src != "person":
            self.assertTrue(bool(dp01.get("evidence_quotes") or dp01.get("evidence")), f"{kind} DP-01 source={src!r} lacked evidence/quotes: {dp01}")

        self.assertGreater(run["checked_when_count"], 0, f"{kind} checked zero planned nodes")
        self.assertEqual(run["unmatched_nodes"], [], f"{kind} unmatched nodes: {run['unmatched_nodes']}")
        self.assertEqual(run["false_when_nodes"], [], f"{kind} false when planned: {run['false_when_nodes']}")
        self.assertEqual(set(run["planned_paths"]) & set(run["skipped_when_paths"]), set(), f"{kind} skipped-when path appeared in plan")

        self.assertTrue(golden_path_for(kind).is_file(), f"missing golden file for {kind}: {golden_path_for(kind)}")
        self.assertEqual(run["golden"], read_golden_kind(kind), f"{kind} golden mismatch")
        return run

    def test_kind_01_rest_backend(self) -> None:
        self._assert_kind_passes_per_kind_acs("rest_backend")

    def test_kind_02_frontend_app(self) -> None:
        self._assert_kind_passes_per_kind_acs("frontend_app")

    def test_kind_03_documents_only_brief(self) -> None:
        self._assert_kind_passes_per_kind_acs("documents_only_brief")

    def test_kind_04_versioned_api(self) -> None:
        self._assert_kind_passes_per_kind_acs("versioned_api")

    def test_kind_05_monorepo_services(self) -> None:
        self._assert_kind_passes_per_kind_acs("monorepo_services")

    def test_kind_06_cli_library(self) -> None:
        self._assert_kind_passes_per_kind_acs("cli_library")

    def test_kind_07_data_pipeline(self) -> None:
        self._assert_kind_passes_per_kind_acs("data_pipeline")

    def test_kind_08_infra_only(self) -> None:
        self._assert_kind_passes_per_kind_acs("infra_only")

    def test_kind_09_event_driven(self) -> None:
        self._assert_kind_passes_per_kind_acs("event_driven")

    def test_kind_10_empty_idea(self) -> None:
        run = self._assert_kind_passes_per_kind_acs("empty_idea")
        clarifications = [a for a in run["pre_plan_asks"] if a["type"] == "CLARIFICATION"]
        self.assertTrue(clarifications, f"empty_idea never asked CLARIFICATION: {run['pre_plan_asks']}")
        self.assertTrue(all(not a["tree_preview_exists"] and not a["architecture_exists"] for a in clarifications))

    def test_kind_11_vietnamese_brief(self) -> None:
        run = self._assert_kind_passes_per_kind_acs("vietnamese_brief")
        vi_clauses = [c for c in run["clause_checks"] if _VIETNAMESE_DIACRITIC_RE.search(c["summary"])]
        self.assertTrue(vi_clauses, f"no Vietnamese clauses harvested: {run['clause_checks']}")
        self.assertTrue(all(c["anchors_rehash"] for c in vi_clauses), f"bad anchors: {vi_clauses}")


class ProjectKindsJourneyTests(unittest.TestCase):
    """AC1-AC7 cross-kind assertions for GJ-KINDS-01."""

    def test_every_kind_reaches_finalized_verified(self) -> None:
        for kind in KIND_PROJECTS:
            run = ensure_kind_run(kind)
            self.assertEqual(run["final_state"], "FINALIZED_DONE", kind)
            self.assertTrue(run["receipt_exists"], kind)
            self.assertEqual(run["receipt_verify"].get("status"), "VERIFIED", f"{kind}: {run['receipt_verify']}")
            self.assertEqual(run["receipt_verify"].get("verdict"), "VERIFIED", f"{kind}: {run['receipt_verify']}")

    def test_dp01_uses_evidence_or_selection_never_default(self) -> None:
        for kind in KIND_PROJECTS:
            run = ensure_kind_run(kind)
            dp01 = run["dp01"]
            src = str(dp01.get("decision_source") or "")
            self.assertIn(src, ("deterministic", "rail_a", "rail_b", "person"), f"{kind} dp01={dp01}")
            self.assertNotEqual(src, "default")
            if src != "person":
                self.assertTrue(bool(dp01.get("evidence_quotes") or dp01.get("evidence")), f"{kind} dp01={dp01}")

        # Exercise the SELECTION leg explicitly when deterministic and Rail B abstain.
        def abstain_decide(action: Mapping[str, Any], _project: Path) -> WorkerResult:
            job_input = action["details"]["input"]
            key = job_input["candidates"][0]["key"]
            return WorkerResult(payload={
                "schema_version": "jev-verdict-contract/v16.4",
                "dp_id": job_input["dp_id"],
                "contract_hash": job_input["contract_hash"],
                "engine_kind": "harness_llm_subagent",
                "model_id": "scripted-reviewer",
                "verdicts": {job_input["dp_id"]: {
                    "question_id": job_input["dp_id"],
                    "choice": "abstain",
                    "confidence": 0.0,
                    "probabilities": {key: 0.0},
                    "abstained": True,
                    "low_confidence": False,
                    "evidence_quotes": [],
                    "rationale": "insufficient evidence to decide primary skill",
                }},
            })

        with tempfile.TemporaryDirectory(prefix="aaf-gj-kinds-sel-") as tmp:
            project = materialize("empty_idea", Path(tmp))
            write_document_language("en", project)
            static_answers = {"contexts": "reading_list", "UNK-STAGE0-STRUCTURE": "single reading_list workspace"}
            driver = HostDriver(project, workers={**WORKERS, "decide": abstain_decide}, answers=static_answers)
            seen_selection: list[dict[str, Any]] = []
            orig_answer = driver.answer

            def capture_answer(question: Mapping[str, Any]) -> dict[str, Any]:
                qid = str(question.get("question_id") or "")
                if qid not in static_answers:
                    seen_selection.append(dict(question))
                    options = question.get("options") or []
                    driver.answers[qid] = next((str(o["option_id"]) for o in options if o.get("option_id") != "none_of_these"), str(options[0]["option_id"]))
                return orig_answer(question)

            driver.answer = capture_answer  # type: ignore[method-assign]
            steps = driver.drive(
                goal="Build a small reading list app", profile="standard",
                max_steps=16, stop_states=("STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED"),
            )
            self.assertIn(steps[-1].state, ("STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED"))
            dp01_selections = [q for q in seen_selection if q.get("type") == "SELECTION"]
            self.assertTrue(dp01_selections, f"expected DP-01 SELECTION request, saw {seen_selection}")
            option_ids = [o.get("option_id") for o in (dp01_selections[0].get("options") or [])]
            self.assertIn("none_of_these", option_ids)
            dp01 = json.loads((layout_for(project).path("decisions_dir") / "DP-01.json").read_text(encoding="utf-8"))
            self.assertEqual(dp01.get("decision_source"), "person")

    def test_empty_idea_asks_clarification_before_plan(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aaf-gj-kinds-empty-") as tmp:
            project = materialize("empty_idea", Path(tmp))
            layout = layout_for(project)
            write_document_language("en", project)
            driver = HostDriver(project, workers=WORKERS)
            res = driver.call("architect_run_start", goal="Build a reading list app", profile="standard")
            asked_clarifications: list[dict[str, Any]] = []
            for _ in range(8):
                action = res.get("action") or {}
                act_kind = action.get("action")
                if act_kind == "DISPATCH":
                    driver.run_worker(action)
                elif act_kind == "ASK_USER":
                    q = action["question"]
                    if q.get("type") == "CLARIFICATION":
                        self.assertFalse(layout.path("tree_preview").exists(), "plan exists before CLARIFICATION")
                        self.assertFalse((project / "architecture").exists(), "architecture dir exists before CLARIFICATION")
                        asked_clarifications.append(q)
                        break
                    driver.answer(q)
                else:
                    break
                res = driver.call("architect_run_step")
            self.assertTrue(asked_clarifications, "empty_idea did not ask CLARIFICATION before any plan existed")

    def test_no_page_planned_with_false_when_condition(self) -> None:
        for kind in KIND_PROJECTS:
            run = ensure_kind_run(kind)
            self.assertGreater(run["checked_when_count"], 0, kind)
            self.assertEqual(run["unmatched_nodes"], [], f"{kind}: {run['unmatched_nodes']}")
            self.assertEqual(run["false_when_nodes"], [], f"{kind}: {run['false_when_nodes']}")
            self.assertEqual(set(run["planned_paths"]) & set(run["skipped_when_paths"]), set(), kind)

    def test_nine_new_page_classes_planned_with_evidence(self) -> None:
        planned_to_kinds: dict[str, list[str]] = {}
        external_contract_kinds: set[str] = set()
        for kind in KIND_PROJECTS:
            run = ensure_kind_run(kind)
            for pc in run["planned_classes"]:
                planned_to_kinds.setdefault(pc, []).append(kind)
            if any(p.endswith("external-provider-contracts.md") for p in run["planned_paths"]):
                external_contract_kinds.add(kind)
        # SHARED-EXTERNAL-CONTRACTS uses api_contract per upstream external-provider-contract/references/output-contract.md.
        tree_classes = NINE_APPROVED_CLASSES - {"integration_contract"}
        missing = sorted(tree_classes - set(planned_to_kinds))
        self.assertEqual(missing, [], f"SPEC_21 S21.1/S21.2 new page classes not planned on any GJ-KINDS-01 fixture: {missing}; planned classes across kinds={sorted(planned_to_kinds)}")
        for pc in sorted(tree_classes):
            expected_kinds, actual_kinds = set(EXPECTED_CLASS_EVIDENCE_KINDS[pc]), set(planned_to_kinds[pc])
            self.assertTrue(actual_kinds & expected_kinds, f"page_class {pc!r} planned on {sorted(actual_kinds)} without fixture evidence kinds {sorted(expected_kinds)}")
        self.assertTrue(external_contract_kinds & set(EXPECTED_CLASS_EVIDENCE_KINDS["integration_contract"]), f"external-provider-contracts.md not planned on {EXPECTED_CLASS_EVIDENCE_KINDS['integration_contract']}; got {sorted(external_contract_kinds)}")

    def test_vietnamese_brief_clauses_harvested_with_anchors(self) -> None:
        run = ensure_kind_run("vietnamese_brief")
        clauses = run["clause_checks"]
        self.assertTrue(clauses, "vietnamese_brief yielded zero normative clauses")
        vi_clauses = [c for c in clauses if _VIETNAMESE_DIACRITIC_RE.search(c["summary"])]
        self.assertTrue(vi_clauses, f"no Vietnamese-text clauses harvested: {clauses}")
        bad = [c for c in vi_clauses if not c["anchors_rehash"]]
        self.assertEqual(bad, [], f"clause anchors failed rehash check: {bad}")

    def test_golden_domains_and_page_counts_match(self) -> None:
        self.assertEqual(len(KIND_PROJECTS), 11)
        for kind in KIND_PROJECTS:
            gpath = golden_path_for(kind)
            self.assertTrue(gpath.is_file(), f"missing golden file: {gpath}")
            run = ensure_kind_run(kind)
            expected = read_golden_kind(kind)
            self.assertEqual(expected.get("kind"), kind)
            self.assertTrue(expected.get("selected_domains"), f"{kind} golden must list selected_domains")
            self.assertGreater(expected.get("page_count", 0), 0, f"{kind} golden must have positive page_count")
            self.assertEqual(run["golden"], expected, f"golden mismatch for {kind}")


if __name__ == "__main__":
    unittest.main()
