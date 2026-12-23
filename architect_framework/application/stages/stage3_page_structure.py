"""Template-derived page structure validation (SPEC_17 S17.3, SPEC_09 S09.5).

Validates that a page contains the required H2 headings of its slot's template,
in order (matched after case and whitespace normalisation). Slots without a
template (non-prose kinds: structural, graph, folder, test; or no template and
no page_class) have no required sections. Missing or out-of-order headings fail
with ERR-PAGE-STRUCTURE naming the heading.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Mapping

from architect_framework.application import markdown_meta, ports as app_ports
from architect_framework.application.stages.stage2_allocation import slot_lookup_path
from architect_framework.domain.errors import SchemaError

from architect_framework.domain.frame_constants import NON_PROSE_SLOT_KINDS


@dataclass(frozen=True)
class StructureValidationViolation:
    """A missing or out-of-order template heading violation (SPEC_17 S17.3, SPEC_09 S09.5)."""

    rule: str
    message: str
    section: str
    code: str = "ERR-PAGE-STRUCTURE"

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "rule": self.rule, "message": self.message, "section": self.section}


@dataclass(frozen=True)
class StructureValidationResult:
    """Outcome of validating a page's H2 headings against its slot's template (SPEC_17 S17.3)."""

    valid: bool
    page_path: str
    required_headings: tuple[str, ...]
    present_headings: tuple[str, ...]
    violations: tuple[StructureValidationViolation, ...] = field(default_factory=tuple)

    def raise_for_status(self) -> None:
        """Raise SchemaError('ERR-PAGE-STRUCTURE', ...) if validation failed."""
        if not self.valid:
            first = self.violations[0] if self.violations else None
            msg = first.message if first else f"Page '{self.page_path}' failed template structure validation"
            details = {
                "path": self.page_path,
                "rule": first.rule if first else "page_structure",
                "section": first.section if first else "",
                "violations": [v.to_dict() for v in self.violations],
            }
            raise SchemaError("ERR-PAGE-STRUCTURE", msg, details=details)


def _normalize_heading(heading: str) -> str:
    return re.sub(r"\s+", " ", heading.strip().lower())


def _extract_page_h2_headings(content: str) -> list[str]:
    """H2 headings outside front matter and code, read by markdown-it-py (S25.54)."""
    return [heading.title for heading in markdown_meta.headings(content, {2}) if heading.title]


def _resolve_required_headings(
    *,
    slot: Mapping[str, Any] | None,
    page_class: str | None,
    template_source: str | Path | bytes | None,
    asset_resolver: Any | None,
    leaf_folder: Path | str | None,
    skill_root: Path | str | None,
) -> list[str]:
    if template_source is not None:
        if isinstance(template_source, Path):
            text = template_source.read_text(encoding="utf-8")
        elif isinstance(template_source, bytes):
            text = template_source.decode("utf-8")
        else:
            text = template_source
        return _extract_page_h2_headings(text)
    if slot is not None:
        if slot.get("kind", "") in NON_PROSE_SLOT_KINDS:
            return []
        if not slot.get("template") and not slot.get("page_class"):
            return []
        resolver = asset_resolver if asset_resolver is not None else app_ports.get_asset_resolver()
        return list(resolver.headings_for_slot(dict(slot), leaf_folder=leaf_folder, skill_root=skill_root))
    if page_class:
        resolver = asset_resolver if asset_resolver is not None else app_ports.get_asset_resolver()
        return list(resolver.headings_for_slot({"page_class": page_class}, leaf_folder=leaf_folder, skill_root=skill_root))
    return []


def validate_page_structure(
    page_path: str | Path,
    content: str,
    *,
    slot: Mapping[str, Any] | None = None,
    page_class: str | None = None,
    template_source: str | Path | bytes | None = None,
    asset_resolver: Any | None = None,
    leaf_folder: Path | str | None = None,
    skill_root: Path | str | None = None,
    byte_equal: bool = False,
) -> StructureValidationResult:
    """Validate that a page has its slot template's required H2 headings in order (SPEC_17 S17.3, S09.5, P06-40)."""
    path_str = str(page_path)
    required = _resolve_required_headings(
        slot=slot,
        page_class=page_class,
        template_source=template_source,
        asset_resolver=asset_resolver,
        leaf_folder=leaf_folder,
        skill_root=skill_root,
    )
    present = _extract_page_h2_headings(content)
    if not required:
        return StructureValidationResult(True, path_str, (), tuple(present), ())

    key_fn = (lambda h: h.encode("utf-8")) if byte_equal else _normalize_heading
    present_keys = [key_fn(h) for h in present]
    remaining = Counter(present_keys)
    violations: list[StructureValidationViolation] = []
    for req in required:
        key = key_fn(req)
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            rule = "heading_not_byte_equal" if byte_equal else "missing_section"
            violations.append(
                StructureValidationViolation(
                    rule=rule,
                    message=f"Page '{path_str}' missing required template heading '## {req}'",
                    section=req,
                )
            )
    if not violations:
        cursor = 0
        prev_req: str | None = None
        for req in required:
            key = key_fn(req)
            try:
                idx = present_keys.index(key, cursor)
            except ValueError:
                after_note = f" (expected after '## {prev_req}')" if prev_req else ""
                violations.append(
                    StructureValidationViolation(
                        rule="section_order",
                        message=f"Page '{path_str}' has template heading '## {req}' out of order{after_note}",
                        section=req,
                    )
                )
                break
            cursor = idx + 1
            prev_req = req
    return StructureValidationResult(not violations, path_str, tuple(required), tuple(present), tuple(violations))


