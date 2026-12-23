"""Harness truth (D-09, task M1-07): session signals only, explicit choice wins, ambiguity is unknown."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from architect_framework.domain.errors import SchemaError
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from architect_framework.interfaces.bootstrap import harness_support
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parent.parent
DESCRIPTORS = {
    p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in (ROOT / "contracts" / "harnesses").glob("*.yml")
}


class DetectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name)
        self.registry = HarnessRegistry(ROOT, self.workspace)

    def detect(self, env: dict[str, str]):
        return self.registry.detect_with_details(environ=env, workspace_root=self.workspace)

    def test_no_descriptor_uses_an_install_location_as_a_detection_signal(self) -> None:
        for harness_id, descriptor in DESCRIPTORS.items():
            homes = [v for v in descriptor.get("detect_env_vars") or [] if v.endswith("_HOME")]
            self.assertEqual(homes, [], harness_id)

    def test_an_install_location_variable_alone_detects_nothing_named(self) -> None:
        for env in ({"HERMES_HOME": "/opt/hermes"}, {"DSH_HOME": "/opt/dsh"}):
            harness_id, source, signals = self.detect(env)
            self.assertNotIn(harness_id, {"hermes", "dsh"}, env)
            self.assertIn(source, {"fallback", "unknown"})

    def test_a_session_signal_detects_its_host(self) -> None:
        harness_id, source, signals = self.detect({"DSH_SESSION_ID": "s1"})
        self.assertEqual((harness_id, source), ("dsh", "detected"))
        self.assertEqual(signals, ["DSH_SESSION_ID"])

    def test_two_hosts_signalling_at_once_are_ambiguous_even_if_one_has_more_signals(self) -> None:
        env = {"DSH_SESSION_ID": "s1", "CLAUDE_PLUGIN_ROOT": "/p"}
        with self.assertRaises(SchemaError) as caught:
            self.detect(env)
        self.assertEqual(caught.exception.code, "ERR-HARNESS-AMBIGUOUS")

    def test_an_explicit_harness_wins_over_every_signal(self) -> None:
        env = {"DSH_SESSION_ID": "s1", "CLAUDE_PLUGIN_ROOT": "/p"}
        harness_id, source, signals = self.registry.detect_with_details(
            environ=env, workspace_root=self.workspace, explicit="codex"
        )
        self.assertEqual((harness_id, source, signals), ("codex", "explicit", ["--harness"]))

    def test_an_unknown_explicit_harness_is_refused(self) -> None:
        with self.assertRaises(SchemaError):
            self.registry.detect_with_details(environ={}, workspace_root=self.workspace, explicit="nope")

    def test_the_server_reports_ambiguity_as_unknown_never_as_a_named_host(self) -> None:
        import os
        from unittest.mock import patch

        env = {**os.environ, "DSH_SESSION_ID": "s1", "CLAUDE_PLUGIN_ROOT": "/p"}
        with patch.dict(os.environ, env, clear=True):
            server = ArchitectMcpServer(self.workspace)
        self.assertIsNone(server.active_harness_id)
        self.assertEqual(server.harness_detection_source, "unknown")

    def test_the_server_takes_an_explicit_harness(self) -> None:
        server = ArchitectMcpServer(self.workspace, harness="codex")
        self.assertEqual((server.active_harness_id, server.harness_detection_source), ("codex", "explicit"))


HOST_SIGNAL_PREFIXES = (
    "CLAUDE", "CODEX", "DSH_", "HERMES", "OPENCODE", "CURSOR", "GEMINI",
    "AGY_", "ANTIGRAVITY_", "PLUGIN_", "CODEX_", "OPENAI_",
)


def _doctor(workspace: Path, *flags: str) -> dict:
    """`doctor` as a person runs it in a folder that holds three host folders, with no host session signal set."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(HOST_SIGNAL_PREFIXES)}
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--workspace", str(workspace), "doctor", *flags],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=180,
    )
    return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"stderr": proc.stderr}


class DoctorHarnessFlagTests(unittest.TestCase):
    """S25.4 (P05-27): ERR-HARNESS-AMBIGUOUS says "Name the harness explicitly with --harness"; doctor now takes it."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name)
        for host in (".claude", ".codex", ".dsh"):
            (self.workspace / host).mkdir()

    def test_without_the_flag_three_host_folders_stay_ambiguous(self) -> None:
        self.assertEqual(_doctor(self.workspace).get("code"), "ERR-HARNESS-AMBIGUOUS")

    def test_the_flag_names_the_host_explicitly(self) -> None:
        result = _doctor(self.workspace, "--harness", "dsh")
        self.assertNotEqual(result.get("code"), "ERR-HARNESS-AMBIGUOUS", result)
        settings = {s["setting"]: s["value"] for s in result["config"]["settings"]}
        self.assertEqual((settings["harness.id"], settings["harness.detection_source"]), ("dsh", "explicit"))

    def test_an_unknown_host_is_refused(self) -> None:
        self.assertEqual(_doctor(self.workspace, "--harness", "nope").get("code"), "ERR-INVALID-HARNESS")


class SupportLabelTests(unittest.TestCase):
    def test_support_level_never_disagrees_with_conformance(self) -> None:
        for harness_id, descriptor in DESCRIPTORS.items():
            conformance = descriptor["dispatch_strategy"]["conformance"]
            for source in ("detected", "explicit"):
                profile = harness_support(descriptor, {}, source)
                self.assertEqual(
                    profile, {"conformance": conformance, "support_level": conformance}, (harness_id, source)
                )

    def test_a_fallback_or_unknown_host_is_unknown_on_both_labels(self) -> None:
        for source in ("fallback", "unknown"):
            profile = harness_support(DESCRIPTORS["generic"], {}, source)
            self.assertEqual(profile, {"conformance": "unknown", "support_level": "unknown"})


if __name__ == "__main__":
    unittest.main()
