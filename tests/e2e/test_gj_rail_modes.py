"""GJ-RAIL-01: all five decision rail modes end to end in fresh processes on rest_backend (P06-36, S04.3, S08.1, S11.3).

Every leg runs in a fresh Python subprocess with an isolated temp HOME/USERPROFILE and blanked unrelated keys:
1. Rail `b` (workspace config) with sockets blocked -> FINALIZED_DONE, zero socket attempts.
2. Rail `auto` (default) with no JEV_API_KEY -> every decision Rail B with `rail_fallback_reason` in the receipt.
3. Rail `a` (env) with stub JEV transport -> DP-01 decided by Rail A.
4. Key only in `~/.aaf/secrets.json` -> Rail A, doctor reports `key: set (user file)`.
5. `decision_model` `openai-compatible` against a local stub -> DP-01 decided by it, receipt `decision_model`
   records kind + model_id, run report says `not measured`.
"""

from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.decision_rail import write_decision_model, write_rail_setting
from architect_framework.application.dp_registry import V1_DECISION_POINTS
from architect_framework.application.jev_gate import load_eval_cases
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage4_receipt_helpers import _decision_records, _schema_tampered_fields
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.jev_cassette import cassette_question_key
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.key_store import KeyStore
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.projects import materialize
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))

BLANK_RAIL_ENV: dict[str, str] = {
    "JEV_API_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_RAIL": "",
    "AAF_DECISION_MODEL": "",
    "AAF_DECISION_BASE_URL": "",
    "AAF_DECISION_MODEL_ID": "",
    "AAF_JEV_ENDPOINT": "",
    "AAF_JEV_MODEL": "",
    "AAF_JEV_TIMEOUT": "",
}

_SUBPROCESS_RUNNER = r"""
import json
import os
import socket
import sys
from pathlib import Path

socket_attempts = 0
if os.environ.get("AAF_TEST_BLOCK_SOCKETS") == "1":
    class _CountingBlockedSocket(socket.socket):
        def __init__(self, *args, **kwargs):
            global socket_attempts
            socket_attempts += 1
            raise OSError("network sockets blocked in GJ-RAIL-01 leg 1")

    def _blocked_create_connection(*_args, **_kwargs):
        global socket_attempts
        socket_attempts += 1
        raise OSError("network sockets blocked in GJ-RAIL-01 leg 1")

    socket.socket = _CountingBlockedSocket
    socket.create_connection = _blocked_create_connection

project = Path(sys.argv[1]).resolve()
contexts = sys.argv[2]
eval_dir_arg = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

KeyProvider.reset()
KeyProvider.install(RunKeyStore(project).durable_run_key())

driver = HostDriver(
    project,
    workers=WORKERS,
    answers={"approve_tree": "approve", "contexts": contexts},
    host_shape="one_call",
    **({"eval_dir": eval_dir_arg} if eval_dir_arg else {}),
)
doctor = driver.call("architect_doctor")
steps = driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
finalized = finalize_after_critic(driver)
verify = Stage4VerificationService(project).verify_completion_receipt()

receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
dp01 = json.loads((project / ".aaf" / "decisions" / "DP-01.json").read_text(encoding="utf-8"))
report_path = project / "architecture" / "RUN-REPORT.md"
if not report_path.is_file():
    report_path = project / "COMPLETION-STATUS.md"
report_text = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""

print(
    json.dumps(
        {
            "doctor": doctor,
            "finalized": finalized,
            "verify": verify,
            "receipt": receipt,
            "dp01": dp01,
            "report_text": report_text,
            "socket_attempts": socket_attempts,
            "last_state": steps[-1].state if steps else "",
        },
        ensure_ascii=False,
    )
)
"""


def _materialize_tied_rest_backend(base: Path) -> Path:
    """Materialize rest_backend with a tied Rung 1 margin so DP-01 exercises the configured decision rail."""
    project = materialize("rest_backend", base)
    req_path = project / "requirements.txt"
    kept = [ln for ln in req_path.read_text(encoding="utf-8").splitlines() if not ln.startswith("sqlalchemy")]
    req_path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return project


