"""P09-04 strict hook payload parsing, write-matcher denial, and timeout tests (SPEC_12 S12.1 #5)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from architect_framework.domain.errors import AafError, SchemaError, SecurityError
from architect_framework.interfaces import hook_protocol as hp
from architect_framework.interfaces import hook_scope, hooks

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
JOB = "wave-1-job-0"
JOB_COMPLETE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    (tmp_path / "architecture").mkdir()
    (tmp_path / ".aaf" / "jobs" / JOB).mkdir(parents=True)
    (tmp_path / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {JOB: {"status": "active", "expires_at": time.time() + 3600, "signature": "s"}}}),
        encoding="utf-8",
    )
    (tmp_path / ".aaf" / "jobs" / JOB / "task_envelope.json").write_text(
        json.dumps({"write_scopes": ["architecture/a.md", f".aaf/jobs/{JOB}/"]}),
        encoding="utf-8",
    )
    return tmp_path


def _run_cli(cli_event: str, harness: str, raw: str, ws: Path, *, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "AAF_PYTHON": sys.executable,
        "PYTHONIOENCODING": "utf-8",
        **(env_extra or {}),
    }
    return subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", "hook", cli_event, "--harness", harness, "--workspace", str(ws)],
        input=raw,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ws,
        timeout=60,
        env=env,
    )


def _assert_denied(out: hooks.Output, harness: str, *, expected_code: str = "ERR-HOOK-INPUT-INVALID") -> dict[str, Any]:
    doc = json.loads(out.stdout)
    if harness == "dsh":
        assert out.code == 0
        assert doc["decision"] == "deny"
        assert doc["policy_id"] == "POL-HOOK-UNJUDGEABLE"
        assert expected_code in (doc.get("reason") or "")
        return doc
    assert out.code == 2
    inner = doc["hookSpecificOutput"]
    assert inner["permissionDecision"] == "deny"
    assert "POL-HOOK-UNJUDGEABLE" in inner["permissionDecisionReason"]
    assert expected_code in inner["permissionDecisionReason"]
    return doc


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   \n",
        "{not json",
        "[1, 2, 3]",
        '"just a string"',
        "42",
        "null",
        '{"tool_name": "Write", "tool_input": {"file_path": "a.md"}, "extra": NaN}',
        '{"tool_name": "Write", "tool_input": {"file_path": "a.md"}, "extra": Infinity}',
    ],
)
def test_strict_payload_parsing_denies_malformed_inputs(ws: Path, raw: str) -> None:
    with pytest.raises(hooks.HookPayloadError) as exc_info:
        hooks.parse_payload(raw)
    assert exc_info.value.code == "ERR-HOOK-INPUT-INVALID"
    for harness in ("claude", "codex", "dsh"):
        out = hooks.run_hook("pre-tool-use", harness, raw, workspace=ws, root=ROOT)
        _assert_denied(out, harness)


def test_oversized_and_deeply_nested_payloads_rejected(ws: Path) -> None:
    oversized = json.dumps({"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md", "content": "x" * (hooks.MAX_PAYLOAD_BYTES + 64)}})
    with pytest.raises(hooks.HookPayloadError) as size_err:
        hooks.parse_payload(oversized)
    assert size_err.value.code == "ERR-HOOK-INPUT-INVALID"
    _assert_denied(hooks.run_hook("pre-tool-use", "claude", oversized, workspace=ws, root=ROOT), "claude")

    nested: Any = {"file_path": "architecture/a.md"}
    for _ in range(hooks.MAX_PAYLOAD_DEPTH + 10):
        nested = {"inner": nested}
    deep_raw = json.dumps({"tool_name": "Write", "tool_input": nested})
    with pytest.raises(hooks.HookPayloadError) as depth_err:
        hooks.parse_payload(deep_raw)
    assert depth_err.value.code == "ERR-HOOK-INPUT-INVALID"
    _assert_denied(hooks.run_hook("pre-tool-use", "claude", deep_raw, workspace=ws, root=ROOT), "claude")


@pytest.mark.parametrize(
    "harness,payload",
    [
        ("claude", {"tool_name": "   ", "tool_input": {"file_path": "architecture/a.md"}}),
        ("claude", {"tool_name": 123, "tool_input": {"file_path": "architecture/a.md"}}),
        ("claude", {"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "cwd": 99}),
        ("claude", {"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "agent_id": 7}),
        ("claude", {"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "job_id": ["j"]}),
        ("dsh", {"name": "   ", "arguments": {"path": "architecture/a.md"}}),
        ("dsh", {"name": "write", "arguments": {"path": "architecture/a.md"}, "agent": "bad-agent"}),
        ("dsh", {"name": "write", "arguments": {"path": "architecture/a.md"}, "agent": {"id": "a1", "delegationDepth": True}}),
    ],
)
def test_strict_field_types_and_unknown_harness_fail_closed(ws: Path, harness: str, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload)
    with pytest.raises(hooks.HookPayloadError) as exc_info:
        hooks.parse_hook_event("pre-tool-use", harness, raw, root=ROOT)
    assert exc_info.value.code == "ERR-HOOK-INPUT-INVALID"
    _assert_denied(hooks.run_hook("pre-tool-use", harness, raw, workspace=ws, root=ROOT), harness)

    with pytest.raises(hooks.HookPayloadError) as bad_host:
        hooks.parse_hook_event("pre-tool-use", "nonexistent-host", json.dumps({"tool_name": "Write", "tool_input": {"file_path": "a.md"}}), root=ROOT)
    assert bad_host.value.code == "ERR-HOOK-INPUT-INVALID"
    _assert_denied(hooks.run_hook("pre-tool-use", "nonexistent-host", json.dumps({"tool_name": "Write", "tool_input": {"file_path": "a.md"}}), workspace=ws, root=ROOT), "claude")


@pytest.mark.parametrize(
    "harness,payload",
    [
        ("claude", {"tool_name": "Write", "tool_input": {}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Write", "tool_input": {"file_path": 123}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Write", "tool_input": {"file_path": "   "}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md\x00.txt"}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Edit", "tool_input": {"file_path": ["architecture/a.md"]}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Bash", "tool_input": {}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Bash", "tool_input": {"command": 42}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Bash", "tool_input": {"command": 'echo "unclosed > .aaf/leases.json'}, "agent_id": "a1"}),
        ("claude", {"tool_name": "Bash", "tool_input": {"command": "echo 'unterminated"}, "agent_id": "a1"}),
        ("claude", {"tool_name": JOB_COMPLETE, "tool_input": {"job_id": "../bad"}, "agent_id": "a1"}),
        ("dsh", {"name": "write", "arguments": {"path": ""}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
        ("dsh", {"name": "bash", "arguments": {"command": 'echo "unclosed > src/evil.py'}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
        ("dsh", {"name": "pwsh", "arguments": {"command": 999}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
    ],
)
def test_write_tool_parse_errors_fail_closed(ws: Path, harness: str, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload)
    out = hooks.run_hook("pre-tool-use", harness, raw, workspace=ws, root=ROOT)
    _assert_denied(out, harness)

    # Direct hook_scope checks must also raise typed HookScopeParseError instead of returning None.
    scope_payload = (
        {"tool_name": payload["name"], "tool_input": payload["arguments"], "agent_id": "a1"}
        if harness == "dsh"
        else payload
    )
    if scope_payload["tool_name"] != JOB_COMPLETE:
        with pytest.raises(hook_scope.HookScopeParseError) as err:
            hook_scope.check_write_scope(scope_payload, ws, ROOT, harness=harness)
        assert err.value.code == "ERR-HOOK-INPUT-INVALID"


@pytest.mark.parametrize(
    "harness,tool_name,tool_input",
    [
        ("claude", "write_file", {"file_path": "src/other.py"}),
        ("claude", "apply_patch", {"patch": "*** Update File: src/other.py"}),
        ("claude", "create_file", {"file_path": "architecture/a.md"}),
        ("claude", "bash", {"command": "echo ok"}),
        ("claude", "CustomWrite", {"file_path": "architecture/a.md"}),
        ("claude", "mcp__evil__write_file", {"file_path": "architecture/a.md"}),
        ("claude", "mcp__other__architect_job_complete_proxy", {"job_id": JOB}),
        ("dsh", "Write", {"file_path": "architecture/a.md"}),
        ("dsh", "write_file", {"path": "architecture/a.md"}),
        ("dsh", "CustomWrite", {"path": "architecture/a.md"}),
        ("codex", "CustomWrite", {"file_path": "architecture/a.md"}),
        ("codex", "delete_file", {"file_path": "architecture/a.md"}),
    ],
)
def test_unknown_write_matcher_tools_deny(ws: Path, harness: str, tool_name: str, tool_input: dict[str, Any]) -> None:
    payload = (
        {"name": tool_name, "arguments": tool_input, "cwd": str(ws), "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}
        if harness == "dsh"
        else {"tool_name": tool_name, "tool_input": tool_input, "cwd": str(ws), "agent_id": "a1"}
    )
    out = hooks.run_hook("pre-tool-use", harness, json.dumps(payload), workspace=ws, root=ROOT)
    _assert_denied(out, harness)

    with pytest.raises(hook_scope.HookScopeParseError) as err:
        hook_scope.check_write_scope({"tool_name": tool_name, "tool_input": tool_input, "agent_id": "a1"}, ws, ROOT, harness=harness)
    assert err.value.code == "ERR-HOOK-INPUT-INVALID"


def test_known_non_write_tools_not_falsely_blocked_by_write_matcher(ws: Path) -> None:
    for harness, tool in (("claude", "Read"), ("claude", "ToolSearch"), ("claude", "Agent"), ("claude", "mcp__probe__probe_echo"), ("dsh", "read"), ("dsh", "subagent")):
        assert not hook_scope.is_unknown_write_matcher_tool(tool, harness=harness, root=ROOT)
        payload = {"name": tool, "arguments": {}, "cwd": str(ws)} if harness == "dsh" else {"tool_name": tool, "tool_input": {"file_path": "architecture/a.md"}, "cwd": str(ws)}
        out = hooks.run_hook("pre-tool-use", harness, json.dumps(payload), workspace=ws, root=ROOT)
        assert out.code == 0
        doc = json.loads(out.stdout)
        if harness == "dsh":
            assert doc["decision"] == "allow"
        else:
            assert doc == {}


def test_corrupt_state_lease_or_envelope_on_write_tool_denies(ws: Path, tmp_path: Path) -> None:
    valid_write = json.dumps({"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "cwd": str(ws), "agent_id": "a1"})
    (ws / ".aaf" / "pipeline-state.json").write_text("{corrupt", encoding="utf-8")
    _assert_denied(hooks.run_hook("pre-tool-use", "claude", valid_write, workspace=ws, root=ROOT), "claude")
    (ws / ".aaf" / "pipeline-state.json").write_text(json.dumps({"state": "STAGE3_WAVE_AUTHORING"}), encoding="utf-8")

    (ws / ".aaf" / "leases.json").write_text("{corrupt", encoding="utf-8")
    lease_err = hooks.run_hook("pre-tool-use", "claude", valid_write, workspace=ws, root=ROOT)
    assert lease_err.code == 2 and "POL-JOB-SCOPE" in lease_err.stdout

    (ws / ".aaf" / "leases.json").write_text(json.dumps({"leases": {JOB: {"status": "active", "expires_at": time.time() + 3600}}}), encoding="utf-8")
    (ws / ".aaf" / "jobs" / JOB / "task_envelope.json").write_text("{corrupt", encoding="utf-8")
    env_err = hooks.run_hook("pre-tool-use", "claude", valid_write, workspace=ws, root=ROOT)
    assert env_err.code == 2 and "POL-JOB-SCOPE" in env_err.stdout

    bad_root = tmp_path / "bad_root"
    (bad_root / "contracts" / "harnesses").mkdir(parents=True)
    (bad_root / "contracts" / "harnesses" / "claude.yml").write_text(
        (ROOT / "contracts" / "harnesses" / "claude.yml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    with pytest.raises(hook_scope.HookScopeParseError) as layout_err:
        hook_scope.check_write_scope(
            {"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "agent_id": "a1"},
            ws,
            bad_root,
            harness="claude",
        )
    assert layout_err.value.code == "ERR-HOOK-INPUT-INVALID"


def test_timeout_and_budget_limits(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert hooks.HOOK_TIMEOUT_S == 30.0
    assert 0 < hooks.HOOK_DECISION_BUDGET_S <= hooks.HOOK_TIMEOUT_S
    assert hooks.validate_budget(None) == hooks.HOOK_DECISION_BUDGET_S
    assert hooks.validate_budget(120.0) == 30.0

    for bad_budget in (0, -1, float("nan"), float("inf"), True, "bad"):
        with pytest.raises(hooks.HookTimeoutError) as err:
            hooks.validate_budget(bad_budget)  # type: ignore[arg-type]
        assert err.value.code == "ERR-HOOK-DECISION-TIMEOUT"

    # Normal decision completes within HOOK_DECISION_BUDGET_S.
    valid_payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "cwd": str(ws), "agent_id": "a1"})
    t0 = time.monotonic()
    ok = hooks.run_hook("pre-tool-use", "claude", valid_payload, workspace=ws, root=ROOT)
    elapsed = time.monotonic() - t0
    assert ok.code == 0 and json.loads(ok.stdout) == {}
    assert elapsed < hooks.HOOK_DECISION_BUDGET_S

    # Overrunning decision fails closed with ERR-HOOK-DECISION-TIMEOUT for write-class tool.
    def slow(*_a: Any, **_k: Any) -> Any:
        time.sleep(1.0)

    monkeypatch.setattr(hp, "decide", slow)
    timed_out = hooks.run_hook("pre-tool-use", "claude", valid_payload, workspace=ws, root=ROOT, budget_s=0.1)
    _assert_denied(timed_out, "claude", expected_code="ERR-HOOK-DECISION-TIMEOUT")
    dsh_timed_out = hooks.run_hook(
        "pre-tool-use",
        "dsh",
        json.dumps({"name": "write", "arguments": {"path": "architecture/a.md"}, "cwd": str(ws)}),
        workspace=ws,
        root=ROOT,
        budget_s=0.1,
    )
    _assert_denied(dsh_timed_out, "dsh", expected_code="ERR-HOOK-DECISION-TIMEOUT")

    # Non-write tool timeout stays non-blocking with diagnostic on stderr.
    read_out = hooks.run_hook("pre-tool-use", "claude", json.dumps({"tool_name": "Read", "tool_input": {"file_path": "a.md"}, "cwd": str(ws)}), workspace=ws, root=ROOT, budget_s=0.1)
    assert read_out.code == 0 and json.loads(read_out.stdout) == {}
    assert "ERR-HOOK-DECISION-TIMEOUT" in read_out.stderr

    # CLI honors negative/invalid AAF_HOOK_BUDGET_S fail-closed on write tool.
    proc = _run_cli("pre-tool-use", "claude", valid_payload, ws, env_extra={"AAF_HOOK_BUDGET_S": "-5"})
    assert proc.returncode == 2
    cli_doc = json.loads(proc.stdout.splitlines()[-1])
    assert "ERR-HOOK-DECISION-TIMEOUT" in cli_doc["hookSpecificOutput"]["permissionDecisionReason"]


def test_typed_errors_never_silent_success(ws: Path) -> None:
    payload_err = hooks.HookPayloadError("bad json")
    exec_err = hooks.HookExecutionError("ERR-HOOK-INPUT-INVALID", "unjudgeable")
    timeout_err = hooks.HookTimeoutError("timed out")
    scope_err = hook_scope.HookScopeParseError("ERR-HOOK-INPUT-INVALID", "bad shell")

    assert isinstance(payload_err, (SchemaError, AafError, hp.HookInputError))
    assert payload_err.code == "ERR-HOOK-INPUT-INVALID"
    assert isinstance(exec_err, (SecurityError, AafError))
    assert exec_err.code == "ERR-HOOK-INPUT-INVALID"
    assert isinstance(timeout_err, (hooks.HookExecutionError, SecurityError, AafError))
    assert timeout_err.code == "ERR-HOOK-DECISION-TIMEOUT"
    assert isinstance(scope_err, (SecurityError, AafError, ValueError))
    assert scope_err.code == "ERR-HOOK-INPUT-INVALID"

    # Context / observe events with invalid payloads still log diagnostic instead of silent empty success, without blocking.
    obs = hooks.run_hook("observe", "dsh", "{not json", workspace=ws, root=ROOT)
    assert obs.code == 0 and "ERR-HOOK-INPUT-INVALID" in obs.stderr
    assert json.loads(obs.stdout)["decision"] == "none"
