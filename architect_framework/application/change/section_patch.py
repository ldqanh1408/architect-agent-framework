"""Section-scoped surgical rework and S09.3 merge/proposal commit helpers (SPEC_14 S14.4, SPEC_09 S09.3).

Sections are ATX H2 headings (ignoring headings inside fenced code blocks) plus the preamble before the
first H2 heading. Section ids are lowercase hyphenated heading slugs (``"preamble"`` for the preamble).
Locked sections are derived directly from the current revision's non-target sections — never from a
separate locks file.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from architect_framework.application.documents.commands import DocumentCommands, merge3
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.identity import workspace_id_for

PREAMBLE_SECTION_ID = "preamble"
PROPOSAL_RESOLUTION_OPTIONS: tuple[str, ...] = ("apply_proposal", "keep_mine", "reopen_page")

_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_H2_RE = re.compile(r"^ {0,3}##[ \t]+(.+?)[ \t]*$")
_FM_OPEN_RE = re.compile(r"^---[ \t]*$")
_FM_CLOSE_RE = re.compile(r"^(?:---|\.\.\.)[ \t]*$")


@dataclass(frozen=True)
class MarkdownSection:
    """One contiguous markdown section (preamble or ATX H2) with 1-based inclusive line range."""

    section_id: str
    heading: str
    start_line: int
    end_line: int
    text: str


def heading_slug(heading_text: str) -> str:
    """Return a deterministic lowercase hyphenated slug for an H2 heading title (S14.4)."""
    cleaned = re.sub(r"^ {0,3}##[ \t]+", "", str(heading_text or "").strip())
    cleaned = re.sub(r"[ \t]+#+$", "", cleaned).strip()
    normalized = unicodedata.normalize("NFKD", cleaned).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.casefold()).strip("-")
    return slug or "section"


def _update_fence_state(line_no_nl: str, fence_char: str | None, fence_len: int) -> tuple[str | None, int]:
    if fence_char is None:
        m_open = _FENCE_OPEN_RE.match(line_no_nl)
        if m_open:
            marker, info = m_open.group(1), m_open.group(2)
            if marker[0] == "`" and "`" in info:
                return None, 0
            return marker[0], len(marker)
        return None, 0
    m_close = _FENCE_CLOSE_RE.match(line_no_nl)
    if m_close:
        marker = m_close.group(1)
        if marker[0] == fence_char and len(marker) >= fence_len:
            return None, 0
    return fence_char, fence_len


def _frontmatter_end_line(lines: Sequence[str]) -> int:
    if not lines or not _FM_OPEN_RE.match(lines[0].rstrip("\r\n")):
        return 0
    for idx in range(2, len(lines) + 1):
        if _FM_CLOSE_RE.match(lines[idx - 1].rstrip("\r\n")):
            return idx
    return 0


def parse_sections(markdown_text: str) -> list[MarkdownSection]:
    """Split markdown into preamble + ATX H2 sections, ignoring H2 lines inside fenced code blocks (S14.4)."""
    if not markdown_text:
        return []
    lines = markdown_text.splitlines(keepends=True)
    sections: list[MarkdownSection] = []
    seen_slugs: dict[str, int] = {}

    cur_id: str | None = None
    cur_heading = ""
    cur_start = 1
    cur_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0

    fm_end = _frontmatter_end_line(lines)
    for idx, raw_line in enumerate(lines, start=1):
        line_no_nl = raw_line.rstrip("\r\n")
        if idx <= fm_end:
            m_h2 = None
        else:
            was_in_fence = fence_char is not None
            fence_char, fence_len = _update_fence_state(line_no_nl, fence_char, fence_len)
            m_h2 = None if (was_in_fence or fence_char is not None) else _H2_RE.match(line_no_nl)
        if m_h2 is not None:
            if cur_lines:
                sections.append(
                    MarkdownSection(
                        section_id=cur_id or PREAMBLE_SECTION_ID,
                        heading=cur_heading,
                        start_line=cur_start,
                        end_line=idx - 1,
                        text="".join(cur_lines),
                    )
                )
            base_slug = heading_slug(m_h2.group(1))
            count = seen_slugs.get(base_slug, 0) + 1
            seen_slugs[base_slug] = count
            cur_id = base_slug if count == 1 else f"{base_slug}-{count}"
            cur_heading = line_no_nl.strip()
            cur_start = idx
            cur_lines = [raw_line]
        else:
            if cur_id is None and not cur_lines:
                cur_id = PREAMBLE_SECTION_ID
                cur_heading = ""
                cur_start = idx
            cur_lines.append(raw_line)

    if cur_lines:
        sections.append(
            MarkdownSection(
                section_id=cur_id or PREAMBLE_SECTION_ID,
                heading=cur_heading,
                start_line=cur_start,
                end_line=len(lines),
                text="".join(cur_lines),
            )
        )
    return sections


def section_for_line(markdown_text: str, line: int) -> MarkdownSection | None:
    """Return the section whose 1-based inclusive line range contains ``line``, or ``None``."""
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        return None
    for sec in parse_sections(markdown_text):
        if sec.start_line <= line <= sec.end_line:
            return sec
    return None


def _finding_line(finding: Mapping[str, Any]) -> int | None:
    for key in ("line", "line_number", "start_line"):
        val = finding.get(key)
        if val is not None:
            if isinstance(val, bool) or not isinstance(val, int):
                return None
            return val
    return None


def infer_target_sections(
    markdown_text: str,
    findings: Sequence[Mapping[str, Any]] | None,
) -> tuple[list[str] | None, list[str]]:
    """Map findings to target section slugs by 1-based line range; missing/invalid line -> whole page (S14.4).

    Returns ``(target_sections, locked_sections)``. ``target_sections is None`` denotes whole-page rework.
    """
    sections = parse_sections(markdown_text)
    if not findings or not sections:
        return None, []
    target_set: set[str] = set()
    for finding in findings:
        if not isinstance(finding, Mapping):
            return None, []
        line = _finding_line(finding)
        if line is None:
            return None, []
        sec = section_for_line(markdown_text, line)
        if sec is None:
            return None, []
        target_set.add(sec.section_id)
    if not target_set:
        return None, []
    targets = [s.section_id for s in sections if s.section_id in target_set]
    locked = [s.section_id for s in sections if s.section_id not in target_set]
    return targets, locked


def apply_surgical_section_patch(
    base_text: str,
    incoming: str | Mapping[str, str],
    *,
    target_sections: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Take only ``target_sections`` from ``incoming`` and keep all other sections byte-identical to ``base_text`` (S14.4)."""
    if not base_text:
        if isinstance(incoming, str):
            return {
                "status": "WRITTEN_NEW",
                "content": incoming,
                "patched_sections": list(target_sections or []),
                "preserved_locked_sections": [],
                "target_sections": list(target_sections) if target_sections is not None else None,
            }
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Cannot apply a section mapping patch to an empty page.")

    base_sections = parse_sections(base_text)
    if target_sections is None or len(target_sections) == 0:
        if isinstance(incoming, str):
            return {
                "status": "WHOLE_PAGE_REPLACED",
                "content": incoming,
                "patched_sections": [s.section_id for s in base_sections],
                "preserved_locked_sections": [],
                "target_sections": None,
            }
        target_list = [s.section_id for s in base_sections if s.section_id in incoming]
    else:
        target_list = [str(t) for t in target_sections]

    base_ids = {s.section_id for s in base_sections}
    unknown = [t for t in target_list if t not in base_ids]
    if unknown:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"Unknown target section(s) {unknown}; available sections: {[s.section_id for s in base_sections]}.",
        )

    if isinstance(incoming, Mapping):
        incoming_map = {str(k): str(v) for k, v in incoming.items()}
    else:
        incoming_map = {s.section_id: s.text for s in parse_sections(incoming)}

    target_set = set(target_list)
    merged_chunks: list[str] = []
    patched: list[str] = []
    preserved_locked: list[str] = []

    for idx, sec in enumerate(base_sections):
        if sec.section_id not in target_set:
            merged_chunks.append(sec.text)
            preserved_locked.append(sec.section_id)
        elif sec.section_id in incoming_map:
            chunk = incoming_map[sec.section_id]
            if idx < len(base_sections) - 1 and chunk and not chunk.endswith("\n"):
                chunk += "\r\n" if sec.text.endswith("\r\n") else "\n"
            merged_chunks.append(chunk)
            patched.append(sec.section_id)
        else:
            merged_chunks.append(sec.text)

    return {
        "status": "SURGICAL_PATCH_APPLIED",
        "content": "".join(merged_chunks),
        "patched_sections": patched,
        "preserved_locked_sections": preserved_locked,
        "target_sections": list(target_list),
    }


