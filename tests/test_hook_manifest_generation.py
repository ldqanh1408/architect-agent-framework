"""The generated hook commands carry the event and the harness, and running one runs the hook (P02-01, DF-01).

Before this, `hooks/hooks.json` ran `architect_runtime.py --bootstrap` with no `hook <event>`: the launcher fell through to the
CLI and printed help, so an installed plugin enforced nothing while a hand-typed `hook pre-tool-use` call passed every test.
These tests run the string a host would run.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CLAUDE_FIXTURES = ROOT / "tests" / "fixtures" / "hooks" / "claude"
CLAUDE_SCENARIOS = CLAUDE_FIXTURES / "scenarios"
JOB = "wave-1-job-0"
CONFIRMED_CLAUDE_EVENTS = ("PreToolUse", "SessionStart", "UserPromptSubmit", "SubagentStart", "SubagentStop", "PreCompact", "Stop")
DISALLOWED_CLAUDE_EVENTS = ("PermissionRequest", "PostToolUse", "PostToolUseFailure", "SessionEnd")
CLAUDE_MCP_JOB_COMPLETE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"


def _commands(document: dict) -> dict[str, str]:
    """{Event: command} of a generated hooks block, wherever the target wraps it."""
    block = document
    while isinstance(block.get("hooks"), dict):
        block = block["hooks"]
    return {event: entries[0]["hooks"][0]["command"] for event, entries in block.items()}


def _generated() -> dict[str, tuple[str, dict[str, str]]]:
    claude = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    codex = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return {"claude": ("claude", _commands(claude)), "codex": ("codex", _commands(codex))}


@pytest.mark.parametrize("target", ["claude", "codex"])
def test_every_generated_command_ends_with_the_event_and_the_harness(target: str) -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts.generate_hook_manifests import EVENTS

    harness, commands = _generated()[target]
    assert commands, f"{target}: no hook command generated"
    for event, command in commands.items():
        cli_event = EVENTS[event]["cli_event"]
        assert command.endswith(f"--bootstrap hook {cli_event} --harness {harness}"), f"{target} {event}: {command}"


def test_the_manifest_args_are_the_ones_the_generator_appends() -> None:
    """One source: the generator's `RUNTIME_ARGS` decide the tail of the command (DF-01)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts.generate_hook_manifests import RUNTIME_ARGS

    assert RUNTIME_ARGS[0] == "hook" and "{cli_event}" in RUNTIME_ARGS and "{harness}" in RUNTIME_ARGS


def _shell() -> str | None:
    """Return a working POSIX bash binary (never Windows System32 WSL stub)."""
    candidate = shutil.which("bash")
    if candidate and "system32" not in candidate.lower() and "windowsapps" not in candidate.lower():
        return candidate
    git_bin = shutil.which("git")
    if git_bin:
        for rel in ("bin/bash.exe", "usr/bin/bash.exe"):
            p = Path(git_bin).resolve().parent.parent / rel
            if p.is_file():
                return str(p)
    return None


def _workspace(tmp_path: Path) -> Path:
    (tmp_path / "architecture").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".aaf" / "jobs" / JOB).mkdir(parents=True, exist_ok=True)
    (tmp_path / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {JOB: {"status": "active", "expires_at": time.time() + 3600, "signature": "s"}}}),
        encoding="utf-8",
    )
    (tmp_path / ".aaf" / "jobs" / JOB / "task_envelope.json").write_text(
        json.dumps({"write_scopes": ["architecture/a.md", f".aaf/jobs/{JOB}/"]}), encoding="utf-8"
    )
    return tmp_path


def _expand_command(command: str, env: dict[str, str]) -> list[str]:
    def repl(match: re.Match[str]) -> str:
        val = env.get(match.group(1), "")
        return val if val else (match.group(2) or "")

    return shlex.split(re.sub(r"\$\{([A-Za-z0-9_]+)(?::-([^}]*))?\}", repl, command), posix=True)


_HOST_ENV_PREFIXES = ("CLAUDE", "AGY_", "ANTIGRAVITY_", "DSH_", "OPENAI_", "GEMINI", "CODEX")
_HOST_ENV_KEYS = frozenset({"AAF_WORKSPACE", "PLUGIN_ROOT", "PLUGIN_DATA"})


