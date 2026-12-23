"""Idempotency ledger for mutating MCP tools and CLI commands (SPEC_12 S12.1 #7).

Every mutating call accepts an explicit ``idempotency_key`` (or relies on its
natural key when omitted). Stored records live under ``receipts_dir`` via the
single writer ``atomic_commit.write_receipt_file`` so retries across calls or
process restarts return the first result without re-executing mutations, and
reusing a key with a different payload or operation fails closed with
``SecurityError("ERR-IDEMPOTENCY-CONFLICT", ...)``.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.atomic_commit import load_receipt, write_receipt_file
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SchemaError, SecurityError, StateCorruptError

IDEMPOTENCY_RECEIPT_SCHEMA = "aaf-idempotency-receipt/v1"


def normalize_idempotency_key(idempotency_key: Any) -> str | None:
    """Validate an optional ``idempotency_key``; None/empty means omitted, invalid values fail closed."""
    if idempotency_key is None or idempotency_key == "":
        return None
    if not isinstance(idempotency_key, str):
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "idempotency_key must be a string.")
    if not idempotency_key.strip():
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "idempotency_key must not be blank.")
    if "\x00" in idempotency_key:
        raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "idempotency_key must not contain null bytes.")
    return idempotency_key


def payload_digest(operation: str, payload: Mapping[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest over ``operation`` and canonical JSON ``payload``."""
    try:
        canonical = json.dumps(
            {"operation": operation, "payload": payload},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise SchemaError(
            "ERR-SCHEMA-VALIDATION-FAILED",
            f"Payload for {operation} is not JSON-serializable: {exc}",
        ) from exc
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def idempotency_filename(idempotency_key: str) -> str:
    """Return the receipt filename under ``receipts_dir`` for ``idempotency_key``."""
    digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:32]
    return f"idem-{digest}.json"


def _job_completion_receipt_exists(workspace_root: Path, idempotency_key: str) -> bool:
    digest16 = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
    path = layout_for(workspace_root).path("receipts_dir") / f"job-complete-{digest16}.json"
    if not path.exists() and not path.is_symlink():
        return False
    if path.is_symlink() or not path.is_file():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Idempotency receipt {path.name} is not a regular file.")
    data = read_state_json(path, "receipt")
    return isinstance(data, dict) and data.get("idempotency_key") == idempotency_key


def load_idempotency_record(workspace_root: Path | str, idempotency_key: str) -> dict[str, Any] | None:
    """Read a persisted idempotency receipt from ``receipts_dir``, failing closed on corruption."""
    root = Path(workspace_root).resolve()
    path = layout_for(root).path("receipts_dir") / idempotency_filename(idempotency_key)
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Idempotency receipt {path.name} is not a regular file.")
    data = read_state_json(path, "receipt")
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != IDEMPOTENCY_RECEIPT_SCHEMA
        or not isinstance(data.get("operation"), str)
        or not isinstance(data.get("idempotency_key"), str)
        or not isinstance(data.get("payload_digest"), str)
        or not isinstance(data.get("response"), Mapping)
    ):
        raise StateCorruptError(
            "ERR-STATE-CORRUPT",
            f"Idempotency receipt {path.name} is missing required fields.",
        )
    return data


