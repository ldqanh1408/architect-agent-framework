"""P02-14: the decision rail is chosen by configuration, and a failing Rail A falls to Rail B with a reason (SPEC_04 S04.3).

No test here reaches the network: Rail A is a fake transport spy, or the real transport pointed at a loopback server.
The user's real home is never read or written: every test passes its own ``home`` or sets HOME/USERPROFILE to a temp folder.
"""

from __future__ import annotations

import http.server
import json
import os
import tempfile
import threading
import time
import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unittest import mock

from tests.frame_support import bundled_skill_fixture
from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy
from architect_framework.application.decision_rail import (
    FALLBACK_REASONS,
    RAIL_MODES,
    effective_rail,
    resolve_rail_setting,
    write_rail_setting,
)
from architect_framework.domain.errors import AafError
from architect_framework.infrastructure.llm.jev_transport import JevTransportError, TypesafeTransport
from architect_framework.infrastructure.llm.unified_jev_gateway import FALLBACK_REASONS as GATEWAY_REASONS
from architect_framework.interfaces.bootstrap import build_jev_gateway

KEY = {"AAF_DECISION_API_KEY": "test-key-not-real"}


class Spy:
    """A Rail A transport that records its calls and answers (or raises) as told."""

    def __init__(self, answer: Mapping[str, Any] | None = None, error: Exception | None = None) -> None:
        self.calls: list[Mapping[str, Any]] = []
        self.answer = dict(answer or {"choice": "pass", "confidence": 0.9, "rationale": "spy"})
        self.error = error

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        self.calls.append(payload)
        if self.error is not None:
            raise self.error
        return dict(self.answer)


class RailCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.workspace = self.root / "ws"
        self.home = self.root / "home"
        self.workspace.mkdir()
        self.home.mkdir()

    def write_config(self, where: Path, payload: Any) -> None:
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")

    def workspace_config(self, payload: Any) -> None:
        self.write_config(self.workspace / ".aaf" / "config.json", payload)

    def user_config(self, payload: Any) -> None:
        self.write_config(self.home / ".aaf" / "config.json", payload)

    def setting(self, environ: Mapping[str, str] | None = None) -> Any:
        return resolve_rail_setting(self.workspace, environ or {}, self.home)


class RailModeResolutionTests(RailCase):
    def test_the_default_is_auto(self) -> None:
        got = self.setting()
        self.assertEqual((got.mode, got.source), ("auto", "default"))

    def test_the_order_is_env_then_workspace_then_user_then_default(self) -> None:
        self.user_config({"decision_rail": "a"})
        self.assertEqual((self.setting().mode, self.setting().source), ("a", "user"))
        self.workspace_config({"decision_rail": "b"})
        self.assertEqual((self.setting().mode, self.setting().source), ("b", "workspace"))
        got = self.setting({"AAF_DECISION_RAIL": "auto"})
        self.assertEqual((got.mode, got.source), ("auto", "env"))

    def test_an_unreadable_or_unknown_value_is_skipped_and_said_so(self) -> None:
        self.user_config({"decision_rail": "b"})
        self.workspace_config("{not json")
        got = self.setting({"AAF_DECISION_RAIL": "turbo"})
        self.assertEqual((got.mode, got.source), ("b", "user"))
        self.assertIn("AAF_DECISION_RAIL", got.note)
        self.assertIn("workspace", got.note)

    def test_the_value_is_case_and_space_tolerant(self) -> None:
        self.assertEqual(self.setting({"AAF_DECISION_RAIL": " B "}).mode, "b")


class RailWriteTests(RailCase):
    def test_here_writes_the_workspace_file_and_keeps_other_keys(self) -> None:
        self.workspace_config({"other": 1})
        path = write_rail_setting("b", self.workspace, here=True, home=self.home)
        self.assertEqual(path, self.workspace / ".aaf" / "config.json")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"other": 1, "decision_rail": "b"})
        self.assertFalse((self.home / ".aaf").exists(), "the user file is untouched")

    def test_without_here_writes_the_user_file(self) -> None:
        path = write_rail_setting("a", self.workspace, here=False, home=self.home)
        self.assertEqual(path, self.home / ".aaf" / "config.json")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["decision_rail"], "a")
        self.assertFalse((self.workspace / ".aaf").exists())

    def test_what_was_written_is_what_resolves(self) -> None:
        for mode in RAIL_MODES:
            with self.subTest(mode=mode):
                write_rail_setting(mode, self.workspace, here=True, home=self.home)
                self.assertEqual(self.setting().mode, mode)

    def test_an_unknown_mode_is_refused_and_writes_nothing(self) -> None:
        with self.assertRaises(AafError) as caught:
            write_rail_setting("c", self.workspace, here=True, home=self.home)
        self.assertEqual(caught.exception.code, "ERR-CONFIG-VALUE-INVALID")
        self.assertFalse((self.workspace / ".aaf").exists())

    def test_a_file_that_is_not_json_is_not_overwritten(self) -> None:
        self.workspace_config("{not json")
        with self.assertRaises(AafError) as caught:
            write_rail_setting("a", self.workspace, here=True, home=self.home)
        self.assertEqual(caught.exception.code, "ERR-CONFIG-VALUE-INVALID")
        self.assertEqual((self.workspace / ".aaf" / "config.json").read_text(encoding="utf-8"), "{not json")


