"""DP-07 item extraction, leaf spec resolution, bounded redaction, and P08-03 finding helpers."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)

from architect_framework.application import ports as app_ports
from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.stages.stage3_wave_budget import (
    resolve_frame_contract_text,
    resolve_slot_for_node,
)
from architect_framework.application.stages.stage4_review_evidence import verify_evidence
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import BridgeError
from architect_framework.domain.utils.credential_patterns import redact_credentials

MAX_EXCERPT_CHARS = 400
MAX_QUOTE_CHARS = 240
_WORD_RE = re.compile(r"[A-Za-z0-9_]{3,}")
_ALNUM_RE = re.compile(r"[A-Za-z0-9]")


@dataclass(frozen=True)
class ChecklistItemSpec:
    """Single DP-07 checklist or completion_evidence item evaluated for a page."""

    item_id: str
    kind: str  # "slot_checklist" | "completion_evidence"
    subject: str


def _normalize_items(raw: Sequence[str] | str | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        lines = [line.strip().lstrip("-* ").strip() for line in raw.splitlines()]
        return [line for line in lines if line]
    return [str(entry).strip() for entry in raw if str(entry).strip()]


def build_dp07_checklist_items(
    *,
    slot_checklist: Sequence[str] | str = (),
    completion_evidence: Sequence[str] | str = (),
) -> list[ChecklistItemSpec]:
    """Synthesize per-item DP-07 questions from leaf slot_checklist and completion_evidence (S10.2, S21.4)."""
    items: list[ChecklistItemSpec] = []
    for idx, entry in enumerate(_normalize_items(slot_checklist), start=1):
        items.append(ChecklistItemSpec(item_id=f"chk_{idx:02d}", kind="slot_checklist", subject=entry))
    for idx, entry in enumerate(_normalize_items(completion_evidence), start=1):
        items.append(ChecklistItemSpec(item_id=f"ev_{idx:02d}", kind="completion_evidence", subject=entry))
    return items


def redact_dp07_text(text: str) -> str:
    """Redact credentials/secrets before outbound JEV payload assembly (S12.1 #20)."""
    return redact_credentials(text or "", "[REDACTED]")


def extract_bounded_page_excerpt(
    content: str,
    *,
    max_chars: int = MAX_EXCERPT_CHARS,
    subject: str = "",
) -> str:
    """Return a bounded, secret-redacted excerpt (never whole-page raw content) for S12.1 #20."""
    limit = max(64, min(int(max_chars), MAX_EXCERPT_CHARS))
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in normalized.splitlines() if line.strip()]
    if not lines:
        return ""
    keywords = {w.casefold() for w in _WORD_RE.findall(subject or "")}
    start_idx = 0
    if keywords:
        best_score = 0
        for idx, line in enumerate(lines):
            score = sum(1 for kw in keywords if kw in line.casefold())
            if score > best_score:
                best_score = score
                start_idx = idx
    selected: list[str] = []
    used = 0
    for line in lines[start_idx:] + (lines[:start_idx] if start_idx else []):
        redacted = redact_dp07_text(line)
        if not redacted:
            continue
        sep = 1 if selected else 0
        if used + sep + len(redacted) > limit:
            remaining = limit - used - sep
            if remaining > 16 and not selected:
                selected.append(redacted[:remaining].rstrip())
            break
        selected.append(redacted)
        used += sep + len(redacted)
    return "\n".join(selected)[:limit]


def select_verbatim_evidence(
    workspace_root: Path,
    page_rel: str,
    content: str,
    *,
    subject: str = "",
) -> dict[str, Any]:
    """Select and verify a verbatim 1-based line quote for P08-03 finding provenance."""
    lines = content.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    keywords = {w.casefold() for w in _WORD_RE.findall(subject or "")}
    best_idx: int | None = None
    best_score = -1
    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped or not _ALNUM_RE.search(stripped):
            continue
        score = sum(1 for kw in keywords if kw in stripped.casefold())
        if not stripped.startswith("#"):
            score += 1
        if score > best_score:
            best_score = score
            best_idx = idx
    if best_idx is None:
        return {"doc_path": page_rel, "line": 1, "quote": ""}
    line_no = best_idx + 1
    quote = lines[best_idx].strip()[:MAX_QUOTE_CHARS]
    evidence = {"doc_path": page_rel, "line": line_no, "quote": quote}
    verify_evidence(workspace_root, evidence, default_doc_path=page_rel)
    return evidence


