"""P02-16: `architect-runtime install --harness dsh` (SPEC_18 S18.8, SPEC_23 S23.2) and what doctor says about it.

Everything runs against a scratch DSH home (`DSH_HOME`): the person's real profile is never touched by a test.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from architect_framework.interfaces import harness_install as hi

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
KEY_LINE = "apiKey: sk-test-DO-NOT-PRINT-0123456789"
EXISTING = f"# my own patch\n- insert:\n    - id: mine\n      name: some-plugin\n      config:\n        {KEY_LINE}\n"


@pytest.fixture()
def home(tmp_path: Path) -> Path:
    return tmp_path / "dsh-home"


def patch_file(home: Path) -> Path:
    return home / "cordis.patch.yml"


def put(home: Path, text: str) -> Path:
    path = patch_file(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def run(home: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DSH_HOME": str(home), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(LAUNCHER), "--bootstrap", *args], capture_output=True, text=True, timeout=120, cwd=cwd or ROOT, env=env)


def installed_entry(path: Path) -> dict:
    """The one list item the install added, parsed from the managed block only."""
    block = path.read_text(encoding="utf-8").split(hi.BEGIN, 1)[1].split(hi.END, 1)[0]
    return yaml.safe_load("\n".join(block.splitlines()[1:]))[0]["insert"][0]


def test_the_descriptor_and_the_install_path_agree(home: Path) -> None:
    descriptor = yaml.safe_load((ROOT / "contracts" / "harnesses" / "dsh.yml").read_text(encoding="utf-8"))
    assert descriptor["mcp_install"] == "home_patch"
    assert hi.patch_path("dsh", ROOT, {"DSH_HOME": str(home)}) == patch_file(home)
    assert descriptor["mcp_profile"]["home_patch_rel"] == ".dsh/cordis.patch.yml"
    assert hi.patch_path("dsh", ROOT, {}) == Path.home() / ".dsh" / "cordis.patch.yml"


def test_a_dry_run_prints_the_diff_and_writes_nothing(home: Path) -> None:
    result = hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)}, dry_run=True)
    assert result["status"] == "DRY_RUN" and "+    - id: aaf-runtime-mcp" in result["diff"]
    assert not home.exists()


def test_install_adds_one_server_entry_with_no_workspace_path_and_prints_the_diff(home: Path) -> None:
    result = hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert result["status"] == "INSTALLED" and result["backup"] is None, "no earlier file, so nothing to back up"
    entry = installed_entry(patch_file(home))
    assert (entry["id"], entry["name"]) == ("aaf-runtime-mcp", "@deepseek-ai/dsh-mcp-client")
    config = entry["config"]
    assert (config["serverName"], config["transport"]) == ("architect-runtime", "stdio")
    assert Path(config["args"][0]) == LAUNCHER and config["args"][1:] == ["--bootstrap", "mcp", "--harness", "dsh"]
    assert config["env"] == {"PYTHONUTF8": "1"}
    assert "cwd" not in config and "--workspace" not in config["args"], "the workspace is bound at run time, never in a config"
    assert "+    - id: aaf-runtime-mcp" in result["diff"]


def test_install_keeps_a_backup_and_never_prints_or_alters_the_rest_of_the_file(home: Path) -> None:
    path = put(home, EXISTING)
    result = hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    backup = Path(result["backup"])
    assert backup.read_text(encoding="utf-8") == EXISTING
    assert path.read_text(encoding="utf-8").startswith(EXISTING), "the person's own text is kept exactly, ours goes after it"
    assert KEY_LINE not in json.dumps(result) and "sk-test" not in result["diff"], "nothing outside the managed block is shown"


def test_installing_twice_is_the_same_as_once(home: Path) -> None:
    put(home, EXISTING)
    hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    once = patch_file(home).read_text(encoding="utf-8")
    again = hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert again["status"] == "ALREADY_INSTALLED" and patch_file(home).read_text(encoding="utf-8") == once
    assert once.count(hi.BEGIN) == 1


def test_uninstall_restores_the_file_byte_for_byte_and_drops_the_backup(home: Path) -> None:
    path = put(home, EXISTING)
    hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    result = hi.uninstall("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert result["status"] == "UNINSTALLED"
    assert path.read_bytes() == EXISTING.encode("utf-8")
    assert not Path(str(path) + hi.BACKUP_SUFFIX).exists()


def test_uninstall_of_a_file_the_install_created_removes_it(home: Path) -> None:
    hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    hi.uninstall("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert not patch_file(home).exists()
    assert hi.uninstall("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})["status"] == "NOT_INSTALLED"


def test_uninstall_after_the_person_edited_the_file_removes_only_our_block_and_keeps_the_backup(home: Path) -> None:
    path = put(home, EXISTING)
    hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    path.write_text(path.read_text(encoding="utf-8") + "# added later by the person\n", encoding="utf-8")
    result = hi.uninstall("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert hi.BEGIN not in path.read_text(encoding="utf-8") and "# added later" in path.read_text(encoding="utf-8")
    assert result["backup"] and Path(result["backup"]).exists(), "the file differs from the backup now, so the backup stays"


def test_an_entry_the_person_added_by_hand_is_a_conflict_and_the_file_is_left_alone(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hi.shutil, "which", lambda name: None)
    manual = "\n".join(["- insert:", "    - id: mcp-mine", "      name: '@deepseek-ai/dsh-mcp-client'", "      config:", "        args:", "          - D:/x/scripts/architect_runtime.py", "          - mcp", ""])
    path = put(home, manual)
    result = hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert result["status"] == "CONFLICT" and result["manual_entry_lines"] == [6] and path.read_text(encoding="utf-8") == manual
    assert "mcp-mine" not in json.dumps(result), "line numbers only, never the person's text"
    assert hi.status("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})["mcp_entry"] == "entry added by hand"


def test_a_file_with_a_byte_order_mark_and_windows_line_endings_is_handled_and_restored(home: Path) -> None:
    bom, crlf = chr(0xFEFF), chr(13) + chr(10)
    original = (bom + crlf.join(["# mine", "- insert:", "    - id: mine", "      name: other", ""])).encode("utf-8")
    path = put(home, original.decode("utf-8"))
    assert hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})["status"] == "INSTALLED"
    text = path.read_bytes().decode("utf-8")
    assert text.startswith(bom + "# mine") and crlf in text and text.replace(crlf, "").count(chr(10)) == 0, "line endings stay Windows"
    assert hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})["status"] == "ALREADY_INSTALLED"
    hi.uninstall("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert path.read_bytes() == original


def test_a_patch_file_that_is_not_a_list_is_refused_and_left_alone(home: Path) -> None:
    path = put(home, "insert:\n  - id: x\n")
    result = hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert result["status"] == "BLOCKED" and "list" in result["reason"]
    assert path.read_text(encoding="utf-8") == "insert:\n  - id: x\n"


def test_an_empty_list_file_becomes_the_block(home: Path) -> None:
    path = put(home, "[]\n")
    assert hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})["status"] == "INSTALLED"
    assert yaml.safe_load(path.read_text(encoding="utf-8"))[0]["insert"][0]["id"] == "aaf-runtime-mcp"


def test_a_harness_the_host_installs_itself_is_not_written(home: Path) -> None:
    result = hi.install("claude", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert result["status"] == "UNSUPPORTED" and "plugin" in result["reason"].lower()
    assert not home.exists()


def test_the_status_says_what_doctor_needs(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hi.shutil, "which", lambda name: None)
    before = hi.status("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert (before["mcp_server_configured"], before["detected"]) == (False, False)
    hi.install("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    after = hi.status("dsh", plugin_root=ROOT, env={"DSH_HOME": str(home)})
    assert after["mcp_server_configured"] is True and after["detected"] is True and after["detected_by"] == "DSH_HOME"
    assert after["hooks"] == {"declared_events": [], "registered": [], "note": "dsh has no command hooks; its enforcement point is the Cordis plugin"}


def test_the_dsh_version_is_read_from_the_installed_package_without_starting_it(tmp_path: Path) -> None:
    package = tmp_path / "node_modules" / "@deepseek-ai" / "dsh"
    package.mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"name": "@deepseek-ai/dsh", "version": "9.8.7"}), encoding="utf-8")
    (tmp_path / "dsh.cmd").write_text("@echo off\n", encoding="utf-8")
    assert hi.dsh_version(str(tmp_path / "dsh.cmd")) == "9.8.7"
    assert hi.dsh_version(None) is None and hi.dsh_version(str(tmp_path.parent / "elsewhere" / "dsh")) is None


# -- the command line --------------------------------------------------------------------------------------------------
def test_the_cli_installs_and_uninstalls(home: Path) -> None:
    dry = run(home, "install", "--harness", "dsh", "--dry-run")
    assert dry.returncode == 0 and json.loads(dry.stdout)["status"] == "DRY_RUN" and not home.exists()
    done = run(home, "install", "--harness", "dsh")
    assert done.returncode == 0 and json.loads(done.stdout)["status"] == "INSTALLED" and patch_file(home).is_file()
    gone = run(home, "install", "--harness", "dsh", "--uninstall")
    assert gone.returncode == 0 and json.loads(gone.stdout)["status"] == "UNINSTALLED" and not patch_file(home).exists()


def test_the_cli_refuses_an_unknown_or_missing_harness(home: Path) -> None:
    assert run(home, "install").returncode != 0
    bad = run(home, "install", "--harness", "no-such-host")
    assert bad.returncode == 1 and json.loads(bad.stdout)["status"] == "UNSUPPORTED"


def test_doctor_reports_the_dsh_install_and_has_no_error_for_it(home: Path, tmp_path: Path) -> None:
    run(home, "install", "--harness", "dsh")
    ws = tmp_path / "ws"
    ws.mkdir()
    doctor = run(home, "--workspace", str(ws), "doctor", cwd=ws)
    rows = json.loads(doctor.stdout)["harness_install"]
    dsh = next(row for row in rows if row["harness"] == "dsh")
    assert dsh["mcp_server_configured"] is True and dsh["detected"] is True
    assert "error" not in json.dumps(dsh).lower()


def test_onboard_no_longer_writes_or_prints_mcp_config(home: Path, tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    out = run(home, "--workspace", str(ws), "onboard", "--harness", "dsh", cwd=ws)
    assert out.returncode == 0, out.stderr[-400:]
    assert "mcpServers" not in out.stdout and "mcp_config" not in out.stdout
    assert not patch_file(home).exists()
    from architect_framework.interfaces.cli.onboarding import WorkspaceOnboarder

    info = WorkspaceOnboarder(ws, plugin_root=ROOT).configure_harness("dsh")
    assert "mcp_config" not in info and info["install_command"] == "architect-runtime install --harness dsh"
    assert WorkspaceOnboarder(ws, plugin_root=ROOT).configure_harness("claude")["install_command"] is None
