"""GJ-NEG-09: when Rail A cannot answer, the decision falls to Rail B with the reason and is never a pass (task P03-04, SPEC_04 S04.3).

Rail A is the real transport of the real server composition (key, endpoint and timeout from the environment), pointed at a loopback stub that answers
500, 401, garbage, nothing in time, or a low noul. The decision is asked the way Stage 0 asks it (`evaluate_decision` on the server's own gateway).

Limit (P06-11 extends this journey): Stage 0 asks Rail A only when its own rule check cannot settle DP-01, so the whole run is not driven through a
failing rail here; the run's use of the reviewer rung is covered by `test_decision_ladder_flow.py`.
"""

from __future__ import annotations

import http.server
import json
import os
import threading
import time
from typing import Any
from unittest import mock

from tests.e2e.host_driver import HostDriver
from tests.e2e.neg_support import NegativeJourney

ANSWERS = {
    "5xx": (503, {"error": "down"}),
    "4xx": (401, {"error": "no"}),
    "garbage": (200, "not json at all"),
    "slow": (200, {}),
    "low": (200, {"model": "jev-x", "answers": {"verdict": {"type": "noul", "noul": 0.4}}}),
}
EXPECTED = {"5xx": "http_5xx", "4xx": "http_4xx", "garbage": "malformed", "slow": "timeout", "low": "abstain"}


def stub(mode: str) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if mode == "slow":
                time.sleep(1.5)
            status, body = ANSWERS[mode]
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

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class RailAFailureTests(NegativeJourney):
    def decide_with(self, mode: str) -> Any:
        server = stub(mode)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {"AAF_DECISION_API_KEY": "test-key-not-real", "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{server.server_address[1]}/v1", "AAF_DECISION_RAIL": "a", "AAF_JEV_TIMEOUT": "0.4"}
        with mock.patch.dict(os.environ, env):
            host = HostDriver(self.project, host_shape="one_call", harness="dsh")  # the composition reads the rail, key and endpoint when it is built
        return host.server.jev_gateway.evaluate_decision("DP-01", {"archetype": "backend-service-architect"})

    def test_every_failure_names_its_reason_and_is_never_a_pass(self) -> None:
        for mode, reason in EXPECTED.items():
            with self.subTest(mode=mode):
                verdict = self.decide_with(mode)
                self.assertEqual(verdict.rail_fallback_reason, reason)
                self.assertFalse(verdict.verified)
                self.assertFalse(verdict.is_pass, "a judge that could not answer must never read as a pass")

    def test_a_missing_key_in_rail_a_mode_says_so(self) -> None:
        with mock.patch.dict(os.environ, {"AAF_DECISION_RAIL": "a"}):
            for name in ("JEV_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY"):
                os.environ.pop(name, None)
            host = HostDriver(self.project, host_shape="one_call", harness="dsh")
        verdict = host.server.jev_gateway.evaluate_decision("DP-01", {"archetype": "x"})
        self.assertEqual((verdict.rail_fallback_reason, verdict.verified), ("key_missing", False))


if __name__ == "__main__":
    import unittest

    unittest.main()
