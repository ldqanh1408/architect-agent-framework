"""P02-22: the decision model is chosen by configuration, a JEV-only user sets one key, and an openai-compatible model answers the same call (S04.3).

No test reaches the network: the openai-compatible endpoint is a loopback server. The machine may hold real keys in its environment, so
every test names all of them (empty) when it builds a gateway, and the user's real home is never read or written.
"""

from __future__ import annotations

import contextlib
import http.server
import io
import json
import os
import tempfile
import threading
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.decision_rail import (
    DecisionModel,
    base_url_problem,
    resolve_decision_model,
    write_decision_model,
)
from architect_framework.domain.errors import AafError
from architect_framework.infrastructure.llm.decision_transport import MAX_DECISION_PAYLOAD_CHARS, OpenAICompatibleTransport, build_decision_payload
from architect_framework.infrastructure.llm.jev_transport import JevTransportError
from architect_framework.infrastructure.llm.key_store import KeyStore
from architect_framework.interfaces.bootstrap import build_jev_gateway

NO_KEYS = {name: "" for name in ("JEV_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY", "AAF_DECISION_API_KEY", "AAF_DECISION_RAIL", "AAF_DECISION_MODEL", "AAF_DECISION_BASE_URL", "AAF_DECISION_MODEL_ID")}
FAKE = "FAKE" + "-decision-key-" + "Q" * 16


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.workspace, self.home = self.root / "ws", self.root / "home"
        self.workspace.mkdir()
        self.home.mkdir()

    def env(self, **extra: str) -> dict[str, str]:
        return {**NO_KEYS, **extra}

    def config(self, where: str, payload: Mapping[str, Any]) -> None:
        path = (self.workspace if where == "workspace" else self.home) / ".aaf" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    def model(self, **env: str) -> DecisionModel:
        return resolve_decision_model(self.workspace, self.env(**env), self.home)


