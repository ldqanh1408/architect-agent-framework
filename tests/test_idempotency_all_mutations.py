"""P09-06: Idempotency of all mutating MCP tools and CLI commands (SPEC_12 S12.1 #7)."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError, StateCorruptError
from architect_framework.interfaces.bootstrap import run_key_store_for
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, materialize as corpus_materialize
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic
from tests.interaction_support import raise_for
from tests.test_run_recovery import cli_json

REPO_ROOT = Path(__file__).resolve().parents[1]


def _snapshot(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if "/__pycache__/" in rel or rel.endswith(".pyc"):
            continue
        out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def _minimal_project(root: Path) -> Path:
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "orders.md").write_text(
        "# Orders Service\n\n## API\n- POST /orders creates an order\n- GET /orders/{id} fetches an order\n",
        encoding="utf-8",
    )
    return root


def _leased_wave_server(ws: Path, job_id: str = "wave:batch_1", target: str = "architecture/overview.md") -> tuple[ArchitectMcpServer, dict[str, Any]]:
    _minimal_project(ws)
    server = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts")
    safe = job_id.replace(":", "_")
    lease = server.run_service.lease_for_job(
        {
            "job_id": job_id,
            "kind": "wave",
            "target_agent": "system-architect-agent",
            "write_scopes": [target, layout_for(ws).rel("job_file", name=safe)],
            "target_paths": [target],
        }
    )
    return server, lease


def _prepare_stage4_ready_workspace(dest: Path) -> ArchitectMcpServer:
    """Build a verified Stage 4 workspace (critic PASS) directly at ``dest`` so its run key matches."""
    dest.mkdir(parents=True, exist_ok=True)
    KeyProvider.install(run_key_store_for(dest).durable_run_key())
    server = ArchitectMcpServer(dest, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
    materialize_valid_pipeline_evidence(
        dest,
        contracts_repo=server.contracts_repo,
        jev_gateway=server.jev_gateway,
        frame_catalog=server.frame_catalog,
        asset_resolver=server.asset_resolver,
        run_id="run-idem-stage4",
    )
    for state in (
        "STAGE0_PROBING",
        "STAGE1_HARVESTING",
        "STAGE2_TREE_PROPOSED",
        "STAGE2_AWAITING_TREE_APPROVAL",
    ):
        server.fsm.transition_to(state, "advance to approval", expected_version=server.fsm.state_version)
    server.architect_ask_user(request_id=raise_for(server, "approve_tree")["request_id"], option_id="approve")
    server.architect_run_step()
    pass_critic(dest, server.contracts_repo)
    return server


class TestMcpSchemaAndMutationCoverage(unittest.TestCase):
    """AC1: Every mutating MCP tool enumerated from the MCP schema supports idempotency_key."""

    EXERCISED_MUTATING_TOOLS = frozenset(
        {
            "architect_run_start",
            "architect_run_step",
            "architect_job_complete",
            "architect_ask_user",
            "architect_run_finalize",
            "architect_runs_control",
        }
    )

    def test_every_mutating_mcp_tool_exposes_idempotency_key_in_schema(self) -> None:
        table = ArchitectMcpServer.tool_table()
        mutating = {name for name, spec in table.items() if spec["capability"] != "read"}
        self.assertEqual(mutating, self.EXERCISED_MUTATING_TOOLS)
        with tempfile.TemporaryDirectory(prefix="aaf-idem-schema-") as tmp:
            server = ArchitectMcpServer(Path(tmp), contracts_dir=REPO_ROOT / "contracts")
            listed = {tool["name"]: tool for tool in server.list_tools()}
        for name in sorted(mutating):
            props = listed[name]["inputSchema"]["properties"]
            self.assertIn("idempotency_key", props, f"mutating tool {name} missing idempotency_key in MCP schema")
            self.assertEqual(props["idempotency_key"].get("type"), "string", name)
            self.assertTrue(props["idempotency_key"].get("description"), f"{name} missing idempotency_key description")


class TestMcpMutationIdempotency(unittest.TestCase):
    """AC1/AC2: Replay returns first result with zero extra writes; conflict raises ERR-IDEMPOTENCY-CONFLICT."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-idem-mcp-")
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"DSH_SESSION_ID": "aaf-test-session"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ws = Path(self._tmp.name)

    def test_architect_run_start_replay_conflict_and_restart_persistence(self) -> None:
        _minimal_project(self.ws)
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        first = server.architect_run_start(goal="document orders", profile="minimal", idempotency_key="start-k1")
        self.assertEqual(first["status"], "STARTED")
        snap_after_first = _snapshot(self.ws)

        # Retry on same server returns exact first result and performs zero writes.
        retry = server.architect_run_start(goal="document orders", profile="minimal", idempotency_key="start-k1")
        self.assertEqual(retry, first)
        self.assertEqual(_snapshot(self.ws), snap_after_first)

        # Retry after process restart (fresh server instance) still returns exact first result.
        restarted = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        retry_restarted = restarted.architect_run_start(goal="document orders", profile="minimal", idempotency_key="start-k1")
        self.assertEqual(retry_restarted, first)
        self.assertEqual(_snapshot(self.ws), snap_after_first)

        # Same key + different payload -> ERR-IDEMPOTENCY-CONFLICT, zero writes.
        with self.assertRaises(SecurityError) as ctx:
            restarted.architect_run_start(goal="different goal", profile="minimal", idempotency_key="start-k1")
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(self.ws), snap_after_first)

    def test_architect_run_step_replay_and_conflict(self) -> None:
        _minimal_project(self.ws)
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        server.architect_run_start(goal="document orders", profile="minimal")
        first = server.architect_run_step(rerun=False, idempotency_key="step-k1")
        snap_after_first = _snapshot(self.ws)
        version_after_first = server.fsm.state_version

        retry = server.architect_run_step(rerun=False, idempotency_key="step-k1")
        self.assertEqual(retry, first)
        self.assertEqual(server.fsm.state_version, version_after_first)
        self.assertEqual(_snapshot(self.ws), snap_after_first)

        with self.assertRaises(SecurityError) as ctx:
            server.architect_run_step(rerun=True, idempotency_key="step-k1")
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(self.ws), snap_after_first)

    def test_architect_job_complete_replay_and_conflict(self) -> None:
        server, lease = _leased_wave_server(self.ws)
        page_v1 = {"architecture/overview.md": "# Overview\n\nVersion 1.\n"}
        first = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages=page_v1,
            lease_token=lease,
            idempotency_key="job-k1",
        )
        self.assertEqual(first["status"], "ACCEPTED")
        snap_after_first = _snapshot(self.ws)

        retry = server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages=page_v1,
            lease_token=lease,
            idempotency_key="job-k1",
        )
        self.assertEqual(retry, first)
        self.assertEqual(_snapshot(self.ws), snap_after_first)

        with self.assertRaises(SecurityError) as ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Overview\n\nVersion 2.\n"},
                lease_token=lease,
                idempotency_key="job-k1",
            )
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(self.ws), snap_after_first)

        with self.assertRaises(SchemaError) as bad_ctx:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages=page_v1,
                lease_token=lease,
                idempotency_key="   ",
            )
        self.assertEqual(bad_ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
        self.assertEqual(_snapshot(self.ws), snap_after_first)

    def test_architect_ask_user_replay_and_conflict_same_and_other_request(self) -> None:
        project = corpus_materialize(next(p for p in load_corpus() if p.id == "data_pipeline"), self.ws / "dp")
        server = ArchitectMcpServer(project, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        started = server.architect_run_start(goal="document the service")
        req1 = started["action"]["question"]
        opt1 = req1["options"][0]["option_id"]
        other_opt = req1["options"][-1]["option_id"] if len(req1["options"]) > 1 else "none-of-these"

        first = server.architect_ask_user(request_id=req1["request_id"], option_id=opt1, idempotency_key="ask-k1")
        self.assertEqual(first["status"], "ANSWER_RECORDED")
        self.assertFalse(first["replayed"])
        snap_after_first = _snapshot(project)

        retry = server.architect_ask_user(request_id=req1["request_id"], option_id=opt1, idempotency_key="ask-k1")
        self.assertTrue(retry["replayed"])
        self.assertEqual(retry["answer"], first["answer"])
        self.assertEqual(retry["state"], first["state"])
        self.assertEqual(_snapshot(project), snap_after_first)

        # Same key + different option on same request -> ERR-IDEMPOTENCY-CONFLICT, zero writes.
        with self.assertRaises(SecurityError) as ctx_same:
            server.architect_ask_user(request_id=req1["request_id"], option_id=other_opt, idempotency_key="ask-k1")
        self.assertEqual(ctx_same.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(project), snap_after_first)

        # Same key reused on the NEXT open request (different request_id) -> ERR-IDEMPOTENCY-CONFLICT, zero writes.
        req2 = first["action"]["question"]
        self.assertNotEqual(req2["request_id"], req1["request_id"])
        with self.assertRaises(SecurityError) as ctx_other:
            server.architect_ask_user(request_id=req2["request_id"], text="orders", idempotency_key="ask-k1")
        self.assertEqual(ctx_other.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(project), snap_after_first)

    def test_architect_runs_control_replay_and_conflict(self) -> None:
        _minimal_project(self.ws)
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        server.architect_run_start(goal="document orders", profile="minimal")

        first = server.architect_runs_control(action="stop", idempotency_key="ctrl-k1")
        self.assertEqual((first["status"], first["control_action"], first["state"]), ("SUCCESS", "stop", "STOPPED_BY_USER"))
        snap_after_first = _snapshot(self.ws)

        # Retry stop with same idempotency_key returns first result cleanly (does not fail on STOPPED_BY_USER).
        retry = server.architect_runs_control(action="stop", idempotency_key="ctrl-k1")
        self.assertEqual(retry, first)
        self.assertEqual(_snapshot(self.ws), snap_after_first)

        # Same key + different action -> ERR-IDEMPOTENCY-CONFLICT, state stays STOPPED_BY_USER.
        with self.assertRaises(SecurityError) as ctx:
            server.architect_runs_control(action="resume", idempotency_key="ctrl-k1")
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(server.fsm.current_state, "STOPPED_BY_USER")
        self.assertEqual(_snapshot(self.ws), snap_after_first)

    def test_architect_run_finalize_replay_conflict_and_natural_key(self) -> None:
        ws = self.ws / "fin"
        server = _prepare_stage4_ready_workspace(ws)

        first = server.architect_run_finalize(idempotency_key="fin-k1")
        self.assertEqual(first["status"], "FINALIZED")
        snap_after_first = _snapshot(ws)

        retry = server.architect_run_finalize(idempotency_key="fin-k1")
        self.assertEqual(retry, first)
        self.assertEqual(_snapshot(ws), snap_after_first)

        # Restarted server (fresh FSM instance with run_id not yet cached in memory) also replays cleanly.
        restarted = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        self.assertEqual(restarted.architect_run_finalize(idempotency_key="fin-k1"), first)
        self.assertEqual(_snapshot(ws), snap_after_first)

        # Natural key retry (omitted idempotency_key) also returns the same verified receipt.
        natural = server.architect_run_finalize()
        self.assertEqual(natural["receipt_id"], first["receipt_id"])
        self.assertEqual(natural["seal_signature"], first["seal_signature"])

        # Modifying an authored page changes the finalize payload digest -> ERR-IDEMPOTENCY-CONFLICT.
        any_page = sorted((ws / "architecture").rglob("*.md"))[0]
        any_page.write_text(any_page.read_text(encoding="utf-8") + "\n<!-- modified -->\n", encoding="utf-8")
        snap_before_conflict = _snapshot(ws)
        with self.assertRaises(SecurityError) as ctx:
            server.architect_run_finalize(idempotency_key="fin-k1")
        self.assertEqual(ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")
        self.assertEqual(_snapshot(ws), snap_before_conflict)


class TestIdempotencyTypedErrors(unittest.TestCase):
    """AC2: Conflicts, cross-op reuse, invalid keys, corrupt receipts, and authz fail closed with typed errors."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-idem-err-")
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"DSH_SESSION_ID": "aaf-test-session"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ws = _minimal_project(Path(self._tmp.name))

    def test_cross_operation_key_reuse_raises_idempotency_conflict(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        server.architect_run_start(goal="document orders", profile="minimal", idempotency_key="shared-key")
        snap = _snapshot(self.ws)

        with self.assertRaises(SecurityError) as step_ctx:
            server.architect_run_step(idempotency_key="shared-key")
        self.assertEqual(step_ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")

        with self.assertRaises(SecurityError) as ctrl_ctx:
            server.architect_runs_control(action="stop", idempotency_key="shared-key")
        self.assertEqual(ctrl_ctx.exception.code, "ERR-IDEMPOTENCY-CONFLICT")

        self.assertEqual(_snapshot(self.ws), snap)

    def test_job_complete_key_reused_in_other_mutation_raises_conflict_and_vice_versa(self) -> None:
        server, lease = _leased_wave_server(self.ws)
        server.architect_job_complete(
            job_id="wave:batch_1",
            agent_id="system-architect-agent",
            pages={"architecture/overview.md": "# Overview\n\nBody.\n"},
            lease_token=lease,
            idempotency_key="cross-job-k1",
        )
        with self.assertRaises(SecurityError) as ctx1:
            server.architect_runs_control(action="repair", idempotency_key="cross-job-k1")
        self.assertEqual(ctx1.exception.code, "ERR-IDEMPOTENCY-CONFLICT")

        server.architect_runs_control(action="repair", idempotency_key="cross-ctrl-k2")
        with self.assertRaises(SecurityError) as ctx2:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id="system-architect-agent",
                pages={"architecture/overview.md": "# Overview\n\nBody.\n"},
                lease_token=lease,
                idempotency_key="cross-ctrl-k2",
            )
        self.assertEqual(ctx2.exception.code, "ERR-IDEMPOTENCY-CONFLICT")

    def test_jsonrpc_tools_call_returns_typed_error_on_conflict(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        ok_resp = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "architect_run_start",
                    "arguments": {"goal": "g1", "profile": "minimal", "idempotency_key": "rpc-k1"},
                },
            }
        )
        assert ok_resp is not None
        self.assertFalse(ok_resp["result"]["isError"])

        err_resp = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "architect_run_start",
                    "arguments": {"goal": "g2", "profile": "minimal", "idempotency_key": "rpc-k1"},
                },
            }
        )
        assert err_resp is not None
        self.assertTrue(err_resp["result"]["isError"])
        self.assertEqual(err_resp["result"]["structuredContent"]["code"], "ERR-IDEMPOTENCY-CONFLICT")

    def test_invalid_idempotency_key_raises_typed_schema_error(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        for bad_key in ("   ", "\t\n", "bad\x00key", 12345):
            with self.assertRaises(SchemaError) as ctx:
                server.architect_run_start(goal="g1", idempotency_key=bad_key)  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_corrupt_idempotency_receipt_raises_state_corrupt_error(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        server.architect_run_start(goal="g1", profile="minimal", idempotency_key="corrupt-k1")
        receipts = list(layout_for(self.ws).path("receipts_dir").glob("idem-*.json"))
        self.assertEqual(len(receipts), 1)
        receipts[0].write_text("{truncated json", encoding="utf-8")

        with self.assertRaises(StateCorruptError) as ctx:
            server.architect_run_start(goal="g1", profile="minimal", idempotency_key="corrupt-k1")
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

    def test_unauthorized_caller_cannot_replay_or_probe_idempotency_keys(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        server.architect_run_start(goal="g1", profile="minimal", idempotency_key="auth-k1")
        server.set_role("user")
        with self.assertRaises(SecurityError) as ctx:
            server.architect_run_start(goal="g1", profile="minimal", idempotency_key="auth-k1")
        self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_unknown_control_action_still_fails_with_typed_error(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts", reviewer_rail=False)
        with self.assertRaises(PipelineError) as ctx:
            server.architect_runs_control(action="explode", idempotency_key="ctrl-bad")
        self.assertEqual(ctx.exception.code, "ERR-CONTROL-ACTION-UNKNOWN")


class TestCliMutationIdempotency(unittest.TestCase):
    """AC1/AC2: Mutating CLI verbs support --idempotency-key replay and typed ERR-IDEMPOTENCY-CONFLICT."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-idem-cli-")
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"DSH_SESSION_ID": "aaf-test-session"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ws = Path(self._tmp.name)

    def test_cli_start_step_control_change_repair_snapshot_idempotency(self) -> None:
        ws = _minimal_project(self.ws / "proj")

        # 1. start: replay + conflict
        rc1, out1 = cli_json("--workspace", str(ws), "start", "--goal", "g1", "--profile", "minimal", "--idempotency-key", "cli-start-1")
        self.assertEqual(rc1, 0)
        rc2, out2 = cli_json("--workspace", str(ws), "start", "--goal", "g1", "--profile", "minimal", "--idempotency-key", "cli-start-1")
        self.assertEqual(rc2, 0)
        self.assertEqual(out2["status"], out1["status"])
        self.assertEqual(out2["state"], out1["state"])
        rc_bad, err_bad = cli_json("--workspace", str(ws), "start", "--goal", "g2", "--profile", "minimal", "--idempotency-key", "cli-start-1")
        self.assertEqual(rc_bad, 1)
        self.assertEqual(err_bad["code"], "ERR-IDEMPOTENCY-CONFLICT")

        # 2. step: replay + conflict
        rc_s1, s1 = cli_json("--workspace", str(ws), "step", "--idempotency-key", "cli-step-1")
        self.assertEqual(rc_s1, 0)
        rc_s2, s2 = cli_json("--workspace", str(ws), "step", "--idempotency-key", "cli-step-1")
        self.assertEqual(rc_s2, 0)
        self.assertEqual(s2["state"], s1["state"])
        rc_sbad, sbad = cli_json("--workspace", str(ws), "step", "--rerun", "--idempotency-key", "cli-step-1")
        self.assertEqual(rc_sbad, 1)
        self.assertEqual(sbad["code"], "ERR-IDEMPOTENCY-CONFLICT")

        # 3. control: replay + conflict
        rc_c1, c1 = cli_json("--workspace", str(ws), "control", "stop", "--idempotency-key", "cli-ctrl-1")
        self.assertEqual(rc_c1, 0)
        rc_c2, c2 = cli_json("--workspace", str(ws), "control", "stop", "--idempotency-key", "cli-ctrl-1")
        self.assertEqual(rc_c2, 0)
        self.assertEqual(c2["state"], c1["state"])
        rc_cbad, cbad = cli_json("--workspace", str(ws), "control", "resume", "--idempotency-key", "cli-ctrl-1")
        self.assertEqual(rc_cbad, 1)
        self.assertEqual(cbad["code"], "ERR-IDEMPOTENCY-CONFLICT")

        # 4. change: replay + conflict
        rc_ch1, ch1 = cli_json("--workspace", str(ws), "change", "detect", "--idempotency-key", "cli-chg-1")
        self.assertEqual(rc_ch1, 0)
        rc_ch2, ch2 = cli_json("--workspace", str(ws), "change", "detect", "--idempotency-key", "cli-chg-1")
        self.assertEqual(rc_ch2, 0)
        self.assertEqual((ch2["control_action"], ch2["action"]), (ch1["control_action"], ch1["action"]))
        rc_chbad, chbad = cli_json("--workspace", str(ws), "change", "reopen", "--idempotency-key", "cli-chg-1")
        self.assertEqual(rc_chbad, 1)
        self.assertEqual(chbad["code"], "ERR-IDEMPOTENCY-CONFLICT")

        # 5. repair: replay + conflict (cross-key reuse from cli-start-1)
        rc_r1, r1 = cli_json("--workspace", str(ws), "repair", "--idempotency-key", "cli-rep-1")
        self.assertEqual(rc_r1, 0)
        rc_r2, r2 = cli_json("--workspace", str(ws), "repair", "--idempotency-key", "cli-rep-1")
        self.assertEqual(rc_r2, 0)
        self.assertEqual(r2, r1)
        rc_rbad, rbad = cli_json("--workspace", str(ws), "repair", "--idempotency-key", "cli-start-1")
        self.assertEqual(rc_rbad, 1)
        self.assertEqual(rbad["code"], "ERR-IDEMPOTENCY-CONFLICT")

        # 6. snapshot export: retry with same --out & key succeeds; different --out with same key -> conflict
        snap_dir_a = self.ws / "snap_a"
        snap_dir_b = self.ws / "snap_b"
        rc_e1, e1 = cli_json("--workspace", str(ws), "snapshot", "export", "--out", str(snap_dir_a), "--idempotency-key", "cli-snap-1")
        self.assertEqual(rc_e1, 0)
        rc_e2, e2 = cli_json("--workspace", str(ws), "snapshot", "export", "--out", str(snap_dir_a), "--idempotency-key", "cli-snap-1")
        self.assertEqual(rc_e2, 0)
        self.assertEqual(e2, e1)
        rc_ebad, ebad = cli_json("--workspace", str(ws), "snapshot", "export", "--out", str(snap_dir_b), "--idempotency-key", "cli-snap-1")
        self.assertEqual(rc_ebad, 1)
        self.assertEqual(ebad["code"], "ERR-IDEMPOTENCY-CONFLICT")

    def test_cli_ask_user_and_finalize_idempotency(self) -> None:
        # ask-user: replay + conflict
        dp = corpus_materialize(next(p for p in load_corpus() if p.id == "data_pipeline"), self.ws / "dp")
        _, begun = cli_json("--workspace", str(dp), "start", "--goal", "document the service")
        req = begun["action"]["question"]
        opt1 = req["options"][0]["option_id"]
        opt2 = req["options"][-1]["option_id"] if len(req["options"]) > 1 else "none-of-these"
        rc_a1, a1 = cli_json(
            "--workspace", str(dp), "ask-user", "--request-id", req["request_id"], "--option", opt1, "--idempotency-key", "cli-ask-1"
        )
        self.assertEqual(rc_a1, 0)
        rc_a2, a2 = cli_json(
            "--workspace", str(dp), "ask-user", "--request-id", req["request_id"], "--option", opt1, "--idempotency-key", "cli-ask-1"
        )
        self.assertEqual(rc_a2, 0)
        self.assertEqual(a2["answer"], a1["answer"])
        rc_abad, abad = cli_json(
            "--workspace", str(dp), "ask-user", "--request-id", req["request_id"], "--option", opt2, "--idempotency-key", "cli-ask-1"
        )
        self.assertEqual(rc_abad, 1)
        self.assertEqual(abad["code"], "ERR-IDEMPOTENCY-CONFLICT")

        # finalize: replay + conflict
        fin_ws = self.ws / "fin_cli"
        _prepare_stage4_ready_workspace(fin_ws)
        rc_f1, f1 = cli_json("--workspace", str(fin_ws), "finalize", "--idempotency-key", "cli-fin-1")
        self.assertEqual(rc_f1, 0)
        rc_f2, f2 = cli_json("--workspace", str(fin_ws), "finalize", "--idempotency-key", "cli-fin-1")
        self.assertEqual(rc_f2, 0)
        self.assertEqual(f2["receipt_id"], f1["receipt_id"])
        rc_fbad, fbad = cli_json("--workspace", str(fin_ws), "control", "stop", "--idempotency-key", "cli-fin-1")
        self.assertEqual(rc_fbad, 1)
        self.assertEqual(fbad["code"], "ERR-IDEMPOTENCY-CONFLICT")


if __name__ == "__main__":
    unittest.main()
