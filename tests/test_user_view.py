"""P02-17: `user_view` in every result (SPEC_18 S18.2, S18.3, S18.5 rule 1).

One function builds the view from state the runtime holds; MCP, the CLI, the session-start hook and doctor all use it, so the same state reads the
same everywhere. The words come from contracts/pipeline-fsm.yml, and the forbidden internal names are read from the contracts, not kept in a list here.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
import yaml

from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.read_models import user_view as uv
from architect_framework.domain.models import interaction as model

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
FSM = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
FIELDS = {"headline", "progress", "needs_you", "next", "command", "files", "workspace"}
TEXT_KEYS = ("headline", "progress", "next")
DP_IDS = sorted({match for text in (ROOT / "contracts").glob("*.yml") for match in re.findall(r"\bDP-[A-Z0-9]+\b", text.read_text(encoding="utf-8"))})


def workspace(tmp_path: Path, state: str) -> Path:
    (tmp_path / ".aaf").mkdir(exist_ok=True)
    (tmp_path / "architecture").mkdir(exist_ok=True)
    (tmp_path / ".aaf" / "pipeline-state.json").write_text(json.dumps({"state": state, "current_state": state, "state_revision": 4, "run_id": "run-1"}), encoding="utf-8")
    return tmp_path


def user_texts(view: dict[str, Any]) -> list[str]:
    texts = [str(view[key]) for key in TEXT_KEYS if view[key]]
    need = view["needs_you"]
    if need:
        texts += [need["why"], need["text"], *[option["label"] for option in need["options"]]]
    return texts


def forbidden(text: str) -> list[str]:
    """Rule 1: internal names the person must never read."""
    found = [name for name in [".aaf", *FSM["states"], *DP_IDS] if name in text]
    if "wave--" in text or re.search(r"\b[0-9a-f]{12,}\b", text) or re.search(r"[{\[]\s*\"", text):
        found.append("job id, hex string or raw JSON")
    return found


def run_cli(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "AAF_WORKSPACE": str(tmp_path)}
    return subprocess.run([sys.executable, str(LAUNCHER), "--bootstrap", "--workspace", str(tmp_path), *args], capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp_path, env=env)


@pytest.mark.parametrize("state", FSM["states"])
def test_every_state_has_a_view_with_the_six_fields_and_no_internal_name(tmp_path: Path, state: str) -> None:
    view = uv.build_user_view(workspace(tmp_path, state), ROOT)
    assert set(view) == FIELDS
    assert view["headline"].strip() and view["next"].strip()
    assert [forbidden(text) for text in user_texts(view)] == [[] for _ in user_texts(view)], (state, user_texts(view))
    assert all(".aaf" not in path for path in view["files"])


def test_a_waiting_state_says_why_in_the_words_of_the_fsm_contract(tmp_path: Path) -> None:
    for state, row in FSM["pending"].items():
        view = uv.build_user_view(workspace(tmp_path, state), ROOT)
        assert view["headline"] == row["plain"], state
    assert FSM["pending"]["STAGE2_AWAITING_TREE_APPROVAL"]["plain"].startswith("The plan")


def test_no_run_reads_as_nothing_started_and_names_the_slash_command(tmp_path: Path) -> None:
    view = uv.build_user_view(tmp_path, ROOT)
    assert set(view) == FIELDS and view["command"] == "/architect-design" and view["needs_you"] is None
    assert forbidden(view["headline"] + view["next"]) == []


def test_an_open_request_becomes_needs_you_with_plain_labels(tmp_path: Path) -> None:
    ws = workspace(tmp_path, "STAGE2_AWAITING_TREE_APPROVAL")
    # The request is raised now: build_user_view reads it with the real clock, and a request raised at a fixed date
    # expires DEFAULT_TTL (7 days) later - this fixture's 2026-11-21 one stopped being open on 2026-11-28 (P05-34).
    def clock() -> datetime:
        return datetime.now(timezone.utc)
    service = InteractionService(ws, clock=clock)
    service.raise_request(run_id="run-1", workspace_id="ws-1", state_version=4, subject_digest="a" * 64, type="APPROVAL", question_id="approve_tree",
                          prompt_intent="Approve the plan.", subject_kind="plan", options=model.approval_options())
    need = uv.build_user_view(ws, ROOT)["needs_you"]
    assert need["kind"] == "approval" and need["request_id"].startswith("req-") and need["why"].strip() and need["text"] == "Approve the plan."
    assert [option["option_id"] for option in need["options"]] == ["approve", "reject", "defer"]
    assert all(option["label"].strip() and "detail" in option for option in need["options"]) and need["allow_text"] is False


def test_skipped_user_files_are_named_with_their_reason_and_never_a_runtime_path(tmp_path: Path) -> None:
    ws = workspace(tmp_path, "STAGE1_HARVESTING")
    (ws / ".aaf" / "source-inventory.json").write_text(json.dumps({"source_count": 12, "files": [], "skipped": [
        {"path": "docs/diagram.bin", "reason": "built-in skip list"}, {"path": ".aaf/derived/x.json", "reason": "runtime file"}]}), encoding="utf-8")
    view = uv.build_user_view(ws, ROOT)
    assert "12" in view["progress"] and "diagram.bin" in view["progress"] and "built-in skip list" in view["progress"]
    assert view["files"] == ["docs/diagram.bin"] and ".aaf" not in json.dumps(view)


def test_the_same_state_reads_the_same_on_mcp_cli_and_the_hook(tmp_path: Path) -> None:
    ws = workspace(tmp_path, "STAGE3_WAVE_AUTHORING")
    expected = uv.build_user_view(ws, ROOT)
    from architect_framework.interfaces.cli.main import build_server

    mcp = build_server("mcp", ws).call_tool("architect_runs_observe", {})["user_view"]
    cli = json.loads(run_cli(tmp_path, "observe").stdout)["user_view"]
    assert mcp == cli == expected
    hook = subprocess.run([sys.executable, str(LAUNCHER), "--bootstrap", "hook", "session-start", "--harness", "claude"], input=json.dumps({"session_id": "s", "cwd": str(ws), "hook_event_name": "SessionStart", "source": "startup"}),
                          capture_output=True, text=True, timeout=120, cwd=ws, env={**os.environ, "AAF_HOOK_BUDGET_S": "30"})
    context = json.loads(hook.stdout)["hookSpecificOutput"]["additionalContext"]
    assert expected["headline"] in context and expected["next"] in context and forbidden(context.split("ArchitectMcpServer")[0]) == []


def test_every_mcp_tool_result_carries_a_user_view(tmp_path: Path) -> None:
    ws = workspace(tmp_path, "STAGE0_PROBING")
    from architect_framework.interfaces.cli.main import build_server

    server = build_server("mcp", ws)
    for tool in ("architect_runs_observe", "architect_doctor", "architect_capabilities"):
        result = server.call_tool(tool, {})
        assert isinstance(result, dict) and set(result["user_view"]) == FIELDS, tool


def test_doctor_prints_one_line_per_check_with_a_mark_and_the_fix_for_each_failure(tmp_path: Path) -> None:
    ws = workspace(tmp_path, "UNINITIALIZED")
    done = run_cli(tmp_path, "doctor")
    doc = json.loads(done.stdout)
    lines = doc["lines"]
    assert lines and all(line[0] in "✓✗" for line in lines)
    assert all(" - " in line for line in lines if line.startswith("✗")), "a failing check names its fix"
    assert doc["user_view"]["headline"].strip() and [forbidden(line) for line in lines] == [[] for _ in lines]
    assert ws.is_dir()
