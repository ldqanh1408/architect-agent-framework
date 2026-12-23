"""Projections the Console reads: ``checkpoint.json`` and ``traceability-graph.json`` (tasks M11-15, M11-16).

Both files are **display projections**, not new sources of truth. Everything in them is derived from state the stages
already persist, which is why a projection can always be recomputed and never needs a partial update. The readers are
``repair_impact``'s own: the planned pages come from ``_nodes`` (the tree preview), the clauses from ``_clauses`` (the
canonical ledger), the per-page digests from ``page-lineage.json``, and the batch ids from the wave files
``_prepare_waves`` already writes.

Three rules this module exists to keep:

1. **Foreign files are never touched.** An adopted V14 workspace may already hold a ``checkpoint.json``
   (``V14_TO_V4_MIGRATION_MATRIX_V2.csv`` row 32, ``READ_ADOPT_PRESERVE``). The writer decides by ``schema_version``: its
   own version means recompute and overwrite; anything else, including an unparseable file, is left byte for byte and
   reported as a diagnostic. Merging was rejected deliberately - a V14 file carries far more run state
   (``completed_batches``, ``pending_batch_ids``, ``done_pages``), and mixing it with V4 batches can report completion
   that never happened.
2. **Freshness is measured, never asserted.** ``freshness_status`` comes from ``impacted_pages()``. There is no
   hard-coded ``FRESH``: a page with no lineage entry is ``UNVERIFIED``, not fresh.
3. **The run continues.** Both files are display only - no pipeline step reads them - so a skipped or failed projection
   never fails a stage.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.repair_impact import (
    _clauses,
    _nodes,
    file_digest,
    impacted_pages,
)
from architect_framework.application.workspace_layout import layout_for

# Both versions must differ from the V14 writers' versions (aaf-subagent-checkpoint/v1, aaf-traceability-graph/v1), or
# the foreign-file rule cannot tell an adopted file from one of ours.
CHECKPOINT_SCHEMA = "aaf-v4-checkpoint/v1"
GRAPH_SCHEMA = "aaf-v4-traceability-graph/v1"
SHA256_PREFIX = 12

FRESH = "FRESH"
STALE = "STALE"
UNVERIFIED = "UNVERIFIED"
# A planned page that has not been authored yet. Without this the checkpoint was empty for the whole of Stage 3, because
# `_planned_pages` used to keep only pages already on disk - so the Console showed "no artifacts" for a run with a plan.
PLANNED = "PLANNED"

_OWN = "OWN"
_ABSENT = "ABSENT"
_FOREIGN = "SKIPPED_FOREIGN"
_UNPARSEABLE = "SKIPPED_UNPARSEABLE"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _projection_timestamp(root: Path) -> str:
    """Deterministic timestamp from canonical state + stage lineage when present; wall clock only if absent."""
    layout = layout_for(root)
    state_doc = read_state_json(layout.path("pipeline_state"), "run_state")
    if not state_doc:
        return _now()
    critic_doc = read_state_json(layout.path("critic_lineage"), "critic_lineage")
    pass_iso: str | None = None
    pass_ts: float | None = None
    if critic_doc:
        attempts = critic_doc.get("attempts")
        if isinstance(attempts, list) and attempts:
            last = attempts[-1]
            if isinstance(last, dict) and last.get("verdict") == "PASS" and isinstance(last.get("recorded_at"), str):
                pass_iso = last["recorded_at"]
                pass_ts = datetime.fromisoformat(pass_iso).timestamp()
    stage3_ts: float | None = None
    log = state_doc.get("transition_log")
    if isinstance(log, list):
        for entry in reversed(log):
            if isinstance(entry, dict) and entry.get("to") == "STAGE3_WAVE_AUTHORING":
                ts = entry.get("timestamp")
                if isinstance(ts, (int, float)):
                    stage3_ts = float(ts)
                    break
    if pass_iso is not None and (stage3_ts is None or (pass_ts is not None and pass_ts >= stage3_ts)):
        return pass_iso
    waves_dir = layout.path("waves_dir")
    has_waves = waves_dir.is_dir() and any(waves_dir.glob("*.json"))
    if has_waves and stage3_ts is not None:
        return datetime.fromtimestamp(stage3_ts, tz=timezone.utc).isoformat()
    updated = state_doc.get("updated_at")
    if isinstance(updated, (int, float)):
        return datetime.fromtimestamp(float(updated), tz=timezone.utc).isoformat()
    if isinstance(updated, str) and updated:
        return updated
    return _now()


def _writing_right(path: Path, schema: str) -> str:
    """``_OWN`` for an absent file or one carrying our schema, otherwise the reason this writer must not touch it."""
    if not path.is_file():
        return _ABSENT
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _UNPARSEABLE
    found = existing.get("schema_version") if isinstance(existing, dict) else None
    return _OWN if found == schema else _FOREIGN


def _line_count(path: Path) -> int:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def _waves(root: Path) -> dict[str, dict[str, Any]]:
    """Batch id to its declared wave, and page path to batch id, from the wave files the stage runner already wrote."""
    batches: dict[str, dict[str, Any]] = {}
    batch_of: dict[str, str] = {}
    waves_dir = layout_for(root).path("waves_dir")
    if not waves_dir.is_dir():
        return {"batches": batches, "batch_of": batch_of}
    for wave_file in sorted(waves_dir.glob("*.json")):
        try:
            batch = json.loads(wave_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(batch, dict) or not isinstance(batch.get("batch_id"), str):
            continue
        batch_id = batch["batch_id"]
        pages = [
            str(node["path"]) for node in batch.get("pages") or [] if isinstance(node, Mapping) and node.get("path")
        ]
        batches[batch_id] = {
            "wave": batch.get("wave") if isinstance(batch.get("wave"), int) else None,
            "wave_name": batch.get("wave_name") if isinstance(batch.get("wave_name"), str) else None,
            "pages": pages,
        }
        for page in pages:
            batch_of[page] = batch_id
    return {"batches": batches, "batch_of": batch_of}


def _lineage(root: Path) -> dict[str, Any]:
    record = read_state_json(layout_for(root).path("page_lineage"), "page_lineage")
    pages = record.get("pages") if isinstance(record, dict) else None
    return pages if isinstance(pages, dict) else {}


def _planned_pages(root: Path) -> dict[str, Mapping[str, Any]]:
    """Every planned page, keyed by workspace-relative path.

    Taken from the tree preview rather than from a directory scan, because a page is **planned before it is authored**:
    at the waves call site none of them exist yet, and a scan reported an empty checkpoint for a run that has a perfectly
    good plan. Callers test ``(root / rel).is_file()`` to tell planned from authored.
    """
    return {str(node["path"]): node for node in _nodes(root)}


def _freshness(root: Path) -> tuple[dict[str, str], list[str]] | None:
    """Per-page freshness from the impact check, or None when there is no verified baseline to compare against."""
    report = impacted_pages(root)
    if report.get("impact") == "NO_BASELINE":
        return None
    status: dict[str, str] = {str(page): FRESH for page in report.get("unaffected") or []}
    stale = sorted(str(page) for page in report.get("pages") or {})
    for page in stale:
        status[page] = STALE
    return status, stale


def write_checkpoint(workspace_root: Path | str) -> dict[str, Any]:
    """Recompute ``checkpoint.json`` from the wave files and the page digests."""
    root = Path(workspace_root).resolve()
    target = layout_for(root).path("checkpoint")
    verdict = _writing_right(target, CHECKPOINT_SCHEMA)
    if verdict in {_FOREIGN, _UNPARSEABLE}:
        return {"written": False, "diagnostic": verdict, "artifact_count": 0, "batch_count": 0}

    pages = _planned_pages(root)
    lineage = _lineage(root)
    wave_state = _waves(root)
    batch_of: Mapping[str, str] = wave_state["batch_of"]

    artifacts: dict[str, dict[str, Any]] = {}
    for rel in sorted(pages):
        target_page = root / rel
        present = target_page.is_file()
        recorded = lineage.get(rel)
        digest = file_digest(target_page) if present else None
        recorded_digest = recorded.get("digest") if isinstance(recorded, Mapping) else None
        if not present:
            # Planned but not authored yet: the state the Console shows through all of Stage 3.
            state = PLANNED
        elif recorded_digest is None:
            state = UNVERIFIED
        elif recorded_digest == digest:
            state = "VERIFIED"
        else:
            state = "CHANGED"
        artifacts[rel] = {
            "path": rel,
            "batch_id": batch_of.get(rel),
            "state": state,
            "lines": _line_count(target_page) if present else None,
            "sha256_prefix": digest[:SHA256_PREFIX] if digest else None,
        }

    batches: dict[str, dict[str, Any]] = {}
    for batch_id, batch in wave_state["batches"].items():
        states = [artifacts[page]["state"] for page in batch["pages"] if page in artifacts]
        batches[batch_id] = {
            "wave": batch["wave"],
            "wave_name": batch["wave_name"],
            # DONE only when every page it names is on disk and unchanged since it was verified.
            "state": "DONE" if states and all(state == "VERIFIED" for state in states) else "OPEN",
        }

    record = {"schema_version": CHECKPOINT_SCHEMA, "updated_at": _projection_timestamp(root), "artifacts": artifacts, "batches": batches}
    atomic_write(target, json.dumps(record, indent=2, ensure_ascii=False))
    return {"written": True, "diagnostic": None, "artifact_count": len(artifacts), "batch_count": len(batches)}


def _graph_documents(
    root: Path,
    pages: Mapping[str, Mapping[str, Any]],
    lineage: Mapping[str, Any],
    measured: tuple[dict[str, str], list[str]] | None,
    status_of: Mapping[str, str],
) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]]]:
    """The graph's ``documents`` map, and clause ids inverted to the pages that carry them."""
    documents: dict[str, dict[str, Any]] = {}
    requirement_pages: dict[str, list[str]] = {}
    for rel in sorted(pages):
        recorded = lineage.get(rel)
        present = (root / rel).is_file()
        record: dict[str, Any] = {
            "path": rel,
            "owner": pages[rel].get("owner") if isinstance(pages[rel].get("owner"), str) else None,
            "kind": "page",
            # A planned page that has not been authored is not a document yet; the reader validates the path, so
            # claiming PRESENT for a file that does not exist would put a dead node in the graph.
            "status": "PRESENT" if present else "PLANNED",
            "authoring_state": "AUTHORED" if isinstance(recorded, Mapping) else "NOT_VERIFIED",
        }
        # Omitted entirely with no baseline rather than claiming FRESH; the reader tolerates the absence.
        if measured is not None:
            record["freshness_status"] = status_of.get(rel, UNVERIFIED) if present else UNVERIFIED
        documents[rel] = {key: value for key, value in record.items() if value is not None}
        carried = recorded.get("clauses") if isinstance(recorded, Mapping) else None
        for clause_id in sorted(carried or {}):
            requirement_pages.setdefault(str(clause_id), []).append(rel)
    return documents, requirement_pages


