"""Stage 0 decision ladder through the public MCP tools (task M1-04, tier T2, scripted reviewer and human)."""

from __future__ import annotations

import http.server
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Mapping
from unittest import mock

from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy, resolve_rail_a
from architect_framework.application.document_language import write_document_language
from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.application.stages.stage2_decision import Stage2Decision
from architect_framework.domain.jev_cassette import cassette_question_key
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.e2e.host_driver import HostDriver, ToolError, WorkerResult
from tests.corpus import load_corpus, materialize as corpus_materialize

_BLANK_RAIL_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
    "AAF_DECISION_MODEL": "",
    "AAF_DECISION_BASE_URL": "",
    "AAF_DECISION_MODEL_ID": "",
    "AAF_JEV_ENDPOINT": "",
    "AAF_JEV_TIMEOUT": "",
}


def _start_jev_stub(status: int, body: Any, *, calls: list[dict[str, Any]] | None = None) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            length = int(self.headers.get("Content-Length") or 0)
            raw_req = self.rfile.read(length)
            if calls is not None:
                try:
                    calls.append(json.loads(raw_req.decode("utf-8")))
                except ValueError:
                    calls.append({"raw": raw_req.decode("utf-8", "replace")})
            response = body(json.loads(raw_req)) if callable(body) else body
            raw = response.encode("utf-8") if isinstance(response, str) else json.dumps(response).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _preferred_choice_response(request: Mapping[str, Any]) -> dict[str, Any]:
    """Score the preferred discipline in the JEV request's named questions."""
    answers = {}
    for name, question in request["questions"].items():
        preferred = "'data-pipeline-architect'" in question["instructions"]
        score = (0.1 if preferred else 0.95) if name.startswith("excl_") else (0.95 if preferred else 0.1)
        answers[name] = {"type": "noul", "noul": 0.9 if name == "verdict" else score}
    return {"model": "jev-stub", "answers": answers}


def evidence_quotes(project: Path, input_: Mapping[str, Any]) -> list[dict[str, str]]:
    """What an honest reviewer cites: the run's goal and one verbatim line from a file of each kind found."""
    from architect_framework.domain.utils.source_encoding import read_source_file, split_normalized_lines

    facts = json.loads((project / input_["facts"]).read_text(encoding="utf-8"))["facts"]
    quotes = [{"doc_path": "goal", "quote": f["value"]} for f in facts if f["kind"] == "goal"][:1]
    seen: set[str] = set()
    for fact in facts:
        if fact["kind"] != "file_role" or fact["value"] in seen or fact["value"].startswith(("test", "unparsed")):
            continue
        decoded = read_source_file(project / fact["path"])
        if not decoded.ok or decoded.text is None:
            continue
        lines = [ln.strip() for ln in split_normalized_lines(decoded.text) if ln.strip() and any(ch.isalnum() for ch in ln)]
        if lines:
            seen.add(fact["value"])
            quotes.append({"doc_path": fact["path"], "quote": lines[0]})
    return quotes


def verdict_worker(*, abstain: bool = False, pick: int = 0, ranking: int = 0):
    """A scripted Rail B reviewer: reads the job input and returns a verdict contract with checkable evidence."""

    def work(action: Mapping[str, Any], project: Path) -> WorkerResult:
        job_input = action["details"]["input"]
        key = job_input["candidates"][pick]["key"]
        quotes = evidence_quotes(project, job_input)
        entry: dict[str, Any] = {
            "question_id": job_input["dp_id"],
            "choice": "abstain" if abstain else key,
            "confidence": 0.9,
            "probabilities": {key: 0.9},
            "abstained": abstain,
            "low_confidence": False,
            "evidence_quotes": [] if abstain else quotes,
            "rationale": "scripted reviewer",
        }
        others = [c["key"] for c in job_input["candidates"] if c["key"] != key][:ranking]
        if others and not abstain:
            entry["ranking"] = [{"choice": other, "evidence_quotes": quotes} for other in others]
        payload = {
            "schema_version": "jev-verdict-contract/v16.4",
            "dp_id": job_input["dp_id"],
            "contract_hash": job_input["contract_hash"],
            "engine_kind": "harness_llm_subagent",
            "model_id": "scripted-reviewer",
            "verdicts": {job_input["dp_id"]: entry},
        }
        return WorkerResult(payload=payload)

    return work


class DecisionLadderFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env_patch = mock.patch.dict(os.environ, _BLANK_RAIL_ENV)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        # documents_only_brief abstains; data_pipeline also abstains on Rung 1, so the ladder asks (Q-13).
        self.project = corpus_materialize(
            next(p for p in load_corpus() if p.id == "data_pipeline"), Path(self._tmp.name)
        )
        write_document_language("en", self.project)
        self.eval_dir = Path(self._tmp.name) / "eval_dp01"
        dst = self.eval_dir / "DP-01"
        dst.mkdir(parents=True, exist_ok=True)
        src = Path(__file__).resolve().parents[2] / "tests" / "eval" / "dp" / "DP-01" / "cases.jsonl"
        dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        rows = [
            json.dumps({"key": cassette_question_key("DP-01", c["subject"], c["options"], seed=s), "choice": c["expected"], "confidence": 0.95})
            for c in load_eval_cases(src, expected_dp_id="DP-01")
            for s in (0, 1)
        ]
        dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")

    def _passport(self) -> dict[str, Any]:
        return json.loads((self.project / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))

    def _dp01_record(self, project: Path | None = None) -> dict[str, Any]:
        root = project or self.project
        return json.loads((root / ".aaf" / "decisions" / "DP-01.json").read_text(encoding="utf-8"))

    def _assert_dp_record_fields(self, record: Mapping[str, Any]) -> None:
        for key in ("decision_source", "candidates", "evidence", "subject_sha256", "rail_fallback_reason"):
            self.assertIn(key, record)
        self.assertTrue(record["subject_sha256"])

    def test_start_asks_for_a_reviewer_job_with_prompt_schema_and_a_lease(self) -> None:
        driver = HostDriver(self.project)
        started = driver.call("architect_run_start", goal="document the service")
        action = started["action"]
        self.assertEqual(started["status"], "STARTED")
        self.assertEqual(
            (started["state"], action["action"], action["stage"]), ("STAGE0_PROBING", "DISPATCH", "stage0")
        )
        self.assertEqual(action["job_id"], "decide:DP-01")
        self.assertLessEqual(len(action["subagent_prompt"]), 520)
        self.assertIn("decide:DP-01", action["subagent_prompt"])
        self.assertIn(".aaf/jobs/decide_DP-01.json", action["subagent_prompt"])
        self.assertIn(action["lease"]["signature"], action["subagent_prompt"])
        job_record = json.loads((self.project / ".aaf" / "jobs" / "decide_DP-01.json").read_text(encoding="utf-8"))
        self.assertIn("independent reviewer", job_record["instructions"])
        self.assertTrue(action["lease"]["signature"])
        self.assertEqual(action["details"]["output_schema"], "contracts/schemas/jev_verdict_contract.schema.json")
        self.assertNotIn("jev-blocked", " ".join(sorted(p.as_posix() for p in (self.project / ".aaf").rglob("*"))))

    def test_a_valid_reviewer_verdict_lets_the_run_advance_with_the_rail_recorded(self) -> None:
        driver = HostDriver(self.project, workers={"decide": verdict_worker()})
        started = driver.call("architect_run_start", goal="document the service", profile="standard")
        completed = driver.run_worker(started["action"])
        self.assertEqual(completed["decision"]["status"], "DECIDED")
        driver.call("architect_run_step")
        # M2-04: Stage 0 asks for the bounded contexts after the reviewer; the ORDERS document project has "orders".
        stepped = driver.reply("contexts", "orders")
        self.assertEqual(
            (stepped["state"], stepped["action"]["action"], stepped["action"]["stage"]),
            ("STAGE1_HARVESTING", "DISPATCH", "stage1"),
        )
        passport = self._passport()
        self.assertEqual((passport["decision"]["rail"], passport["decision"]["verified"]), ("rail_b", True))
        record = json.loads((self.project / ".aaf" / "decisions" / "DP-01.json").read_text(encoding="utf-8"))
        self.assertEqual((record["rail"], record["decision_source"]), ("rail_b", "rail_b"))
        self.assertEqual(record["job_id"], "decide:DP-01")
        self._assert_dp_record_fields(record)
        self.assertTrue(record["evidence"])

    def test_a_reviewer_that_abstains_sends_the_question_to_the_person_who_answers(self) -> None:
        driver = HostDriver(self.project, workers={"decide": verdict_worker(abstain=True)})
        started = driver.call("architect_run_start", goal="document the service", profile="standard")
        driver.run_worker(started["action"])
        stepped = driver.call("architect_run_step")
        self.assertEqual((stepped["state"], stepped["action"]["action"]), ("STAGE0_AWAITING_CLARIFICATION", "ASK_USER"))
        question = stepped["action"]["question"]
        self.assertEqual(question["question_id"], "DP-01-CLARIFICATION")
        self.assertEqual(question["type"], "SELECTION")
        self.assertTrue(question["options"])
        # An option the request does not list never reaches the stage: the interaction validation refuses it first.
        with self.assertRaises(ToolError) as refused:
            driver.call("architect_ask_user", request_id=question["request_id"], option_id="not-an-option")
        self.assertIn("ERR-INTERACTION-OPTION-UNKNOWN", str(refused.exception))
        asked = driver.call(
            "architect_ask_user", request_id=question["request_id"], option_id=question["options"][0]["option_id"]
        )
        if asked["action"]["question"]["question_id"] == "DP-01-CLARIFICATION":
            leaf_q = asked["action"]["question"]
            asked = driver.call(
                "architect_ask_user", request_id=leaf_q["request_id"], option_id=leaf_q["options"][0]["option_id"]
            )
        self.assertEqual(
            asked["action"]["question"]["question_id"], "contexts"
        )  # M2-04: the contexts question follows the reviewer
        right = driver.reply("contexts", "orders")  # the ORDERS document project
        self.assertEqual((right["state"], right["action"]["action"]), ("STAGE1_HARVESTING", "DISPATCH"))
        record = self._dp01_record()
        self.assertEqual((record["rail"], record["decision_source"]), ("human_gate", "person"))
        self._assert_dp_record_fields(record)

    def test_a_verdict_nobody_asked_for_is_refused_and_writes_nothing(self) -> None:
        driver = HostDriver(self.project)
        lease = driver.server.lease_manager.mint_lease(
            "run-latest", "decide:DP-01", "spec-critic-agent", "", [".aaf/jobs/**"]
        )
        with self.assertRaises(ToolError):
            driver.call(
                "architect_job_complete",
                job_id="decide:DP-01",
                agent_id="spec-critic-agent",
                payload={"dp_id": "DP-01"},
                lease_token=lease.__dict__,
            )
        self.assertFalse((self.project / ".aaf" / "jobs").exists())

    def test_without_a_dispatchable_reviewer_the_person_is_asked_at_once(self) -> None:
        driver = HostDriver(self.project, reviewer_rail=False)
        started = driver.call("architect_run_start", goal="document the service")
        self.assertEqual(
            (started["status"], started["state"], started["action"]["action"]),
            ("STARTED", "STAGE0_AWAITING_CLARIFICATION", "ASK_USER"),
        )
        self.assertIn("no reviewer can be dispatched", " ".join(started["action"]["details"]["why_asked"]))

    def _user_root_override(
        self,
        cluster: str,
        template_skill: str,
        skill_id: str,
        conditions: list[dict[str, Any]],
    ) -> str:
        import re
        import shutil
        import yaml

        repo_root = Path(__file__).resolve().parents[2]
        src = repo_root / "exported_skills" / "domains" / cluster / template_skill
        user_root = Path(self._tmp.name) / f"user_root_{skill_id}"
        dst = user_root / "domains" / cluster / skill_id
        if dst.exists():
            shutil.rmtree(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst)
        pattern = re.compile(rf"(?<![a-z0-9-]){re.escape(template_skill)}(?![a-z0-9-])")
        for fname in ("skill-contract.yml", "workspace-template.yml"):
            text = (dst / fname).read_text(encoding="utf-8")
            (dst / fname).write_text(pattern.sub(skill_id, text), encoding="utf-8")
        c_path = dst / "skill-contract.yml"
        c_data = yaml.safe_load(c_path.read_text(encoding="utf-8"))
        c_data["selection"] = {"conditions": conditions}
        c_path.write_text(yaml.safe_dump(c_data, sort_keys=False), encoding="utf-8")
        return str(user_root)

    def test_rung1_deterministic_settles_without_asking_rail_a_or_b(self) -> None:
        calls: list[dict[str, Any]] = []
        server = _start_jev_stub(200, {"choices": [{"message": {"content": json.dumps({"choice": "data-pipeline-architect", "confidence": 0.9})}}]}, calls=calls)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        corpus_item = next(p for p in load_corpus() if p.id == "rest_backend")
        project = corpus_materialize(corpus_item, Path(self._tmp.name) / "rest_backend")
        user_root = self._user_root_override(
            "03-application",
            "backend-service-architect",
            "backend-service-architect",
            [
                {"id": "web_dep", "kind": "dependency", "any_of": ["fastapi"]},
                {"id": "asgi_dep", "kind": "dependency", "any_of": ["uvicorn"]},
                {"id": "app_dir", "kind": "directory", "any_of": ["app"]},
            ],
        )
        env = {
            "AAF_DECISION_API_KEY": "test-key-not-real",
            "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{server.server_address[1]}/v1",
            "AAF_DECISION_RAIL": "a",
            "AAF_SKILL_ROOTS": user_root,
        }
        with mock.patch.dict(os.environ, env):
            driver = HostDriver(project)
            started = driver.call("architect_run_start", goal=corpus_item.goal)
        self.assertEqual(started["status"], "STARTED")
        self.assertNotEqual(started["action"].get("job_id"), "decide:DP-01")
        self.assertEqual(calls, [])
        record = self._dp01_record(project)
        self.assertEqual((record["status"], record["rail"], record["decision_source"]), ("DECIDED", "deterministic", "deterministic"))
        self.assertEqual(record["choice"], "backend-service-architect")
        self._assert_dp_record_fields(record)
        self.assertTrue(record["evidence"])
        self.assertEqual(record["rail_fallback_reason"], "")

    def test_rail_a_stub_settles_when_rung1_abstains(self) -> None:
        calls: list[dict[str, Any]] = []
        server = _start_jev_stub(200, _preferred_choice_response, calls=calls)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        user_root = self._user_root_override(
            "05-data",
            "database-architect",
            "data-pipeline-architect",
            [{"id": "dags_dir", "kind": "directory", "any_of": ["dags"]}],
        )
        env = {
            "AAF_DECISION_API_KEY": "test-key-not-real",
            "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{server.server_address[1]}/v1",
            "AAF_DECISION_RAIL": "a",
            "AAF_SKILL_ROOTS": user_root,
        }
        with mock.patch.dict(os.environ, env):
            driver = HostDriver(self.project, eval_dir=self.eval_dir)
            started = driver.call("architect_run_start", goal="document the service")
        self.assertGreater(len(calls), 0)
        self.assertNotEqual(started["action"].get("job_id"), "decide:DP-01")
        record = self._dp01_record()
        self.assertEqual((record["status"], record["rail"], record["decision_source"]), ("DECIDED", "rail_a", "rail_a"))
        self.assertEqual(record["choice"], "data-pipeline-architect")
        self._assert_dp_record_fields(record)
        self.assertTrue(record["evidence"])
        self.assertEqual(record["rail_fallback_reason"], "")
        passport = self._passport()
        self.assertEqual((passport["primary"], passport["decision"]["rail"], passport["decision"]["verified"]), ("data-pipeline-architect", "rail_a", True))

    def test_rail_a_failure_falls_back_to_rail_b_with_reason(self) -> None:
        calls: list[dict[str, Any]] = []
        server = _start_jev_stub(503, {"error": "unavailable"}, calls=calls)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        user_root = self._user_root_override(
            "05-data",
            "database-architect",
            "data-pipeline-architect",
            [{"id": "dags_dir", "kind": "directory", "any_of": ["dags"]}],
        )
        env = {
            "AAF_DECISION_API_KEY": "test-key-not-real",
            "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{server.server_address[1]}/v1",
            "AAF_DECISION_RAIL": "a",
            "AAF_SKILL_ROOTS": user_root,
        }
        with mock.patch.dict(os.environ, env):
            driver = HostDriver(self.project, workers={"decide": verdict_worker()}, eval_dir=self.eval_dir)
            started = driver.call("architect_run_start", goal="document the service")
            self.assertEqual((started["action"]["action"], started["action"]["job_id"]), ("DISPATCH", "decide:DP-01"))
            open_rec = self._dp01_record()
            self.assertEqual((open_rec["status"], open_rec["rail_fallback_reason"]), ("REVIEW_REQUESTED", "http_5xx"))
            self.assertEqual(len(calls), 1, "A service failure must not trigger retries for every candidate batch.")
            self._assert_dp_record_fields(open_rec)
            completed = driver.run_worker(started["action"])
        self.assertEqual(completed["decision"]["status"], "DECIDED")
        decided_rec = self._dp01_record()
        self.assertEqual((decided_rec["status"], decided_rec["rail"], decided_rec["decision_source"]), ("DECIDED", "rail_b", "rail_b"))
        self.assertEqual(decided_rec["rail_fallback_reason"], "http_5xx")
        self.assertTrue(decided_rec["evidence"])

    def test_rail_b_mode_skips_rail_a_even_with_key_present(self) -> None:
        calls: list[dict[str, Any]] = []
        server = _start_jev_stub(200, {"choices": [{"message": {"content": json.dumps({"choice": "data-pipeline-architect", "confidence": 0.9})}}]}, calls=calls)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {
            "AAF_DECISION_API_KEY": "test-key-not-real",
            "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{server.server_address[1]}/v1",
            "AAF_DECISION_RAIL": "b",
        }
        with mock.patch.dict(os.environ, env):
            driver = HostDriver(self.project, eval_dir=self.eval_dir)
            started = driver.call("architect_run_start", goal="document the service")
        self.assertEqual(calls, [])
        self.assertEqual((started["action"]["action"], started["action"]["job_id"]), ("DISPATCH", "decide:DP-01"))
        open_rec = self._dp01_record()
        self.assertEqual(open_rec["rail_fallback_reason"], "")

    def test_rail_b_invalid_quote_escalates_to_person_selection(self) -> None:
        def bad_quote_worker(action: Mapping[str, Any], _project: Path) -> WorkerResult:
            job_input = action["details"]["input"]
            key = job_input["candidates"][0]["key"]
            return WorkerResult(
                payload={
                    "schema_version": "jev-verdict-contract/v16.4",
                    "dp_id": job_input["dp_id"],
                    "contract_hash": job_input["contract_hash"],
                    "engine_kind": "harness_llm_subagent",
                    "model_id": "scripted-reviewer",
                    "verdicts": {
                        job_input["dp_id"]: {
                            "question_id": job_input["dp_id"],
                            "choice": key,
                            "confidence": 0.92,
                            "probabilities": {key: 0.92},
                            "abstained": False,
                            "low_confidence": False,
                            "evidence_quotes": [{"doc_path": "README.md", "quote": "FABRICATED_QUOTE_NOT_IN_FILE"}],
                            "rationale": "invalid quote",
                        }
                    },
                }
            )

        driver = HostDriver(self.project, workers={"decide": bad_quote_worker})
        started = driver.call("architect_run_start", goal="document the service")
        completed = driver.run_worker(started["action"])
        self.assertEqual(completed["decision"]["status"], "NEEDS_HUMAN")
        self.assertNotEqual(self._dp01_record()["status"], "DECIDED")
        stepped = driver.call("architect_run_step")
        self.assertEqual((stepped["state"], stepped["action"]["action"]), ("STAGE0_AWAITING_CLARIFICATION", "ASK_USER"))
        question = stepped["action"]["question"]
        self.assertEqual((question["question_id"], question["type"]), ("DP-01-CLARIFICATION", "SELECTION"))
        option_ids = [opt["option_id"] for opt in question["options"]]
        self.assertIn("none_of_these", option_ids)
        repo_root = Path(__file__).resolve().parents[2]
        roles = {
            a["skill_id"]: a.get("role")
            for a in FrameCatalog(self.project, repo_root).load_domain_archetypes()["archetypes"]
        }
        if any(opt["option_id"] not in roles for opt in question["options"] if opt["option_id"] != "none_of_these"):
            for opt in question["options"]:
                if opt["option_id"] != "none_of_these":
                    self.assertRegex(opt["detail"], r"^\d+ archetypes$")
            asked_cluster = driver.call(
                "architect_ask_user",
                request_id=question["request_id"],
                option_id=question["options"][0]["option_id"],
            )
            question = asked_cluster["action"]["question"]
            self.assertEqual((question["question_id"], question["type"]), ("DP-01-CLARIFICATION", "SELECTION"))
            self.assertIn("none_of_these", [opt["option_id"] for opt in question["options"]])
        for opt in question["options"]:
            if opt["option_id"] != "none_of_these":
                self.assertEqual(opt["detail"], roles[opt["option_id"]])
        chosen_id = question["options"][0]["option_id"]
        driver.call("architect_ask_user", request_id=question["request_id"], option_id=chosen_id)
        record = self._dp01_record()
        self.assertEqual((record["status"], record["choice"], record["decision_source"]), ("DECIDED", chosen_id, "person"))
        self._assert_dp_record_fields(record)

    def test_changed_subject_reopens_decided_ladder(self) -> None:
        decisions_dir = Path(self._tmp.name) / "decisions"
        policy = DecisionPolicy("DP-01", contract_hash="h1", min_confidence=0.6, author_agent="author")
        ladder = DecisionLadder(decisions_dir, policy, reviewer_rail=True, validate_verdict=lambda _p: [])
        cands = [{"key": "data-pipeline-architect", "label": "data-pipeline-architect", "detail": "Builds pipelines", "matched_signals": ["goal:etl"]}]
        ladder.resolve("subj-v1", cands, verified={"choice": "data-pipeline-architect", "rail": "deterministic"})
        self.assertEqual(ladder.record()["status"], "DECIDED")
        reopened = ladder.resolve("subj-v2", cands)
        self.assertEqual(reopened.status, "NEEDS_REVIEWER")
        self.assertIsNone(reopened.choice)
        rec = ladder.record()
        self.assertEqual((rec["status"], rec["subject_sha256"]), ("REVIEW_REQUESTED", "subj-v2"))
        self._assert_dp_record_fields(rec)

    def test_auto_mode_without_key_skips_rail_a_without_fallback_reason(self) -> None:
        ws = Path(self._tmp.name) / "ws_auto"
        ws.mkdir()
        gateway = UnifiedJevGateway()  # default rail_a=True, api_key=None
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "auto"}):
            for has_ranked in (True, False):
                verified, reason = resolve_rail_a(
                    ws,
                    "DP-05",
                    {"dp_id": "DP-05", "planes": ["p1"]},
                    min_confidence=0.6,
                    pass_choice="activate_plane",
                    jev_gateway=gateway,
                    has_ranked_candidate=has_ranked,
                )
                self.assertIsNone(verified)
                self.assertIsNone(reason)
            repo_root = Path(__file__).resolve().parents[2]
            stage2 = Stage2Decision(
                ws,
                ws / ".aaf",
                contracts_repo=ContractRepository(repo_root),
                reviewer_rail=True,
                jev_gateway=gateway,
            )
            state = stage2.resolve({"skills": [{"skill_id": "p1"}], "decision": {"verified": False}}, ["p1"])
            self.assertEqual((state["status"], state["rail_fallback_reason"]), ("NEEDS_REVIEWER", ""))
            dp05 = json.loads((ws / ".aaf" / "decisions" / "DP-05.json").read_text(encoding="utf-8"))
            self.assertEqual((dp05["status"], dp05["rail_fallback_reason"]), ("REVIEW_REQUESTED", ""))
            self._assert_dp_record_fields(dp05)

    def test_default_decision_source_only_allowed_for_dp_form(self) -> None:
        decisions_dir = Path(self._tmp.name) / "decisions_default"
        cands = [{"key": "prose", "label": "prose"}]
        dp01 = DecisionLadder(
            decisions_dir,
            DecisionPolicy("DP-01", contract_hash="h1", min_confidence=0.6, author_agent="author"),
            reviewer_rail=False,
            validate_verdict=lambda _p: [],
        )
        with self.assertRaises(ValueError):
            dp01.resolve("subj-1", cands, verified={"choice": "prose", "rail": "default"})
        dp_form = DecisionLadder(
            decisions_dir,
            DecisionPolicy("DP-FORM", contract_hash="h2", min_confidence=0.6, author_agent="author"),
            reviewer_rail=False,
            validate_verdict=lambda _p: [],
        )
        outcome = dp_form.resolve("subj-form", cands, verified={"choice": "prose", "rail": "default"})
        self.assertEqual((outcome.status, outcome.decision_source), ("DECIDED", "default"))


if __name__ == "__main__":
    unittest.main()
