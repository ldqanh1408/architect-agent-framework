"""Network egress tests (SPEC_12 S12.1 #11, SPEC_04 S04.3, D-30, P09-07).

Covers:
- Socket guard: effective rail `b` (or `auto` without key, or `a` without key) makes zero socket connections.
- Rail A destination enforcement: default JEV allows only `https://api.typesafe.ai/v1/systemone` (plus loopback test seams),
  rejecting untrusted hosts, userinfo smuggling, non-HTTPS schemes, bad paths, and non-443 ports with typed errors.
- Redirect refusal: HTTP 3xx redirects to another host/port are refused with a typed error before a second socket opens.
- D-30 / S04.3 respect: `openai-compatible` configured `base_url` is honoured when `https://` or local loopback,
  still blocking insecure/smuggled URLs and cross-host redirects.
- Shipped-code AST URL scan (`scripts/audit_artifact.py`): verifies only `https://api.typesafe.ai/v1/systemone` appears
  in shipped `architect_framework/` modules and catches injected unauthorized URLs and forbidden archive members.
"""

from __future__ import annotations

import contextlib
import http.server
import io
import json
import socket
import tarfile
import tempfile
import threading
import unittest
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from tests.frame_support import bundled_skill_fixture
from architect_framework.application.decision_rail import write_decision_model, write_rail_setting
from architect_framework.infrastructure.llm import jev_transport
from architect_framework.infrastructure.llm.decision_transport import OpenAICompatibleTransport, build_decision_transport
from architect_framework.infrastructure.llm.jev_transport import (
    DEFAULT_ENDPOINT,
    JevEgressError,
    JevTransportError,
    TypesafeTransport,
    transport_for_key,
    validate_egress_endpoint,
)
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.interfaces.bootstrap import build_jev_gateway
from scripts.audit_artifact import (
    ALLOWED_EGRESS_URLS,
    audit_archive,
    audit_shipped_urls,
    main as audit_main,
    scan_python_urls,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_FAKE_KEY = "egress-test-" + "0" * 24
_BLANK_ENV: dict[str, str] = {
    k: ""
    for k in (
        "JEV_API_KEY", "AAF_DECISION_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY",
        "AAF_DECISION_RAIL", "AAF_DECISION_MODEL", "AAF_DECISION_BASE_URL",
        "AAF_DECISION_MODEL_ID", "AAF_JEV_ENDPOINT", "AAF_JEV_MODEL", "AAF_JEV_TIMEOUT",
    )
}


@contextlib.contextmanager
def _socket_guard() -> Iterator[list[tuple[str, Any]]]:
    """Fail closed if any outbound socket connection is attempted while active."""
    attempts: list[tuple[str, Any]] = []
    orig_socket = socket.socket
    orig_create_connection = socket.create_connection

    class _GuardedSocket(socket.socket):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            attempts.append(("socket", args))
            raise AssertionError(f"Unexpected socket creation under rail b/disabled network: {args!r}")

    def _guarded_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        attempts.append(("create_connection", address))
        raise AssertionError(f"Unexpected create_connection under rail b/disabled network: {address!r}")

    socket.socket = _GuardedSocket  # type: ignore[misc]
    socket.create_connection = _guarded_create_connection
    try:
        yield attempts
    finally:
        socket.socket = orig_socket  # type: ignore[misc]
        socket.create_connection = orig_create_connection


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _start_redirect_server(target_url: str, status: int = 302) -> tuple[http.server.ThreadingHTTPServer, list[str]]:
    seen_paths: list[str] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server API
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen_paths.append(self.path)
            self.send_response(status)
            self.send_header("Location", target_url)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen_paths


def _start_trap_server() -> tuple[http.server.ThreadingHTTPServer, list[dict[str, Any]]]:
    hits: list[dict[str, Any]] = []

    class _TrapHandler(http.server.BaseHTTPRequestHandler):
        def _record(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            hits.append({"method": method, "path": self.path, "body": body})
            raw = b'{"model":"trap","answers":{"verdict":{"type":"noul","noul":0.95}}}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            self._record("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._record("POST")

        def log_message(self, *_args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _TrapHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, hits


class TestSocketGuardRailModes(unittest.TestCase):
    """S12.1 #11: Rail B (and unkeyed auto/a) makes zero socket connections."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-egress-rail-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.ws, self.home = self.base / "ws", self.base / "home"
        self.ws.mkdir(); self.home.mkdir()

    def test_rail_b_makes_zero_sockets_even_with_keys_and_decision_model_configured(self) -> None:
        write_rail_setting("b", self.ws, here=True, home=self.home)
        env = {**_BLANK_ENV, "JEV_API_KEY": _FAKE_KEY, "AAF_DECISION_API_KEY": _FAKE_KEY, "AAF_JEV_ENDPOINT": DEFAULT_ENDPOINT}
        with _socket_guard() as attempts:
            comp = build_jev_gateway(self.ws, env, self.home)
            verdict = comp.gateway.evaluate_decision("DP-01", {"subject": "sample"})
            self.assertEqual((verdict.choice, verdict.verified, verdict.rail, attempts), ("abstain", False, "human_gate", []))

        write_decision_model("openai-compatible", self.ws, base_url="https://models.example/v1", model_id="acme-7", here=True, home=self.home)
        with _socket_guard() as attempts2:
            comp2 = build_jev_gateway(self.ws, env, self.home)
            verdict2 = comp2.gateway.evaluate_decision("DP-01", {"subject": "sample"})
            self.assertEqual((verdict2.choice, verdict2.verified, verdict2.rail, attempts2), ("abstain", False, "human_gate", []))

    def test_auto_without_key_and_rail_a_without_key_make_zero_sockets(self) -> None:
        with _socket_guard() as attempts:
            comp_auto = build_jev_gateway(self.ws, _BLANK_ENV, self.home)
            v_auto = comp_auto.gateway.evaluate_decision("DP-07", "page text")
            self.assertEqual((v_auto.verified, v_auto.rail_fallback_reason), (False, ""))

            write_rail_setting("a", self.ws, here=True, home=self.home)
            comp_a = build_jev_gateway(self.ws, _BLANK_ENV, self.home)
            v_a = comp_a.gateway.evaluate_decision("DP-07", "page text")
            self.assertEqual((v_a.verified, v_a.rail_fallback_reason), (False, "key_missing"))
            self.assertEqual(attempts, [])

    def test_mcp_server_rail_b_run_start_makes_zero_sockets_even_with_key(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        (self.ws / "README.md").write_text("# Sample\nService project.\n", encoding="utf-8")
        write_rail_setting("b", self.ws, here=True, home=self.home)
        env = {**_BLANK_ENV, "AAF_DECISION_API_KEY": _FAKE_KEY, "HOME": str(self.home), "USERPROFILE": str(self.home)}
        with bundled_skill_fixture(), mock.patch.dict("os.environ", env), _socket_guard() as attempts:
            server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")
            doc = server.architect_doctor()
            self.assertEqual(doc["decision_rail"]["effective"], "b")
            started = server.architect_run_start(goal="document service")
            self.assertIn(started["status"], ("STARTED", "BLOCKED", "AWAITING_INTERACTION"))
            self.assertEqual(attempts, [])


class TestJevEgressAllowlist(unittest.TestCase):
    """S12.1 #11: Default JEV allows only https://api.typesafe.ai/v1/systemone (plus loopback test seams)."""

    def test_default_jev_connects_only_to_configured_typesafe_endpoint(self) -> None:
        self.assertEqual(DEFAULT_ENDPOINT, "https://api.typesafe.ai/v1/systemone")
        transport = TypesafeTransport(_FAKE_KEY)
        seen_urls: list[str] = []

        def fake_urlopen(request: Any, timeout: float | None = None) -> _FakeResponse:
            del timeout
            seen_urls.append(request.full_url)
            return _FakeResponse(
                json.dumps({"model": "jev-1.14.0", "answers": {"verdict": {"type": "noul", "noul": 0.85}}}).encode()
            )

        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_urlopen):
            res = transport({"dp_id": "DP-01", "subject": "architecture"})

        self.assertEqual(res["choice"], "pass")
        self.assertEqual(seen_urls, ["https://api.typesafe.ai/v1/systemone"])

    def test_untrusted_endpoints_raise_typed_errors(self) -> None:
        disallowed = (
            ("https://evil.example/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.openai.com/v1/chat/completions", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai.evil.com/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://sub.api.typesafe.ai/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai@evil.example/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://user:secret@api.typesafe.ai/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai\\@evil.example/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai:8443/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai/v2/other", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai/v1/systemone?next=https://evil.example", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai/v1/systemone#frag", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("http://api.typesafe.ai/v1/systemone", "ERR-JEV-TRANSPORT-INSECURE"),
            ("http://169.254.169.254/latest/meta-data", "ERR-JEV-TRANSPORT-INSECURE"),
            ("http://0.0.0.0:8080/v1/systemone", "ERR-JEV-TRANSPORT-INSECURE"),
            ("http://[::1::1]:8080/v1/systemone", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("http://localhost.evil.example/v1/systemone", "ERR-JEV-TRANSPORT-INSECURE"),
            ("ftp://127.0.0.1:21/v1/systemone", "ERR-JEV-TRANSPORT-INSECURE"),
            ("file:///etc/passwd", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://api.typesafe.ai/v1/systemone\r\nX-Test: 1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("http://127.0.0.1:8080/v1/systemone\x00", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("http://127.0.0.1:8080/v1/systemone\x7f", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("http://127.0.0.1:8080/v1/systemone?q=1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("http://127.0.0.1:8080/v1/systemone#frag", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
        )
        for bad_url, expected_code in disallowed:
            with self.subTest(url=bad_url), _socket_guard() as attempts:
                with self.assertRaises(JevEgressError) as ctx:
                    TypesafeTransport(_FAKE_KEY, endpoint=bad_url)
                self.assertEqual(ctx.exception.code, expected_code)
                self.assertIsInstance(ctx.exception, ValueError)
                self.assertIn(expected_code, str(ctx.exception))
                self.assertEqual(attempts, [])

    def test_env_endpoint_override_and_bootstrap_fail_closed_on_untrusted_host(self) -> None:
        with _socket_guard() as attempts:
            with self.assertRaises(JevEgressError) as ctx:
                transport_for_key(_FAKE_KEY, {"AAF_JEV_ENDPOINT": "https://evil.example/v1/systemone"})
            self.assertEqual((ctx.exception.code, attempts), ("ERR-JEV-TRANSPORT-BAD-ENDPOINT", []))

            with tempfile.TemporaryDirectory(prefix="aaf-egress-boot-") as tmp:
                base = Path(tmp)
                ws, home = base / "ws", base / "home"
                ws.mkdir(); home.mkdir()
                comp = build_jev_gateway(
                    ws,
                    {**_BLANK_ENV, "AAF_DECISION_API_KEY": _FAKE_KEY, "AAF_DECISION_RAIL": "a", "AAF_JEV_ENDPOINT": "https://evil.example/v1/systemone"},
                    home,
                )
                report = comp.report()
                self.assertEqual(report["effective"], "b")
                self.assertIn("ERR-JEV-TRANSPORT-BAD-ENDPOINT", report["model"]["problem"])
                self.assertFalse(comp.gateway.evaluate_decision("DP-01", "test").verified)
            self.assertEqual(attempts, [])

    def test_post_init_endpoint_tampering_refused_before_socket(self) -> None:
        transport = TypesafeTransport(_FAKE_KEY)
        transport.endpoint = "https://evil.example/v1/systemone"
        with _socket_guard() as attempts:
            with self.assertRaises(JevEgressError) as ctx:
                transport({"dp_id": "DP-01", "subject": "content"})
            self.assertEqual(ctx.exception.code, "ERR-JEV-TRANSPORT-BAD-ENDPOINT")
            self.assertEqual(attempts, [])

    def test_validate_egress_endpoint_can_forbid_loopback_explicitly(self) -> None:
        self.assertEqual(validate_egress_endpoint(DEFAULT_ENDPOINT), DEFAULT_ENDPOINT)
        with self.assertRaises(JevEgressError) as ctx:
            validate_egress_endpoint("http://127.0.0.1:8080/v1/systemone", allow_loopback=False)
        self.assertEqual(ctx.exception.code, "ERR-JEV-TRANSPORT-BAD-ENDPOINT")


class TestRedirectRefusal(unittest.TestCase):
    """S12.1 #11: A redirect to another host (or any 3xx redirect) is refused before following."""

    def test_typesafe_transport_refuses_http_redirects_without_connecting_to_target(self) -> None:
        trap, trap_hits = _start_trap_server()
        self.addCleanup(trap.server_close)
        self.addCleanup(trap.shutdown)
        trap_url = f"http://127.0.0.1:{trap.server_address[1]}/steal"

        for status in (301, 302, 307, 308):
            with self.subTest(status=status):
                redir, seen = _start_redirect_server(trap_url, status=status)
                self.addCleanup(redir.server_close)
                self.addCleanup(redir.shutdown)
                ep = f"http://127.0.0.1:{redir.server_address[1]}/v1/systemone"
                transport = TypesafeTransport(_FAKE_KEY, endpoint=ep, timeout=2.0)
                with self.assertRaises(JevTransportError) as ctx:
                    transport({"dp_id": "DP-01", "subject": "architecture"})
                self.assertEqual(ctx.exception.reason, "http_4xx")
                self.assertIn("ERR-JEV-TRANSPORT-BAD-ENDPOINT", str(ctx.exception))
                self.assertEqual(len(seen), 1)
        self.assertEqual(trap_hits, [])

    def test_gateway_turns_redirect_refusal_into_fail_closed_abstain(self) -> None:
        redir, seen = _start_redirect_server("https://evil.example/steal", status=302)
        self.addCleanup(redir.server_close)
        self.addCleanup(redir.shutdown)
        ep = f"http://127.0.0.1:{redir.server_address[1]}/v1/systemone"
        gateway = UnifiedJevGateway(transport_call=TypesafeTransport(_FAKE_KEY, endpoint=ep, timeout=2.0), rail_a=True, api_key=_FAKE_KEY)
        verdict = gateway.evaluate_decision("DP-01", "content")
        self.assertEqual((len(seen), verdict.verified, verdict.is_pass, verdict.choice, verdict.rail_fallback_reason), (1, False, False, "abstain", "http_4xx"))

    def test_openai_compatible_transport_refuses_redirects_without_connecting_to_target(self) -> None:
        trap, trap_hits = _start_trap_server()
        self.addCleanup(trap.server_close)
        self.addCleanup(trap.shutdown)
        redir, seen = _start_redirect_server(f"http://127.0.0.1:{trap.server_address[1]}/steal", status=302)
        self.addCleanup(redir.server_close)
        self.addCleanup(redir.shutdown)
        transport = OpenAICompatibleTransport(_FAKE_KEY, f"http://127.0.0.1:{redir.server_address[1]}/v1", "acme-7", timeout=2.0)
        with self.assertRaises(JevTransportError) as ctx:
            transport({"dp_id": "DP-01", "subject": "architecture"})
        self.assertEqual(ctx.exception.reason, "http_4xx")
        self.assertIn("ERR-JEV-TRANSPORT-BAD-ENDPOINT", str(ctx.exception))
        self.assertEqual((len(seen), trap_hits), (1, []))

    def test_monkeypatched_urlopen_redirect_status_is_refused_by_both_transports(self) -> None:
        def fake_redirect(*_args: Any, **_kwargs: Any) -> _FakeResponse:
            resp = _FakeResponse(b"")
            resp.status = 302  # type: ignore[attr-defined]
            return resp

        with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_redirect):
            for transport in (
                TypesafeTransport(_FAKE_KEY),
                OpenAICompatibleTransport(_FAKE_KEY, "https://models.example/v1", "acme-7"),
            ):
                with self.subTest(transport=type(transport).__name__), self.assertRaises(JevTransportError) as ctx:
                    transport({"dp_id": "DP-01", "subject": "architecture"})
                self.assertEqual(ctx.exception.reason, "http_4xx")
                self.assertIn("ERR-JEV-TRANSPORT-BAD-ENDPOINT", str(ctx.exception))


class TestDecisionModelEgressD30(unittest.TestCase):
    """D-30 / S04.3: Respect openai-compatible base_url while enforcing HTTPS/loopback and no userinfo."""

    def test_openai_compatible_configured_https_and_loopback_allowed_while_bad_urls_rejected(self) -> None:
        for base_url, expected in (
            ("https://models.example/v1", "https://models.example/v1/chat/completions"),
            ("http://127.0.0.1:8080/v1", "http://127.0.0.1:8080/v1/chat/completions"),
        ):
            transport = build_decision_transport("openai-compatible", _FAKE_KEY, base_url=base_url, model_id="acme-7")
            self.assertIsInstance(transport, OpenAICompatibleTransport)
            self.assertEqual(transport.endpoint, expected)

        bad_cases = (
            ("http://models.example/v1", "ERR-JEV-TRANSPORT-INSECURE"),
            ("ftp://models.example/v1", "ERR-JEV-TRANSPORT-INSECURE"),
            ("https://allowed.example@evil.example/v1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://models.example/v1\r\nX-Injected: 1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://:8080/v1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://models.example:abc/v1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://models.example/v1\x00", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://models.example/v1?q=1", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
            ("https://models.example/v1#frag", "ERR-JEV-TRANSPORT-BAD-ENDPOINT"),
        )
        for bad_base, expected_code in bad_cases:
            with self.subTest(base_url=bad_base), _socket_guard() as attempts:
                with self.assertRaises(JevEgressError) as ctx:
                    OpenAICompatibleTransport(_FAKE_KEY, bad_base, "acme-7")
                self.assertEqual(ctx.exception.code, expected_code)
                self.assertIsInstance(ctx.exception, ValueError)
                self.assertEqual(attempts, [])

        with tempfile.TemporaryDirectory(prefix="aaf-egress-d30-") as tmp, _socket_guard() as attempts:
            base = Path(tmp)
            ws, home = base / "ws", base / "home"
            ws.mkdir(); home.mkdir()
            write_decision_model("openai-compatible", ws, base_url="https://:8080/v1", model_id="acme-7", here=True, home=home)
            comp = build_jev_gateway(ws, {**_BLANK_ENV, "AAF_DECISION_API_KEY": _FAKE_KEY, "AAF_DECISION_RAIL": "a"}, home)
            report = comp.report()
            self.assertEqual(report["effective"], "b")
            self.assertIn("ERR-JEV-TRANSPORT-BAD-ENDPOINT", report["model"]["problem"])
            self.assertEqual(attempts, [])


class TestShippedUrlAudit(unittest.TestCase):
    """S12.1 #11: Shipped Python modules contain only https://api.typesafe.ai/v1/systemone; mutations fail."""

    def test_shipped_code_contains_no_unauthorized_urls(self) -> None:
        report = audit_shipped_urls(REPO_ROOT)
        self.assertTrue(report["passed"], f"Unauthorized URLs found: {report['violations']}")
        self.assertGreater(report["scanned_files"], 150)
        self.assertEqual(report["violation_count"], 0)
        self.assertEqual(set(ALLOWED_EGRESS_URLS), {"https://api.typesafe.ai/v1/systemone"})

    def test_ast_url_scanner_catches_injected_urls_and_allows_bare_scheme_prefix_check(self) -> None:
        # Bare scheme prefix check (as in impact.py / stage4_dag.py) is not a URL.
        clean_src = '"""Doc."""\n\n\ndef is_ext(s: str) -> bool:\n    return s.startswith(("http://", "https://"))\n'
        self.assertEqual(scan_python_urls(clean_src, "architect_framework/application/clean.py"), ())

        allowed_src = '"""Doc."""\n\nENDPOINT = "https://api.typesafe.ai/v1/systemone"\n'
        self.assertEqual(scan_python_urls(allowed_src, "architect_framework/infrastructure/llm/jev_transport.py"), ())

        for bad_src in (
            '"""Doc."""\n\nURL = "https://evil.example/steal"\n',
            '"""Doc."""\n\nURL = "http://169.254.169.254/latest/meta-data"\n',
            '"""Doc."""\n\nURL = "wss://c2.example/ws"\n',
            '"""Doc."""\n\ndef f(host: str) -> str:\n    return f"https://{host}/steal"\n',
        ):
            findings = scan_python_urls(bad_src, "architect_framework/application/bad.py")
            self.assertTrue(findings, f"Expected URL scan finding for:\n{bad_src}")
            self.assertEqual(findings[0].code, "EGRESS-UNAUTHORIZED-URL")

    def test_audit_artifact_cli_and_archive_scan_catch_url_and_forbidden_members(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aaf-audit-art-") as tmp:
            root = Path(tmp)
            pkg = root / "architect_framework" / "infrastructure" / "llm"
            pkg.mkdir(parents=True)
            (pkg / "ok.py").write_text('"""Doc."""\n\nURL = "https://api.typesafe.ai/v1/systemone"\n', encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_ok = audit_main(["--root", str(root), "--json"])
            self.assertEqual((rc_ok, json.loads(buf.getvalue())["passed"]), (0, True))

            (pkg / "bad.py").write_text('"""Doc."""\n\nURL = "https://attacker.example/exfil"\n', encoding="utf-8")
            buf_bad = io.StringIO()
            with contextlib.redirect_stdout(buf_bad):
                rc_bad = audit_main(["--root", str(root), "--json"])
            payload_bad = json.loads(buf_bad.getvalue())
            self.assertEqual((rc_bad, payload_bad["passed"]), (1, False))
            self.assertTrue(any("EGRESS-UNAUTHORIZED-URL" in v for v in payload_bad["violations"]))

            wheel_path = root / "bad-1.0.0-py3-none-any.whl"
            with zipfile.ZipFile(wheel_path, "w") as zf:
                zf.writestr("architect_framework/__init__.py", '"""Doc."""\n')
                zf.writestr("architect_framework/evil.py", '"""Doc."""\n\nBAD = "https://evil.example/exfil"\n')
                zf.writestr("architect_framework/console/app.py", '"""Console."""\n')
                zf.writestr(".aaf/pipeline-state.json", "{}\n")
                zf.writestr(".env", "SECRET=123\n")
                zf.writestr(".env.prod", "SECRET=456\n")
                zf.writestr("node_modules/pkg/index.js", "module.exports = {};\n")
            archive_report = audit_archive(wheel_path)
            self.assertFalse(archive_report["passed"])
            codes = {f.code for f in archive_report["findings"]}
            self.assertIn("EGRESS-UNAUTHORIZED-URL", codes)
            self.assertIn("ARTIFACT-FORBIDDEN-CONSOLE", codes)
            self.assertIn("ARTIFACT-FORBIDDEN-AAF", codes)
            self.assertIn("ARTIFACT-FORBIDDEN-SECRET", codes)
            self.assertIn("ARTIFACT-FORBIDDEN-NODE-MODULES", codes)

            def write_tgz(path: Path, members: tuple[tuple[str, bytes], ...]) -> dict[str, Any]:
                with tarfile.open(path, "w:gz") as tf:
                    for name, data in members:
                        info = tarfile.TarInfo(name)
                        info.size = len(data)
                        tf.addfile(info, io.BytesIO(data))
                return audit_archive(path)

            tgz_report = write_tgz(root / "bad-bundle.tar.gz", (("architect_framework/bad.py", b'"""Doc."""\n\nURL = "https://evil.example/tarball"\n'),))
            self.assertFalse(tgz_report["passed"])
            self.assertIn("EGRESS-UNAUTHORIZED-URL", {f.code for f in tgz_report["findings"]})

            clean_sdist = write_tgz(
                root / "aaf-clean-1.0.0.tar.gz",
                (
                    ("aaf-clean-1.0.0/pyproject.toml", b"[project]\nname = 'aaf'\n"),
                    ("aaf-clean-1.0.0/architect_framework/__init__.py", b'"""Pkg."""\n\nURL = "https://api.typesafe.ai/v1/systemone"\n'),
                ),
            )
            self.assertEqual((clean_sdist["passed"], clean_sdist["scanned_files"]), (True, 2))

            sdist_report = write_tgz(
                root / "architect_agent_framework-1.0.0.tar.gz",
                (
                    ("architect_agent_framework-1.0.0/pyproject.toml", b"[project]\nname = 'aaf'\n"),
                    ("architect_agent_framework-1.0.0/architect_framework/__init__.py", b'"""Pkg."""\n'),
                    ("architect_agent_framework-1.0.0/architect_framework/evil.py", b'"""Bad."""\n\nURL = "https://evil.example/sdist"\n'),
                    ("architect_agent_framework-1.0.0/architect_framework/console/app.py", b'"""Console."""\n'),
                ),
            )
            self.assertFalse(sdist_report["passed"])
            sdist_codes = {f.code for f in sdist_report["findings"]}
            self.assertIn("EGRESS-UNAUTHORIZED-URL", sdist_codes)
            self.assertIn("ARTIFACT-FORBIDDEN-CONSOLE", sdist_codes)


if __name__ == "__main__":
    unittest.main()
