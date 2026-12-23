"""P09-15: Native adapter failure tests for Python hook protocol, DSH, and Claude Code (SPEC_22 S22.8, SPEC_12 S12.1 #22)."""

from __future__ import annotations

import errno
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

import pytest

from architect_framework.interfaces import hook_protocol as hp
from architect_framework.interfaces import hooks

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
DSH_FAILURES_TEST = ROOT / "integrations" / "dsh" / "test" / "failures.test.mjs"
JOB = "wave-1-job-0"
JOB_COMPLETE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"
_HOST_ENV_PREFIXES = ("CLAUDE", "AGY_", "ANTIGRAVITY_", "DSH_", "OPENAI_", "GEMINI", "CODEX")
_HOST_ENV_KEYS = frozenset({"AAF_WORKSPACE", "PLUGIN_ROOT", "PLUGIN_DATA"})


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(_HOST_ENV_PREFIXES) and k.upper() not in _HOST_ENV_KEYS
    }
    env.update({"AAF_PYTHON": sys.executable, "PYTHONIOENCODING": "utf-8", **(extra or {})})
    return env


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    (tmp_path / "architecture").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".aaf").mkdir(parents=True, exist_ok=True)
    return tmp_path


def _write_state(workspace: Path, payload: dict[str, Any]) -> Path:
    path = workspace / ".aaf" / "pipeline-state.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _give_lease(workspace: Path, scopes: list[str]) -> None:
    (workspace / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {JOB: {"status": "active", "expires_at": time.time() + 3600, "signature": "sig-1"}}}),
        encoding="utf-8",
    )
    job_dir = workspace / ".aaf" / "jobs" / JOB
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "task_envelope.json").write_text(json.dumps({"write_scopes": scopes}), encoding="utf-8")


def _claude_write(workspace: Path, path: str = "architecture/p.md", *, worker: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "session_id": "s-cc",
        "cwd": str(workspace),
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": path, "content": "x"},
    }
    if worker:
        payload.update(agent_id="worker-1", agent_type="general-purpose")
    return payload


def _dsh_write(workspace: Path, path: str = "architecture/p.md", *, worker: bool = False) -> dict[str, Any]:
    agent: dict[str, Any] = {"id": "worker-1", "origin": "subagent", "delegationDepth": 1} if worker else {"id": "leader-1"}
    return {
        "callId": "c-1",
        "name": "write",
        "arguments": {"path": path, "content": "x"},
        "sessionId": "s-dsh",
        "cwd": str(workspace),
        "agent": agent,
    }


def _assert_unjudgeable(out: hp.Output, harness: str, expected_code: str) -> None:
    doc = json.loads(out.stdout)
    if harness == "dsh":
        assert out.code == 0
        assert doc["decision"] == "deny"
        assert doc["policy_id"] == "POL-HOOK-UNJUDGEABLE"
        assert expected_code in (doc.get("reason") or "")
        return
    assert out.code == 2
    inner = doc["hookSpecificOutput"]
    assert inner["permissionDecision"] == "deny"
    reason = inner["permissionDecisionReason"]
    assert "POL-HOOK-UNJUDGEABLE" in reason
    assert expected_code in reason


def _run_cli(
    cli_event: str,
    harness: str,
    raw: str,
    workspace: Path,
    *,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = _clean_env(env_extra)
    return subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", "hook", cli_event, "--harness", harness, "--workspace", str(workspace)],
        input=raw,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=workspace,
        timeout=60,
        env=env,
    )


@contextmanager
def _inject_write_fault(target: Path, exc_factory: Any) -> Iterator[None]:
    resolved = target.resolve()
    orig_open = open

    def guarded_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if isinstance(file, (str, os.PathLike)) and any(ch in mode for ch in ("w", "a", "x", "+")) and Path(file).resolve() == resolved:
            raise exc_factory()
        return orig_open(file, mode, *args, **kwargs)

    with mock.patch("builtins.open", side_effect=guarded_open):
        yield


