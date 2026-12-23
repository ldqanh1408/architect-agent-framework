"""Stage 1 canonical ledger: merges the parsed structure and anchored clauses into the signed ledger."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage1_anchors import (
    anchored_clauses as extract_clauses,
    fact_anchors,
    module_anchors,
    structural_clauses,
)
from architect_framework.application.stages.stage1_context import assign_units
from architect_framework.application.stages.stage1_units import SourceUnit


def _structural_facts(units: list[SourceUnit]) -> tuple[list[str], list[str], list[str], list[str]]:
    """Tables, endpoints, states and evidence tokens read from the parsed structure of ``units``."""
    tables: list[str] = []
    endpoints: list[str] = []
    states: list[str] = []
    tokens: list[str] = []
    for u in units:
        for item in u.structure:
            if item.get("undecided_reason"):
                continue
            kind, name = item["kind"], str(item["name"])
            if kind == "table":
                tables.append(name.lower())
            elif kind == "endpoint":
                endpoints.append(name)
            elif kind == "state_set":
                states.extend(str(m).lower() for m in item["members"])
            tokens.extend(item["tokens"])
    return tuple(list(dict.fromkeys(x)) for x in (tables, endpoints, states, tokens))  # type: ignore[return-value]


def _undecided(units: list[SourceUnit], unread: list[dict[str, str]]) -> list[dict[str, Any]]:
    """What structure could not decide, with anchors, for a later decision point; never guessed."""
    out: list[dict[str, Any]] = []
    for u in units:
        for item in u.structure:
            if item["undecided_reason"]:
                out.append(
                    {
                        "unit_id": u.unit_id,
                        "source_path": item["file"],
                        "kind": item["kind"],
                        "name": item["name"],
                        "line_start": item["line_start"],
                        "line_end": item["line_end"],
                        "sha256": item["sha256"],
                        "reason": item["undecided_reason"],
                    }
                )
    out.extend(
        {
            "unit_id": None,
            "source_path": r["source_path"],
            "kind": "unread",
            "name": r["source_path"],
            "line_start": 0,
            "line_end": 0,
            "sha256": "",
            "reason": r["reason"],
        }
        for r in unread
    )
    return out


def _merge_context(
    workspace_root: Path,
    ctx: str,
    source_units: list[SourceUnit],
    counter: int,
    acc: dict[str, Any],
) -> int:
    """Fold one bounded context into ``acc``; a context no source unit stands behind is reported, not invented."""
    ctx_units, reasons = assign_units(ctx, source_units)
    tables, endpoints, states, tokens = _structural_facts(ctx_units)
    facts = fact_anchors(ctx_units)
    anchors = module_anchors(workspace_root, ctx_units)
    if not anchors:
        acc["unanchored"].append({"kind": "module", "name": ctx, "reason": "no source unit stands behind the module"})
        return counter
    for t in tables:
        acc["tables"].append({"table_name": t, "context": ctx, "anchors": facts["table"][t]})
    acc["modules"][ctx] = {
        "anchors": anchors,
        "endpoint_anchors": {e: facts["endpoint"][e] for e in endpoints},
        "state_anchors": {st: facts["state"][st] for st in states},
        "context_slug": ctx,
        "module_code": f"MOD-{ctx.upper()}",
        "tables": tables,
        "endpoints": endpoints,
        "states": states,
        "evidence_tokens": tokens,
        "source_unit_ids": [u.unit_id for u in ctx_units[:10]],
        "unit_assignment_reasons": {uid: reasons[uid] for uid in [u.unit_id for u in ctx_units[:10]]},
    }
    found, counter = extract_clauses(
        workspace_root, ctx, ctx_units, counter, acc["unanchored"], exclusions=acc["exclusions"]
    )
    acc["clauses"].extend(found)
    structural, counter = structural_clauses(workspace_root, ctx, ctx_units, counter, acc["unanchored"])
    acc["clauses"].extend(structural)
    return counter


def merge_canonical_ledger(
    workspace_root: Path,
    ledger_file: Path,
    candidate_contexts: list[str],
    source_units: list[SourceUnit],
    unread: list[dict[str, str]],
) -> dict[str, Any]:
    """Merges extracted evidence into the canonical architecture ledger (.aaf/canonical-architecture-ledger.json)."""
    acc: dict[str, Any] = {"modules": {}, "clauses": [], "tables": [], "exclusions": [], "unanchored": []}
    counter = 1
    for ctx in candidate_contexts:
        counter = _merge_context(workspace_root, ctx, source_units, counter, acc)
    blocks_list = [
        {"block_id": u.unit_id, "content": u.content, "source": u.source_path}
        for u in source_units
        if u.unit_type in ("code_block", "ddl_code")
    ]
    ledger = {
        "schema_version": "aaf-canonical-ledger/v1",
        "merged_at": datetime.now(timezone.utc).isoformat(),
        # Do not synthesize a stack, database, tenancy model, or isolation mode.
        # These fields remain unknown until a source-backed extraction fills them.
        "tech_profile": {
            "code_lang": None,
            "wire_protocol": None,
            "primary_datastore": None,
            "partition_key": None,
        },
        "isolation_profile": {
            "isolation_mode": None,
            "primary_partition_key": None,
        },
        "modules": acc["modules"],
        "tables": acc["tables"],
        "code_blocks": blocks_list,
        "clauses": acc["clauses"],
        "normative_clauses": acc["clauses"],
        "exclusions": acc["exclusions"],
        "conflicts": [],
        "unanchored": acc["unanchored"],
        "undecided": _undecided(source_units, unread),
    }
    canonical_ledger = json.dumps(ledger, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    ledger_digest = hashlib.sha256(canonical_ledger.encode("utf-8")).hexdigest()
    ledger["ledger_sha256"] = ledger_digest
    ledger["ledger_signature"] = KeyProvider.get_run_key().sign(f"aaf-canonical-ledger/v1|{ledger_digest}")
    atomic_write(ledger_file, json.dumps(ledger, indent=2, ensure_ascii=False))
    return ledger


__all__ = ["merge_canonical_ledger"]
