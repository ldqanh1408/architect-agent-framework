from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from architect_framework.application.read_models.user_view import build_user_view, doctor_view, error_view
from architect_framework.application.workspace_schema import (
    NEWER_PLUGIN_MESSAGE,
    assert_workspace_schemas_supported,
    validate_workspace_schemas,
)
from architect_framework.domain.errors import SchemaError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.e2e.host_driver import HostDriver

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "workspaces"


def _copy_fixture(name: str, dest: Path, *, state_dirname: str = "state") -> Path:
    shutil.copytree(FIXTURES_DIR / name, dest)
    staged = dest / state_dirname
    if staged.is_dir():
        shutil.move(str(staged), str(dest / ".aaf"))
    return dest


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _call_doctor(ws: Path) -> dict[str, object]:
    driver = HostDriver(ws, host_shape="one_call", harness="dsh")
    return driver.call("architect_doctor")


def test_v5_dev_valid_fixture_schemas_accepted(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "valid")

    report = validate_workspace_schemas(ws)
    assert report["valid"] is True
    assert report["newer_plugin"] is False
    assert report["issues"] == []
    assert report["checked"]

    assert_workspace_schemas_supported(ws)


def test_v5_dev_valid_run_start_and_doctor_succeed(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "valid_run")

    doctor = _call_doctor(ws)
    assert doctor["status"] == "HEALTHY", doctor
    assert doctor["workspace_schema"]["valid"] is True

    driver = HostDriver(ws, host_shape="one_call", harness="dsh")
    started = driver.call("architect_run_start", goal="Validate 5.0.0-dev workspace")
    assert started["status"] == "STARTED"


