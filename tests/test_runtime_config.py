"""`config` and `doctor` report the runtime's own settings, resolved without a Console module (P02-05, SPEC_07 S07.3).

Before this, both called `console.config.effective_configuration`, which resolved the Console's port, bind host and page size
from `contracts/console-runtime.yml` and reported them beside the few runtime settings.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = [sys.executable, str(ROOT / "scripts" / "architect_runtime.py"), "--bootstrap"]
FIELDS = [
    "workspace.root",
    "harness.id",
    "harness.detection_source",
    "rail.mode",
    "rail.effective",
    "rail.decision_model",
    "rail.decision_model_id",
    "rail.decision_base_url",
    "rail.decision_key",
    "rail.jev_endpoint",
    "rail.jev_model",
    "limits.decision_timeout_s",
    "limits.jev_timeout_s",
    "limits.jev_max_state_chars",
    "limits.lease_ttl_s",
    "limits.context_token_budget",
    "limits.max_sections_per_pack",
    "limits.max_pages_per_batch",
    "limits.coverage_pass_threshold",
    "limits.codegraph_init_timeout_s",
    "limits.codegraph_version_timeout_s",
    "limits.acl_timeout_s",
    "code_index.binary",
]
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.startswith(("JEV_", "AAF_", "SDD_", "CLAUDE", "CODEX", "DSH"))}


def _configuration(workspace: Path, environ: dict[str, str] | None = None) -> dict:
    from architect_framework.interfaces.runtime_config import runtime_configuration

    return runtime_configuration(workspace, ROOT, environ if environ is not None else {}, home=workspace / "_no_user_home")


def _row(document: dict, setting: str) -> dict:
    return next(row for row in document["settings"] if row["setting"] == setting)


def test_the_field_set_is_exactly_what_the_runtime_uses(tmp_path: Path) -> None:
    document = _configuration(tmp_path)
    assert [row["setting"] for row in document["settings"]] == FIELDS
    assert document["precedence"] == ["declared_default", "contract", "user_file", "workspace_file", "environment"]
    assert not any(name.startswith(("server.", "documents.")) for name in (row["setting"] for row in document["settings"]))


def test_each_row_names_its_value_origin_and_consumer(tmp_path: Path) -> None:
    for row in _configuration(tmp_path)["settings"]:
        assert {"setting", "kind", "value", "origin", "consumer", "help"} <= set(row), row
        assert row["origin"] in {"declared_default", "contract", "user_file", "workspace_file", "environment", "argument", "detected"}, row
    assert _row(_configuration(tmp_path), "workspace.root")["value"] == str(tmp_path.resolve())
    assert _row(_configuration(tmp_path), "limits.lease_ttl_s")["origin"] == "contract"


def test_an_environment_override_wins_and_says_so(tmp_path: Path) -> None:
    document = _configuration(tmp_path, {"AAF_JEV_MODEL": "jev-x", "AAF_JEV_TIMEOUT": "7"})
    assert (_row(document, "rail.jev_model")["value"], _row(document, "rail.jev_model")["origin"]) == ("jev-x", "environment")
    assert (_row(document, "limits.jev_timeout_s")["value"], _row(document, "limits.jev_timeout_s")["origin"]) == (7.0, "environment")
    assert _row(_configuration(tmp_path), "rail.jev_model")["origin"] == "declared_default"


def test_a_key_is_reported_as_set_or_unset_and_never_echoed(tmp_path: Path) -> None:
    secret = "sk-test-not-a-real-key-123456"
    present = _configuration(tmp_path, {"AAF_DECISION_API_KEY": secret})
    assert _row(present, "rail.decision_key")["value"] == "SET"
    assert secret not in json.dumps(present)
    assert _row(_configuration(tmp_path), "rail.decision_key")["value"] == "UNSET"


def test_resolving_the_configuration_loads_no_console_module() -> None:
    code = (
        "import sys, tempfile, json;"
        "from pathlib import Path;"
        "from architect_framework.interfaces.runtime_config import runtime_configuration;"
        "runtime_configuration(Path(tempfile.mkdtemp()), None, {});"
        "print(json.dumps(sorted(m for m in sys.modules if m.startswith('architect_framework.console'))))"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env={**CLEAN_ENV, "PYTHONPATH": str(ROOT)}, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.splitlines()[-1]) == []


def _cli(*argv: str, cwd: Path) -> tuple[int, dict]:
    proc = subprocess.run([*LAUNCHER, *argv], capture_output=True, text=True, cwd=cwd, env={**CLEAN_ENV, "PYTHONIOENCODING": "utf-8"}, timeout=120)
    return proc.returncode, json.loads(proc.stdout)


def test_the_config_command_prints_the_runtime_fields_and_refuses_an_unknown_setting() -> None:
    with tempfile.TemporaryDirectory() as ws:
        code, out = _cli("config", cwd=Path(ws))
        assert code == 0 and out["status"] == "SUCCESS"
        assert [row["setting"] for row in out["settings"]] == FIELDS
        code, out = _cli("config", "--setting", "rail.jev_model", cwd=Path(ws))
        assert code == 0 and out["setting"]["value"] == "jev-latest"
        code, out = _cli("config", "--setting", "server.default_port", cwd=Path(ws))
        assert code == 2 and out["code"] == "ERR-CONFIG-SETTING-UNKNOWN" and out["known"] == FIELDS


def test_doctor_carries_the_same_configuration(tmp_path: Path) -> None:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    server = ArchitectMcpServer(tmp_path, contracts_dir=ROOT / "contracts")
    # The frame audit of this checkout fails for a reason of its own (baseline: a stray `agent-repl` entry in a frame leaf);
    # it is stubbed so the test reads the configuration section and nothing else.
    server.frame_catalog.audit_frames_integrity = lambda: {"status": "PASS"}  # type: ignore[method-assign]
    config = server.architect_doctor()["config"]
    assert [row["setting"] for row in config["settings"]] == FIELDS
    assert not [row for row in config["settings"] if row["setting"].startswith(("server.", "documents."))]
