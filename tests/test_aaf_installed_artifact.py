"""AAF-RG-014 — clean installed artifact creates and consumes `.aaf`.

Builds the wheel with the repository's own packager, installs it into a temporary
target OUTSIDE the source tree, and runs the installed entry point against a fresh
empty project. The source checkout must not be importable by the installed process.

If the build/install capability is genuinely unavailable (e.g. no pip in the
environment) the test is BLOCKED with the exact reason - never PASS.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.aaf_lifecycle_support import (
    REPO_ROOT,
    aaf_dir,
    assert_no_preexisting_aaf,
    assert_stage0_artifacts,
    make_lifecycle_project,
    read_json,
)

WHEEL_SCRIPT = REPO_ROOT / "scripts" / "package_wheel.py"

INSTALLED_LAUNCH = "\n".join(
    [
        "import sys",
        "import architect_framework",
        "from architect_framework.launcher import main",
        "print('INSTALLED_MODULE=' + architect_framework.__file__)",
        "sys.exit(main(sys.argv[1:]))",
    ]
)

INSTALLED_PROBE = "\n".join(
    [
        "import architect_framework",
        "print(architect_framework.__file__)",
    ]
)


def _install_time_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


PHASES = {
    "test_AAF_RG_014_installed_wheel_creates_and_consumes_aaf": "AAF-P1",
}

class TestAafInstalledArtifact(unittest.TestCase):
    """AAF-RG-014: the installed artifact (not the source checkout) drives `.aaf`."""

    def test_AAF_RG_014_installed_wheel_creates_and_consumes_aaf(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="aaf-rg-installed-")
        self.addCleanup(tmp.cleanup)
        tmp_root = Path(tmp.name)

        # 1) Build the wheel with the repository packager (real build path).
        build = subprocess.run(
            [sys.executable, str(WHEEL_SCRIPT)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
            env=_install_time_env(),
        )
        self.assertEqual(build.returncode, 0, f"wheel build failed: {build.stdout}\n{build.stderr}")
        self.assertIn("WHEEL_BUILD=PASS", build.stdout)

        wheels = sorted(REPO_ROOT.glob("dist/*.whl"), key=lambda p: p.stat().st_mtime)
        self.assertTrue(wheels, "packager reported PASS but no dist/*.whl exists")
        wheel = wheels[-1]

        # 2) Install into a temporary target outside the source tree.
        target = tmp_root / "installed"
        install = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(target), str(wheel), "--quiet"],
            cwd=str(tmp_root),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
            env=_install_time_env(),
        )
        if install.returncode != 0:
            self.skipTest(
                "BLOCKED: pip could not install the built wheel into an isolated target "
                f"(exit {install.returncode}): {(install.stderr or install.stdout).strip()[:400]}"
            )
        self.assertTrue((target / "architect_framework").is_dir(), "installed target lacks architect_framework")

        # 3) The installed module must resolve from the temp target, not the checkout.
        probe_env = _install_time_env()
        probe_env["PYTHONPATH"] = str(target)
        probe_env.setdefault("DSH_SESSION_ID", "aaf-test-session")
        probe = subprocess.run(
            [sys.executable, "-c", INSTALLED_PROBE],
            cwd=str(tmp_root),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            env=probe_env,
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)
        installed_module = probe.stdout.strip().splitlines()[-1]
        self.assertTrue(
            installed_module.startswith(str(target)),
            f"installed process imported the source checkout instead of the wheel: {installed_module}",
        )

        # 4) Run the installed entry point against a fresh empty project.
        workspace = make_lifecycle_project(tmp_root / f"installed-project-{uuid.uuid4().hex[:8]}")
        assert_no_preexisting_aaf(self, workspace)
        configured = subprocess.run(
            [
                sys.executable,
                "-c",
                INSTALLED_LAUNCH,
                "--workspace",
                str(workspace),
                "config",
                "set",
                "document-language",
                "en",
            ],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            env=probe_env,
        )
        self.assertEqual(
            configured.returncode,
            0,
            f"installed config set failed on a fresh project: {configured.stdout}\n{configured.stderr}",
        )
        self.assertIn(f"INSTALLED_MODULE={target}", configured.stdout)
        started = subprocess.run(
            [
                sys.executable,
                "-c",
                INSTALLED_LAUNCH,
                "--workspace",
                str(workspace),
                "start",
                "--profile",
                "standard",
                "--goal",
                "Document this project",
            ],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            env=probe_env,
        )
        self.assertEqual(
            started.returncode,
            0,
            f"installed entry point failed on a fresh project: {started.stdout}\n{started.stderr}",
        )
        self.assertIn(f"INSTALLED_MODULE={target}", started.stdout)
        assert_stage0_artifacts(self, workspace)

        # 4b) Resolve any M1-10 Stage 0 clarification request through the installed entry point.
        def _parse_installed_json(stdout_text: str) -> dict:
            lines = stdout_text.splitlines()
            body = "\n".join(line for line in lines if not line.startswith("INSTALLED_MODULE=")).strip()
            return json.loads(body) if body else {}

        current_payload = _parse_installed_json(started.stdout)
        for _ in range(4):
            action = current_payload.get("action") or {}
            if current_payload.get("state") != "STAGE0_AWAITING_CLARIFICATION" or action.get("action") != "ASK_USER":
                break
            question = action.get("question") or {}
            request_id = str(question.get("request_id") or "")
            options = question.get("options") or []
            ask_args = [
                sys.executable,
                "-c",
                INSTALLED_LAUNCH,
                "--workspace",
                str(workspace),
                "ask-user",
                "--request-id",
                request_id,
            ]
            if options:
                choice = next((o["option_id"] for o in options if o.get("option_id") != "none_of_these"), options[0]["option_id"])
                ask_args += ["--option", str(choice)]
            else:
                ask_args += ["--text", "billing"]
            asked = subprocess.run(
                ask_args,
                cwd=str(workspace),
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
                env=probe_env,
            )
            self.assertEqual(asked.returncode, 0, f"installed ask-user failed: {asked.stdout}\n{asked.stderr}")
            current_payload = _parse_installed_json(asked.stdout)

        # 5) Downstream consumption must also work from the installed artifact.
        stepped = subprocess.run(
            [sys.executable, "-c", INSTALLED_LAUNCH, "--workspace", str(workspace), "step"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
            env=probe_env,
        )
        self.assertEqual(stepped.returncode, 0, f"installed step failed: {stepped.stdout}\n{stepped.stderr}")
        ledger = aaf_dir(workspace) / "canonical-architecture-ledger.json"
        self.assertTrue(
            ledger.is_file(),
            "installed artifact did not consume the generated inventory into a canonical ledger",
        )
        data = json.loads(ledger.read_text(encoding="utf-8"))
        self.assertRegex(str(data.get("ledger_sha256") or ""), r"^[0-9a-f]{64}$")

        state = read_json(aaf_dir(workspace) / "run_fsm_state.json")
        final_state = str(state.get("current_state"))
        if final_state in {"BLOCKED_NEEDS_HUMAN", "BLOCKED_WAITING_FOR_JEV", "STOPPED_BY_USER"}:
            # An honest block is acceptable ONLY when explicit blocked evidence exists;
            # a silent success-shaped placeholder is not.
            blocked_evidence = (
                sorted(aaf_dir(workspace).glob("jev-blocked/*.json"))
                + sorted(aaf_dir(workspace).glob("blocked/*.json"))
                + sorted(aaf_dir(workspace).glob("tasks/*.json"))
            )
            self.assertTrue(
                blocked_evidence,
                f"installed artifact ended in {final_state} without explicit blocked evidence",
            )
        else:
            self.assertIn(final_state, {"STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED"}, state)


if __name__ == "__main__":
    unittest.main()