def proposal_conflict_question(
    page_path: str, proposal_id: str, *, base_revision: str, head_revision: str
) -> dict[str, Any]:
    """Build the S09.3 / S06.3 SELECTION request when a rework patch conflicts with a person edit."""
    return {
        "id": f"proposal_conflict:{proposal_id}",
        "type": "SELECTION",
        "subject_kind": "decision",
        "prompt": (
            f"A rework patch for {page_path} conflicted with your edits since {base_revision} "
            f"(current head {head_revision}). Stored as proposal {proposal_id}; choose how to resolve it."
        ),
        "page_path": page_path,
        "proposal_id": proposal_id,
        "base_revision": base_revision,
        "head_revision": head_revision,
        "options": [
            {"option_id": PROPOSAL_RESOLUTION_OPTIONS[0], "label": "Apply proposal", "detail": "Apply the worker rework proposal onto the page."},
            {"option_id": PROPOSAL_RESOLUTION_OPTIONS[1], "label": "Keep mine", "detail": "Keep your current edits and reject the worker proposal."},
            {"option_id": PROPOSAL_RESOLUTION_OPTIONS[2], "label": "Reopen page", "detail": "Reopen the page for a fresh rework pass against your current text."},
        ],
        "select_many": False,
        "allow_text": False,
    }


