"""DP-IMPACT classification and lineage helpers (SPEC_21 S21.4, SPEC_08 S08.5/S08.6).

Extracted beside ``impact.py`` to keep both modules well below 500 lines (guard F11)
without duplicating lineage traversal. A deleted source unit is ``breaking`` by code rule
without invoking JEV; non-deleted changed unit/citing-page pairs use bounded quote-only
batching through ``jev_batch.run_dp_batch``.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application import ports as app_ports
from architect_framework.application.change.drift import drifted_paths
from architect_framework.application.change.generated import _norm_rel
from architect_framework.application.dp_registry import dp_option_keys, load_dp_contract
from architect_framework.application.jev_batch import (
    MAX_JEV_CALLS_PER_RUN,
    MAX_JEV_QUESTIONS_PER_REQUEST,
    redact_jev_text,
    run_dp_batch,
)
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import canonical_json

_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+\.md)(?:#[^)]+)?\)")

DP_IMPACT_ID = "DP-IMPACT"


def impact_valid_choices(contracts_repo: Any = None) -> tuple[str, ...]:
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return tuple(dp_option_keys(repo, DP_IMPACT_ID, include_abstain=False))


def impact_options(contracts_repo: Any = None) -> tuple[str, ...]:
    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    return tuple(dp_option_keys(repo, DP_IMPACT_ID, include_abstain=True))


def load_ledger_clauses(root: Path) -> list[Mapping[str, Any]]:
    """Return canonical ledger clauses carrying a ``clause_id``."""
    ledger = read_state_json(layout_for(root).path("canonical_ledger"), "canonical_ledger") or {}
    raw = ledger.get("normative_clauses") or ledger.get("clauses") or []
    return [c for c in raw if isinstance(c, Mapping) and c.get("clause_id")]


def citing_in_pages(root: Path, pages: Iterable[str], obligations: Sequence[str]) -> list[str]:
    """Return pages from ``pages`` whose content cites any exact token in ``obligations``."""
    toks = [t for t in obligations if t]
    if not toks:
        return []
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(o) for o in toks) + r")(?![\w-])")
    matched: list[str] = []
    for page in pages:
        target = root / page
        if not target.is_file() or target.is_symlink() or not target.resolve().is_relative_to(root):
            continue
        if pattern.search(target.read_text(encoding="utf-8")):
            matched.append(page)
    return matched


def _str_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [_norm_rel(raw)] if raw.strip() else []
    if isinstance(raw, Iterable) and not isinstance(raw, (bytes, bytearray, Mapping)):
        return [_norm_rel(item) for item in raw if isinstance(item, str) and item.strip()]
    return []


def _add_dep(dependents: dict[str, set[str]], page: str, dep: str) -> None:
    if page and dep and page != dep:
        dependents.setdefault(dep, set()).add(page)


def _add_mapping_deps(dependents: dict[str, set[str]], page: str, entry: Mapping[str, Any]) -> None:
    for key in ("depends_on", "dependencies", "parents"):
        for dep in _str_list(entry.get(key)):
            _add_dep(dependents, page, dep)


def page_dependents(
    root: Path, preview: Mapping[str, Any] | None, lineage: Mapping[str, Any] | None, known_pages: set[str],
) -> dict[str, set[str]]:
    """Build ``dependency -> {dependent pages}`` from ``page_lineage``, ``tree_preview``, and page links (S08.5)."""
    dependents: dict[str, set[str]] = {}
    for node in (preview or {}).get("nodes") or []:
        if isinstance(node, Mapping) and node.get("path"):
            page = _norm_rel(str(node["path"]))
            _add_mapping_deps(dependents, page, node)
            if isinstance(node.get("whitebox_of"), str) and node["whitebox_of"].strip():
                _add_dep(dependents, page, _norm_rel(node["whitebox_of"]))
    if isinstance(lineage, Mapping):
        pages_map = lineage.get("pages")
        if isinstance(pages_map, Mapping):
            for raw_page, entry in pages_map.items():
                if isinstance(raw_page, str) and isinstance(entry, Mapping):
                    page = _norm_rel(raw_page)
                    _add_mapping_deps(dependents, page, entry)
                    for key in ("dependents", "children"):
                        for child in _str_list(entry.get(key)):
                            _add_dep(dependents, child, page)
        top_deps = lineage.get("dependencies")
        if isinstance(top_deps, Mapping):
            for raw_page, deps in top_deps.items():
                if isinstance(raw_page, str):
                    _add_mapping_deps(dependents, _norm_rel(raw_page), {"dependencies": deps})
    for page in sorted(known_pages):
        target = root / page
        if not target.is_file() or target.is_symlink() or not target.resolve().is_relative_to(root):
            continue
        for _, link_target in _LINK_RE.findall(target.read_text(encoding="utf-8")):
            clean = link_target.split("#")[0].strip()
            if not clean or clean.startswith(("http://", "https://")):
                continue
            linked = (target.parent / clean).resolve()
            if linked.is_relative_to(root) and not linked.is_symlink() and linked.is_file():
                rel_target = linked.relative_to(root).as_posix()
                if rel_target in known_pages:
                    _add_dep(dependents, page, rel_target)
    return dependents


def close_impacted(seed_pages: Iterable[str], dependents: Mapping[str, set[str]], known_pages: set[str]) -> list[str]:
    """Return sorted transitive closure of ``seed_pages`` over ``dependents`` restricted to ``known_pages``."""
    impacted = {p for p in seed_pages if p in known_pages}
    queue = deque(sorted(impacted))
    while queue:
        current = queue.popleft()
        for nxt in sorted(dependents.get(current, ())):
            if nxt in known_pages and nxt not in impacted:
                impacted.add(nxt)
                queue.append(nxt)
    return sorted(impacted)


def drift_item_paths(items: Any) -> set[str]:
    """Extract normalized relative paths from a drift ``changed``/``added``/``removed`` list."""
    out: set[str] = set()
    for item in items or ():
        if isinstance(item, Mapping) and item.get("path"):
            out.add(_norm_rel(str(item["path"])))
        elif isinstance(item, str) and item.strip():
            out.add(_norm_rel(item))
    return out


def known_pages_for(preview: Mapping[str, Any] | None, lineage: Mapping[str, Any] | None) -> set[str]:
    """Resolve authoritative page set from ``tree_preview`` or ``page_lineage``."""
    planned = {
        _norm_rel(str(n["path"]))
        for n in (preview or {}).get("nodes") or []
        if isinstance(n, Mapping) and n.get("path")
    }
    lineage_pages = {
        _norm_rel(str(p))
        for p in ((lineage or {}).get("pages") or {})
        if isinstance(p, str) and p.strip()
    }
    return planned if planned else lineage_pages


def _lineage_ctx(workspace_root: Path | str) -> tuple[Path, dict[str, Any] | None, dict[str, Any] | None, set[str]]:
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    preview = read_state_json(layout.path("tree_preview"), "tree_preview")
    lineage = read_state_json(layout.path("page_lineage"), "page_lineage")
    return root, preview, lineage, known_pages_for(preview, lineage)


def load_dp_impact_contract(contracts_repo: Any = None) -> dict[str, Any]:
    """Load and validate ``contracts/dp/DP-IMPACT.yml`` (SPEC_21 S21.4); fail closed on invalid schema."""
    from architect_framework.application import ports as app_ports  # noqa: PLC0415

    repo = contracts_repo if contracts_repo is not None else app_ports.get_contract_repo()
    data = load_dp_contract(repo, DP_IMPACT_ID)
    opts = [str(o.get("key") or "") for o in (data.get("options") or []) if isinstance(o, Mapping)]
    expected_opts = impact_options(repo)
    if set(expected_opts) - set(opts) or data.get("abstain_option") != "abstain":
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"dp/DP-IMPACT.yml must declare options {list(expected_opts)}")
    mc = data.get("min_confidence")
    if isinstance(mc, bool) or not isinstance(mc, (int, float)) or not (0.0 < float(mc) <= 1.0):
        raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "dp/DP-IMPACT.yml min_confidence must be in (0, 1]")
    return dict(data)


def _lineage_citing_pages(lineage: Mapping[str, Any] | None, known_pages: set[str], tokens: Sequence[str]) -> set[str]:
    tok_set = {t for t in tokens if t}
    pages_map = (lineage or {}).get("pages") if isinstance(lineage, Mapping) else None
    if not tok_set or not isinstance(pages_map, Mapping):
        return set()
    hits: set[str] = set()
    for raw_page, entry in pages_map.items():
        if not isinstance(raw_page, str) or not isinstance(entry, Mapping):
            continue
        page = _norm_rel(raw_page)
        if page not in known_pages:
            continue
        # Only explicit per-page citation fields count; repair_impact._basis stores context-wide ``clauses``.
        for field in ("citations", "cited_clauses"):
            cited = entry.get(field)
            if isinstance(cited, Mapping) and (set(cited) & tok_set):
                hits.add(page)
            elif isinstance(cited, Iterable) and not isinstance(cited, (str, bytes)) and (set(str(x) for x in cited) & tok_set):
                hits.add(page)
    return hits


def _page_citation_quote(root: Path, page: str, tokens: Sequence[str]) -> str:
    target = root / page
    if not target.is_file() or target.is_symlink() or not target.resolve().is_relative_to(root):
        return ""
    toks = [t for t in tokens if t]
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(t) for t in toks) + r")(?![\w-])") if toks else None
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    matched = [ln.strip() for ln in lines if pattern is not None and pattern.search(ln)]
    if not matched:
        matched = [ln.strip() for ln in lines if ln.strip()][:2]
    return redact_jev_text(" | ".join(matched[:2]), max_chars=320)


def _is_deleted_unit(
    unit: Mapping[str, Any], anchor_files: Sequence[str], removed_files: set[str], removed_unit_ids: set[str],
) -> bool:
    uid = str(unit.get("clause_id") or unit.get("unit_id") or "").strip()
    su_ids = [str(s).strip() for s in (unit.get("source_unit_ids") or ()) if str(s).strip()]
    if bool(unit.get("deleted")) or unit.get("status") == "deleted" or unit.get("change_kind") == "deleted":
        return True
    if (uid and uid in removed_unit_ids) or (set(su_ids) & removed_unit_ids):
        return True
    return bool(anchor_files) and set(anchor_files) <= removed_files


def changed_units_for_drift(
    workspace_root: Path | str, drift: Mapping[str, Any], *, changed_units: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Return drifted source units with deleted flags and citing pages strictly bounded to lineage."""
    root, _preview, lineage, known_pages = _lineage_ctx(workspace_root)
    drifted = {_norm_rel(p) for p in drifted_paths(drift)}
    removed_files = drift_item_paths(drift.get("removed"))
    removed_unit_ids = {str(u).strip() for u in (drift.get("removed_units") or ()) if str(u).strip()}
    raw_units: Sequence[Mapping[str, Any]] = changed_units if changed_units is not None else load_ledger_clauses(root)
    out: list[dict[str, Any]] = []
    for raw in raw_units:
        uid = str(raw.get("clause_id") or raw.get("unit_id") or "").strip()
        if not uid:
            continue
        su_ids = [str(s).strip() for s in (raw.get("source_unit_ids") or ()) if str(s).strip()]
        anchor_files = [_norm_rel(str(a["file"])) for a in (raw.get("anchors") or ()) if isinstance(a, Mapping) and a.get("file")]
        if not anchor_files and raw.get("file"):
            anchor_files = [_norm_rel(str(raw["file"]))]
        if changed_units is None and not (set(anchor_files) & drifted) and uid not in removed_unit_ids:
            continue
        deleted = _is_deleted_unit(raw, anchor_files, removed_files, removed_unit_ids)
        tokens = [uid, *su_ids]
        citing = sorted(set(citing_in_pages(root, sorted(known_pages), tokens)) | _lineage_citing_pages(lineage, known_pages, tokens))
        out.append({
            "unit_id": uid,
            "source_file": anchor_files[0] if anchor_files else "",
            "anchor_files": anchor_files,
            "deleted": deleted,
            "change_kind": "deleted" if deleted else str(raw.get("change_kind") or "modified"),
            "unit_quote": redact_jev_text(str(raw.get("after") or raw.get("summary") or uid), max_chars=320),
            "citing_pages": citing,
            "page_quotes": {p: _page_citation_quote(root, p, tokens) for p in citing},
        })
    return out


