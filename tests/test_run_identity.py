"""M12-05: a run has a real identity, an index lists the runs, and the journal records stages with a duration."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

import jsonschema

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.run_identity import RunIndex, RunJournal, duration_ms, new_run_id

ROOT = Path(__file__).resolve().parents[1]
SURFACE = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))


def validator(name: str) -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": SURFACE["$defs"]})


def test_a_run_id_is_unique_sortable_and_made_from_the_clock() -> None:
    first, second = new_run_id(0.0, "aaaaaaaa"), new_run_id(86400.0, "bbbbbbbb")
    assert first == "run-19700101T000000Z-aaaaaaaa" and first < second
    assert len({new_run_id() for _ in range(50)}) == 50
    assert re.fullmatch(r"run-\d{8}T\d{6}Z-[0-9a-f]{8}", new_run_id())


def test_the_fsm_makes_the_id_once_writes_it_and_a_second_process_reads_it_back() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        fsm = RunFSM(ROOT / "contracts", tmp)
        run_id = fsm.ensure_run_id()
        assert fsm.ensure_run_id() == run_id
        fsm.transition_to("STAGE0_PROBING", "start", expected_version=fsm.state_version)
        state = json.loads((Path(tmp) / ".aaf" / "pipeline-state.json").read_text(encoding="utf-8"))
        assert state["run_id"] == run_id
        assert RunFSM(ROOT / "contracts", tmp).ensure_run_id() == run_id
        events = [json.loads(line) for line in (Path(tmp) / ".aaf" / "events.jsonl").read_text("utf-8").splitlines()]
        assert {e["run_id"] for e in events} == {run_id}


def test_the_index_follows_the_state_and_lists_two_runs() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        fsm = RunFSM(ROOT / "contracts", tmp)
        fsm.transition_to("STAGE0_PROBING", "start", expected_version=fsm.state_version)
        index = RunIndex(Path(tmp) / ".aaf" / "runs" / "index.json")
        assert [r["state"] for r in index.runs()] == ["STAGE0_PROBING"]
        index.upsert("run-second", "STAGE0_PROBING")
        index.upsert("run-second", "FINALIZED_DONE", ended_at=5.0, receipt_id="rcpt-1")
        runs = index.runs()
        assert len(runs) == 2 and runs[1]["receipt_id"] == "rcpt-1" and runs[1]["ended_at"] == 5.0
        document = json.loads(index.path.read_text(encoding="utf-8"))
        validator("run_index").validate(document)


def test_a_stage_leaves_a_start_and_an_end_with_a_duration_and_both_fit_the_schema() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        journal = RunJournal(Path(tmp) / "events.jsonl", clock=lambda: 10.0)
        journal.append("stage_started", "r-1", stage="stage1")
        journal.append(
            "stage_ended", "r-1", stage="stage1", outcome="COMPLETED", duration_ms=duration_ms(10.0, 10.25), code=None
        )
        lines = [json.loads(line) for line in (Path(tmp) / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        for line in lines:
            validator("journal_event").validate(line)
        assert [line["event"] for line in lines] == ["stage_started", "stage_ended"]
        assert lines[1]["duration_ms"] == 250
        broken = {k: v for k, v in lines[1].items() if k != "duration_ms"}
        assert list(validator("journal_event").iter_errors(broken))
