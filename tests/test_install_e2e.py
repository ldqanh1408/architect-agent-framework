"""M6-02 / GJ-7 (tier T4): the product installs and runs outside the source tree.

Two artifacts are exercised from clean directories: the wheel in a fresh venv (CLI, MCP and Console as separate
test classes) and the plugin bundle extracted as a host would install it (D-15: the primary distributable).
A prerequisite that is missing (no venv, no install mode that works) marks the class skipped with the reason.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from tests.install_support import (
    InstalledWheel,
    InstallBlocked,
    clean_env,
    driver_copy,
    extracted_bundle,
    installed_wheel,
    last_json,
    run,
    sample_project,
    temp_dir,
)
from tests.package_support import REPO_ROOT, project_metadata

VERSION = str(project_metadata()["version"])
PROBE = (
    "import json,sys,architect_framework;print(json.dumps({'module':architect_framework.__file__,'sys_path':sys.path}))"
)


def assert_outside_source(case: unittest.TestCase, probe: dict[str, Any], expected_under: Path) -> None:
    module = Path(probe["module"]).resolve()
    case.assertTrue(module.is_relative_to(expected_under.resolve()), f"{module} is not under {expected_under}")
    case.assertFalse(module.is_relative_to(REPO_ROOT.resolve()), f"imported the source tree: {module}")
    for entry in probe["sys_path"]:
        if os.path.isabs(entry):  # the base interpreter's editable-install path hook is not a directory entry
            case.assertFalse(
                Path(entry).resolve().is_relative_to(REPO_ROOT.resolve()), f"sys.path holds the source tree: {entry}"
            )


def rpc(process: subprocess.CompletedProcess[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in process.stdout.splitlines() if line.startswith("{")]


MCP_REQUESTS = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "architect_doctor", "arguments": {}}},
]


def serve_console(command: list[str], cwd: Path, env: dict[str, str], port: int) -> subprocess.Popen[str]:
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.time() + 60
    while time.time() < deadline:
        if process.poll() is not None:
            raise AssertionError(f"console exited early: {process.stderr.read() if process.stderr else ''}")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2).read()
            return process
        except OSError:
            time.sleep(0.5)
    process.kill()
    raise AssertionError("console did not answer /healthz within 60 s")


def fetch(port: int, route: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{route}", timeout=30) as response:
        return response.status, response.read()


class _WheelCase(unittest.TestCase):
    wheel: InstalledWheel

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.wheel = installed_wheel()
        except InstallBlocked as exc:
            raise unittest.SkipTest(f"BLOCKED clean install: {exc}") from exc
        cls.work = temp_dir("aaf-work-")

    def project(self, name: str) -> Path:
        return sample_project(temp_dir(f"aaf-{name}-"))


class WheelInstallTests(_WheelCase):
    def test_the_import_resolves_to_the_installed_wheel(self) -> None:
        probe = last_json(run([str(self.wheel.python), "-c", PROBE], cwd=self.work).stdout)
        assert_outside_source(self, probe, self.wheel.site_packages)

    def test_the_installed_dist_info_carries_the_version_and_entry_points(self) -> None:
        dist = next(self.wheel.site_packages.glob("architect_agent_framework-*.dist-info"))
        self.assertEqual(dist.name, f"architect_agent_framework-{VERSION}.dist-info")
        entry_points = (dist / "entry_points.txt").read_text(encoding="utf-8")
        self.assertIn("architect-cli", entry_points)
        self.assertTrue(self.wheel.tool("architect-cli").is_file() and self.wheel.tool("architect-runtime").is_file())


class WheelCliSmokeTests(_WheelCase):
    def test_version_and_doctor_from_the_installed_cli(self) -> None:
        cli = str(self.wheel.tool("architect-cli"))
        version = run([cli, "--version"], cwd=self.work)
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertIn(VERSION, version.stdout + version.stderr)
        doctor = run([cli, "--workspace", str(self.project("doctor")), "doctor"], cwd=self.work)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertEqual(json.loads(doctor.stdout)["status"], "HEALTHY")

    def test_start_and_step_create_the_workspace_state_from_the_installed_cli(self) -> None:
        cli = str(self.wheel.tool("architect-cli"))
        project = self.project("start")
        self.assertFalse((project / ".aaf").exists())
        started = run(
            [cli, "--workspace", str(project), "start", "--harness", "dsh", "--goal", "document this project"],
            cwd=self.work,
        )
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertTrue((project / ".aaf").is_dir())
        stepped = run([cli, "--workspace", str(project), "step", "--harness", "dsh"], cwd=self.work)
        self.assertEqual(stepped.returncode, 0, stepped.stdout + stepped.stderr)


class WheelMcpSmokeTests(_WheelCase):
    def test_the_installed_mcp_server_answers_initialize_list_and_doctor_over_stdio(self) -> None:
        stdin = "".join(json.dumps(r) + "\n" for r in MCP_REQUESTS)
        project = self.project("mcp")
        done = run(
            [str(self.wheel.tool("architect-runtime")), "--workspace", str(project), "mcp"], cwd=self.work, stdin=stdin
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = {message["id"]: message for message in rpc(done)}
        self.assertEqual(set(answers), {1, 2, 3}, done.stdout[:400])
        self.assertEqual(answers[1]["result"]["serverInfo"]["version"], VERSION)
        names = {tool["name"] for tool in answers[2]["result"]["tools"]}
        self.assertTrue(
            {"architect_run_start", "architect_run_step", "architect_doctor"} <= names and "architect_console_url" not in names, names
        )
        self.assertEqual(answers[3]["result"]["structuredContent"]["status"], "HEALTHY")


@pytest.mark.timeout(1200)
class Gj7InstalledWheelJourneyTests(_WheelCase):
    def test_a_fresh_project_reaches_finalized_done_with_the_installed_wheel(self) -> None:
        driver = driver_copy()
        done = run([str(self.wheel.python), "-m", "tests.e2e.installed_gj7_run"], cwd=driver, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-1500:])
        result = last_json(done.stdout)
        assert_outside_source(self, result, self.wheel.site_packages)
        self.assertEqual(
            (result["status"], result["state"], result["core_assurance"]), ("FINALIZED", "FINALIZED_DONE", "PASS")
        )
        self.assertTrue(result["receipt_id"] and result["seal_signature"])
        self.assertGreater(result["pages"], 0)


class _BundleCase(unittest.TestCase):
    plugin: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.plugin = extracted_bundle()
        cls.work = temp_dir("aaf-bundle-work-")

    def launcher(self, *args: str) -> list[str]:
        return [sys.executable, str(self.plugin / "scripts" / "architect_runtime.py"), "--bootstrap", *args]


class BundleInstallTests(_BundleCase):
    def test_the_launcher_imports_the_package_from_the_bundle(self) -> None:
        probe = last_json(
            run([sys.executable, "-c", PROBE], cwd=self.work, env=clean_env(PYTHONPATH=str(self.plugin))).stdout
        )
        assert_outside_source(self, probe, self.plugin)

    def test_doctor_from_the_bundle_launcher_is_healthy(self) -> None:
        project = sample_project(temp_dir("aaf-bundle-doctor-"))
        doctor = run(self.launcher("--workspace", str(project), "doctor"), cwd=self.work)
        self.assertEqual(doctor.returncode, 0, doctor.stdout + doctor.stderr)
        self.assertEqual(json.loads(doctor.stdout)["status"], "HEALTHY")

    def test_the_mcp_server_named_by_the_host_config_answers_over_stdio(self) -> None:
        config = json.loads((self.plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["architect-runtime"]
        self.assertTrue(any(arg.endswith("scripts/architect_runtime.py") for arg in config["args"]))
        project = sample_project(temp_dir("aaf-bundle-mcp-"))
        stdin = "".join(json.dumps(r) + "\n" for r in MCP_REQUESTS)
        done = run(self.launcher("--workspace", str(project), "mcp"), cwd=self.work, stdin=stdin)
        self.assertEqual(done.returncode, 0, done.stderr)
        answers = {message["id"]: message for message in rpc(done)}
        self.assertEqual(answers[3]["result"]["structuredContent"]["status"], "HEALTHY")

@pytest.mark.timeout(1200)
class Gj7BundleJourneyTests(_BundleCase):
    def test_a_fresh_project_reaches_finalized_done_from_the_installed_plugin_bundle(self) -> None:
        driver = driver_copy()
        env = clean_env(PYTHONPATH=str(self.plugin))
        done = run([sys.executable, "-m", "tests.e2e.installed_gj7_run"], cwd=driver, env=env, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout[-1500:] + done.stderr[-1500:])
        result = last_json(done.stdout)
        assert_outside_source(self, result, self.plugin)
        self.assertEqual(
            (result["status"], result["state"], result["core_assurance"]), ("FINALIZED", "FINALIZED_DONE", "PASS")
        )
        self.assertTrue(result["receipt_id"] and result["seal_signature"])


if __name__ == "__main__":
    unittest.main()