def build_not_met_finding(
    workspace_root: Path,
    page_rel: str,
    content: str,
    *,
    item_id: str,
    subject: str,
) -> dict[str, Any]:
    """Construct a section-rework finding with P08-03 verified verbatim quoted evidence."""
    evidence = select_verbatim_evidence(workspace_root, page_rel, content, subject=subject)
    return {
        "severity": "major",
        "error_code": "ERR-SPINE-INCOMPLETE",
        "target_page": page_rel,
        "doc_path": page_rel,
        "item_id": item_id,
        "subject": subject,
        "line": evidence["line"],
        "quote": evidence["quote"],
        "evidence_quotes": [evidence],
        "message": f"DP-07 checklist item {item_id} not met on {page_rel}: {subject}",
    }


def _load_tree_nodes(workspace_root: Path) -> list[dict[str, Any]]:
    tree_path = layout_for(workspace_root).path("tree_preview")
    if not tree_path.is_file():
        return []
    try:
        payload = json.loads(tree_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _LOG.debug("Could not read tree preview %s: %s", tree_path, exc)
        return []
    if not isinstance(payload, Mapping):
        return []
    nodes: list[dict[str, Any]] = []
    for key in ("nodes", "pages", "slots"):
        raw = payload.get(key)
        if isinstance(raw, list):
            nodes.extend(item for item in raw if isinstance(item, dict))
        elif isinstance(raw, Mapping):
            for path_key, entry in raw.items():
                if isinstance(entry, Mapping):
                    merged = dict(entry)
                    merged.setdefault("path", path_key)
                    nodes.append(merged)
    return nodes


def _norm_rel(raw: Any) -> str:
    return str(raw or "").replace("\\", "/").lstrip("./")


def load_dp07_derived(
    workspace_root: Path,
    frame_catalog: Any | None = None,
) -> Mapping[str, Any] | None:
    """Load pinned/provided derived catalog once; avoid unpinned full-tree derivation in Stage 4."""
    pinned = pinned_digest(workspace_root)
    catalog = frame_catalog
    if catalog is None:
        if not pinned:
            return None
        try:
            catalog = app_ports.get_frame_catalog()
        except RuntimeError as exc:
            _LOG.debug("Frame catalog port unbound for DP-07 lookup: %s", exc)
            return None
    run_arg = {"catalog_digest": pinned} if pinned else None
    loader = getattr(catalog, "derived", None) or getattr(catalog, "load_derived", None) or getattr(catalog, "load", None)
    if not callable(loader):
        return None
    derived = loader(run_arg) if run_arg is not None and loader.__name__ == "derived" else loader()
    return derived if isinstance(derived, Mapping) else None


def resolve_leaf_dp07_spec(
    workspace_root: Path,
    page_rel: str,
    *,
    frame_catalog: Any | None = None,
    derived_cache: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve owning leaf slot checklist, completion_evidence, and validators (shown-only, never run)."""
    target = _norm_rel(page_rel)
    nodes = _load_tree_nodes(workspace_root)
    node = next(
        (n for n in nodes if _norm_rel(n.get("rel_path") or n.get("path") or n.get("page_path")) == target),
        None,
    )
    if node is None:
        return {"leaf_skill_id": None, "slot_checklist": [], "completion_evidence": [], "validators": []}

    leaf_skill_id = str(node.get("leaf_skill_id") or node.get("skill_id") or node.get("owner_skill") or "").strip() or None
    slot_checklist = _normalize_items(node.get("checklist") or node.get("slot_checklist"))
    completion_evidence = _normalize_items(node.get("completion_evidence"))
    validators = _normalize_items(node.get("validators"))

    derived = derived_cache if derived_cache is not None else load_dp07_derived(workspace_root, frame_catalog)
    if not derived:
        return {
            "leaf_skill_id": leaf_skill_id,
            "slot_checklist": slot_checklist,
            "completion_evidence": completion_evidence,
            "validators": validators,
        }

    manifest = derived.get("manifest") if isinstance(derived.get("manifest"), Mapping) else {}
    raw_leaves = manifest.get("leaves") if isinstance(manifest.get("leaves"), list) else []
    catalog_doc = derived.get("catalog") if isinstance(derived.get("catalog"), Mapping) else {}
    key_to_skill: dict[str, str] = {}
    for bucket_name in ("domains", "families", "tasks"):
        for group in catalog_doc.get(bucket_name) or []:
            if not isinstance(group, Mapping):
                continue
            for cat_leaf in group.get("leaves") or []:
                if isinstance(cat_leaf, Mapping) and cat_leaf.get("key") and (cat_leaf.get("skill_id") or cat_leaf.get("id")):
                    key_to_skill[str(cat_leaf["key"])] = str(cat_leaf.get("skill_id") or cat_leaf.get("id"))
    leaves = [
        (
            {**leaf, "skill_id": str(leaf.get("skill_id") or key_to_skill.get(str(leaf.get("key") or "")) or "")}
            if isinstance(leaf, Mapping)
            else leaf
        )
        for leaf in raw_leaves
    ]
    catalog_leaf_ids = {
        str(leaf.get("key")): str(leaf.get("skill_id"))
        for leaf in leaves
        if isinstance(leaf, Mapping) and leaf.get("key") and leaf.get("skill_id")
    }
    try:
        slot = resolve_slot_for_node(
            derived,
            page_class=str(node.get("page_class") or ""),
            leaf_skill_id=leaf_skill_id,
            rel_path=target,
            node=node,
            source=node.get("source"),
            catalog_leaf_ids=catalog_leaf_ids,
        )
        slot_items = _normalize_items(slot.get("checklist"))
        if slot_items:
            slot_checklist = slot_items
    except BridgeError as exc:
        _LOG.debug("No derived slot match for %s: %s", target, exc)

    if leaf_skill_id and isinstance(catalog_doc, Mapping):
        for bucket_name in ("domains", "families", "tasks"):
            for group in catalog_doc.get(bucket_name) or []:
                if not isinstance(group, Mapping):
                    continue
                for cat_leaf in group.get("leaves") or []:
                    if not isinstance(cat_leaf, Mapping):
                        continue
                    if (cat_leaf.get("skill_id") or cat_leaf.get("id")) != leaf_skill_id:
                        continue
                    if not completion_evidence:
                        ev = _normalize_items(cat_leaf.get("completion_evidence"))
                        if ev:
                            completion_evidence = ev
                    if not validators:
                        vals = _normalize_items(cat_leaf.get("validators"))
                        if vals:
                            validators = vals

    if leaf_skill_id and leaves:
        try:
            contract_text = resolve_frame_contract_text(
                leaf_skill_id,
                leaves,
                manifest.get("origin_root") or workspace_root,
            )
            if contract_text:
                parsed = app_ports.get_yaml_parser().safe_load(contract_text) or {}
                if isinstance(parsed, Mapping):
                    ev = _normalize_items(parsed.get("completion_evidence"))
                    if ev:
                        completion_evidence = ev
                    vals = _normalize_items(parsed.get("validators"))
                    if vals:
                        validators = vals
        except (BridgeError, app_ports.YamlParseError) as exc:
            _LOG.debug("Could not load leaf contract for %s: %s", leaf_skill_id, exc)

    return {
        "leaf_skill_id": leaf_skill_id,
        "slot_checklist": slot_checklist,
        "completion_evidence": completion_evidence,
        "validators": validators,
    }


__all__ = [
    "ChecklistItemSpec",
    "MAX_EXCERPT_CHARS",
    "build_dp07_checklist_items",
    "build_not_met_finding",
    "extract_bounded_page_excerpt",
    "redact_dp07_text",
    "resolve_leaf_dp07_spec",
    "select_verbatim_evidence",
]
