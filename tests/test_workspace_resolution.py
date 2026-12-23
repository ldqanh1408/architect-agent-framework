"""P02-20: one MCP entry serves every workspace (SPEC_18 S18.8.1).

The folder is decided per process: explicit flag, then the descriptors' project variables, then the client's MCP roots, then the working directory.
No generated config carries a folder, and the plugin folder, the home folder and a filesystem root are refused.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from architect_framework.application.read_models.user_view import doctor_lines
from architect_framework.interfaces import workspace_resolution as wr
from architect_framework.interfaces.mcp import stdio_launch

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"


def folders(tmp_path: Path, *names: str) -> list[Path]:
    made = [tmp_path / name for name in names]
    for folder in made:
        folder.mkdir()
    return made


def test_each_source_wins_over_the_later_ones(tmp_path: Path) -> None:
    flag, env_dir, root_dir, cwd = folders(tmp_path, "flag", "env", "root", "cwd")
    env = {"CLAUDE_PROJECT_DIR": str(env_dir)}
    assert wr.resolve(ROOT, explicit=str(flag), environ=env, roots=[root_dir], cwd=cwd) == (flag.resolve(), "explicit")
    assert wr.resolve(ROOT, environ=env, roots=[root_dir], cwd=cwd) == (env_dir.resolve(), "env:CLAUDE_PROJECT_DIR")
    assert wr.resolve(ROOT, environ={}, roots=[root_dir], cwd=cwd) == (root_dir.resolve(), "roots")
    assert wr.resolve(ROOT, environ={}, roots=[], cwd=cwd) == (cwd.resolve(), "cwd")


def test_a_variable_that_names_no_folder_is_skipped(tmp_path: Path) -> None:
    (cwd,) = folders(tmp_path, "cwd")
    assert wr.resolve(ROOT, environ={"CLAUDE_PROJECT_DIR": str(tmp_path / "gone")}, roots=[], cwd=cwd).source == "cwd"


def test_dsh_declares_no_project_variable() -> None:
    assert "CLAUDE_PROJECT_DIR" in wr.project_dir_vars(ROOT)
    assert not any(name.startswith("DSH_") for name in wr.project_dir_vars(ROOT))


@pytest.mark.parametrize("which", ["home", "plugin", "root"])
def test_the_three_refused_folders_are_refused(which: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    target = {"home": home, "plugin": ROOT, "root": Path(Path.cwd().anchor)}[which]
    with pytest.raises(wr.NotAProject) as raised:
        wr.resolve(ROOT, environ={}, roots=[], cwd=target)
    assert wr.NOT_A_PROJECT in str(raised.value)


def test_roots_come_from_file_uris_only(tmp_path: Path) -> None:
    uri = tmp_path.resolve().as_uri()
    assert wr.roots_from_result({"roots": [{"uri": "https://x/y"}, {"uri": uri}, {"name": "no uri"}]}) == [tmp_path.resolve()]
    assert wr.roots_from_result(None) == [] and wr.roots_from_result({"roots": "bad"}) == []


def test_no_config_carries_a_workspace_path_and_the_plugin_variable_has_no_fallback() -> None:
    for name in (".mcp.json", "codex.mcp.json"):
        text = (ROOT / name).read_text(encoding="utf-8")
        server = json.loads(text)["mcpServers"]["architect-runtime"]
        assert "cwd" not in server, f"{name} pins a working folder"
        assert ":-" not in text and "--workspace" not in text, name
        assert not re.search(r"[A-Za-z]:[\\/]|/home/|/Users/", text), f"{name} holds an absolute path"
    claude = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["architect-runtime"]
    assert claude["args"][0] == "${CLAUDE_PLUGIN_ROOT}/scripts/architect_runtime.py"
    codex = json.loads((ROOT / "codex.mcp.json").read_text(encoding="utf-8"))["mcpServers"]["architect-runtime"]
    assert codex["args"][0] == "${CODEX_PLUGIN_ROOT}/scripts/architect_runtime.py"


def speak(process: subprocess.Popen[str], message: dict) -> None:
    assert process.stdin
    process.stdin.write(json.dumps(message) + "\n")
    process.stdin.flush()


def listen(process: subprocess.Popen[str]) -> dict:
    assert process.stdout
    return json.loads(process.stdout.readline())


def run_server(cwd: Path, env_extra: dict[str, str], roots: list[Path] | None, asks: bool = True) -> tuple[dict, dict]:
    skip = {*wr.project_dir_vars(ROOT), "AAF_WORKSPACE"}
    env = {k: v for k, v in os.environ.items() if k not in skip} | env_extra | {"PYTHONIOENCODING": "utf-8"}
    process = subprocess.Popen([sys.executable, str(LAUNCHER), "--bootstrap", "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8", cwd=cwd, env=env)
    try:
        caps = {"roots": {"listChanged": True}} if roots is not None else {}
        speak(process, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": caps, "clientInfo": {"name": "t", "version": "0"}}})
        init = listen(process)
        speak(process, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        if roots is not None and asks:
            asked = listen(process)
            assert asked["method"] == "roots/list"
            speak(process, {"jsonrpc": "2.0", "id": asked["id"], "result": {"roots": [{"uri": r.resolve().as_uri()} for r in roots]}})
        speak(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "architect_runs_observe", "arguments": {}}})
        return init, listen(process)
    finally:
        process.kill()


def workspace_of(call: dict) -> Path:
    return Path(call["result"]["structuredContent"]["user_view"]["workspace"])


def test_the_server_binds_the_clients_roots_when_no_variable_is_set(tmp_path: Path) -> None:
    project, elsewhere = folders(tmp_path, "project", "elsewhere")
    init, call = run_server(elsewhere, {}, [project])
    assert init["result"]["serverInfo"]["name"] == "architect-runtime"
    assert workspace_of(call) == project.resolve()


def test_the_project_variable_beats_the_clients_roots(tmp_path: Path) -> None:
    project, other = folders(tmp_path, "project", "other")
    _, call = run_server(other, {"CLAUDE_PROJECT_DIR": str(project)}, [other], asks=False)  # a variable decides at once, so the server never asks for roots
    assert workspace_of(call) == project.resolve()


def test_with_neither_the_server_uses_its_working_folder_so_two_folders_need_no_config_edit(tmp_path: Path) -> None:
    one, two = folders(tmp_path, "one", "two")
    assert workspace_of(run_server(one, {}, None)[1]) == one.resolve()
    assert workspace_of(run_server(two, {}, None)[1]) == two.resolve()


def test_a_refused_folder_gets_the_error_and_the_words_to_fix_it() -> None:
    _, call = run_server(ROOT, {}, None)
    doc = call["result"]["structuredContent"]
    assert call["result"]["isError"] is True and doc["code"] == wr.NOT_A_PROJECT
    assert doc["user_view"]["next"] == wr.NEXT_ACTION and ".aaf" not in json.dumps(doc["user_view"])


def test_a_refusal_answers_in_protocol_terms() -> None:
    error = wr.NotAProject(Path("/"), "a filesystem root")
    assert stdio_launch.refused_answer({"id": 3, "method": "tools/list"}, error) == {"jsonrpc": "2.0", "id": 3, "result": {"tools": []}}
    assert stdio_launch.refused_answer({"method": "notifications/initialized"}, error) is None


def test_doctor_calls_a_missing_plugin_folder_variable_an_error() -> None:
    report = {"launcher": {"needs_plugin_root": True, "plugin_root_set": False}}
    assert any("CLAUDE_PLUGIN_ROOT" in fix for ok, _, fix in doctor_lines(report) if not ok)
    report["launcher"]["plugin_root_set"] = True
    assert not any("CLAUDE_PLUGIN_ROOT" in fix for ok, _, fix in doctor_lines(report) if not ok)
