"""P02-25: one hook decision entry for both harnesses (SPEC_22 S22.4).

The Claude Code payloads are the recordings of P02-24; the DSH payload is the call shape the Cordis plugin sends (SPEC_23 S23.3 #2).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import os
import time
from pathlib import Path
from typing import Any

import pytest

from architect_framework.interfaces import hook_protocol as hp

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "hooks" / "claude"
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
JOB = "wave-1-job-0"
JOB_COMPLETE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"
CLI_EVENTS = ("session-start", "user-prompt-submit", "pre-tool-use", "subagent-start", "subagent-stop", "pre-compact", "stop", "observe")


def hook(cli_event: str, harness: str, payload: Any, workspace: Path | None = None, *, raw: str | None = None) -> subprocess.CompletedProcess[str]:
    text = raw if raw is not None else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(LAUNCHER), "--bootstrap", "hook", cli_event, "--harness", harness],
        input=text, capture_output=True, text=True, timeout=120, cwd=workspace or ROOT, env={**os.environ, "AAF_HOOK_BUDGET_S": "30"},
    )


def one_json(done: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    """stdout is exactly one protocol JSON document and nothing else."""
    assert done.stdout.strip(), done.stderr[-300:]
    parsed = json.loads(done.stdout)
    assert isinstance(parsed, dict)
    return parsed


def denial(done: subprocess.CompletedProcess[str]) -> str:
    """The deny reason of a Claude Code answer, or '' when the call was not denied."""
    out = one_json(done)
    inner = out.get("hookSpecificOutput", {})
    return inner.get("permissionDecisionReason", "") if inner.get("permissionDecision") == "deny" else ""


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    (tmp_path / "architecture").mkdir()
    (tmp_path / ".aaf").mkdir()
    return tmp_path


def set_state(workspace: Path, state: str) -> None:
    (workspace / ".aaf" / "pipeline-state.json").write_text(json.dumps({"state": state, "current_state": state, "state_revision": 3}), encoding="utf-8")


def give_lease(workspace: Path, scopes: list[str]) -> None:
    (workspace / ".aaf" / "leases.json").write_text(json.dumps({"leases": {JOB: {"status": "active", "expires_at": time.time() + 3600}}}), encoding="utf-8")
    folder = workspace / ".aaf" / "jobs" / JOB
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "task_envelope.json").write_text(json.dumps({"write_scopes": scopes}), encoding="utf-8")


def claude_call(workspace: Path, tool: str, tool_input: dict[str, Any], *, worker: bool = False, event: str = "PreToolUse") -> dict[str, Any]:
    payload: dict[str, Any] = {"session_id": "s1", "cwd": str(workspace), "hook_event_name": event, "tool_name": tool, "tool_input": tool_input}
    if worker:
        payload.update(agent_id="agent-1", agent_type="general-purpose")
    return payload


# -- the recorded fixtures -------------------------------------------------------------------------------------------
NATIVE_TO_CLI = {"SessionStart": "session-start", "UserPromptSubmit": "user-prompt-submit", "PreToolUse": "pre-tool-use", "PostToolUse": "observe",
                 "SubagentStart": "subagent-start", "SubagentStop": "subagent-stop", "PreCompact": "pre-compact", "Stop": "stop", "SessionEnd": "observe"}


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.stem)
def test_every_recorded_claude_payload_parses(path: Path) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    payload = doc["payload"]
    event = hp.normalize("claude", NATIVE_TO_CLI[doc["event"]], payload)
    assert (event.harness, event.native_event, event.provenance) == ("claude", doc["event"], "native")
    assert event.event in hp.EVENTS
    assert event.session_id == payload["session_id"] and event.cwd == payload["cwd"]
    assert event.tool_name == payload.get("tool_name") and event.tool_input == payload.get("tool_input")
    assert event.agent_id == payload.get("agent_id") and event.is_subagent == ("agent_id" in payload and bool(payload["agent_id"]))
    assert event.parent_agent_id is None, "Claude Code sends no parent agent; a missing field is null, never invented"
    assert event.host_version is None or isinstance(event.host_version, str)


def test_the_eight_event_names_map_to_the_cli_names() -> None:
    assert hp.EVENTS == ("session_start", "prompt_submit", "tool_pre", "subagent_start", "subagent_stop", "compact_pre", "stop", "observe")
    assert {hp.cli_to_event(name) for name in CLI_EVENTS} == set(hp.EVENTS)
    with pytest.raises(hp.HookInputError):
        hp.cli_to_event("pre-write")


def test_a_dsh_call_is_normalised_with_derived_identity() -> None:
    native = {"callId": "c1", "name": "write", "arguments": {"path": "architecture/a.md"}, "sessionId": "ds1", "cwd": "/w",
              "agent": {"id": "a2", "origin": "subagent", "delegationDepth": 1}, "hostVersion": "0.2.1"}
    event = hp.normalize("dsh", "pre-tool-use", native)
    assert (event.harness, event.event, event.tool_name, event.tool_input) == ("dsh", "tool_pre", "write", {"path": "architecture/a.md"})
    assert (event.session_id, event.agent_id, event.parent_agent_id, event.is_subagent, event.provenance) == ("ds1", "a2", None, True, "derived"), "DSH exposes no parent agent: the field stays null"
    leader = hp.normalize("dsh", "pre-tool-use", {**native, "agent": {"id": "a1"}})
    assert (leader.agent_id, leader.parent_agent_id, leader.is_subagent) == ("a1", None, False)
    bare = hp.normalize("dsh", "pre-tool-use", {"name": "bash", "arguments": {}})
    assert (bare.agent_id, bare.session_id, bare.cwd, bare.host_version) == (None, None, None, None)


# -- the protocol output ---------------------------------------------------------------------------------------------
def test_a_claude_deny_is_the_measured_format(ws: Path) -> None:
    set_state(ws, "STOPPED_BY_USER")
    done = hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}), ws)
    assert done.returncode == 2
    out = one_json(done)
    assert set(out) == {"hookSpecificOutput"}, "no top-level decision field: only the form P02-24 measured"
    inner = out["hookSpecificOutput"]
    assert (inner["hookEventName"], inner["permissionDecision"]) == ("PreToolUse", "deny")
    assert "POL-RUN-STOPPED" in inner["permissionDecisionReason"] and "Recovery:" in inner["permissionDecisionReason"]
    assert inner["permissionDecisionReason"].strip() in done.stderr


def test_a_claude_allow_never_grants_a_permission(ws: Path) -> None:
    done = hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "src/x.py"}), ws)
    assert (done.returncode, one_json(done)) == (0, {}), "allow must not say permissionDecision allow: that would skip the user's own prompt"


def test_a_dsh_answer_is_the_decision_object_with_exit_zero(ws: Path) -> None:
    set_state(ws, "STOPPED_BY_USER")
    native = {"name": "write", "arguments": {"path": "architecture/p.md"}, "cwd": str(ws), "agent": {"id": "a1"}}
    done = hook("pre-tool-use", "dsh", native, ws)
    out = one_json(done)
    assert done.returncode == 0
    assert set(out) == {"decision", "policy_id", "reason", "recovery", "context", "decision_id"}
    assert (out["decision"], out["policy_id"]) == ("deny", "POL-RUN-STOPPED") and out["decision_id"]
    ok = one_json(hook("pre-tool-use", "dsh", {**native, "arguments": {"path": "src/x.py"}}, ws))
    assert (ok["decision"], ok["policy_id"]) == ("allow", None)


def test_the_two_harnesses_give_the_same_policy_id_for_the_same_call(ws: Path) -> None:
    """S22.7: the cross-harness comparison is by policy id."""
    set_state(ws, "STAGE3_WAVE_AUTHORING")
    claude = denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}), ws))
    dsh = one_json(hook("pre-tool-use", "dsh", {"name": "write", "arguments": {"path": "architecture/p.md"}, "cwd": str(ws), "agent": {"id": "a1"}}, ws))
    assert "POL-RUN-GUARD" in claude and dsh["policy_id"] == "POL-RUN-GUARD"


def test_context_events_carry_bounded_context_for_each_harness(ws: Path) -> None:
    for cli, native in (("session-start", "SessionStart"), ("user-prompt-submit", "UserPromptSubmit")):
        out = one_json(hook(cli, "claude", {"session_id": "s", "cwd": str(ws), "hook_event_name": native}, ws))
        inner = out["hookSpecificOutput"]
        assert inner["hookEventName"] == native and 0 < len(inner["additionalContext"]) <= hp.MAX_CONTEXT_CHARS
    dsh = one_json(hook("session-start", "dsh", {"cwd": str(ws)}, ws))
    assert dsh["decision"] == "none" and 0 < len(dsh["context"]) <= hp.MAX_CONTEXT_CHARS
    compact = one_json(hook("session-start", "claude", {"session_id": "s", "cwd": str(ws), "hook_event_name": "SessionStart", "source": "compact"}, ws))
    assert "additionalContext" in compact["hookSpecificOutput"], "the loop instructions come back after a compaction"


# -- fail closed -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tool_input", ["not a mapping", ["a"], 3, None])
def test_an_invalid_payload_on_a_write_class_tool_is_denied_as_unjudgeable(ws: Path, tool_input: Any) -> None:
    payload = claude_call(ws, "Write", {})
    payload["tool_input"] = tool_input
    done = hook("pre-tool-use", "claude", payload, ws)
    assert done.returncode == 2
    reason = denial(done)
    assert "POL-HOOK-UNJUDGEABLE" in reason and "ERR-HOOK-INPUT-INVALID" in reason


@pytest.mark.parametrize("raw", ["", "not json", "[1, 2]", "{\"tool_name\": 5}"])
def test_unreadable_input_to_the_tool_hook_is_denied(ws: Path, raw: str) -> None:
    done = hook("pre-tool-use", "claude", None, ws, raw=raw)
    assert done.returncode == 2 and "POL-HOOK-UNJUDGEABLE" in denial(done)


def test_an_invalid_payload_on_another_tool_is_allowed_and_logged(ws: Path) -> None:
    payload = claude_call(ws, "Read", {})
    payload["tool_input"] = "x"
    done = hook("pre-tool-use", "claude", payload, ws)
    assert (done.returncode, one_json(done)) == (0, {})


@pytest.mark.parametrize("cli", [c for c in CLI_EVENTS if c != "pre-tool-use"])
@pytest.mark.parametrize("raw", ["", "garbage", "[]", "{\"cwd\": 1}"])
def test_a_context_observe_or_stop_event_never_blocks_and_always_prints_one_json(ws: Path, cli: str, raw: str) -> None:
    for harness in ("claude", "dsh"):
        done = hook(cli, harness, None, ws, raw=raw)
        assert done.returncode == 0, (cli, harness, done.stderr[-200:])
        out = one_json(done)
        assert "permissionDecision" not in json.dumps(out) and out.get("decision") != "deny"


def test_a_decision_that_overruns_the_budget_is_denied_for_a_write_tool_only(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(*_a: Any, **_k: Any) -> Any:
        time.sleep(3)

    monkeypatch.setattr(hp, "decide", slow)
    write = json.dumps(claude_call(ws, "Write", {"file_path": "src/x.py"}))
    out = hp.run_hook("pre-tool-use", "claude", write, workspace=ws, budget_s=0.2)
    assert out.code == 2 and "ERR-HOOK-DECISION-TIMEOUT" in out.stdout and "POL-HOOK-UNJUDGEABLE" in out.stdout
    read = json.dumps(claude_call(ws, "Read", {"file_path": "a"}))
    out = hp.run_hook("pre-tool-use", "claude", read, workspace=ws, budget_s=0.2)
    assert out.code == 0 and json.loads(out.stdout) == {}


def test_the_budget_is_a_measured_constant_below_the_hook_timeout() -> None:
    budget_path = ROOT / "artifacts" / "v1" / "P02" / "P02-25" / "budget.json"
    if not budget_path.is_file():
        pytest.skip("R4 artifacts/v1/P02/P02-25/budget.json not shipped in public repo")
    measured = json.loads(budget_path.read_text(encoding="utf-8"))
    assert 0 < hp.HOOK_DECISION_BUDGET_S <= 30
    assert hp.HOOK_DECISION_BUDGET_S == min(30.0, round(measured["p99_s"] * 3, 2)) or hp.HOOK_DECISION_BUDGET_S == measured["budget_s"]
    assert measured["samples"] >= 50 and measured["rule"] == "p99 x 3, never above 30 s"


# -- policies --------------------------------------------------------------------------------------------------------
def test_a_stopped_run_allows_a_leader_read_and_denies_a_page_write_and_job_completion(ws: Path) -> None:
    set_state(ws, "STOPPED_BY_USER")
    assert one_json(hook("pre-tool-use", "claude", claude_call(ws, "Read", {"file_path": "architecture/p.md"}), ws)) == {}
    assert "POL-RUN-STOPPED" in denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}), ws))
    assert "POL-RUN-STOPPED" in denial(hook("pre-tool-use", "claude", claude_call(ws, "Bash", {"command": "echo x > architecture/p.md"}, worker=True), ws))
    assert "POL-RUN-STOPPED" in denial(hook("pre-tool-use", "claude", claude_call(ws, JOB_COMPLETE, {"job_id": JOB}, worker=True), ws))
    assert denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "src/other.py"}), ws)) == "", "outside architecture/** a stopped run is not the hook's business"


def test_the_run_guard_denies_a_leader_page_write_in_stage_3_and_4_but_not_a_worker(ws: Path) -> None:
    give_lease(ws, ["architecture/p.md"])
    for state in ("STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV"):
        set_state(ws, state)
        assert "POL-RUN-GUARD" in denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}), ws)), state
        assert denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}, worker=True), ws)) == "", state
        assert denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "docs/notes.md"}), ws)) == "", "outside architecture/**"
    set_state(ws, "STAGE0_PROBING")
    assert denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}), ws)) == "", "only stages 3 and 4"


def test_the_leader_cannot_complete_a_job_but_a_worker_can(ws: Path) -> None:
    set_state(ws, "STAGE3_WAVE_AUTHORING")
    assert "POL-LEADER-NO-JOB" in denial(hook("pre-tool-use", "claude", claude_call(ws, JOB_COMPLETE, {"job_id": JOB}), ws))
    assert denial(hook("pre-tool-use", "claude", claude_call(ws, JOB_COMPLETE, {"job_id": JOB}, worker=True), ws)) == ""


def test_with_marker_none_neither_run_guard_nor_leader_no_job_denies(ws: Path) -> None:
    """The `generic` descriptor declares no subagent marker: the hook cannot tell the leader from a worker (S05.7)."""
    set_state(ws, "STAGE3_WAVE_AUTHORING")
    assert hp.marker_kind("generic") == "none" and hp.marker_kind("claude") != "none" and hp.marker_kind("dsh") == "plugin_agent_identity"
    page = one_json(hook("pre-tool-use", "generic", {"tool_name": "Write", "tool_input": {"file_path": "architecture/p.md"}, "cwd": str(ws)}, ws))
    assert page == {} or page.get("decision") != "deny"
    done = hook("pre-tool-use", "generic", {"tool_name": JOB_COMPLETE, "tool_input": {}, "cwd": str(ws)}, ws)
    assert done.returncode == 0 and denial(done) == ""


def test_a_worker_write_outside_its_scope_is_denied_with_the_job_scope_policy(ws: Path) -> None:
    give_lease(ws, ["architecture/a.md", f".aaf/jobs/{JOB}/"])
    assert "POL-JOB-SCOPE" in denial(hook("pre-tool-use", "claude", claude_call(ws, "Edit", {"file_path": "src/other.py"}, worker=True), ws))
    assert denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/a.md"}, worker=True), ws)) == ""
    # with no job marker a call is not a worker call: POL-JOB-SCOPE then applies only to a call that carries a job id
    assert denial(hook("pre-tool-use", "generic", {"tool_name": "Write", "tool_input": {"file_path": "src/other.py"}, "cwd": str(ws)}, ws)) == ""


def test_write_tools_come_from_each_descriptor() -> None:
    assert {"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "PowerShell"} <= hp.write_tools("claude")
    assert hp.write_tools("dsh") == {"write", "edit", "str_replace_editor", "bash", "pwsh", "terminal_open", "terminal_send"}
    assert "Read" not in hp.write_tools("claude") and "read" not in hp.write_tools("dsh")


def test_run_state_is_read_without_the_lock_and_never_written(ws: Path) -> None:
    set_state(ws, "STAGE3_WAVE_AUTHORING")
    give_lease(ws, ["architecture/p.md"])
    (ws / ".aaf" / "run.lock").write_text("held by the server", encoding="utf-8")

    def snapshot() -> dict[Path, tuple[int, bytes]]:
        """Every file of the run state and the lease store; the hook's own journal and lock folder are not part of it."""
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in (ws / ".aaf").rglob("*") if p.is_file() and p.name != "harness-events.jsonl" and p.parent.name != "locks"}

    before = snapshot()
    assert "POL-RUN-GUARD" in denial(hook("pre-tool-use", "claude", claude_call(ws, "Write", {"file_path": "architecture/p.md"}), ws))
    hook("session-start", "claude", {"cwd": str(ws), "hook_event_name": "SessionStart"}, ws)
    assert before == snapshot()


