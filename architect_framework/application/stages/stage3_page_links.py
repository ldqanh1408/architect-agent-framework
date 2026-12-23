"""Stage 3/4 page link containment and slot stable-ID uniqueness validation (SPEC_09 S09.5, P07-11)."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from architect_framework.application import markdown_meta
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.repair_impact import iter_architecture_pages
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError

_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)]+)\)")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_DRIVE_OR_UNC_RE = re.compile(r"^(?:[A-Za-z]:[/\\]|\\\\)")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def _is_safe_regular_file(path: Path) -> bool:
    return path.is_file() and not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()


def _norm_rel(path: str) -> str:
    norm = str(path).strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _non_code_lines(content: str) -> list[tuple[int, str]]:
    """Return 1-based (line_no, text) outside YAML front matter and fenced code blocks."""
    raw_lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start_idx = 0
    if raw_lines and raw_lines[0].strip() == "---":
        for idx in range(1, len(raw_lines)):
            if raw_lines[idx].strip() in ("---", "..."):
                start_idx = idx + 1
                break
    out: list[tuple[int, str]] = []
    fence_char = ""
    fence_len = 0
    for idx in range(start_idx, len(raw_lines)):
        line = raw_lines[idx]
        m = _FENCE_RE.match(line)
        if m:
            marker = m.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not line[m.end() :].strip():
                fence_char, fence_len = "", 0
            continue
        if not fence_char:
            out.append((idx + 1, line))
    return out


def _clean_href(raw: str) -> str:
    href = raw.strip()
    if href.startswith("<") and href.endswith(">"):
        href = href[1:-1].strip()
    elif " " in href or "\t" in href:
        href = href.split(None, 1)[0]
    return href


def _link_violation(rule: str, line: int, page: str, target: str, message: str) -> dict[str, Any]:
    return {"code": "ERR-PAGE-STRUCTURE", "rule": rule, "line": line, "page": page, "target": target, "message": message}


def validate_page_links(
    page_path: str,
    content: str,
    workspace_root: Path,
    *,
    planned_pages: Collection[str] | None = None,
    batch_paths: Collection[str] = (),
    collect_targets: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Validate relative markdown links stay inside architecture/ and resolve (S09.5)."""
    from architect_framework.application.workspace_layout import default_document_root  # noqa: PLC0415

    root = Path(workspace_root).resolve()
    arch_root = (root / default_document_root()).resolve()
    rel_page = _norm_rel(page_path)
    page_abs = (root / rel_page).resolve()
    planned_set = {_norm_rel(p) for p in planned_pages} if planned_pages is not None else None
    batch_set = {_norm_rel(p) for p in batch_paths}
    violations: list[dict[str, Any]] = []

    for line_no, raw_line in _non_code_lines(content):
        scan_line = _INLINE_CODE_RE.sub("", raw_line)
        for _, raw_target in _LINK_RE.findall(scan_line):
            href = _clean_href(raw_target)
            if not href or href.startswith("#"):
                continue
            low = href.lower()
            if low.startswith(("http://", "https://", "mailto:")):
                continue
            if "\x00" in href or low.startswith("file:") or href.startswith("/") or _DRIVE_OR_UNC_RE.match(href):
                violations.append(_link_violation("link_escape", line_no, rel_page, href, f"Link escapes output root: {rel_page}:{line_no} references {href}"))
                continue
            target_no_frag = href.split("#", 1)[0].split("?", 1)[0].strip()
            if not target_no_frag:
                continue
            if "\x00" in target_no_frag or target_no_frag.startswith("/") or _DRIVE_OR_UNC_RE.match(target_no_frag):
                violations.append(_link_violation("link_escape", line_no, rel_page, href, f"Link escapes output root: {rel_page}:{line_no} references {href}"))
                continue
            resolved = (page_abs.parent / target_no_frag).resolve()
            try:
                resolved.relative_to(arch_root)
                rel_target = resolved.relative_to(root).as_posix()
            except ValueError:
                violations.append(_link_violation("link_escape", line_no, rel_page, href, f"Link escapes output root: {rel_page}:{line_no} references {href}"))
                continue
            if collect_targets is not None:
                collect_targets.append(rel_target)
            is_known = (planned_set is not None and rel_target in planned_set) or rel_target in batch_set or _is_safe_regular_file(resolved)
            if not is_known:
                violations.append(_link_violation("broken_link", line_no, rel_page, href, f"Broken internal link: {rel_page}:{line_no} references missing {href}"))
    return violations


