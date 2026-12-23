"""GJ-JEV-01: every S21.4 JEV decision point on rest_backend with offline cassette transport, threshold gate, and Rail A off parity (SPEC_21 S21.5-S21.6, SPEC_11 S11.3, P08-27)."""

from __future__ import annotations

import json
import os
import socket
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping
from unittest import mock


from architect_framework.application import ports as app_ports
from architect_framework.application.decision_rail import write_rail_setting
from architect_framework.application.dp_registry import V1_DECISION_POINTS, load_dp_contract
from architect_framework.application.jev_gate import (
    GATE_STATUS_FAIL,
    GATE_STATUS_PASS,
    GATE_STATUS_UNMEASURED,
    evaluate_dp_gate,
    load_eval_cases,
)
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.jev_cassette import CassetteMissError, cassette_question_key
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.decision_transport import CassetteReplayTransport
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills import catalog_deriver
from architect_framework.interfaces.bootstrap import build_jev_gateway
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import HostDriver, WorkerResult
from tests.e2e.projects import materialize
from tests.e2e.test_decision_ladder_flow import verdict_worker
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
VALID_RUNGS = frozenset({"deterministic", "rail_a", "rail_b", "person", "default"})
FIXED_CASSETTE_RUN_ID = "run-20260101T000000Z-00000001"

# S21.4 Stage 4 / change / Stage 1 DPs whose runtime wiring belongs to upstream/conditional tasks.
PENDING_UPSTREAM_DP_TASKS: dict[str, str] = {
    "DP-CITE": "P08-24",
    "DP-COHERE": "P08-25",
    "DP-IMPACT": "P08-25",
    "DP-07": "P08-26",
}
CONDITIONAL_REST_BACKEND_DPS: frozenset[str] = frozenset({"DP-05", "DP-TASK", "DP-CLASS", "DP-CLAUSE"})

BLANK_RAIL_ENV: dict[str, str] = {
    k: ""
    for k in (
        "JEV_API_KEY", "AAF_DECISION_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY",
        "AAF_DECISION_RAIL", "AAF_DECISION_MODEL", "AAF_DECISION_BASE_URL",
        "AAF_DECISION_MODEL_ID", "AAF_JEV_ENDPOINT", "AAF_JEV_MODEL", "AAF_JEV_TIMEOUT",
    )
}


def _page_class_defaults() -> dict[str, str]:
    from architect_framework.infrastructure.contracts.repository import ContractRepository

    catalog = ContractRepository(ROOT).load("page-classes")
    return {
        str(cls_id): str(spec.get("form_default") or "")
        for cls_id, spec in (catalog.get("page_classes") or {}).items()
        if isinstance(spec, Mapping) and spec.get("form_default")
    }


def _materialize_tied_rest_backend(base: Path, name: str) -> Path:
    """Materialize rest_backend with tied Rung 1 margin so DP-01 exercises Rail A / Rail B."""
    dest = base / name
    dest.mkdir(parents=True, exist_ok=True)
    project = materialize("rest_backend", dest)
    req_path = project / "requirements.txt"
    kept = [ln for ln in req_path.read_text(encoding="utf-8").splitlines() if not ln.startswith("sqlalchemy")]
    req_path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    # Provide structured OpenAPI endpoints + Order schema matching rest_backend so Stage 1 satisfies
    # inbound_api_surface and domain_entity_model demands even when AAF_CODEGRAPH_BIN is unset.
    (project / "docs").mkdir(parents=True, exist_ok=True)
    (project / "docs" / "orders-api.md").write_text(
        "# Orders API Specification\n\n"
        "The orders service SHALL accept new orders and mark them paid.\n\n"
        "```yaml\n"
        "openapi: 3.0.0\n"
        "info: {title: Orders, version: 1.0.0}\n"
        "paths:\n"
        "  /orders:\n"
        "    get: {summary: List orders}\n"
        "    post: {summary: Create an order}\n"
        "  /orders/{order_id}/pay:\n"
        "    post: {summary: Pay an order}\n"
        "components:\n"
        "  schemas:\n"
        "    Order:\n"
        "      type: object\n"
        "      properties:\n"
        "        id: {type: integer}\n"
        "        customer: {type: string}\n"
        "        total: {type: number}\n"
        "        status: {type: string}\n"
        "```\n",
        encoding="utf-8",
    )
    return project