class EffectiveRailTests(RailCase):
    def effective(self, mode: str, key: bool) -> tuple[str, str]:
        write_rail_setting(mode, self.workspace, here=True, home=self.home)
        got = effective_rail(self.setting(), key_present=key)
        return got.rail, got.reason

    def test_auto_is_rail_a_with_a_key_and_rail_b_without(self) -> None:
        self.assertEqual(self.effective("auto", True)[0], "a")
        self.assertEqual(self.effective("auto", False)[0], "b")

    def test_a_with_a_key_is_a_and_without_one_falls_to_b_with_the_reason(self) -> None:
        self.assertEqual(self.effective("a", True)[0], "a")
        self.assertEqual(self.effective("a", False), ("b", "key_missing"))

    def test_b_is_b_whatever_the_key(self) -> None:
        self.assertEqual(self.effective("b", True)[0], "b")
        self.assertEqual(self.effective("b", False)[0], "b")


class GatewayRailTests(RailCase):
    def gateway(self, mode: str, spy: Spy, *, key: bool = True) -> Any:
        if mode:
            write_rail_setting(mode, self.workspace, here=True, home=self.home)
        return build_jev_gateway(self.workspace, KEY if key else {}, self.home, transport=spy).gateway

    def decide(self, gateway: Any) -> Any:
        return gateway.evaluate_decision("DP-01", {"archetype": "x"})

    def test_a_key_in_auto_asks_rail_a(self) -> None:
        spy = Spy()
        verdict = self.decide(self.gateway("auto", spy))
        self.assertEqual(len(spy.calls), 1)
        self.assertEqual((verdict.rail, verdict.choice, verdict.verified), ("rail_a", "pass", True))
        self.assertEqual(verdict.rail_fallback_reason, "")

    def test_no_key_in_auto_never_calls_the_transport_and_hands_to_rail_b(self) -> None:
        spy = Spy()
        verdict = self.decide(self.gateway("auto", spy, key=False))
        self.assertEqual(spy.calls, [])
        self.assertEqual((verdict.choice, verdict.verified, verdict.rail), ("abstain", False, "human_gate"))
        self.assertEqual(verdict.rail_fallback_reason, "", "auto without a key is not a failure of Rail A")

    def test_rail_b_by_config_never_calls_the_transport_even_with_a_key(self) -> None:
        spy = Spy()
        verdict = self.decide(self.gateway("b", spy))
        self.assertEqual(spy.calls, [], "Rail A must not be called when the rail is b")
        self.assertFalse(verdict.verified)
        self.assertEqual(verdict.rail_fallback_reason, "")

    def test_rail_a_by_config_without_a_key_falls_back_with_key_missing(self) -> None:
        spy = Spy()
        verdict = self.decide(self.gateway("a", spy, key=False))
        self.assertEqual(spy.calls, [])
        self.assertEqual(verdict.rail_fallback_reason, "key_missing")

    def test_every_failure_of_rail_a_falls_to_rail_b_with_its_reason(self) -> None:
        cases = {
            "timeout": JevTransportError("timeout", "ERR-JEV-UNREACHABLE: timed out"),
            "http_4xx": JevTransportError("http_4xx", "ERR-JEV-HTTP-401: no"),
            "http_5xx": JevTransportError("http_5xx", "ERR-JEV-HTTP-503: down"),
            "malformed": JevTransportError("malformed", "ERR-JEV-BAD-JSON"),
        }
        for reason, error in cases.items():
            with self.subTest(reason=reason):
                spy = Spy(error=error)
                verdict = self.decide(self.gateway("a", spy))
                self.assertEqual(len(spy.calls), 1)
                self.assertEqual(verdict.rail_fallback_reason, reason)
                self.assertFalse(verdict.verified)
                self.assertFalse(verdict.is_pass, "a judge that could not answer is never a pass")

    def test_a_python_timeout_from_any_transport_is_a_timeout(self) -> None:
        verdict = self.decide(self.gateway("a", Spy(error=TimeoutError("slow"))))
        self.assertEqual(verdict.rail_fallback_reason, "timeout")

    def test_noul_below_the_threshold_is_a_failed_rung_never_a_pass(self) -> None:
        spy = Spy({"choice": "fail", "confidence": 0.59, "rationale": "low"})
        verdict = self.decide(self.gateway("a", spy))
        self.assertFalse(verdict.is_pass)
        self.assertFalse(verdict.verified)
        self.assertEqual(verdict.rail_fallback_reason, "abstain")

    def test_noul_at_the_threshold_passes(self) -> None:
        spy = Spy({"choice": "pass", "confidence": 0.60, "rationale": "edge"})
        self.assertTrue(self.decide(self.gateway("a", spy)).verified)

    def test_the_two_vocabularies_are_the_same(self) -> None:
        self.assertEqual(set(FALLBACK_REASONS), set(GATEWAY_REASONS))
        self.assertEqual(set(FALLBACK_REASONS), {"timeout", "http_4xx", "http_5xx", "malformed", "key_missing", "abstain"})