def test_resumed_v5_dev_valid_state_and_journal_accepted(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "valid_resumed")
    aaf_dir = ws / ".aaf"
    (aaf_dir / "pipeline-state.json").write_text(
        json.dumps(
            {
                "schema_version": "aaf-pipeline-state/v1",
                "authority": "RunFSM",
                "run_id": "run-20260101T000000Z-5d000002",
                "state": "STAGE2_TREE_PROPOSED",
                "current_state": "STAGE2_TREE_PROPOSED",
                "previous_state": "STAGE1_SOURCE_HARVESTED",
                "state_revision": 4,
                "updated_at": "2026-01-01T01:00:00+00:00",
                "last_reason": "tree proposed",
                "transition_log": [],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (aaf_dir / "stage-execution.json").write_text(
        json.dumps(
            {
                "schema_version": "aaf-stage-execution/v1",
                "run_id": "run-20260101T000000Z-5d000002",
                "stage": "stage2",
                "status": "OK",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (aaf_dir / "events.jsonl").write_text(
        json.dumps(
            {
                "schema_version": "aaf-run-event/v2",
                "event": "transition",
                "run_id": "run-20260101T000000Z-5d000002",
                "from": "UNINITIALIZED",
                "to": "STAGE0_CONFIRMED",
                "revision": 2,
                "timestamp": 1767225600.0,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    report = validate_workspace_schemas(ws)
    assert report["valid"] is True, report
    assert_workspace_schemas_supported(ws)


def test_v5_dev_invalid_fixture_refused_and_left_byte_identical(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_invalid", tmp_path / "invalid")
    before = _snapshot(ws)

    with pytest.raises(SchemaError) as exc_info:
        assert_workspace_schemas_supported(ws)

    exc = exc_info.value
    assert exc.code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
    assert not exc.details.get("newer_plugin")
    assert "aaf-workspace/v0-dev" in str(exc)

    doctor = _call_doctor(ws)
    assert doctor["status"] == "UNHEALTHY"
    ws_schema = doctor["workspace_schema"]
    assert ws_schema["valid"] is False
    assert ws_schema["newer_plugin"] is False
    found_schemas = {issue["found_schema"] for issue in ws_schema["issues"]}
    assert {"aaf-workspace/v0-dev", "aaf-pipeline-state/v0-dev", "aaf-run-index/v0-dev"} <= found_schemas

    summary = json.dumps(doctor["user_view"])
    for schema_name in ("aaf-workspace/v0-dev", "aaf-pipeline-state/v0-dev", "aaf-run-index/v0-dev"):
        assert schema_name in summary

    assert _snapshot(ws) == before


def test_missing_schema_version_refused(tmp_path: Path) -> None:
    ws = tmp_path / "missing_schema"
    aaf_dir = ws / ".aaf"
    aaf_dir.mkdir(parents=True)
    (aaf_dir / "workspace.json").write_text(json.dumps({"project_slug": "legacy"}), encoding="utf-8")

    with pytest.raises(SchemaError) as exc_info:
        assert_workspace_schemas_supported(ws)

    assert exc_info.value.code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
    report = validate_workspace_schemas(ws)
    assert report["valid"] is False
    assert report["newer_plugin"] is False
    assert report["issues"][0]["found_schema"] == "missing schema_version"


def test_v4_legacy_fixture_refused_and_untouched(tmp_path: Path) -> None:
    ws = _copy_fixture("v4_legacy", tmp_path / "v4", state_dirname="legacy_state")
    before = _snapshot(ws)

    with pytest.raises(SchemaError) as exc_info:
        assert_workspace_schemas_supported(ws)

    assert exc_info.value.code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
    assert not exc_info.value.details.get("newer_plugin")
    assert _snapshot(ws) == before


def test_run_index_structural_violation_and_bad_event_schema_refused(tmp_path: Path) -> None:
    ws_bad_index = _copy_fixture("v5_dev_valid", tmp_path / "bad_index")
    (ws_bad_index / ".aaf" / "runs" / "index.json").write_text(
        json.dumps({"schema_version": "aaf-run-index/v1", "runs": "invalid-not-list"}),
        encoding="utf-8",
    )
    with pytest.raises(SchemaError) as idx_exc:
        assert_workspace_schemas_supported(ws_bad_index)
    assert idx_exc.value.code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"

    ws_bad_event = _copy_fixture("v5_dev_valid", tmp_path / "bad_event")
    (ws_bad_event / ".aaf" / "events.jsonl").write_text(
        json.dumps({"schema_version": "aaf-run-event/v0-dev", "event": "transition", "timestamp": 1.0}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(SchemaError) as evt_exc:
        assert_workspace_schemas_supported(ws_bad_event)
    assert evt_exc.value.code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"


@pytest.mark.parametrize(
    ("rel_path", "payload", "expected_schema"),
    [
        (
            "workspace.json",
            {"schema_version": "aaf-workspace/v2", "plugin_version": "2.0.0"},
            "aaf-workspace/v2",
        ),
        (
            "pipeline-state.json",
            {
                "schema_version": "aaf-pipeline-state/v2",
                "authority": "RunFSM",
                "run_id": "run-20990101T000000Z-20000001",
                "state": "UNINITIALIZED",
                "state_revision": 1,
            },
            "aaf-pipeline-state/v2",
        ),
        (
            "runs/index.json",
            {"schema_version": "aaf-run-index/v2", "runs": []},
            "aaf-run-index/v2",
        ),
        (
            "skill-registry.json",
            {"schema_version": "aaf-skill-registry/v13", "installed_packages": {}},
            "aaf-skill-registry/v13",
        ),
        (
            "events.jsonl",
            {"schema_version": "aaf-run-event/v3", "event": "transition", "timestamp": 1.0},
            "aaf-run-event/v3",
        ),
    ],
)
def test_newer_plugin_schema_refused_with_update_message(
    tmp_path: Path, rel_path: str, payload: dict[str, object], expected_schema: str
) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "newer")
    target = ws / ".aaf" / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload) + ("\n" if rel_path.endswith(".jsonl") else "")
    target.write_text(text, encoding="utf-8")
    before = _snapshot(ws)

    with pytest.raises(SchemaError) as exc_info:
        assert_workspace_schemas_supported(ws)

    exc = exc_info.value
    assert exc.code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
    assert exc.details.get("newer_plugin") is True
    assert NEWER_PLUGIN_MESSAGE in str(exc)
    assert expected_schema in str(exc)

    ws_schema = validate_workspace_schemas(ws)
    assert ws_schema["valid"] is False
    assert ws_schema["newer_plugin"] is True
    assert expected_schema in {issue["found_schema"] for issue in ws_schema["issues"]}

    rendered = doctor_view(
        {
            "contracts": {"violations": {}},
            "frames": {"status": "PASS"},
            "secret_hygiene": {"clean": True},
            "decision_rail": {"secrets_files": []},
            "workspace_schema": ws_schema,
        },
        build_user_view(ws, REPO_ROOT),
    )
    assert any(line.startswith("✗") and expected_schema in line and NEWER_PLUGIN_MESSAGE in line for line in rendered["lines"])
    assert NEWER_PLUGIN_MESSAGE in json.dumps(rendered["user_view"])

    assert _snapshot(ws) == before


def test_error_view_for_newer_plugin_uses_exact_plain_message(tmp_path: Path) -> None:
    ws = _copy_fixture("v5_dev_valid", tmp_path / "view_check")
    server = ArchitectMcpServer(ws, harness="dsh")
    view = error_view(
        ws,
        server.plugin_root,
        "ERR-WORKSPACE-SCHEMA-UNSUPPORTED",
        {
            "newer_plugin": True,
            "issues": [{"file": "workspace.json", "found_schema": "aaf-workspace/v2", "reason": "newer_plugin"}],
        },
    )
    assert NEWER_PLUGIN_MESSAGE in view["headline"]
    assert "(code: ERR-WORKSPACE-SCHEMA-UNSUPPORTED)" in view["next"]
    assert view["files"] == []
