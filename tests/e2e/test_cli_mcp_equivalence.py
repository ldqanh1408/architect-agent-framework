"""CLI and MCP reach the same states for the same inputs (decision D-08, gate G1, task M1-10, tier T2).

Neither binding runs a worker here, so both must stop at the same places once the classification is settled: the CLI says WAIT where the MCP
binding dispatches the job with a lease, but the state and the job they name are the same at every step.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.document_language import write_document_language
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.corpus import load_corpus, materialize, scripted_contexts
from tests.e2e.host_driver import HostDriver, cli_answer_arguments, open_request
from tests.test_run_recovery import cli_json


ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap"]
USER_SKILL_ROOT = ROOT / "tests" / "fixtures" / "skill-roots" / "user_root_min"
CORPUS = next(p for p in load_corpus() if p.id == "terraform_infra")


_HOST_ENV_PREFIXES = ("CLAUDE", "CODEX", "DSH", "AGY_", "ANTIGRAVITY_", "GEMINI", "OPENAI_", "JEV_")
_HOST_ENV_KEYS = frozenset({"AAF_WORKSPACE", "PLUGIN_ROOT", "PLUGIN_DATA"})


def _cli_env(env_extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(_HOST_ENV_PREFIXES) and k.upper() not in _HOST_ENV_KEYS
    }
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT), **(env_extra or {})})
    return env


def _run_cli(workspace: Path, *argv: str, env_extra: dict[str, str] | None = None, stdin_text: str | None = None) -> tuple[int, dict[str, Any]]:
    done = subprocess.run(
        [*LAUNCHER, "--workspace", str(workspace), *argv],
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        cwd=str(ROOT),
        env=_cli_env(env_extra),
    )
    payload = json.loads(done.stdout) if done.stdout.strip() else {}
    return done.returncode, payload


def _mcp_rpc(server: ArchitectMcpServer, tool: str, arguments: dict[str, Any] | None = None) -> tuple[bool, dict[str, Any]]:
    resp = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments or {}}}
    )
    assert resp is not None and "result" in resp, resp
    res = resp["result"]
    return bool(res.get("isError")), dict(res.get("structuredContent") or {})


def project(root: Path) -> Path:
    """A corpus project the frame conditions settle (M2-02), so the reviewer rail (MCP only, D-17) is not involved."""
    return materialize(CORPUS, root.parent / root.name)


class CliMcpEquivalenceTests(unittest.TestCase):
    def test_the_same_project_gives_the_same_state_and_job_at_every_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cli_root, mcp_root = project(Path(tmp) / "cli"), project(Path(tmp) / "mcp")
            write_document_language("en", cli_root)
            write_document_language("en", mcp_root)
            driver = HostDriver(mcp_root)
            # M2-04: Stage 0 asks the `contexts` question first; both bindings get the same scripted answer.
            answer = scripted_contexts(CORPUS)
            mcp = [driver.call("architect_run_start", goal="document it", profile="standard")]
            mcp.append(driver.reply("contexts", answer))
            mcp += [driver.call("architect_run_step") for _ in range(2)]
            _, first = cli_json("--workspace", str(cli_root), "start", "--harness", "dsh", "--goal", "document it", "--profile", "standard")
            cli = [first]
            cli.append(
                cli_json("--workspace", str(cli_root), *cli_answer_arguments(open_request(cli_root, "contexts"), answer))[1]
            )
            cli += [cli_json("--workspace", str(cli_root), "step")[1] for _ in range(2)]

            def shape(result: dict) -> tuple:
                return result["state"], result["action"].get("job_id")

            self.assertEqual([shape(r) for r in cli], [shape(r) for r in mcp])
            self.assertEqual([r["state"] for r in cli][1], "STAGE1_HARVESTING")
            self.assertEqual(cli[1]["action"]["action"], mcp[1]["action"]["action"])

    def test_ask_user_and_error_envelopes_match_between_cli_and_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cli_root, mcp_root = project(Path(tmp) / "cli"), project(Path(tmp) / "mcp")
            write_document_language("en", cli_root)
            write_document_language("en", mcp_root)
            answer = scripted_contexts(CORPUS)

            from tests.e2e.test_decision_ladder_flow import verdict_worker

            mcp_server = ArchitectMcpServer(mcp_root, harness="dsh")
            mcp_start = mcp_server.call_tool("architect_run_start", {"goal": "document it", "profile": "standard"})
            if mcp_start.get("state") == "STAGE0_PROBING" and (mcp_start.get("action") or {}).get("job_id") == "decide:DP-01":
                action = mcp_start["action"]
                lease = action.get("lease") or {}
                worker_res = verdict_worker()(action, mcp_root)
                mcp_server.call_tool(
                    "architect_job_complete",
                    {
                        "job_id": action["job_id"],
                        "agent_id": lease.get("agent_id") or action.get("target_agent") or "verdict-reviewer",
                        "payload": worker_res.payload,
                        "lease_token": lease,
                    },
                )
                mcp_start = mcp_server.call_tool("architect_run_step", {})
            cli_code, cli_start = _run_cli(cli_root, "start", "--harness", "dsh", "--goal", "document it", "--profile", "standard")
            for _ in range(2):
                q = (cli_start.get("action") or {}).get("question") or {}
                if q.get("question_id") != "DP-01-CLARIFICATION":
                    break
                choice = next(
                    (o["option_id"] for o in q["options"] if o["option_id"] in ("03-application", "api-architect")),
                    q["options"][0]["option_id"],
                )
                cli_code, cli_start = _run_cli(cli_root, *cli_answer_arguments(q, choice))
            self.assertEqual(cli_code, 0, cli_start)
            self.assertEqual(cli_start["state"], mcp_start["state"])

            # Unknown request id -> identical typed code + message + recovery + user_view
            mcp_err, mcp_unk = _mcp_rpc(mcp_server, "architect_ask_user", {"request_id": "req-missing", "option_id": "x"})
            cli_err_code, cli_unk = _run_cli(cli_root, "ask-user", "--request-id", "req-missing", "--option", "x")
            self.assertTrue(mcp_err)
            self.assertEqual(cli_err_code, 1)
            for doc in (mcp_unk, cli_unk):
                self.assertEqual(doc.get("status"), "ERROR", doc)
                self.assertEqual(doc.get("code"), "ERR-INTERACTION-UNKNOWN", doc)
                self.assertTrue(doc.get("message"), doc)
                self.assertTrue((doc.get("recovery") or {}).get("next_command"), doc)
                self.assertIsInstance(doc.get("user_view"), dict, doc)
            self.assertEqual(cli_unk["code"], mcp_unk["code"])
            self.assertEqual(cli_unk["recovery"]["next_command"], mcp_unk["recovery"]["next_command"])

            # Valid ask-user -> identical state and user_view
            mcp_req = open_request(mcp_root, "contexts")
            cli_req = open_request(cli_root, "contexts")
            mcp_ok = mcp_server.call_tool("architect_ask_user", {"request_id": mcp_req["request_id"], "text": answer})
            cli_ok_code, cli_ok = _run_cli(cli_root, *cli_answer_arguments(cli_req, answer))
            self.assertEqual(cli_ok_code, 0, cli_ok)
            self.assertEqual((cli_ok["state"], cli_ok["status"]), (mcp_ok["state"], mcp_ok["status"]))
            self.assertEqual(cli_ok["user_view"]["headline"], mcp_ok["user_view"]["headline"])
            self.assertEqual(cli_ok["user_view"]["progress"], mcp_ok["user_view"]["progress"])

    def test_verify_and_config_parity_between_cli_and_mcp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = project(Path(tmp) / "ws")
            clean = {"AAF_DECISION_RAIL": "", "AAF_SKILL_ROOTS": ""}

            # verify on uninitialized workspace carries user_view; missing folder carries typed error envelope
            v_code, v_doc = _run_cli(ws, "verify", str(ws), env_extra=clean)
            self.assertEqual(v_code, 1, v_doc)
            self.assertEqual(v_doc["status"], "NOT_VERIFIED")
            self.assertIsInstance(v_doc.get("user_view"), dict, v_doc)
            missing = Path(tmp) / "does-not-exist"
            m_code, m_doc = _run_cli(ws, "verify", str(missing), env_extra=clean)
            self.assertEqual(m_code, 2, m_doc)
            self.assertEqual(m_doc["status"], "ERROR")
            self.assertTrue(m_doc.get("code"), m_doc)
            self.assertTrue(m_doc.get("message"), m_doc)
            self.assertIsInstance(m_doc.get("recovery"), dict, m_doc)
            self.assertIsInstance(m_doc.get("user_view"), dict, m_doc)

            # config get / set vs MCP architect_doctor()["config"]
            c1_code, c1_doc = _run_cli(ws, "config", "get", env_extra=clean)
            self.assertEqual(c1_code, 0, c1_doc)
            self.assertIsInstance(c1_doc.get("user_view"), dict, c1_doc)
            with mock.patch.dict(os.environ, _cli_env(clean), clear=True):
                mcp_cfg_before = ArchitectMcpServer(ws).call_tool("architect_doctor", {})["config"]
            self.assertEqual(c1_doc["settings"], mcp_cfg_before["settings"])

            s_code, s_doc = _run_cli(ws, "config", "set", "decision-rail", "b", "--here", env_extra=clean)
            self.assertEqual(s_code, 0, s_doc)
            self.assertIsInstance(s_doc.get("user_view"), dict, s_doc)
            c2_code, c2_doc = _run_cli(ws, "config", "get", env_extra=clean)
            self.assertEqual(c2_code, 0, c2_doc)
            with mock.patch.dict(os.environ, _cli_env(clean), clear=True):
                mcp_cfg_after = ArchitectMcpServer(ws).call_tool("architect_doctor", {})["config"]
            self.assertEqual(c2_doc["settings"], mcp_cfg_after["settings"])

    def test_skills_list_and_error_parity_with_user_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            ws.mkdir()
            home = Path(tmp) / "home"
            home.mkdir()
            env_extra = {"AAF_SKILL_ROOTS": str(USER_SKILL_ROOT), "HOME": str(home), "USERPROFILE": str(home)}

            cli_code, cli_skills = _run_cli(ws, "skills", "list", env_extra=env_extra)
            self.assertEqual(cli_code, 0, cli_skills)
            self.assertEqual(cli_skills["status"], "SUCCESS")
            self.assertEqual(cli_skills["leaf_count"], 347)
            self.assertIsInstance(cli_skills.get("user_view"), dict, cli_skills)

            with mock.patch.dict(os.environ, _cli_env(env_extra), clear=True):
                mcp_server = ArchitectMcpServer(ws)
                mcp_skills = mcp_server.call_tool("architect_skill", {"action": "list"})
                mcp_inspect = mcp_server.call_tool("architect_skill", {"action": "inspect", "skill_id": "game-architect"})
                mcp_bad_err, mcp_bad = _mcp_rpc(mcp_server, "architect_skill", {"action": "bogus"})

            self.assertEqual(mcp_skills["total_frames"], cli_skills["leaf_count"])
            self.assertEqual(mcp_skills["roots"], cli_skills["roots"])
            self.assertEqual(mcp_skills["leaves"], cli_skills["leaves"])
            self.assertTrue(mcp_inspect["found"], mcp_inspect)
            self.assertEqual(mcp_inspect["frame"]["origin"], "env")
            self.assertEqual(mcp_inspect["frame"]["skill_id"], "game-architect")
            overridden_mcp = [f for f in mcp_skills["frames"] if f["overridden"]]
            overridden_cli = [r for r in cli_skills["leaves"] if r["overridden"]]
            self.assertEqual([f["id"] for f in overridden_mcp], [r["id"] for r in overridden_cli])

            cli_bad_code, cli_bad = _run_cli(ws, "skills", "bogus", env_extra=env_extra)
            self.assertEqual(cli_bad_code, 2, cli_bad)
            self.assertTrue(mcp_bad_err, mcp_bad)
            self.assertEqual(cli_bad["code"], "ERR-CONFIG-SETTING-UNKNOWN")
            self.assertEqual(mcp_bad["code"], cli_bad["code"])
            self.assertTrue(mcp_bad.get("message") and cli_bad.get("message"))
            self.assertIsInstance(mcp_bad.get("recovery"), dict)
            self.assertIsInstance(cli_bad.get("recovery"), dict)

    def test_control_repair_and_unknown_action_parity(self) -> None:
        from tests.e2e.test_decision_ladder_flow import verdict_worker

        with tempfile.TemporaryDirectory() as tmp:
            cli_ws, mcp_ws = project(Path(tmp) / "cli"), project(Path(tmp) / "mcp")
            write_document_language("en", cli_ws)
            write_document_language("en", mcp_ws)
            _, cli_s = _run_cli(cli_ws, "start", "--harness", "dsh", "--goal", "document it", "--profile", "standard")
            for _ in range(2):
                q = (cli_s.get("action") or {}).get("question") or {}
                if q.get("question_id") != "DP-01-CLARIFICATION":
                    break
                choice = next(
                    (o["option_id"] for o in q["options"] if o["option_id"] in ("03-application", "api-architect")),
                    q["options"][0]["option_id"],
                )
                _, cli_s = _run_cli(cli_ws, *cli_answer_arguments(q, choice))
            mcp_server = ArchitectMcpServer(mcp_ws, harness="dsh")
            mcp_s = mcp_server.call_tool("architect_run_start", {"goal": "document it", "profile": "standard"})
            if mcp_s.get("state") == "STAGE0_PROBING" and (mcp_s.get("action") or {}).get("job_id") == "decide:DP-01":
                action = mcp_s["action"]
                lease = action.get("lease") or {}
                worker_res = verdict_worker()(action, mcp_ws)
                mcp_server.call_tool(
                    "architect_job_complete",
                    {
                        "job_id": action["job_id"],
                        "agent_id": lease.get("agent_id") or action.get("target_agent") or "verdict-reviewer",
                        "payload": worker_res.payload,
                        "lease_token": lease,
                    },
                )
                mcp_server.call_tool("architect_run_step", {})

            # control repair parity
            c_rep_code, c_rep = _run_cli(cli_ws, "control", "repair")
            self.assertEqual(c_rep_code, 0, c_rep)
            m_rep = mcp_server.call_tool("architect_runs_control", {"action": "repair"})
            self.assertEqual((c_rep["status"], c_rep["action"]), (m_rep["status"], m_rep["action"]))
            self.assertEqual(c_rep["quarantined"], m_rep["quarantined"])
            self.assertIsInstance(c_rep.get("user_view"), dict, c_rep)
            self.assertIsInstance(m_rep.get("user_view"), dict, m_rep)

            # control bogus parity (single JSON document with ERR-CONTROL-ACTION-UNKNOWN)
            c_bad_code, c_bad = _run_cli(cli_ws, "control", "bogus")
            m_bad_err, m_bad = _mcp_rpc(mcp_server, "architect_runs_control", {"action": "bogus"})
            self.assertNotEqual(c_bad_code, 0)
            self.assertTrue(m_bad_err)
            self.assertEqual(c_bad.get("code"), "ERR-CONTROL-ACTION-UNKNOWN", c_bad)
            self.assertEqual(m_bad.get("code"), c_bad.get("code"), m_bad)
            self.assertTrue(c_bad.get("message") and m_bad.get("message"))
            self.assertIsInstance(c_bad.get("recovery"), dict)
            self.assertIsInstance(m_bad.get("recovery"), dict)
            self.assertIsInstance(c_bad.get("user_view"), dict)
            self.assertIsInstance(m_bad.get("user_view"), dict)

    def test_hooks_give_same_policy_and_user_view_across_claude_and_dsh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = project(Path(tmp) / "ws")
            write_document_language("en", ws)
            _run_cli(ws, "start", "--harness", "dsh", "--goal", "document it", "--profile", "standard")
            _run_cli(ws, "control", "stop")
            obs_code, obs = _run_cli(ws, "observe")
            self.assertEqual(obs_code, 0, obs)

            c_sess_code, c_sess = _run_cli(
                ws,
                "hook",
                "session-start",
                "--harness",
                "claude",
                stdin_text=json.dumps({"session_id": "s1", "cwd": str(ws), "hook_event_name": "SessionStart"}),
            )
            d_sess_code, d_sess = _run_cli(
                ws,
                "hook",
                "session-start",
                "--harness",
                "dsh",
                stdin_text=json.dumps({"cwd": str(ws)}),
            )
            self.assertEqual((c_sess_code, d_sess_code), (0, 0))
            self.assertIn(obs["user_view"]["headline"], c_sess["hookSpecificOutput"]["additionalContext"])
            self.assertIn(obs["user_view"]["headline"], d_sess["context"])

            c_deny_code, c_deny = _run_cli(
                ws,
                "hook",
                "pre-tool-use",
                "--harness",
                "claude",
                stdin_text=json.dumps(
                    {"session_id": "s1", "cwd": str(ws), "tool_name": "Write", "tool_input": {"file_path": "architecture/p.md"}}
                ),
            )
            d_deny_code, d_deny = _run_cli(
                ws,
                "hook",
                "pre-tool-use",
                "--harness",
                "dsh",
                stdin_text=json.dumps({"cwd": str(ws), "name": "write", "arguments": {"path": "architecture/p.md"}}),
            )
            self.assertEqual(c_deny_code, 2)
            self.assertEqual(d_deny_code, 0)
            self.assertEqual(c_deny["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(d_deny["decision"], "deny")
            self.assertEqual(d_deny["policy_id"], "POL-RUN-STOPPED")
            self.assertIn("POL-RUN-STOPPED", c_deny["hookSpecificOutput"]["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
