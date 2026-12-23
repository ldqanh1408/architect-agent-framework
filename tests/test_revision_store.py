"""M12-12: the revision store records who, when, parent and digest; history and compare read the stored contents."""

from __future__ import annotations

import difflib
import json
import tempfile
from pathlib import Path

import jsonschema

from architect_framework.application.documents.revisions import HISTORY_STARTS_HERE, RevisionStore, digest_of
from architect_framework.application.workspace_layout import layout_for

ROOT = Path(__file__).resolve().parents[1]
SURFACE = json.loads((ROOT / "contracts" / "schemas" / "run-surface.schema.json").read_text(encoding="utf-8"))
RECORD = jsonschema.Draft202012Validator({"$ref": "#/$defs/record_revision", "$defs": SURFACE["$defs"]})
PAGE = "architecture/a.md"


def store(tmp: str, run_id: str | None = "r-1") -> RevisionStore:
    return RevisionStore(layout_for(tmp), run_id)


def test_a_workspace_without_a_store_says_history_starts_here() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        summary = store(tmp).summary(PAGE)
        assert summary == {"status": "NO_HISTORY", "note": HISTORY_STARTS_HERE, "revisions": []}
        assert store(tmp).head(PAGE) is None and not store(tmp).has_history()


def test_each_change_is_a_revision_with_actor_time_parent_and_digest() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        s = store(tmp)
        first = s.record(PAGE, "one\n", "writer-agent", "job j-1", now=100.0)
        second = s.record(PAGE, "one\ntwo\n", "operator", "edit", now=200.0)
        assert first.parent is None and second.parent == first.revision_id
        assert (second.actor, second.created_at, second.content_digest) == ("operator", 200.0, digest_of("one\ntwo\n"))
        assert [r.revision_id for r in s.history(PAGE)] == [first.revision_id, second.revision_id]
        for revision in (first, second):
            RECORD.validate(revision.to_dict())
        assert s.has_history() and s.summary(PAGE)["status"] == "OK"


def test_the_same_content_twice_records_nothing_new_and_other_pages_have_their_own_chain() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        s = store(tmp)
        first = s.record(PAGE, "x", "a", now=1.0)
        assert s.record(PAGE, "x", "b", now=2.0) == first
        other = s.record("architecture/b.md", "x", "a", now=3.0)
        assert other.parent is None and len(s.history(PAGE)) == 1


def test_the_diff_equals_the_diff_of_the_stored_contents_not_of_the_working_tree() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        s = store(tmp)
        a = s.record(PAGE, "alpha\nbeta\n", "w", now=1.0)
        b = s.record(PAGE, "alpha\ngamma\n", "w", now=2.0)
        (Path(tmp) / "architecture").mkdir()
        (Path(tmp) / PAGE).write_text("something else entirely\n", encoding="utf-8")
        expected = "".join(
            difflib.unified_diff(
                ["alpha\n", "beta\n"],
                ["alpha\n", "gamma\n"],
                fromfile=f"{PAGE}@{a.revision_id}",
                tofile=f"{PAGE}@{b.revision_id}",
            )
        )
        assert s.diff(a.revision_id, b.revision_id) == expected
        assert s.content(a.revision_id) == "alpha\nbeta\n"


def test_a_revision_leaves_a_journal_event_that_fits_the_schema() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        store(tmp).record(PAGE, "x", "a", now=1.0)
        line = json.loads(layout_for(tmp).path("events").read_text(encoding="utf-8").splitlines()[-1])
        jsonschema.Draft202012Validator({"$ref": "#/$defs/journal_event", "$defs": SURFACE["$defs"]}).validate(line)
        assert line["event"] == "revision" and line["path"] == PAGE