# -- observe ---------------------------------------------------------------------------------------------------------
def test_two_concurrent_observe_calls_leave_two_whole_lines_and_nothing_in_the_run_journal(ws: Path) -> None:
    procs = [
        subprocess.Popen([sys.executable, str(LAUNCHER), "--bootstrap", "hook", "observe", "--harness", "dsh"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=ws, env={**os.environ, "AAF_HOOK_BUDGET_S": "30"})
        for _ in range(2)
    ]
    for index, proc in enumerate(procs):
        proc.stdin.write(json.dumps({"event": "session/created", "sessionId": f"s{index}", "cwd": str(ws), "agent": {"id": f"a{index}"}}))
        proc.stdin.close()
    assert [json.loads(p.stdout.read())["decision"] for p in procs] == ["none", "none"]
    for proc in procs:
        assert proc.wait(timeout=60) == 0
    lines = (ws / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8").splitlines()
    docs = [json.loads(line) for line in lines]
    assert len(docs) == 2 and {d["session_id"] for d in docs} == {"s0", "s1"}
    assert all(d["harness"] == "dsh" and d["event"] == "observe" for d in docs)
    assert not (ws / ".aaf" / "events.jsonl").exists()


def test_observe_class_events_are_journalled_to_harness_events_only(ws: Path) -> None:
    for cli, native in (("subagent-start", "SubagentStart"), ("subagent-stop", "SubagentStop"), ("pre-compact", "PreCompact"), ("stop", "Stop")):
        assert hook(cli, "claude", {"session_id": "s", "cwd": str(ws), "hook_event_name": native, "agent_id": "ag-1", "agent_type": "general-purpose"}, ws).returncode == 0
    events = [json.loads(line)["native_event"] for line in (ws / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events == ["SubagentStart", "SubagentStop", "PreCompact", "Stop"]
    assert not (ws / ".aaf" / "events.jsonl").exists()


def test_an_observe_line_never_carries_a_prompt_or_tool_input(ws: Path) -> None:
    hook("observe", "claude", {"session_id": "s", "cwd": str(ws), "hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {"content": "SECRET-BODY"}, "prompt": "SECRET-PROMPT"}, ws)
    text = (ws / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8")
    assert "SECRET" not in text and json.loads(text)["tool_name"] == "Write"


# -- the code stays in one place -------------------------------------------------------------------------------------
NATIVE_SPELLINGS = ("hook_event_name", "hookSpecificOutput", "permissionDecision", "additionalContext", "toolInput", "toolName", "parentAgent", "tool_response", "agent_transcript_path")


def test_no_other_module_reads_a_native_field() -> None:
    offenders = []
    for path in sorted((ROOT / "architect_framework").rglob("*.py")):
        if path.name == "hook_protocol.py" or "console" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        offenders += [f"{path.relative_to(ROOT)}: {name}" for name in NATIVE_SPELLINGS if re.search(rf"[\"']{name}[\"']", text)]
    assert not offenders, offenders


def test_the_new_error_codes_are_in_the_catalog() -> None:
    text = (ROOT / "contracts" / "error-catalog.yml").read_text(encoding="utf-8")
    for code in ("ERR-HOOK-INPUT-INVALID", "ERR-HOOK-DECISION-TIMEOUT"):
        assert re.search(rf"^  {code}:$", text, re.MULTILINE), code


def test_the_harness_events_layout_key_exists() -> None:
    import yaml

    layout = yaml.safe_load((ROOT / "contracts" / "workspace-layout.yml").read_text(encoding="utf-8"))
    flat = json.dumps(layout)
    assert "harness_events" in flat and "harness-events.jsonl" in flat