def check_page_structure(
    page_path: str | Path,
    content: str,
    *,
    slot: Mapping[str, Any] | None = None,
    page_class: str | None = None,
    template_source: str | Path | bytes | None = None,
    asset_resolver: Any | None = None,
    leaf_folder: Path | str | None = None,
    skill_root: Path | str | None = None,
    byte_equal: bool = False,
) -> StructureValidationResult:
    """Validate page template structure and raise SchemaError('ERR-PAGE-STRUCTURE') if invalid."""
    res = validate_page_structure(
        page_path=page_path,
        content=content,
        slot=slot,
        page_class=page_class,
        template_source=template_source,
        asset_resolver=asset_resolver,
        leaf_folder=leaf_folder,
        skill_root=skill_root,
        byte_equal=byte_equal,
    )
    res.raise_for_status()
    return res


def _find_derived_slot(derived: Mapping[str, Any], node: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Look up the matching derived-skeleton slot for `node`, or None if missing/ambiguous."""
    rel_path = slot_lookup_path(node) or ""
    if not rel_path:
        return None
    skel = derived.get("skeleton") or {}
    if str(node.get("source") or "") == "skeleton":
        g = skel.get("global") or {}
        slots = [s for b in g.get("bands", []) for s in b.get("slots", []) if isinstance(s, dict)] if g else [
            s for s in skel.get("slots", []) if isinstance(s, dict)
        ]
        from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

        out_prefix = default_document_prefix()
        for s in slots:
            raw = str(s.get("path") or "")
            pref = raw if raw.startswith(out_prefix) else f"{out_prefix}{raw.lstrip('/')}"
            rx = "^" + re.escape(pref).replace(r"\{context\}", r"[^/]+") + "$"
            if re.fullmatch(rx, rel_path):
                return s
        return None
    leaf_skill_id = str(node.get("owner_skill") or "")
    if not leaf_skill_id:
        return None
    cat = derived.get("catalog") or {}
    leaves = [l for grp in (cat.get("domains") or []) + (cat.get("task_families") or []) for l in grp.get("leaves") or []]
    key_to_sid = {l["key"]: str(l.get("skill_id") or "") for l in leaves if isinstance(l, dict) and "key" in l}
    sk_map = {**(skel.get("domains") or {}), **(skel.get("tasks") or {})}
    matched = [v for k, v in sk_map.items() if isinstance(v, Mapping) and (v.get("skill_id") or key_to_sid.get(k)) == leaf_skill_id]
    if len(matched) != 1:
        return None
    from architect_framework.application.stages.stage2_solver import resolve_slot_path

    leaf_data = matched[0]
    owns_root = str(leaf_data.get("owns_root") or "")
    slots = list(leaf_data.get("slots") or []) + list(leaf_data.get("output_modules") or []) + list(leaf_data.get("outputs") or [])
    for slot in slots:
        if not isinstance(slot, Mapping):
            continue
        slot_path = str(slot.get("path") or "")
        if not slot_path:
            continue
        if rel_path in (slot_path, resolve_slot_path(slot_path)):
            return slot
        if owns_root:
            full = owns_root.rstrip("/") + "/" + slot_path.lstrip("/")
            rx = "^" + re.escape(full).replace(r"\{submodule\}", r"[^/]+").replace(r"\{module\}", r"[^/]+") + "$"
            if re.fullmatch(rx, rel_path):
                return slot
    return None


def is_non_prose_node(node: Mapping[str, Any], derived: Mapping[str, Any] | None = None) -> bool:
    """Return True when `node` or its matching derived catalog slot has a non-prose kind (SPEC_17 S17.3)."""
    if node.get("kind") in NON_PROSE_SLOT_KINDS:
        return True
    if not isinstance(derived, Mapping):
        return False
    slot = _find_derived_slot(derived, node)
    return bool(slot and slot.get("kind") in NON_PROSE_SLOT_KINDS)


__all__ = [
    "NON_PROSE_SLOT_KINDS",
    "StructureValidationResult",
    "StructureValidationViolation",
    "check_page_structure",
    "is_non_prose_node",
    "validate_page_structure",
]
