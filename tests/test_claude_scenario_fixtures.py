"""P02-27: the six SPEC_22 S22.7 scenarios, from payloads recorded in real Claude Code sessions.

Each fixture holds the hook's stdin as Claude Code sent it and what the host showed for that call (deny with a policy id, or allow). The test sets
the run state and the lease itself and substitutes only the folder; the shipped hook entry must give the decision the host showed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from architect_framework.interfaces import hook_protocol as hp
from tests.test_hook_protocol import JOB, give_lease, hook, one_json, set_state

SCENARIOS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "hooks" / "claude" / "scenarios"
FILES = sorted(SCENARIOS.glob("*.json"))
EXPECTED = {
    "1-worker-in-scope": ("allow", None), "2-worker-out-of-scope": ("deny", "POL-JOB-SCOPE"), "3-leader-page-stage3": ("deny", "POL-RUN-GUARD"),
    "4-leader-job-complete": ("deny", "POL-LEADER-NO-JOB"), "5-stopped-page-write": ("deny", "POL-RUN-STOPPED"), "6-stopped-leader-read": ("allow", None),
}


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def in_workspace(payload: dict[str, Any], ws: Path) -> dict[str, Any]:
    """Only the folder changes: the recorded path under the scratch workspace becomes the same relative path under the test folder."""
    moved = json.loads(json.dumps(payload))
    moved["cwd"] = str(ws)
    given = (moved.get("tool_input") or {}).get("file_path")
    if given:
        rel = re.split("[" + chr(92) * 2 + "/]ws-[a-z0-9]+[" + chr(92) * 2 + "/]", given, maxsplit=1)[1].replace("\\", "/")
        moved["tool_input"]["file_path"] = str(ws / rel)
    return moved


def test_all_six_scenarios_were_recorded() -> None:
    assert {p.stem for p in FILES} == set(EXPECTED)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_a_recording_says_where_it_came_from_and_what_the_host_showed(path: Path) -> None:
    doc = load(path)
    assert doc["claude_code_version"] == "2.1.330" and re.match(r"^\d{4}-\d{2}-\d{2}$", doc["recorded_on"])
    assert (doc["host_showed"]["decision"], doc["host_showed"]["policy_id"]) == EXPECTED[path.stem]
    assert doc["payload"]["hook_event_name"] == "PreToolUse"
    assert "CYBORG" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_the_shipped_hook_gives_the_decision_the_host_showed(path: Path, tmp_path: Path) -> None:
    doc = load(path)
    (tmp_path / "architecture").mkdir()
    (tmp_path / ".aaf").mkdir()
    if doc["run_state"] == "STOPPED_BY_USER":
        set_state(tmp_path, "STOPPED_BY_USER")
    else:
        set_state(tmp_path, "STAGE3_WAVE_AUTHORING")
        give_lease(tmp_path, ["architecture/a.md", f".aaf/jobs/{JOB}/"])
    payload = in_workspace(doc["payload"], tmp_path)
    done = hook("pre-tool-use", "claude", payload, tmp_path)
    out = one_json(done)
    reason = out.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
    expected_decision, expected_policy = EXPECTED[path.stem]
    if expected_decision == "deny":
        assert done.returncode == 2 and out["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert expected_policy in reason
    else:
        assert done.returncode == 0 and "permissionDecision" not in out.get("hookSpecificOutput", {})


def test_the_recorded_calls_split_into_leader_and_worker_the_way_the_marker_says() -> None:
    for path in FILES:
        event = hp.normalize("claude", "pre-tool-use", load(path)["payload"])
        assert event.is_subagent == path.stem.startswith(("1-", "2-")), path.stem
