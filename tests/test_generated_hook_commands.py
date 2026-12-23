"""P09-04 generated hook command execution per host (SPEC_12 S12.1 #5, SPEC_22 S22.4)."""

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
from typing import Any

import pytest
import yaml

from architect_framework.interfaces import harness_install, hooks

ROOT = Path(__file__).resolve().parents[1]
JOB = "wave-1-job-0"


def _setup_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "architecture").mkdir(parents=True)
    (ws / ".aaf" / "jobs" / JOB).mkdir(parents=True)
    (ws / ".aaf" / "leases.json").write_text(
        json.dumps({"leases": {JOB: {"status": "active", "expires_at": time.time() + 3600, "signature": "s"}}}),
        encoding="utf-8",
    )
    (ws / ".aaf" / "jobs" / JOB / "task_envelope.json").write_text(
        json.dumps({"write_scopes": ["architecture/a.md", f".aaf/jobs/{JOB}/"]}),
        encoding="utf-8",
    )
    return ws


def _posix_bash() -> str | None:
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


def _expand_command_argv(command: str, env: dict[str, str]) -> list[str]:
    """Expand ${VAR:-default} and ${VAR} cleanly when no POSIX bash is installed."""
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        default = match.group(2)
        val = env.get(name, "")
        return val if val else (default or "")

    expanded = re.sub(r"\$\{([A-Za-z0-9_]+)(?::-([^}]*))?\}", repl, command)
    return shlex.split(expanded, posix=True)


def _exec_command_string(command: str, ws: Path, raw_stdin: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "AAF_PYTHON": Path(sys.executable).as_posix(),
        "CLAUDE_PLUGIN_ROOT": ROOT.as_posix(),
        "CODEX_PLUGIN_ROOT": ROOT.as_posix(),
        "PLUGIN_ROOT": ROOT.as_posix(),
        "PYTHONIOENCODING": "utf-8",
        "AAF_HOOK_BUDGET_S": "30",
    }
    bash = _posix_bash()
    if bash is not None:
        return subprocess.run(
            [bash, "-c", command],
            input=raw_stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ws,
            timeout=60,
            env=env,
        )
    argv = _expand_command_argv(command, env)
    return subprocess.run(
        argv,
        input=raw_stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ws,
        timeout=60,
        env=env,
    )


def _generated_targets() -> dict[str, tuple[str, dict[str, dict[str, Any]]]]:
    claude = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    codex = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return {
        "claude": ("claude", claude["hooks"]),
        "codex": ("codex", codex["hooks"]["hooks"]),
    }