def citing_pages_for_drift(workspace_root: Path | str, drift: Mapping[str, Any]) -> list[str]:
    """Pure code rule for ``reopen_all_citing``: every page citing a changed unit plus lineage dependents."""
    root, preview, lineage, known_pages = _lineage_ctx(workspace_root)
    units = changed_units_for_drift(root, drift)
    direct = sorted({p for u in units for p in u["citing_pages"] if p in known_pages})
    return close_impacted(direct, page_dependents(root, preview, lineage, known_pages), known_pages)


def _page_folder(page: str) -> str:
    parent = Path(page).parent.as_posix()
    return parent if parent and parent != "." else "root"


def build_impact_summary(
    known_pages: set[str],
    unit_classifications: Sequence[Mapping[str, Any]],
    dependents: Mapping[str, set[str]],
    all_citing_pages: Sequence[str],
    obligations: Sequence[str],
    unmapped: Sequence[str],
    reharvest_required: bool,
) -> dict[str, Any]:
    """Compute reopen/keep sets, folder breakdown with classifier attribution, and subject digest."""
    page_items: dict[str, list[Mapping[str, Any]]] = {}
    for row in unit_classifications:
        page_items.setdefault(str(row["page"]), []).append(row)
    direct_breaking = {p for p, rows in page_items.items() if any(r["classification"] == "breaking" for r in rows)}
    direct_open = {p for p, rows in page_items.items() if p not in direct_breaking and any(r["classification"] != "none" for r in rows)}
    closed_breaking = set(close_impacted(direct_breaking, dependents, known_pages))
    reopen_set = closed_breaking | direct_open
    reopen_list, kept_list = sorted(reopen_set), sorted(known_pages - reopen_set)
    by_folder: dict[str, dict[str, list[dict[str, Any]]]] = {}
    will_reopen: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    for page in sorted(known_pages):
        rows = page_items.get(page, ())
        folder = _page_folder(page)
        bucket = by_folder.setdefault(folder, {"reopen": [], "keep": []})
        if page in reopen_set:
            if page in direct_breaking:
                top_row = next(r for r in rows if r["classification"] == "breaking")
                cls_label, who = "breaking", str(top_row["classified_by"])
            elif page in closed_breaking:
                cls_label, who = "breaking", "rule"
            else:
                top_row = next((r for r in rows if r["classification"] != "none"), {"classification": "local", "classified_by": "rule"})
                cls_label, who = str(top_row["classification"]), str(top_row["classified_by"])
            action = "reopen"
        else:
            who, cls_label, action = (str(rows[0]["classified_by"]), "none", "keep") if rows else ("rule", "unaffected", "keep")
        entry = {
            "page": page, "folder": folder, "action": action, "classification": cls_label,
            "classified_by": who, "dp_id": DP_IMPACT_ID, "units": [str(r["unit_id"]) for r in rows],
        }
        (will_reopen if action == "reopen" else kept).append(entry)
        bucket[action].append(entry)

    subject_payload = {
        "obligations": list(obligations),
        "will_reopen": [{"page": e["page"], "classification": e["classification"], "classified_by": e["classified_by"]} for e in will_reopen],
        "kept": [{"page": e["page"], "classification": e["classification"], "classified_by": e["classified_by"]} for e in kept],
        "all_citing_pages": list(all_citing_pages),
    }
    subject_digest = hashlib.sha256(canonical_json(subject_payload).encode("utf-8")).hexdigest()
    reopen_target = "STAGE1_HARVESTING" if reharvest_required else ("STAGE3_WAVE_AUTHORING" if reopen_list else None)
    return {
        "obligations": list(obligations), "pages": reopen_list, "tasks": list(reopen_list), "unmapped": list(unmapped),
        "unaffected_pages": kept_list, "known_pages": sorted(known_pages), "all_citing_pages": list(all_citing_pages),
        "will_reopen": will_reopen, "kept": kept, "by_folder": {k: by_folder[k] for k in sorted(by_folder)},
        "subject_digest": subject_digest, "reharvest_required": reharvest_required, "reopen_target": reopen_target,
    }


