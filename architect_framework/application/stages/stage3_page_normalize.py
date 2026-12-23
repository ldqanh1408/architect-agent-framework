"""Stage 3 page normalization before validation and commit (SPEC_14 S14.11 E-13, E-14).

E-13: Strip only a leading ``<think>...</think>`` block before validation so reasoning-model
outputs do not fail YAML front-matter checks while leaving inline ``<think>`` untouched.
E-14: Before commit, repair a relative link to a missing file only when (a) removing
leading ``../`` gives an existing path under ``architecture/`` or (b) exactly one planned
page has that file name. The band-peer token-overlap guess is intentionally not ported.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)

from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.workspace_layout import default_document_prefix, default_run_report_rel, layout_for
from architect_framework.domain.errors import SecurityError

RUN_REPORT_REL = default_run_report_rel()
_LEADING_THINK_RE = re.compile(r"(?is)\A\s*<think>.*?</think>\s*")
_MD_LINK_RE = re.compile(r"(\]\s*)\(([^)\s]+)(\s+[^)]*)?\)")
_LEADING_DOTDOT_RE = re.compile(r"^(?:\.\.?/)+")
_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _is_markdown_page(rel_path: str) -> bool:
    return str(rel_path).replace("\\", "/").lower().endswith(".md")


def strip_leading_think_block(text: str) -> tuple[str, bool]:
    """Remove only a leading ``<think>...</think>`` block; return ``(cleaned, removed)`` (E-13)."""
    raw = text or ""
    cleaned = _LEADING_THINK_RE.sub("", raw, count=1)
    return cleaned, cleaned != raw


def strip_thinking_blocks(text: str) -> str:
    """Return ``text`` with any leading ``<think>...</think>`` block removed (E-13)."""
    cleaned, _ = strip_leading_think_block(text)
    return cleaned


def strip_pages_thinking_blocks(page_files: Mapping[str, str]) -> tuple[dict[str, str], bool]:
    """Strip leading ``<think>...</think>`` blocks from markdown pages before validation (E-13)."""
    out: dict[str, str] = {}
    any_removed = False
    for rel_path, content in page_files.items():
        if _is_markdown_page(rel_path):
            cleaned, removed = strip_leading_think_block(content)
            out[rel_path] = cleaned
            any_removed = any_removed or removed
        else:
            out[rel_path] = content
    return out, any_removed


def _read_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _LOG.debug("Unreadable JSON file %s: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def load_planned_pages(workspace_root: Path | str) -> set[str]:
    """Return workspace-relative POSIX paths of planned pages from ``tree-preview.json``."""
    root = Path(workspace_root).resolve()
    preview = _read_json_dict(layout_for(root).path("tree_preview"))
    if not preview:
        return set()
    nodes = preview.get("nodes")
    if not isinstance(nodes, list):
        return set()
    planned: set[str] = set()
    for node in nodes:
        if isinstance(node, Mapping) and node.get("path"):
            rel = str(node["path"]).replace("\\", "/").lstrip("/")
            if rel and rel != RUN_REPORT_REL:
                planned.add(rel)
    return planned


def _is_safe_file(root: Path, rel: str) -> bool:
    rel_path = Path(rel)
    if not rel or rel_path.is_absolute() or ".." in rel_path.parts:
        return False
    try:
        candidate = PathGuard.assert_within_root(root / rel_path, root, allow_symlinks=False)
    except SecurityError as exc:
        _LOG.debug("Rejected unsafe relative link target %s: %s", rel, exc)
        return False
    return candidate.is_file() and not candidate.is_symlink()


def auto_repair_relative_links(
    text: str,
    rel_path: str,
    workspace_root: Path | str,
    planned_pages: Collection[str] | None = None,
    *,
    batch_paths: Collection[str] = (),
) -> tuple[str, list[dict[str, str]]]:
    """Repair broken relative links using exact ``architecture/`` path or unique planned filename (E-14)."""
    norm_rel = str(rel_path or "").replace("\\", "/").lstrip("/")
    if not text or not norm_rel or not _is_markdown_page(norm_rel):
        return text, []

    root = Path(workspace_root).resolve()
    planned = (
        load_planned_pages(root)
        if planned_pages is None
        else {str(p).replace("\\", "/").lstrip("/") for p in planned_pages if str(p).strip()}
    )
    batch = {str(p).replace("\\", "/").lstrip("/") for p in batch_paths if str(p).strip()}
    out_prefix = default_document_prefix()
    known_arch = {p for p in (planned | batch) if p.startswith(out_prefix) and p != RUN_REPORT_REL}
    src_dir = posixpath.dirname(norm_rel) or "."
    rewrites: list[dict[str, str]] = []

    def _fix_href(match: re.Match[str]) -> str:
        prefix, href, suffix = match.group(1), match.group(2), match.group(3) or ""
        if href.startswith(("#", "/")) or _URI_SCHEME_RE.match(href):
            return match.group(0)
        target, sep, anchor = href.partition("#")
        norm_target = target.replace("\\", "/")
        if not norm_target:
            return match.group(0)

        resolved = posixpath.normpath(posixpath.join(src_dir, norm_target)).replace("\\", "/")
        if resolved != ".." and not resolved.startswith("../"):
            if resolved in planned or resolved in batch or _is_safe_file(root, resolved):
                return match.group(0)

        tail = _LEADING_DOTDOT_RE.sub("", norm_target).lstrip("/")
        if not tail:
            return match.group(0)

        # Rule (a): removing leading ../ gives an existing path under architecture/
        raw_cand = tail if tail.startswith(out_prefix) else f"{out_prefix}{tail}"
        arch_cand = posixpath.normpath(raw_cand).replace("\\", "/")
        if (
            arch_cand.startswith(out_prefix)
            and ".." not in Path(arch_cand).parts
            and (arch_cand in known_arch or _is_safe_file(root, arch_cand))
        ):
            fixed_rel = posixpath.relpath(arch_cand, src_dir).replace("\\", "/")
            if fixed_rel != norm_target:
                rewritten = f"{fixed_rel}{sep}{anchor}"
                rewrites.append({"page": norm_rel, "from": href, "to": rewritten})
                return f"{prefix}({rewritten}{suffix})"
            return match.group(0)

        # Rule (b): exactly one planned page has that file name (no band-peer token rule)
        leaf_name = posixpath.basename(tail)
        if leaf_name and not tail.endswith("/"):
            matches = [p for p in sorted(planned) if posixpath.basename(p) == leaf_name]
            if len(matches) == 1:
                fixed_rel = posixpath.relpath(matches[0], src_dir).replace("\\", "/")
                if fixed_rel != norm_target:
                    rewritten = f"{fixed_rel}{sep}{anchor}"
                    rewrites.append({"page": norm_rel, "from": href, "to": rewritten})
                    return f"{prefix}({rewritten}{suffix})"

        return match.group(0)

    updated = _MD_LINK_RE.sub(_fix_href, text)
    return updated, rewrites


def repair_commit_pages(
    workspace_root: Path | str,
    commit_files: dict[str, str | bytes],
    rev_texts: dict[str, str],
    page_keys: Iterable[str],
) -> list[dict[str, str]]:
    """Repair relative links across pages ready to commit, mutating ``commit_files`` and ``rev_texts``."""
    keys = [str(k) for k in page_keys if str(k) in rev_texts]
    if not keys:
        return []
    planned = load_planned_pages(workspace_root)
    all_rewrites: list[dict[str, str]] = []
    for page_path in keys:
        fixed_text, rewrites = auto_repair_relative_links(
            rev_texts[page_path],
            page_path,
            workspace_root,
            planned,
            batch_paths=keys,
        )
        if rewrites:
            rev_texts[page_path] = fixed_text
            if page_path in commit_files:
                commit_files[page_path] = (
                    fixed_text.encode("utf-8") if isinstance(commit_files[page_path], bytes) else fixed_text
                )
            all_rewrites.extend(rewrites)
    return all_rewrites


def attach_normalization_to_record(
    record: dict[str, Any],
    *,
    reasoning_removed: bool = False,
    links_repaired: Sequence[Mapping[str, str]] = (),
) -> dict[str, Any]:
    """Attach E-13 / E-14 normalization metadata onto a completed job or response dict."""
    if reasoning_removed:
        record["reasoning_block_removed"] = True
    if links_repaired:
        record["links_repaired"] = [dict(item) for item in links_repaired]
    return record


def _revision_ids_for_run(events_path: Path, run_id: str) -> tuple[set[str], bool]:
    if not events_path.is_file() or events_path.is_symlink():
        return set(), False
    try:
        lines = events_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set(), False
    rev_ids: set[str] = set()
    has_any_revision = False
    for raw in lines:
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError as exc:
            _LOG.debug("Skipping malformed revision event line in %s: %s", events_path, exc)
            continue
        if not isinstance(row, Mapping) or row.get("event") != "revision":
            continue
        has_any_revision = True
        if str(row.get("run_id") or "") == run_id and row.get("revision_id"):
            rev_ids.add(str(row["revision_id"]))
    return rev_ids, has_any_revision


def count_repaired_links(workspace_root: Path | str, run_id: str = "") -> int:
    """Count E-14 links repaired in the active run from recorded revisions and completed jobs."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    effective_run_id = str(run_id or "").strip()
    if not effective_run_id:
        pipe = _read_json_dict(layout.path("pipeline_state"))
        if pipe and pipe.get("run_id"):
            effective_run_id = str(pipe["run_id"]).strip()

    total = 0
    seen_job_ids: set[str] = set()
    rev_dir = layout.path("revisions_dir")
    if rev_dir.is_dir() and not rev_dir.is_symlink():
        rev_ids: set[str] | None = None
        if effective_run_id:
            matched_ids, has_any_rev = _revision_ids_for_run(layout.path("events"), effective_run_id)
            if has_any_rev:
                rev_ids = matched_ids
        rev_files = (
            [rev_dir / f"{rid}.json" for rid in sorted(rev_ids)]
            if rev_ids is not None
            else sorted(rev_dir.glob("*.json"))
        )
        for path in rev_files:
            doc = _read_json_dict(path)
            if not doc:
                continue
            repaired = doc.get("links_repaired")
            if isinstance(repaired, list):
                total += len(repaired)
                if doc.get("job_id"):
                    seen_job_ids.add(str(doc["job_id"]))

    jobs_dir = layout.path("jobs_dir")
    if jobs_dir.is_dir() and not jobs_dir.is_symlink():
        for path in sorted(jobs_dir.glob("*.json")):
            doc = _read_json_dict(path)
            if not doc or str(doc.get("status") or "").upper() != "COMPLETED":
                continue
            if effective_run_id and str(doc.get("run_id") or "") != effective_run_id:
                continue
            job_id = str(doc.get("job_id") or "")
            if job_id and job_id in seen_job_ids:
                continue
            repaired = doc.get("links_repaired")
            if isinstance(repaired, list):
                total += len(repaired)
    return total


__all__ = [
    "attach_normalization_to_record",
    "auto_repair_relative_links",
    "count_repaired_links",
    "load_planned_pages",
    "repair_commit_pages",
    "strip_leading_think_block",
    "strip_pages_thinking_blocks",
    "strip_thinking_blocks",
]