def rework_metadata_for_page(workspace_root: Path | str, rel_path: str) -> dict[str, Any]:
    """Read pending rework metadata (``target_sections``, ``base_revision``) for ``rel_path`` from ``repair_state``."""
    root = Path(workspace_root).resolve()
    state = read_state_json(layout_for(root).path("repair_state"), "repair_state") or {}
    pending = state.get("pending") if isinstance(state, Mapping) else None
    entry = pending.get(rel_path) if isinstance(pending, Mapping) else None
    if not isinstance(entry, Mapping):
        return {}
    out: dict[str, Any] = {}
    if "target_sections" in entry:
        raw_t = entry["target_sections"]
        out["target_sections"] = list(raw_t) if isinstance(raw_t, Sequence) and not isinstance(raw_t, (str, bytes)) else None
    if isinstance(entry.get("base_revision"), str) and entry["base_revision"]:
        out["base_revision"] = entry["base_revision"]
    return out


def attach_rework_job_fields(root: Path, job: Mapping[str, Any], record: dict[str, Any]) -> None:
    """Attach section-scoped rework targets and page ``base_revision`` inputs to an S05.2 wave job record (S14.4, S09.3)."""
    target_paths = list(record.get("target_paths") or [])
    if str(record.get("kind") or "") != "wave" or not target_paths:
        return
    explicit_targets = job.get("target_sections")
    store = RevisionStore(layout_for(root))
    resolved_targets: dict[str, list[str] | None] = {}
    inputs: list[dict[str, str]] = [dict(item) for item in (record.get("inputs") or []) if isinstance(item, Mapping)]
    by_path = {str(item.get("path") or ""): item for item in inputs if item.get("path")}

    for rel in target_paths:
        meta = rework_metadata_for_page(root, rel)
        if isinstance(explicit_targets, Mapping) and rel in explicit_targets:
            raw = explicit_targets[rel]
            resolved_targets[rel] = list(raw) if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) else None
        elif isinstance(explicit_targets, Sequence) and not isinstance(explicit_targets, (str, bytes)) and len(target_paths) == 1:
            resolved_targets[rel] = [str(t) for t in explicit_targets]
        elif "target_sections" in meta:
            resolved_targets[rel] = meta["target_sections"]

        job_base = job.get("base_revision") if isinstance(job.get("base_revision"), str) and job.get("base_revision") else None
        head = None if (meta.get("base_revision") or job_base) else store.head(rel)
        base_rev = meta.get("base_revision") or job_base or (head.revision_id if head is not None else None)
        full = root / rel
        if base_rev or (full.is_file() and not full.is_symlink()):
            sha = hashlib.sha256(full.read_bytes()).hexdigest() if full.is_file() and not full.is_symlink() else ""
            entry = by_path.get(rel)
            if entry is None:
                entry = {"path": rel, "sha256": sha}
                inputs.append(entry)
                by_path[rel] = entry
            if base_rev and not entry.get("base_revision"):
                entry["base_revision"] = base_rev

    if resolved_targets:
        record["target_sections"] = resolved_targets
    record["inputs"] = inputs