def test_all_registered_harness_descriptors_and_timeouts() -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts import generate_hook_manifests as gen

    outputs, errors = gen.render_all(ROOT)
    assert errors == []
    assert outputs[ROOT / "hooks" / "hooks.json"] == (ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8")
    assert outputs[ROOT / ".codex-plugin" / "plugin.json"] == (ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
    assert gen.TIMEOUT_SECONDS == 30 and hooks.HOOK_TIMEOUT_S == 30.0

    descriptors = {
        p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
        for p in sorted((ROOT / "contracts" / "harnesses").glob("*.yml"))
    }
    assert {"claude", "codex", "dsh"} <= set(descriptors)

    targets = _generated_targets()
    for hid, desc in descriptors.items():
        events = desc.get("hook_events") or {}
        declared = [k for k, v in events.items() if v in ("declared", "verified")]
        if hid in targets:
            _, block = targets[hid]
            assert set(block) == set(declared), hid
            for ev, entries in block.items():
                hook_entry = entries[0]["hooks"][0]
                assert hook_entry["timeout"] == 30
                expected_root_var = "CODEX_PLUGIN_ROOT" if hid == "codex" else "CLAUDE_PLUGIN_ROOT"
                assert f"${{{expected_root_var}}}/scripts/architect_runtime.py" in hook_entry["command"]
                assert hook_entry["command"].endswith(f"--bootstrap hook {gen.EVENTS[ev]['cli_event']} --harness {hid}")
        elif hid == "dsh":
            assert declared == []
            assert desc.get("mcp_install") == "home_patch"
            assert desc.get("write_tools")
        else:
            assert declared == [], f"unexpected command hook on deferred harness {hid}: {declared}"


@pytest.mark.parametrize("target", ["claude", "codex"])
def test_claude_and_codex_generated_commands_execute(tmp_path: Path, target: str) -> None:
    ws = _setup_workspace(tmp_path)
    harness, block = _generated_targets()[target]
    pre = block["PreToolUse"][0]
    matcher_re = re.compile(pre["matcher"])
    command = pre["hooks"][0]["command"]
    assert pre["hooks"][0]["timeout"] == 30

    # 1. Out-of-scope worker write denied (POL-JOB-SCOPE)
    out_of_scope = _exec_command_string(
        command,
        ws,
        json.dumps({"cwd": str(ws), "tool_name": "Edit", "tool_input": {"file_path": "src/other.py"}, "agent_id": "agent-1"}),
    )
    assert out_of_scope.returncode == 2
    doc = json.loads(out_of_scope.stdout.splitlines()[-1])
    assert doc["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "POL-JOB-SCOPE" in doc["hookSpecificOutput"]["permissionDecisionReason"]

    # 2. In-scope worker write allowed
    in_scope = _exec_command_string(
        command,
        ws,
        json.dumps({"cwd": str(ws), "tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "agent_id": "agent-1"}),
    )
    assert in_scope.returncode == 0
    assert json.loads(in_scope.stdout.splitlines()[-1]) == {}

    # 3. Parse error on write-class tool denies (POL-HOOK-UNJUDGEABLE, ERR-HOOK-INPUT-INVALID)
    parse_err = _exec_command_string(
        command,
        ws,
        json.dumps({"cwd": str(ws), "tool_name": "Bash", "tool_input": {"command": 'echo "unclosed > .aaf/leases.json'}, "agent_id": "agent-1"}),
    )
    assert parse_err.returncode == 2
    err_doc = json.loads(parse_err.stdout.splitlines()[-1])
    assert err_doc["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "POL-HOOK-UNJUDGEABLE" in err_doc["hookSpecificOutput"]["permissionDecisionReason"]
    assert "ERR-HOOK-INPUT-INVALID" in err_doc["hookSpecificOutput"]["permissionDecisionReason"]

    # 4. Unknown tool matching PreToolUse matcher denies (POL-HOOK-UNJUDGEABLE)
    unknown_tool = "CustomWrite" if harness == "codex" else "write_file"
    if harness == "claude":
        assert matcher_re.search(unknown_tool)
    unknown_res = _exec_command_string(
        command,
        ws,
        json.dumps({"cwd": str(ws), "tool_name": unknown_tool, "tool_input": {"file_path": "architecture/a.md"}, "agent_id": "agent-1"}),
    )
    assert unknown_res.returncode == 2
    unk_doc = json.loads(unknown_res.stdout.splitlines()[-1])
    assert unk_doc["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "POL-HOOK-UNJUDGEABLE" in unk_doc["hookSpecificOutput"]["permissionDecisionReason"]

    # 5. Context / lifecycle generated commands (when declared) execute cleanly
    for ev_name in ("SessionStart", "UserPromptSubmit", "Stop"):
        if ev_name not in block:
            continue
        ev_cmd = block[ev_name][0]["hooks"][0]["command"]
        ev_res = _exec_command_string(ev_cmd, ws, json.dumps({"cwd": str(ws), "session_id": "s-1"}))
        assert ev_res.returncode == 0
        ev_doc = json.loads(ev_res.stdout.splitlines()[-1])
        if ev_name in ("SessionStart", "UserPromptSubmit"):
            ctx = ev_doc["hookSpecificOutput"]["additionalContext"]
            assert 0 < len(ctx) <= hooks.MAX_CONTEXT_CHARS
        else:
            assert ev_doc == {}


def test_dsh_generated_launcher_command_executes(tmp_path: Path) -> None:
    ws = _setup_workspace(tmp_path)
    dsh_home = tmp_path / "dsh_home"
    installed = harness_install.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(dsh_home)})
    assert installed["status"] == "INSTALLED"

    patch_docs = yaml.safe_load(Path(installed["patch"]).read_text(encoding="utf-8"))
    plugin_entry = next(item for row in patch_docs for item in row["insert"] if item["id"] == harness_install.PLUGIN_ID)
    launcher = [str(part) for part in plugin_entry["config"]["launcher"]]
    assert launcher[-1] == "--bootstrap"

    def run_dsh(cli_event: str, raw: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*launcher, "hook", cli_event, "--harness", "dsh"],
            input=raw,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ws,
            timeout=60,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "AAF_HOOK_BUDGET_S": "30"},
        )

    # 1. Out-of-scope worker write denied
    denied = run_dsh(
        "pre-tool-use",
        json.dumps({"cwd": str(ws), "name": "write", "arguments": {"path": "src/other.py"}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
    )
    assert denied.returncode == 0
    doc = json.loads(denied.stdout.splitlines()[-1])
    assert (doc["decision"], doc["policy_id"]) == ("deny", "POL-JOB-SCOPE")

    # 2. In-scope worker write allowed
    allowed = run_dsh(
        "pre-tool-use",
        json.dumps({"cwd": str(ws), "name": "write", "arguments": {"path": "architecture/a.md"}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
    )
    assert allowed.returncode == 0
    assert json.loads(allowed.stdout.splitlines()[-1])["decision"] == "allow"

    # 3. Parse error on DSH write tool denies fail-closed
    bad_pwsh = run_dsh(
        "pre-tool-use",
        json.dumps({"cwd": str(ws), "name": "pwsh", "arguments": {"command": 'echo "unclosed > .aaf/leases.json'}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
    )
    assert bad_pwsh.returncode == 0
    bad_doc = json.loads(bad_pwsh.stdout.splitlines()[-1])
    assert (bad_doc["decision"], bad_doc["policy_id"]) == ("deny", "POL-HOOK-UNJUDGEABLE")
    assert "ERR-HOOK-INPUT-INVALID" in bad_doc["reason"]

    # 4. Unknown tool matching write-class matcher denies fail-closed
    unk = run_dsh(
        "pre-tool-use",
        json.dumps({"cwd": str(ws), "name": "Write", "arguments": {"file_path": "architecture/a.md"}, "agent": {"id": "a1", "origin": "subagent", "delegationDepth": 1}}),
    )
    assert unk.returncode == 0
    unk_doc = json.loads(unk.stdout.splitlines()[-1])
    assert (unk_doc["decision"], unk_doc["policy_id"]) == ("deny", "POL-HOOK-UNJUDGEABLE")

    # 5. session-start and observe via generated DSH launcher
    ctx_proc = run_dsh("session-start", json.dumps({"cwd": str(ws), "sessionId": "ds-1"}))
    assert ctx_proc.returncode == 0
    ctx_doc = json.loads(ctx_proc.stdout.splitlines()[-1])
    assert ctx_doc["decision"] == "none" and 0 < len(ctx_doc["context"]) <= hooks.MAX_CONTEXT_CHARS

    obs_proc = run_dsh("observe", json.dumps({"event": "session/created", "cwd": str(ws), "sessionId": "ds-1"}))
    assert obs_proc.returncode == 0
    assert json.loads(obs_proc.stdout.splitlines()[-1])["decision"] == "none"
    assert (ws / ".aaf" / "harness-events.jsonl").is_file()