class _Handler(http.server.BaseHTTPRequestHandler):
    mode = "ok"

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.mode == "slow":
            time.sleep(1.5)
        status, body = {
            "ok": (200, {"model": "jev-x", "answers": {"verdict": {"type": "noul", "noul": 0.9}}}),
            "low": (200, {"model": "jev-x", "answers": {"verdict": {"type": "noul", "noul": 0.4}}}),
            "5xx": (503, {"error": "down"}),
            "4xx": (401, {"error": "no"}),
            "garbage": (200, "not json at all"),
            "shape": (200, {"answers": {}}),
            "slow": (200, {}),
        }[self.mode]
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass

    def log_message(self, *_args: object) -> None:
        return


class RealTransportReasonTests(RailCase):
    """The real transport, against a loopback server, names why it failed."""

    def serve(self, mode: str) -> TypesafeTransport:
        handler = type("H", (_Handler,), {"mode": mode})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return TypesafeTransport("k", endpoint=f"http://127.0.0.1:{server.server_address[1]}/v1", timeout=0.3)

    def reason_of(self, mode: str) -> str:
        with self.assertRaises(JevTransportError) as caught:
            self.serve(mode)({"dp_id": "DP-01", "subject": "s"})
        return caught.exception.reason

    def test_each_failure_carries_its_reason(self) -> None:
        for mode, reason in (("5xx", "http_5xx"), ("4xx", "http_4xx"), ("garbage", "malformed"), ("shape", "malformed"), ("slow", "timeout")):
            with self.subTest(mode=mode):
                self.assertEqual(self.reason_of(mode), reason)

    def test_the_messages_keep_their_error_prefixes(self) -> None:
        with self.assertRaises(RuntimeError) as caught:
            self.serve("5xx")({"dp_id": "DP-01", "subject": "s"})
        self.assertIn("ERR-JEV-HTTP-503", str(caught.exception))

    def test_a_low_noul_is_reported_as_a_score_the_gateway_rejects(self) -> None:
        answer = self.serve("low")({"dp_id": "DP-01", "subject": "s"})
        self.assertLess(answer["confidence"], 0.60)
        self.assertEqual(answer["choice"], "fail")


class LadderRecordsTheReasonTests(RailCase):
    def test_the_reviewer_request_names_why_rail_a_was_skipped(self) -> None:
        ladder = DecisionLadder(
            self.workspace / ".aaf" / "decisions",
            DecisionPolicy("DP-01", "h", 0.6, "author"),
            reviewer_rail=True,
            validate_verdict=lambda _p: [],
        )
        outcome = ladder.resolve("s1", [{"key": "x", "label": "X"}], rail_fallback_reason="timeout")
        self.assertEqual(outcome.status, "NEEDS_REVIEWER")
        self.assertEqual(outcome.rail_fallback_reason, "timeout")
        self.assertEqual(ladder.record()["rail_fallback_reason"], "timeout")

    def test_an_unknown_reason_is_refused(self) -> None:
        ladder = DecisionLadder(
            self.workspace / ".aaf" / "decisions",
            DecisionPolicy("DP-01", "h", 0.6, "author"),
            reviewer_rail=True,
            validate_verdict=lambda _p: [],
        )
        with self.assertRaises(ValueError):
            ladder.resolve("s1", [{"key": "x"}], rail_fallback_reason="because")