def _run_generated(command: str, workspace: Path, payload: dict) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(_HOST_ENV_PREFIXES) and k.upper() not in _HOST_ENV_KEYS
    }
    env.update(
        {
            "AAF_PYTHON": Path(sys.executable).as_posix(),
            "CLAUDE_PLUGIN_ROOT": ROOT.as_posix(),
            "CODEX_PLUGIN_ROOT": ROOT.as_posix(),
            "PLUGIN_ROOT": ROOT.as_posix(),
            "PYTHONIOENCODING": "utf-8",
            "AAF_HOOK_BUDGET_S": "30",
        }
    )
    bash = _shell()
    if bash is not None:
        return subprocess.run(
            [bash, "-c", command],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=workspace,
            timeout=120,
            env=env,
        )
    return subprocess.run(
        _expand_command(command, env),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=workspace,
        timeout=120,
        env=env,
    )


@pytest.mark.skipif(_shell() is None, reason="a POSIX shell is needed to run a generated hook command string")
def test_the_generated_pretooluse_command_denies_an_out_of_scope_write(tmp_path: Path) -> None:
    """The string the host runs is executed with a payload on stdin; the answer is a hook decision, not CLI help."""
    command = _generated()["claude"][1]["PreToolUse"]
    ws = _workspace(tmp_path)
    denied = _run_generated(command, ws, {"cwd": str(ws), "tool_name": "Edit", "tool_input": {"file_path": "src/other.py"}, "agent_id": "agent-1"})
    result = json.loads(denied.stdout.splitlines()[-1])
    assert (denied.returncode, result["hookSpecificOutput"]["permissionDecision"]) == (2, "deny"), denied.stdout + denied.stderr
    assert "POL-JOB-SCOPE" in result["hookSpecificOutput"]["permissionDecisionReason"]
    allowed = _run_generated(command, ws, {"cwd": str(ws), "tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "agent_id": "agent-1"})
    assert (allowed.returncode, json.loads(allowed.stdout.splitlines()[-1])) == (0, {}), allowed.stdout + allowed.stderr


@pytest.mark.skipif(_shell() is None, reason="a POSIX shell is needed to run a generated hook command string")
@pytest.mark.parametrize("event", ["SessionStart", "UserPromptSubmit", "SubagentStart", "SubagentStop", "PreCompact", "Stop"])
def test_every_other_generated_command_answers_as_its_hook(tmp_path: Path, event: str) -> None:
    command = _generated()["claude"][1][event]
    ws = _workspace(tmp_path)
    proc = _run_generated(command, ws, {"cwd": str(ws)})
    last = proc.stdout.splitlines()[-1] if proc.stdout.strip() else ""
    result = json.loads(last)
    assert proc.returncode == 0 and (result == {} or "hookSpecificOutput" in result), proc.stdout + proc.stderr


def _set_run_state(ws: Path, state: str) -> None:
    (ws / ".aaf" / "pipeline-state.json").write_text(
        json.dumps({"state": state, "current_state": state, "state_revision": 3, "run_id": "run-p11-07"}),
        encoding="utf-8",
    )


def _substitute_workspace(payload: dict, ws: Path, *, file_path_rel: str | None = None) -> dict:
    moved = json.loads(json.dumps(payload))
    moved["cwd"] = str(ws)
    if file_path_rel is not None and isinstance(moved.get("tool_input"), dict) and "file_path" in moved["tool_input"]:
        moved["tool_input"]["file_path"] = str(ws / file_path_rel)
    return moved


def test_hooks_json_registers_exact_p02_24_confirmed_events() -> None:
    """AC1 & S24.2: hooks/hooks.json registers exactly the 7 P02-24 confirmed events with generated commands."""
    claude_doc = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    hooks_block = claude_doc["hooks"]
    assert list(hooks_block) == list(CONFIRMED_CLAUDE_EVENTS)
    matcher = hooks_block["PreToolUse"][0]["matcher"]
    matcher_re = re.compile(matcher)
    for tool_name in ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "PowerShell", CLAUDE_MCP_JOB_COMPLETE):
        assert matcher_re.search(tool_name), f"PreToolUse matcher missed {tool_name}"
    for non_guarded in ("Read", "ToolSearch", "Agent", "mcp__plugin_aaf-hook-probe_probe-mcp__probe_echo"):
        assert not matcher_re.search(non_guarded), f"PreToolUse matcher falsely matched {non_guarded}"
    for event in CONFIRMED_CLAUDE_EVENTS:
        entries = hooks_block[event]
        assert len(entries) == 1 and len(entries[0]["hooks"]) == 1
        hook = entries[0]["hooks"][0]
        assert hook["type"] == "command" and hook["timeout"] == 30
        if event != "PreToolUse":
            assert "matcher" not in entries[0]


def test_disallowed_events_absent_and_check_rejects_them(tmp_path: Path) -> None:
    """AC3 & S24.2: PermissionRequest, PostToolUse, PostToolUseFailure, SessionEnd stay absent and --check rejects drift."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts import generate_hook_manifests as gen

    claude_doc = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    hooks_block = claude_doc["hooks"]
    for forbidden in DISALLOWED_CLAUDE_EVENTS:
        assert forbidden not in hooks_block
    assert not (set(DISALLOWED_CLAUDE_EVENTS) & set(gen.EVENTS))
    assert set(DISALLOWED_CLAUDE_EVENTS) <= set(gen.NOT_REGISTERED_EVENTS)

    for rel in ("contracts/harnesses", ".claude-plugin", ".codex-plugin", "hooks", "commands", "agents", "exported_skills"):
        shutil.copytree(ROOT / rel, tmp_path / rel)
    (tmp_path / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "architect_runtime.py", tmp_path / "scripts" / "architect_runtime.py")
    for rel in (".mcp.json", "codex.mcp.json"):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)

    assert gen.main(["--root", str(tmp_path), "--check"]) == 0
    hooks_path = tmp_path / "hooks" / "hooks.json"
    original_hooks = hooks_path.read_text(encoding="utf-8")

    # Injecting a disallowed event into hooks/hooks.json fails --check.
    for injected in ("PermissionRequest", "PostToolUse"):
        broken = json.loads(original_hooks)
        broken["hooks"][injected] = [{"hooks": [{"type": "command", "command": "true", "timeout": 30}]}]
        hooks_path.write_text(json.dumps(broken, indent=2) + "\n", encoding="utf-8", newline="\n")
        assert gen.main(["--root", str(tmp_path), "--check"]) == 1

    # Removing a confirmed event from hooks/hooks.json fails --check.
    missing = json.loads(original_hooks)
    missing["hooks"].pop("PreCompact")
    hooks_path.write_text(json.dumps(missing, indent=2) + "\n", encoding="utf-8", newline="\n")
    assert gen.main(["--root", str(tmp_path), "--check"]) == 1
    hooks_path.write_text(original_hooks, encoding="utf-8", newline="\n")

    # Declaring a disallowed event in claude.yml fails validate_event_support and --check.
    claude_yml = tmp_path / "contracts" / "harnesses" / "claude.yml"
    claude_yml.write_text(claude_yml.read_text(encoding="utf-8").replace("  Stop: declared", "  Stop: declared\n  PostToolUse: declared"), encoding="utf-8", newline="\n")
    assert gen.main(["--root", str(tmp_path), "--check"]) == 1


def test_every_recorded_fixture_of_registered_event_runs_via_generated_command(tmp_path: Path) -> None:
    """AC2 & S24.1/S24.2: every recorded fixture of each registered event yields its decision via the generated command."""
    commands = _generated()["claude"][1]
    matcher_re = re.compile(json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]["matcher"])

    ws_stage3 = _workspace(tmp_path / "stage3")
    _set_run_state(ws_stage3, "STAGE3_WAVE_AUTHORING")
    tested_events: set[str] = set()

    for path in sorted(CLAUDE_FIXTURES.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        event = doc["event"]
        if event in DISALLOWED_CLAUDE_EVENTS:
            assert event not in commands
            continue
        tested_events.add(event)
        command = commands[event]
        payload = _substitute_workspace(doc["payload"], ws_stage3)

        if event in ("SessionStart", "UserPromptSubmit"):
            proc = _run_generated(command, ws_stage3, payload)
            out = json.loads(proc.stdout.splitlines()[-1])
            assert proc.returncode == 0
            assert out["hookSpecificOutput"]["hookEventName"] == event
            assert 0 < len(out["hookSpecificOutput"]["additionalContext"]) <= 2000
        elif event in ("SubagentStart", "SubagentStop", "PreCompact", "Stop"):
            proc = _run_generated(command, ws_stage3, payload)
            out = json.loads(proc.stdout.splitlines()[-1])
            assert proc.returncode == 0 and out == {}, proc.stdout + proc.stderr
        elif event == "PreToolUse":
            tool_name = payload["tool_name"]
            if path.stem == "PreToolUse-write":
                assert matcher_re.search(tool_name)
                denied = _run_generated(command, ws_stage3, _substitute_workspace(doc["payload"], ws_stage3, file_path_rel="architecture/p.md"))
                deny_doc = json.loads(denied.stdout.splitlines()[-1])
                assert (denied.returncode, deny_doc["hookSpecificOutput"]["permissionDecision"]) == (2, "deny")
                assert "POL-RUN-GUARD" in deny_doc["hookSpecificOutput"]["permissionDecisionReason"]
                assert "POL-RUN-GUARD" in denied.stderr
            elif path.stem == "PreToolUse-write-in-subagent":
                assert matcher_re.search(tool_name)
                denied = _run_generated(command, ws_stage3, _substitute_workspace(doc["payload"], ws_stage3, file_path_rel="src/other.py"))
                deny_doc = json.loads(denied.stdout.splitlines()[-1])
                assert (denied.returncode, deny_doc["hookSpecificOutput"]["permissionDecision"]) == (2, "deny")
                assert "POL-JOB-SCOPE" in deny_doc["hookSpecificOutput"]["permissionDecisionReason"]
                allowed = _run_generated(command, ws_stage3, _substitute_workspace(doc["payload"], ws_stage3, file_path_rel="architecture/a.md"))
                assert (allowed.returncode, json.loads(allowed.stdout.splitlines()[-1])) == (0, {})
            else:
                assert not matcher_re.search(tool_name)
                proc = _run_generated(command, ws_stage3, payload)
                assert (proc.returncode, json.loads(proc.stdout.splitlines()[-1])) == (0, {})

    assert tested_events == set(CONFIRMED_CLAUDE_EVENTS)
    journal_lines = [json.loads(line) for line in (ws_stage3 / ".aaf" / "harness-events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["native_event"] for row in journal_lines if row["event"] in ("subagent_start", "subagent_stop", "compact_pre", "stop")] == [
        "PreCompact", "Stop", "SubagentStart", "SubagentStop", "SubagentStop",
    ]
    assert not any("last_assistant_message" in row or "agent_transcript_path" in row for row in journal_lines)

    # Also replay all 6 recorded S22.7 scenarios (including recorded plugin MCP architect_job_complete) via generated PreToolUse command.
    for s_path in sorted(CLAUDE_SCENARIOS.glob("*.json")):
        s_doc = json.loads(s_path.read_text(encoding="utf-8"))
        ws_s = _workspace(tmp_path / s_path.stem)
        _set_run_state(ws_s, s_doc["run_state"])
        given = (s_doc["payload"].get("tool_input") or {}).get("file_path")
        rel = re.split(r"[\\/]ws-[a-z0-9]+[\\/]", given, maxsplit=1)[1].replace("\\", "/") if given else None
        s_payload = _substitute_workspace(s_doc["payload"], ws_s, file_path_rel=rel)
        proc = _run_generated(commands["PreToolUse"], ws_s, s_payload)
        out = json.loads(proc.stdout.splitlines()[-1])
        expected_decision = s_doc["host_showed"]["decision"]
        expected_policy = s_doc["host_showed"]["policy_id"]
        if expected_decision == "deny":
            assert matcher_re.search(s_payload["tool_name"]), s_path.stem
            assert (proc.returncode, out["hookSpecificOutput"]["permissionDecision"]) == (2, "deny"), s_path.stem
            assert expected_policy in out["hookSpecificOutput"]["permissionDecisionReason"], s_path.stem
        else:
            assert (proc.returncode, out) == (0, {}), s_path.stem

    # Recorded plugin MCP architect_job_complete from a worker in STAGE3_WAVE_AUTHORING is allowed.
    job_doc = json.loads((CLAUDE_SCENARIOS / "4-leader-job-complete.json").read_text(encoding="utf-8"))
    worker_mcp_payload = _substitute_workspace(job_doc["payload"], ws_stage3)
    worker_mcp_payload["agent_id"] = "ae25a4acf14a438d3"
    assert matcher_re.search(worker_mcp_payload["tool_name"])
    worker_mcp_res = _run_generated(commands["PreToolUse"], ws_stage3, worker_mcp_payload)
    assert (worker_mcp_res.returncode, json.loads(worker_mcp_res.stdout.splitlines()[-1])) == (0, {})