def write_traceability_graph(workspace_root: Path | str) -> dict[str, Any]:
    """Recompute ``traceability-graph.json``: page lineage inverted to clause to pages, with measured freshness."""
    root = Path(workspace_root).resolve()
    target = layout_for(root).path("traceability_graph")
    verdict = _writing_right(target, GRAPH_SCHEMA)
    if verdict in {_FOREIGN, _UNPARSEABLE}:
        return {"written": False, "diagnostic": verdict, "document_count": 0, "requirement_count": 0}

    pages = _planned_pages(root)
    lineage = _lineage(root)
    measured = _freshness(root)
    status_of = measured[0] if measured else {}
    clause_summary = {
        str(c["clause_id"]): c.get("summary") for c in _clauses(root) if isinstance(c.get("summary"), str)
    }
    documents, requirement_pages = _graph_documents(root, pages, lineage, measured, status_of)
    requirements = {
        clause_id: {
            "id": clause_id,
            "summary": clause_summary.get(clause_id),
            "is_modified": False,
            "documents": sorted(pages_of),
        }
        for clause_id, pages_of in sorted(requirement_pages.items())
    }
    stale_ids = measured[1] if measured else []
    graph = {
        "schema_version": GRAPH_SCHEMA,
        "updated_at": _projection_timestamp(root),
        "requirements": requirements,
        "documents": documents,
        "stale_document_ids": stale_ids,
        "stale_document_count": len(stale_ids),
    }
    atomic_write(target, json.dumps(graph, indent=2, ensure_ascii=False))
    return {
        "written": True,
        "diagnostic": None,
        "document_count": len(documents),
        "requirement_count": len(requirements),
    }


def project_display_artifacts(workspace_root: Path | str) -> dict[str, Any]:
    """Write both projections. One being skipped never stops the other or the stage."""
    checkpoint = write_checkpoint(workspace_root)
    graph = write_traceability_graph(workspace_root)
    return {
        "checkpoint": checkpoint,
        "traceability_graph": graph,
        "diagnostics": [d for d in (checkpoint["diagnostic"], graph["diagnostic"]) if d],
    }


__all__ = [
    "CHECKPOINT_SCHEMA",
    "GRAPH_SCHEMA",
    "project_display_artifacts",
    "write_checkpoint",
    "write_traceability_graph",
]