def check_idempotency(
    workspace_root: Path | str,
    operation: str,
    payload: Mapping[str, Any],
    idempotency_key: Any,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """Validate ``idempotency_key`` and look up an existing committed response or conflict."""
    key = normalize_idempotency_key(idempotency_key)
    if key is None:
        return None, None, None
    root = Path(workspace_root).resolve()
    digest = payload_digest(operation, payload)
    saved = load_idempotency_record(root, key)
    if saved is not None:
        if (
            saved.get("idempotency_key") != key
            or saved.get("operation") != operation
            or saved.get("payload_digest") != digest
        ):
            raise SecurityError(
                "ERR-IDEMPOTENCY-CONFLICT",
                f"idempotency_key {key!r} already committed with a different operation or payload.",
            )
        return key, digest, copy.deepcopy(dict(saved["response"]))
    if _job_completion_receipt_exists(root, key) or load_receipt(root, key) is not None:
        raise SecurityError(
            "ERR-IDEMPOTENCY-CONFLICT",
            f"idempotency_key {key!r} already committed by a different operation.",
        )
    return key, digest, None


def record_idempotency(
    workspace_root: Path | str,
    operation: str,
    idempotency_key: str,
    digest: str,
    response: Mapping[str, Any],
) -> Path:
    """Persist an idempotency record via the single ``receipts_dir`` writer."""
    record = {
        "schema_version": IDEMPOTENCY_RECEIPT_SCHEMA,
        "operation": operation,
        "idempotency_key": idempotency_key,
        "payload_digest": digest,
        "response": copy.deepcopy(dict(response)),
    }
    written = write_receipt_file(workspace_root, idempotency_filename(idempotency_key), record)
    from architect_framework.application.stages.stage3_wave_recovery import (
        reconcile_idempotency_receipt_in_wave_baseline,
    )

    reconcile_idempotency_receipt_in_wave_baseline(workspace_root, written)
    return written


def run_idempotent(
    workspace_root: Path | str,
    operation: str,
    payload: Mapping[str, Any],
    idempotency_key: Any,
    fn: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Execute ``fn`` once per ``idempotency_key``; replay first result or raise ``ERR-IDEMPOTENCY-CONFLICT``."""
    key, digest, cached = check_idempotency(workspace_root, operation, payload, idempotency_key)
    if cached is not None:
        return cached
    result = fn()
    if key is not None and digest is not None:
        record_idempotency(workspace_root, operation, key, digest, result)
    return result


def _ask_user_payload(request_id: str, option_ids: Sequence[str], text: str | None) -> dict[str, Any]:
    raw: list[str] = []
    for item in option_ids:
        if isinstance(item, (list, tuple)):
            raw.extend(str(x) for x in item)
        elif item is not None:
            raw.append(str(item))
    norm_text = text.strip() if isinstance(text, str) and text.strip() else None
    return {"request_id": request_id, "option_ids": sorted(dict.fromkeys(raw)), "text": norm_text}


def run_ask_user_idempotent(
    tools: Any,
    request_id: str,
    option_ids: Sequence[str],
    text: str | None,
    idempotency_key: str | None,
    execute_fn: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Enforce S12.1 #7 replay/conflict for ``architect_ask_user`` while preserving S06.4 recovery."""
    key, digest, cached = check_idempotency(
        tools.workspace_root, "architect_ask_user", _ask_user_payload(request_id, option_ids, text), idempotency_key
    )
    if cached is not None:
        asked = tools.leader.interactions.get(request_id)
        if asked is not None and isinstance(cached.get("answer"), Mapping):
            from architect_framework.application.run_service_recovery import recover_awaiting_interaction_step

            tools._repair_plan_approval(asked, cached["answer"])
            if (
                tools.fsm.current_state == "STAGE2_AWAITING_TREE_APPROVAL"
                and list(cached["answer"].get("option_ids") or []) == ["approve"]
                and tools.leader.plan_approved()
            ):
                tools.leader.step({})
            elif tools.fsm.current_state == "STAGE0_AWAITING_CLARIFICATION" and hasattr(tools, "run_service"):
                recover_awaiting_interaction_step(tools.run_service, tools.active_harness_id)
        return {**cached, "replayed": True, "state": tools.fsm.current_state}
    result = execute_fn()
    if key is not None and digest is not None:
        record_idempotency(tools.workspace_root, "architect_ask_user", key, digest, result)
    return result


def _persisted_run_id(tools: Any) -> str:
    if tools.fsm.run_id:
        return str(tools.fsm.run_id)
    state_doc = read_state_json(tools.layout.path("pipeline_state"), "run_state")
    if isinstance(state_doc, Mapping) and state_doc.get("run_id"):
        return str(state_doc["run_id"])
    return ""


def run_finalize_idempotent(
    tools: Any, idempotency_key: str | None, execute_fn: Callable[[], dict[str, Any]]
) -> dict[str, Any]:
    """Enforce S12.1 #7 replay/conflict for ``architect_run_finalize`` keyed by run_id and authored pages."""
    from architect_framework.application.stages.repair_impact import page_digests

    payload = {"run_id": _persisted_run_id(tools), "pages": page_digests(tools.workspace_root)}
    return run_idempotent(tools.workspace_root, "architect_run_finalize", payload, idempotency_key, execute_fn)


__all__ = [
    "IDEMPOTENCY_RECEIPT_SCHEMA",
    "check_idempotency",
    "idempotency_filename",
    "load_idempotency_record",
    "normalize_idempotency_key",
    "payload_digest",
    "record_idempotency",
    "run_ask_user_idempotent",
    "run_finalize_idempotent",
    "run_idempotent",
]
