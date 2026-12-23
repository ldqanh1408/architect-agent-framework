"""GJ-PRIVACY-01: What leaves the machine across all GJ-RAIL-01 legs (SPEC_12 S12.1 #20, SPEC_04 S04.3, P09-13).

Records every outgoing HTTP payload across all five GJ-RAIL-01 legs in fresh subprocesses and verifies:
- Rail `b` and unkeyed `auto` make zero network connections and send zero payloads.
- Rail `a` (`jev` via env key, `jev` via user `~/.aaf/secrets.json`, and `openai-compatible`) sends ONLY
  decision requests through `decision_transport` to the configured host, strictly `<= max_decision_payload_chars`,
  containing only question, option ids/labels, and quoted evidence, with no external paths, no raw unquoted
  file content, and no keys or secrets.
- Failures (bad host, raw file content smuggling, oversized metadata, invalid payload, unknown kind) raise
  typed errors and fail closed, never silent success.
- `doctor`, `/architect-onboard` (and synced `.dsh/commands/architect-onboard.md`), and `README.md` state
  what leaves the machine in two plain sentences (including Rail B = nothing and harness routing for
  worker/reviewer text).
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.decision_rail import write_decision_model, write_rail_setting
from architect_framework.application.dp_registry import V1_DECISION_POINTS
from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.application.read_models.user_view import WHAT_LEAVES_SENTENCES, build_user_view, doctor_lines, doctor_view
from architect_framework.domain.jev_cassette import cassette_question_key
from architect_framework.infrastructure.llm import jev_transport
from architect_framework.infrastructure.llm.decision_transport import (
    MAX_DECISION_PAYLOAD_CHARS,
    JevDecisionTransport,
    OpenAICompatibleTransport,
    build_decision_payload,
    build_decision_transport,
    max_decision_payload_chars,
)
from architect_framework.infrastructure.llm.jev_transport import JevEgressError, JevTransportError
from architect_framework.infrastructure.llm.key_store import KeyStore
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.security.redaction import scan_tokens
from tests.e2e.test_gj_rail_modes import (
    BLANK_RAIL_ENV,
    CONTEXTS,
    _SUBPROCESS_RUNNER,
    _materialize_tied_rest_backend,
    _start_stub_server,
)

ROOT = Path(__file__).resolve().parents[2]
_ALLOWED_PAYLOAD_KEYS = {"question", "decision_point", "options", "evidence"}
_DRIVE_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]")
_UNC_PATH_RE = re.compile(r"\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_$.-]+")
_HOME_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])~[\\/]")
_PARENT_TRAVERSAL_RE = re.compile(r"(?<![A-Za-z0-9_])\.\.[\\/]")


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def _build_eval_dir(base: Path, name: str) -> Path:
    eval_dir = base / name
    for dp_id in V1_DECISION_POINTS:
        dst = eval_dir / dp_id
        dst.mkdir(parents=True, exist_ok=True)
        src = ROOT / "tests" / "eval" / "dp" / dp_id / "cases.jsonl"
        dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        rows = [
            json.dumps({"key": cassette_question_key(dp_id, c["subject"], c["options"], seed=s), "choice": c["expected"], "confidence": 0.95})
            for c in load_eval_cases(src, expected_dp_id=dp_id)
            for s in (0, 1)
        ]
        dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return eval_dir


class GjPrivacyPayloadsE2ETests(unittest.TestCase):
    """GJ-PRIVACY-01: record and audit every outgoing payload across all 5 GJ-RAIL-01 legs."""

    def _new_leg_dirs(self, name: str) -> tuple[Path, Path, Path, str]:
        tmp = tempfile.TemporaryDirectory(prefix=f"aaf-gj-priv-{name}-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        project = _materialize_tied_rest_backend(base)
        sentinel = f"UNQUOTED_RAW_FILE_SENTINEL_{name}_987654"
        (project / "notes_private.txt").write_text(f"Full file body: {sentinel}\n", encoding="utf-8")
        home = base / "home"
        key_store = base / "key-store"
        home.mkdir()
        key_store.mkdir()
        return project, home, key_store, sentinel

    def _run_fresh_leg(
        self,
        project: Path,
        home: Path,
        key_store: Path,
        *,
        env_overrides: dict[str, str] | None = None,
        eval_dir: Path | None = None,
    ) -> dict[str, Any]:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("CLAUDE", "CODEX", "DSH")) and k != "AAF_WORKSPACE"
        }
        env.update(BLANK_RAIL_ENV)
        env.update(
            {
                "HOME": str(home),
                "USERPROFILE": str(home),
                "AAF_KEY_STORE": str(key_store),
                "PYTHONPATH": str(ROOT),
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
            }
        )
        if env_overrides:
            env.update(env_overrides)
        cmd = [sys.executable, "-c", _SUBPROCESS_RUNNER, str(project), CONTEXTS]
        if eval_dir is not None:
            cmd.append(str(eval_dir))
        proc = subprocess.run(  # noqa: S603 - fixed test invocation
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=env,
            timeout=max(180, int(os.environ.get("AAF_SUBPROCESS_TEST_TIMEOUT", "360"))),
        )
        self.assertEqual(proc.returncode, 0, f"subprocess failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertTrue(lines, f"empty subprocess output; stderr={proc.stderr}")
        return json.loads(lines[-1])

    def _assert_payload_clean(
        self,
        raw_payload_text: str,
        *,
        secret_key: str,
        sentinel: str,
        home: Path,
        project: Path,
    ) -> None:
        self.assertLessEqual(len(raw_payload_text), max_decision_payload_chars)
        parsed = json.loads(raw_payload_text)
        self.assertEqual(set(parsed.keys()), _ALLOWED_PAYLOAD_KEYS)
        self.assertTrue(str(parsed["question"]).strip())
        self.assertIsInstance(parsed["options"], list)
        self.assertTrue(parsed["options"])
        for opt in parsed["options"]:
            self.assertEqual(set(opt.keys()), {"id", "label"})
        self.assertNotIn(secret_key, raw_payload_text)
        self.assertNotIn(sentinel, raw_payload_text)
        self.assertEqual(scan_tokens(raw_payload_text, "recorded_payload"), [])
        self.assertNotIn(str(home), raw_payload_text)
        self.assertNotIn(str(project.parent), raw_payload_text)
        self.assertIsNone(_DRIVE_PATH_RE.search(raw_payload_text))
        self.assertIsNone(_UNC_PATH_RE.search(raw_payload_text))
        self.assertIsNone(_HOME_PATH_RE.search(raw_payload_text))
        self.assertIsNone(_PARENT_TRAVERSAL_RE.search(raw_payload_text))

    def test_leg1_and_leg2_rail_b_and_unkeyed_auto_send_zero_payloads(self) -> None:
        # Leg 1: explicit rail b
        project1, home1, ks1, _ = self._new_leg_dirs("leg1-b")
        write_rail_setting("b", project1, here=True, home=home1)
        out1 = self._run_fresh_leg(project1, home1, ks1, env_overrides={"AAF_TEST_BLOCK_SOCKETS": "1"})
        self.assertEqual((out1["finalized"]["state"], out1["verify"]["status"], out1["socket_attempts"]), ("FINALIZED_DONE", "VERIFIED", 0))

        # Leg 2: default auto without key
        project2, home2, ks2, _ = self._new_leg_dirs("leg2-auto")
        out2 = self._run_fresh_leg(project2, home2, ks2, env_overrides={"AAF_TEST_BLOCK_SOCKETS": "1"})
        self.assertEqual((out2["finalized"]["state"], out2["verify"]["status"], out2["socket_attempts"]), ("FINALIZED_DONE", "VERIFIED", 0))

    def test_leg3_and_leg4_jev_payloads_recorded_and_audited(self) -> None:
        # Leg 3: env key + rail a
        project3, home3, ks3, sentinel3 = self._new_leg_dirs("leg3-env")
        stub3, calls3 = _start_stub_server({"model": "jev-stub-1.0", "answers": {"verdict": {"type": "noul", "noul": 0.91}}})
        self.addCleanup(stub3.server_close)
        self.addCleanup(stub3.shutdown)
        key3 = "priv-leg3-" + "K" * 24
        out3 = self._run_fresh_leg(
            project3,
            home3,
            ks3,
            env_overrides={
                "AAF_DECISION_RAIL": "a",
                "AAF_DECISION_API_KEY": key3,
                "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{stub3.server_address[1]}/v1",
            },
            eval_dir=_build_eval_dir(project3.parent, "eval_leg3"),
        )
        self.assertEqual((out3["finalized"]["state"], out3["verify"]["status"]), ("FINALIZED_DONE", "VERIFIED"))
        self.assertGreaterEqual(len(calls3), 1)
        for call in calls3:
            self.assertEqual((call["path"], call["auth"]), ("/v1", f"Bearer {key3}"))
            self._assert_payload_clean(call["body"]["state"], secret_key=key3, sentinel=sentinel3, home=home3, project=project3)

        # Leg 4: user ~/.aaf/secrets.json key
        project4, home4, ks4, sentinel4 = self._new_leg_dirs("leg4-user")
        key4 = "priv-leg4-" + "U" * 24
        KeyStore(project4, home4).set("decision", key4, here=False)
        stub4, calls4 = _start_stub_server({"model": "jev-stub-1.0", "answers": {"verdict": {"type": "noul", "noul": 0.89}}})
        self.addCleanup(stub4.server_close)
        self.addCleanup(stub4.shutdown)
        out4 = self._run_fresh_leg(
            project4,
            home4,
            ks4,
            env_overrides={"AAF_JEV_ENDPOINT": f"http://127.0.0.1:{stub4.server_address[1]}/v1"},
            eval_dir=_build_eval_dir(project4.parent, "eval_leg4"),
        )
        self.assertEqual((out4["finalized"]["state"], out4["verify"]["status"]), ("FINALIZED_DONE", "VERIFIED"))
        self.assertGreaterEqual(len(calls4), 1)
        for call in calls4:
            self.assertEqual((call["path"], call["auth"]), ("/v1", f"Bearer {key4}"))
            self._assert_payload_clean(call["body"]["state"], secret_key=key4, sentinel=sentinel4, home=home4, project=project4)

    def test_leg5_openai_compatible_payloads_recorded_and_audited(self) -> None:
        project5, home5, ks5, sentinel5 = self._new_leg_dirs("leg5-oai")
        key5 = "priv-leg5-" + "D" * 24
        stub5, calls5 = _start_stub_server(
            {"choices": [{"message": {"content": json.dumps({"choice": "pass", "confidence": 0.92, "reason": "fits"})}}]}
        )
        self.addCleanup(stub5.server_close)
        self.addCleanup(stub5.shutdown)
        write_decision_model(
            "openai-compatible",
            project5,
            base_url=f"http://127.0.0.1:{stub5.server_address[1]}/v1",
            model_id="stub-llama-7b",
            here=True,
            home=home5,
        )
        out5 = self._run_fresh_leg(project5, home5, ks5, env_overrides={"AAF_DECISION_API_KEY": key5})
        self.assertEqual((out5["finalized"]["state"], out5["verify"]["status"]), ("FINALIZED_DONE", "VERIFIED"))
        self.assertGreaterEqual(len(calls5), 1)
        for call in calls5:
            self.assertEqual((call["path"], call["auth"]), ("/v1/chat/completions", f"Bearer {key5}"))
            user_msg = call["body"]["messages"][1]["content"]
            self._assert_payload_clean(user_msg, secret_key=key5, sentinel=sentinel5, home=home5, project=project5)


class DecisionTransportPrivacyUnitTests(unittest.TestCase):
    """S12.1 #20 & S04.3: both JEV and openai-compatible enforce host, cap, redaction, path scrub, and typed errors."""

    def test_both_transports_enforce_cap_redaction_and_external_path_scrub(self) -> None:
        self.assertEqual(max_decision_payload_chars, MAX_DECISION_PAYLOAD_CHARS)
        aws_tok = "AKIA" + "Z" * 16
        bearer_tok = "Bearer " + "tok_priv_" + "b" * 20
        api_key = "priv-unit-key-" + "9" * 20
        env_secret = "priv-env-secret-" + "8" * 20
        dirty_subject = (
            f"quote app/main.py:12 GET /api/v1/orders {aws_tok} {bearer_tok} {api_key} {env_secret} "
            r"C:\Users\alice\secret.txt \\fileserver\share\doc.txt /home/alice/.ssh/id_rsa ~/secrets.json ../../etc/passwd "
            + ("E" * (MAX_DECISION_PAYLOAD_CHARS + 5000))
        )

        # JEV transport via build_decision_transport
        jev_seen: list[dict[str, Any]] = []

        def fake_jev_urlopen(req: Any, timeout: float | None = None) -> _FakeResponse:
            del timeout
            jev_seen.append({"url": req.full_url, "body": json.loads(req.data.decode("utf-8"))})
            return _FakeResponse(json.dumps({"model": "jev-1", "answers": {"verdict": {"type": "noul", "noul": 0.9}}}).encode())

        # OpenAI-compatible transport via build_decision_transport
        oai_seen: list[dict[str, Any]] = []

        def fake_oai_urlopen(req: Any, timeout: float | None = None) -> _FakeResponse:
            del timeout
            oai_seen.append({"url": req.full_url, "body": json.loads(req.data.decode("utf-8"))})
            return _FakeResponse(
                json.dumps({"choices": [{"message": {"content": json.dumps({"choice": "pass", "confidence": 0.9, "reason": "ok"})}}]}).encode()
            )

        with mock.patch.dict(os.environ, {"AAF_DECISION_API_KEY": env_secret}):
            jev_tr = build_decision_transport("jev", api_key)
            self.assertIsInstance(jev_tr, JevDecisionTransport)
            with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_jev_urlopen):
                jev_tr({"dp_id": "DP-01", "subject": dirty_subject, "ignored_extra": "should_not_leave"})

            oai_tr = build_decision_transport("openai-compatible", api_key, base_url="https://models.example/v1", model_id="m1")
            self.assertIsInstance(oai_tr, OpenAICompatibleTransport)
            with mock.patch.object(jev_transport.urllib.request, "urlopen", fake_oai_urlopen):
                oai_tr({"dp_id": "DP-01", "subject": dirty_subject, "ignored_extra": "should_not_leave"})

        self.assertEqual(jev_seen[0]["url"], "https://api.typesafe.ai/v1/systemone")
        self.assertEqual(oai_seen[0]["url"], "https://models.example/v1/chat/completions")

        for label, payload_text in (("jev", jev_seen[0]["body"]["state"]), ("openai", oai_seen[0]["body"]["messages"][1]["content"])):
            with self.subTest(transport=label):
                self.assertLessEqual(len(payload_text), max_decision_payload_chars)
                parsed = json.loads(payload_text)
                self.assertEqual(set(parsed.keys()), _ALLOWED_PAYLOAD_KEYS)
                self.assertIn("app/main.py:12", parsed["evidence"])
                self.assertIn("/api/v1/orders", parsed["evidence"])
                self.assertNotIn("should_not_leave", payload_text)
                for forbidden in (aws_tok, "tok_priv_", api_key, env_secret, r"C:\Users\alice", "fileserver", "/home/alice", "~/secrets.json", "../../etc/passwd"):
                    self.assertNotIn(forbidden, payload_text)
                self.assertEqual(scan_tokens(payload_text, label), [])

    def test_typed_errors_never_silent_success(self) -> None:
        key = "priv-err-key-" + "7" * 20

        # Raw file content keys rejected with typed JevTransportError
        for raw_key in ("file_content", "raw_file", "full_file", "source_code"):
            with self.subTest(raw_key=raw_key):
                with self.assertRaises(JevTransportError) as ctx:
                    build_decision_payload({"dp_id": "DP-01", "subject": "ok", raw_key: "full source"}, key)
                self.assertEqual(ctx.exception.reason, "malformed")
                self.assertIn("ERR-JEV-RAW-FILE-CONTENT", str(ctx.exception))

        # Nested raw file key inside subject mapping rejected
        with self.assertRaises(JevTransportError) as nested_ctx:
            build_decision_payload({"dp_id": "DP-01", "subject": {"file_content": "def f(): pass"}}, key)
        self.assertIn("ERR-JEV-RAW-FILE-CONTENT", str(nested_ctx.exception))

        # Non-mapping payload rejected
        with self.assertRaises(JevTransportError) as bad_type:
            build_decision_payload("not-a-mapping", key)  # type: ignore[arg-type]
        self.assertIn("ERR-JEV-BAD-PAYLOAD", str(bad_type.exception))

        # Metadata exceeding cap rejected with typed error
        with self.assertRaises(JevTransportError) as too_large:
            build_decision_payload({"dp_id": "DP-01", "subject": "quote"}, key, max_chars=32)
        self.assertIn("ERR-JEV-PAYLOAD-TOO-LARGE", str(too_large.exception))

        # Unknown kind rejected with typed ValueError
        with self.assertRaises(ValueError) as bad_kind:
            build_decision_transport("mystery-provider", key)
        self.assertIn("ERR-JEV-TRANSPORT-BAD-KIND", str(bad_kind.exception))

        # Disallowed host rejected with typed JevEgressError (both JEV and openai-compatible)
        with self.assertRaises(JevEgressError):
            build_decision_transport("jev", key, environ={"AAF_JEV_ENDPOINT": "https://evil.example/v1/systemone"})
        with self.assertRaises(JevEgressError):
            build_decision_transport("openai-compatible", key, base_url="http://evil.example/v1", model_id="m1")

        # Post-init endpoint tampering on JevDecisionTransport refused with JevEgressError
        jev_tr = build_decision_transport("jev", key)
        assert isinstance(jev_tr, JevDecisionTransport)
        jev_tr.endpoint = "https://evil.example/v1/systemone"
        with self.assertRaises(JevEgressError):
            jev_tr({"dp_id": "DP-01", "subject": "quote"})

        # UnifiedJevGateway turns typed transport errors into fail-closed abstain, never PASS
        gw = UnifiedJevGateway(
            transport_call=lambda p: build_decision_payload({"dp_id": p["dp_id"], "subject": "q", "file_content": "x"}, key),  # type: ignore[arg-type,return-value]
            rail_a=True,
            api_key=key,
        )
        verdict = gw.evaluate_decision("DP-01", "quote")
        self.assertEqual((verdict.verified, verdict.is_pass, verdict.choice, verdict.rail_fallback_reason), (False, False, "abstain", "malformed"))

    def test_truncation_boundary_and_json_escaped_secrets_never_leak(self) -> None:
        key = "priv-f1-key-" + "5" * 20
        aws_tok = "AKIA" + "Z" * 16
        esc_key = 'sk-esc\\"1234567890abcdef'
        empty_len = len(build_decision_payload({"dp_id": "DP-01", "subject": ""}, key, max_chars=500)[0])
        budget = 500 - empty_len - 8
        straddling = ("A" * max(10, budget - 10)) + " " + aws_tok + " tail"
        out_strad, _ = build_decision_payload({"dp_id": "DP-01", "subject": straddling}, key, max_chars=500)
        self.assertLessEqual(len(out_strad), 500)
        parsed_strad = json.loads(out_strad)
        self.assertNotIn("AKIA", out_strad)
        self.assertIn("[redacted]", parsed_strad["evidence"])
        self.assertEqual(scan_tokens(out_strad, "boundary"), [])

        for subj in (f"quote {esc_key} end", {"secret": esc_key}):
            with self.subTest(subject=type(subj).__name__):
                out_esc, _ = build_decision_payload({"dp_id": "DP-01", "subject": subj}, esc_key)
                parsed_esc = json.loads(out_esc)
                self.assertNotIn(esc_key, parsed_esc["evidence"])
                self.assertIn("[redacted]", parsed_esc["evidence"])

    def test_mapping_and_sequence_subjects_scrub_unc_and_reject_nested_raw_file_keys(self) -> None:
        key = "priv-f3-key-" + "4" * 20
        unc_subject = {"unc": r"\\srv\share\doc.txt", "nested": [r"\\other\share\x.txt"], r"\\hdr\share\k": "ok"}
        out_unc, _ = build_decision_payload({"dp_id": "DP-01", "subject": unc_subject}, key)
        parsed_unc = json.loads(out_unc)
        for leaked in ("srv", "other", "hdr", "\\\\"):
            self.assertNotIn(leaked, parsed_unc["evidence"])
        self.assertIn("[path-redacted]", parsed_unc["evidence"])

        for nested_payload in (
            {"dp_id": "DP-01", "subject": {"nested": {"file_content": "full page body"}}},
            {"dp_id": "DP-01", "subject": [{"deep": {"raw_file": "full page body"}}]},
        ):
            with self.subTest(subject=nested_payload["subject"]):
                with self.assertRaises(JevTransportError) as ctx:
                    build_decision_payload(nested_payload, key)
                self.assertIn("ERR-JEV-RAW-FILE-CONTENT", str(ctx.exception))

    def test_package_bootstrap_uses_decision_transport(self) -> None:
        key = "priv-boot-key-" + "6" * 20
        probe = (
            "import json, architect_framework\n"
            "from architect_framework.application import ports as app_ports\n"
            "from architect_framework.infrastructure.llm import jev_transport\n"
            "from architect_framework.infrastructure.llm.decision_transport import JevDecisionTransport\n"
            "gw = app_ports.get_jev_gateway()\n"
            "env_tr = jev_transport.transport_from_env()\n"
            "rejected = ''\n"
            "try:\n"
            "    gw.transport_call({'dp_id': 'DP-01', 'subject': {'nested': {'file_content': 'full'}}})\n"
            "except Exception as exc:\n"
            "    rejected = str(exc)\n"
            "print(json.dumps({'gw_type': type(gw.transport_call).__name__, 'env_type': type(env_tr).__name__, 'model': env_tr.model, 'rejected': rejected}))\n"
        )
        env = {**BLANK_RAIL_ENV, "AAF_DECISION_API_KEY": key, "PYTHONPATH": str(ROOT)}
        proc = subprocess.run([sys.executable, "-c", probe], cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(data["gw_type"], "JevDecisionTransport")
        self.assertEqual(data["env_type"], "JevDecisionTransport")
        self.assertTrue(data["model"])
        self.assertIn("ERR-JEV-RAW-FILE-CONTENT", data["rejected"])


class PrivacyDisclosureTests(unittest.TestCase):
    """S12.1 #20: doctor, /architect-onboard, and README state what leaves in two plain sentences."""

    def test_two_sentence_disclosure_in_doctor_onboard_and_readme(self) -> None:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", WHAT_LEAVES_SENTENCES.strip()) if s.strip()]
        self.assertEqual(len(sentences), 2, f"Expected exactly two sentences, got: {sentences!r}")
        lower = WHAT_LEAVES_SENTENCES.lower()
        self.assertIn("rail a", lower)
        self.assertIn("rail b", lower)
        self.assertIn("nothing leaves", lower)
        self.assertIn("worker and reviewer", lower)
        self.assertIn("harness", lower)

        with tempfile.TemporaryDirectory(prefix="aaf-priv-doc-") as tmp:
            view = build_user_view(Path(tmp), ROOT)
            doc = doctor_view({}, view)
        self.assertTrue(any(WHAT_LEAVES_SENTENCES in line for line in doc["lines"]))
        self.assertTrue(any(ok and text == WHAT_LEAVES_SENTENCES for ok, text, _ in doctor_lines({})))

        for rel in ("commands/architect-onboard.md", ".dsh/commands/architect-onboard.md", "README.md"):
            with self.subTest(file=rel):
                content = (ROOT / rel).read_text(encoding="utf-8")
                self.assertIn(WHAT_LEAVES_SENTENCES, content)


if __name__ == "__main__":
    unittest.main()
