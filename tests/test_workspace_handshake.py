"""P06-01: workspace handshake and source filtering (.aaf/ and architecture/)."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from architect_framework.application.run_identity import (
    RunIndex,
    bind_handshake,
    handshake_for,
    new_run_id,
    verify_handshake,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import workspace_id_for
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parents[1]


def _make_project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "app.py").write_text("def handle_orders():\n    return True\n", encoding="utf-8")
    (root / "README.md").write_text("# Orders Service\n", encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def started_ws(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, str]:
    ws = _make_project(tmp_path_factory.mktemp("handshake") / "ws")
    goal = "Document orders service"
    server = ArchitectMcpServer(ws, harness="dsh")
    res = server.architect_run_start(goal=goal, sources=["src/app.py"])
    assert res["status"] in ("STARTED", "BLOCKED_WAITING_FOR_JEV")
    return ws, goal, server.fsm.ensure_run_id()


def test_handshake_binds_required_fields_and_source_neq_output(started_ws: tuple[Path, str, str]) -> None:
    ws, goal, run_id = started_ws
    layout = layout_for(ws)
    entry = RunIndex(layout.path("run_index")).entry(run_id)
    assert entry is not None
    hs = handshake_for(ws, run_id)
    assert hs is not None
    assert entry["handshake"] == hs

    snap = json.loads(layout.path("source_snapshot").read_text(encoding="utf-8"))
    assert hs["plugin_root"] == ROOT.resolve().as_posix()
    assert hs["source_root"] == ws.resolve().as_posix()
    assert hs["output_root"] == (ws / "architecture").resolve().as_posix()
    assert hs["source_root"] != hs["output_root"]
    assert hs["workspace_id"] == workspace_id_for(ws)
    assert hs["run_id"] == run_id
    assert hs["goal_digest"] == hashlib.sha256(goal.encode("utf-8")).hexdigest()
    assert hs["source_snapshot"] == snap["snapshot_sha256"] and hs["source_snapshot"]
    versions = hs["schema_versions"]
    assert isinstance(versions, dict)
    for key in ("handshake", "run_index", "run_event", "workspace_layout", "pipeline_fsm"):
        assert versions.get(key), key


def test_source_root_equal_output_root_refused(tmp_path: Path) -> None:
    ws = _make_project(tmp_path / "ws")
    out = ws / "architecture"
    with pytest.raises(PipelineError) as exc:
        bind_handshake(ws, ROOT, new_run_id(), source_root=out, output_root=out)
    assert exc.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"

    with pytest.raises(PipelineError) as exc_same:
        bind_handshake(ws, ROOT, new_run_id(), source_root=ws, output_root=ws)
    assert exc_same.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"


def test_resume_under_another_plugin_root_refused(started_ws: tuple[Path, str, str], tmp_path: Path) -> None:
    ws, goal, _ = started_ws
    other_plugin = tmp_path / "other_plugin"
    shutil.copytree(ROOT / "contracts", other_plugin / "contracts")
    other_server = ArchitectMcpServer(ws, contracts_dir=other_plugin / "contracts", harness="dsh")

    with pytest.raises(PipelineError) as exc:
        other_server.architect_run_start(goal=goal)
    assert exc.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"
    assert "plugin_root" in exc.value.message

    with pytest.raises(PipelineError) as step_exc:
        other_server.architect_run_step()
    assert step_exc.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"


def test_resume_under_another_workspace_id_refused(started_ws: tuple[Path, str, str], tmp_path: Path) -> None:
    ws1, goal, run_id = started_ws
    ws2 = tmp_path / "ws2"
    shutil.copytree(ws1, ws2)
    server2 = ArchitectMcpServer(ws2, harness="dsh")

    with pytest.raises(PipelineError) as exc:
        server2.architect_run_start(goal=goal)
    assert exc.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"
    assert "workspace_id" in exc.value.message

    with pytest.raises(PipelineError) as ctrl_exc:
        server2.run_service.resume_from_block("control resume")
    assert ctrl_exc.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"

    with pytest.raises(PipelineError) as direct_exc:
        verify_handshake(ws2, ROOT, run_id)
    assert direct_exc.value.code == "ERR-WORKSPACE-BOOTSTRAP-FAILED"


def test_filter_sources_excludes_aaf_and_architecture(tmp_path: Path) -> None:
    ws = _make_project(tmp_path / "ws")
    layout = layout_for(ws)
    raw = [
        ".aaf",
        ".aaf/",
        ".aaf/workspace.json",
        "./.aaf/runs/index.json",
        ".aaf\\source-inventory.json",
        "architecture",
        "architecture/",
        "architecture/overview.md",
        "./architecture/00-plan/doc.md",
        "architecture\\02-domains\\a.md",
        str(ws / ".aaf" / "pipeline-state.json"),
        str(ws / "architecture" / "existing.md"),
        "src/app.py",
        "src/architecture/notes.md",
        "README.md",
    ]
    assert layout.filter_sources(raw) == ["src/app.py", "src/architecture/notes.md", "README.md"]
    assert layout.filter_sources(None) is None


def test_run_service_filters_aaf_and_architecture_from_sources(tmp_path: Path) -> None:
    ws = _make_project(tmp_path / "ws")
    (ws / ".aaf").mkdir(exist_ok=True)
    (ws / ".aaf" / "stray.txt").write_text("internal runtime data", encoding="utf-8")
    (ws / "architecture").mkdir(exist_ok=True)
    (ws / "architecture" / "preexisting.md").write_text("# Old architecture page\n", encoding="utf-8")

    server = ArchitectMcpServer(ws, harness="dsh")
    server.architect_run_start(
        goal="Document orders",
        sources=[".aaf/stray.txt", "architecture/preexisting.md", "src/app.py"],
    )
    inv = json.loads(server.layout.path("source_inventory").read_text(encoding="utf-8"))
    rel_paths = [f["rel_path"] for f in inv["files"]]
    assert rel_paths == ["src/app.py"]

    ws_empty = _make_project(tmp_path / "ws_empty")
    (ws_empty / ".aaf").mkdir(exist_ok=True)
    (ws_empty / ".aaf" / "stray.txt").write_text("internal", encoding="utf-8")
    (ws_empty / "architecture").mkdir(exist_ok=True)
    (ws_empty / "architecture" / "preexisting.md").write_text("# Old\n", encoding="utf-8")
    blocked = ArchitectMcpServer(ws_empty, harness="dsh").architect_run_start(
        goal="Document orders",
        sources=[".aaf/stray.txt", "architecture/preexisting.md"],
    )
    assert blocked["status"] == "BLOCKED"
    assert blocked["code"] == "ERR-STAGE-PRECONDITION-FAILED"
    assert not (ws_empty / ".aaf" / "source-inventory.json").exists()


def test_filter_sources_resolves_dotdot_segments(tmp_path: Path) -> None:
    ws = _make_project(tmp_path / "ws")
    (ws / ".aaf").mkdir(exist_ok=True)
    (ws / ".aaf" / "stray.txt").write_text("internal", encoding="utf-8")
    (ws / "architecture").mkdir(exist_ok=True)
    (ws / "architecture" / "preexisting.md").write_text("# Old\n", encoding="utf-8")
    layout = layout_for(ws)

    assert layout.is_excluded_source_path("src/../architecture/preexisting.md") is True
    assert layout.is_excluded_source_path("src/../.aaf/stray.txt") is True
    assert layout.filter_sources(
        ["src/../architecture/preexisting.md", "src/../.aaf/stray.txt", "src/app.py"]
    ) == ["src/app.py"]
    assert layout.filter_sources(["."]) == ["README.md", "src"]


def test_default_and_dot_sources_exclude_preexisting_architecture(tmp_path: Path) -> None:
    for label, sources in (("default", None), ("dot", ["."])):
        ws = _make_project(tmp_path / f"ws_{label}")
        (ws / ".aaf").mkdir(exist_ok=True)
        (ws / ".aaf" / "stray.txt").write_text("internal runtime data", encoding="utf-8")
        (ws / "architecture").mkdir(exist_ok=True)
        (ws / "architecture" / "preexisting.md").write_text("# Old architecture page\n", encoding="utf-8")

        server = ArchitectMcpServer(ws, harness="dsh")
        res = server.architect_run_start(goal="Document orders", sources=sources)
        assert res["status"] in ("STARTED", "BLOCKED_WAITING_FOR_JEV"), (label, res)
        inv = json.loads(server.layout.path("source_inventory").read_text(encoding="utf-8"))
        rel_paths = [f["rel_path"] for f in inv["files"]]
        assert rel_paths == ["README.md", "src/app.py"], (label, rel_paths)

        resumed = server.architect_run_start(goal="Document orders", sources=sources)
        assert resumed["status"] == "RESUMED", (label, resumed)
        inv_after = json.loads(server.layout.path("source_inventory").read_text(encoding="utf-8"))
        assert [f["rel_path"] for f in inv_after["files"]] == ["README.md", "src/app.py"]


def test_architecture_only_workspace_default_sources_never_harvests_architecture(tmp_path: Path) -> None:
    for label, sources in (("default", None), ("dot", ["."])):
        ws = tmp_path / f"ws_arch_only_{label}"
        ws.mkdir(parents=True, exist_ok=True)
        (ws / ".aaf").mkdir(exist_ok=True)
        (ws / ".aaf" / "stray.txt").write_text("internal", encoding="utf-8")
        (ws / "architecture").mkdir(exist_ok=True)
        (ws / "architecture" / "preexisting.md").write_text("# Old\n", encoding="utf-8")

        blocked = ArchitectMcpServer(ws, harness="dsh").architect_run_start(goal="Document orders", sources=sources)
        assert blocked["status"] == "BLOCKED", (label, blocked)
        assert blocked["code"] == "ERR-STAGE-PRECONDITION-FAILED", (label, blocked)
        assert not (ws / ".aaf" / "source-inventory.json").exists()

