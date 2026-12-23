"""Behavioral tests for Windows long-path (\\\\?\\) support in commit I/O and PathGuard (P06-23, S05.6)."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from architect_framework.application.kernel import atomic_commit
from architect_framework.application.kernel.atomic_commit import (
    atomic_write,
    commit_files_idempotent,
    extended,
    load_receipt,
    recover_journal,
    write_receipt_file,
)
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.domain.errors import SecurityError


def _win_extended(path: Path) -> Path:
    if os.name != "nt":
        return path
    raw = os.fspath(path)
    if raw.startswith("\\\\?\\"):
        return path
    abs_path = os.path.abspath(raw)
    if abs_path.startswith("\\\\"):
        return Path("\\\\?\\UNC" + abs_path[1:])
    return Path("\\\\?\\" + abs_path)


@pytest.fixture
def long_workspace():
    root = Path(tempfile.mkdtemp(prefix="aaf_lp_")).resolve()
    try:
        yield root
    finally:
        shutil.rmtree(_win_extended(root), ignore_errors=False)


def _deep_rel_page(root: Path) -> str:
    """Build a workspace-relative page path whose full path exceeds 260 characters."""
    rel = Path("02-domains") / ("cluster_" + "a" * 70) / ("sub_" + "b" * 70) / ("leaf_" + "c" * 70) / "page.md"
    full_len = len(str(root / rel))
    assert full_len > 260, f"Expected >260 chars, got {full_len}"
    return rel.as_posix()


def test_windows_long_path_commit_round_trip(long_workspace: Path) -> None:
    """AC1: Commit and read back a >260-char page path through PathGuard + commit_files_idempotent."""
    rel_page = _deep_rel_page(long_workspace)
    full_target = long_workspace / rel_page

    guarded = PathGuard.assert_within_root(full_target, long_workspace)
    PathGuard.assert_write_scope(guarded, ["02-domains/**"], long_workspace)
    assert guarded.relative_to(long_workspace).as_posix() == rel_page

    content = "# Deep Domain Page\nCommitted across MAX_PATH.\n"
    receipt = commit_files_idempotent(long_workspace, {rel_page: content}, "lp-key-1")
    assert receipt["status"] == "COMMITTED"
    assert receipt["duplicate"] is False
    assert receipt["committed_files"] == [rel_page]

    loaded = load_receipt(long_workspace, "lp-key-1")
    assert loaded is not None
    assert loaded["committed_files"] == [rel_page]

    disk_path = extended(full_target)
    assert disk_path.exists()
    assert disk_path.read_text(encoding="utf-8") == content

    replay = commit_files_idempotent(long_workspace, {rel_page: content}, "lp-key-1")
    assert replay["duplicate"] is True


def test_windows_long_path_atomic_write_and_recover(long_workspace: Path) -> None:
    """AC1: atomic_write, write_receipt_file, and recover_journal work when workspace & targets exceed 260 chars."""
    deep_root = long_workspace / ("w_" + "x" * 90) / ("w_" + "y" * 90) / ("w_" + "z" * 40)
    assert len(str(deep_root)) > 240
    rel_page = "02-domains/" + ("seg_" + "m" * 40) + "/page.md"
    full_target = deep_root / rel_page
    assert len(str(full_target)) > 280

    written = atomic_write(full_target, "initial-long-content")
    assert written == full_target.resolve()
    assert extended(full_target).read_text(encoding="utf-8") == "initial-long-content"

    receipt_path = write_receipt_file(deep_root, "deep-receipt.json", {"ok": True})
    assert extended(receipt_path).read_text(encoding="utf-8").strip().startswith("{")

    # Simulate PREPARED commit already on disk and recover via recover_journal
    rec_rel = "02-domains/" + ("seg_" + "n" * 40) + "/recovered.md"
    rec_target = deep_root / rec_rel
    assert len(str(rec_target)) > 280
    atomic_write(rec_target, "recovered-body")
    digest = atomic_commit._content_digest("recovered-body")
    atomic_commit.append_journal(
        deep_root,
        {"event": "PREPARED", "idempotency_key": "rec-lp-1", "files": {rec_rel: digest}},
    )

    summary = recover_journal(deep_root)
    assert "rec-lp-1" in summary["completed"]
    assert load_receipt(deep_root, "rec-lp-1") is not None

    # Simulate mismatched PREPARED entry -> rolled back (unlinked) even > 260 chars
    bad_rel = "02-domains/" + ("seg_" + "p" * 40) + "/stale.md"
    bad_target = deep_root / bad_rel
    atomic_write(bad_target, "corrupt-partial")
    atomic_commit.append_journal(
        deep_root,
        {"event": "PREPARED", "idempotency_key": "rec-lp-bad", "files": {bad_rel: "0" * 64}},
    )
    summary_bad = recover_journal(deep_root)
    assert "rec-lp-bad" in summary_bad["rolled_back"]
    assert not extended(bad_target).exists()


def test_posix_no_extended_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AC2: On POSIX (os.name != 'nt'), extended() and atomic_write() do not add \\\\?\\ prefix."""
    monkeypatch.setattr(atomic_commit, "_is_windows", lambda: False)

    posix_sample = Path("/tmp/workspace/02-domains/leaf/page.md")
    assert extended(posix_sample) == posix_sample
    assert not str(extended(posix_sample)).startswith("\\\\?\\")
    rel_sample = Path("02-domains/leaf/page.md")
    assert extended(rel_sample) == rel_sample

    recorded_dsts: list[str] = []
    real_replace = os.replace

    def spy_replace(src: os.PathLike[str] | str, dst: os.PathLike[str] | str) -> None:
        recorded_dsts.append(os.fspath(dst))
        real_replace(src, dst)

    monkeypatch.setattr(atomic_commit.os, "replace", spy_replace)
    target = tmp_path / "02-domains" / "page.md"
    atomic_write(target, "posix-noop-check")

    assert target.read_text(encoding="utf-8") == "posix-noop-check"
    assert len(recorded_dsts) == 1
    assert not recorded_dsts[0].startswith("\\\\?\\")