def extract_declared_ids(content: str, id_prefix: str) -> list[tuple[int, str]]:
    """Extract (line_no, id) declarations for `<id_prefix>-<suffix>` outside code fences/frontmatter."""
    prefix = str(id_prefix or "").strip()
    if not prefix:
        return []
    esc = re.escape(prefix)
    id_pat = rf"({esc}-[A-Za-z0-9][A-Za-z0-9_-]*)\b"
    heading_re = re.compile(rf"^\s*#{{1,6}}\s+(?:\[)?[*_`]*{id_pat}")
    table_re = re.compile(rf"^\|\s*[*_`]*{id_pat}[*_`]*\s*\|")
    list_re = re.compile(rf"^\s*(?:[-*+]|\d+\.)\s+[*_`]*{id_pat}[*_`]*(?:\s*[:\-—]|\s|$|\))")
    explicit_re = re.compile(rf"(?:^\s*(?:id|ID)\s*:\s*[*_`]*|<!--\s*id\s*:\s*){id_pat}")
    found: list[tuple[int, str]] = []
    seen_on_page: set[str] = set()
    for line_no, line in _non_code_lines(content):
        for pat in (heading_re, table_re, list_re, explicit_re):
            for match in pat.finditer(line):
                ident = match.group(1)
                if ident not in seen_on_page:
                    seen_on_page.add(ident)
                    found.append((line_no, ident))
    return found


