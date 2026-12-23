"""`architect-runtime onboard`: the per-folder check (SPEC_18 S18.8.2). It reads the folder and writes nothing in it.

It says what is in the folder in plain words: the sources by kind, the files that will be skipped and why, the pages already under `architecture/`,
and old runtime state. The one write is `--archive-legacy`, which moves old state aside through `WorkspaceOnboarder` and proves the pages are untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from architect_framework.application.stages.repair_impact import RUN_REPORT_REL
from architect_framework.application.stages.stage0_scanner import (
    BUILTIN_SKIP_DIRS,
    GitIgnoreMatcher,
    is_builtin_excluded,
)
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.utils.credential_patterns import is_secret_path
from architect_framework.interfaces.bootstrap import workspace_layout_for
from architect_framework.interfaces.workspace_resolution import NEXT_ACTION, NOT_A_PROJECT, refusal

def _derive_kinds() -> dict[str, set[str]]:
    from architect_framework.application.dp_registry import dp01_fact_suffixes  # noqa: PLC0415

    suffixes = dp01_fact_suffixes()
    buckets: dict[str, set[str]] = {"documents": set(), "code": set(), "settings": set()}
    for suffix, meta in suffixes.items():
        ext = str(suffix).lower()
        role = str((meta or {}).get("role") or "")
        if role in ("document", "diagram"):
            buckets["documents"].add(ext)
        elif role in ("config", "manifest"):
            buckets["settings"].add(ext)
        else:
            buckets["code"].add(ext)
    return buckets


SKIP_DIRS = BUILTIN_SKIP_DIRS
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 20_000
MAX_NAMED = 5


def _skip_reason(path: Path, rel: str, gitignore: GitIgnoreMatcher) -> str | None:
    if is_secret_path(path):
        return "secret-like name"
    if gitignore.is_ignored(rel):
        return "ignored by .gitignore"
    if is_builtin_excluded(rel):
        return "built-in skip list"
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return "too large"
    except OSError:
        return "could not be read"
    return None


def survey(root: Path) -> dict[str, Any]:
    """Count the user's source files by kind and list those that would be skipped, each with its reason."""
    kinds_map = _derive_kinds()
    kinds: Counter[str] = Counter()
    skipped: list[dict[str, str]] = []
    gitignore = GitIgnoreMatcher.from_root(root)
    seen = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(files):
            seen += 1
            if seen > MAX_FILES:
                return {"kinds": dict(kinds), "skipped": skipped, "truncated": True}
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            reason = _skip_reason(path, rel, gitignore)
            if reason:
                skipped.append({"path": rel, "reason": reason})
                continue
            kind = next((k for k, suffixes in kinds_map.items() if path.suffix.lower() in suffixes), None)
            if kind:
                kinds[kind] += 1
            elif path.suffix:
                skipped.append({"path": rel, "reason": "file type not read"})
    return {"kinds": dict(kinds), "skipped": skipped, "truncated": False}


def old_state(root: Path, states: list[str], layout: WorkspaceLayout | None = None) -> str:
    """none | current (a state this version reads) | unsupported (anything else under the old control folder)."""
    active_layout = layout or layout_for(root)
    if not active_layout.aaf_dir.is_dir():
        return "none"
    state_file = active_layout.path("pipeline_state")
    if not state_file.is_file():
        return "none"  # no saved progress to resume or to be confused by
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unsupported"
    name = data.get("state") or data.get("current_state") if isinstance(data, dict) else None
    return "current" if name in states else "unsupported"


def _git_needs_ignore(root: Path, layout: WorkspaceLayout | None = None) -> bool:
    if not (root / ".git").exists():
        return False
    ignore = root / ".gitignore"
    lines = {line.strip() for line in ignore.read_text(encoding="utf-8", errors="replace").splitlines()} if ignore.is_file() else set()
    return not lines & (layout or layout_for(root)).accepted_ignore_entries()


def page_hashes(root: Path) -> dict[str, str]:
    from architect_framework.application.workspace_layout import default_document_root  # noqa: PLC0415

    pages = root / default_document_root()
    if not pages.is_dir():
        return {}
    hashes: dict[str, str] = {}
    for p in sorted(pages.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if rel == RUN_REPORT_REL:
            continue
        hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def _sentence(kinds: dict[str, int]) -> str:
    labels = {"documents": "document", "code": "code", "settings": "settings"}
    parts = [
        f"{kinds[kind]} {label} {'file' if kinds[kind] == 1 else 'files'}"
        for kind, label in labels.items()
        if kinds.get(kind)
    ]
    return "Found " + (", ".join(parts) if parts else "no source files yet") + "."


def check(root: Path, plugin_root: Path, fsm: dict[str, Any]) -> dict[str, Any]:
    """The per-folder document: `user_view` plus the facts behind it. Writes nothing."""
    why = refusal(root, plugin_root)
    if why:
        view = {"headline": f"This folder cannot hold a run: it is {why}.", "progress": "Nothing was checked.", "needs_you": None, "next": NEXT_ACTION, "command": "/architect-onboard", "files": [], "workspace": str(root)}
        return {"status": "BLOCKED", "code": NOT_A_PROJECT, "user_view": view}
    layout = workspace_layout_for(root, plugin_root)
    found = survey(root)
    pages = page_hashes(root)
    state = old_state(root, list(fsm.get("states") or []), layout)
    skipped = found["skipped"]
    progress = [_sentence(found["kinds"])]
    if skipped:
        named = ", ".join(f"{row['path']} ({row['reason']})" for row in skipped[:MAX_NAMED])
        more = f" and {len(skipped) - MAX_NAMED} more" if len(skipped) > MAX_NAMED else ""
        progress.append(f"Skipped {len(skipped)}: {named}{more}.")
    progress.append(f"{len(pages)} pages already in architecture/; a later run keeps them as your edits." if pages else "No pages in architecture/ yet.")
    offers: list[str] = []
    if state == "unsupported":
        progress.append("Old runtime state from an earlier version is here; it cannot be used as it is.")
        offers.append("archive_legacy")
    elif state == "current":
        progress.append("A run in this folder can continue.")
    if _git_needs_ignore(root, layout):
        offers.append("ignore_runtime_folder")
    view = {
        "headline": "This folder is ready for a first run." if state != "current" else "This folder already has a run.",
        "progress": " ".join(progress),
        "needs_you": None,
        "next": "Say what you want documented, or run /architect-design." if state != "current" else "Say continue, or run /architect-design.",
        "command": "/architect-design",
        "files": [row["path"] for row in skipped],
        "workspace": str(root),
    }
    doc: dict[str, Any] = {"status": "SUCCESS", "workspace": str(root), "sources": found["kinds"], "skipped": skipped, "pages": len(pages), "old_state": state, "offers": offers, "user_view": view}
    if "ignore_runtime_folder" in offers:
        doc["ignore_entry"] = layout.ignore_entry
    return doc


def __getattr__(name: str) -> Any:
    if name == "KINDS":
        return _derive_kinds()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
