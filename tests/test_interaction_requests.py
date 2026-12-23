"""Structured interaction requests (P02-11, DF-05, SPEC_06 S06.1-S06.4, SPEC_07 S07.1).

A person's answer is a structured choice, never free text mapped to a boolean. These tests pin the model, the validation order of
S06.4 and the append-only store through `InteractionService`, then the tool and the envelope that carry a request to the person.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jsonschema
import yaml

from architect_framework.application.interaction_service import DEFAULT_TTL, InteractionService
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.models import interaction as model
from tests.corpus import load_corpus, materialize as corpus_materialize
from tests.e2e.host_driver import HostDriver, ToolError, cli_answer_arguments, open_request
from tests.test_run_recovery import cli_json

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "user-interaction-request.schema.json").read_text(encoding="utf-8"))
CATALOG = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]
DIGEST = "a" * 64
NEW_DIGEST = "b" * 64
T0 = datetime(2026, 11, 21, 9, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class ServiceCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-interaction-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        self.clock = Clock()
        self.service = InteractionService(self.ws, clock=self.clock)

    def raise_request(self, kind: str = "APPROVAL", **overrides):
        spec = {
            "APPROVAL": dict(
                type="APPROVAL",
                question_id="approve_tree",
                prompt_intent="Approve the plan with this digest.",
                subject_kind="plan",
                options=model.approval_options(),
            ),
            "CLARIFICATION": dict(
                type="CLARIFICATION",
                question_id="contexts",
                prompt_intent="Name the bounded contexts.",
                subject_kind="question",
                options=[],
                allow_text=True,
            ),
            "SELECTION": dict(
                type="SELECTION",
                question_id="DP-01-ARCHETYPE-CLARIFICATION",
                prompt_intent="Choose the domain skill.",
                subject_kind="decision",
                options=[model.option("rest_backend", "REST backend"), model.option("batch_etl", "Batch ETL")],
            ),
        }[kind]
        spec.update(overrides)
        return self.service.raise_request(
            run_id="run-1", workspace_id="ws-1", state_version=7, subject_digest=DIGEST, **spec
        )

    def answer(self, request, **kwargs):
        kwargs.setdefault("state_version", 7)
        kwargs.setdefault("current_subject_digest", DIGEST)
        kwargs.setdefault("harness", "test-harness")
        return self.service.answer(request["request_id"], **kwargs)

    def code(self, request_id, **kwargs) -> str:
        kwargs.setdefault("state_version", 7)
        kwargs.setdefault("current_subject_digest", DIGEST)
        kwargs.setdefault("harness", "test-harness")
        with self.assertRaises(PipelineError) as caught:
            self.service.answer(request_id, **kwargs)
        return caught.exception.code


class RequestModelTests(ServiceCase):
    def test_a_raised_request_is_valid_against_the_schema_and_open(self) -> None:
        for kind in ("APPROVAL", "CLARIFICATION", "SELECTION"):
            request = self.raise_request(kind)
            jsonschema.validate(request, SCHEMA)
            self.assertEqual(request["status"], "OPEN")
            self.assertEqual(request["schema_version"], "aaf-interaction-request/v1")
            self.assertRegex(request["request_id"], r"^req-run-1-[0-9]+$")

    def test_the_request_expires_after_the_default_seven_days(self) -> None:
        request = self.raise_request()
        created = datetime.fromisoformat(request["created_at"])
        self.assertEqual(datetime.fromisoformat(request["expires_at"]) - created, DEFAULT_TTL)
        self.assertEqual(DEFAULT_TTL, timedelta(days=7))

    def test_an_approval_has_exactly_approve_reject_defer(self) -> None:
        self.assertEqual([o["option_id"] for o in self.raise_request()["options"]], ["approve", "reject", "defer"])

    def test_the_same_open_question_is_not_raised_twice(self) -> None:
        first = self.raise_request()
        again = self.raise_request()
        self.assertEqual(first["request_id"], again["request_id"])
        self.assertEqual(len(self.service.open_requests()), 1)

    def test_a_new_state_version_supersedes_the_old_request(self) -> None:
        first = self.raise_request()
        second = self.service.raise_request(
            run_id="run-1", workspace_id="ws-1", state_version=8, subject_digest=DIGEST,
            type="APPROVAL", question_id="approve_tree", prompt_intent="Approve the plan with this digest.",
            subject_kind="plan", options=model.approval_options(),
        )
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertEqual(self.service.get(first["request_id"])["status"], "SUPERSEDED")
        self.assertEqual([r["request_id"] for r in self.service.open_requests()], [second["request_id"]])

    def test_requests_and_answers_are_append_only_files_under_the_layout_keys(self) -> None:
        request = self.raise_request("SELECTION")
        self.answer(request, option_ids=["rest_backend"])
        base = self.ws / ".aaf" / "interaction"
        self.assertEqual(len((base / "requests.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(len((base / "answers.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        before = (base / "requests.jsonl").read_text(encoding="utf-8")
        self.raise_request("CLARIFICATION")
        self.assertTrue((base / "requests.jsonl").read_text(encoding="utf-8").startswith(before))


class ApprovalAnswerTests(ServiceCase):
    def test_free_text_is_never_an_approval(self) -> None:
        request = self.raise_request()
        for text in ("yes", "ok", "đồng ý", "approve"):
            self.assertEqual(self.code(request["request_id"], text=text), "ERR-INTERACTION-TEXT-NOT-ALLOWED", text)
        self.assertEqual(self.service.get(request["request_id"])["status"], "OPEN")

    def test_text_with_the_approve_option_is_refused(self) -> None:
        request = self.raise_request()
        self.assertEqual(
            self.code(request["request_id"], option_ids=["approve"], text="looks good"), "ERR-INTERACTION-TEXT-NOT-ALLOWED"
        )

    def test_the_approve_option_records_one_structured_answer(self) -> None:
        request = self.raise_request()
        result = self.answer(request, option_ids=["approve"], assurance="model_relayed")
        jsonschema.validate(result["answer"], SCHEMA)
        self.assertEqual(result["answer"]["option_ids"], ["approve"])
        self.assertEqual(result["answer"]["assurance"], "model_relayed")
        self.assertEqual(result["answer"]["request_type"], "APPROVAL")
        self.assertFalse(result["replayed"])
        self.assertEqual(self.service.get(request["request_id"])["status"], "ANSWERED")

    def test_reject_carries_a_reason(self) -> None:
        request = self.raise_request()
        result = self.answer(request, option_ids=["reject"], text="the billing context is missing")
        self.assertEqual(result["answer"]["text"], "the billing context is missing")
        jsonschema.validate(result["answer"], SCHEMA)

    def test_the_cli_records_its_own_assurance(self) -> None:
        request = self.raise_request()
        result = self.answer(request, option_ids=["defer"], assurance="cli_relayed")
        self.assertEqual(result["answer"]["assurance"], "cli_relayed")

    def test_an_answer_naming_nothing_is_refused(self) -> None:
        request = self.raise_request()
        self.assertEqual(self.code(request["request_id"]), "ERR-INTERACTION-OPTION-UNKNOWN")


class ValidationOrderTests(ServiceCase):
    def test_an_unknown_request_id(self) -> None:
        self.assertEqual(self.code("req-run-1-99", option_ids=["approve"]), "ERR-INTERACTION-UNKNOWN")

    def test_an_expired_request(self) -> None:
        request = self.raise_request()
        self.clock.now = T0 + DEFAULT_TTL + timedelta(seconds=1)
        self.assertEqual(self.code(request["request_id"], option_ids=["approve"]), "ERR-INTERACTION-EXPIRED")
        self.assertEqual(self.service.get(request["request_id"])["status"], "EXPIRED")

    def test_a_superseded_request_is_refused_as_expired(self) -> None:
        first = self.raise_request()
        self.service.raise_request(
            run_id="run-1", workspace_id="ws-1", state_version=9, subject_digest=DIGEST, type="APPROVAL",
            question_id="approve_tree", prompt_intent="Approve the plan with this digest.", subject_kind="plan",
            options=model.approval_options(),
        )
        self.assertEqual(self.code(first["request_id"], option_ids=["approve"]), "ERR-INTERACTION-EXPIRED")

    def test_a_stale_subject_digest(self) -> None:
        request = self.raise_request()
        self.assertEqual(
            self.code(request["request_id"], option_ids=["approve"], current_subject_digest=NEW_DIGEST),
            "ERR-INTERACTION-STALE",
        )

    def test_a_stale_state_version(self) -> None:
        request = self.raise_request()
        self.assertEqual(self.code(request["request_id"], option_ids=["approve"], state_version=8), "ERR-INTERACTION-STALE")

    def test_a_foreign_option(self) -> None:
        request = self.raise_request()
        self.assertEqual(self.code(request["request_id"], option_ids=["approve_everything"]), "ERR-INTERACTION-OPTION-UNKNOWN")

    def test_two_options_where_one_is_allowed(self) -> None:
        request = self.raise_request("SELECTION")
        self.assertEqual(
            self.code(request["request_id"], option_ids=["rest_backend", "batch_etl"]), "ERR-INTERACTION-OPTION-UNKNOWN"
        )

    def test_select_many_accepts_several(self) -> None:
        request = self.raise_request("SELECTION", select_many=True, question_id="DP-TASK")
        result = self.answer(request, option_ids=["rest_backend", "batch_etl"])
        self.assertEqual(sorted(result["answer"]["option_ids"]), ["batch_etl", "rest_backend"])

    def test_text_on_a_selection_is_refused(self) -> None:
        request = self.raise_request("SELECTION")
        self.assertEqual(
            self.code(request["request_id"], option_ids=["rest_backend"], text="because"), "ERR-INTERACTION-TEXT-NOT-ALLOWED"
        )

    def test_a_failed_validation_records_nothing(self) -> None:
        request = self.raise_request()
        self.code(request["request_id"], option_ids=["nope"])
        self.assertFalse((self.ws / ".aaf" / "interaction" / "answers.jsonl").exists())

    def test_the_first_failing_check_decides_the_code(self) -> None:
        request = self.raise_request()
        self.clock.now = T0 + DEFAULT_TTL + timedelta(days=1)
        self.assertEqual(
            self.code(request["request_id"], option_ids=["nope"], text="yes", current_subject_digest=NEW_DIGEST),
            "ERR-INTERACTION-EXPIRED",
        )
        self.clock.now = T0
        self.assertEqual(
            self.code(request["request_id"], option_ids=["nope"], text="yes", current_subject_digest=NEW_DIGEST),
            "ERR-INTERACTION-STALE",
        )
        self.assertEqual(self.code(request["request_id"], option_ids=["nope"], text="yes"), "ERR-INTERACTION-OPTION-UNKNOWN")


class ClarificationTests(ServiceCase):
    def test_a_clarification_accepts_text(self) -> None:
        request = self.raise_request("CLARIFICATION")
        result = self.answer(request, text="orders, billing")
        self.assertEqual(result["answer"]["text"], "orders, billing")
        self.assertEqual(result["answer"]["option_ids"], [])
        jsonschema.validate(result["answer"], SCHEMA)

    def test_a_clarification_with_neither_option_nor_text_is_refused(self) -> None:
        request = self.raise_request("CLARIFICATION")
        self.assertEqual(self.code(request["request_id"]), "ERR-INTERACTION-OPTION-UNKNOWN")


class ReplayTests(ServiceCase):
    def test_an_identical_replay_returns_the_first_decision_and_writes_nothing(self) -> None:
        request = self.raise_request()
        first = self.answer(request, option_ids=["approve"], idempotency_key="k-1")
        path = self.ws / ".aaf" / "interaction" / "answers.jsonl"
        before = path.read_text(encoding="utf-8")
        again = self.answer(request, option_ids=["approve"], idempotency_key="k-1")
        self.assertTrue(again["replayed"])
        self.assertEqual(again["answer"], first["answer"])
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_a_replay_is_still_a_replay_after_the_request_expired(self) -> None:
        request = self.raise_request()
        self.answer(request, option_ids=["approve"], idempotency_key="k-1")
        self.clock.now = T0 + timedelta(days=30)
        self.assertTrue(self.answer(request, option_ids=["approve"], idempotency_key="k-1")["replayed"])

    def test_a_different_answer_to_an_answered_request_is_refused(self) -> None:
        request = self.raise_request()
        self.answer(request, option_ids=["approve"], idempotency_key="k-1")
        self.assertEqual(
            self.code(request["request_id"], option_ids=["reject"], idempotency_key="k-1"), "ERR-INTERACTION-ALREADY-ANSWERED"
        )
        self.assertEqual(
            self.code(request["request_id"], option_ids=["reject"], idempotency_key="k-2"), "ERR-INTERACTION-ALREADY-ANSWERED"
        )
        answers = (self.ws / ".aaf" / "interaction" / "answers.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(answers), 1)

    def test_the_first_answer_stands_in_the_derived_view(self) -> None:
        request = self.raise_request()
        self.answer(request, option_ids=["defer"])
        self.assertEqual(self.service.answer_of(request["request_id"])["option_ids"], ["defer"])
        self.assertEqual(self.service.open_requests(), [])


class ErrorCatalogTests(unittest.TestCase):
    CODES = (
        "ERR-INTERACTION-UNKNOWN",
        "ERR-INTERACTION-EXPIRED",
        "ERR-INTERACTION-STALE",
        "ERR-INTERACTION-OPTION-UNKNOWN",
        "ERR-INTERACTION-TEXT-NOT-ALLOWED",
        "ERR-INTERACTION-ALREADY-ANSWERED",
    )

    def test_the_six_codes_are_registered_with_a_recovery(self) -> None:
        for code in self.CODES:
            entry = CATALOG[code]
            self.assertEqual(entry["category"], "interaction")
            self.assertEqual(entry["recovery"]["artifact"], ".aaf/interaction/requests.jsonl")
            self.assertTrue(entry["next_action"])

    def test_the_layout_names_both_stores(self) -> None:
        layout = yaml.safe_load((ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))["paths"]
        self.assertEqual(layout["interaction_requests"], "interaction/requests.jsonl")
        self.assertEqual(layout["interaction_answers"], "interaction/answers.jsonl")

    def test_the_old_free_text_mapping_is_gone(self) -> None:
        source = (ROOT / "architect_framework" / "interfaces" / "mcp" / "tools_jobs.py").read_text(encoding="utf-8")
        self.assertNotIn("_AFFIRMATIVE", source)


class ToolAndEnvelopeTests(unittest.TestCase):
    """The request travels in the ASK_USER envelope; the tool and the CLI answer it through one validation (S06.4, S07.1)."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-interaction-tool-")
        self.addCleanup(self._tmp.cleanup)
        # data_pipeline is not settled by the frame conditions, so the first step asks the person (Q-13).
        self.project = corpus_materialize(next(p for p in load_corpus() if p.id == "data_pipeline"), Path(self._tmp.name))
        self.driver = HostDriver(self.project, reviewer_rail=False)
        self.started = self.driver.call("architect_run_start", goal="document the service")

    def answers(self) -> list[dict]:
        path = self.project / ".aaf" / "interaction" / "answers.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []

    def test_the_ask_user_envelope_carries_the_stored_request(self) -> None:
        action = self.started["action"]
        self.assertEqual(action["action"], "ASK_USER")
        self.assertEqual(action["schema_version"], "aaf-action-envelope/v2")
        request = action["question"]
        jsonschema.validate(request, SCHEMA)
        self.assertEqual(request["status"], "OPEN")
        self.assertEqual(request, open_request(self.project, request["question_id"]))

    def test_asking_again_does_not_raise_a_second_request(self) -> None:
        first = self.started["action"]["question"]
        again = self.driver.call("architect_run_step")["action"]["question"]
        self.assertEqual(again["request_id"], first["request_id"])

    def test_the_tool_schema_names_a_request_not_a_question_and_a_string(self) -> None:
        tool = next(t for t in self.driver.rpc("tools/list")["tools"] if t["name"] == "architect_ask_user")
        properties = set(tool["inputSchema"]["properties"])
        self.assertEqual(tool["inputSchema"]["required"], ["request_id"])
        self.assertTrue({"request_id", "option_id", "option_ids", "text", "idempotency_key"} <= properties)
        self.assertFalse({"question_id", "answer", "host_session_log"} & properties)

    def test_free_text_does_not_answer_a_selection(self) -> None:
        request = self.started["action"]["question"]
        self.assertEqual(request["type"], "SELECTION")
        with self.assertRaises(ToolError) as caught:
            self.driver.call("architect_ask_user", request_id=request["request_id"], text="yes")
        self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", str(caught.exception))
        self.assertEqual(self.answers(), [])
        self.assertEqual(open_request(self.project, request["question_id"])["request_id"], request["request_id"])

    def test_the_mcp_answer_records_model_relayed_and_replays_without_a_second_step(self) -> None:
        request = self.started["action"]["question"]
        option = request["options"][0]["option_id"]
        first = self.driver.call(
            "architect_ask_user", request_id=request["request_id"], option_id=option, idempotency_key="k-1"
        )
        self.assertEqual((first["status"], first["replayed"]), ("ANSWER_RECORDED", False))
        self.assertEqual(first["answer"]["assurance"], "model_relayed")
        state, events = first["state"], (self.project / ".aaf" / "events.jsonl").read_text(encoding="utf-8")
        again = self.driver.call(
            "architect_ask_user", request_id=request["request_id"], option_id=option, idempotency_key="k-1"
        )
        self.assertTrue(again["replayed"])
        self.assertEqual((again["state"], again["answer"]), (state, first["answer"]))
        self.assertEqual((self.project / ".aaf" / "events.jsonl").read_text(encoding="utf-8"), events)
        self.assertEqual(len(self.answers()), 1)
        with self.assertRaises(ToolError) as caught:
            other = request["options"][-1]["option_id"] if len(request["options"]) > 1 else "none-of-these"
            self.driver.call("architect_ask_user", request_id=request["request_id"], option_id=other)
        self.assertRegex(str(caught.exception), "ERR-INTERACTION-(ALREADY-ANSWERED|OPTION-UNKNOWN)")

    def test_the_cli_answer_records_cli_relayed_and_the_next_request_follows(self) -> None:
        other = corpus_materialize(
            next(p for p in load_corpus() if p.id == "data_pipeline"), Path(self._tmp.name) / "cli"
        )
        _, begun = cli_json("--workspace", str(other), "start", "--harness", "dsh", "--goal", "document the service")
        request = begun["action"]["question"]
        _, answered = cli_json(
            "--workspace", str(other), *cli_answer_arguments(request, request["options"][0]["option_id"])
        )
        self.assertEqual(answered["answer"]["assurance"], "cli_relayed")
        self.assertNotEqual(answered["action"]["question"]["request_id"], request["request_id"])
        if answered["action"]["question"]["question_id"] == "DP-01-CLARIFICATION":
            request = answered["action"]["question"]
            _, answered = cli_json(
                "--workspace", str(other), *cli_answer_arguments(request, request["options"][0]["option_id"])
            )
            self.assertEqual(answered["answer"]["assurance"], "cli_relayed")
            self.assertNotEqual(answered["action"]["question"]["request_id"], request["request_id"])
        self.assertEqual(answered["action"]["question"]["question_id"], "contexts")

    def test_an_unknown_request_id_is_refused_with_its_code(self) -> None:
        with self.assertRaises(ToolError) as caught:
            self.driver.call("architect_ask_user", request_id="req-nope-1", option_id="approve")
        self.assertIn("ERR-INTERACTION-UNKNOWN", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
