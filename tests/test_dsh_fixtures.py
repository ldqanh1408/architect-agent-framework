"""P02-26: the DSH fixtures are recordings of what the Cordis extension points handed the spike plugin on DSH 0.2.1-rc.4.

They also pin what the hook protocol needs from them (SPEC_23 S23.3): the call identity, the subagent marker and the key that links a
pre-execute decision to the guard of the same call.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from typing import Any

from architect_framework.interfaces import hook_protocol as hp

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "hooks" / "dsh"
KEYS = ("object", "token", "rootCallId", "callId")


def docs() -> dict[str, dict[str, Any]]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(FIXTURES.glob("*.json"))}


def hook_payload(exec_view: dict[str, Any]) -> dict[str, Any]:
    """The call shape the plugin sends to `architect-runtime hook pre-tool-use --harness dsh` (SPEC_23 S23.3 #2), built from a recorded exec."""
    agent = exec_view.get("agent") or {}
    meta = agent.get("sessionMeta") or {}
    payload: dict[str, Any] = {"callId": exec_view["callId"], "name": exec_view["name"], "arguments": {}}
    if agent:
        payload["agent"] = {"id": agent["id"], "origin": meta.get("origin"), "delegationDepth": meta.get("delegationDepth")}
    return payload


class RecordedDshFixtureTests(unittest.TestCase):
    def test_every_fixture_says_where_it_came_from(self) -> None:
        found = docs()
        self.assertGreaterEqual(len(found), 15)
        for name, doc in found.items():
            with self.subTest(fixture=name):
                self.assertEqual(doc["dsh_version"], "0.2.1-rc.4")
                self.assertRegex(doc["recorded_on"], r"^\d{4}-\d{2}-\d{2}$")
                self.assertIn("spike plugin", doc["recorded_by"])
                self.assertEqual(doc["event"], name)

    def test_no_person_or_machine_name_and_no_argument_value_is_kept(self) -> None:
        for path in FIXTURES.glob("*.json"):
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(?i)Users[/\\]{1,2}[A-Za-z0-9_.-]+[/\\]", path.name)
            self.assertNotIn("FAKE-spike", text)

    def test_a_plugin_call_exposes_the_registry_token_and_no_parent_agent(self) -> None:
        exec_view = docs()["pre-execute-write"]["payload"]["exec"]
        self.assertTrue(exec_view["hasToken"])
        self.assertEqual(exec_view["tokenDescription"], "dsh.tool.execution")
        self.assertIn("rootCallId", exec_view["keys"])
        self.assertEqual(docs()["pre-execute-write"]["payload"]["argKeys"], ["file_path", "content"])

    def test_the_agent_object_has_only_an_id_and_the_subagent_facts_are_in_its_session_header(self) -> None:
        """P02-23 read `parentAgent` as a property of Agent; it is a creation option. The marker is `session.header.origin`."""
        child = docs()["pre-execute-write-by-subagent"]["payload"]["exec"]["agent"]
        self.assertEqual((child["parentAgentProperty"], child["agentKeysWithParent"]), (None, []))
        self.assertEqual((child["sessionMeta"]["origin"], child["sessionMeta"]["delegationDepth"]), ("subagent", 1))
        root = docs()["agent-created-root"]["payload"]["agent"]["view"]
        self.assertEqual((root["sessionMeta"]["origin"], root["sessionMeta"]["delegationDepth"]), (None, None))

    def test_the_hook_protocol_reads_a_recorded_call_as_leader_or_subagent(self) -> None:
        leader = hp.normalize("dsh", "pre-tool-use", hook_payload(docs()["pre-execute-write"]["payload"]["exec"]))
        helper = hp.normalize("dsh", "pre-tool-use", {**hook_payload(docs()["pre-execute-write-by-subagent"]["payload"]["exec"]), "agent": hook_payload(docs()["pre-execute-write-by-subagent"]["payload"]["exec"])["agent"]})
        self.assertEqual((leader.tool_name, leader.is_subagent, leader.agent_id), ("write", False, None))
        self.assertEqual((helper.tool_name, helper.is_subagent, helper.parent_agent_id), ("write", True, None))
        self.assertEqual(hp.marker_kind("dsh"), "plugin_agent_identity")

    def test_the_mcp_tool_name_pre_execute_sees_is_server_and_tool_between_double_underscores(self) -> None:
        name = docs()["pre-execute-mcp"]["payload"]["exec"]["name"]
        self.assertRegex(name, r"^mcp__[A-Za-z0-9_-]+__[A-Za-z0-9_-]+$")
        self.assertEqual(name, "mcp__probe__probe_echo")
        self.assertTrue(hp._is_job_complete("mcp__architect-runtime__architect_job_complete"))

    def test_the_guard_runs_after_the_listener_and_every_key_finds_the_decision_of_a_root_call(self) -> None:
        for name in ("guard-found-write", "guard-found-mcp", "guard-found-write-by-subagent"):
            with self.subTest(fixture=name):
                payload = docs()[name]["payload"]
                self.assertTrue(payload["listenerRanBefore"], "the pre-execute listener had already stored its decision when the guard ran")
                self.assertEqual({key for key in KEYS if payload["found"][key]}, set(KEYS))
        self.assertEqual(docs()["guard-found-write"]["payload"]["exec"]["rootCallId"], docs()["guard-found-write"]["payload"]["exec"]["callId"])

    def test_a_call_without_a_stored_decision_is_refused_by_the_guard_and_a_deny_never_reaches_it(self) -> None:
        payload = docs()["guard-not-found"]["payload"]
        self.assertFalse(any(payload["found"].values()))
        denied = docs()["tool-result-denied-by-guard"]["payload"]
        self.assertFalse(denied["file_exists"])
        self.assertIn("fail closed", denied["reason"])
        listener = docs()["tool-result-denied-by-listener"]["payload"]
        self.assertFalse(listener["file_exists"])
        self.assertEqual(listener["reason"], "AAF-SPIKE-DENY by the pre-execute listener")
        self.assertIn('"info":{"policy_id":"POL-SPIKE"}', listener["resultText"])

    def test_a_model_run_confirms_the_subagent_marker_and_the_mcp_call_on_the_root_agent(self) -> None:
        """Fixtures `*-model` were recorded in a real DSH web run where the model made the calls (P02-26 steps 5 and 6)."""
        found = docs()
        root_mcp = found["pre-execute-mcp-model"]["payload"]["exec"]
        self.assertEqual(root_mcp["name"], "mcp__probe__probe_echo")
        self.assertIsNone(root_mcp["agent"]["sessionMeta"]["origin"], "an MCP call by the root agent carries the root agent, with no subagent marker")
        self.assertEqual(found["pre-execute-subagent-tool-model"]["payload"]["exec"]["name"], "subagent")
        child = found["agent-created-subagent-model"]["payload"]["agent"]["view"]
        self.assertEqual((child["sessionMeta"]["origin"], child["sessionMeta"]["delegationDepth"]), ("subagent", 1))
        self.assertEqual((child["parentAgentProperty"], child["agentKeysWithParent"]), (None, []))
        own = found["pre-execute-by-subagent-model"]["payload"]["exec"]
        self.assertEqual(own["agent"]["id"], child["id"], "the child's own tool call carries the child agent")
        for name in ("guard-mcp-model", "guard-subagent-tool-model", "guard-by-subagent-model"):
            self.assertEqual({key for key in KEYS if found[name]["payload"]["found"][key]}, set(KEYS), name)
        # the same recorded calls read through the hook protocol: the child is a helper, the root is the leader
        leader = hp.normalize("dsh", "pre-tool-use", hook_payload(root_mcp))
        helper = hp.normalize("dsh", "pre-tool-use", hook_payload(own))
        self.assertEqual((leader.is_subagent, helper.is_subagent), (False, True))
        # the subagent wrote its file with `pwsh`, not `write`: a write-class set that lacks it would let a helper write unseen
        self.assertEqual(own["name"], "pwsh")
        self.assertIn("pwsh", hp.write_tools("dsh"))

    def test_the_prompt_section_is_visible_and_unload_leaves_nothing(self) -> None:
        self.assertIn("aaf-spike", docs()["assemble"]["payload"]["sectionNames"])
        self.assertTrue(docs()["assemble"]["payload"]["hasText"])
        after = docs()["after-unload"]["payload"]
        self.assertEqual((after["sectionBefore"], after["sectionAfter"]), (True, False))
        self.assertTrue(re.search(r"ok", json.dumps(docs()["unload"]["payload"]["attempts"])))


if __name__ == "__main__":
    unittest.main()
