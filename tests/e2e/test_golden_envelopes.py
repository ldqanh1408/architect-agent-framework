"""M10-09: the envelopes of the scripted GJ-1, GJ-3, GJ-4 and GJ-6 runs are golden (decision D-26, tier T2).

Run with ``AAF_RECORD_GOLDEN=1`` to rewrite the files in ``tests/e2e/golden/`` (only when an envelope is meant to
change; the diff is then the review). Without it the test replays each journey and compares field by field.
"""

from __future__ import annotations

import copy
import os

import pytest

from tests.e2e.golden_scenarios import SCENARIOS, play
from tests.e2e.golden_support import GOLDEN_DIR, compare, project_transcript, read_golden, shape, write_golden

# The set of journeys is the scenarios' own: a new scenario without a golden file fails here.
NAMES = sorted(SCENARIOS)


@pytest.mark.parametrize("name", NAMES)
def test_the_replayed_journey_has_the_golden_envelopes(name: str) -> None:
    found = project_transcript(play(name))
    if os.environ.get("AAF_RECORD_GOLDEN") == "1":
        write_golden(name, found)
    assert compare(read_golden(name), found) == []


def test_every_journey_has_a_golden_file_and_no_golden_file_is_orphaned() -> None:
    assert sorted(path.stem for path in GOLDEN_DIR.glob("*.json")) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_a_golden_file_records_the_stage_walk_and_the_refusals(name: str) -> None:
    assert b"\r\n" not in (GOLDEN_DIR / f"{name}.json").read_bytes()
    rows = read_golden(name)
    states = {str(row["response"].get("state")) for row in rows if isinstance(row["response"], dict)}  # type: ignore[union-attr]
    assert "FINALIZED_DONE" in states or name == "gj3", states
    assert any(row["tool"] == "architect_run_step" for row in rows)


def test_the_comparison_sees_a_removed_an_added_and_a_changed_field() -> None:
    rows = read_golden("gj1")
    step = next(i for i, row in enumerate(rows) if isinstance(row["response"], dict) and "action" in row["response"])  # type: ignore[operator]
    removed, added, changed = (copy.deepcopy(rows) for _ in range(3))
    del removed[step]["response"]["action"]  # type: ignore[call-overload]
    added[step]["response"]["extra_field"] = "<str>"  # type: ignore[index]
    changed[step]["response"]["state"] = "NOT_A_STATE"  # type: ignore[index]
    assert any("action: expected -> missing" in d for d in compare(rows, removed))
    assert any("extra_field: missing -> found" in d for d in compare(rows, added))
    assert any("NOT_A_STATE" in d for d in compare(rows, changed))
    assert compare(rows, rows) == []


def test_data_values_are_reduced_to_types_and_vocabulary_values_are_kept() -> None:
    reduced = shape({"state": "S", "digest": "abc", "n": 3, "items": [{"id": "a"}, {"id": "b"}], "gone": None})
    assert reduced == {"digest": "<str>", "gone": "<null>", "items": [{"id": "<str>"}], "n": "<int>", "state": "S"}
