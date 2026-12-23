"""Editor-write audit block detection, resume acceptance, and kept-page recognition (SPEC_05 S05.6).

When a person edits pages under ``architecture/**`` directly in an editor outside any host
hook during Stage 3, the wave audit blocks the run with ``ERR-UNAUTHORIZED-WRITE`` naming
the edited files. Resuming keeps those edits intact, records a ``person`` revision in
``RevisionStore``, verifies no other unauthorized writes exist on disk, retires the stale
wave baseline, and lets Stage 3/Stage 4 re-check the pages before the run ends.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.stage3_envelope import out_of_scope
from architect_framework.application.stages.stage3_wave_audit import (
    WAVE_BLOCK_MARKER,
    _reconcile_block_artifacts_for_rerun,
    _reconcile_events_for_step,
    load_wave_baseline,
    retire_wave_baseline,
    wave_audit_ignore,
)
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import SecurityError, TamperError

KEPT_EDITOR_EDIT_REASON = "kept editor edit on resume"


def _is_link_or_junction(path: Path) -> bool:
    return bool(path.is_symlink() or getattr(path, "is_junction", lambda: False)())


def is_output_page_path(rel_path: str, layout: WorkspaceLayout) -> bool:
    """Return True when ``rel_path`` is a clean workspace-relative path inside ``layout.output_root``."""
    norm = str(rel_path or "").strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm or "\x00" in norm or norm.startswith("/") or ".." in norm.split("/"):
        return False
    out_rel = layout.output_root.relative_to(layout.workspace_root).as_posix()
    return norm.startswith(f"{out_rel}/")


def editor_write_block_paths(workspace_root: Path | str) -> list[str]:
    """Return edited ``architecture/**`` page paths if the active block is a pure editor page write, else ``[]``."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    marker_path = layout.path("blocked_marker", name=WAVE_BLOCK_MARKER)
    if _is_link_or_junction(marker_path):
        raise TamperError("ERR-STATE-TAMPERED", f"Blocked marker {marker_path.name} is a symlink or junction.")
    if not marker_path.is_file():
        return []
    try:
        doc = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TamperError("ERR-STATE-TAMPERED", f"Blocked marker {marker_path.name} is unreadable: {exc}") from exc
    if not isinstance(doc, Mapping) or doc.get("code") != "ERR-UNAUTHORIZED-WRITE":
        return []
    raw_paths = doc.get("stray_paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        return []
    out_root = layout.output_root.resolve()
    verified: list[str] = []
    for item in raw_paths:
        if not isinstance(item, str) or not is_output_page_path(item, layout):
            return []
        norm = item.strip().replace("\\", "/")
        while norm.startswith("./"):
            norm = norm[2:]
        target = root / norm
        if _is_link_or_junction(target) or not target.is_file():
            return []
        resolved = target.resolve()
        if not resolved.is_relative_to(out_root):
            return []
        if norm not in verified:
            verified.append(norm)
    return verified


def accept_editor_edits_for_resume(
    workspace_root: Path | str,
    *,
    run_id: str | None = None,
    contracts_repo: Any | None = None,
) -> list[str]:
    """Keep pure ``architecture/**`` editor edits, record ``person`` revisions, verify no other stray writes, and retire baseline."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    paths = editor_write_block_paths(root)
    if not paths:
        return []
    baseline = load_wave_baseline(root)
    if baseline is None or not baseline.get("active"):
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Active wave audit baseline is missing while resuming editor edits.")

    effective_before: dict[str, tuple[int, int]] = {
        rel: (int(val[0]), int(val[1])) for rel, val in baseline["snapshot"].items()
    }
    for rel, expected_sha in (baseline.get("pub_key_hashes") or {}).items():
        pub_path = root / rel
        if not _is_link_or_junction(pub_path) and pub_path.is_file():
            PathGuard.assert_within_root(pub_path, root)
            if hashlib.sha256(pub_path.read_bytes()).hexdigest() == expected_sha:
                st_pub = pub_path.stat()
                effective_before[rel] = (st_pub.st_size, st_pub.st_mtime_ns)
    _reconcile_events_for_step(layout, baseline, effective_before)
    _reconcile_block_artifacts_for_rerun(layout, baseline, effective_before)
    for rel in paths:
        target = PathGuard.assert_within_root(root / rel, layout.output_root)
        if _is_link_or_junction(target) or not target.is_file():
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Edited page {rel} is not a regular file.")
        st = target.stat()
        effective_before[rel] = (st.st_size, st.st_mtime_ns)

    ignore = list(baseline.get("audit_ignore") or wave_audit_ignore(root, contracts_repo))
    remaining = out_of_scope(root, effective_before, list(baseline["scopes"]), ignore)
    if remaining:
        raise SecurityError(
            "ERR-UNAUTHORIZED-WRITE",
            f"Cannot resume with non-page unauthorized writes present: {', '.join(remaining)}",
        )

    effective_run_id = str(run_id or baseline.get("run_id") or "")
    store = RevisionStore(layout, effective_run_id or None)
    for rel in paths:
        target = PathGuard.assert_within_root(root / rel, layout.output_root)
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Edited page {rel} is unreadable UTF-8: {exc}") from exc
        store.record(rel, content, actor="person", reason=KEPT_EDITOR_EDIT_REASON)

    retire_wave_baseline(root)
    return paths


def kept_person_edited_pages(workspace_root: Path | str, planned: Sequence[str]) -> set[str]:
    """Planned pages whose on-disk UTF-8 content matches a resumed ``person`` editor edit in ``RevisionStore``."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    store = RevisionStore(layout)
    if not store.has_history():
        return set()
    kept: set[str] = set()
    for rel in planned:
        if not is_output_page_path(rel, layout):
            continue
        head = store.head(rel)
        if head is None or head.actor != "person" or head.reason != KEPT_EDITOR_EDIT_REASON:
            continue
        target = root / rel
        if _is_link_or_junction(target) or not target.is_file():
            continue
        raw = target.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Kept page {rel} is not valid UTF-8: {exc}") from exc
        if head.content_digest in {digest_of(text), digest_of(text.replace("\r\n", "\n"))}:
            kept.add(rel)
    return kept


__all__ = [
    "accept_editor_edits_for_resume",
    "editor_write_block_paths",
    "is_output_page_path",
    "kept_person_edited_pages",
]
