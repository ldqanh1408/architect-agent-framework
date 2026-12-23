"""SPEC_12 S12.1 #3 (P09-08): Secret and token redaction across logs, transcripts, snapshots, and error echoes.

All test credentials are constructed dynamically at runtime per SPEC_12 S12.2 so no literal key ships in tests.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import logging
import os
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import architect_framework
from architect_framework.domain.errors import AafError, SchemaError, SecurityError
from architect_framework.infrastructure.security.secret_scanner import SecretScanError, SecretScanner

NOW = datetime(2026, 11, 22, 12, 0, 0, tzinfo=timezone.utc)
REPO_ROOT = Path(__file__).resolve().parent.parent


def _synth_tokens() -> dict[str, str]:
    """Build obviously synthetic tokens at runtime so static scanners never flag the test file."""
    return {
        "aws": "AKIA" + "X" * 16,
        "github": "ghp_" + "A1b2C3d4" * 5,
        "github_pat": "github_pat_" + "Z9y8X7w6" * 3,
        "anthropic": "sk-ant-" + "api03-" + "a" * 22,
        "openai_proj": "sk-proj-" + "b" * 24,
        "openai_legacy": "sk-" + "c" * 24,
        "slack": "xoxb-" + "1234567890-" + "d" * 12,
        "stripe": "sk_live_" + "e" * 26,
        "google": "AIza" + "SyDaGmWKa4JsXZ-HjGw7ISLn_3namBGewQe",
        "jwt": "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
        "bearer": "Bearer " + "tok_synth_" + "f" * 20,
        "header": "X-Api-Key: " + "hdr_synth_" + "g" * 20,
        "jev_env": "JEV_" + "API_KEY=" + "j" * 28,
        "decision_env": "AAF_DECISION_" + "API_KEY=" + "m" * 28,
        "generic_eq": "api_key = '" + "k" * 40 + "'",
        "json_field_val": "json_tok_" + "n" * 20,
        "userinfo_pw": "pass_" + "p" * 12,
        "private_key": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIBOgIBAAJBAK\n-----END RSA " + "PRIVATE KEY-----",
        "runtime_extra": "CUSTOM-RUNTIME-" + "KEY-" + "Q" * 16,
    }


def _recompute_snapshot_hashes(snap_dir: Path) -> None:
    manifest_path = snap_dir / "snapshot.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files_map: dict[str, str] = {}
    for p in sorted(snap_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(snap_dir).as_posix()
        if rel not in ("snapshot.json", "header.html"):
            files_map[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    listing = "\n".join(f"{files_map[path]}  {path}" for path in sorted(files_map))
    content_sha = hashlib.sha256(listing.encode("utf-8")).hexdigest()
    manifest["files"] = files_map
    manifest["content_sha256"] = content_sha
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    header_body = (
        "<h1>Snapshot header</h1>\n<ul>\n"
        f"<li>Marker: <code>{manifest['marker']}</code> (a snapshot, not a receipt, not a gate)</li>\n"
        f"<li>Generated (UTC): <code>{manifest['generated_at_utc']}</code>, excluded from the hash</li>\n"
        f"<li>Content SHA-256: <code>{manifest['content_sha256']}</code></li>\n"
        f"<li>Files: {len(manifest['files'])}</li>\n</ul>\n"
    )
    header = (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
        '<meta name="aaf-snapshot" content="NOT_LIVE">\n<title>Snapshot header</title>\n'
        '<style>body{font:15px/1.5 system-ui,sans-serif;margin:1rem auto;max-width:60rem;padding:0 1rem}'
        "pre{white-space:pre-wrap}.not-live{border:2px solid;padding:.5rem}</style></head>\n"
        '<body><p class="not-live" data-aaf-marker="NOT_LIVE"><strong>NOT_LIVE</strong>: an offline snapshot to read. '
        "It is not a receipt and not a gate.</p>\n"
        '<p><a href="index.html">Index</a> | <a href="header.html">Snapshot header</a></p>\n'
        f"{header_body}</body></html>\n"
    )
    (snap_dir / "header.html").write_text(header, encoding="utf-8")


class TestSecretAndTokenRedaction(unittest.TestCase):
    def test_redacts_all_secret_and_token_shapes_and_extra_secrets(self) -> None:
        from architect_framework.infrastructure.security.redaction import (
            DEFAULT_REDACTION_MARKER,
            redact_text,
            redact_value,
            scan_tokens,
        )

        tok = _synth_tokens()
        scanner = SecretScanner()
        raw_blob = "\n".join(
            [
                f"aws={tok['aws']}",
                f"gh={tok['github']}",
                f"pat={tok['github_pat']}",
                f"ant={tok['anthropic']}",
                f"oai={tok['openai_proj']}",
                f"old={tok['openai_legacy']}",
                f"slk={tok['slack']}",
                f"str={tok['stripe']}",
                f"ggl={tok['google']}",
                f"jwt={tok['jwt']}",
                f"auth: {tok['bearer']}",
                tok["header"],
                tok["jev_env"],
                tok["decision_env"],
                tok["generic_eq"],
                f"url=https://svc:{tok['userinfo_pw']}@api.example.invalid/v1/call",
                tok["private_key"],
                f"extra={tok['runtime_extra']}",
            ]
        )
        redacted = scanner.redact_text(
            raw_blob,
            DEFAULT_REDACTION_MARKER,
            extra_secrets=(tok["runtime_extra"],),
        )
        self.assertIn(DEFAULT_REDACTION_MARKER, redacted)
        for key_name, secret_fragment in (
            ("aws", tok["aws"]),
            ("github", tok["github"]),
            ("github_pat", tok["github_pat"]),
            ("anthropic", tok["anthropic"]),
            ("openai_proj", tok["openai_proj"]),
            ("openai_legacy", tok["openai_legacy"]),
            ("slack", tok["slack"]),
            ("stripe", tok["stripe"]),
            ("google", tok["google"]),
            ("jwt", tok["jwt"]),
            ("bearer", tok["bearer"].split()[-1]),
            ("header", tok["header"].split()[-1]),
            ("jev_env", "j" * 28),
            ("decision_env", "m" * 28),
            ("generic_eq", "k" * 40),
            ("userinfo_pw", tok["userinfo_pw"]),
            ("private_key", "PRIVATE KEY"),
            ("runtime_extra", tok["runtime_extra"]),
        ):
            with self.subTest(kind=key_name):
                self.assertNotIn(secret_fragment, redacted)
                self.assertEqual(scanner.scan_text(redacted, "redacted-blob"), [])

        # JSON secret fields keep valid JSON structure after redaction (text + structured redact_value, F1)
        json_payload = {"access_token": tok["json_field_val"], "nested": [{"decision_api_key": "d" * 26}]}
        parsed = json.loads(redact_text(json.dumps(json_payload), "[REDACTED]"))
        self.assertEqual((parsed["access_token"], parsed["nested"][0]["decision_api_key"]), ("[REDACTED]", "[REDACTED]"))
        rv = redact_value({"access_token": tok["json_field_val"], "api_key": "k" * 24, "note": "ok", "short": "none"}, "[REDACTED]")
        self.assertEqual((rv["access_token"], rv["api_key"], rv["note"], rv["short"]), ("[REDACTED]", "[REDACTED]", "ok", "none"))
        self.assertEqual(scan_tokens(json.dumps(rv), "rv"), [])

        # Env secrets redacted when include_env=True, benign text stays untouched, and prefix secrets never split Bearer tokens (F3)
        pref_key = "prefix_secret_" + "1234"
        with mock.patch.dict(os.environ, {"AAF_DECISION_API_KEY": tok["runtime_extra"], "JEV_API_KEY": pref_key}):
            env_redacted = redact_value(
                {"msg": f"used {tok['runtime_extra']}", "sha": "a" * 64, "url": "https://api.typesafe.ai/v1/systemone"},
                "[REDACTED]",
                include_env=True,
            )
            pref = redact_text("Bearer " + pref_key + "_extra_tail", "[REDACTED]", include_env=True)
        self.assertNotIn(tok["runtime_extra"], env_redacted["msg"])
        self.assertEqual((env_redacted["sha"], env_redacted["url"], pref), ("a" * 64, "https://api.typesafe.ai/v1/systemone", "[REDACTED]"))
        self.assertNotIn("_extra_tail", pref)


class TestLogAndTranscriptRedaction(unittest.TestCase):
    def test_python_logs_and_aaf_jsonl_logs_redact_secrets_and_tokens(self) -> None:
        from architect_framework.application.run_identity import RunJournal
        from architect_framework.application.stages.stage_runner import StageExecutionService
        from architect_framework.infrastructure.security.redaction import (
            RedactingLogFilter,
            install_log_redaction,
            redact_jsonl_line,
            redact_log_text,
            scan_tokens,
        )
        from architect_framework.interfaces.hook_protocol import append_line, run_hook

        tok = _synth_tokens()
        self.assertIsNone(architect_framework.BOOTSTRAP_ERROR)
        install_log_redaction()
        buf = io.StringIO()
        handler = logging.StreamHandler(buf)
        logger = logging.getLogger("architect_framework.infrastructure.llm.unified_jev_gateway")
        logger.addHandler(handler)
        prev_level = logger.level
        logger.setLevel(logging.WARNING)
        try:
            logger.warning("Transport failed (%s) token=%s", tok["bearer"], tok["aws"])
            try:
                raise RuntimeError(f"upstream failed with {tok['anthropic']} and {tok['decision_env']}")
            except RuntimeError:
                logger.exception("Unhandled error for %s", tok["github"])
        finally:
            logger.removeHandler(handler)
            logger.setLevel(prev_level)

        log_out = buf.getvalue()
        self.assertIn("[credential removed by the secret scanner]", log_out)
        for leak in (tok["bearer"].split()[-1], tok["aws"], tok["anthropic"], "m" * 28, tok["github"]):
            self.assertNotIn(leak, log_out)

        # Standalone RedactingLogFilter + line/JSONL redaction
        custom_buf = io.StringIO()
        custom_handler = logging.StreamHandler(custom_buf)
        custom_handler.addFilter(RedactingLogFilter("[MASKED]"))
        custom_log = logging.getLogger("custom.redaction.test")
        custom_log.propagate = False
        custom_log.addHandler(custom_handler)
        try:
            custom_log.warning("auth %s", tok["bearer"])
        finally:
            custom_log.removeHandler(custom_handler)
        self.assertIn("[MASKED]", custom_buf.getvalue())
        self.assertNotIn(tok["bearer"].split()[-1], custom_buf.getvalue())
        self.assertNotIn(tok["slack"], redact_log_text(f"line {tok['slack']}", "[MASKED]"))
        jl = redact_jsonl_line(json.dumps({"event": "auth", "msg": tok["aws"], "access_token": tok["json_field_val"], "api_key": "z" * 24, "ok": "yes"}), "[MASKED]")
        self.assertNotIn(tok["aws"], jl)
        self.assertNotIn(tok["json_field_val"], jl)
        self.assertEqual((scan_tokens(jl, "jsonl"), json.loads(jl)["ok"]), ([], "yes"))

        # Real .aaf JSONL logs: events.jsonl, decision-traces.jsonl, jev-telemetry.jsonl, harness-events.jsonl
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            ws.mkdir()
            journal = RunJournal.for_workspace(ws)
            journal.append("blocked", run_id="run-1", reason=f"bad key {tok['aws']} and {tok['bearer']}", details={"hdr": tok["header"], "access_token": tok["json_field_val"], "ok": "kept"})
            events_raw = journal.path.read_text(encoding="utf-8")
            for leak in (tok["aws"], tok["bearer"].split()[-1], tok["header"].split()[-1], tok["json_field_val"]):
                self.assertNotIn(leak, events_raw)
            self.assertEqual(scan_tokens(events_raw, "events"), [])
            self.assertIn('"ok": "kept"', events_raw)

            svc = StageExecutionService(ws)
            svc._record_decision(
                {
                    "decision_point": "DP-01",
                    "subject": {"evidence": f"{tok['anthropic']} {tok['decision_env']}", "api_key": "z" * 24},
                    "rail": "human_gate",
                    "choice": "abstain",
                    "verified": False,
                    "confidence": 0.0,
                }
            )
            traces_raw = svc.layout.path("decision_traces").read_text(encoding="utf-8")
            for leak in (tok["anthropic"], "m" * 28, "z" * 24):
                self.assertNotIn(leak, traces_raw)
            self.assertEqual(scan_tokens(traces_raw, "traces"), [])

            hook_payload = json.dumps({"session_id": "s1", "reason": f"curl -H '{tok['bearer']}' https://example.invalid"})
            run_hook("observe", "claude", hook_payload, workspace=ws, root=REPO_ROOT)
            append_line(ws, REPO_ROOT, {"event": "observe", "access_token": tok["json_field_val"], "ok": "kept"})
            harness_events = svc.layout.path("harness_events").read_text(encoding="utf-8")
            self.assertIn("[credential removed by the secret scanner]", harness_events)
            self.assertNotIn(tok["bearer"].split()[-1], harness_events)
            self.assertNotIn(tok["json_field_val"], harness_events)
            self.assertEqual(scan_tokens(harness_events, "harness"), [])
            self.assertIn('"ok":"kept"', harness_events)

    def test_transcripts_gateway_and_mcp_cli_errors_never_echo_secrets(self) -> None:
        from architect_framework.infrastructure.llm.jev_transport import JevEgressError, JevTransportError, TypesafeTransport, parse_egress_url
        from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
        from architect_framework.infrastructure.security.redaction import redact_transcript, redact_transcript_file, scan_tokens
        from architect_framework.interfaces.cli.main import main as cli_main
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        tok = _synth_tokens()
        transcript = [
            {
                "tool": "architect_job_complete",
                "arguments": {"pages": {"architecture/a.md": f"secret {tok['aws']}"}},
                "response": {"status": "ERROR", "message": f"failed {tok['bearer']}", "access_token": tok["json_field_val"], "api_key": "z" * 24},
                "is_error": True,
            }
        ]
        dumped_tr = json.dumps(redact_transcript(transcript, "[REDACTED]"))
        for leak in (tok["aws"], tok["bearer"].split()[-1], tok["json_field_val"], "z" * 24):
            self.assertNotIn(leak, dumped_tr)
        self.assertEqual(scan_tokens(dumped_tr, "transcript"), [])
        with self.assertRaises(JevEgressError) as ee:
            parse_egress_url("https://user:pass@example.com/v1")
        self.assertNotIn("user:pass", str(ee.exception))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tr_in = root / "transcript.json"
            tr_out = root / "transcript.redacted.json"
            tr_in.write_text(json.dumps(transcript), encoding="utf-8")
            written = redact_transcript_file(tr_in, out_path=tr_out, marker="[REDACTED]")
            self.assertNotIn(tok["aws"], written)
            self.assertNotIn(tok["json_field_val"], written)
            self.assertEqual(scan_tokens(written, "tr_file"), [])
            self.assertNotIn(tok["aws"], tr_out.read_text(encoding="utf-8"))

            # TypesafeTransport + UnifiedJevGateway: leaked HTTP response body containing key/token is redacted
            api_secret = tok["runtime_extra"]
            err_body = f"Unauthorized: {tok['bearer']} key={api_secret}".encode("utf-8")

            def fake_urlopen(_req: object, timeout: float = 60.0) -> object:
                del _req, timeout
                raise urllib.error.HTTPError("https://api.typesafe.ai/v1/systemone", 401, "Unauthorized", {}, io.BytesIO(err_body))

            transport = TypesafeTransport(api_secret)
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                with self.assertRaises(JevTransportError) as te:
                    transport({"dp_id": "DP-01", "subject": "check"})
            self.assertNotIn(api_secret, str(te.exception))
            self.assertNotIn(tok["bearer"].split()[-1], str(te.exception))

            gw = UnifiedJevGateway(
                transport_call=lambda _p: (_ for _ in ()).throw(
                    JevTransportError("http_4xx", f"ERR-JEV-HTTP-401: {tok['bearer']} {api_secret}")
                ),
                api_key=api_secret,
            )
            with self.assertLogs("architect_framework.infrastructure.llm.unified_jev_gateway", level="WARNING") as gw_logs:
                verdict = gw.evaluate_decision("DP-01", "doc")
            self.assertNotIn(api_secret, verdict.rationale)
            self.assertNotIn(tok["bearer"].split()[-1], verdict.rationale)
            self.assertNotIn(api_secret, "\n".join(gw_logs.output))
            self.assertNotIn(tok["bearer"].split()[-1], "\n".join(gw_logs.output))

            # MCP server error echo + CLI error echo never leak secrets
            ws = root / "ws"
            ws.mkdir()
            srv = ArchitectMcpServer(ws)
            with mock.patch.object(
                srv,
                "architect_runs_observe",
                side_effect=SecurityError("ERR-SECRET-IN-ARTIFACT", f"echoed {tok['aws']} and {tok['bearer']}"),
            ):
                rpc = srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "architect_runs_observe", "arguments": {}}})
            rpc_blob = json.dumps(rpc)
            self.assertTrue(rpc["result"]["isError"])
            self.assertEqual(rpc["result"]["structuredContent"]["code"], "ERR-SECRET-IN-ARTIFACT")
            self.assertNotIn(tok["aws"], rpc_blob)
            self.assertNotIn(tok["bearer"].split()[-1], rpc_blob)

            with mock.patch.object(srv, "architect_runs_observe", return_value={"status": "OK", "access_token": tok["json_field_val"], "api_key": "z" * 24, "ok": "kept"}):
                ok_rpc = srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "architect_runs_observe", "arguments": {}}})
            ok_blob = json.dumps(ok_rpc)
            self.assertNotIn(tok["json_field_val"], ok_blob)
            self.assertEqual((scan_tokens(ok_blob, "mcp"), ok_rpc["result"]["structuredContent"]["ok"]), ([], "kept"))

            stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
            with (
                mock.patch("architect_framework.interfaces.cli.main._main", side_effect=SecurityError("ERR-SECRET-IN-ARTIFACT", f"cli leak {tok['anthropic']} {tok['decision_env']}")),
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
            ):
                rc = cli_main(["--workspace", str(ws), "observe"])
            self.assertEqual(rc, 1)
            cli_out = stdout_buf.getvalue() + stderr_buf.getvalue()
            self.assertIn("ERR-SECRET-IN-ARTIFACT", cli_out)
            self.assertNotIn(tok["anthropic"], cli_out)
            self.assertNotIn("m" * 28, cli_out)

            # Non-exception BLOCKED/ERROR CLI dict responses redact stdout + stderr (F2)
            cli_o2, cli_e2 = io.StringIO(), io.StringIO()
            fake_srv = mock.Mock()
            fake_srv.architect_run_step.return_value = {"status": "BLOCKED", "code": "ERR-BLOCK", "reason": f"{tok['aws']} {tok['bearer']} {tok['runtime_extra']}", "access_token": tok["json_field_val"], "ok": "kept"}
            fake_srv.with_user_view.side_effect = lambda d: d
            with mock.patch.dict(os.environ, {"AAF_DECISION_API_KEY": tok["runtime_extra"]}), mock.patch("architect_framework.interfaces.cli.main.build_server", return_value=fake_srv), contextlib.redirect_stdout(cli_o2), contextlib.redirect_stderr(cli_e2):
                self.assertEqual(cli_main(["--workspace", str(ws), "step"]), 1)
            for stream_text in (cli_o2.getvalue(), cli_e2.getvalue()):
                for leak in (tok["aws"], tok["bearer"].split()[-1], tok["runtime_extra"]):
                    self.assertNotIn(leak, stream_text)
                self.assertEqual(scan_tokens(stream_text, "cli"), [])
            self.assertEqual(json.loads(cli_o2.getvalue())["ok"], "kept")


class TestSnapshotRedaction(unittest.TestCase):
    def test_snapshots_redact_and_verify_tokens_and_credentials(self) -> None:
        from architect_framework.application.export_snapshot import export_snapshot, verify_snapshot

        tok = _synth_tokens()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "ws"
            (ws / ".aaf").mkdir(parents=True)
            (ws / "architecture").mkdir(parents=True)
            (ws / ".aaf" / "pipeline-state.json").write_text(
                json.dumps({"state": f"blocked on {tok['bearer']}"}), encoding="utf-8"
            )
            (ws / ".aaf" / "tree-preview.json").write_text(
                json.dumps({"approved": True, "node_count": 1, "digest": "d1", "nodes": [tok["decision_env"]]}),
                encoding="utf-8",
            )
            (ws / ".aaf" / "completion-receipt.json").write_text(
                json.dumps({"status": f"ok {tok['anthropic']}", "receipt_id": "rcpt-1"}), encoding="utf-8"
            )
            (ws / "architecture" / "overview.md").write_text(
                "\n".join(
                    [
                        "# Overview",
                        tok["aws"],
                        tok["bearer"],
                        tok["decision_env"],
                        tok["header"],
                        json.dumps({"access_token": tok["json_field_val"]}),
                        f"https://svc:{tok['userinfo_pw']}@internal.example/api",
                        tok["private_key"],
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            out = root / "snap"
            export_snapshot(ws, out, NOW)
            verdict = verify_snapshot(out)
            self.assertTrue(verdict["valid"], verdict["problems"])

            blob = "".join(p.read_text(encoding="utf-8") for p in out.rglob("*") if p.is_file())
            for leaked in (
                tok["aws"],
                tok["bearer"].split()[-1],
                "m" * 28,
                tok["anthropic"],
                tok["header"].split()[-1],
                tok["json_field_val"],
                tok["userinfo_pw"],
                "PRIVATE KEY",
            ):
                self.assertNotIn(leaked, blob)

            # Injecting an unredacted Bearer token into a snapshot page fails verify_snapshot
            page = out / "pages" / "overview.md.html"
            page.write_text(page.read_text(encoding="utf-8").replace("</body>", f"<p>{tok['bearer']}</p></body>"), encoding="utf-8")
            _recompute_snapshot_hashes(out)
            bad = verify_snapshot(out)
            self.assertFalse(bad["valid"])
            self.assertTrue(any("credential" in p.lower() for p in bad["problems"]), bad["problems"])


class TestTypedRedactionFailures(unittest.TestCase):
    def test_invalid_inputs_corrupt_transcript_and_unreadable_file_raise_typed_errors(self) -> None:
        from architect_framework.infrastructure.security.redaction import (
            RedactingLogFilter,
            SecretRedactionError,
            redact_jsonl_line,
            redact_text,
            redact_transcript,
            redact_transcript_file,
            redact_value,
        )

        for bad_text in (None, b"bytes", 42):
            with self.subTest(bad_text=type(bad_text).__name__):
                with self.assertRaises(SecretRedactionError) as ctx:
                    redact_text(bad_text, "[REDACTED]")  # type: ignore[arg-type]
                self.assertEqual(ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")

        for bad_marker in ("", "   ", None, 123):
            with self.subTest(bad_marker=bad_marker):
                with self.assertRaises(SecretRedactionError) as ctx:
                    redact_text("clean", bad_marker)  # type: ignore[arg-type]
                self.assertEqual(ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")

        with self.assertRaises(SecretRedactionError):
            SecretScanner().scan_text(123, "lbl")  # type: ignore[arg-type]
        with self.assertRaises(SecretRedactionError):
            RedactingLogFilter("")
        with self.assertRaises(SecretRedactionError):
            redact_value(object())
        with self.assertRaises(SecretRedactionError):
            redact_transcript(None)
        with self.assertRaises(SchemaError) as sch_tr:
            redact_transcript("{not-valid-json")
        self.assertEqual(sch_tr.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
        with self.assertRaises(SchemaError) as sch_jl:
            redact_jsonl_line("{broken")
        self.assertEqual(sch_jl.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            with self.assertRaises(SecretRedactionError) as mf:
                redact_transcript_file(missing)
            self.assertEqual(mf.exception.code, "ERR-SECRET-IN-ARTIFACT")

    def test_secret_scan_error_is_security_error_with_catalog_code(self) -> None:
        scanner = SecretScanner()
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "leak.txt").write_text(f"{_synth_tokens()['aws']}\n", encoding="utf-8")
            with self.assertRaises(SecretScanError) as ctx:
                scanner.enforce_clean(ws)
            self.assertIsInstance(ctx.exception, SecurityError)
            self.assertIsInstance(ctx.exception, AafError)
            self.assertEqual(ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")
            self.assertEqual(ctx.exception.error_code, "ERR-SECRET-IN-ARTIFACT")
            self.assertTrue(ctx.exception.findings)
