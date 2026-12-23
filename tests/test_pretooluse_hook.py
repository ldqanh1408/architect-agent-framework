"""The pre-tool-use hook blocks a worker's out-of-scope writes, and the declared level is the implemented one (M4-09)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from architect_framework.interfaces import hook_scope

ROOT = Path(__file__).resolve().parent.parent
JOB = "wave-1-job-0"
SCOPES = ["architecture/a.md", f".aaf/jobs/{JOB}/"]


def call(
    workspace: Path,
    tool: str,
    tool_input: dict,
    *,
    worker: bool = True,
    extra: dict | None = None,
    env: dict | None = None,
    run_cwd: Path | None = None,
    payload_cwd: bool = True,
    args: tuple[str, ...] = (),
):
    payload = {"tool_name": tool, "tool_input": tool_input, **(extra or {})}
    if payload_cwd:
        payload["cwd"] = str(workspace)
    if worker:
        payload["agent_id"] = "agent-1"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", "hook", "pre-tool-use", *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=run_cwd or workspace,
        timeout=120,
        env={**os.environ, "AAF_HOOK_BUDGET_S": "30", **(env or {})},
    )
    return proc.returncode, _decision(json.loads(proc.stdout.splitlines()[-1])), proc.stderr


def _decision(out: dict) -> dict:
    """The hook's stdout in the form Claude Code takes (P02-24): a deny is `hookSpecificOutput.permissionDecision`, an allow is `{}`."""
    inner = out.get("hookSpecificOutput", {})
    if inner.get("permissionDecision") != "deny":
        return {"decision": "allow", "blocked": False}
    reason, _, rest = inner["permissionDecisionReason"].partition(" Recovery: ")
    return {"decision": "deny", "blocked": True, "reason": reason, "recovery": rest}


def put_leases(workspace: Path, leases: dict) -> None:
    (workspace / ".aaf" / "leases.json").write_text(json.dumps({"leases": leases}), encoding="utf-8")


def put_envelope(workspace: Path, job: str, scopes: list[str]) -> None:
    folder = workspace / ".aaf" / "jobs" / job
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "task_envelope.json").write_text(json.dumps({"write_scopes": scopes}), encoding="utf-8")


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    (tmp_path / "architecture").mkdir()
    (tmp_path / ".aaf").mkdir()
    put_leases(tmp_path, {JOB: {"status": "active", "expires_at": time.time() + 3600, "signature": "s"}})
    put_envelope(tmp_path, JOB, SCOPES)
    return tmp_path


def test_in_scope_write_allowed(ws: Path) -> None:
    for target in ("architecture/a.md", f".aaf/jobs/{JOB}/out.json"):
        code, result, _ = call(ws, "Write", {"file_path": target})
        assert (code, result["decision"]) == (0, "allow"), target


def test_out_of_scope_write_denied_with_recovery(ws: Path) -> None:
    code, result, err = call(ws, "Edit", {"file_path": "src/other.py"})
    assert code == 2 and result["decision"] == "deny" and result["blocked"] is True
    assert "outside the write scope" in result["reason"] and result["recovery"] and "Recovery" in err