def test_path_guard_refuses_escapes_with_extended_prefix(long_workspace: Path) -> None:
    """AC3: PathGuard accepts valid \\\\?\\ in-root paths while refusing escapes, traversals, and out-of-scope paths."""
    rel_page = _deep_rel_page(long_workspace)
    valid_target = long_workspace / rel_page
    ext_valid = extended(valid_target)
    ext_root = extended(long_workspace)

    # Valid \\?\ path passes both root and scope checks
    resolved = PathGuard.assert_within_root(ext_valid, long_workspace)
    assert resolved == valid_target.resolve()
    PathGuard.assert_write_scope(ext_valid, ["02-domains/**"], ext_root)

    # Traversal escape with \\?\ prefix against plain root
    escape_up = Path(str(ext_root) + "\\..\\outside.txt")
    with pytest.raises(SecurityError, match="Path escape detected") as exc_info:
        PathGuard.assert_within_root(escape_up, long_workspace)
    assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"

    # Mixed forward-slash traversal escape with \\?\ prefix
    escape_slash = str(ext_root) + "/sub/../../outside.txt"
    with pytest.raises(SecurityError, match="Path escape detected"):
        PathGuard.assert_within_root(escape_slash, long_workspace)

    # Escape with both target and root prefixed with \\?\
    outside_sibling = Path(str(ext_root.parent) + "\\outside_sibling.txt")
    with pytest.raises(SecurityError, match="Path escape detected"):
        PathGuard.assert_within_root(outside_sibling, ext_root)

    # Out-of-scope write with \\?\ prefix
    out_of_scope = extended(long_workspace / "src" / "forbidden.py")
    with pytest.raises(SecurityError, match="outside authorized scopes"):
        PathGuard.assert_write_scope(out_of_scope, ["02-domains/**"], ext_root)


def test_path_guard_allows_in_root_with_extended_prefix_and_blocks_ads(long_workspace: Path) -> None:
    """AC3: PathGuard handles \\\\?\\ on root or target without false ADS errors and still blocks real ADS."""
    rel_page = _deep_rel_page(long_workspace)
    valid_target = long_workspace / rel_page
    ext_root = extended(long_workspace)

    # Plain target against \\?\ root must not falsely trigger ADS error
    resolved = PathGuard.assert_within_root(valid_target, ext_root)
    assert resolved == valid_target.resolve()
    assert resolved.relative_to(long_workspace).as_posix() == rel_page

    # Real NTFS Alternate Data Stream with \\?\ prefix must still be blocked
    ads_target = Path(str(extended(valid_target)) + ":hidden_stream")
    with pytest.raises(SecurityError, match="Alternate Data Stream forbidden") as exc_info:
        PathGuard.assert_within_root(ads_target, long_workspace)
    assert exc_info.value.code == "ERR-UNAUTHORIZED-WRITE"
