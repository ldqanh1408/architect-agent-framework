"""Stage 4 recomputation after a change: the change ledger, the guard before signing, and receipt supersession (M7-01).

A change is recorded when the impacted work is reopened and closed when a new receipt is signed. Until then a
finalize is refused with ``ERR-CHANGE-RECOMPUTE-REQUIRED``. A receipt that a newer one replaces is kept, marked superseded.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.kernel.atomic_commit import atomic_write, write_receipt_file
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.run_identity import RunJournal
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SecurityError, TamperError
from architect_framework.domain.identity import canonical_json

CHANGE_SCHEMA = "aaf-change-ledger/v1"
SUPERSEDED_SCHEMA = "aaf-superseded-receipt/v1"
RECOMPUTE_REQUIRED = "ERR-CHANGE-RECOMPUTE-REQUIRED"


def changes(workspace_root: Path | str) -> list[dict[str, Any]]:
    record = read_state_json(layout_for(workspace_root).path("change_ledger"), "change_ledger") or {}
    return list(record.get("changes") or [])


def open_change(workspace_root: Path | str) -> dict[str, Any] | None:
    return next((c for c in reversed(changes(workspace_root)) if c.get("status") == "OPEN"), None)


def _write(root: Path, entries: list[dict[str, Any]]) -> None:
    record = {"schema_version": CHANGE_SCHEMA, "changes": entries}
    atomic_write(layout_for(root).path("change_ledger"), json.dumps(record, indent=2))


def record_change(
    workspace_root: Path | str, drift: Mapping[str, Any], impact: Mapping[str, Any], reopened: list[str]
) -> dict[str, Any]:
    """Open a change (digests before and after, impacted ids) and append the same line to the event trail."""
    root = Path(workspace_root).resolve()
    entries = changes(root)
    entry = {
        "change_id": f"chg-{len(entries) + 1:04d}",
        "status": "OPEN",
        "detected_at": datetime.now(timezone.utc).isoformat(),
        "changed": list(drift["changed"]),
        "added": list(drift["added"]),
        "removed": list(drift["removed"]),
        "obligations": list(impact["obligations"]),
        "pages": list(impact["pages"]),
        "tasks": list(impact["tasks"]),
        "unmapped": list(impact["unmapped"]),
        "reopened": list(reopened),
    }
    _write(root, [*entries, entry])
    state = read_state_json(layout_for(root).path("pipeline_state"), "pipeline_state") or {}
    run_id = state.get("run_id") or ""
    RunJournal.for_workspace(root).append(
        "source_change", run_id, schema_version="aaf-run-event/v1", timestamp=entry["detected_at"], **entry
    )
    return entry


def _needs_critic_review(root: Path, open_entry: Mapping[str, Any] | None) -> list[str]:
    """Return reopened pages that still lack a passing critic verdict covering current pages (S08.6)."""
    layout = layout_for(root)
    repair = read_state_json(layout.path("repair_state"), "repair_state") or {}
    reopened = list(open_entry.get("reopened") or []) if open_entry else []
    if not reopened and repair.get("reopened"):
        reopened = list(repair.get("reopened") or [])
    if not reopened:
        return []
    from architect_framework.application.stages.repair_impact import digest_text, page_digests  # noqa: PLC0415

    critic_doc = read_state_json(layout.path("critic_lineage"), "critic_lineage") or {}
    attempts = [a for a in (critic_doc.get("attempts") or []) if isinstance(a, Mapping)]
    if not attempts:
        return reopened
    last = attempts[-1]
    if last.get("verdict") != "PASS" or last.get("pages_digest") != digest_text(canonical_json(page_digests(root))):
        return reopened
    return []


def assert_recomputed(workspace_root: Path | str) -> None:
    """Refuse to sign while a source changed, reopened pages are unauthored, or reopened pages lack re-review (S08.6)."""
    from architect_framework.application.change import drift as source_drift  # noqa: PLC0415
    from architect_framework.application.stages.repair_impact import pending_pages  # noqa: PLC0415

    root = Path(workspace_root).resolve()
    if source_drift.detect_drift(root)["status"] == "DRIFT":
        raise PipelineError(
            RECOMPUTE_REQUIRED,
            "A source changed since the run was verified and the change was not reopened; no receipt was signed.",
        )
    waiting = pending_pages(root)
    if waiting:
        raise PipelineError(
            RECOMPUTE_REQUIRED, f"Reopened pages were not authored again: {waiting}; no receipt was signed."
        )
    unreviewed = _needs_critic_review(root, open_change(root))
    if unreviewed:
        raise PipelineError(
            RECOMPUTE_REQUIRED, f"Reopened pages were not reviewed again: {unreviewed}; no receipt was signed."
        )


def close_change(workspace_root: Path | str, receipt_id: str) -> None:
    """Mark the open change recomputed by the receipt that now covers it."""
    root = Path(workspace_root).resolve()
    entries = changes(root)
    if any(e.get("status") == "OPEN" for e in entries):
        closed = [
            {**e, "status": "RECOMPUTED", "receipt_id": receipt_id} if e.get("status") == "OPEN" else e for e in entries
        ]
        _write(root, closed)


def supersede_receipt(workspace_root: Path | str, new_receipt_id: str) -> None:
    """Keep the receipt a new one replaces, beside the others, marked superseded (never deleted, never edited in place)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    old = read_state_json(layout.path("completion_receipt"), "receipt")
    if old is None or old.get("receipt_id") == new_receipt_id:
        return
    kept = {
        "schema_version": SUPERSEDED_SCHEMA,
        "status": "SUPERSEDED",
        "superseded_by": new_receipt_id,
        "superseded_at": datetime.now(timezone.utc).isoformat(),
        "receipt": old,
    }
    write_receipt_file(root, f"{old['receipt_id']}.json", kept)


