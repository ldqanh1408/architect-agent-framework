"""Document commands for a person: save with compare-and-swap and a three-way merge, conflicts, proposals (task M12-13).

A save names the revision it was made from (``base_revision``). When the page has moved on, the two edits are merged
line by line against that base; edits that touch the same lines are never merged silently - the save becomes a
conflict record the person resolves with ``mine``, ``theirs`` or a ``merged`` text. A proposal is a save held back
until someone applies it. Every change that reaches a page calls ``on_change(path, revision)``; the shipped
composition wires that to the change ledger so the impacted work reopens and a new receipt is needed.
"""

from __future__ import annotations

import difflib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from architect_framework.application.documents.revisions import Revision, RevisionStore, digest_of
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.workspace_layout import WorkspaceLayout
from architect_framework.domain.errors import PipelineError, SecurityError

ERR_BASE = "ERR-DOCUMENT-BASE-UNKNOWN"
ERR_CONFLICT = "ERR-DOCUMENT-CONFLICT-UNKNOWN"
ERR_PROPOSAL = "ERR-DOCUMENT-PROPOSAL-UNKNOWN"
ERR_PATH = "ERR-UNAUTHORIZED-WRITE"
NO_BASE = "none"  # the base of a page that has no revision yet

ChangeHook = Callable[[str, Revision], None]


