"""T4 installed DSH journey (task P13-05, SPEC_11 S11.4, SPEC_18 S18.8, SPEC_23).

Runs from an installed wheel (or extracted plugin bundle) outside the source tree:
1. Asserts ``architect_framework.__file__`` resolves to the installed target, never the repo tree.
2. Runs ``ONBOARDING.md`` DSH install (``--dry-run``, install, idempotent repeat) in a scratch ``DSH_HOME``.
3. Onboards two distinct project folders with zero config edit and binds the installed MCP server by ``cwd``.
4. Drives ``GJ-DSH-01`` (``one_call``) headless across fresh processes, inspects the ``APPROVAL`` request,
   exercises ``POL-JOB-SCOPE`` and ``POL-RUN-GUARD`` via the installed DSH hook, finalizes, and runs ``verify``.
5. Runs ``--uninstall`` and verifies byte-for-byte profile restoration and zero stray files.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path
from typing import Any

import architect_framework
from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, ToolError
from tests.e2e.projects import materialize, seed_rest_backend_contract
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
STATE_ORDER = [
    "STAGE0_AWAITING_CLARIFICATION",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "STAGE3_WAVE_AUTHORING",
    "STAGE4_VERIFICATION_AND_JEV",
]
SENTINEL_PATCH = (
    "# existing user patch\n"
    "- insert:\n"
    "    - id: user-model\n"
    "      name: example-provider\n"
    "      config:\n"
    "        apiKey: sk-sentinel-do-not-leak\n"
)


def assert_installed_location() -> tuple[str, Path, Path]:
    """Assert ``architect_framework`` was imported from an installed wheel or bundle, never the source tree."""
    module_file = Path(architect_framework.__file__).resolve()
    package_root = module_file.parent.parent
    purelib = Path(sysconfig.get_paths()["purelib"]).resolve()
    tests_root = Path(__file__).resolve().parents[2]

    if (package_root / ".git").exists() or (package_root / "pyproject.toml").is_file():
        raise AssertionError(f"imported from source tree instead of installed artifact: {module_file}")
    if ((tests_root / ".git").exists() or (tests_root / "pyproject.toml").is_file()) and module_file.is_relative_to(tests_root):
        raise AssertionError(f"architect_framework resolved inside repo checkout {tests_root}: {module_file}")

    if module_file.is_relative_to(purelib):
        return "wheel", module_file, package_root
    if (package_root / "BUNDLE-MANIFEST.json").is_file():
        return "bundle", module_file, package_root
    raise AssertionError(f"architect_framework.__file__={module_file} is outside site-packages ({purelib}) and has no bundle manifest")


def resolve_commands(install_kind: str, package_root: Path) -> tuple[list[str], list[str]]:
    """Return ``(runtime_cmd, cli_cmd)`` belonging to the installed artifact."""
    if install_kind == "bundle":
        launcher = package_root / "scripts" / "architect_runtime.py"
        if not launcher.is_file():
            raise AssertionError(f"bundle launcher missing: {launcher}")
        cmd = [sys.executable, str(launcher), "--bootstrap"]
        return cmd, cmd

    scripts_dir = Path(sys.executable).resolve().parent
    suffix = ".exe" if os.name == "nt" else ""
    runtime_exe = scripts_dir / f"architect-runtime{suffix}"
    cli_exe = scripts_dir / f"architect-cli{suffix}"
    runtime_cmd = [str(runtime_exe)] if runtime_exe.is_file() else [sys.executable, "-m", "architect_framework.launcher"]
    cli_cmd = [str(cli_exe)] if cli_exe.is_file() else [sys.executable, "-m", "architect_framework.interfaces.cli.main"]
    return runtime_cmd, cli_cmd


def isolated_env(home: Path, key_store: Path, install_kind: str, package_root: Path) -> dict[str, str]:
    """Scratch environment with no Claude signals, no workspace pin, and no leaked judge keys."""
    stripped = {"AAF_WORKSPACE", "DSH_SESSION_ID", "JEV_API_KEY", "AAF_DECISION_API_KEY", "SDD_JUDGE_API_KEY", "JEV_KEY", "PYTHONPATH"}
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k not in stripped}
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "DSH_HOME": str(home / ".dsh"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "AAF_KEY_STORE": str(key_store),
            "AAF_HOOK_BUDGET_S": "30",
        }
    )
    if install_kind == "bundle":
        env["PYTHONPATH"] = str(package_root)
    return env


def run_cmd(
    args: list[str], *, cwd: Path, env: dict[str, str], stdin_text: str | None = None, timeout: int = 120
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


def tree_hash(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


class DshServerProcess:
    """Installed ``architect-runtime mcp --harness dsh`` bound by ``cwd`` with no ``--workspace`` flag."""

    def __init__(self, runtime_cmd: list[str], project: Path, env: dict[str, str]) -> None:
        self.process = subprocess.Popen(  # noqa: S603 - fixed installed entrypoint
            [*runtime_cmd, "mcp", "--harness", "dsh"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=project,
            env=env,
        )
        init = self.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "dsh-t4", "version": "1.0.0"}},
            }
        )
        if not init or "result" not in init or "serverInfo" not in init["result"]:
            raise DriverError(f"MCP initialize failed: {init}")

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise DriverError("the installed MCP server process exited unexpectedly")
        return json.loads(line)  # type: ignore[no-any-return]

    def stop(self) -> None:
        if self.process.poll() is None:
            if self.process.stdin is not None:
                self.process.stdin.close()
            self.process.kill()
        self.process.wait(timeout=30)


def verify_onboarding_install(runtime_cmd: list[str], tmp: Path, home: Path, env: dict[str, str], install_kind: str) -> Path:
    patch_file = home / ".dsh" / "cordis.patch.yml"
    patch_file.parent.mkdir(parents=True, exist_ok=True)
    patch_file.write_bytes(SENTINEL_PATCH.encode("utf-8"))

    dry = run_cmd([*runtime_cmd, "install", "--harness", "dsh", "--dry-run"], cwd=tmp, env=env)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    dry_doc = json.loads(dry.stdout)
    assert dry_doc["status"] == "DRY_RUN", dry_doc
    assert patch_file.read_bytes() == SENTINEL_PATCH.encode("utf-8")
    assert "sk-sentinel-do-not-leak" not in dry.stdout + dry.stderr

    inst = run_cmd([*runtime_cmd, "install", "--harness", "dsh"], cwd=tmp, env=env)
    assert inst.returncode == 0, inst.stdout + inst.stderr
    inst_doc = json.loads(inst.stdout)
    assert inst_doc["status"] == "INSTALLED", inst_doc
    assert inst_doc["backup"] and Path(inst_doc["backup"]).is_file(), inst_doc
    patch_text = patch_file.read_text(encoding="utf-8")
    assert "aaf-runtime-mcp" in patch_text and "--workspace" not in patch_text
    assert str(tmp).replace("\\", "/") not in patch_text.replace("\\", "/")
    if install_kind == "bundle":
        assert "aaf-dsh-plugin" in patch_text

    again = run_cmd([*runtime_cmd, "install", "--harness", "dsh"], cwd=tmp, env=env)
    assert again.returncode == 0, again.stdout + again.stderr
    assert json.loads(again.stdout)["status"] == "ALREADY_INSTALLED"
    return patch_file


def verify_two_folder_onboard(
    runtime_cmd: list[str],
    projects: list[tuple[Path, bool]],
    home: Path,
    patch_file: Path,
    env: dict[str, str],
) -> None:
    patch_before = patch_file.read_bytes()
    home_before = tree_hash(home)

    for folder, expect_code in projects:
        onboard = run_cmd([*runtime_cmd, "--workspace", str(folder), "onboard", "--harness", "dsh"], cwd=folder, env=env)
        assert onboard.returncode == 0, onboard.stdout + onboard.stderr
        doc = json.loads(onboard.stdout)
        assert doc["status"] == "SUCCESS", doc
        assert Path(doc["workspace"]).resolve() == folder.resolve(), doc
        assert bool(doc["sources"].get("code")) is expect_code, doc
        assert not (folder / ".aaf").exists(), f"onboard wrote into {folder}"

        proc = DshServerProcess(runtime_cmd, folder, env)
        try:
            driver = HostDriver(folder, server=proc, host_shape="one_call")
            doctor = driver.call("architect_doctor")
            assert doctor["status"] == "HEALTHY", doctor
            assert Path(doctor["user_view"]["workspace"]).resolve() == folder.resolve(), doctor
            observed = driver.call("architect_runs_observe")
            assert observed["current_state"] == "UNINITIALIZED", observed
            assert Path(observed["user_view"]["workspace"]).resolve() == folder.resolve(), observed
        finally:
            proc.stop()

    assert patch_file.read_bytes() == patch_before, "onboarding modified cordis.patch.yml"
    assert tree_hash(home) == home_before, "onboarding wrote into DSH home"


def call_dsh_hook(runtime_cmd: list[str], project: Path, env: dict[str, str], path: str, *, helper: bool) -> dict[str, Any]:
    agent: dict[str, Any] = {"id": "worker-1", "origin": "subagent", "delegationDepth": 1} if helper else {"id": "leader-1"}
    payload = {"name": "write", "arguments": {"path": path}, "cwd": str(project), "agent": agent}
    done = run_cmd([*runtime_cmd, "hook", "pre-tool-use", "--harness", "dsh"], cwd=project, env=env, stdin_text=json.dumps(payload))
    assert done.returncode == 0, done.stdout + done.stderr
    return json.loads(done.stdout)  # type: ignore[no-any-return]


def run_dsh_journey(
    runtime_cmd: list[str],
    cli_cmd: list[str],
    project: Path,
    tmp: Path,
    env: dict[str, str],
) -> dict[str, Any]:
    assert not (project / ".aaf").exists()
    states: list[str] = []
    transcript: list[dict[str, Any]] = []
    host_calls: list[tuple[str, dict[str, Any]]] = []
    answers = {"approve_tree": "approve", "contexts": CONTEXTS}

    proc1 = DshServerProcess(runtime_cmd, project, env)
    try:
        first = HostDriver(project, server=proc1, workers=WORKERS, answers=answers, host_shape="one_call")
        tools = first.tools()
        steps = first.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        assert steps[-1].state == "STAGE2_AWAITING_TREE_APPROVAL", [s.state for s in steps]
        states.extend(s.state or "" for s in steps)
        for rel in (".aaf/pipeline-state.json", ".aaf/project-passport.json", ".aaf/source-inventory.json", ".aaf/tree-preview.json"):
            assert (project / rel).is_file(), f"missing {rel} at approval gate"
        assert not (project / "architecture").exists()
        transcript.extend(first.transcript)
        host_calls.extend(first.host_calls)
    finally:
        proc1.stop()

    proc2 = DshServerProcess(runtime_cmd, project, env)
    try:
        second = HostDriver(project, server=proc2, workers=WORKERS, answers=answers, host_shape="one_call")
        asked = second.call("architect_run_step")["action"]
        assert asked["action"] == "ASK_USER", asked
        request = asked["question"]
        assert request["type"] == "APPROVAL", request
        assert {opt["option_id"] for opt in request["options"]} == {"approve", "reject", "defer"}, request["options"]
        approved = second.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        assert approved["approval_verified"] is True, approved
        states.append(approved["state"])

        dispatched = second.call("architect_run_step")
        assert dispatched["state"] == "STAGE3_WAVE_AUTHORING", dispatched
        action = dispatched["action"]
        assert action["action"] == "DISPATCH" and action.get("lease"), action
        planned_page = action["details"]["input"]["pages"][0]

        outside_hook = call_dsh_hook(runtime_cmd, project, env, "src/outside_scope.py", helper=True)
        assert (outside_hook["decision"], outside_hook["policy_id"]) == ("deny", "POL-JOB-SCOPE"), outside_hook
        inside_hook = call_dsh_hook(runtime_cmd, project, env, planned_page, helper=True)
        assert (inside_hook["decision"], inside_hook["policy_id"]) == ("allow", None), inside_hook
        leader_hook = call_dsh_hook(runtime_cmd, project, env, planned_page, helper=False)
        assert (leader_hook["decision"], leader_hook["policy_id"]) == ("deny", "POL-RUN-GUARD"), leader_hook

        lease = action["lease"]
        try:
            second.call(
                "architect_job_complete",
                job_id=action["job_id"],
                agent_id=lease["agent_id"],
                payload={"status": "AUTHORED"},
                pages={"src/evil.py": "x = 1\n"},
                lease_token=lease,
            )
        except ToolError as exc:
            assert "ERR-UNAUTHORIZED-WRITE" in exc.message, exc.message
        else:
            raise AssertionError("out-of-scope architect_job_complete unexpectedly succeeded")

        for _ in range(12):
            step = second.call("architect_run_step")
            states.append(step["state"])
            if step["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            second.respond(step["action"])
        else:
            raise AssertionError(f"run did not reach Stage 4: {states[-4:]}")
        transcript.extend(second.transcript)
        host_calls.extend(second.host_calls)
    finally:
        proc2.stop()

    proc3 = DshServerProcess(runtime_cmd, project, env)
    try:
        third = HostDriver(project, server=proc3, workers=WORKERS, answers=answers, host_shape="one_call")
        finalized = finalize_after_critic(third)
        assert (finalized["status"], finalized["state"], finalized["core_assurance"]) == ("FINALIZED", "FINALIZED_DONE", "PASS"), finalized
        transcript.extend(third.transcript)
        host_calls.extend(third.host_calls)
    finally:
        proc3.stop()

    deduped_states = list(dict.fromkeys(states))
    assert deduped_states in (STATE_ORDER, ["STAGE0_PROBING", *STATE_ORDER]), states
    assert {tool for tool, _ in host_calls} == {"workflow"}, host_calls
    for _, call in host_calls:
        assert len(call["args"]["batches"]) <= 4
        assert call["code"].count("parallel(") == 1

    verified = run_cmd([*cli_cmd, "--workspace", str(project), "verify"], cwd=tmp, env=env)
    assert verified.returncode == 0 and "VERIFIED" in verified.stdout, verified.stdout + verified.stderr
    pages = list((project / "architecture").rglob("*.md"))
    assert pages

    return {
        "tools": tools,
        "steps": len(steps),
        "status": finalized.get("status"),
        "state": finalized.get("state"),
        "core_assurance": finalized.get("core_assurance"),
        "receipt_id": finalized.get("receipt_id"),
        "seal_signature": bool(finalized.get("seal_signature")),
        "pages": len(pages),
        "approval_request_id": request["request_id"],
        "pol_job_scope_denied": True,
    }


def verify_clean_uninstall(
    runtime_cmd: list[str],
    tmp: Path,
    patch_file: Path,
    env: dict[str, str],
    install_kind: str,
    package_root: Path,
) -> None:
    gone = run_cmd([*runtime_cmd, "install", "--harness", "dsh", "--uninstall"], cwd=tmp, env=env)
    assert gone.returncode == 0, gone.stdout + gone.stderr
    assert json.loads(gone.stdout)["status"] == "UNINSTALLED"
    assert patch_file.read_bytes() == SENTINEL_PATCH.encode("utf-8")
    assert not Path(f"{patch_file}.aaf-backup").exists()

    fresh_home = tmp / "home-empty"
    fresh_home.mkdir()
    fresh_env = isolated_env(fresh_home, tmp / "key-store-2", install_kind, package_root)
    inst2 = run_cmd([*runtime_cmd, "install", "--harness", "dsh"], cwd=tmp, env=fresh_env)
    assert inst2.returncode == 0 and json.loads(inst2.stdout)["status"] == "INSTALLED"
    uninst2 = run_cmd([*runtime_cmd, "install", "--harness", "dsh", "--uninstall"], cwd=tmp, env=fresh_env)
    assert uninst2.returncode == 0 and json.loads(uninst2.stdout)["status"] == "UNINSTALLED"
    assert not any(p.is_file() for p in fresh_home.rglob("*"))
    again = run_cmd([*runtime_cmd, "install", "--harness", "dsh", "--uninstall"], cwd=tmp, env=fresh_env)
    assert again.returncode == 0 and json.loads(again.stdout)["status"] == "NOT_INSTALLED"


def main() -> int:
    install_kind, module_file, package_root = assert_installed_location()
    runtime_cmd, cli_cmd = resolve_commands(install_kind, package_root)
    with tempfile.TemporaryDirectory(prefix="aaf-gj7-dsh-") as raw_tmp:
        tmp = Path(raw_tmp)
        home = tmp / "home"
        home.mkdir()
        env = isolated_env(home, tmp / "key-store", install_kind, package_root)
        patch_file = verify_onboarding_install(runtime_cmd, tmp, home, env, install_kind)

        project_a = materialize("rest_backend", tmp)
        project_b = materialize("documents_only_brief", tmp)
        verify_two_folder_onboard(runtime_cmd, [(project_a, True), (project_b, False)], home, patch_file, env)
        seed_rest_backend_contract(project_a, if_codegraph_absent=True)

        journey = run_dsh_journey(runtime_cmd, cli_cmd, project_a, tmp, env)
        verify_clean_uninstall(runtime_cmd, tmp, patch_file, env, install_kind, package_root)

        print(
            json.dumps(
                {
                    "module": str(module_file),
                    "sys_path": sys.path,
                    "install_kind": install_kind,
                    "onboard_workspaces": [str(project_a), str(project_b)],
                    "uninstall_clean": True,
                    **journey,
                }
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