def _build_eval_dir(base: Path, *, fail_dp: str | None = None) -> Path:
    """Create offline eval_dir for all 10 S21.4 DPs, optionally failing one DP below threshold."""
    eval_root = base / ("eval_low" if fail_dp else "eval_pass")
    for dp_id in V1_DECISION_POINTS:
        dst = eval_root / dp_id
        dst.mkdir(parents=True, exist_ok=True)
        src = ROOT / "tests" / "eval" / "dp" / dp_id / "cases.jsonl"
        dst.joinpath("cases.jsonl").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        cases = load_eval_cases(src, expected_dp_id=dp_id)
        rows: list[str] = []
        for idx, case in enumerate(cases):
            choice = str(case["expected"])
            if dp_id == fail_dp and idx < 4:
                choice = "abstain"
            for seed in (0, 1):
                rows.append(json.dumps({
                    "key": cassette_question_key(dp_id, case["subject"], case["options"], seed=seed),
                    "dp_id": dp_id, "seed": seed, "choice": choice, "confidence": 0.95,
                }, sort_keys=True))
        dst.joinpath("jev_cassette.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return eval_root


def _fixture_choice_for(
    dp_id: str,
    subject: Mapping[str, Any],
    options: list[str],
    *,
    has_explicit_options: bool,
    form_defaults: Mapping[str, str],
) -> str:
    if not has_explicit_options:
        return "pass"
    if dp_id == "DP-FORM":
        pclass = str(subject.get("page_class") or "")
        default_form = form_defaults.get(pclass, "")
        if default_form and default_form in options:
            return default_form
    if dp_id == "DP-CITE":
        qid = str(subject.get("question_id") or "")
        if qid == "canary_contradicts" and "contradicts" in options:
            return "contradicts"
        if qid == "canary_unrelated" and "unrelated" in options:
            return "unrelated"
        if "entails" in options:
            return "entails"
    preferred = {
        "DP-05": "activate_plane",
        "DP-07": "met",
        "DP-CITE": "entails",
        "DP-COHERE": "coherent",
        "DP-IMPACT": "local",
    }.get(dp_id, "")
    if preferred and preferred in options:
        return preferred
    non_abstain = [opt for opt in options if opt and opt != "abstain"]
    return non_abstain[0] if non_abstain else "abstain"


class _RecordingCassetteFixture:
    """Records deterministic rest_backend JEV answers into a sha256-keyed jev_cassette.jsonl."""

    is_cassette = True

    def __init__(self, cassette_path: Path) -> None:
        self._path = cassette_path
        self._rows: dict[str, dict[str, Any]] = {}
        self._form_defaults = _page_class_defaults()

    def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        dp_id = str(payload.get("dp_id") or "")
        subject = (
            payload.get("subject")
            if isinstance(payload.get("subject"), Mapping)
            else {"raw": str(payload.get("subject", ""))}
        )
        raw_opts = payload.get("options")
        has_explicit = bool(raw_opts)
        options = [str(o) for o in (raw_opts or ("pass", "fail", "abstain"))]
        seed = int(payload.get("seed", 0))
        key = cassette_question_key(dp_id, subject, options, seed=seed)
        if key not in self._rows:
            choice = _fixture_choice_for(
                dp_id,
                subject,
                options,
                has_explicit_options=has_explicit,
                form_defaults=self._form_defaults,
            )
            row_entry = {
                "key": key,
                "dp_id": dp_id,
                "seed": seed,
                "options": options,
                "choice": choice,
                "confidence": 0.94,
                "rationale": f"recorded fixture answer for {dp_id}",
            }
            self._rows[key] = row_entry
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(row_entry, sort_keys=True) + "\n")
        row = self._rows[key]
        return {"choice": row["choice"], "confidence": row["confidence"], "rationale": row["rationale"]}