def _extract_job_page_rework(
    workspace_root: Path, rel_path: str, job_record: Mapping[str, Any] | None
) -> tuple[list[str] | None, str | None]:
    target_sections: list[str] | None = None
    has_target, base_revision = False, None
    if isinstance(job_record, Mapping):
        raw_targets = job_record.get("target_sections")
        if isinstance(raw_targets, Mapping) and rel_path in raw_targets:
            val = raw_targets[rel_path]
            target_sections = [str(s) for s in val] if isinstance(val, Sequence) and not isinstance(val, (str, bytes)) else None
            has_target = True
        elif isinstance(raw_targets, Sequence) and not isinstance(raw_targets, (str, bytes)):
            target_sections, has_target = [str(s) for s in raw_targets], True
        for item in job_record.get("inputs") or ():
            if isinstance(item, Mapping) and str(item.get("path") or "") == rel_path and item.get("base_revision"):
                base_revision = str(item["base_revision"])
                break
    meta = rework_metadata_for_page(workspace_root, rel_path)
    if not has_target and "target_sections" in meta:
        target_sections = meta["target_sections"]
    if base_revision is None and meta.get("base_revision"):
        base_revision = str(meta["base_revision"])
    return target_sections, base_revision


def _same_content_digest(text: str, expected_digest: str) -> bool:
    return digest_of(text) == expected_digest or digest_of(text.replace("\r\n", "\n")) == expected_digest