def _impact_row(
    qid: str, unit: Mapping[str, Any], page: str, classification: str, classified_by: str,
    rail: str, confidence: float, rationale: str, needs_rail_b: bool, fallback_reason: str,
) -> dict[str, Any]:
    return {
        "question_id": qid, "unit_id": unit["unit_id"], "page": page, "source_file": unit["source_file"],
        "classification": classification, "classified_by": classified_by, "rail": rail,
        "confidence": confidence, "rationale": rationale, "needs_rail_b": needs_rail_b, "rail_fallback_reason": fallback_reason,
    }


def evaluate_dp_impact(
    workspace_root: Path | str,
    drift: Mapping[str, Any],
    *,
    changed_units: Sequence[Mapping[str, Any]] | None = None,
    wave: str = "change",
    contracts_repo: Any = None,
    jev_gateway: Any = None,
    batch_transport: Callable[[dict[str, Any]], Mapping[str, Mapping[str, Any]]] | None = None,
    max_questions_per_request: int = MAX_JEV_QUESTIONS_PER_REQUEST,
    max_calls_per_run: int = MAX_JEV_CALLS_PER_RUN,
    calls_used: int = 0,
    sleep_fn: Callable[[float], None] = time.sleep,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Classify each changed source unit against each citing page via rule (deleted=breaking) or DP-IMPACT (S21.4)."""
    root, preview, lineage, known_pages = _lineage_ctx(workspace_root)
    contract = load_dp_impact_contract(contracts_repo)
    dependents = page_dependents(root, preview, lineage, known_pages)
    units = changed_units_for_drift(root, drift, changed_units=changed_units)
    obligations = sorted({u["unit_id"] for u in units})
    paths, added_paths = {_norm_rel(p) for p in drifted_paths(drift)}, drift_item_paths(drift.get("added"))
    anchored_files = {
        _norm_rel(str(a["file"])) for c in load_ledger_clauses(root) for a in c.get("anchors") or [] if isinstance(a, Mapping) and a.get("file")
    }
    unmapped, reharvest_required = sorted(paths - anchored_files), bool(added_paths - anchored_files)

    unit_classifications: list[dict[str, Any]] = []
    jev_questions: list[dict[str, Any]] = []
    jev_pairs: list[tuple[Mapping[str, Any], str]] = []
    for u in units:
        for page in u["citing_pages"]:
            qid = f"{u['unit_id']}::{page}"
            if u["deleted"]:
                unit_classifications.append(
                    _impact_row(qid, u, page, "breaking", "rule", "deterministic", 1.0, "deleted source unit is breaking by rule", False, "")
                )
            else:
                jev_pairs.append((u, page))
                jev_questions.append({
                    "question_id": qid, "unit_id": u["unit_id"], "citing_page": page,
                    "question": "Classify the impact of the changed source unit on the citing specification page.",
                    "subject": {
                        "unit_id": u["unit_id"], "source_file": u["source_file"], "change_kind": u["change_kind"],
                        "unit_quote": u["unit_quote"], "citing_page": page, "page_quote": u["page_quotes"].get(page, ""),
                    },
                })

    batch = run_dp_batch(
        root, DP_IMPACT_ID, jev_questions, valid_choices=impact_valid_choices(), all_options=impact_options(),
        min_confidence=float(contract["min_confidence"]), wave=wave, id_key="question_id",
        jev_gateway=jev_gateway, batch_transport=batch_transport, max_questions_per_request=max_questions_per_request,
        max_calls_per_run=max_calls_per_run, calls_used=calls_used, sleep_fn=sleep_fn, environ=environ,
    )
    rail_b_queue: list[dict[str, Any]] = []
    for (u, page), res in zip(jev_pairs, batch["results"]):
        row = _impact_row(
            res["id"], u, page, res["choice"], "rail_b" if res["needs_rail_b"] else "jev",
            res["rail"], res["confidence"], res["rationale"], res["needs_rail_b"], res["rail_fallback_reason"],
        )
        unit_classifications.append(row)
        if res["needs_rail_b"]:
            rail_b_queue.append(row)

    direct_citing = sorted({p for u in units for p in u["citing_pages"] if p in known_pages})
    all_citing_pages = close_impacted(direct_citing, dependents, known_pages)
    summary = build_impact_summary(known_pages, unit_classifications, dependents, all_citing_pages, obligations, unmapped, reharvest_required)
    return {
        "dp_id": DP_IMPACT_ID, **summary, "unit_classifications": unit_classifications, "rail_b_queue": rail_b_queue,
        "jev_requests": batch["jev_requests"], "jev_calls_made": batch["jev_calls_made"],
        "counts": {
            "total_pairs": len(unit_classifications),
            "rule_decided": sum(1 for r in unit_classifications if r["classified_by"] == "rule"),
            "rail_a_decided": batch["rail_a_decided"], "rail_b_escalated": len(rail_b_queue),
        },
    }


def apply_impact_rail_b_verdicts(
    workspace_root: Path | str, impact_report: Mapping[str, Any], verdicts: Mapping[str, str | Mapping[str, Any]],
) -> dict[str, Any]:
    """Apply Rail B reviewer classifications to abstained DP-IMPACT pairs and recompute summary/digest."""
    allowed_opts = impact_options()
    parsed: dict[str, tuple[str, str]] = {}
    for qid, raw_val in verdicts.items():
        if isinstance(raw_val, Mapping):
            choice, rationale = str(raw_val.get("choice") or "").strip(), str(raw_val.get("rationale") or "").strip()
        else:
            choice, rationale = str(raw_val or "").strip(), ""
        if choice not in allowed_opts:
            raise ValueError(f"Invalid DP-IMPACT Rail B choice {choice!r} for {qid!r}; expected {allowed_opts}")
        parsed[str(qid)] = (choice, rationale)

    root, preview, lineage, known_pages = _lineage_ctx(workspace_root)
    dependents = page_dependents(root, preview, lineage, known_pages)
    updated: list[dict[str, Any]] = []
    remaining_rb: list[dict[str, Any]] = []
    for row in impact_report.get("unit_classifications") or ():
        item = dict(row)
        qid = str(item["question_id"])
        if qid in parsed:
            choice, rationale = parsed[qid]
            item["classification"], item["classified_by"], item["rail"] = choice, "rail_b", "rail_b"
            item["rationale"] = rationale or item.get("rationale", "")
            item["needs_rail_b"] = choice == "abstain"
            if choice != "abstain":
                item["rail_fallback_reason"] = ""
        if item.get("needs_rail_b"):
            remaining_rb.append(item)
        updated.append(item)

    summary = build_impact_summary(
        known_pages, updated, dependents, list(impact_report.get("all_citing_pages") or ()),
        list(impact_report.get("obligations") or ()), list(impact_report.get("unmapped") or ()), bool(impact_report.get("reharvest_required")),
    )
    counts = {**dict(impact_report.get("counts") or {}), "rail_b_escalated": len(remaining_rb)}
    return {**dict(impact_report), **summary, "unit_classifications": updated, "rail_b_queue": remaining_rb, "counts": counts}


if False:  # pragma: no cover
    IMPACT_OPTIONS: tuple[str, ...]
    IMPACT_VALID_CHOICES: tuple[str, ...]


def __getattr__(name: str) -> Any:
    if name == "IMPACT_OPTIONS":
        return impact_options()
    if name == "IMPACT_VALID_CHOICES":
        return impact_valid_choices()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DP_IMPACT_ID",
    "IMPACT_OPTIONS",
    "IMPACT_VALID_CHOICES",
    "apply_impact_rail_b_verdicts",
    "build_impact_summary",
    "changed_units_for_drift",
    "citing_in_pages",
    "citing_pages_for_drift",
    "close_impacted",
    "drift_item_paths",
    "evaluate_dp_impact",
    "known_pages_for",
    "load_dp_impact_contract",
    "load_ledger_clauses",
    "page_dependents",
]