def _decide_worker():
    """Handle both DP-01 (with facts) and any other DP Rail B reviewer dispatch."""
    dp01_worker = verdict_worker()

    def work(action: Mapping[str, Any], project: Path) -> WorkerResult:
        job_input = action["details"]["input"]
        if "facts" in job_input:
            return dp01_worker(action, project)
        key = job_input["candidates"][0]["key"]
        readme = project / "README.md"
        line = next(
            (ln.strip() for ln in readme.read_text(encoding="utf-8").splitlines() if ln.strip()),
            "Orders API",
        )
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
                        "confidence": 0.9,
                        "probabilities": {key: 0.9},
                        "abstained": False,
                        "low_confidence": False,
                        "evidence_quotes": [{"doc_path": "README.md", "quote": line}],
                        "rationale": "scripted reviewer fallback",
                    }
                },
            }
        )

    return work


def _architecture_pages(project: Path) -> set[str]:
    arch = project / "architecture"
    return {
        p.relative_to(project).as_posix()
        for p in sorted(arch.rglob("*.md"))
        if p.relative_to(project).as_posix() != "architecture/RUN-REPORT.md"
    }


_DERIVE_CACHE: dict[tuple[object, ...], dict[str, Any]] = {}
_ORIG_DERIVE = catalog_deriver.derive


def _cached_derive(roots: Any, plugin_root: Any, tree_path: Any = None, page_classes_path: Any = None) -> dict[str, Any]:
    bundled_root = (ROOT / "exported_skills").resolve()
    sigs = []
    for r in roots:
        rp = Path(r.path).resolve()
        if r.origin == "bundled" and rp == bundled_root:
            sigs.append(("bundled", str(bundled_root)))
        else:
            return _ORIG_DERIVE(roots, plugin_root, tree_path=tree_path, page_classes_path=page_classes_path)
    key = (tuple(sigs), str(Path(plugin_root).resolve()), str(tree_path or ""), str(page_classes_path or ""))
    if key not in _DERIVE_CACHE:
        _DERIVE_CACHE[key] = _ORIG_DERIVE(roots, plugin_root, tree_path=tree_path, page_classes_path=page_classes_path)
    return _DERIVE_CACHE[key]