def prepare_rework_commits(
    workspace_root: Path, layout: WorkspaceLayout, page_files: Mapping[str, str], job_record: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Read-only preparation of section-scoped surgical patches and S09.3 merge/proposal decisions before Step 9."""
    store = RevisionStore(layout)
    heads_by_path: dict[str, Any] | None = None
    commit_files: dict[str, str | bytes] = {}
    revision_texts: dict[str, str] = {}
    revision_meta: dict[str, tuple[str | None, str | None]] = {}
    surgical_patches: dict[str, dict[str, Any]] = {}
    pending_proposals: list[dict[str, Any]] = []
    pending_person_edits: list[dict[str, Any]] = []
    validation_texts: dict[str, str] = {}

    for rel_path, worker_text in page_files.items():
        target_sections, base_revision = _extract_job_page_rework(workspace_root, rel_path, job_record)
        if target_sections is None and base_revision is None:
            commit_files[rel_path] = revision_texts[rel_path] = validation_texts[rel_path] = worker_text
            continue
        disk_path = workspace_root / rel_path
        disk_exists = disk_path.is_file() and not disk_path.is_symlink()
        disk_text = disk_path.read_bytes().decode("utf-8") if disk_exists else ""
        if heads_by_path is None:
            heads_by_path = store.heads()
        head = heads_by_path.get(str(rel_path).replace("\\", "/"))

        disk_external_edit = bool(disk_exists and head is not None and not _same_content_digest(disk_text, head.content_digest))
        head_moved = bool(base_revision and head is not None and head.revision_id != base_revision)
        if base_revision is not None and (head_moved or disk_external_edit):
            base_text = store.content(base_revision) if store.get(base_revision) is not None else disk_text
            person_text = disk_text if disk_external_edit else (store.content(head.revision_id) if head is not None else disk_text)
            patch_res = apply_surgical_section_patch(base_text, worker_text, target_sections=target_sections)
            patched_from_base = patch_res["content"]
            patch_summary = {k: v for k, v in patch_res.items() if k != "content"}
            merged = merge3(base_text, patched_from_base, person_text, preserve_eol=True)
            if merged is None:
                pending_proposals.append({
                    "path": rel_path, "base_revision": base_revision,
                    "head_revision": head.revision_id if head is not None else base_revision,
                    "proposed_content": patched_from_base, "disk_text": disk_text,
                    "record_external_edit": disk_external_edit, "patch_info": patch_summary,
                })
                surgical_patches[rel_path] = {**patch_summary, "status": "PROPOSED"}
                continue
            if disk_external_edit:
                pending_person_edits.append({"path": rel_path, "text": disk_text, "base_revision": head.revision_id if head is not None else base_revision})
            commit_files[rel_path] = merged.encode("utf-8")
            revision_texts[rel_path] = validation_texts[rel_path] = merged
            revision_meta[rel_path] = ("runtime", "merge")
            surgical_patches[rel_path] = {**patch_summary, "status": "MERGED"}
            continue

        if target_sections:
            patch_res = apply_surgical_section_patch(disk_text, worker_text, target_sections=target_sections)
            final_text = patch_res["content"]
            commit_files[rel_path] = final_text.encode("utf-8")
            revision_texts[rel_path] = validation_texts[rel_path] = final_text
            surgical_patches[rel_path] = {k: v for k, v in patch_res.items() if k != "content"}
        else:
            commit_files[rel_path] = revision_texts[rel_path] = validation_texts[rel_path] = worker_text

    return {
        "commit_files": commit_files,
        "revision_texts": revision_texts,
        "revision_meta": revision_meta,
        "surgical_patches": surgical_patches,
        "pending_proposals": pending_proposals,
        "pending_person_edits": pending_person_edits,
        "validation_texts": validation_texts,
    }


def finalize_rework_proposals(
    workspace_root: Path,
    layout: WorkspaceLayout,
    pending_proposals: Sequence[Mapping[str, Any]],
    *,
    job_id: str,
    actor: str,
    run_id: str,
    state_version: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Persist S09.3 conflict proposals via ``DocumentCommands.propose`` and raise SELECTION interaction requests."""
    if not pending_proposals:
        return [], []
    store = RevisionStore(layout, run_id)
    commands = DocumentCommands(workspace_root, layout, actor=actor or "runtime", run_id=run_id)
    interactions = InteractionService(workspace_root)
    ws_id = workspace_id_for(workspace_root)
    proposals, requests = [], []

    for item in pending_proposals:
        rel_path, base_rev, head_rev = str(item["path"]), str(item["base_revision"]), str(item["head_revision"])
        if item.get("record_external_edit"):
            head_rev = store.record(rel_path, str(item["disk_text"]), actor="person", reason="external_edit").revision_id
        proposal_id = str(commands.propose(rel_path, f"Rework proposal from {job_id}", str(item["proposed_content"]), base_rev)["proposal_id"])
        question = proposal_conflict_question(rel_path, proposal_id, base_revision=base_rev, head_revision=head_rev)
        req = interactions.raise_for_question(question, run_id=run_id, workspace_id=ws_id, state_version=state_version)
        proposals.append({"status": "PROPOSED", "proposal_id": proposal_id, "path": rel_path, "base_revision": base_rev, "head_revision": head_rev, "request_id": req["request_id"]})
        requests.append(req)
    return proposals, requests


__all__ = [
    "MarkdownSection",
    "PREAMBLE_SECTION_ID",
    "PROPOSAL_RESOLUTION_OPTIONS",
    "apply_surgical_section_patch",
    "attach_rework_job_fields",
    "finalize_rework_proposals",
    "heading_slug",
    "infer_target_sections",
    "parse_sections",
    "prepare_rework_commits",
    "proposal_conflict_question",
    "rework_metadata_for_page",
    "section_for_line",
]
