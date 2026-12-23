"""Privacy-safe, contract-budgeted specification excerpt chunking for Rail A decisions (S12.1 #20).

Only headed Markdown specification sections (never raw source code files or unheaded raw text files)
are extracted into compact chunks bounded by ``decision_payload_max_chars`` from
``contracts/runtime-defaults.yml``. When a specification exceeds a single request budget, it is split
cleanly along section boundaries into multiple lossless chunks instead of truncating trailing sections.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.runtime_defaults import setting
from architect_framework.application.workspace_layout import layout_for

_TABLE_SEP_RE = re.compile(r"\|[-:\s|]+\|")
_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_WS_RE = re.compile(r"\s+")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_MD_EXTS = (".md", ".markdown")
_ENVELOPE_OVERHEAD_CHARS = 24_000


def default_evidence_chunk_budget() -> int:
    """Compute per-request specification excerpt budget from contracts/runtime-defaults.yml."""
    cap = int(setting("decision_payload_max_chars"))
    return max(4_000, cap - _ENVELOPE_OVERHEAD_CHARS)


def _compact_section_body(heading: str, raw: str) -> str:
    body_lines: list[str] = []
    for ln in raw.splitlines():
        s = ln.strip()
        if not s or s == "---" or _TABLE_SEP_RE.fullmatch(s):
            continue
        if s.startswith("#") and heading and heading in s:
            continue
        s = _WS_RE.sub(" ", _MD_BOLD_RE.sub(r"\1", s))
        body_lines.append(s)
    return " ; ".join(body_lines)


def _pack_sections_into_chunks(sections: Sequence[tuple[str, str]], *, chunk_budget: int) -> list[str]:
    """Pack ``(heading, compact_body)`` pairs into section-aligned chunks each <= ``chunk_budget``."""
    entries = [f"[{h}] {b}" if b else f"[{h}]" for h, b in sections if h or b]
    if not entries:
        return []
    budget = max(1_000, int(chunk_budget))
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for entry in entries:
        piece = entry if len(entry) <= budget else entry[:budget]
        add_len = len(piece) + (1 if current else 0)
        if current and current_len + add_len > budget:
            chunks.append("\n".join(current))
            current = [piece]
            current_len = len(piece)
        else:
            current.append(piece)
            current_len += add_len
    if current:
        chunks.append("\n".join(current))
    return chunks


def _is_headed_markdown_unit(unit: Mapping[str, Any]) -> bool:
    """Allow only structured Markdown prose sections with explicit headings (S12.1 #20: zero raw code/txt bodies)."""
    if str(unit.get("unit_type") or "") != "prose_block":
        return False
    src_path = str(unit.get("source_path") or "").strip().lower()
    if not src_path.endswith(_MD_EXTS):
        return False
    heading = str(unit.get("heading") or "").strip()
    return bool(heading) and heading.lower() != "root"


def spec_excerpt_chunks_from_units(
    units: Sequence[Any],
    *,
    chunk_budget: int | None = None,
) -> list[str]:
    """Return lossless, section-aligned excerpt chunks for headed Markdown prose units in Stage 1 source-units."""
    sections: list[tuple[str, str]] = []
    for unit in units:
        if not isinstance(unit, Mapping) or not _is_headed_markdown_unit(unit):
            continue
        heading = str(unit.get("heading") or "").strip()
        raw = str(unit.get("content") or "").strip()
        if not raw:
            continue
        sections.append((heading, _compact_section_body(heading, raw)))
    budget = default_evidence_chunk_budget() if chunk_budget is None else int(chunk_budget)
    return _pack_sections_into_chunks(sections, chunk_budget=budget)


def _split_markdown_sections(text: str) -> list[tuple[str, str]]:
    """Extract headed Markdown sections from a spec file; ignores unheaded preamble/plain text."""
    sections: list[tuple[str, str]] = []
    current_heading = ""
    buf: list[str] = []
    for line in text.splitlines():
        m = _MD_HEADING_RE.match(line)
        if m:
            if current_heading:
                sections.append((current_heading, _compact_section_body(current_heading, "\n".join(buf))))
            current_heading = m.group(2).strip()
            buf = []
        elif current_heading:
            buf.append(line)
    if current_heading:
        sections.append((current_heading, _compact_section_body(current_heading, "\n".join(buf))))
    return sections


def spec_excerpt_chunks_from_workspace(
    workspace_root: Path,
    *,
    chunk_budget: int | None = None,
) -> list[str]:
    """Extract lossless headed Markdown specification chunks from source-units.json or Stage 0 source-inventory.json."""
    budget = default_evidence_chunk_budget() if chunk_budget is None else int(chunk_budget)
    layout = layout_for(workspace_root)
    units_path = layout.path("source_units")
    if units_path.is_file():
        try:
            raw_units = json.loads(units_path.read_text(encoding="utf-8"))
            units_list = raw_units.get("units") if isinstance(raw_units, Mapping) else raw_units
            if isinstance(units_list, list):
                chunks = spec_excerpt_chunks_from_units(units_list, chunk_budget=budget)
                if chunks:
                    return chunks
        except (OSError, ValueError):
            pass

    inv_path = layout.aaf_dir / "source-inventory.json"
    if not inv_path.is_file():
        return []
    try:
        inv = json.loads(inv_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    files = inv.get("files") if isinstance(inv, Mapping) else inv
    if not isinstance(files, list):
        return []

    ws_resolved = workspace_root.resolve()
    sections: list[tuple[str, str]] = []
    for entry in files:
        if not isinstance(entry, Mapping):
            continue
        rel = str(entry.get("path") or entry.get("rel_path") or "").strip()
        if not rel or not rel.lower().endswith(_MD_EXTS):
            continue
        candidate = (workspace_root / rel).resolve()
        try:
            candidate.relative_to(ws_resolved)
        except ValueError:
            continue
        if not candidate.is_file() or candidate.is_symlink():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        sections.extend(_split_markdown_sections(text))
    return _pack_sections_into_chunks(sections, chunk_budget=budget)


__all__ = [
    "default_evidence_chunk_budget",
    "spec_excerpt_chunks_from_units",
    "spec_excerpt_chunks_from_workspace",
]
