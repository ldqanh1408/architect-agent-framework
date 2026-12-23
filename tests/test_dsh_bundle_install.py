"""P03-10: the DSH bundle: `install --harness dsh` adds the MCP client entry and the Architect plugin, `--uninstall` removes both (SPEC_23 S23.1, S23.2).

Everything runs against a scratch DSH home. The profile patch holds a fake model key; only the entries this bundle owns are ever parsed, and the key
never reaches an output.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from architect_framework.interfaces import harness_install as hi

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "integrations" / "dsh"
FAKE_KEY = "sk-test-DO-NOT-PRINT-0123456789"
MINE = f"# my own patch\n- insert:\n    - id: mine\n      name: some-plugin\n      config:\n        apiKey: {FAKE_KEY}\n"


def put(home: Path, text: str) -> Path:
    path = hi.patch_path("dsh", ROOT, {"DSH_HOME": str(home)})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def entries(path: Path) -> dict[str, dict]:
    text = path.read_text(encoding="utf-8")
    return {item["id"]: item for row in yaml.safe_load(text) for item in row["insert"]}


def test_the_bundle_is_a_real_package_with_a_built_lib_that_matches_its_source() -> None:
    package = json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))
    assert package["type"] == "module" and package["main"] == "lib/index.js" and package["peerDependencies"]["@deepseek-ai/cordis"] == "~4.0.5"
    assert (PLUGIN / "src" / "index.js").is_file() and (PLUGIN / "lib" / "index.js").is_file() and (PLUGIN / "cordis.patch.yml").is_file()
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    built = subprocess.run([node, "scripts/build.mjs", "--check"], cwd=PLUGIN, capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr


def test_install_adds_the_mcp_entry_and_the_plugin_once_with_no_workspace_path(tmp_path: Path) -> None:
    env = {"DSH_HOME": str(tmp_path)}
    result = hi.install("dsh", plugin_root=ROOT, env=env)
    assert result["status"] == "INSTALLED"
    found = entries(hi.patch_path("dsh", ROOT, env))
    assert set(found) == {hi.ENTRY_ID, hi.PLUGIN_ID}
    plugin = found[hi.PLUGIN_ID]
    assert plugin["name"] == (PLUGIN / "lib" / "index.js").resolve().as_uri()
    launcher = plugin["config"]["launcher"]
    assert launcher[0] == found[hi.ENTRY_ID]["config"]["command"] and launcher[-1] == "--bootstrap"
    assert "--workspace" not in json.dumps(found) and "workspace" not in json.dumps(plugin["config"])
    descriptor = yaml.safe_load((ROOT / "contracts" / "harnesses" / "dsh.yml").read_text(encoding="utf-8"))
    assert plugin["config"]["writeTools"] == descriptor["write_tools"], "the plugin judges the descriptor's own write tools"
    assert hi.install("dsh", plugin_root=ROOT, env=env)["status"] == "ALREADY_INSTALLED"
    assert list(entries(hi.patch_path("dsh", ROOT, env))).count(hi.ENTRY_ID) == 1


def test_install_then_uninstall_leaves_the_profile_patch_byte_identical_and_never_prints_the_key(tmp_path: Path) -> None:
    path = put(tmp_path, MINE)
    original = path.read_bytes()
    env = {"DSH_HOME": str(tmp_path)}
    shown = [hi.install("dsh", plugin_root=ROOT, env=env, dry_run=True)]
    installed = hi.install("dsh", plugin_root=ROOT, env=env)
    shown.append(installed)
    assert installed["status"] == "INSTALLED" and installed["backup"] and Path(installed["backup"]).read_bytes() == original
    assert FAKE_KEY.encode() in path.read_bytes(), "the person's own entries stay in the file"
    removed = hi.uninstall("dsh", plugin_root=ROOT, env=env)
    shown.append(removed)
    assert removed["status"] == "UNINSTALLED"
    assert path.read_bytes() == original
    assert not Path(str(path) + hi.BACKUP_SUFFIX).exists()
    assert FAKE_KEY not in json.dumps(shown), "a key value reached an install result"


def test_uninstall_of_a_fresh_home_removes_the_file_it_made(tmp_path: Path) -> None:
    env = {"DSH_HOME": str(tmp_path)}
    hi.install("dsh", plugin_root=ROOT, env=env)
    hi.uninstall("dsh", plugin_root=ROOT, env=env)
    assert not hi.patch_path("dsh", ROOT, env).exists()


def test_doctor_reports_the_plugin_and_its_version_once_installed(tmp_path: Path) -> None:
    env = {"DSH_HOME": str(tmp_path)}
    (tmp_path).mkdir(exist_ok=True)
    before = hi.status("dsh", plugin_root=ROOT, env=env)
    assert before["plugin_configured"] is False and before["plugin_version"] is None
    hi.install("dsh", plugin_root=ROOT, env=env)
    after = hi.status("dsh", plugin_root=ROOT, env=env)
    assert after["plugin_configured"] is True
    assert after["plugin_version"] == json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))["version"]
    from architect_framework.application.read_models.user_view import doctor_lines

    lines = [what for ok, what, _ in doctor_lines({"harness_install": [after]}) if ok]
    assert any("loads the Architect plugin (version" in line for line in lines)


def test_the_server_started_by_the_installed_entry_knows_it_is_dsh(tmp_path: Path) -> None:
    """Measured live on DSH web: with no `--harness` the server took itself for `generic`, because DSH sets no session variable."""
    import os

    env = {"DSH_HOME": str(tmp_path)}
    hi.install("dsh", plugin_root=ROOT, env=env)
    config = entries(hi.patch_path("dsh", ROOT, env))[hi.ENTRY_ID]["config"]
    command = [config["command"], *config["args"]]
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "DSH_")) and k != "AAF_WORKSPACE"}
    workspace = tmp_path / "proj"
    workspace.mkdir()
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        cwd=workspace,
        env={**clean, "AAF_KEY_STORE": str(tmp_path / "keys"), "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"},
    )
    try:
        assert process.stdin and process.stdout
        answers = []
        raw_lines = []
        for number, (method, params) in enumerate([("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}), ("tools/call", {"name": "architect_doctor", "arguments": {}})], start=1):
            process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": method, "params": params}) + "\n")
            process.stdin.flush()
            line = process.stdout.readline()
            raw_lines.append(line)
            answers.append(json.loads(line))
        assert "\u2713" in raw_lines[-1], f"doctor answer did not hold non-ASCII U+2713: {raw_lines[-1]!r}"
        doctor = answers[-1]["result"]["structuredContent"]
    finally:
        process.kill()
        process.wait(timeout=30)
    harness = next(row for row in doctor["config"]["settings"] if row["setting"] == "harness.id")
    assert harness["value"] == "dsh", harness