def validate_unique_slot_ids(
    page_path: str,
    content: str,
    id_prefix: str,
    existing_pages: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Reject IDs with `id_prefix` already declared in another page of the run (S09.5)."""
    prefix = str(id_prefix or "").strip()
    if not prefix:
        return []
    rel_page = _norm_rel(page_path)
    declared = extract_declared_ids(content, prefix)
    if not declared:
        return []
    claimed_by: dict[str, str] = {}
    for other_raw, other_content in existing_pages.items():
        other = _norm_rel(other_raw)
        if other == rel_page:
            continue
        for _, ident in extract_declared_ids(other_content, prefix):
            claimed_by.setdefault(ident, other)
    violations: list[dict[str, Any]] = []
    for line_no, ident in declared:
        if ident in claimed_by:
            other = claimed_by[ident]
            violations.append({
                "code": "ERR-PAGE-STRUCTURE", "rule": "duplicate_id", "line": line_no, "id": ident,
                "page": rel_page, "other_page": other,
                "message": f"Duplicate stable ID '{ident}' on {rel_page}:{line_no} already declared in {other}",
            })
    return violations


def resolve_planned_pages(workspace_root: Path) -> set[str] | None:
    preview_path = layout_for(workspace_root).path("tree_preview")
    if not _is_safe_regular_file(preview_path):
        return None
    data = read_state_json(preview_path, "tree_preview")
    nodes = data.get("nodes") if isinstance(data, Mapping) else None
    if not isinstance(nodes, list):
        return None
    return {_norm_rel(str(n["path"])) for n in nodes if isinstance(n, Mapping) and n.get("path")}


def resolve_slot_id_prefix(workspace_root: Path, page_path: str, content: str = "", slot: Mapping[str, Any] | None = None) -> str | None:
    """Resolve `id_prefix` from slot, tree-preview node, or frontmatter."""
    if isinstance(slot, Mapping) and isinstance(slot.get("id_prefix"), str) and slot["id_prefix"].strip():
        return slot["id_prefix"].strip()
    rel = _norm_rel(page_path)
    preview_path = layout_for(workspace_root).path("tree_preview")
    if _is_safe_regular_file(preview_path):
        data = read_state_json(preview_path, "tree_preview")
        for node in (data or {}).get("nodes") or []:
            if isinstance(node, Mapping) and _norm_rel(str(node.get("path") or "")) == rel:
                if isinstance(val := node.get("id_prefix"), str) and val.strip():
                    return val.strip()
    if content:
        try:
            fm = markdown_meta.front_matter(content)
        except markdown_meta.FrontMatterError as exc:
            raise SchemaError(
                "ERR-PAGE-STRUCTURE",
                f"Invalid YAML frontmatter in {rel}: {exc}",
                details={"path": rel, "rule": "invalid_frontmatter"},
            ) from exc
        if fm is not None and isinstance(val := fm.data.get("id_prefix"), str) and val.strip():
            return val.strip()
    return None


def _existing_page_texts(workspace_root: Path) -> dict[str, str]:
    root = Path(workspace_root).resolve()
    pages: dict[str, str] = {}
    for p in iter_architecture_pages(root):
        try:
            pages[p.relative_to(root).as_posix()] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise SchemaError(
                "ERR-PAGE-STRUCTURE",
                f"Failed to read architecture page {p}: {exc}",
                details={"path": p.relative_to(root).as_posix(), "rule": "unreadable_page"},
            ) from exc
    return pages


def validate_page_links_and_ids(
    workspace_root: Path, page_path: str, content: str, *, slot: Mapping[str, Any] | None = None,
    planned_pages: Collection[str] | None = None, batch_paths: Collection[str] = (),
    id_prefix: str | None = None, existing_pages: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Run both relative-link containment/target resolution and slot stable-ID checks."""
    eff_planned = planned_pages if planned_pages is not None else resolve_planned_pages(workspace_root)
    violations = validate_page_links(page_path, content, workspace_root, planned_pages=eff_planned, batch_paths=batch_paths)
    eff_prefix = id_prefix or resolve_slot_id_prefix(workspace_root, page_path, content, slot)
    if eff_prefix:
        eff_existing = existing_pages if existing_pages is not None else _existing_page_texts(workspace_root)
        violations.extend(validate_unique_slot_ids(page_path, content, eff_prefix, eff_existing))
    return violations


def assert_page_links_and_ids(
    workspace_root: Path, page_path: str, content: str, *, slot: Mapping[str, Any] | None = None, batch_paths: Collection[str] = (),
) -> None:
    """Raise SchemaError('ERR-PAGE-STRUCTURE') on the first link or duplicate-ID violation."""
    violations = validate_page_links_and_ids(workspace_root, page_path, content, slot=slot, batch_paths=batch_paths)
    if violations:
        first = violations[0]
        raise SchemaError(
            "ERR-PAGE-STRUCTURE", first["message"],
            details={"path": _norm_rel(page_path), "rule": first["rule"], "line": first.get("line"), "violations": violations},
        )


def scan_dag_page_links(
    workspace_root: Path, rel: str, content: str, page_graph: dict[str, list[str]], broken_links: list[str], violations: list[str],
) -> None:
    """Stage 4 DAG link scan helper enforcing output-root containment and disk target existence."""
    targets: list[str] = []
    for item in validate_page_links(rel, content, workspace_root, planned_pages=None, batch_paths=(), collect_targets=targets):
        broken_links.append(f"{rel} -> {item['target']}")
        prefix = "DTG-03 Link escapes workspace:" if item["rule"] == "link_escape" else "DTG-03 Broken internal link:"
        tag = "references" if item["rule"] == "link_escape" else "references missing"
        violations.append(f"{prefix} {rel} {tag} {item['target']}")
    for target in targets:
        if target in page_graph:
            page_graph[rel].append(target)


def collect_dag_duplicate_ids(
    workspace_root: Path, page_content_by_path: Mapping[str, str], planned_map: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Check unique slot id_prefix IDs across all architecture pages for Stage 4 DAG (DTG-06)."""
    flaws: list[str] = []
    seen_pairs: set[tuple[str, str, str]] = set()
    for rel, content in sorted(page_content_by_path.items()):
        if not (prefix := resolve_slot_id_prefix(workspace_root, rel, content, planned_map.get(rel))):
            continue
        for item in validate_unique_slot_ids(rel, content, prefix, page_content_by_path):
            pair = (item["id"], min(rel, item["other_page"]), max(rel, item["other_page"]))
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                flaws.append(f"DTG-06 Duplicate stable ID '{item['id']}' on {rel}:{item['line']} also declared in {item['other_page']}")
    return flaws