class TestGjJevAllDps(unittest.TestCase):
    _cls_tmp: tempfile.TemporaryDirectory[str]
    _cls_eval_pass: Path
    _cls_cassette_path: Path
    _derive_patch: Any

    @classmethod
    def setUpClass(cls) -> None:
        cls._derive_patch = mock.patch.object(catalog_deriver, "derive", side_effect=_cached_derive)
        cls._derive_patch.start()
        cls._cls_tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-jev-cls-")
        cls._cls_eval_pass = _build_eval_dir(Path(cls._cls_tmp.name))
        cls._cls_cassette_path = Path(cls._cls_tmp.name) / "runtime_cassette.jsonl"

    @classmethod
    def tearDownClass(cls) -> None:
        cls._derive_patch.stop()
        cls._cls_tmp.cleanup()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-jev-dps-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.key_store = self.base / "key-store"
        self.home.mkdir()
        self.key_store.mkdir()
        prev_ports = app_ports.bind_ports()
        self.addCleanup(lambda: app_ports.bind_ports(**prev_ports))
        self.addCleanup(KeyProvider.reset)

    def _isolated_env(self) -> dict[str, str]:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("CLAUDE", "CODEX", "DSH")) and k != "AAF_WORKSPACE"
        }
        env.update(BLANK_RAIL_ENV)
        env.update(
            {
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "AAF_KEY_STORE": str(self.key_store),
            }
        )
        return env

    def _run_rest_backend_leg(
        self,
        leg_name: str,
        *,
        rail_mode: str,
        eval_dir: Path,
        transport: Any | None = None,
        max_calls_per_run: int | None = None,
    ) -> dict[str, Any]:
        project = _materialize_tied_rest_backend(self.base, leg_name)
        write_rail_setting(rail_mode, project, here=True, home=self.home)
        KeyProvider.reset()
        KeyProvider.install(RunKeyStore(project).durable_run_key())

        socket_attempts = 0

        def _blocked_socket(*_args: Any, **_kwargs: Any) -> Any:
            nonlocal socket_attempts
            socket_attempts += 1
            raise OSError("network sockets blocked in GJ-JEV-01")

        def _build_cassette_gateway(ws: Path, environ: Any = None, home: Path | None = None) -> Any:
            comp = build_jev_gateway(ws, environ=environ, home=home or self.home, transport=transport)
            gw_kwargs: dict[str, Any] = {"transport_call": transport, "rail_a": True, "api_key": "cassette"}
            if max_calls_per_run is not None:
                gw_kwargs["max_calls_per_run"] = max_calls_per_run
            gw = UnifiedJevGateway(**gw_kwargs)
            return replace(comp, gateway=gw)

        workers = {**WORKERS, "decide": _decide_worker()}
        with (
            mock.patch.dict(os.environ, self._isolated_env(), clear=True),
            mock.patch.object(socket.socket, "connect", _blocked_socket),
            mock.patch.object(socket, "create_connection", _blocked_socket),
            mock.patch("architect_framework.application.jev_gate.default_eval_dir", return_value=eval_dir),
            mock.patch("architect_framework.application.run_identity.new_run_id", return_value=FIXED_CASSETTE_RUN_ID),
            mock.patch("architect_framework.application.fsm.run_fsm.new_run_id", return_value=FIXED_CASSETTE_RUN_ID),
            mock.patch(
                "architect_framework.application.stages.stage_runner.new_run_id",
                return_value=FIXED_CASSETTE_RUN_ID,
            ),
        ):
            if transport is not None:
                with mock.patch(
                    "architect_framework.interfaces.bootstrap.build_decision_gateway",
                    side_effect=_build_cassette_gateway,
                ):
                    server = ArchitectMcpServer(project, harness="dsh", eval_dir=eval_dir)
            else:
                server = ArchitectMcpServer(project, harness="dsh", eval_dir=eval_dir)

            driver = HostDriver(
                project,
                workers=workers,
                answers={"approve_tree": "approve", "contexts": CONTEXTS},
                server=server,
            )
            doctor = driver.call("architect_doctor")
            steps = driver.drive(
                goal="document this project",
                max_steps=30,
                stop_states=("STAGE4_VERIFICATION_AND_JEV",),
            )
            finalized = finalize_after_critic(driver)
            verify = Stage4VerificationService(
                project,
                gateway=server.jev_gateway,
                eval_dir=eval_dir,
            ).verify_completion_receipt()

        receipt = json.loads((project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        report_path = project / "architecture" / "RUN-REPORT.md"
        report_text = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
        return {
            "project": project,
            "doctor": doctor,
            "steps": steps,
            "finalized": finalized,
            "verify": verify,
            "receipt": receipt,
            "report_text": report_text,
            "pages": _architecture_pages(project),
            "socket_attempts": socket_attempts,
        }

    def _record_runtime_cassette(self, eval_dir: Path) -> Path:
        cassette_path = self._cls_cassette_path
        if cassette_path.is_file() and cassette_path.read_text(encoding="utf-8").strip():
            return cassette_path
        recorder = _RecordingCassetteFixture(cassette_path)
        rec = self._run_rest_backend_leg(
            "record_scratch",
            rail_mode="a",
            eval_dir=eval_dir,
            transport=recorder,
            max_calls_per_run=100,
        )
        self.assertEqual(rec["finalized"]["state"], "FINALIZED_DONE")
        self.assertTrue(cassette_path.is_file() and cassette_path.read_text(encoding="utf-8").strip())
        return cassette_path

    def test_gj_jev_01_cassette_run_and_rail_a_off_parity(self) -> None:
        """AC1 + AC3: Offline cassette run reaches wired S21.4 DPs with rungs in receipt; Rail A off reaches identical page set."""
        eval_pass = self._cls_eval_pass
        runtime_cassette_path = self._record_runtime_cassette(eval_pass)
        replay = CassetteReplayTransport(runtime_cassette_path)
        seen_dps: list[str] = []

        class _SpyReplayTransport:
            is_cassette = True

            def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
                seen_dps.append(str(payload.get("dp_id") or ""))
                return replay(payload)

        # Leg 1: Rail A via offline CassetteReplayTransport with all JEV keys blanked and sockets blocked.
        rail_a_out = self._run_rest_backend_leg(
            "leg_rail_a_cassette",
            rail_mode="a",
            eval_dir=eval_pass,
            transport=_SpyReplayTransport(),
        )
        self.assertEqual(rail_a_out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(rail_a_out["verify"]["status"], "VERIFIED")
        self.assertEqual(rail_a_out["socket_attempts"], 0)
        self.assertEqual(rail_a_out["doctor"]["decision_rail"]["key"], "missing")

        receipt_a = rail_a_out["receipt"]
        self.assertEqual(receipt_a["decision_rail"], {"effective": "a", "source": "workspace"})
        self.assertEqual(receipt_a["rail_fallback_reason"], "")
        self.assertEqual(set(receipt_a["rail_a_gates"]), set(V1_DECISION_POINTS))
        for dp_id in V1_DECISION_POINTS:
            self.assertEqual(receipt_a["rail_a_gates"][dp_id], GATE_STATUS_PASS, dp_id)

        decisions_a = {d["dp"]: d for d in receipt_a["decisions"]}
        self.assertTrue(decisions_a, "receipt must record decided DPs")
        for rec in receipt_a["decisions"]:
            self.assertIn(rec["dp"], V1_DECISION_POINTS)
            self.assertTrue(rec["choice"])
            self.assertIn(rec["decision_source"], VALID_RUNGS, rec)
            if rec["decision_source"] == "default":
                self.assertEqual(rec["dp"], "DP-FORM")

        # Wired rest_backend Rail A DPs must hit cassette transport and record rung `rail_a` in receipt.
        self.assertIn("DP-01", seen_dps)
        self.assertIn("DP-FORM", seen_dps)
        self.assertIn("DP-CITE", seen_dps)
        self.assertEqual(decisions_a["DP-01"]["decision_source"], "rail_a")
        self.assertEqual(decisions_a["DP-FORM"]["decision_source"], "rail_a")
        self.assertEqual(set(receipt_a["dp_verdicts"]), set(receipt_a["page_digests"]))
        self.assertIn("JEV answered", rail_a_out["report_text"])

        # Check all 10 S21.4 DPs: validate rung in receipt when wired/triggered; note upstream P08-24/25/26 wiring cleanly.
        repo = ContractRepository(ROOT)
        for dp_id in V1_DECISION_POINTS:
            load_dp_contract(repo, dp_id)
            if dp_id in decisions_a:
                self.assertIn(decisions_a[dp_id]["decision_source"], VALID_RUNGS, dp_id)
            elif dp_id in PENDING_UPSTREAM_DP_TASKS or dp_id in CONDITIONAL_REST_BACKEND_DPS:
                gate = evaluate_dp_gate(dp_id, eval_dir=eval_pass, contracts_repo=repo)
                self.assertEqual(gate["status"], GATE_STATUS_PASS, f"{dp_id} offline eval gate must pass")

        # Leg 2: Rail A off (`rail b`) with sockets blocked reaches the same page set through Rail B.
        rail_b_out = self._run_rest_backend_leg(
            "leg_rail_b_off",
            rail_mode="b",
            eval_dir=eval_pass,
            transport=None,
        )
        self.assertEqual(rail_b_out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(rail_b_out["verify"]["status"], "VERIFIED")
        self.assertEqual(rail_b_out["socket_attempts"], 0)

        receipt_b = rail_b_out["receipt"]
        self.assertEqual(receipt_b["decision_rail"], {"effective": "b", "source": "workspace"})
        self.assertEqual(receipt_b["rail_fallback_reason"], "")
        decisions_b = {d["dp"]: d for d in receipt_b["decisions"]}
        self.assertEqual(decisions_b["DP-01"]["decision_source"], "rail_b")
        self.assertIn(decisions_b["DP-FORM"]["decision_source"], {"rail_b", "deterministic", "default"})
        self.assertTrue(all(d["decision_source"] != "rail_a" for d in receipt_b["decisions"]))

        # AC3: exact page-set parity between cassette Rail A and Rail A off.
        self.assertTrue(rail_a_out["pages"])
        self.assertEqual(rail_a_out["pages"], rail_b_out["pages"])
        self.assertEqual(set(receipt_a["page_digests"]), set(receipt_b["page_digests"]))

    def test_below_threshold_dp_skips_rail_a_with_not_measured(self) -> None:
        """AC2: A DP below its S21.5 eval threshold skips Rail A without transport calls and records not_measured."""
        eval_pass = self._cls_eval_pass
        runtime_cassette_path = self._record_runtime_cassette(eval_pass)
        eval_low = _build_eval_dir(self.base, fail_dp="DP-01")

        gate_low = evaluate_dp_gate("DP-01", eval_dir=eval_low)
        self.assertEqual(gate_low["status"], GATE_STATUS_FAIL)
        self.assertEqual(gate_low["rail_a"], GATE_STATUS_UNMEASURED)
        self.assertFalse(gate_low["rail_a_allowed"])

        replay = CassetteReplayTransport(runtime_cassette_path)
        transport_dps: list[str] = []

        class _SpyTransport:
            is_cassette = True

            def __call__(self, payload: Mapping[str, Any]) -> dict[str, Any]:
                transport_dps.append(str(payload.get("dp_id") or ""))
                return replay(payload)

        out = self._run_rest_backend_leg(
            "leg_low_threshold",
            rail_mode="a",
            eval_dir=eval_low,
            transport=_SpyTransport(),
        )
        self.assertEqual(out["finalized"]["state"], "FINALIZED_DONE")
        self.assertEqual(out["verify"]["status"], "VERIFIED")
        self.assertEqual(out["socket_attempts"], 0)
        self.assertNotIn("DP-01", transport_dps, "below-threshold DP must skip Rail A transport")

        receipt = out["receipt"]
        self.assertEqual(receipt["rail_a_gates"]["DP-01"], GATE_STATUS_FAIL)
        self.assertEqual(receipt["rail_fallback_reason"], GATE_STATUS_UNMEASURED)
        dp01_rec = next(d for d in receipt["decisions"] if d["dp"] == "DP-01")
        self.assertEqual(dp01_rec["decision_source"], "rail_b")
        self.assertEqual(dp01_rec["rail_a"], GATE_STATUS_UNMEASURED)
        self.assertEqual(dp01_rec["rail_fallback_reason"], GATE_STATUS_UNMEASURED)
        self.assertIn("DP-01", out["doctor"]["jev_gates"]["failed"])

    def test_cassette_miss_fails_closed(self) -> None:
        """S21.5: CassetteReplayTransport fails closed with CassetteMissError and never invents an answer."""
        replay = CassetteReplayTransport({})
        with self.assertRaises(CassetteMissError) as ctx:
            replay({"dp_id": "DP-01", "subject": {"candidate": "rest_backend", "goal": "unknown"}})
        self.assertIn("ERR-JEV-CASSETTE-MISS", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