class ResolutionTests(Case):
    def test_the_default_is_jev(self) -> None:
        got = self.model()
        self.assertEqual((got.kind, got.source, got.label), ("jev", "default", "jev"))
        self.assertEqual(got.record(), {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"})

    def test_each_level_wins_over_the_later_ones(self) -> None:
        user = {"decision_model": "openai-compatible", "decision_base_url": "https://user.example/v1", "decision_model_id": "user-model"}
        workspace = {"decision_model": "openai-compatible", "decision_base_url": "https://ws.example/v1", "decision_model_id": "ws-model"}
        self.config("user", user)
        self.assertEqual((self.model().model_id, self.model().source), ("user-model", "user"))
        self.config("workspace", workspace)
        self.assertEqual((self.model().model_id, self.model().source), ("ws-model", "workspace"))
        got = self.model(AAF_DECISION_MODEL="openai-compatible", AAF_DECISION_BASE_URL="https://env.example/v1", AAF_DECISION_MODEL_ID="env-model")
        self.assertEqual((got.model_id, got.base_url, got.source, got.endpoint_host), ("env-model", "https://env.example/v1", "env", "env.example"))

    def test_env_can_go_back_to_jev_over_a_file(self) -> None:
        self.config("workspace", {"decision_model": "openai-compatible", "decision_base_url": "https://x.example/v1", "decision_model_id": "m"})
        self.assertEqual(self.model(AAF_DECISION_MODEL="jev").kind, "jev")

    def test_a_non_jev_model_is_labelled_not_measured(self) -> None:
        self.config("workspace", {"decision_model": "openai-compatible", "decision_base_url": "https://x.example/v1", "decision_model_id": "acme-7"})
        self.assertEqual(self.model().label, "your model acme-7, not measured")

    def test_an_unknown_kind_falls_back_to_jev_and_says_so(self) -> None:
        got = self.model(AAF_DECISION_MODEL="gpt-magic")
        self.assertEqual(got.kind, "jev")
        self.assertIn("gpt-magic", got.note)


class WriteTests(Case):
    def write(self, kind: str, **kw: Any) -> Path:
        return write_decision_model(kind, self.workspace, home=self.home, **kw)

    def test_openai_compatible_needs_a_url_and_a_model(self) -> None:
        for kw in ({}, {"base_url": "https://x.example/v1"}, {"model_id": "m"}):
            with self.subTest(kw=kw), self.assertRaises(AafError):
                self.write("openai-compatible", here=True, **kw)
        self.assertFalse((self.workspace / ".aaf").exists())

    def test_only_https_or_a_local_http_endpoint(self) -> None:
        self.assertIn("http", base_url_problem("http://models.example/v1"))
        self.assertIn("not an http", base_url_problem("ftp://x.example"))
        self.assertEqual(base_url_problem("https://models.example/v1"), "")
        for url in ("http://localhost:8080/v1", "http://127.0.0.1:1234/v1"):
            self.assertEqual(base_url_problem(url), "", url)
        with self.assertRaises(AafError):
            self.write("openai-compatible", here=True, base_url="http://models.example/v1", model_id="m")

    def test_jev_clears_the_other_fields_and_refuses_them(self) -> None:
        self.write("openai-compatible", here=True, base_url="https://x.example/v1", model_id="m")
        self.write("jev", here=True)
        self.assertEqual(json.loads((self.workspace / ".aaf" / "config.json").read_text(encoding="utf-8")), {"decision_model": "jev"})
        with self.assertRaises(AafError):
            self.write("jev", here=True, model_id="m")

    def test_here_writes_the_workspace_file_else_the_user_file_and_keeps_the_rail(self) -> None:
        self.config("workspace", {"decision_rail": "a"})
        self.write("openai-compatible", here=True, base_url="https://x.example/v1", model_id="m")
        data = json.loads((self.workspace / ".aaf" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual((data["decision_rail"], data["decision_model_id"]), ("a", "m"))
        self.write("jev", here=False)
        self.assertEqual(json.loads((self.home / ".aaf" / "config.json").read_text(encoding="utf-8"))["decision_model"], "jev")

    def test_a_new_control_folder_gets_its_gitignore(self) -> None:
        self.write("jev", here=True)
        self.assertEqual((self.workspace / ".aaf" / ".gitignore").read_text(encoding="utf-8"), "*\n")


class Cli(Case):
    def run_cli(self, *argv: str, stdin: str | None = None) -> tuple[int, dict[str, Any], str]:
        from architect_framework.interfaces.cli.main import main

        out, err = io.StringIO(), io.StringIO()
        patched = {**NO_KEYS, "HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, patched), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if stdin is not None:
                with mock.patch("sys.stdin", io.StringIO(stdin)):
                    code = main(["--workspace", str(self.workspace), *argv])
            else:
                code = main(["--workspace", str(self.workspace), *argv])
        return code, json.loads(out.getvalue()), out.getvalue() + err.getvalue()

    def test_a_jev_only_user_sets_one_key_and_nothing_else(self) -> None:
        code, doc, text = self.run_cli("config", "set-key", "--stdin", stdin=FAKE + "\n")
        self.assertEqual((code, doc["scope"], doc["name"]), (0, "user", "decision"))
        self.assertNotIn(FAKE, text, "the command never prints the key")
        with mock.patch.dict(os.environ, {**NO_KEYS, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            composition = build_jev_gateway(self.workspace)
        report = composition.report()
        self.assertEqual((report["effective"], report["key"], report["model"]["kind"]), ("a", "set (user file)", "jev"))
        self.assertNotIn(FAKE, json.dumps(report))

    def test_set_key_here_goes_to_the_workspace_and_remove_key_takes_it_away(self) -> None:
        self.run_cli("config", "set-key", "decision", "--here", "--stdin", stdin=FAKE)
        self.assertTrue((self.workspace / ".aaf" / "secrets.json").is_file())
        code, doc, _ = self.run_cli("config", "remove-key", "decision", "--here")
        self.assertEqual((code, doc["removed"]), (0, True))
        self.assertEqual(KeyStore(self.workspace, self.home).find("decision", NO_KEYS).source, "")

    def test_there_is_no_way_to_pass_the_key_as_an_argument(self) -> None:
        for argv in (["config", "set-key", "decision", FAKE], ["config", "set-key", "decision", "--key", FAKE], ["config", "set-key", FAKE], ["config", "set-key", "other"]):
            with self.subTest(argv=argv):
                try:
                    code, doc, _ = self.run_cli(*argv, stdin="")
                except SystemExit as exc:
                    code = int(exc.code or 0)
                else:
                    self.assertEqual(doc["status"], "ERROR")
                self.assertNotEqual(code, 0)
        self.assertFalse((self.home / ".aaf").exists() or (self.workspace / ".aaf").exists(), "nothing was written")

    def test_without_a_terminal_and_without_stdin_the_prompt_is_refused(self) -> None:
        code, doc, _ = self.run_cli("config", "set-key", "decision")
        self.assertEqual((code, doc["code"]), (2, "ERR-CONFIG-VALUE-INVALID"))

    def test_config_set_decision_model_writes_and_the_listing_shows_it(self) -> None:
        code, _, _ = self.run_cli("config", "set", "decision-model", "openai-compatible", "--base-url", "https://x.example/v1", "--model", "acme-7", "--here")
        self.assertEqual(code, 0)
        code, doc, _ = self.run_cli("config", "--setting", "rail.decision_model")
        self.assertEqual((doc["setting"]["value"], doc["setting"]["origin"]), ("openai-compatible", "workspace_file"))
        code, doc, _ = self.run_cli("config", "set", "decision-model", "openai-compatible", "--here")
        self.assertEqual((code, doc["code"]), (2, "ERR-CONFIG-VALUE-INVALID"))

    def test_a_missing_key_with_rail_a_tells_the_terminal_command_and_never_asks_in_chat(self) -> None:
        self.run_cli("config", "set", "decision-rail", "a", "--here")
        with mock.patch.dict(os.environ, {**NO_KEYS, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            report = build_jev_gateway(self.workspace).report()
        self.assertEqual(report["message"], "The decision service has no key. In a terminal, run `architect-runtime config set-key decision`.")
        self.assertNotIn("chat", report["message"].lower())


class _Endpoint(http.server.BaseHTTPRequestHandler):
    mode = "ok"
    seen: list[dict[str, Any]] = []

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        type(self).seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        mode = type(self).mode
        content = {
            "ok": {"choice": "pass", "confidence": 0.9, "reason": "fine"},
            "fenced": "```json\n" + json.dumps({"choice": "pass", "confidence": 0.8, "reason": "fenced"}) + "\n```",
            "unknown_option": {"choice": "maybe", "confidence": 0.9, "reason": "x"},
            "low": {"choice": "pass", "confidence": 0.4, "reason": "unsure"},
            "bad_confidence": {"choice": "pass", "confidence": "high", "reason": "x"},
            "prose": "I think it passes.",
        }.get(mode)
        status, payload = (500, {"error": "down"}) if mode == "5xx" else (401, {"error": "no"}) if mode == "4xx" else (200, {"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}}]})
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_a: object) -> None:
        return


class OpenAICompatibleTests(Case):
    def serve(self, mode: str) -> str:
        handler = type("H", (_Endpoint,), {"mode": mode, "seen": []})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.handler = handler
        return f"http://127.0.0.1:{server.server_address[1]}/v1"

    def gateway(self, mode: str):  # noqa: ANN201
        url = self.serve(mode)
        self.config("workspace", {"decision_rail": "a", "decision_model": "openai-compatible", "decision_base_url": url, "decision_model_id": "acme-7"})
        env = self.env(AAF_DECISION_API_KEY=FAKE)
        return build_jev_gateway(self.workspace, env, self.home)

    def decide(self, mode: str) -> Any:
        return self.gateway(mode).gateway.evaluate_decision("DP-01", {"archetype": "x"})

    def test_a_good_answer_settles_it_and_the_request_carries_the_option_ids_and_the_key_only_as_auth(self) -> None:
        verdict = self.decide("ok")
        self.assertEqual((verdict.rail, verdict.choice, verdict.verified, verdict.rail_fallback_reason), ("rail_a", "pass", True, ""))
        call = self.handler.seen[0]
        self.assertEqual((call["path"], call["auth"]), ("/v1/chat/completions", f"Bearer {FAKE}"))
        self.assertEqual(call["body"]["model"], "acme-7")
        self.assertNotIn(FAKE, json.dumps(call["body"]["messages"]))
        user = json.loads(call["body"]["messages"][1]["content"])
        self.assertEqual([o["id"] for o in user["options"]], ["pass", "fail"])

    def test_a_fenced_json_answer_is_read(self) -> None:
        self.assertTrue(self.decide("fenced").verified)

    def test_an_unknown_option_id_is_malformed_and_falls_to_rail_b(self) -> None:
        verdict = self.decide("unknown_option")
        self.assertEqual((verdict.verified, verdict.rail_fallback_reason), (False, "malformed"))

    def test_other_bad_answers_are_malformed_and_a_low_confidence_abstains(self) -> None:
        for mode, reason in (("bad_confidence", "malformed"), ("prose", "malformed"), ("low", "abstain"), ("5xx", "http_5xx"), ("4xx", "http_4xx")):
            with self.subTest(mode=mode):
                verdict = self.decide(mode)
                self.assertEqual((verdict.verified, verdict.rail_fallback_reason), (False, reason))
                self.assertFalse(verdict.is_pass)

    def test_the_payload_is_bounded_redacted_and_never_holds_the_key(self) -> None:
        shaped = "JEV_API_KEY=" + "Zq9" * 10  # the shape the scanner knows as a populated key
        text, ids = build_decision_payload({"dp_id": "DP-01", "subject": f"{shaped} " + FAKE + " " + "e" * (MAX_DECISION_PAYLOAD_CHARS * 2)}, FAKE)
        self.assertLessEqual(len(text), MAX_DECISION_PAYLOAD_CHARS + 200)
        self.assertNotIn(FAKE, text)
        self.assertNotIn("Zq9" * 10, text)
        self.assertEqual(ids, ["pass", "fail"])
        options = [{"id": "a", "label": "first"}, {"id": "b", "label": "second"}]
        self.assertEqual(build_decision_payload({"dp_id": "DP-01", "subject": "s", "options": options}, "")[1], ["a", "b"])

    def test_the_endpoint_must_be_https_or_local(self) -> None:
        with self.assertRaises(ValueError):
            OpenAICompatibleTransport("k", "http://models.example/v1", "m")
        with self.assertRaises(ValueError):
            OpenAICompatibleTransport("", "https://models.example/v1", "m")

    def test_a_transport_error_names_a_reason_the_gateway_knows(self) -> None:
        transport = OpenAICompatibleTransport("k", "http://127.0.0.1:9/v1", "m", timeout=0.5)
        with self.assertRaises(JevTransportError) as caught:
            transport({"dp_id": "DP-01", "subject": "s"})
        self.assertEqual(caught.exception.reason, "timeout")

    def test_an_unusable_model_configuration_means_rail_b_and_doctor_says_why(self) -> None:
        self.config("workspace", {"decision_rail": "a", "decision_model": "openai-compatible", "decision_base_url": "http://models.example/v1", "decision_model_id": "m"})
        composition = build_jev_gateway(self.workspace, self.env(AAF_DECISION_API_KEY=FAKE), self.home)
        report = composition.report()
        self.assertEqual(report["effective"], "b")
        self.assertIn("http", report["model"]["problem"])
        self.assertEqual(composition.gateway.evaluate_decision("DP-01", {"a": 1}).verified, False)


if __name__ == "__main__":
    unittest.main()
