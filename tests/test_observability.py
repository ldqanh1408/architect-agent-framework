"""Observability tests for SPEC_12 S12.1 #13 and P12-03.

Verifies run and job trace_id propagation across state, events, jobs, and logs,
catalog error codes everywhere, secret redaction in logs/events, and observe exposure.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ERROR_CATALOG = yaml.safe_load((ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]
SURFACE_SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
JOURNAL_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/journal_event", "$defs": SURFACE_SCHEMA["$defs"]}
)
JOB_RECORD_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": "#/$defs/job_record", "$defs": SURFACE_SCHEMA["$defs"]}
)


def _snapshot_tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _make_sample_project(ws: Path, text: str) -> Path:
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    doc = ws / "docs" / "orders.md"
    doc.write_text(text, encoding="utf-8")
    return ws


@pytest.fixture(scope="module")
def started_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    ws = _make_sample_project(
        tmp_path_factory.mktemp("obs_started"),
        "# Orders Service\nOrders API creates, cancels, and settles customer orders with durable audit logs.\n",
    )
    server = ArchitectMcpServer(ws, harness="claude")
    started = server.architect_run_start(goal="Document orders architecture", profile="standard")
    assert started["status"] == "STARTED", started
    return ws


@pytest.fixture(scope="module")
def blocked_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from tests.e2e.host_driver import HostDriver
    from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
    from tests.e2e.test_gj4_interrupt_and_resume import ANSWERS

    ws = _make_sample_project(tmp_path_factory.mktemp("obs_blocked"), "Notes for later: lunch is at noon.\n")
    driver = HostDriver(ws, workers=WORKERS, answers={**ANSWERS, "UNK-STAGE0-STRUCTURE": "single notes document"})
    driver.drive(goal="Document notes", max_steps=14, stop_states=("BLOCKED_NEEDS_HUMAN", "STAGE4_VERIFICATION_AND_JEV"))
    assert driver.call("architect_runs_observe")["current_state"] == "BLOCKED_NEEDS_HUMAN"
    return ws


def test_run_trace_id_persists_across_state_index_and_events(started_template: Path, tmp_path: Path) -> None:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    ws = shutil.copytree(started_template, tmp_path / "proj")
    state_doc = json.loads((ws / ".aaf" / "pipeline-state.json").read_text(encoding="utf-8"))
    run_id = state_doc["run_id"]
    run_trace_id = state_doc.get("trace_id")
    assert isinstance(run_trace_id, str) and run_trace_id.startswith("tr-"), state_doc

    index_doc = json.loads((ws / ".aaf" / "runs" / "index.json").read_text(encoding="utf-8"))
    entry = next(r for r in index_doc["runs"] if r["run_id"] == run_id)
    assert entry.get("trace_id") == run_trace_id, entry

    events = _read_jsonl(ws / ".aaf" / "events.jsonl")
    assert len(events) >= 2
    for ev in events:
        JOURNAL_VALIDATOR.validate(ev)
        if ev.get("event") in ("job_dispatched", "job_completed"):
            assert ev.get("run_trace_id") == run_trace_id, ev
            assert isinstance(ev.get("trace_id"), str) and ev["trace_id"].startswith("tr-"), ev
        else:
            assert ev.get("trace_id") == run_trace_id, ev

    traces = _read_jsonl(ws / ".aaf" / "decision-traces.jsonl")
    telemetry = _read_jsonl(ws / ".aaf" / "jev-telemetry.jsonl")
    assert traces and all(row.get("trace_id") == run_trace_id and row.get("run_id") == run_id for row in traces)
    assert telemetry and all(row.get("trace_id") == run_trace_id and row.get("run_id") == run_id for row in telemetry)

    # A second process/server instance must preserve the exact same trace_id across steps.
    server2 = ArchitectMcpServer(ws)
    assert server2.fsm.ensure_trace_id() == run_trace_id


def test_job_trace_id_per_job_in_records_and_events(started_template: Path, tmp_path: Path) -> None:
    from architect_framework.application.stages.stage3_envelope import build_job_record
    from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    ws = shutil.copytree(started_template, tmp_path / "jobs_ws")
    server = ArchitectMcpServer(ws)
    run_id = server.fsm.ensure_run_id()
    run_trace_id = server.fsm.ensure_trace_id()

    # Non-wave authoring job leased and completed through RunService + architect_job_complete
    job_spec = {
        "job_id": "custom:doc",
        "kind": "wave",
        "stage": "stage3",
        "target_agent": "system-architect-agent",
        "target_paths": ["architecture/orders.md"],
        "write_scopes": ["architecture/orders.md", ".aaf/jobs/custom_doc.json"],
    }
    lease = server.run_service.lease_for_job(job_spec)
    assert lease["run_id"] == run_id
    custom_record = json.loads((ws / ".aaf" / "jobs" / "custom_doc.json").read_text(encoding="utf-8"))
    JOB_RECORD_VALIDATOR.validate(custom_record)
    custom_trace = custom_record.get("trace_id")
    assert isinstance(custom_trace, str) and custom_trace.startswith("tr-"), custom_record
    assert custom_trace != run_trace_id
    assert custom_record.get("run_trace_id") == run_trace_id

    # Wave jobs prepared through Stage3WaveAuthoringService
    wave_svc = Stage3WaveAuthoringService(
        ws,
        lease_mgr=server.lease_manager,
        contracts_repo=server.contracts_repo,
        asset_resolver=server.asset_resolver,
        frame_catalog=server.frame_catalog,
        harness_id="dsh",
    )
    node_a = {"path": "architecture/index.md", "owner_skill": "system-architect-agent", "page_class": "overview", "source": "skeleton"}
    node_b = {"path": "architecture/00-plan/source-manifest.md", "owner_skill": "system-architect-agent", "page_class": "governance_record", "source": "skeleton"}
    wave_jobs = wave_svc.prepare_wave(run_id, "w1", [node_a, node_b])
    assert len(wave_jobs) == 2
    wave_traces: list[str] = []
    for wjob in wave_jobs:
        env_doc = json.loads((ws / ".aaf" / "jobs" / wjob.job_id / "job_envelope.json").read_text(encoding="utf-8"))
        task_doc = json.loads((ws / ".aaf" / "jobs" / wjob.job_id / "task_envelope.json").read_text(encoding="utf-8"))
        assert isinstance(env_doc.get("trace_id"), str) and env_doc["trace_id"].startswith("tr-")
        assert env_doc.get("run_trace_id") == run_trace_id
        assert task_doc.get("trace_id") == env_doc["trace_id"]
        assert task_doc.get("run_trace_id") == run_trace_id
        wave_traces.append(env_doc["trace_id"])

        rec = build_job_record(
            ws,
            job={
                "job_id": wjob.job_id,
                "kind": "wave",
                "stage": "stage3",
                "target_agent": wjob.agent_id,
                "target_paths": [wjob.target_path],
                "write_scopes": wjob.write_scopes,
                "trace_id": env_doc["trace_id"],
            },
            run_id=run_id,
            attempt=1,
            lease={"token_id": "tok-1", "issued_at": 1.0, "expires_at": 2.0},
        )
        JOB_RECORD_VALIDATOR.validate(rec)
        assert rec["trace_id"] == env_doc["trace_id"]
        assert rec["run_trace_id"] == run_trace_id

    assert len(set(wave_traces) | {custom_trace, run_trace_id}) == 4

    # Complete the leased custom job and verify job_dispatched and job_completed events carry its trace_id.
    server.set_role("subagent")
    completed = server.architect_job_complete(
        job_id="custom:doc",
        agent_id="system-architect-agent",
        pages={"architecture/orders.md": "# Orders\n\nOrders architecture.\n"},
        lease_token=lease,
        idempotency_key="idem-custom-trace-1",
    )
    assert completed["status"] == "ACCEPTED"
    events = _read_jsonl(ws / ".aaf" / "events.jsonl")
    dispatched = [e for e in events if e.get("event") == "job_dispatched" and e.get("job_id") == "custom:doc"]
    finished = [e for e in events if e.get("event") == "job_completed" and e.get("job_id") == "custom:doc"]
    assert dispatched and dispatched[-1].get("trace_id") == custom_trace
    assert dispatched[-1].get("run_trace_id") == run_trace_id
    assert finished and finished[-1].get("trace_id") == custom_trace
    assert finished[-1].get("run_trace_id") == run_trace_id
    for ev in dispatched + finished:
        JOURNAL_VALIDATOR.validate(ev)


def test_journey_log_errors_carry_catalog_code_and_trace_id(
    blocked_template: Path, tmp_path: Path, capsys: Any
) -> None:
    from architect_framework.application.observability_store import collect_journey_errors
    from architect_framework.interfaces import hook_protocol
    from architect_framework.interfaces.cli.main import main as cli_main
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    ws = shutil.copytree(blocked_template, tmp_path / "blocked_ws")
    server = ArchitectMcpServer(ws)
    blocked = server.architect_run_step()
    assert blocked.get("state") == "BLOCKED_NEEDS_HUMAN", blocked
    assert blocked.get("code") in ERROR_CATALOG, blocked

    # Hook failure/deny also lands in harness-events.jsonl with catalog code + trace_id.
    hook_out = hook_protocol.run_hook(
        "pre-tool-use",
        "claude",
        json.dumps({"tool_name": "Write", "tool_input": None, "cwd": str(ws)}),
        workspace=ws,
    )
    assert hook_out.code == 2

    # Unknown tool / skill action / CLI snapshot & verify errors must emit real catalog codes + trace_id.
    unknown_tool = server.call_tool("architect_not_a_real_tool", {})
    assert unknown_tool["status"] == "ERROR"
    assert unknown_tool["code"] in ERROR_CATALOG, unknown_tool
    assert isinstance(unknown_tool.get("trace_id"), str) and unknown_tool["trace_id"].startswith("tr-")

    bad_skill_resp = server.handle_message(
        {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": "architect_skill", "arguments": {"action": "bogus"}}}
    )
    assert bad_skill_resp is not None
    bad_skill = bad_skill_resp["result"]["structuredContent"]
    assert bad_skill.get("code") in ERROR_CATALOG, bad_skill
    assert isinstance(bad_skill.get("trace_id"), str) and bad_skill["trace_id"].startswith("tr-")

    # AC1 check: EVERY error in the journey log carries a catalog code and trace_id.
    journey_errors = collect_journey_errors(ws)
    assert journey_errors, "expected at least one recorded journey error"
    for entry in journey_errors:
        assert entry.get("code") in ERROR_CATALOG, entry
        assert isinstance(entry.get("trace_id"), str) and entry["trace_id"].startswith("tr-"), entry

    events = _read_jsonl(ws / ".aaf" / "events.jsonl")
    error_events = [
        ev
        for ev in events
        if ev.get("to") == "BLOCKED_NEEDS_HUMAN"
        or ev.get("outcome") == "BLOCKED"
        or ev.get("fsm_event") == "BLOCKED"
        or ev.get("status") in ("BLOCKED", "ERROR", "FAILED")
        or ev.get("code")
    ]
    assert error_events, "expected blocked/error entries in events.jsonl"
    for ev in error_events:
        assert ev.get("code") in ERROR_CATALOG, ev
        assert isinstance(ev.get("trace_id"), str) and ev["trace_id"].startswith("tr-"), ev

    # Verify CLI error paths carry catalog codes too.
    capsys.readouterr()
    assert cli_main(["--workspace", str(tmp_path), "snapshot"]) == 2
    snap_err = json.loads(capsys.readouterr().out)
    assert snap_err.get("code") in ERROR_CATALOG
    assert cli_main(["--workspace", str(tmp_path), "verify", str(tmp_path / "does-not-exist")]) == 2
    ver_err = json.loads(capsys.readouterr().out)
    assert ver_err.get("code") in ERROR_CATALOG


def test_logs_and_events_redact_credentials(started_template: Path, tmp_path: Path, caplog: Any) -> None:
    from architect_framework.application.observability import REDACTION_MARKER, emit_structured_log
    from architect_framework.application.run_identity import RunJournal
    from architect_framework.interfaces import hook_protocol
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    fake_aws = "AKIA" + "Z" * 16
    fake_ant = "sk-ant-" + "k" * 24
    fake_gcp = "AIza" + "G" * 35

    ws = shutil.copytree(started_template, tmp_path / "redact_ws")
    server = ArchitectMcpServer(ws)
    run_id = server.fsm.ensure_run_id()
    run_trace_id = server.fsm.ensure_trace_id()

    with caplog.at_level(logging.WARNING, logger="architect_framework"):
        log = logging.getLogger("architect_framework.test_obs")
        log.warning("Leaked arg key=%s", fake_aws)
        emit_structured_log(
            log,
            logging.ERROR,
            "tool_error",
            run_id=run_id,
            trace_id=run_trace_id,
            job_id="wave--w1--job-00",
            code="ERR-STAGE-PRECONDITION-FAILED",
            message=f"failure carrying {fake_ant}",
        )

    assert fake_aws not in caplog.text
    assert fake_ant not in caplog.text
    assert REDACTION_MARKER in caplog.text
    matching = [r for r in caplog.records if getattr(r, "error_code", None) == "ERR-STAGE-PRECONDITION-FAILED"]
    assert matching and getattr(matching[0], "trace_id", None) == run_trace_id
    assert getattr(matching[0], "job_id", None) == "wave--w1--job-00"

    # Journal & blocked result must redact credentials too.
    journal = RunJournal.for_workspace(ws)
    ev = journal.append("control", run_id, action="error", code="ERR-STAGE-PRECONDITION-FAILED", reason=f"bad {fake_gcp}")
    assert fake_gcp not in json.dumps(ev)
    assert REDACTION_MARKER in ev["reason"]
    assert ev["trace_id"] == run_trace_id

    blocked = server.run_service.blocked_result(
        reason=f"blocked because {fake_aws}",
        code="ERR-STAGE-EVIDENCE-BLOCKED",
        stage="stage1",
    )
    assert fake_aws not in json.dumps(blocked)

    # Hook journal must redact credentials as well (denied worker write hits _journal).
    hook_res = hook_protocol.run_hook(
        "pre-tool-use",
        "claude",
        json.dumps(
            {
                "tool_name": "Write",
                "tool_input": {"file_path": f".aaf/{fake_aws}.json"},
                "session_id": f"sess-{fake_aws}",
                "job_id": "job-redact-1",
                "cwd": str(ws),
            }
        ),
        workspace=ws,
    )
    assert hook_res.code == 2
    raw_events = (ws / ".aaf" / "events.jsonl").read_text(encoding="utf-8")
    raw_hooks = (ws / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8")
    assert REDACTION_MARKER in raw_hooks
    assert fake_aws not in raw_events and fake_gcp not in raw_events
    assert fake_aws not in raw_hooks

    observed = server.architect_runs_observe()
    observed_json = json.dumps(observed)
    assert fake_aws not in observed_json and fake_gcp not in observed_json and fake_ant not in observed_json


def test_observe_exposes_trace_ids_errors_and_codes_without_mutating_state(
    blocked_template: Path, tmp_path: Path, capsys: Any
) -> None:
    from architect_framework.interfaces.cli.main import main as cli_main
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    fresh_ws = _make_sample_project(tmp_path / "fresh_ws", "# Fresh\nFresh doc.\n")
    fresh_server = ArchitectMcpServer(fresh_ws)
    before_fresh = _snapshot_tree(fresh_ws)
    fresh_obs = fresh_server.architect_runs_observe()
    assert fresh_obs["current_state"] == "UNINITIALIZED"
    assert _snapshot_tree(fresh_ws) == before_fresh

    ws = shutil.copytree(blocked_template, tmp_path / "obs_ws")
    server = ArchitectMcpServer(ws)
    server.run_service.lease_for_job(
        {
            "job_id": "audit:harvest",
            "kind": "audit",
            "stage": "stage1",
            "target_agent": "harvest-auditor-agent",
            "write_scopes": [".aaf/jobs/audit_harvest.json"],
        }
    )

    before_obs = _snapshot_tree(ws)
    mcp_obs = server.architect_runs_observe()
    assert _snapshot_tree(ws) == before_obs, "architect_runs_observe must be strictly read-only"

    capsys.readouterr()
    rc = cli_main(["--workspace", str(ws), "observe"])
    assert rc == 0
    cli_obs = json.loads(capsys.readouterr().out)
    assert _snapshot_tree(ws) == before_obs, "cli observe must be strictly read-only"
    assert server.with_user_view(mcp_obs) == cli_obs

    expected_run_trace = server.fsm.ensure_trace_id()
    assert mcp_obs.get("trace_id") == expected_run_trace
    assert "audit:harvest" in (mcp_obs.get("job_traces") or {})
    assert mcp_obs["job_traces"]["audit:harvest"].startswith("tr-")
    assert "ERR-STAGE-EVIDENCE-BLOCKED" in (mcp_obs.get("error_codes") or [])
    errors = mcp_obs.get("errors") or []
    assert errors
    assert all(e.get("code") in ERROR_CATALOG and str(e.get("trace_id") or "").startswith("tr-") for e in errors)
    obs_block = mcp_obs.get("observability") or {}
    assert obs_block.get("trace_id") == expected_run_trace
    assert obs_block.get("redacted") is True
    assert "audit:harvest" in (obs_block.get("job_traces") or {})
    assert "ERR-STAGE-EVIDENCE-BLOCKED" in (obs_block.get("error_codes") or [])


def test_mcp_error_wire_carries_trace_id_and_catalog_code_and_redacts_secret(
    started_template: Path, tmp_path: Path
) -> None:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    fake_tok = "ghp_" + "A" * 36
    ws = shutil.copytree(started_template, tmp_path / "wire_ws")
    server = ArchitectMcpServer(ws)
    run_trace_id = server.fsm.ensure_trace_id()

    reply = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "architect_runs_control", "arguments": {"action": f"bad-{fake_tok}"}},
        }
    )
    assert reply is not None
    res = reply["result"]
    assert res["isError"] is True
    sc = res["structuredContent"]
    assert sc["code"] == "ERR-CONTROL-ACTION-UNKNOWN"
    assert sc.get("trace_id") == run_trace_id
    assert fake_tok not in json.dumps(res)


def test_job_dispatch_and_completion_idempotent_across_reissue_and_recovery(
    started_template: Path, tmp_path: Path
) -> None:
    from architect_framework.application.observability_store import open_job_dispatches, reconcile_open_job_completions
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    ws = shutil.copytree(started_template, tmp_path / "idem_ws")
    server = ArchitectMcpServer(ws)
    run_id = server.fsm.ensure_run_id()
    run_trace_id = server.fsm.ensure_trace_id()
    job_spec = {
        "job_id": "custom:doc",
        "kind": "wave",
        "stage": "stage3",
        "target_agent": "system-architect-agent",
        "target_paths": ["architecture/orders.md"],
        "write_scopes": ["architecture/orders.md", ".aaf/jobs/custom_doc.json"],
    }

    server.run_service.lease_for_job(job_spec)
    first_rec = json.loads((ws / ".aaf" / "jobs" / "custom_doc.json").read_text(encoding="utf-8"))
    first_trace = first_rec["trace_id"]
    server.run_service.lease_for_job(job_spec)
    second_rec = json.loads((ws / ".aaf" / "jobs" / "custom_doc.json").read_text(encoding="utf-8"))
    assert second_rec["trace_id"] == first_trace

    events = _read_jsonl(ws / ".aaf" / "events.jsonl")
    dispatched = [e for e in events if e.get("event") == "job_dispatched" and e.get("job_id") == "custom:doc"]
    assert len(dispatched) == 1
    assert dispatched[0]["trace_id"] == first_trace
    assert open_job_dispatches(server.layout, run_id)["custom:doc"]["trace_id"] == first_trace

    reconcile_open_job_completions(ws, server.layout, run_id, completed_stage="stage3")
    reconcile_open_job_completions(ws, server.layout, run_id, completed_stage="stage3")
    assert "custom:doc" not in open_job_dispatches(server.layout, run_id)
    events_closed = _read_jsonl(ws / ".aaf" / "events.jsonl")
    finished = [e for e in events_closed if e.get("event") == "job_completed" and e.get("job_id") == "custom:doc"]
    assert len(finished) == 1
    assert finished[0]["trace_id"] == first_trace
    assert finished[0]["run_trace_id"] == run_trace_id
    JOURNAL_VALIDATOR.validate(finished[0])

    server.run_service.lease_for_job(job_spec)
    events_reissued = _read_jsonl(ws / ".aaf" / "events.jsonl")
    dispatched_after = [e for e in events_reissued if e.get("event") == "job_dispatched" and e.get("job_id") == "custom:doc"]
    assert len(dispatched_after) == 2
    assert "custom:doc" in open_job_dispatches(server.layout, run_id)