@contextmanager
def _inject_read_fault(target: Path, exc_factory: Any) -> Iterator[None]:
    resolved = target.resolve()
    orig_read_text = Path.read_text

    def guarded_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        if self.resolve() == resolved:
            raise exc_factory()
        return orig_read_text(self, *args, **kwargs)

    with mock.patch.object(Path, "read_text", guarded_read_text):
        yield


def test_invalid_hook_input_denies_write_class(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Shared (S22.8): invalid hook input denies write-class calls with ERR-HOOK-INPUT-INVALID."""
    bad_nan = json.dumps(_claude_write(ws)).replace('"x"', "NaN")
    for runner in (hp.run_hook, hooks.run_hook):
        for raw in ("", "{bad", "[]", bad_nan):
            _assert_unjudgeable(runner("pre-tool-use", "claude", raw, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
            _assert_unjudgeable(runner("pre-tool-use", "dsh", raw, workspace=ws, root=ROOT), "dsh", "ERR-HOOK-INPUT-INVALID")

    # Invalid tool_input on a write-class tool denies; Read with invalid input does not block.
    bad_write = json.dumps({"tool_name": "Write", "tool_input": "not-a-dict", "cwd": str(ws)})
    _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", bad_write, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
    bad_read = json.dumps({"tool_name": "Read", "tool_input": "not-a-dict", "cwd": str(ws)})
    read_out = hooks.run_hook("pre-tool-use", "claude", bad_read, workspace=ws, root=ROOT)
    assert read_out.code == 0 and json.loads(read_out.stdout) == {} and "ERR-HOOK-INPUT-INVALID" in read_out.stderr

    # Invalid UTF-8 bytes on stdin in hook_protocol.main denies write-class PreToolUse.
    bad_stream = io.TextIOWrapper(io.BytesIO(b"\xff\xfe\xfd"), encoding="utf-8", errors="strict")
    stdout_buf, stderr_buf = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdin", bad_stream)
    monkeypatch.setattr(sys, "stdout", stdout_buf)
    monkeypatch.setattr(sys, "stderr", stderr_buf)
    code = hp.main(["pre-tool-use", "--harness", "claude", "--workspace", str(ws)])
    out = hp.Output(stdout_buf.getvalue().strip(), stderr_buf.getvalue(), code)
    _assert_unjudgeable(out, "claude", "ERR-HOOK-INPUT-INVALID")

    # Unknown cli event never raises and returns typed diagnostic.
    diag = hp.run_hook("pre-write", "claude", "{}", workspace=ws, root=ROOT)
    assert diag.code == 0 and json.loads(diag.stdout) == {} and "ERR-HOOK-INPUT-INVALID" in diag.stderr


def test_invalid_hook_output_fails_closed(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Shared (S22.8): invalid hook decision output never turns into a silent allow on write-class calls."""
    write_cc = json.dumps(_claude_write(ws))
    write_dsh = json.dumps(_dsh_write(ws))
    read_cc = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a.md"}, "cwd": str(ws)})

    bad_decisions: list[Any] = [
        {"decision": "allow"},
        "allow",
        hp.Decision("bogus"),
        hp.Decision("none"),
        hp.Decision("deny", None, None),
    ]
    for bad in bad_decisions:
        monkeypatch.setattr(hp, "decide", lambda *_a, _b=bad, **_k: _b)
        _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
        _assert_unjudgeable(hp.run_hook("pre-tool-use", "dsh", write_dsh, workspace=ws, root=ROOT), "dsh", "ERR-HOOK-INPUT-INVALID")
        if isinstance(bad, hp.Decision):
            _assert_unjudgeable(hooks.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")

    monkeypatch.setattr(hp, "decide", lambda *_a, **_k: hp.Decision("bogus"))
    read_out = hp.run_hook("pre-tool-use", "claude", read_cc, workspace=ws, root=ROOT)
    assert read_out.code == 0 and json.loads(read_out.stdout) == {} and "ERR-HOOK-INPUT-INVALID" in read_out.stderr

    # Direct serialise() on invalid Decision fails closed for write-class events.
    write_ev = hp.normalize("claude", "pre-tool-use", _claude_write(ws))
    _assert_unjudgeable(hp.serialise(write_ev, "claude", hp.Decision("bogus")), "claude", "ERR-HOOK-INPUT-INVALID")
    _assert_unjudgeable(hp.serialise(write_ev, "dsh", hp.Decision("bogus")), "dsh", "ERR-HOOK-INPUT-INVALID")
    _assert_unjudgeable(hp.serialise(write_ev, "claude", hp.Decision("none")), "claude", "ERR-HOOK-INPUT-INVALID")
    _assert_unjudgeable(hp.serialise(write_ev, "dsh", hp.Decision("none")), "dsh", "ERR-HOOK-INPUT-INVALID")


def test_decision_timeout_denies_write_class(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Shared (S22.8): slow or invalid-budget decision denies write-class calls with ERR-HOOK-DECISION-TIMEOUT."""
    monkeypatch.setattr(hp, "decide", lambda *_a, **_k: time.sleep(0.5))
    write_cc = json.dumps(_claude_write(ws))
    write_dsh = json.dumps(_dsh_write(ws))
    read_cc = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a.md"}, "cwd": str(ws)})

    _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT, budget_s=0.05), "claude", "ERR-HOOK-DECISION-TIMEOUT")
    _assert_unjudgeable(hp.run_hook("pre-tool-use", "dsh", write_dsh, workspace=ws, root=ROOT, budget_s=0.05), "dsh", "ERR-HOOK-DECISION-TIMEOUT")

    read_out = hp.run_hook("pre-tool-use", "claude", read_cc, workspace=ws, root=ROOT, budget_s=0.05)
    assert read_out.code == 0 and json.loads(read_out.stdout) == {} and "ERR-HOOK-DECISION-TIMEOUT" in read_out.stderr

    for bad_budget in (-1, 0, float("nan"), float("inf"), True):
        _assert_unjudgeable(
            hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT, budget_s=bad_budget),  # type: ignore[arg-type]
            "claude",
            "ERR-HOOK-DECISION-TIMEOUT",
        )


def test_concurrent_hook_calls_whole_lines_no_run_lock(ws: Path) -> None:
    """Shared (S22.8, S22.4): concurrent hook calls never touch run.lock and write whole harness_events lines."""
    _write_state(ws, {"schema_version": "aaf-pipeline-state/v1", "state": "STAGE3_WAVE_AUTHORING", "current_state": "STAGE3_WAVE_AUTHORING", "run_id": "run-conc-1"})
    lock_path = ws / ".aaf" / "run.lock"
    lock_bytes = b'{"pid": 999999, "holder": "server"}'
    lock_path.write_bytes(lock_bytes)

    env = _clean_env({"AAF_HOOK_BUDGET_S": "30"})

    procs: list[tuple[str, subprocess.Popen[str]]] = []
    for i in range(6):
        harness = "claude" if i % 2 == 0 else "dsh"
        cli_ev = "pre-tool-use" if i < 4 else "observe"
        if cli_ev == "pre-tool-use":
            payload = _claude_write(ws, f"architecture/p{i}.md") if harness == "claude" else _dsh_write(ws, f"architecture/p{i}.md")
        elif harness == "claude":
            payload = {"session_id": f"s-{i}", "cwd": str(ws), "hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {"file_path": "a.md"}}
        else:
            payload = {"event": "agent/created", "sessionId": f"s-{i}", "cwd": str(ws), "agent": {"id": f"ag-{i}", "origin": "subagent", "delegationDepth": 1}}
        proc = subprocess.Popen(
            [sys.executable, str(LAUNCHER), "--bootstrap", "hook", cli_ev, "--harness", harness, "--workspace", str(ws)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=ws,
            env=env,
        )
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(payload))
        proc.stdin.close()
        proc.stdin = None
        procs.append((f"{cli_ev}:{harness}", proc))

    for tag, proc in procs:
        stdout, stderr = proc.communicate(timeout=60)
        doc = json.loads(stdout)
        if tag == "pre-tool-use:claude":
            assert proc.returncode == 2, stderr
            assert "POL-RUN-GUARD" in doc["hookSpecificOutput"]["permissionDecisionReason"]
        elif tag == "pre-tool-use:dsh":
            assert proc.returncode == 0, stderr
            assert (doc["decision"], doc["policy_id"]) == ("deny", "POL-RUN-GUARD")
        elif tag == "observe:claude":
            assert proc.returncode == 0 and doc == {}, stderr
        else:
            assert proc.returncode == 0 and doc["decision"] == "none", stderr

    assert lock_path.read_bytes() == lock_bytes
    assert not (ws / ".aaf" / "events.jsonl").exists()
    raw_lines = (ws / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == 6
    parsed = [json.loads(line) for line in raw_lines]
    assert all(isinstance(row, dict) and row.get("run_id") == "run-conc-1" and row.get("decision_id") for row in parsed)


def test_interrupted_tool_execution_fails_closed(ws: Path) -> None:
    """Shared (S22.8): truncated hook input denies; interrupted execution after allow never alters run state or leases."""
    _write_state(ws, {"schema_version": "aaf-pipeline-state/v1", "state": "STAGE3_WAVE_AUTHORING", "current_state": "STAGE3_WAVE_AUTHORING", "run_id": "run-int-1"})
    _give_lease(ws, ["architecture/p.md", f".aaf/jobs/{JOB}/"])

    truncated = '{"tool_name": "Write", "tool_input": {"file_path": "architecture/p'
    _assert_unjudgeable(hooks.run_hook("pre-tool-use", "claude", truncated, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
    _assert_unjudgeable(hooks.run_hook("pre-tool-use", "dsh", '{"name": "write", "arguments":', workspace=ws, root=ROOT), "dsh", "ERR-HOOK-INPUT-INVALID")

    state_before = (ws / ".aaf" / "pipeline-state.json").read_bytes()
    leases_before = (ws / ".aaf" / "leases.json").read_bytes()

    # Worker write in scope is allowed by hook, then simulated tool crash prevents architect_job_complete.
    allowed = hooks.run_hook("pre-tool-use", "claude", json.dumps(_claude_write(ws, "architecture/p.md", worker=True)), workspace=ws, root=ROOT)
    assert allowed.code == 0 and json.loads(allowed.stdout) == {}
    assert (ws / ".aaf" / "pipeline-state.json").read_bytes() == state_before
    assert (ws / ".aaf" / "leases.json").read_bytes() == leases_before
    assert not (ws / ".aaf" / "events.jsonl").exists()

    # Subsequent leader job_complete cannot inherit prior allow and is denied with POL-LEADER-NO-JOB.
    leader_complete = json.dumps({"tool_name": JOB_COMPLETE, "tool_input": {"job_id": JOB}, "cwd": str(ws)})
    denied = hooks.run_hook("pre-tool-use", "claude", leader_complete, workspace=ws, root=ROOT)
    assert denied.code == 2 and "POL-LEADER-NO-JOB" in json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def test_partial_persistence_fault_injection_fails_closed(ws: Path) -> None:
    """Shared (S22.8, P09-12): EACCES/ENOSPC/corrupt state or lease stores fail closed; journal write fault never drops denial."""
    state_path = _write_state(ws, {"schema_version": "aaf-pipeline-state/v1", "state": "STAGE3_WAVE_AUTHORING", "current_state": "STAGE3_WAVE_AUTHORING", "run_id": "run-fault-1"})
    _give_lease(ws, ["architecture/p.md"])
    worker_cc = json.dumps(_claude_write(ws, "architecture/p.md", worker=True))
    leader_cc = json.dumps(_claude_write(ws, "architecture/p.md", worker=False))

    with _inject_read_fault(state_path, lambda: PermissionError(errno.EACCES, "Permission denied")):
        _assert_unjudgeable(hooks.run_hook("pre-tool-use", "claude", worker_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")

    with _inject_read_fault(ws / ".aaf" / "leases.json", lambda: PermissionError(errno.EACCES, "Permission denied")):
        res = hooks.run_hook("pre-tool-use", "claude", worker_cc, workspace=ws, root=ROOT)
        assert res.code == 2 and "POL-JOB-SCOPE" in res.stdout

    (ws / ".aaf" / "jobs" / JOB / "task_envelope.json").write_text('{"write_scopes": ', encoding="utf-8")
    env_res = hooks.run_hook("pre-tool-use", "claude", worker_cc, workspace=ws, root=ROOT)
    assert env_res.code == 2 and "POL-JOB-SCOPE" in env_res.stdout

    # ENOSPC while appending harness-events.jsonl must still return the deny decision and release the lock.
    harness_events = ws / ".aaf" / "harness-events.jsonl"
    with _inject_write_fault(harness_events, lambda: OSError(errno.ENOSPC, "No space left on device")):
        dsh_deny = hp.run_hook("pre-tool-use", "dsh", json.dumps(_dsh_write(ws, "architecture/p.md")), workspace=ws, root=ROOT)
        doc = json.loads(dsh_deny.stdout)
        assert (dsh_deny.code, doc["decision"], doc["policy_id"]) == (0, "deny", "POL-RUN-GUARD")
        assert "harness_events line not written" in dsh_deny.stderr

        cc_deny = hp.run_hook("pre-tool-use", "claude", leader_cc, workspace=ws, root=ROOT)
        assert cc_deny.code == 2 and "POL-RUN-GUARD" in cc_deny.stdout

    hp.append_line(ws, ROOT, {"event": "observe", "ok": True})
    assert json.loads(harness_events.read_text(encoding="utf-8").splitlines()[-1])["ok"] is True


def test_plugin_update_old_state_fails_closed(ws: Path) -> None:
    """Shared (S22.8, P13-07): incompatible schema, legacy state name, or orphan projection fails closed without modifying disk."""
    write_cc = json.dumps(_claude_write(ws, "architecture/p.md"))
    write_dsh = json.dumps(_dsh_write(ws, "architecture/p.md"))

    # 1. Incompatible schema_version (older v0 or newer v99) -> denied, file untouched.
    for schema_ver in ("aaf-pipeline-state/v0", "aaf-pipeline-state/v99"):
        path = _write_state(ws, {"schema_version": schema_ver, "state": "STAGE3_WAVE_AUTHORING"})
        before = path.read_bytes()
        _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
        _assert_unjudgeable(hp.run_hook("pre-tool-use", "dsh", write_dsh, workspace=ws, root=ROOT), "dsh", "ERR-HOOK-INPUT-INVALID")
        assert path.read_bytes() == before

    # 2. Legacy un-migrated or unknown FSM state name -> denied, file untouched.
    for old_state in ("WAVE_BATCHES_IN_PROGRESS", "HEALING", "OLD_UNSUPPORTED_STATE"):
        path = _write_state(ws, {"schema_version": "aaf-pipeline-state/v1", "state": old_state})
        before = path.read_bytes()
        _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
        assert path.read_bytes() == before

    # 3. Legacy workspace with run_fsm_state.json only (no pipeline-state.json) -> denied, file untouched.
    (ws / ".aaf" / "pipeline-state.json").unlink()
    proj = ws / ".aaf" / "run_fsm_state.json"
    proj.write_text(json.dumps({"current_state": "STAGE3_WAVE_AUTHORING", "state_version": 2}), encoding="utf-8")
    before_proj = proj.read_bytes()
    _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
    assert proj.read_bytes() == before_proj


def test_dsh_adapter_failure_suite_and_restart(ws: Path) -> None:
    """DSH only (S22.8): Node failure suite passes and DSH restart keeps enforcing from .aaf state with no session files."""
    node = shutil.which("node")
    assert node is not None, "node is required to verify integrations/dsh/test/failures.test.mjs"
    proc = subprocess.run(
        [node, "--test", str(DSH_FAILURES_TEST)],
        cwd=ROOT / "integrations" / "dsh",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    match = re.search(r"pass\s+(\d+)", proc.stdout)
    assert match is not None and int(match.group(1)) >= 7, proc.stdout
    assert re.search(r"fail\s+0\b", proc.stdout), proc.stdout

    # Simulated DSH restart via hook_protocol: session 1 -> restart -> session 2 on same workspace.
    _write_state(ws, {"schema_version": "aaf-pipeline-state/v1", "state": "STAGE3_WAVE_AUTHORING", "current_state": "STAGE3_WAVE_AUTHORING", "run_id": "run-dsh-1"})
    s1 = _run_cli("observe", "dsh", json.dumps({"event": "session/created", "sessionId": "dsh-1", "cwd": str(ws)}), ws)
    assert s1.returncode == 0 and json.loads(s1.stdout)["decision"] == "none"
    s2_ctx = _run_cli("session-start", "dsh", json.dumps({"sessionId": "dsh-2", "cwd": str(ws)}), ws)
    assert s2_ctx.returncode == 0 and json.loads(s2_ctx.stdout)["context"]
    s2_deny = _run_cli("pre-tool-use", "dsh", json.dumps(_dsh_write(ws, "architecture/p.md")), ws)
    deny_doc = json.loads(s2_deny.stdout)
    assert (s2_deny.returncode, deny_doc["decision"], deny_doc["policy_id"]) == (0, "deny", "POL-RUN-GUARD")
    assert not list(ws.rglob("*session*.jsonl"))


def test_claude_runner_crash_fails_closed(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude Code only (S22.8, S24.1): runner crash denies write-class PreToolUse with exit 2 and never blocks others."""
    write_cc = json.dumps(_claude_write(ws))
    read_cc = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a.md"}, "cwd": str(ws)})
    start_cc = json.dumps({"session_id": "s-cc", "cwd": str(ws), "hook_event_name": "SessionStart"})

    monkeypatch.setattr(hp, "decide", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("runner exploded")))
    _assert_unjudgeable(hooks.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")
    _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")

    read_out = hooks.run_hook("pre-tool-use", "claude", read_cc, workspace=ws, root=ROOT)
    assert read_out.code == 0 and json.loads(read_out.stdout) == {} and "ERR-HOOK-INPUT-INVALID" in read_out.stderr

    start_out = hooks.run_hook("session-start", "claude", start_cc, workspace=ws, root=ROOT)
    assert start_out.code == 0 and json.loads(start_out.stdout) == {} and "ERR-HOOK-INPUT-INVALID" in start_out.stderr

    # Crash in resolve_workspace inside hook_protocol.run_hook must still fail closed on write-class tool.
    monkeypatch.setattr(hp, "resolve_workspace", lambda *_a, **_k: (_ for _ in ()).throw(OSError("cwd vanished")))
    _assert_unjudgeable(hp.run_hook("pre-tool-use", "claude", write_cc, workspace=ws, root=ROOT), "claude", "ERR-HOOK-INPUT-INVALID")


def test_claude_hook_timeout_fails_closed(ws: Path) -> None:
    """Claude Code only (S22.8, S24.1): hook timeout / invalid budget denies write-class PreToolUse with exit 2."""
    write_cc = json.dumps(_claude_write(ws))
    read_cc = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a.md"}, "cwd": str(ws)})
    start_cc = json.dumps({"session_id": "s-cc", "cwd": str(ws), "hook_event_name": "SessionStart"})

    for bad in ("-5", "0", "nan"):
        proc = _run_cli("pre-tool-use", "claude", write_cc, ws, env_extra={"AAF_HOOK_BUDGET_S": bad})
        out = hp.Output(proc.stdout.strip(), proc.stderr, proc.returncode)
        _assert_unjudgeable(out, "claude", "ERR-HOOK-DECISION-TIMEOUT")

        read_proc = _run_cli("pre-tool-use", "claude", read_cc, ws, env_extra={"AAF_HOOK_BUDGET_S": bad})
        assert read_proc.returncode == 0 and json.loads(read_proc.stdout) == {}
        assert "ERR-HOOK-DECISION-TIMEOUT" in read_proc.stderr

        start_proc = _run_cli("session-start", "claude", start_cc, ws, env_extra={"AAF_HOOK_BUDGET_S": bad})
        assert start_proc.returncode == 0 and json.loads(start_proc.stdout) == {}
        assert "ERR-HOOK-DECISION-TIMEOUT" in start_proc.stderr