def _start_stub_server(response_body: dict[str, Any]) -> tuple[http.server.ThreadingHTTPServer, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            length = int(self.headers.get("Content-Length") or 0)
            raw_req = self.rfile.read(length)
            calls.append(
                {
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "body": json.loads(raw_req.decode("utf-8")),
                }
            )
            raw = json.dumps(response_body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, calls


def _config_row(doctor: dict[str, Any], setting: str) -> dict[str, Any]:
    return next(row for row in doctor["config"]["settings"] if row["setting"] == setting)


class GjRailModesTests(unittest.TestCase):
    def _new_leg_dirs(self, name: str) -> tuple[Path, Path, Path]:
        tmp = tempfile.TemporaryDirectory(prefix=f"aaf-gj-rail-{name}-")
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        project = _materialize_tied_rest_backend(base)
        home = base / "home"
        key_store = base / "key-store"
        home.mkdir()
        key_store.mkdir()
        return project, home, key_store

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

    def test_leg1_rail_b_sockets_blocked_finalizes_with_zero_connections(self) -> None:
        """Leg 1: rail b with sockets blocked -> FINALIZED_DONE, zero connection attempts, doctor prints rail+source."""
        project, home, key_store = self._new_leg_dirs("leg1-b")
        write_rail_setting("b", project, here=True, home=home)

        out = self._run_fresh_leg(
            project,
            home,
            key_store,
            env_overrides={"AAF_TEST_BLOCK_SOCKETS": "1"},
        )
        self.assertEqual(out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(out["verify"]["status"], "VERIFIED")
        self.assertEqual(out["socket_attempts"], 0)

        rail_doc = out["doctor"]["decision_rail"]
        self.assertEqual((rail_doc["mode"], rail_doc["effective"], rail_doc["source"]), ("b", "b", "workspace"))
        self.assertEqual(rail_doc["key"], "missing")
        self.assertEqual(_config_row(out["doctor"], "rail.effective")["value"], "b")
        self.assertEqual(_config_row(out["doctor"], "rail.mode")["origin"], "workspace_file")

        receipt = out["receipt"]
        self.assertEqual(receipt["decision_rail"], {"effective": "b", "source": "workspace"})
        self.assertEqual(receipt["decision_model"], {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"})
        self.assertEqual(receipt["rail_fallback_reason"], "")
        self.assertEqual(out["dp01"]["decision_source"], "rail_b")

    def test_leg2_rail_auto_without_key_uses_rail_b_and_records_fallback_reason_in_receipt(self) -> None:
        """Leg 2: rail auto with no JEV_API_KEY -> every decision Rail B with rail_fallback_reason in the receipt."""
        project, home, key_store = self._new_leg_dirs("leg2-auto")

        out = self._run_fresh_leg(project, home, key_store)
        self.assertEqual(out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(out["verify"]["status"], "VERIFIED")

        rail_doc = out["doctor"]["decision_rail"]
        self.assertEqual((rail_doc["mode"], rail_doc["effective"], rail_doc["source"]), ("auto", "b", "default"))
        self.assertEqual(rail_doc["key"], "missing")
        self.assertEqual(_config_row(out["doctor"], "rail.effective")["value"], "b")
        self.assertEqual(_config_row(out["doctor"], "rail.mode")["origin"], "declared_default")

        receipt = out["receipt"]
        self.assertEqual(receipt["decision_rail"], {"effective": "b", "source": "default"})
        self.assertEqual(receipt["decision_model"], {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"})
        self.assertEqual(receipt["rail_fallback_reason"], "key_missing")
        self.assertTrue(receipt["decisions"])
        non_form = [dec for dec in receipt["decisions"] if dec["dp"] != "DP-FORM"]
        self.assertTrue(non_form, receipt["decisions"])
        for dec in non_form:
            self.assertEqual(dec["decision_source"], "rail_b", dec)
        for dec in receipt["decisions"]:
            if dec["dp"] == "DP-FORM":
                # SPEC_04 S04.1 & SPEC_21 S21.3: DP-FORM is the sole DP whose final rung is recorded `default` (never Rail A without a key).
                self.assertIn(dec["decision_source"], {"rail_b", "deterministic", "default"}, dec)
        self.assertEqual(out["dp01"]["decision_source"], "rail_b")

    def test_leg3_rail_a_with_stub_transport_decides_dp01_by_rail_a(self) -> None:
        """Leg 3: rail a (env) with stub JEV transport -> DP-01 decided by Rail A; doctor prints rail+source."""
        project, home, key_store = self._new_leg_dirs("leg3-a")
        stub, calls = _start_stub_server(
            {"model": "jev-stub-1.0", "answers": {"verdict": {"type": "noul", "noul": 0.91}}}
        )
        self.addCleanup(stub.server_close)
        self.addCleanup(stub.shutdown)
        fake_key = "fake-leg3-jev-key-999"
        eval_dir = project.parent / "eval_leg3"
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

        out = self._run_fresh_leg(
            project,
            home,
            key_store,
            env_overrides={
                "AAF_DECISION_RAIL": "a",
                "AAF_DECISION_API_KEY": fake_key,
                "AAF_JEV_ENDPOINT": f"http://127.0.0.1:{stub.server_address[1]}/v1",
            },
            eval_dir=eval_dir,
        )
        self.assertEqual(out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(out["verify"]["status"], "VERIFIED")
        self.assertGreaterEqual(len(calls), 1)
        self.assertEqual(calls[0]["auth"], f"Bearer {fake_key}")

        rail_doc = out["doctor"]["decision_rail"]
        self.assertEqual((rail_doc["mode"], rail_doc["effective"], rail_doc["source"]), ("a", "a", "env"))
        self.assertEqual(rail_doc["key"], "set (env)")
        self.assertEqual(_config_row(out["doctor"], "rail.effective")["value"], "a")
        self.assertEqual(_config_row(out["doctor"], "rail.mode")["origin"], "environment")
        self.assertNotIn(fake_key, json.dumps(out["doctor"]))
        self.assertNotIn(fake_key, json.dumps(out["receipt"]))
        self.assertNotIn(fake_key, out["report_text"])
        self.assertNotIn(fake_key, json.dumps(calls[0]["body"]))

        receipt = out["receipt"]
        self.assertEqual(receipt["decision_rail"], {"effective": "a", "source": "env"})
        self.assertEqual(receipt["decision_model"], {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"})
        self.assertEqual(receipt["rail_fallback_reason"], "")
        self.assertEqual((out["dp01"]["rail"], out["dp01"]["decision_source"]), ("rail_a", "rail_a"))
        dp01_receipt = next(d for d in receipt["decisions"] if d["dp"] == "DP-01")
        self.assertEqual(dp01_receipt["decision_source"], "rail_a")

    def test_leg4_key_only_in_user_secrets_uses_rail_a_and_doctor_reports_user_file(self) -> None:
        """Leg 4: key only in ~/.aaf/secrets.json -> Rail A, doctor reports `key: set (user file)`."""
        project, home, key_store = self._new_leg_dirs("leg4-user-key")
        fake_user_key = "fake-leg4-user-secret-key-888"
        KeyStore(project, home).set("decision", fake_user_key, here=False)
        self.assertTrue((home / ".aaf" / "secrets.json").is_file())
        self.assertFalse((project / ".aaf" / "secrets.json").exists())

        stub, calls = _start_stub_server(
            {"model": "jev-stub-1.0", "answers": {"verdict": {"type": "noul", "noul": 0.89}}}
        )
        self.addCleanup(stub.server_close)
        self.addCleanup(stub.shutdown)

        eval_dir = project.parent / "eval_leg4"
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

        out = self._run_fresh_leg(
            project,
            home,
            key_store,
            env_overrides={"AAF_JEV_ENDPOINT": f"http://127.0.0.1:{stub.server_address[1]}/v1"},
            eval_dir=eval_dir,
        )
        self.assertEqual(out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(out["verify"]["status"], "VERIFIED")
        self.assertGreaterEqual(len(calls), 1)
        self.assertEqual(calls[0]["auth"], f"Bearer {fake_user_key}")

        rail_doc = out["doctor"]["decision_rail"]
        self.assertEqual((rail_doc["mode"], rail_doc["effective"], rail_doc["source"]), ("auto", "a", "default"))
        self.assertEqual(rail_doc["key"], "set (user file)")
        self.assertEqual(_config_row(out["doctor"], "rail.effective")["value"], "a")
        self.assertEqual(_config_row(out["doctor"], "rail.decision_key")["origin"], "user_file")
        self.assertNotIn(fake_user_key, json.dumps(out["doctor"]))
        self.assertNotIn(fake_user_key, json.dumps(out["receipt"]))
        self.assertNotIn(fake_user_key, out["report_text"])
        self.assertNotIn(fake_user_key, json.dumps(calls[0]["body"]))

        receipt = out["receipt"]
        self.assertEqual(receipt["decision_rail"], {"effective": "a", "source": "default"})
        self.assertEqual(receipt["decision_model"], {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"})
        self.assertEqual(receipt["rail_fallback_reason"], "")
        self.assertEqual((out["dp01"]["rail"], out["dp01"]["decision_source"]), ("rail_a", "rail_a"))
        dp01_receipt = next(d for d in receipt["decisions"] if d["dp"] == "DP-01")
        self.assertEqual(dp01_receipt["decision_source"], "rail_a")

    def test_leg5_openai_compatible_local_stub_decides_dp01_and_reports_not_measured(self) -> None:
        """Leg 5: decision-model openai-compatible against local stub -> DP-01 decided by it, receipt+report match."""
        project, home, key_store = self._new_leg_dirs("leg5-openai")
        model_id = "stub-llama-7b"
        fake_decision_key = "fake-leg5-decision-key-777"
        stub, calls = _start_stub_server(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"choice": "pass", "confidence": 0.92, "reason": "evidence fits top candidate"}
                            )
                        }
                    }
                ]
            }
        )
        self.addCleanup(stub.server_close)
        self.addCleanup(stub.shutdown)

        base_url = f"http://127.0.0.1:{stub.server_address[1]}/v1"
        write_decision_model("openai-compatible", project, base_url=base_url, model_id=model_id, here=True, home=home)

        out = self._run_fresh_leg(
            project,
            home,
            key_store,
            env_overrides={"AAF_DECISION_API_KEY": fake_decision_key},
        )
        self.assertEqual(out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(out["verify"]["status"], "VERIFIED")
        self.assertGreaterEqual(len(calls), 1)
        self.assertEqual(calls[0]["path"], "/v1/chat/completions")
        self.assertEqual(calls[0]["auth"], f"Bearer {fake_decision_key}")
        self.assertEqual(calls[0]["body"]["model"], model_id)
        self.assertNotIn(fake_decision_key, json.dumps(calls[0]["body"]["messages"]))

        rail_doc = out["doctor"]["decision_rail"]
        self.assertEqual((rail_doc["mode"], rail_doc["effective"], rail_doc["source"]), ("auto", "a", "default"))
        self.assertEqual(rail_doc["key"], "set (env)")
        self.assertEqual(rail_doc["model"]["kind"], "openai-compatible")
        self.assertEqual(rail_doc["model"]["model_id"], model_id)
        self.assertEqual(rail_doc["model"]["source"], "workspace")
        self.assertIn("not measured", rail_doc["model"]["label"])
        self.assertEqual(_config_row(out["doctor"], "rail.effective")["value"], "a")
        self.assertEqual(_config_row(out["doctor"], "rail.decision_model")["value"], "openai-compatible")
        self.assertEqual(_config_row(out["doctor"], "rail.decision_model_id")["value"], model_id)
        self.assertNotIn(fake_decision_key, json.dumps(out["doctor"]))
        self.assertNotIn(fake_decision_key, json.dumps(out["receipt"]))
        self.assertNotIn(fake_decision_key, out["report_text"])

        receipt = out["receipt"]
        self.assertEqual(receipt["decision_rail"], {"effective": "a", "source": "default"})
        self.assertEqual(
            receipt["decision_model"],
            {"kind": "openai-compatible", "model_id": model_id, "endpoint_host": "127.0.0.1"},
        )
        self.assertEqual(receipt["rail_fallback_reason"], "")
        self.assertEqual((out["dp01"]["rail"], out["dp01"]["decision_source"]), ("rail_a", "rail_a"))
        dp01_receipt = next(d for d in receipt["decisions"] if d["dp"] == "DP-01")
        self.assertEqual(dp01_receipt["decision_source"], "rail_a")
        self.assertIn("not measured", out["report_text"])
        self.assertIn(model_id, out["report_text"])


class ReceiptRailValidationTests(unittest.TestCase):
    """Fast fail-closed schema, verify, and decision-record checks for decision_model and rail_fallback_reason (S04.3, S08.3)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="aaf-rail-receipt-val-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.base = Path(cls._tmp.name)
        cls.ws = cls.base / "ws"
        cls.ws.mkdir()
        cls.repo = ContractRepository(ROOT)
        cls.gateway = UnifiedJevGateway(rail_a=False)
        KeyProvider.reset()
        materialize_valid_pipeline_evidence(
            cls.ws,
            contracts_repo=cls.repo,
            jev_gateway=cls.gateway,
            frame_catalog=FrameCatalog(cls.ws, ROOT),
            asset_resolver=AssetResolver(cls.ws, ROOT),
        )
        pass_critic(cls.ws, cls.repo)
        cls.key_provider = KeyProvider.get_run_key()
        with mock.patch.dict(os.environ, {**BLANK_RAIL_ENV, "AAF_KEY_STORE": str(cls.base / "no-ks")}):
            cls.svc = Stage4VerificationService(
                cls.ws, contracts_repo=cls.repo, gateway=cls.gateway, key_provider=cls.key_provider
            )
            cls.base_receipt = cls.svc.finalize_and_sign_receipt("run-rail-val").to_dict()
        cls.receipt_path = cls.ws / ".aaf" / "completion-receipt.json"
        cls.original_receipt_bytes = cls.receipt_path.read_bytes()

    def setUp(self) -> None:
        self.receipt_path.write_bytes(self.original_receipt_bytes)

    def _resign_and_verify(self, mutated: dict[str, Any]) -> dict[str, Any]:
        payload = {k: v for k, v in mutated.items() if k != "hmac_signature"}
        payload["signature_kind"] = "hmac"
        payload["hmac_signature"] = self.key_provider.sign(canonical_json(payload))
        self.receipt_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        with mock.patch.dict(os.environ, {**BLANK_RAIL_ENV, "AAF_KEY_STORE": str(self.base / "no-ks")}):
            return self.svc.verify_completion_receipt()

    def test_decision_model_tamper_fails_closed(self) -> None:
        """F1: empty dict, empty/whitespace model_id or endpoint_host, invalid kind, and non-dict decision_model fail closed."""
        bad_models: list[tuple[str, Any]] = [
            ("empty_dict", {}),
            ("empty_model_id", {"kind": "jev", "model_id": "", "endpoint_host": "api.typesafe.ai"}),
            ("whitespace_model_id", {"kind": "jev", "model_id": "   ", "endpoint_host": "api.typesafe.ai"}),
            ("empty_endpoint_host", {"kind": "jev", "model_id": "jev", "endpoint_host": ""}),
            ("whitespace_endpoint_host", {"kind": "jev", "model_id": "jev", "endpoint_host": " \t "}),
            ("invalid_kind", {"kind": "other", "model_id": "jev", "endpoint_host": "api.typesafe.ai"}),
            ("non_str_kind", {"kind": 123, "model_id": "jev", "endpoint_host": "api.typesafe.ai"}),
            ("none_value", None),
            ("list_value", []),
            ("str_value", "jev"),
        ]
        for label, bad_dm in bad_models:
            with self.subTest(case=label):
                mutated = dict(self.base_receipt, decision_model=bad_dm)
                self.assertIn("decision_model", _schema_tampered_fields(mutated))
                verdict = self._resign_and_verify(mutated)
                self.assertEqual(verdict["status"], "INVALID")
                self.assertEqual(verdict["verdict"], "TAMPERED")
                self.assertIn("decision_model", verdict["tampered_fields"])

    def test_per_decision_fallback_reason_tamper_fails_closed(self) -> None:
        """F2: invalid string, empty string, int, bool, None, or list per-decision rail_fallback_reason fails closed."""
        base_dec = {"dp": "DP-01", "choice": "backend", "decision_source": "rail_b"}
        bad_reasons: list[tuple[str, Any]] = [
            ("invalid_str", "bogus"),
            ("empty_str", ""),
            ("int_val", 123),
            ("bool_val", True),
            ("none_val", None),
            ("list_val", ["timeout"]),
        ]
        for label, bad_rfr in bad_reasons:
            with self.subTest(case=label):
                mutated = dict(self.base_receipt, decisions=[{**base_dec, "rail_fallback_reason": bad_rfr}])
                self.assertIn("decisions", _schema_tampered_fields(mutated))
                verdict = self._resign_and_verify(mutated)
                self.assertEqual(verdict["status"], "INVALID")
                self.assertEqual(verdict["verdict"], "TAMPERED")
                self.assertIn("decisions", verdict["tampered_fields"])

        valid_mutated = dict(self.base_receipt, decisions=[{**base_dec, "rail_fallback_reason": "timeout"}])
        self.assertEqual(_schema_tampered_fields(valid_mutated), [])
        valid_verdict = self._resign_and_verify(valid_mutated)
        self.assertEqual((valid_verdict["status"], valid_verdict["verdict"]), ("VERIFIED", "VERIFIED"))

    def test_decision_records_reject_malformed_fallback_reason(self) -> None:
        """F2: _decision_records raises ERR-STATE-CORRUPT on non-string or unknown rail_fallback_reason."""
        tmp = tempfile.TemporaryDirectory(prefix="aaf-dec-rec-")
        self.addCleanup(tmp.cleanup)
        ws = Path(tmp.name)
        layout = layout_for(ws)
        dec_dir = layout.path("decisions_dir")
        dec_dir.mkdir(parents=True)
        dp_path = dec_dir / "DP-01.json"

        for label, bad_rfr in (("bogus", "bogus"), ("int", 123), ("bool", True), ("list", ["timeout"])):
            with self.subTest(bad=label):
                dp_path.write_text(
                    json.dumps(
                        {
                            "dp_id": "DP-01",
                            "status": "DECIDED",
                            "choice": "backend",
                            "decision_source": "rail_b",
                            "rail_fallback_reason": bad_rfr,
                        }
                    ),
                    encoding="utf-8",
                )
                with self.assertRaises(PipelineError) as ctx:
                    _decision_records(layout)
                self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

        for label, ok_rfr, expected_present in (
            ("none", None, False),
            ("empty", "", False),
            ("whitespace", "  ", False),
            ("valid_timeout", "timeout", True),
        ):
            with self.subTest(ok=label):
                dp_path.write_text(
                    json.dumps(
                        {
                            "dp_id": "DP-01",
                            "status": "DECIDED",
                            "choice": "backend",
                            "decision_source": "rail_b",
                            "rail_fallback_reason": ok_rfr,
                        }
                    ),
                    encoding="utf-8",
                )
                recs = _decision_records(layout)
                self.assertEqual(len(recs), 1)
                if expected_present:
                    self.assertEqual(recs[0].get("rail_fallback_reason"), "timeout")
                else:
                    self.assertNotIn("rail_fallback_reason", recs[0])


if __name__ == "__main__":
    unittest.main()
