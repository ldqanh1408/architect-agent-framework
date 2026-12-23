"""M12-13: save with compare-and-swap and three-way merge, conflicts, proposals, and the change hook."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

import architect_framework.application.stages  # noqa: F401  (loads the stages package before change.recompute)
from architect_framework.application.change.recompute import open_change, record_change
from architect_framework.application.documents.commands import (
    NO_BASE,
    DocumentCommands,
    merge3,
    reopen_on_change,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError

PAGE = "architecture/a.md"
BASE = "one\ntwo\nthree\nfour\n"


def commands(tmp: str, actor: str = "alice", hook: bool = False) -> DocumentCommands:
    root = Path(tmp)
    return DocumentCommands(
        root, layout_for(root), actor, on_change=reopen_on_change(root, record_change) if hook else None
    )


def first_revision(cmd: DocumentCommands, text: str = BASE) -> str:
    return str(cmd.save(PAGE, text, NO_BASE)["revision_id"])


def test_merge3_joins_distant_edits_and_refuses_overlapping_ones() -> None:
    assert merge3(BASE, "ONE\ntwo\nthree\nfour\n", "one\ntwo\nthree\nFOUR\n") == "ONE\ntwo\nthree\nFOUR\n"
    assert merge3(BASE, "one\nX\nthree\nfour\n", "one\nY\nthree\nfour\n") is None
    assert merge3(BASE, "one\nX\nthree\nfour\n", "one\nX\nthree\nfour\n") == "one\nX\nthree\nfour\n"
    assert merge3(BASE, "new\n" + BASE, "other\n" + BASE) is None


def test_a_save_from_the_head_writes_and_records_and_the_same_text_changes_nothing() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        rev = first_revision(cmd)
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == BASE
        assert cmd.save(PAGE, BASE, rev)["status"] == "UNCHANGED"
        second = cmd.save(PAGE, BASE + "five\n", rev)
        assert second["status"] == "SAVED" and len(cmd.store.history(PAGE)) == 2


def test_a_save_from_an_old_base_is_merged_when_the_edits_do_not_touch_the_same_lines() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        base = first_revision(cmd)
        cmd.save(PAGE, "ONE\ntwo\nthree\nfour\n", base)
        merged = commands(tmp, "bob").save(PAGE, "one\ntwo\nthree\nFOUR\n", base)
        assert merged["status"] == "MERGED"
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == "ONE\ntwo\nthree\nFOUR\n"


def test_overlapping_edits_become_a_conflict_that_changes_nothing_until_resolved() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        base = first_revision(cmd)
        cmd.save(PAGE, "one\nX\nthree\nfour\n", base)
        result = commands(tmp, "bob").save(PAGE, "one\nY\nthree\nfour\n", base)
        assert result["status"] == "CONFLICT"
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == "one\nX\nthree\nfour\n"
        assert len(cmd.open_conflicts()) == 1 and len(cmd.store.history(PAGE)) == 2
        done = commands(tmp, "bob").resolve_conflict(PAGE, base, "merged", "one\nXY\nthree\nfour\n")
        assert done["status"] == "RESOLVED" and not cmd.open_conflicts()
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == "one\nXY\nthree\nfour\n"


@pytest.mark.parametrize(
    ("choice", "expected"), [("mine", "one\nY\nthree\nfour\n"), ("theirs", "one\nX\nthree\nfour\n")]
)
def test_mine_and_theirs_resolve_to_the_named_text(choice: str, expected: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        base = first_revision(cmd)
        cmd.save(PAGE, "one\nX\nthree\nfour\n", base)
        commands(tmp, "bob").save(PAGE, "one\nY\nthree\nfour\n", base)
        cmd.resolve_conflict(PAGE, base, choice)
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == expected
        with pytest.raises(PipelineError):
            cmd.resolve_conflict(PAGE, base, choice)


def test_an_unknown_base_a_missing_merged_text_and_an_escaping_path_are_refused() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        first_revision(cmd)
        with pytest.raises(PipelineError):
            cmd.save(PAGE, "x", "rev-nope")
        with pytest.raises(SecurityError):
            cmd.save("../outside.md", "x", NO_BASE)
        with pytest.raises(PipelineError):
            cmd.resolve_conflict(PAGE, "rev-nope", "mine")


def test_a_proposal_leaves_the_page_alone_until_it_is_applied_and_can_be_rejected() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        base = first_revision(cmd)
        proposal = cmd.propose(PAGE, "tighten", "ONE\ntwo\nthree\nfour\n", base)["proposal_id"]
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == BASE
        cmd.save(PAGE, "one\ntwo\nthree\nFOUR\n", base)
        assert cmd.apply_proposal(proposal)["status"] == "MERGED"
        assert (Path(tmp) / PAGE).read_text(encoding="utf-8") == "ONE\ntwo\nthree\nFOUR\n"
        with pytest.raises(PipelineError):
            cmd.apply_proposal(proposal)
        other = cmd.propose(PAGE, "nope", "z\n", base)["proposal_id"]
        assert cmd.reject_proposal(other)["status"] == "REJECTED"
        with pytest.raises(PipelineError):
            cmd.apply_proposal(other)


def test_a_conflicting_proposal_stays_open() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp)
        base = first_revision(cmd)
        proposal = cmd.propose(PAGE, "t", "one\nY\nthree\nfour\n", base)["proposal_id"]
        cmd.save(PAGE, "one\nX\nthree\nfour\n", base)
        assert cmd.apply_proposal(proposal)["status"] == "CONFLICT"
        assert cmd._proposal(proposal)[1]["state"] == "open"


def test_a_changed_page_opens_a_change_so_finalize_needs_a_new_receipt() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = commands(tmp, hook=True)
        rev = first_revision(cmd)
        change = open_change(tmp)
        assert change is not None and change["reopened"] == [PAGE]
        cmd.save(PAGE, BASE + "five\n", rev)
        assert open_change(tmp) is not None
