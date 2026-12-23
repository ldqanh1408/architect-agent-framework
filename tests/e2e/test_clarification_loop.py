"""Clarification loop through the public tools (task M2-04, tier T2): contexts question, replay, CLI/MCP shape."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.document_language import write_document_language
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.stage0_clarification import (
    Question,
    Stage0Clarification,
    stable_question_id,
)
from architect_framework.application.stages.stage0_evidence import resolve_unknown_as_assumption
from architect_framework.domain.errors import SchemaError
from tests.e2e.host_driver import HostDriver, cli_answer_arguments, open_request
from tests.corpus import load_corpus, materialize as corpus_materialize
from tests.test_run_recovery import cli_json

QUESTION_KEYS = {"request_id", "type", "question_id", "prompt_intent", "options", "subject_digest", "state_version", "expires_at", "status"}
GOAL = "document the service"


class ClarificationLoopFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # documents_only_brief is now settled by the frame conditions; data_pipeline is not, so the ladder still asks (Q-13).
        self.project = corpus_materialize(
            next(p for p in load_corpus() if p.id == "data_pipeline"), Path(self._tmp.name)
        )
        write_document_language("en", self.project)

    def _log(self, project: Path | None = None) -> list[dict[str, Any]]:
        path = (project or self.project) / ".aaf" / "clarifications.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def _answer_skill(self, driver: HostDriver) -> dict[str, Any]:
        res = driver.call("architect_run_start", goal=GOAL, profile="standard")
        for _ in range(2):
            q = (res.get("action") or {}).get("question") or {}
            if q.get("question_id") != "DP-01-CLARIFICATION":
                break
            res = driver.call("architect_ask_user", request_id=q["request_id"], option_id=q["options"][0]["option_id"])
        return res

    def test_skill_then_contexts_are_asked_in_order_and_persisted(self) -> None:
        driver = HostDriver(self.project, reviewer_rail=False)
        started = driver.call("architect_run_start", goal=GOAL, profile="standard")
        first = started["action"]["question"]
        self.assertEqual((started["action"]["action"], first["type"]), ("ASK_USER", "SELECTION"))
        self.assertTrue(QUESTION_KEYS <= set(first))
        second = driver.call(
            "architect_ask_user", request_id=first["request_id"], option_id=first["options"][0]["option_id"]
        )
        if second["action"]["question"]["question_id"] == "DP-01-CLARIFICATION":
            leaf_q = second["action"]["question"]
            second = driver.call(
                "architect_ask_user", request_id=leaf_q["request_id"], option_id=leaf_q["options"][0]["option_id"]
            )
        self.assertEqual((second["state"], second["action"]["action"]), ("STAGE0_AWAITING_CLARIFICATION", "ASK_USER"))
        ctx = second["action"]["question"]
        self.assertEqual((ctx["question_id"], ctx["type"]), ("contexts", "CLARIFICATION"))
        self.assertTrue(QUESTION_KEYS <= set(ctx))
        done = driver.reply("contexts", "catalog, checkout")
        self.assertEqual((done["state"], done["action"]["stage"]), ("STAGE1_HARVESTING", "stage1"))
        rows = self._log()
        answers = [r for r in rows if r["record"] == "answer" and r["question_id"] == "contexts"]
        self.assertEqual(answers[-1]["value"], ["catalog", "checkout"])
        self.assertEqual({r["question_id"] for r in rows if r["record"] == "question"}, {first["question_id"], "contexts"})

    def test_a_resumed_run_does_not_ask_an_answered_question_again(self) -> None:
        driver = HostDriver(self.project, reviewer_rail=False)
        self._answer_skill(driver)
        driver.reply("contexts", "catalog")
        asked = [r for r in self._log() if r["record"] == "question"]
        resumed = HostDriver(self.project, reviewer_rail=False).call("architect_run_start", goal=GOAL)
        self.assertNotEqual(resumed["action"]["action"], "ASK_USER")
        self.assertEqual([r for r in self._log() if r["record"] == "question"], asked)

    def test_an_answer_that_names_nothing_is_rejected_and_asked_again(self) -> None:
        driver = HostDriver(self.project, reviewer_rail=False)
        self._answer_skill(driver)
        rejected = driver.reply("contexts", " , ")
        self.assertEqual((rejected["status"], rejected["action"]["action"]), ("ANSWER_REJECTED", "ASK_USER"))
        self.assertEqual(rejected["action"]["question"]["question_id"], "contexts")

    def test_cli_and_mcp_give_the_same_ask_user_question_shape(self) -> None:
        other = corpus_materialize(
            next(p for p in load_corpus() if p.id == "data_pipeline"), Path(self._tmp.name) / "cli"
        )
        write_document_language("en", other)
        mcp = HostDriver(self.project, reviewer_rail=False).call("architect_run_start", goal=GOAL, profile="standard")
        _, cli = cli_json("--workspace", str(other), "start", "--harness", "dsh", "--goal", GOAL, "--profile", "standard")
        self.assertEqual(cli["action"]["action"], "ASK_USER")
        self.assertEqual(set(cli["action"]["question"]), set(mcp["action"]["question"]))
        self.assertTrue(QUESTION_KEYS <= set(cli["action"]["question"]))
        next_cli = cli
        for _ in range(2):
            q = (next_cli.get("action") or {}).get("question") or {}
            if q.get("question_id") != "DP-01-CLARIFICATION":
                break
            _, next_cli = cli_json(
                "--workspace", str(other), *cli_answer_arguments(q, q["options"][0]["option_id"])
            )
        self.assertEqual(next_cli["action"]["question"]["question_id"], "contexts")
        _, final = cli_json(
            "--workspace", str(other), *cli_answer_arguments(open_request(other, "contexts"), "catalog")
        )
        self.assertEqual(final["state"], "STAGE1_HARVESTING")

    def test_restart_keeps_stable_question_ids_and_caps_per_round(self) -> None:
        clar = Stage0Clarification(self.project)
        interactions = InteractionService(self.project)
        questions = [
            Question(
                id="",
                kind="unknown",
                prompt=f"Clarify architectural aspect {idx}?",
                options=None,
                why_asked=[f"reason {idx}"],
                ambiguity=10 - idx,
                subject_kind="question",
            )
            for idx in range(6)
        ]
        run_id = "run-stable-01"
        first_batch = clar.to_clarification_requests(
            run_id,
            questions=questions,
            interaction_service=interactions,
            workspace_id="ws-stable",
            state_version=1,
        )
        self.assertEqual(len(first_batch["requests"]), clar.max_questions())
        self.assertEqual(len(first_batch["deferred"]), 1)
        self.assertIn("max_questions", first_batch["deferred"][0]["reason"])
        first_qids = [req["question_id"] for req in first_batch["requests"]]
        first_req_ids = [req["request_id"] for req in first_batch["requests"]]
        for req in first_batch["requests"]:
            self.assertEqual(req["type"], "CLARIFICATION")
            self.assertTrue(req["allow_text"])
            expected_qid = stable_question_id(run_id, req["subject_kind"], req["prompt_intent"])
            self.assertEqual(req["question_id"], expected_qid)
            self.assertEqual(
                req["question_id"],
                hashlib.sha256(
                    json.dumps([run_id, req["subject_kind"], req["prompt_intent"]], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                ).hexdigest(),
            )
        self.assertEqual(len(set(first_qids)), clar.max_questions())

        # Simulated process restart: new instances on the same workspace keep exact question_id and request_id
        restarted_clar = Stage0Clarification(self.project)
        restarted_interactions = InteractionService(self.project)
        second_batch = restarted_clar.to_clarification_requests(
            run_id,
            questions=questions,
            interaction_service=restarted_interactions,
            workspace_id="ws-stable",
            state_version=1,
        )
        self.assertEqual([req["question_id"] for req in second_batch["requests"]], first_qids)
        self.assertEqual([req["request_id"] for req in second_batch["requests"]], first_req_ids)
        self.assertEqual(len(restarted_interactions.open_requests()), clar.max_questions())

    def test_e2e_restart_keeps_open_request_and_question_id(self) -> None:
        driver = HostDriver(self.project, reviewer_rail=False)
        second = self._answer_skill(driver)
        first_req = second["action"]["question"]
        self.assertEqual((first_req["question_id"], first_req["type"]), ("contexts", "CLARIFICATION"))

        restarted = HostDriver(self.project, reviewer_rail=False)
        resumed = restarted.call("architect_run_start", goal=GOAL)
        self.assertEqual(resumed["status"], "RESUMED")
        stepped = restarted.call("architect_run_step")
        self.assertEqual(stepped["action"]["action"], "ASK_USER")
        self.assertEqual(stepped["action"]["question"]["question_id"], first_req["question_id"])
        self.assertEqual(stepped["action"]["question"]["request_id"], first_req["request_id"])

        # Generic CLARIFICATION request without fixed protocol ID also preserves stable_question_id across restart
        svc1 = InteractionService(self.project)
        q_spec = {"type": "CLARIFICATION", "prompt": "What is the target deployment SLA?"}
        r1 = svc1.raise_for_question(q_spec, run_id="run-sla", workspace_id="ws-sla", state_version=1)
        svc2 = InteractionService(self.project)
        r2 = svc2.raise_for_question(q_spec, run_id="run-sla", workspace_id="ws-sla", state_version=1)
        self.assertEqual(r1["question_id"], stable_question_id("run-sla", "question", "What is the target deployment SLA?"))
        self.assertEqual(r1["question_id"], r2["question_id"])
        self.assertEqual(r1["request_id"], r2["request_id"])

    def test_changing_contexts_answer_rederives_only_dependent_passport_fields(self) -> None:
        ws = Path(self._tmp.name) / "ws-change-ctx"
        ws.mkdir(parents=True)
        (ws / "notes.txt").write_text("Rough architecture notes with no structural facts.\n", encoding="utf-8")

        driver = HostDriver(ws, reviewer_rail=False)
        res = driver.call("architect_run_start", goal="document the service", profile="standard")
        for _ in range(6):
            action = res.get("action") or {}
            if action.get("action") != "ASK_USER":
                break
            req = action["question"]
            qid = req["question_id"]
            if qid == "DP-01-CLARIFICATION":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="none_of_these")
            elif qid == "contexts":
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="catalog, checkout")
            elif qid == "document_language":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="en")
            else:
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="Core API monolith")
        self.assertEqual(res["state"], "STAGE1_HARVESTING")

        passport_path = ws / ".aaf" / "project-passport.json"
        before = json.loads(passport_path.read_text(encoding="utf-8"))
        before_struct_asm = next(a for a in before["assumptions"] if a["unknown_id"] == "UNK-STAGE0-STRUCTURE")
        before_dp01_asm = next(a for a in before["assumptions"] if a["unknown_id"] == "UNK-DP01-PRIMARY")

        clar = Stage0Clarification(ws)
        changed = clar.change_answer("contexts", "payments, ledger")
        self.assertEqual(changed["question_id"], "contexts")

        after = json.loads(passport_path.read_text(encoding="utf-8"))
        # Only dependent fields (UNK-STAGE0-CONTEXTS unknown & assumption) changed
        ctx_asm = next(a for a in after["assumptions"] if a["unknown_id"] == "UNK-STAGE0-CONTEXTS")
        self.assertEqual(ctx_asm["value"], "payments, ledger")
        ctx_unk = next(u for u in after["unknowns"] if u["id"] == "UNK-STAGE0-CONTEXTS")
        self.assertTrue(ctx_unk["resolved"])
        self.assertEqual(ctx_unk["resolution_assumption_id"], ctx_asm["id"])

        # Independent passport fields remain identical
        for key in ("primary", "skills", "decision", "decisions", "catalog", "candidates", "facts_ref", "source_snapshot_sha256"):
            self.assertEqual(after.get(key), before.get(key), key)
        self.assertEqual(
            next(a for a in after["assumptions"] if a["unknown_id"] == "UNK-STAGE0-STRUCTURE"),
            before_struct_asm,
        )
        self.assertEqual(
            next(a for a in after["assumptions"] if a["unknown_id"] == "UNK-DP01-PRIMARY"),
            before_dp01_asm,
        )

        # Prior contexts answer is stale; new contexts answer is live; unrelated answers remain live
        rows = self._log(ws)
        stale_qids = [r["question_id"] for r in rows if r["record"] == "stale"]
        self.assertEqual(stale_qids, ["contexts"])
        self.assertEqual(clar.confirmed_contexts(), ["payments", "ledger"])

    def test_changing_parent_answer_invalidates_dependents_and_rederives_only_dependent_fields(self) -> None:
        ws = Path(self._tmp.name) / "ws-change-deps"
        ws.mkdir(parents=True)
        (ws / "notes.txt").write_text("Rough notes.\n", encoding="utf-8")

        driver = HostDriver(ws, reviewer_rail=False)
        res = driver.call("architect_run_start", goal="document the service", profile="standard")
        for _ in range(6):
            action = res.get("action") or {}
            if action.get("action") != "ASK_USER":
                break
            req = action["question"]
            qid = req["question_id"]
            if qid == "DP-01-CLARIFICATION":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="none_of_these")
            elif qid == "contexts":
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="catalog")
            elif qid == "document_language":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="en")
            else:
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="Core API")

        # Add an independent unknown and a contexts-dependent unknown into passport & clarification log
        passport_path = ws / ".aaf" / "project-passport.json"
        passport = json.loads(passport_path.read_text(encoding="utf-8"))
        extra_unknowns = [
            {
                "id": "UNK-CUSTOM-DEPLOY",
                "subject": "deployment_topology",
                "question": "How are the contexts deployed?",
                "reason": "Depends on bounded contexts",
                "load_bearing": True,
                "resolved": False,
                "searched": ["notes.txt"],
                "provenance": {"source": "test"},
            },
            {
                "id": "UNK-CUSTOM-SLA",
                "subject": "availability_sla",
                "question": "What is the availability SLA?",
                "reason": "Independent SLA",
                "load_bearing": True,
                "resolved": False,
                "searched": ["notes.txt"],
                "provenance": {"source": "test"},
            },
        ]
        unknowns = list(passport["unknowns"]) + extra_unknowns
        assumptions = list(passport["assumptions"])
        clar = Stage0Clarification(ws)
        dep_q = Question(
            id="UNK-CUSTOM-DEPLOY",
            kind="unknown",
            prompt="How are the contexts deployed?",
            options=None,
            why_asked=["depends on contexts"],
            ambiguity=2,
            depends_on=("contexts",),
        )
        ind_q = Question(
            id="UNK-CUSTOM-SLA",
            kind="unknown",
            prompt="What is the availability SLA?",
            options=None,
            why_asked=["independent"],
            ambiguity=2,
        )
        dep_subj = clar.unknown_subject(extra_unknowns[0])
        ind_subj = clar.unknown_subject(extra_unknowns[1])
        clar.record_question(dep_q, dep_subj)
        clar.record_answer("UNK-CUSTOM-DEPLOY", "separate services", dep_subj, value="separate services")
        clar.record_question(ind_q, ind_subj)
        clar.record_answer("UNK-CUSTOM-SLA", "99.9%", ind_subj, value="99.9%")

        unknowns, assumptions = resolve_unknown_as_assumption(
            unknowns, assumptions, unknown_id="UNK-CUSTOM-DEPLOY", value="separate services",
            recorded_by="human", reason="Clarified deploy", subject_sha256=dep_subj, question_id="UNK-CUSTOM-DEPLOY",
        )
        unknowns, assumptions = resolve_unknown_as_assumption(
            unknowns, assumptions, unknown_id="UNK-CUSTOM-SLA", value="99.9%",
            recorded_by="human", reason="Clarified SLA", subject_sha256=ind_subj, question_id="UNK-CUSTOM-SLA",
        )
        passport["unknowns"] = unknowns
        passport["assumptions"] = assumptions
        passport_path.write_text(json.dumps(passport, indent=2), encoding="utf-8")
        before = json.loads(passport_path.read_text(encoding="utf-8"))

        # Change 'contexts': invalidates contexts + UNK-CUSTOM-DEPLOY, leaves UNK-CUSTOM-SLA & UNK-STAGE0-STRUCTURE intact
        result = clar.change_answer("contexts", "orders, fulfillment")
        self.assertIn("UNK-CUSTOM-DEPLOY", result["invalidated"])
        self.assertNotIn("UNK-CUSTOM-SLA", result["invalidated"])

        after = json.loads(passport_path.read_text(encoding="utf-8"))
        after_unks = {u["id"]: u for u in after["unknowns"]}
        self.assertTrue(after_unks["UNK-STAGE0-CONTEXTS"]["resolved"])
        self.assertFalse(after_unks["UNK-CUSTOM-DEPLOY"]["resolved"])
        self.assertNotIn("resolution_assumption_id", after_unks["UNK-CUSTOM-DEPLOY"])
        self.assertTrue(after_unks["UNK-CUSTOM-SLA"]["resolved"])
        self.assertTrue(after_unks["UNK-STAGE0-STRUCTURE"]["resolved"])

        after_asms_by_unk = {a["unknown_id"]: a for a in after["assumptions"]}
        self.assertEqual(after_asms_by_unk["UNK-STAGE0-CONTEXTS"]["value"], "orders, fulfillment")
        self.assertNotIn("UNK-CUSTOM-DEPLOY", after_asms_by_unk)
        self.assertEqual(after_asms_by_unk["UNK-CUSTOM-SLA"]["value"], "99.9%")
        for key in ("primary", "skills", "decision", "decisions", "catalog", "candidates", "facts_ref", "source_snapshot_sha256"):
            self.assertEqual(after.get(key), before.get(key), key)

        self.assertIsNone(clar.answer_for("UNK-CUSTOM-DEPLOY", dep_subj))
        self.assertIsNotNone(clar.answer_for("UNK-CUSTOM-SLA", ind_subj))

    def test_changing_dp01_answer_rederives_skill_fields_and_preserves_contexts(self) -> None:
        ws = Path(self._tmp.name) / "ws-change-dp01"
        ws.mkdir(parents=True)
        (ws / "notes.txt").write_text("Rough notes.\n", encoding="utf-8")

        driver = HostDriver(ws, reviewer_rail=False)
        res = driver.call("architect_run_start", goal="document the service", profile="standard")
        leaf_choices: list[str] = []
        for _ in range(7):
            action = res.get("action") or {}
            if action.get("action") != "ASK_USER":
                break
            req = action["question"]
            qid = req["question_id"]
            if qid == "DP-01-CLARIFICATION":
                opts = [o["option_id"] for o in req["options"] if o["option_id"] != "none_of_these"]
                if len(opts) > 1 and not any(o.startswith("0") for o in opts):
                    leaf_choices = opts
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id=opts[0])
            elif qid == "contexts":
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="billing, ledger")
            elif qid == "document_language":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="en")
            else:
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="Core API")
        self.assertEqual(res["state"], "STAGE1_HARVESTING")
        self.assertGreaterEqual(len(leaf_choices), 2)
        first_skill, second_skill = leaf_choices[0], leaf_choices[1]

        passport_path = ws / ".aaf" / "project-passport.json"
        before = json.loads(passport_path.read_text(encoding="utf-8"))
        self.assertEqual(before["primary"], first_skill)
        before_ctx_asm = next(a for a in before["assumptions"] if a["unknown_id"] == "UNK-STAGE0-CONTEXTS")
        before_struct_asm = next(a for a in before["assumptions"] if a["unknown_id"] == "UNK-STAGE0-STRUCTURE")

        clar = Stage0Clarification(ws)
        result = clar.change_answer("DP-01-CLARIFICATION", second_skill)
        self.assertIn("UNK-DP01-PRIMARY", result["invalidated"])

        after = json.loads(passport_path.read_text(encoding="utf-8"))
        self.assertEqual(after["primary"], second_skill)
        self.assertEqual(after["skills"][0]["skill_id"], second_skill)
        self.assertEqual(after["skills"][0]["role"], "primary")
        self.assertEqual(after["decision"]["choice"], "pass")
        self.assertEqual(after["decisions"][-1]["choice"], second_skill)

        # Unrelated fields (contexts & structure assumptions, catalog, facts_ref, snapshot) remain untouched
        for key in ("catalog", "candidates", "facts_ref", "source_snapshot_sha256"):
            self.assertEqual(after.get(key), before.get(key), key)
        self.assertEqual(next(a for a in after["assumptions"] if a["unknown_id"] == "UNK-STAGE0-CONTEXTS"), before_ctx_asm)
        self.assertEqual(next(a for a in after["assumptions"] if a["unknown_id"] == "UNK-STAGE0-STRUCTURE"), before_struct_asm)
        self.assertEqual(clar.confirmed_contexts(), ["billing", "ledger"])

    def test_change_answer_rejects_invalid_or_blank_without_mutating_log_or_passport(self) -> None:
        ws = Path(self._tmp.name) / "ws-change-reject"
        ws.mkdir(parents=True)
        (ws / "notes.txt").write_text("Rough notes.\n", encoding="utf-8")

        driver = HostDriver(ws, reviewer_rail=False)
        res = driver.call("architect_run_start", goal="document the service", profile="standard")
        for _ in range(6):
            action = res.get("action") or {}
            if action.get("action") != "ASK_USER":
                break
            req = action["question"]
            qid = req["question_id"]
            if qid == "DP-01-CLARIFICATION":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="none_of_these")
            elif qid == "contexts":
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="billing")
            elif qid == "document_language":
                res = driver.call("architect_ask_user", request_id=req["request_id"], option_id="en")
            else:
                res = driver.call("architect_ask_user", request_id=req["request_id"], text="Core API")
        self.assertEqual(res["state"], "STAGE1_HARVESTING")

        clar = Stage0Clarification(ws)
        fc = app_ports.get_frame_catalog()
        log_path = ws / ".aaf" / "clarifications.jsonl"
        passport_path = ws / ".aaf" / "project-passport.json"
        log_before = log_path.read_text(encoding="utf-8")
        passport_before = passport_path.read_text(encoding="utf-8")
        dp01_live_before = [r["answer"] for r in clar._live_answers("DP-01-CLARIFICATION")]
        ctx_live_before = [r["answer"] for r in clar._live_answers("contexts")]
        struct_live_before = [r["answer"] for r in clar._live_answers("UNK-STAGE0-STRUCTURE")]

        with self.assertRaises(ValueError):
            clar.change_answer("DP-01-CLARIFICATION", "nonexistent-skill", frame_catalog=fc)
        self.assertEqual([r["answer"] for r in clar._live_answers("DP-01-CLARIFICATION")], dp01_live_before)
        self.assertEqual(log_path.read_text(encoding="utf-8"), log_before)
        self.assertEqual(passport_path.read_text(encoding="utf-8"), passport_before)

        for qid in ("DP-01-CLARIFICATION", "contexts", "UNK-STAGE0-STRUCTURE"):
            for blank in ("", "   "):
                with self.assertRaises(ValueError):
                    clar.change_answer(qid, blank, frame_catalog=fc)
                self.assertEqual(log_path.read_text(encoding="utf-8"), log_before)
                self.assertEqual(passport_path.read_text(encoding="utf-8"), passport_before)
        self.assertEqual([r["answer"] for r in clar._live_answers("DP-01-CLARIFICATION")], dp01_live_before)
        self.assertEqual([r["answer"] for r in clar._live_answers("contexts")], ctx_live_before)
        self.assertEqual([r["answer"] for r in clar._live_answers("UNK-STAGE0-STRUCTURE")], struct_live_before)

        bad_passport = json.loads(passport_before)
        bad_passport["schema"] = "aaf-project-passport/v2"
        passport_path.write_text(json.dumps(bad_passport, indent=2), encoding="utf-8")
        bad_passport_text = passport_path.read_text(encoding="utf-8")
        with self.assertRaises(SchemaError):
            clar.change_answer("contexts", "payments")
        self.assertEqual([r["answer"] for r in clar._live_answers("contexts")], ctx_live_before)
        self.assertEqual(log_path.read_text(encoding="utf-8"), log_before)
        self.assertEqual(passport_path.read_text(encoding="utf-8"), bad_passport_text)


if __name__ == "__main__":
    unittest.main()
