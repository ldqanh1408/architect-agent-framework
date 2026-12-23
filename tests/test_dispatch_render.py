"""Tests for P06-21: details.host_call in DISPATCH envelopes and > max_parallel batch splitting (S05.4, S07.1)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

import architect_framework  # noqa: F401
from architect_framework.application.dispatch_strategy import (
    harness_descriptor,
    render_dispatch,
    render_dispatch_batches,
    run_scripted,
)
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.ports.harness_port import DispatchPlan

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
ENVELOPE_VALIDATOR = jsonschema.Draft202012Validator({"$ref": "#/$defs/action_envelope", "$defs": SCHEMA["$defs"]})


def _make_jobs(count: int) -> list[dict[str, str]]:
    return [{"job_id": f"wave--w1--job-{i:02d}", "label": f"wave--w1--job-{i:02d}", "prompt": f"read job {i}"} for i in range(count)]


@pytest.mark.parametrize("harness", ["dsh", "claude"])
def test_golden_host_call_dsh_and_claude_in_dispatch_envelope(tmp_path: Path, harness: str) -> None:
    """AC1: DISPATCH envelope carries details.host_call matching render_dispatch for DSH and Claude Code."""
    fsm = RunFSM(ROOT / "contracts", tmp_path)
    fsm.current_state = "STAGE2_AWAITING_TREE_APPROVAL"
    leader = UltraThinLeader(fsm, plan_approved=lambda: True, harness_id=harness)

    envelope = leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
    payload = envelope.to_dict()
    ENVELOPE_VALIDATOR.validate(payload)

    assert envelope.action == "DISPATCH"
    assert envelope.details is not None
    assert "host_call" in envelope.details

    _, descriptor = harness_descriptor(harness, tmp_path)
    expected = render_dispatch(
        harness,
        descriptor,
        [{"job_id": envelope.job_id or "", "label": envelope.job_id or "", "prompt": envelope.subagent_prompt or ""}],
    ).to_dict()
    host_call = envelope.details["host_call"]
    assert host_call == expected

    if harness == "dsh":
        assert host_call["tool"] == "workflow"
        assert host_call["strategy_kind"] == "script_parallel"
        assert host_call["run_in_background"] is False
        assert host_call["max_parallel"] is None
        assert host_call["args"]["args"]["batches"] == [{"id": envelope.job_id, "p": envelope.subagent_prompt}]
        assert host_call["script"] == descriptor["dispatch_strategy"]["script_template"]
        assert "wait_agent" in host_call["instruction"]
    else:
        assert host_call["tool"] == "Task"
        assert host_call["strategy_kind"] == "native_parallel"
        assert host_call["run_in_background"] is False
        assert host_call["max_parallel"] is None
        assert host_call["args"] == {
            "calls": [
                {
                    "subagent_type": "general-purpose",
                    "description": envelope.job_id,
                    "prompt": envelope.subagent_prompt,
                }
            ]
        }
        assert "script" not in host_call

    rehydrated = DispatchPlan(**host_call)
    seen: list[tuple[str, dict[str, Any]]] = []
    run_scripted(rehydrated, lambda tool, args: seen.append((tool, args)))
    assert len(seen) == 1
    assert seen[0][0] == ("workflow" if harness == "dsh" else "Task")


def test_runtime_job_dispatch_has_no_host_call_and_detected_harness_sets_host_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runtime-executed jobs do not emit host_call; detected workspace harness is used when harness_id is omitted."""
    for var in ("DSH_SESSION_ID", "CLAUDE_PLUGIN_ROOT", "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_DATA"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / ".dsh").mkdir()
    fsm = RunFSM(ROOT / "contracts", tmp_path)
    leader = UltraThinLeader(fsm)

    runtime_env = leader._dispatch("UNINITIALIZED")
    assert runtime_env.details is not None
    assert runtime_env.details["executed_by"] == "runtime"
    assert "host_call" not in runtime_env.details

    worker_env = leader._dispatch("STAGE2_AWAITING_TREE_APPROVAL")
    assert worker_env.details is not None
    assert worker_env.details["executed_by"] == "worker"
    assert worker_env.details["host_call"]["harness_id"] == "dsh"
    assert worker_env.details["host_call"]["tool"] == "workflow"


@pytest.mark.parametrize("harness", ["dsh", "claude"])
def test_jobs_exceeding_max_parallel_split_into_batches(harness: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC2: unbounded default sends all jobs together; explicit max_parallel or AAF_MAX_PARALLEL splits into batches."""
    _, descriptor = harness_descriptor(harness)
    jobs = _make_jobs(9)

    unbounded_batches = render_dispatch_batches(harness, descriptor, jobs)
    assert len(unbounded_batches) == 1
    assert unbounded_batches[0].max_parallel is None
    assert len(unbounded_batches[0].args["args"]["batches"] if harness == "dsh" else unbounded_batches[0].args["calls"]) == 9

    capped_descriptor = {
        **descriptor,
        "dispatch_strategy": {**descriptor["dispatch_strategy"], "max_parallel": 4},
        "subagents": {**descriptor["subagents"], "max_parallel": 4},
    }
    batches = render_dispatch_batches(harness, capped_descriptor, jobs)
    assert [len(b.args["args"]["batches"] if harness == "dsh" else b.args["calls"]) for b in batches] == [4, 4, 1]

    recorded: list[tuple[str, dict[str, Any]]] = []
    for batch in batches:
        assert batch.max_parallel == 4
        assert batch.run_in_background is False
        run_scripted(batch, lambda tool, args: recorded.append((tool, args)))

    if harness == "dsh":
        assert [tool for tool, _ in recorded] == ["workflow", "workflow", "workflow"]
        reconstructed = [item["id"] for _, args in recorded for item in args["args"]["batches"]]
    else:
        assert [tool for tool, _ in recorded] == ["Task"] * 9
        reconstructed = [args["description"] for _, args in recorded]
    assert reconstructed == [j["job_id"] for j in jobs]

    monkeypatch.setenv("AAF_MAX_PARALLEL", "4")
    env_batches = render_dispatch_batches(harness, descriptor, jobs)
    assert [len(b.args["args"]["batches"] if harness == "dsh" else b.args["calls"]) for b in env_batches] == [4, 4, 1]

    assert render_dispatch_batches(harness, capped_descriptor, []) == []
    assert len(render_dispatch_batches(harness, capped_descriptor, _make_jobs(4))) == 1
    assert len(render_dispatch_batches(harness, capped_descriptor, _make_jobs(5))) == 2


def test_render_dispatch_batches_fails_closed_on_invalid_descriptor() -> None:
    """T10: Invalid call_shape or non-positive/bool max_parallel raises ERR-INVALID-HARNESS even on empty jobs."""
    _, descriptor = harness_descriptor("dsh")
    bad_shape = {**descriptor, "dispatch_strategy": {**descriptor["dispatch_strategy"], "call_shape": "unknown"}}
    with pytest.raises(SchemaError) as exc_shape:
        render_dispatch_batches("dsh", bad_shape, [])
    assert exc_shape.value.code == "ERR-INVALID-HARNESS"

    for bad_limit in (0, -1, True):
        bad_parallel = {**descriptor, "dispatch_strategy": {**descriptor["dispatch_strategy"], "max_parallel": bad_limit}}
        with pytest.raises(SchemaError) as exc_lim:
            render_dispatch_batches("dsh", bad_parallel, _make_jobs(2))
        assert exc_lim.value.code == "ERR-INVALID-HARNESS"