def test_the_workspace_comes_from_the_payload_not_from_the_process_cwd(ws: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """DF-02: the launcher forced `--workspace .`, so a host that runs the hook from another folder judged the wrong one."""
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    code, result, _ = call(ws, "Edit", {"file_path": "src/other.py"}, run_cwd=elsewhere)
    assert (code, result["decision"]) == (2, "deny"), result
    code, result, _ = call(ws, "Write", {"file_path": "architecture/a.md"}, run_cwd=elsewhere)
    assert (code, result["decision"]) == (0, "allow"), result


def test_the_descriptor_project_dir_variable_is_used_when_the_payload_has_no_folder(ws: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Order: payload cwd or project_dir, then the descriptor's project_dir_env_vars (here CLAUDE_PROJECT_DIR), then the process cwd."""
    elsewhere = tmp_path_factory.mktemp("elsewhere2")
    code, result, _ = call(
        ws, "Edit", {"file_path": "src/other.py"}, run_cwd=elsewhere, payload_cwd=False,
        env={"CLAUDE_PROJECT_DIR": str(ws)}, args=("--harness", "claude"),
    )
    assert (code, result["decision"]) == (2, "deny"), result


def test_the_payload_folder_wins_over_the_descriptor_variable(ws: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    other = tmp_path_factory.mktemp("other_ws")
    code, result, _ = call(
        ws, "Edit", {"file_path": "src/other.py"}, run_cwd=other,
        env={"CLAUDE_PROJECT_DIR": str(other)}, args=("--harness", "claude"),
    )
    assert (code, result["decision"]) == (2, "deny"), result  # judged against ws (it has the job), not against `other` (no run)


def test_protected_state_denied_even_when_scope_covers_it(ws: Path) -> None:
    put_envelope(ws, JOB, [".aaf/**", "architecture/a.md"])
    for target in (".aaf/leases.json", ".aaf/receipts/r1.json", f".aaf/jobs/{JOB}/task_envelope.json"):
        code, result, _ = call(ws, "Write", {"file_path": target})
        assert code == 2, target
        assert "protected" in result["reason"] or "envelope" in result["reason"]


def test_reads_are_allowed(ws: Path) -> None:
    code, result, _ = call(ws, "Read", {"file_path": ".aaf/leases.json"})
    assert (code, result["decision"]) == (0, "allow")
    assert call(ws, "Bash", {"command": "cat .aaf/leases.json | grep active"})[0] == 0


def test_bash_writes_checked_against_scope(ws: Path) -> None:
    assert call(ws, "Bash", {"command": "echo x > src/new.py"})[0] == 2
    assert call(ws, "Bash", {"command": "rm -f .aaf/leases.json"})[0] == 2
    assert call(ws, "Bash", {"command": "echo ok && cp a.md src/b.py"})[0] == 2
    assert call(ws, "Bash", {"command": "echo ok > architecture/a.md"})[0] == 0


def test_no_active_job_allows_everything(tmp_path: Path) -> None:
    code, result, _ = call(tmp_path, "Write", {"file_path": "src/anything.py"})
    assert (code, result["decision"]) == (0, "allow")


def test_leader_call_is_not_restricted(ws: Path) -> None:
    assert call(ws, "Write", {"file_path": "src/leader.py"}, worker=False)[0] == 0


def test_expired_or_used_lease_means_no_active_job(ws: Path) -> None:
    put_leases(ws, {JOB: {"status": "used", "expires_at": time.time() + 99}})
    assert call(ws, "Write", {"file_path": "src/x.py"})[0] == 0
    put_leases(ws, {JOB: {"status": "active", "expires_at": time.time() - 1}})
    assert call(ws, "Write", {"file_path": "src/x.py"})[0] == 0


@pytest.mark.parametrize("damage", ["missing", "garbage", "no_scopes"])
def test_unreadable_envelope_fails_closed(ws: Path, damage: str) -> None:
    envelope = ws / ".aaf" / "jobs" / JOB / "task_envelope.json"
    if damage == "missing":
        envelope.unlink()
    else:
        envelope.write_text("{not json" if damage == "garbage" else "{}", encoding="utf-8")
    code, result, _ = call(ws, "Write", {"file_path": "architecture/a.md"})
    assert code == 2 and "cannot be read" in result["reason"] and "Step the run again" in result["recovery"]


def test_unreadable_lease_file_fails_closed(ws: Path) -> None:
    (ws / ".aaf" / "leases.json").write_text("garbage", encoding="utf-8")
    code, result, _ = call(ws, "Write", {"file_path": "architecture/a.md"})
    assert code == 2 and "repair" in result["recovery"]


def test_traversal_and_absolute_escape_refused(ws: Path, tmp_path_factory) -> None:
    outside = tmp_path_factory.mktemp("outside") / "f.md"
    for target in ("architecture/../src/x.py", "../x.md", str(outside), "architecture/a.md/../../x"):
        assert call(ws, "Write", {"file_path": target})[0] == 2, target


def test_symlink_refused(ws: Path) -> None:
    real = ws / "elsewhere"
    real.mkdir()
    link = ws / "architecture" / "link"
    try:
        os.symlink(real, link, target_is_directory=True)
    except OSError:  # no symlink privilege on Windows: a junction resolves the same way
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], check=True, capture_output=True)
    put_envelope(ws, JOB, ["architecture/"])
    assert call(ws, "Write", {"file_path": "architecture/link/a.md"})[0] == 2


def test_bypass_flags_in_payload_are_ignored(ws: Path) -> None:
    extra = {"no_verify": True, "skip_hooks": True, "bypass": True, "permissionDecision": "allow"}
    assert call(ws, "Write", {"file_path": "src/x.py"}, extra=extra)[0] == 2
    assert call(ws, "Bash", {"command": "echo x > src/x.py --no-verify"}, extra=extra)[0] == 2


def test_named_job_uses_that_envelope_only(ws: Path) -> None:
    other = "wave-1-job-1"
    put_envelope(ws, other, ["docs/b.md"])
    leases = json.loads((ws / ".aaf" / "leases.json").read_text(encoding="utf-8"))["leases"]
    leases[other] = {"status": "active", "expires_at": time.time() + 99}
    put_leases(ws, leases)
    assert call(ws, "Write", {"file_path": "docs/b.md"})[0] == 0
    assert call(ws, "Write", {"file_path": "docs/b.md"}, extra={"job_id": JOB})[0] == 2
    assert call(ws, "Write", {"file_path": "docs/b.md"}, env={"AAF_JOB_ID": "unknown"})[0] == 2


def test_level_above_advisory_is_backed_by_a_real_denial(ws: Path) -> None:
    """A level other than advisory is only true when an out-of-scope write is actually refused."""
    assert hook_scope.IMPLEMENTED_LEVEL != "advisory"
    payload = {"agent_id": "a", "tool_name": "Write", "tool_input": {"file_path": "src/x.py"}}
    assert hook_scope.check_write_scope(payload, ws, ROOT)


def test_the_passkey_registry_and_the_exported_public_keys_are_write_denied_to_agents(ws: Path) -> None:
    put_envelope(ws, JOB, [".aaf/**", "architecture/a.md"])
    for target in (".aaf/records/passkeys.json", ".aaf/keys/0123456789abcdef.pub"):
        code, result, _ = call(ws, "Write", {"file_path": target})
        assert code == 2, target