class DoctorAndConfigTests(RailCase):
    def env(self, **extra: str) -> Any:
        base = {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        return mock.patch.dict(os.environ, {**base, **extra})

    def doctor(self, **extra: str) -> dict[str, Any]:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        clean = {k: "" for k in ("AAF_DECISION_API_KEY", "JEV_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY", "AAF_DECISION_RAIL")}
        with bundled_skill_fixture(), self.env(**{**clean, **extra}):
            return ArchitectMcpServer(self.workspace).architect_doctor()["decision_rail"]

    def test_doctor_shows_the_effective_rail_its_source_and_the_key_source_without_the_key(self) -> None:
        none = self.doctor()
        self.assertEqual((none["mode"], none["source"], none["effective"], none["key"]), ("auto", "default", "b", "missing"))
        self.assertTrue(none["reason"])
        keyed = self.doctor(AAF_DECISION_API_KEY="secret-value-123")
        self.assertEqual((keyed["effective"], keyed["key"]), ("a", "set (env)"))
        self.assertNotIn("secret-value-123", json.dumps(keyed))

    def test_doctor_follows_the_configured_mode(self) -> None:
        write_rail_setting("b", self.workspace, here=True, home=self.home)
        got = self.doctor(AAF_DECISION_API_KEY="k")
        self.assertEqual((got["mode"], got["source"], got["effective"]), ("b", "workspace", "b"))
        self.assertEqual(self.doctor(AAF_DECISION_API_KEY="k", AAF_DECISION_RAIL="a")["source"], "env")

    def run_cli(self, *argv: str) -> tuple[int, dict[str, Any]]:
        import contextlib
        import io

        from architect_framework.interfaces.cli.main import main

        out = io.StringIO()
        with self.env(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--workspace", str(self.workspace), *argv])
        return code, json.loads(out.getvalue())

    def test_config_set_decision_rail_here_writes_the_workspace_file(self) -> None:
        code, doc = self.run_cli("config", "set", "decision-rail", "b", "--here")
        self.assertEqual(code, 0, doc)
        self.assertEqual(json.loads((self.workspace / ".aaf" / "config.json").read_text(encoding="utf-8"))["decision_rail"], "b")
        self.assertFalse((self.home / ".aaf").exists())
        code, doc = self.run_cli("config", "--setting", "rail.mode")
        self.assertEqual((code, doc["setting"]["value"]), (0, "b"))

    def test_config_set_decision_rail_without_here_writes_the_user_file(self) -> None:
        code, _ = self.run_cli("config", "set", "decision-rail", "a")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads((self.home / ".aaf" / "config.json").read_text(encoding="utf-8"))["decision_rail"], "a")
        self.assertFalse((self.workspace / ".aaf").exists())

    def test_config_set_refuses_an_unknown_value_and_an_unknown_setting(self) -> None:
        code, doc = self.run_cli("config", "set", "decision-rail", "fast", "--here")
        self.assertEqual((code, doc["code"]), (2, "ERR-CONFIG-VALUE-INVALID"))
        code, doc = self.run_cli("config", "set", "no-such-thing", "x")
        self.assertEqual((code, doc["code"]), (2, "ERR-CONFIG-SETTING-UNKNOWN"))
        self.assertFalse((self.workspace / ".aaf").exists())


class JevThresholdBehaviourTests(unittest.TestCase):
    def test_rail_a_confidence_threshold_behaviour(self) -> None:
        """AC3: Rail A answer with confidence 0.59 falls back; 0.60 is accepted; is_pass respects threshold."""
        from architect_framework.infrastructure.llm.unified_jev_gateway import (
            JevVerdict,
            UnifiedJevGateway,
        )

        # 1. JevVerdict.is_pass behaviour at 0.59 vs 0.60
        v_low = JevVerdict(decision_point="DP-01", choice="pass", confidence=0.59, verified=True, rail="rail_a")
        v_ok = JevVerdict(decision_point="DP-01", choice="pass", confidence=0.60, verified=True, rail="rail_a")
        self.assertFalse(v_low.is_pass)
        self.assertTrue(v_ok.is_pass)

        # 2. UnifiedJevGateway with transport stub: 0.59 falls back (rail_fallback_reason="abstain")
        stub_59 = lambda payload: {"choice": "pass", "confidence": 0.59, "rationale": "low confidence"}
        gw_59 = UnifiedJevGateway(transport_call=stub_59, api_key="test-key")
        verdict_59 = gw_59.evaluate_decision("DP-01", "subject")
        self.assertEqual(verdict_59.choice, "abstain")
        self.assertEqual(verdict_59.rail_fallback_reason, "abstain")
        self.assertEqual(verdict_59.rail, "human_gate")

        # 3. UnifiedJevGateway with transport stub: 0.60 is accepted on rail_a
        stub_60 = lambda payload: {"choice": "pass", "confidence": 0.60, "rationale": "confident pass"}
        gw_60 = UnifiedJevGateway(transport_call=stub_60, api_key="test-key")
        verdict_60 = gw_60.evaluate_decision("DP-01", "subject")
        self.assertEqual(verdict_60.choice, "pass")
        self.assertEqual(verdict_60.rail, "rail_a")
        self.assertTrue(verdict_60.verified)
        self.assertTrue(verdict_60.is_pass)


if __name__ == "__main__":
    unittest.main()