def _safe_receipt_id(receipt_id: str) -> str:
    if not receipt_id or "/" in receipt_id or "\\" in receipt_id or ".." in receipt_id or "\x00" in receipt_id:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe receipt_id: {receipt_id!r}")
    return receipt_id


def _load_receipt_target(root: Path, receipt_id: str) -> tuple[dict[str, Any] | None, bool, str | None, dict[str, Any] | None]:
    """Read a receipt by exact id from ``receipts_dir`` or ``completion_receipt`` without writing (S08.6)."""
    from architect_framework.application.stages.stage4_receipt import _tampered  # noqa: PLC0415

    layout = layout_for(root)
    kept_path = PathGuard.assert_within_root(layout.path("receipts_dir") / f"{receipt_id}.json", root)
    active = read_state_json(layout.path("completion_receipt"), "receipt")
    active_id = str(active.get("receipt_id") or "") or None if active else None
    if kept_path.is_file() and not kept_path.is_symlink():
        try:
            loaded = json.loads(kept_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return None, False, None, _tampered("INVALID", ["completion_receipt"], f"receipt JSON malformed: {type(exc).__name__}")
        if not isinstance(loaded, dict):
            return None, False, None, _tampered("INVALID", ["completion_receipt"], "receipt must be a JSON object")
        if loaded.get("schema_version") == SUPERSEDED_SCHEMA and isinstance(loaded.get("receipt"), dict):
            sup_by = str(loaded.get("superseded_by") or active_id or "") or None
            return dict(loaded["receipt"]), True, sup_by, None
        sup = bool(active_id and active_id != loaded.get("receipt_id"))
        return loaded, sup, (active_id if sup else None), None
    if active is not None and active_id == receipt_id:
        return active, False, None, None
    return None, False, None, {"status": "MISSING", "verdict": "NO_RECEIPT", "reason": f"completion receipt {receipt_id!r} is missing or unsafe"}


def _ledger_changed_paths(root: Path, superseded_by: str | None) -> set[str]:
    paths: set[str] = set()
    for entry in changes(root):
        if entry.get("status") == "OPEN" or (superseded_by and entry.get("receipt_id") == superseded_by):
            for key in ("changed", "added", "removed"):
                for item in entry.get(key) or ():
                    if isinstance(item, Mapping) and item.get("path"):
                        paths.add(str(item["path"]))
            paths.update(str(p) for p in entry.get("reopened") or () if isinstance(p, str) and p)
    return paths


def verify_receipt(
    workspace_root: Path | str,
    *,
    receipt_id: str | None = None,
    contracts_repo: Any | None = None,
    key_provider: Any | None = None,
    harness_id: str | None = None,
) -> dict[str, Any]:
    """Verify the active or a superseded receipt offline without writing anything to disk (S08.3, S08.6)."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    if not layout.aaf_dir.is_dir():
        return {"status": "MISSING", "verdict": "NO_RECEIPT", "reason": "this folder has no run: the control folder is missing"}
    from architect_framework.application.kernel.state_seal import verify_receipt_ed25519  # noqa: PLC0415
    from architect_framework.application.run_key_store import RunKeyStore  # noqa: PLC0415
    from architect_framework.application.stages import stage4_receipt  # noqa: PLC0415
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService  # noqa: PLC0415

    if receipt_id is None:
        svc = Stage4VerificationService(root, contracts_repo=contracts_repo, key_provider=key_provider, harness_id=harness_id)
        return svc.verify_completion_receipt()
    _safe_receipt_id(receipt_id)
    data, superseded, superseded_by, problem = _load_receipt_target(root, receipt_id)
    if problem is not None or data is None:
        return problem or {"status": "MISSING", "verdict": "NO_RECEIPT", "reason": "completion receipt is missing"}
    schema_bad = stage4_receipt._schema_tampered_fields(data)
    if schema_bad:
        return stage4_receipt._tampered("INVALID", schema_bad, f"receipt failed schema validation on {', '.join(schema_bad)}")
    svc = Stage4VerificationService(root, contracts_repo=contracts_repo, key_provider=key_provider, harness_id=harness_id)
    canonical = canonical_json({k: v for k, v in data.items() if k != "hmac_signature"})
    if data["signature_kind"] == "ed25519":
        store = RunKeyStore(root)
        trust_root = store.trust_root()
        if not trust_root.exists():
            return {"status": "UNVERIFIABLE_KEY_UNAVAILABLE", "verdict": "UNVERIFIABLE_KEY_UNAVAILABLE", "reason": "the workspace trust-root key store is not available"}
        try:
            verify_receipt_ed25519(trust_root, store.public_dir, canonical, data["hmac_signature"])
        except TamperError:
            return stage4_receipt._tampered("INVALID_SIGNATURE", stage4_receipt._tampered_fields(svc, data), "receipt signature does not cover the current receipt fields")
    else:
        if not svc._key_was_active_at_construction:
            return {"status": "UNVERIFIABLE_KEY_UNAVAILABLE", "verdict": "UNVERIFIABLE_KEY_UNAVAILABLE", "reason": "the ephemeral signing key is not available in this process"}
        try:
            svc.key_provider.verify(canonical, data["hmac_signature"])
        except (TamperError, TypeError):
            return stage4_receipt._tampered("INVALID_SIGNATURE", stage4_receipt._tampered_fields(svc, data), "receipt signature does not cover the current receipt fields")
    ledger_paths = _ledger_changed_paths(root, superseded_by)
    verdict = stage4_receipt._receipt_staleness(svc, data)
    if verdict is not None:
        if verdict.get("verdict") != "STALE":
            return verdict
        merged_paths = sorted(set(verdict.get("changed_paths") or ()) | ledger_paths)
        return {**verdict, "receipt_id": data.get("receipt_id"), **({"superseded_by": superseded_by} if superseded_by else {}), "changed_paths": merged_paths}
    if superseded:
        paths = sorted(ledger_paths) or [layout.rel("completion_receipt")]
        return stage4_receipt._stale(f"receipt {data.get('receipt_id')} was superseded by {superseded_by or 'a newer receipt'}", ["superseded"], paths, receipt_id=data.get("receipt_id"), superseded_by=superseded_by)
    return {
        "status": "VERIFIED", "verdict": "VERIFIED", "receipt_id": data.get("receipt_id"), "run_id": data.get("run_id"),
        "attestation_level": data.get("attestation_level"), "verified_pages": data.get("verified_pages"),
        "signature_kind": data.get("signature_kind"), "signature_scope": "all_receipt_fields",
        "catalog_digest": data.get("catalog_digest"), "decision_rail": data.get("decision_rail"), "approval": data.get("approval"),
    }


__all__ = [
    "assert_recomputed",
    "changes",
    "close_change",
    "open_change",
    "record_change",
    "supersede_receipt",
    "verify_receipt",
]
