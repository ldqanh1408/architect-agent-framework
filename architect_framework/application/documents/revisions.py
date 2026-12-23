"""The revision store: every committed change to a page records who, when, from what and what it became (SPEC_09 S09.1).

A revision is a small JSON record (schema ``record_revision`` in ``contracts/schemas/records.schema.json``) kept under
the layout key ``revisions_dir``; the content it names is kept once per digest in ``blobs/``. Nothing here decides
whether a change is allowed: callers commit first, then record. A workspace that has no store yet answers "history
starts here" instead of inventing a past.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.run_identity import RunJournal
from architect_framework.application.workspace_layout import WorkspaceLayout

HISTORY_STARTS_HERE = "history starts here"
ACTOR_KINDS: frozenset[str] = frozenset({"worker", "person", "runtime"})


@dataclass(frozen=True)
class Revision:
    revision_id: str
    path: str
    parent: str | None
    content_digest: str
    actor: str
    created_at: float
    reason: str = ""
    agent_id: str | None = None
    job_id: str | None = None
    base_revision: str | None = None
    links_repaired: tuple[dict[str, str], ...] = ()

    @property
    def content_sha256(self) -> str:
        return self.content_digest

    def author_agent_id(self) -> str | None:
        """Return the concrete agent id for reviewer-independence checks (S03.4, S09.1)."""
        if self.agent_id and self.agent_id.strip():
            return self.agent_id.strip()
        if self.actor and self.actor.strip() and self.actor.strip() not in ACTOR_KINDS:
            return self.actor.strip()
        return None

    def to_dict(self) -> dict[str, object]:
        record: dict[str, object] = {
            "revision_id": self.revision_id,
            "path": self.path,
            "parent": self.parent,
            "content_digest": self.content_digest,
            "content_sha256": self.content_digest,
            "actor": self.actor,
            "created_at": self.created_at,
            "reason": self.reason,
        }
        if self.agent_id is not None:
            record["agent_id"] = self.agent_id
        if self.job_id is not None:
            record["job_id"] = self.job_id
        if self.base_revision is not None:
            record["base_revision"] = self.base_revision
        if self.links_repaired:
            record["links_repaired"] = [dict(item) for item in self.links_repaired]
        return record


def digest_of(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class RevisionStore:
    def __init__(self, layout: WorkspaceLayout, run_id: str | None = None) -> None:
        self.root = layout.path("revisions_dir")
        self.blobs = self.root / "blobs"
        self.conflicts = self.root / "conflicts"
        self._journal = RunJournal.for_layout(layout)
        self._run_id = run_id
        self._cache: dict[str, tuple[int, int, Revision]] = {}

    def has_history(self) -> bool:
        return self.root.is_dir() and any(self.root.glob("*.json"))

    def write_blob(self, content: str) -> str:
        """Persist ``content`` once by content digest under ``revisions_dir/blobs`` and return its digest."""
        digest = digest_of(content)
        self.blobs.mkdir(parents=True, exist_ok=True)
        blob = self.blobs / digest
        if not blob.exists():
            atomic_write(blob, content.encode("utf-8"))
        return digest

    def read_blob(self, digest: str) -> str:
        return (self.blobs / digest).read_bytes().decode("utf-8")

    def conflict_path(self, path: str, base_revision: str) -> Path:
        return self.conflicts / f"{digest_of(path + base_revision)[:16]}.json"

    def write_conflict(self, path: str, base_revision: str, record: dict[str, object]) -> Path:
        """Persist a merge conflict record under ``revisions_dir/conflicts``."""
        self.conflicts.mkdir(parents=True, exist_ok=True)
        target = self.conflict_path(path, base_revision)
        atomic_write(target, json.dumps(record, indent=2))
        return target

    def read_conflict(self, path: str, base_revision: str) -> dict[str, object] | None:
        target = self.conflict_path(path, base_revision)
        if not target.is_file():
            return None
        return json.loads(target.read_text(encoding="utf-8"))

    def open_conflicts(self) -> list[dict[str, object]]:
        if not self.conflicts.is_dir():
            return []
        found = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.conflicts.glob("*.json"))]
        return [c for c in found if c.get("state") == "open"]

    def record(
        self,
        path: str,
        content: str,
        actor: str,
        reason: str = "",
        now: float | None = None,
        *,
        agent_id: str | None = None,
        job_id: str | None = None,
        base_revision: str | None = None,
        links_repaired: Iterable[Mapping[str, Any]] = (),
    ) -> Revision:
        """Record ``content`` as the newest revision of ``path``; the same content as the head records nothing new."""
        norm_path = str(path).replace("\\", "/")
        head = self.head(norm_path)
        digest = digest_of(content)
        if head is not None and head.content_digest == digest:
            if self._run_id and not self._journal.has_event(self._run_id, "revision", revision_id=head.revision_id):
                self._journal.append("revision", self._run_id, revision_id=head.revision_id, path=norm_path)
            return head
        stamp = time.time() if now is None else now
        if now is None and head is not None and stamp <= head.created_at:
            stamp = head.created_at + 0.001
        revision_id = f"rev-{int(stamp * 1000):013d}-{digest[:8]}"
        parent = head.revision_id if head else None
        effective_base = base_revision if base_revision is not None else parent
        repaired_items = tuple(
            {str(k): str(v) for k, v in item.items()} for item in links_repaired if isinstance(item, Mapping)
        )
        revision = Revision(
            revision_id,
            norm_path,
            parent,
            digest,
            actor,
            stamp,
            reason,
            agent_id=agent_id,
            job_id=job_id,
            base_revision=effective_base,
            links_repaired=repaired_items,
        )
        self.write_blob(content)
        target = self.root / f"{revision_id}.json"
        atomic_write(target, json.dumps(revision.to_dict(), indent=2))
        st = target.stat()
        self._cache[target.name] = (st.st_mtime_ns, st.st_size, revision)
        if self._run_id:
            self._journal.append("revision", self._run_id, revision_id=revision_id, path=norm_path)
        return revision

    def record_worker_commit(
        self,
        path: str,
        content: str,
        *,
        agent_id: str = "",
        job_id: str = "",
        base_revision: str | None = None,
        reason: str | None = None,
        now: float | None = None,
        links_repaired: Iterable[Mapping[str, Any]] = (),
    ) -> Revision:
        """Record a worker commit or rework revision with S09.1 provenance fields."""
        norm_path = str(path).replace("\\", "/")
        head = self.head(norm_path)
        clean_job = job_id.strip()
        effective_reason = (
            reason
            if reason is not None
            else ("rework" if head is not None else (f"job {clean_job}" if clean_job else "worker_commit"))
        )
        return self.record(
            norm_path,
            content,
            actor="worker",
            reason=effective_reason,
            now=now,
            agent_id=agent_id.strip() or None,
            job_id=clean_job or None,
            base_revision=base_revision,
            links_repaired=links_repaired,
        )

    def record_person_edit(
        self,
        path: str,
        content: str,
        *,
        base_revision: str | None = None,
        reason: str = "external_edit",
        now: float | None = None,
    ) -> Revision:
        """Record a person edit detected on disk with ``actor='person'`` and ``base_revision`` (S09.1, S09.2)."""
        return self.record(
            path,
            content,
            actor="person",
            reason=reason,
            now=now,
            base_revision=base_revision,
        )

    def record_runtime_rewrite(
        self,
        path: str,
        content: str,
        *,
        reason: str,
        base_revision: str | None = None,
        job_id: str | None = None,
        now: float | None = None,
        links_repaired: Iterable[Mapping[str, Any]] = (),
    ) -> Revision:
        """Record a runtime-authored or merged page rewrite (index/run report, materialize, merge) per S09.1."""
        clean_job = job_id.strip() if isinstance(job_id, str) and job_id.strip() else None
        return self.record(
            path,
            content,
            actor="runtime",
            reason=reason,
            now=now,
            job_id=clean_job,
            base_revision=base_revision,
            links_repaired=links_repaired,
        )

    def record_runtime_files(
        self,
        workspace_root: Path,
        rel_paths: Iterable[str],
        *,
        reason: str,
    ) -> list[Revision]:
        """Record runtime revisions for newly materialized or rewritten workspace files (S09.1)."""
        recorded: list[Revision] = []
        root = Path(workspace_root).resolve()
        for rel in rel_paths:
            norm = str(rel).replace("\\", "/")
            target = root / norm
            if target.is_file() and not target.is_symlink():
                recorded.append(self.record_runtime_rewrite(norm, target.read_text(encoding="utf-8"), reason=reason))
        return recorded

    def history(self, path: str) -> list[Revision]:
        """Oldest first. Empty when the page has no recorded revision."""
        norm_path = str(path).replace("\\", "/")
        found = [r for r in self._all() if r.path == norm_path]
        return sorted(found, key=lambda r: (r.created_at, r.revision_id))

    def head(self, path: str) -> Revision | None:
        history = self.history(path)
        return history[-1] if history else None

    def heads(self) -> dict[str, Revision]:
        """Return the latest revision per tracked page path in a single directory scan."""
        latest: dict[str, Revision] = {}
        for rev in self._all():
            prev = latest.get(rev.path)
            if prev is None or (rev.created_at, rev.revision_id) > (prev.created_at, prev.revision_id):
                latest[rev.path] = rev
        return latest

    def get(self, revision_id: str) -> Revision | None:
        record = self.root / f"{revision_id}.json"
        return self._load(record) if record.is_file() else None

    def content(self, revision_id: str) -> str:
        revision = self.get(revision_id)
        if revision is None:
            raise KeyError(revision_id)
        return self.read_blob(revision.content_digest)

    def diff(self, older_id: str, newer_id: str) -> str:
        """A unified diff of the two stored contents - never of the working tree."""
        older, newer = self.get(older_id), self.get(newer_id)
        if older is None or newer is None:
            raise KeyError(older_id if older is None else newer_id)
        lines = difflib.unified_diff(
            self.content(older_id).splitlines(keepends=True),
            self.content(newer_id).splitlines(keepends=True),
            fromfile=f"{older.path}@{older_id}",
            tofile=f"{newer.path}@{newer_id}",
        )
        return "".join(lines)

    def summary(self, path: str) -> dict[str, object]:
        """What the Console shows for a page: its revisions, or the honest statement that history has not begun."""
        history = self.history(path)
        if not history:
            return {"status": "NO_HISTORY", "note": HISTORY_STARTS_HERE, "revisions": []}
        return {"status": "OK", "note": "", "revisions": [r.to_dict() for r in history]}

    def _all(self) -> list[Revision]:
        if not self.root.is_dir():
            return []
        with os.scandir(self.root) as it:
            entries = sorted((e for e in it if e.name.endswith(".json")), key=lambda e: e.name)
        items: list[Revision] = []
        for entry in entries:
            if entry.is_symlink():
                items.append(self._load(Path(entry.path)))
                continue
            st = entry.stat(follow_symlinks=False)
            cached = self._cache.get(entry.name)
            if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                items.append(cached[2])
            else:
                rev = self._load(Path(entry.path))
                self._cache[entry.name] = (st.st_mtime_ns, st.st_size, rev)
                items.append(rev)
        return items

    @staticmethod
    def _load(record: Path) -> Revision:
        data = read_state_json(record, "revision")
        if data is None:
            raise corrupt_error(record, "revision", "missing revision record")
        try:
            raw_agent = data.get("agent_id")
            raw_job = data.get("job_id")
            raw_base = data.get("base_revision")
            raw_links = data.get("links_repaired")
            repaired_items = (
                tuple(
                    {str(k): str(v) for k, v in item.items()}
                    for item in raw_links
                    if isinstance(item, Mapping)
                )
                if isinstance(raw_links, list)
                else ()
            )
            return Revision(
                revision_id=str(data["revision_id"]),
                path=str(data["path"]),
                parent=data.get("parent"),
                content_digest=str(data.get("content_digest") or data["content_sha256"]),
                actor=str(data["actor"]),
                created_at=float(data["created_at"]),
                reason=str(data.get("reason") or ""),
                agent_id=str(raw_agent) if raw_agent is not None else None,
                job_id=str(raw_job) if raw_job is not None else None,
                base_revision=str(raw_base) if raw_base is not None else None,
                links_repaired=repaired_items,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise corrupt_error(record, "revision", str(exc)) from exc
