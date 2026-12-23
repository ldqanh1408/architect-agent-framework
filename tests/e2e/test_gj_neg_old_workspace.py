from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from tests.e2e.host_driver import HostDriver

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "workspaces"
NEWER_PLUGIN_PHRASE = "This folder was used with a newer version of the plugin; update the plugin"


def _copy_fixture(name: str, dest: Path) -> Path:
    shutil.copytree(FIXTURES_DIR / name, dest)
    staged = dest / "state"
    if staged.is_dir():
        shutil.move(str(staged), str(dest / ".aaf"))
    return dest


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _mcp_call(driver: HostDriver, tool: str, **arguments: Any) -> dict[str, Any]:
    return driver.rpc("tools/call", {"name": tool, "arguments": arguments})


def test_gj_neg_12_v5_dev_valid_accepted_through_run_start_and_doctor(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "v5_dev_valid")
    driver = HostDriver(ws, host_shape="one_call", harness="dsh")

    doctor_rpc = _mcp_call(driver, "architect_doctor")
    assert doctor_rpc.get("isError") is False
    doctor = doctor_rpc["structuredContent"]
    assert doctor["status"] == "HEALTHY", doctor
    assert doctor["workspace_schema"]["valid"] is True

    start_rpc = _mcp_call(driver, "architect_run_start", goal="Valid 5.0.0-dev workspace e2e")
    assert start_rpc.get("isError") is False
    started = start_rpc["structuredContent"]
    assert started["status"] == "STARTED", started


def test_gj_neg_12_v5_dev_invalid_refused_and_workspace_left_byte_identical(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_invalid", tmp_path / "v5_dev_invalid")
    before = _snapshot(ws)
    driver = HostDriver(ws, host_shape="one_call", harness="dsh")

    start_rpc = _mcp_call(driver, "architect_run_start", goal="Attempt start on invalid 5.0.0-dev workspace")
    assert start_rpc.get("isError") is True
    err = start_rpc["structuredContent"]
    assert err["status"] == "ERROR"
    assert err["code"] == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
    assert NEWER_PLUGIN_PHRASE not in err["user_view"]["headline"]

    doctor_rpc = _mcp_call(driver, "architect_doctor")
    doctor = doctor_rpc["structuredContent"]
    assert doctor["status"] == "UNHEALTHY"
    ws_schema = doctor["workspace_schema"]
    assert ws_schema["valid"] is False
    assert ws_schema["newer_plugin"] is False

    doctor_text = json.dumps(doctor)
    for bad_schema in ("aaf-workspace/v0-dev", "aaf-pipeline-state/v0-dev", "aaf-run-index/v0-dev"):
        assert bad_schema in doctor_text

    assert _snapshot(ws) == before
    assert not (ws / ".aaf" / "derived").exists()
    assert not (ws / ".aaf" / "run.lock").exists()


def test_gj_neg_12_newer_plugin_workspace_refused_with_plain_update_message_and_byte_identical(
    tmp_path: Path,
) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "newer_plugin")
    (ws / ".aaf" / "workspace.json").write_text(
        json.dumps(
            {
                "schema_version": "aaf-workspace/v2",
                "project_slug": "newer-plugin-project",
                "plugin_version": "2.0.0",
                "harness": "claude-code",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ws / ".aaf" / "pipeline-state.json").write_text(
        json.dumps(
            {
                "schema_version": "aaf-pipeline-state/v2",
                "authority": "RunFSM",
                "run_id": "run-20990101T000000Z-20000001",
                "state": "UNINITIALIZED",
                "state_revision": 1,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    before = _snapshot(ws)
    driver = HostDriver(ws, host_shape="one_call", harness="dsh")

    start_rpc = _mcp_call(driver, "architect_run_start", goal="Attempt start on newer-plugin workspace")
    assert start_rpc.get("isError") is True
    err = start_rpc["structuredContent"]
    assert err["status"] == "ERROR"
    assert err["code"] == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
    assert NEWER_PLUGIN_PHRASE in err["message"]
    assert NEWER_PLUGIN_PHRASE in err["user_view"]["headline"]

    doctor_rpc = _mcp_call(driver, "architect_doctor")
    doctor = doctor_rpc["structuredContent"]
    assert doctor["status"] == "UNHEALTHY"
    ws_schema = doctor["workspace_schema"]
    assert ws_schema["valid"] is False
    assert ws_schema["newer_plugin"] is True

    doctor_text = json.dumps(doctor)
    assert "aaf-workspace/v2" in doctor_text
    assert "aaf-pipeline-state/v2" in doctor_text
    assert NEWER_PLUGIN_PHRASE in doctor_text

    assert _snapshot(ws) == before
    assert not (ws / ".aaf" / "derived").exists()
    assert not (ws / ".aaf" / "run.lock").exists()