def _hunks(
    base: list[str], other: list[str], orig: list[str] | None = None
) -> list[tuple[int, int, list[str], list[str]]]:
    matcher = difflib.SequenceMatcher(None, base, other, autojunk=False)
    src = other if orig is None else orig
    return [(i1, i2, other[j1:j2], src[j1:j2]) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def _emit_untouched_line(base_line: str, theirs_line: str | None) -> str:
    if theirs_line is None or base_line == theirs_line or base_line.endswith("\r\n"):
        return base_line
    return theirs_line


def merge3(base: str, mine: str, theirs: str, *, preserve_eol: bool = False) -> str | None:
    """The merge of two edits of ``base``, or ``None`` when they touch the same lines differently."""
    base_orig = base.splitlines(keepends=True)
    mine_orig = mine.splitlines(keepends=True)
    theirs_orig = theirs.splitlines(keepends=True)
    base_cmp = [ln.replace("\r\n", "\n") for ln in base_orig] if preserve_eol else base_orig
    mine_cmp = [ln.replace("\r\n", "\n") for ln in mine_orig] if preserve_eol else mine_orig
    theirs_cmp = [ln.replace("\r\n", "\n") for ln in theirs_orig] if preserve_eol else theirs_orig

    equal_theirs: dict[int, str] = {}
    if preserve_eol:
        for tag, i1, i2, j1, _j2 in difflib.SequenceMatcher(None, base_cmp, theirs_cmp, autojunk=False).get_opcodes():
            if tag == "equal":
                for offset in range(i2 - i1):
                    equal_theirs[i1 + offset] = theirs_orig[j1 + offset]

    tagged = [(h, "mine") for h in _hunks(base_cmp, mine_cmp, mine_orig)]
    tagged += [(h, "theirs") for h in _hunks(base_cmp, theirs_cmp, theirs_orig)]
    out: list[str] = []
    pos = 0
    prev: tuple[int, int, list[str]] | None = None
    for (start, end, rep_cmp, rep_orig), _side in sorted(
        tagged, key=lambda t: (t[0][0], t[0][1], 0 if t[1] == "theirs" else 1)
    ):
        if prev is not None and (start < prev[1] or start == prev[0]):
            if (start, end, rep_cmp) == prev:
                continue
            return None
        for idx in range(pos, start):
            out.append(_emit_untouched_line(base_orig[idx], equal_theirs.get(idx)) if preserve_eol else base_orig[idx])
        out.extend(rep_orig)
        pos, prev = end, (start, end, rep_cmp)
    for idx in range(pos, len(base_orig)):
        out.append(_emit_untouched_line(base_orig[idx], equal_theirs.get(idx)) if preserve_eol else base_orig[idx])
    return "".join(out)


class DocumentCommands:
    def __init__(
        self,
        workspace_root: Path,
        layout: WorkspaceLayout,
        actor: str,
        run_id: str | None = None,
        on_change: ChangeHook | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = workspace_root.resolve()
        self.layout = layout
        self.actor = actor
        self.store = RevisionStore(layout, run_id)
        self.on_change = on_change
        self.clock = clock
        self.proposals = layout.path("proposals_dir")

    @property
    def conflicts(self) -> Path:
        return self.store.conflicts

    # -- helpers ---------------------------------------------------------------------------------------------

    def _target(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if Path(path).is_absolute() or ".." in Path(path).parts or not target.is_relative_to(self.root):
            raise SecurityError(ERR_PATH, f"{path!r} is not a path inside the workspace")
        return target

    def _base_content(self, path: str, base_revision: str) -> str:
        if base_revision == NO_BASE:
            return ""
        revision = self.store.get(base_revision)
        if revision is None or revision.path != path:
            raise PipelineError(ERR_BASE, f"{base_revision!r} is not a revision of {path}; open the page again")
        return self.store.content(base_revision)

    def _commit(
        self,
        path: str,
        content: str,
        reason: str,
        *,
        actor: str | None = None,
        base_revision: str | None = None,
    ) -> Revision:
        atomic_write(self._target(path), content.encode("utf-8"))
        effective_base = None if base_revision in (None, NO_BASE) else base_revision
        revision = self.store.record(
            path,
            content,
            actor or self.actor,
            reason,
            now=self.clock(),
            base_revision=effective_base,
        )
        if self.on_change is not None:
            self.on_change(path, revision)
        return revision

    def _head_content(self, path: str) -> str:
        head = self.store.head(path)
        return self.store.content(head.revision_id) if head else ""

    # -- save ------------------------------------------------------------------------------------------------

    def save(self, path: str, content: str, base_revision: str) -> dict[str, Any]:
        """Compare-and-swap: write when ``base_revision`` is the head, merge when it is not, record a conflict if it cannot."""
        base_text = self._base_content(path, base_revision)
        head = self.store.head(path)
        head_id = head.revision_id if head else NO_BASE
        if base_revision == head_id:
            if head is not None and digest_of(content) == head.content_digest:
                return {"status": "UNCHANGED", "revision_id": head_id}
            return self._saved("SAVED", self._commit(path, content, "save", base_revision=base_revision))
        merged = merge3(base_text, content, self._head_content(path))
        if merged is not None:
            return self._saved(
                "MERGED",
                self._commit(path, merged, "merge", actor="runtime", base_revision=base_revision),
            )
        return self._conflict(path, base_revision, head_id, content)

    @staticmethod
    def _saved(status: str, revision: Revision) -> dict[str, Any]:
        return {"status": status, "revision_id": revision.revision_id, "content_digest": revision.content_digest}

    def _conflict(self, path: str, base_revision: str, head_id: str, mine: str) -> dict[str, Any]:
        record: dict[str, object] = {
            "path": path,
            "base_revision": base_revision,
            "head_revision": head_id,
            "mine": mine,
            "actor": self.actor,
            "created_at": self.clock(),
            "state": "open",
        }
        self.store.write_conflict(path, base_revision, record)
        return {"status": "CONFLICT", "path": path, "base_revision": base_revision, "head_revision": head_id}

    def open_conflicts(self) -> list[dict[str, Any]]:
        return self.store.open_conflicts()

    def resolve_conflict(
        self, path: str, base_revision: str, resolution: str, content: str | None = None
    ) -> dict[str, Any]:
        """Close the conflict of ``path`` with ``mine``, ``theirs`` or a ``merged`` text; the page then records one revision."""
        record = self.store.read_conflict(path, base_revision)
        if record is None:
            raise PipelineError(ERR_CONFLICT, f"there is no conflict on {path} from {base_revision}")
        if record["state"] != "open":
            raise PipelineError(ERR_CONFLICT, f"the conflict on {path} is already resolved")
        if resolution == "merged" and content is None:
            raise PipelineError(ERR_CONFLICT, "a merged resolution needs the merged text")
        chosen = {"mine": record["mine"], "theirs": self._head_content(path), "merged": content}[resolution]
        head = self.store.head(path)
        revision = (
            head
            if resolution == "theirs" and head
            else self._commit(path, str(chosen), f"resolved {resolution}", base_revision=base_revision)
        )
        self.store.write_conflict(path, base_revision, {**record, "state": "resolved", "resolution": resolution})
        return self._saved("RESOLVED", revision)

    # -- proposals -------------------------------------------------------------------------------------------

    def propose(self, path: str, title: str, content: str, base_revision: str) -> dict[str, Any]:
        """Hold an edit back: the page does not change until the proposal is applied."""
        self._base_content(path, base_revision)
        self._target(path)
        digest = self.store.write_blob(content)
        proposal_id = f"prop-{int(self.clock() * 1000):013d}-{digest[:8]}"
        record = {
            "proposal_id": proposal_id,
            "path": path,
            "base_revision": base_revision,
            "title": title,
            "content_digest": digest,
            "state": "open",
            "actor": self.actor,
            "created_at": self.clock(),
        }
        self.proposals.mkdir(parents=True, exist_ok=True)
        atomic_write(self.proposals / f"{proposal_id}.json", json.dumps(record, indent=2))
        return {"status": "PROPOSED", "proposal_id": proposal_id}

    def _proposal(self, proposal_id: str) -> tuple[Path, dict[str, Any]]:
        record_path = self.proposals / f"{proposal_id}.json"
        if not record_path.is_file():
            raise PipelineError(ERR_PROPOSAL, f"there is no proposal {proposal_id}")
        return record_path, json.loads(record_path.read_text(encoding="utf-8"))

    def apply_proposal(self, proposal_id: str, *, force: bool = False) -> dict[str, Any]:
        """Save the proposed text from the revision it was written against; a conflict leaves it open unless force=True."""
        record_path, record = self._proposal(proposal_id)
        if record["state"] != "open":
            raise PipelineError(ERR_PROPOSAL, f"proposal {proposal_id} is already {record['state']}")
        text = self.store.read_blob(record["content_digest"])
        if force:
            head = self.store.head(record["path"])
            head_id = head.revision_id if head else None
            rev = self._commit(record["path"], text, "apply_proposal", base_revision=head_id)
            atomic_write(record_path, json.dumps({**record, "state": "applied"}, indent=2))
            return self._saved("APPLIED", rev)
        result = self.save(record["path"], text, record["base_revision"])
        if result["status"] != "CONFLICT":
            atomic_write(record_path, json.dumps({**record, "state": "applied"}, indent=2))
        return result

    def reject_proposal(self, proposal_id: str) -> dict[str, Any]:
        record_path, record = self._proposal(proposal_id)
        atomic_write(record_path, json.dumps({**record, "state": "rejected"}, indent=2))
        return {"status": "REJECTED", "proposal_id": proposal_id}


def reopen_on_change(workspace_root: Path, record_change: Callable[..., Any]) -> ChangeHook:
    """The shipped hook: a changed page opens a change in the ledger, so its work reopens and a new receipt is needed.

    ``record_change`` is ``change.recompute.record_change``, passed in by the composition: that module sits in an import
    cycle with the stages package, so this one does not import it.
    """

    def hook(path: str, revision: Revision) -> None:
        drift = {"changed": [path], "added": [], "removed": []}
        impact = {"obligations": [], "pages": [path], "tasks": [path], "unmapped": []}
        record_change(workspace_root, drift, impact, [path])

    return hook
