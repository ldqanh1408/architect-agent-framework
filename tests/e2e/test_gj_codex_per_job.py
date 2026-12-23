"""GJ-CODEX-01: the GJ-1 journey on OpenAI Codex CLI (`per_job`, harness `codex`), plus hook & descriptor truth (P14-W2, tier T2).

The server is the shipped `architect-cli mcp` in a subprocess whose environment carries `CODEX_PLUGIN_ROOT`.
The scripted host dispatches each worker job via `spawn_agent` (`per_job`, `max_parallel <= 4`), relays the
person's structured `approve` choice (`chat_turn` mode), denies free-text approval, verifies the receipt
offline with sockets blocked, and checks the `.codex-plugin/plugin.json` `PreToolUse` command directly.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

from tests.corpus import load_corpus, scripted_contexts
from tests.e2e.critic_worker import finalize_after_critic
from tests.e2e.host_driver import DriverError, HostDriver, ToolError
from tests.e2e.projects import materialize
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS
from tests.e2e.test_gj_receipt_offline_verify import BLOCK_NETWORK_VERIFY

ROOT = Path(__file__).resolve().parents[2]
CONTEXTS = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
STATE_ORDER = [
    "STAGE0_AWAITING_CLARIFICATION",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "STAGE3_WAVE_AUTHORING",
    "STAGE4_VERIFICATION_AND_JEV",
]
HOST_SIGNAL_PREFIXES = (
    "CLAUDE",
    "CODEX",
    "DSH_",
    "HERMES",
    "OPENCODE",
    "OPENCLAW",
    "KILOCODE",
    "OMP_",
    "PI_",
    "CURSOR",
    "GEMINI",
)
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


def codex_environment(key_store: Path) -> dict[str, str]:
    """Environment of a process started inside Codex CLI: `CODEX_PLUGIN_ROOT` set, other host signals removed."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(HOST_SIGNAL_PREFIXES) and k != "AAF_WORKSPACE"
    }
    return {
        **env,
        **BLANK_JEV_ENV,
        "CODEX_PLUGIN_ROOT": str(ROOT),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(ROOT),
        "AAF_KEY_STORE": str(key_store),
    }


def _posix_bash() -> str | None:
    candidate = shutil.which("bash")
    if candidate and "system32" not in candidate.lower() and "windowsapps" not in candidate.lower():
        return candidate
    git_bin = shutil.which("git")
    if git_bin:
        for rel in ("bin/bash.exe", "usr/bin/bash.exe"):
            found = Path(git_bin).resolve().parent.parent / rel
            if found.is_file():
                return str(found)
    return None


def _exec_codex_hook(command: str, ws: Path, payload: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "AAF_PYTHON": Path(sys.executable).as_posix(),
        "CODEX_PLUGIN_ROOT": ROOT.as_posix(),
        "PLUGIN_ROOT": ROOT.as_posix(),
        "PYTHONIOENCODING": "utf-8",
        "AAF_HOOK_BUDGET_S": "30",
    }
    raw = json.dumps(payload)
    bash = _posix_bash()
    if bash is not None:
        return subprocess.run(
            [bash, "-c", command],
            input=raw,
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ws,
            timeout=60,
            env=env,
        )

    def repl(match: re.Match[str]) -> str:
        val = env.get(match.group(1), "")
        return val if val else (match.group(2) or "")

    argv = shlex.split(re.sub(r"\$\{([A-Za-z0-9_]+)(?::-([^}]*))?\}", repl, command), posix=True)
    return subprocess.run(
        argv,
        input=raw,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ws,
        timeout=60,
        env=env,
    )


class CodexServerProcess:
    """`handle_message` over stdio of an `architect-cli mcp` process running under `CODEX_PLUGIN_ROOT`."""

    def __init__(self, project: Path, key_store: Path) -> None:
        self.process = subprocess.Popen(  # noqa: S603 - fixed repository command
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(project), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=codex_environment(key_store),
        )

    def handle_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise DriverError("the codex server process died")
        return json.loads(line)  # type: ignore[no-any-return]

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=30)
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                stream.close()


class GjCodexPerJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-codex-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.project = materialize("rest_backend", self.base)
        self.keys = self.base / "key-store"
        self.servers: list[CodexServerProcess] = []
        self.addCleanup(lambda: [s.stop() for s in self.servers])

    def driver(self) -> HostDriver:
        server = CodexServerProcess(self.project, self.keys)
        self.servers.append(server)
        return HostDriver(
            self.project,
            server=server,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": CONTEXTS},
            host_shape="per_job",
            harness="codex",
        )

    def test_codex_journey_reaches_finalized_and_verifies_offline(self) -> None:
        self.assertFalse((self.project / ".aaf").exists())
        states: list[str] = []
        transcript: list[dict[str, Any]] = []
        host_calls: list[tuple[str, dict[str, Any]]] = []

        # Process 1: probe codex detection, clarify, harvest, and propose plan up to APPROVAL
        first = self.driver()
        probe = first.call("architect_harness_probe")
        self.assertEqual(probe["harness"], "codex")
        self.assertEqual(probe["status"], "known")
        self.assertEqual(probe["dispatch_strategy"], "native_parallel")
        self.assertEqual(probe["dispatch_tool"], "spawn_agent")
        self.assertEqual(probe["call_shape"], "per_job")
        self.assertIsNone(probe["max_parallel"])
        self.assertEqual(probe["dispatch_conformance"], "supported_unverified")
        self.assertTrue(probe["hook_support"])

        observed = first.call("architect_runs_observe")
        self.assertEqual((observed["harness"], observed["harness_detection_source"]), ("codex", "detected"))

        steps = first.drive(goal="document this project", max_steps=20, stop_states=("STAGE2_AWAITING_TREE_APPROVAL",))
        self.assertEqual(steps[-1].state, "STAGE2_AWAITING_TREE_APPROVAL")
        states += [s.state for s in steps]
        for needed in (
            ".aaf/pipeline-state.json",
            ".aaf/project-passport.json",
            ".aaf/source-inventory.json",
            ".aaf/tree-preview.json",
            ".aaf/harness-profile.json",
        ):
            self.assertTrue((self.project / needed).is_file(), f"{needed} is missing at approval")
        self.assertFalse((self.project / "architecture").exists())

        profile = json.loads((self.project / ".aaf" / "harness-profile.json").read_text(encoding="utf-8"))
        self.assertEqual(profile["harness"], "codex")
        self.assertEqual(profile["detection_source"], "detected")
        self.assertEqual(profile["detection_signals"], ["CODEX_PLUGIN_ROOT"])
        self.assertEqual((profile["conformance"], profile["support_level"]), ("supported_unverified", "supported_unverified"))
        transcript += first.transcript
        host_calls += first.host_calls
        first.server.stop()

        # Process 2: free-text approval refused, structured option_id accepted, waves run via spawn_agent
        second = self.driver()
        asked = second.call("architect_run_step")["action"]
        self.assertEqual(asked["action"], "ASK_USER")
        request = asked["question"]
        self.assertEqual({o["option_id"] for o in request["options"]}, {"approve", "reject", "defer"})
        with self.assertRaises(ToolError) as refused:
            second.call("architect_ask_user", request_id=request["request_id"], text="approve")
        self.assertIn("ERR-INTERACTION-TEXT-NOT-ALLOWED", refused.exception.message)

        approved = second.call("architect_ask_user", request_id=request["request_id"], option_id="approve")
        self.assertTrue(approved["approval_verified"])
        states.append(approved["state"])
        for _ in range(16):
            response = second.call("architect_run_step")
            states.append(response["state"])
            if response["state"] == "STAGE4_VERIFICATION_AND_JEV":
                break
            second.respond(response["action"])
        else:
            self.fail(f"codex run did not reach verification: {states[-4:]}")
        transcript += second.transcript
        host_calls += second.host_calls
        second.server.stop()

        # Process 3: scripted critic and finalize
        third = self.driver()
        finalized = finalize_after_critic(third)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        transcript += third.transcript
        host_calls += third.host_calls
        third.write_transcript(self.base / "transcript.json")
        self.assertTrue((self.base / "transcript.json").is_file())
        third.server.stop()

        self.assertEqual(list(dict.fromkeys(states)), STATE_ORDER)
        completed = [t["arguments"]["job_id"] for t in transcript if t["tool"] == "architect_job_complete" and not t["is_error"]]
        self.assertTrue(completed)
        self.assertEqual({tool for tool, _ in host_calls}, {"spawn_agent"})
        self.assertEqual(len(host_calls), len(completed))
        for job_id, (_, args) in zip(completed, host_calls, strict=True):
            self.assertEqual(set(args), {"prompt"})
            self.assertIn(job_id, args["prompt"])
        self.assertTrue((self.project / "architecture" / "RUN-REPORT.md").is_file())
        self.assertTrue(list((self.project / "architecture").rglob("*.md")))

        # Process 4: offline verify with network sockets blocked
        receipt = json.loads((self.project / ".aaf" / "completion-receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "FINALIZED_DONE")
        verify = subprocess.run(  # noqa: S603 - fixed offline verify probe
            [sys.executable, "-c", BLOCK_NETWORK_VERIFY, str(self.project)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=codex_environment(self.keys),
            timeout=120,
        )
        self.assertEqual(verify.returncode, 0, verify.stderr + verify.stdout[:600])
        verified = json.loads(verify.stdout)
        self.assertEqual((verified["status"], verified["verdict"], verified["verified"]), ("VERIFIED", "VERIFIED", True))
        self.assertEqual(verified["receipt"]["verdict"], "VERIFIED")

    def test_codex_pretooluse_hook_and_descriptor_honesty(self) -> None:
        schema = json.loads((ROOT / "contracts" / "schemas" / "harness_descriptor.schema.json").read_text(encoding="utf-8"))
        codex = yaml.safe_load((ROOT / "contracts" / "harnesses" / "codex.yml").read_text(encoding="utf-8"))
        self.assertEqual([e.message for e in Draft202012Validator(schema).iter_errors(codex)], [])
        self.assertEqual(codex["dispatch_strategy"]["conformance"], "supported_unverified")
        self.assertIs(codex["host_verified"], False)
        self.assertIsNone(codex["evidence_ref"])
        self.assertEqual(codex["evidence"], [])
        self.assertEqual(codex["interaction"]["mode"], "chat_turn")
        self.assertNotIn("tool_name", codex["interaction"])
        self.assertIn("no live", codex["interaction"]["notes"].lower())
        self.assertEqual(
            codex["subagents"],
            {"dispatch": "native_parallel", "named_agents": False, "marker": {"kind": "none"}, "max_parallel": None},
        )
        self.assertEqual(codex["hook_events"], {"PreToolUse": "declared", "Stop": "none", "SessionStart": "none", "UserPromptSubmit": "none"})

        runbook_path = ROOT / "docs" / "operator" / "OWNER_RUNBOOK_CODEX.md"
        if runbook_path.is_file():
            runbook = runbook_path.read_text(encoding="utf-8")
            for token in ("experimental", "host_verified: false", "spawn_agent", "collect_live_run_evidence.py"):
                self.assertIn(token, runbook)

        # Execute the real .codex-plugin/plugin.json PreToolUse command
        manifest = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        command = manifest["hooks"]["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        ws = self.base / "hook-ws"
        (ws / "architecture").mkdir(parents=True)
        (ws / ".aaf" / "jobs" / "wave-1-job-0").mkdir(parents=True)
        (ws / ".aaf" / "leases.json").write_text(
            json.dumps({"schema_version": "aaf-lease-store/v1", "leases": {"wave-1-job-0": {"status": "active", "expires_at": time.time() + 3600, "signature": "s"}}}),
            encoding="utf-8",
        )
        (ws / ".aaf" / "jobs" / "wave-1-job-0" / "task_envelope.json").write_text(
            json.dumps({"write_scopes": ["architecture/a.md", ".aaf/jobs/wave-1-job-0/"]}),
            encoding="utf-8",
        )

        denied = _exec_codex_hook(
            command,
            ws,
            {"cwd": str(ws), "tool_name": "apply_patch", "tool_input": {"patch": "*** Update File: src/evil.py\n"}, "agent_id": "agent-1"},
        )
        self.assertEqual(denied.returncode, 2, denied.stdout + denied.stderr)
        denied_doc = json.loads(denied.stdout.splitlines()[-1])
        self.assertEqual(denied_doc["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("POL-JOB-SCOPE", denied_doc["hookSpecificOutput"]["permissionDecisionReason"])

        allowed = _exec_codex_hook(
            command,
            ws,
            {"cwd": str(ws), "tool_name": "Write", "tool_input": {"file_path": "architecture/a.md"}, "agent_id": "agent-1"},
        )
        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
        self.assertEqual(json.loads(allowed.stdout.splitlines()[-1]), {})

        malformed = _exec_codex_hook(
            command,
            ws,
            {"cwd": str(ws), "tool_name": "Edit", "tool_input": "not-an-object", "agent_id": "agent-1"},
        )
        self.assertEqual(malformed.returncode, 2, malformed.stdout + malformed.stderr)
        mal_doc = json.loads(malformed.stdout.splitlines()[-1])
        self.assertIn("POL-HOOK-UNJUDGEABLE", mal_doc["hookSpecificOutput"]["permissionDecisionReason"])

        doctor = subprocess.run(  # noqa: S603 - fixed CLI diagnostic invocation
            [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap", "--workspace", str(ws), "doctor", "--harness", "codex"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            cwd=ROOT,
            env=codex_environment(self.keys),
            timeout=120,
        )
        self.assertEqual(doctor.returncode, 0, doctor.stderr)
        doc_json = json.loads(doctor.stdout)
        settings = {row["setting"]: row["value"] for row in doc_json["config"]["settings"]}
        self.assertEqual((settings["harness.id"], settings["harness.detection_source"]), ("codex", "explicit"))
        codex_row = next(row for row in doc_json["harnesses"] if row["harness"] == "codex")
        self.assertEqual(codex_row["label"], "supported_unverified")
        self.assertIs(codex_row["host_verified"], False)
        self.assertEqual(codex_row["claims"], [])


if __name__ == "__main__":
    unittest.main()
