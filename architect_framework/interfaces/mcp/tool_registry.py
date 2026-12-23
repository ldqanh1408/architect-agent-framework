"""MCP tool metadata and signature-derived input schemas (SPEC_17 A-07)."""

from __future__ import annotations

import inspect
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.workspace_layout import layout_for

GUARDED_WRITE_CAPABILITY = "guarded_write"

TOOL_SPECS: dict[str, dict[str, Any]] = {
    "architect_run_start": {
        "capability": "run_control",
        "description": "Leader - acquire the run lock, recover any pending atomic-commit journal and take the first dispatch step for a goal/profile/sources. Run state is server-owned.",
        "params": {
            "goal": "Run goal.",
            "profile": "Run profile.",
            "sources": "Optional source paths for the run.",
            "idempotency_key": "Optional idempotency key; retries with the same payload return the first result, different payload raises ERR-IDEMPOTENCY-CONFLICT.",
        },
    },
    "architect_run_step": {
        "capability": "run_control",
        "description": "Leader - take the next step from the current run state; harness selects a declared harness descriptor for dispatch and stage_output carries the completed stage result.",
        "params": {
            "harness": "Declared harness id; the detected harness is used when omitted.",
            "stage_output": "Completed stage result envelope from a host worker.",
            "rerun": "Force re-execution of the current stage instead of returning a cached no-op result.",
            "idempotency_key": "Optional idempotency key; retries with the same payload return the first result, different payload raises ERR-IDEMPOTENCY-CONFLICT.",
        },
    },
    "architect_job_complete": {
        "capability": GUARDED_WRITE_CAPABILITY,
        "description": "Worker/subagent - hand in a job's pages and/or payload. Writes pass PathGuard containment, write-scope and (when supplied) single-use lease-token verification, then commit atomically under an idempotency key. Never accepts or publishes documents.",
        "params": {
            "job_id": "Logical job id; only its on-disk filename form is sanitized.",
            "agent_id": "Calling agent identity.",
            "payload": "Optional job payload persisted under the run jobs directory.",
            "pages": "Map of workspace-relative page path to exact page content.",
            "lease_token": "Signed attempt lease; verified before any write.",
            "idempotency_key": "Commit idempotency key; defaults to job_complete with the job id appended.",
        },
    },
    "architect_ask_user": {
        "capability": "run_control",
        "description": "Leader/user - record the person's structured answer to an open interaction request. Name the request_id the step returned and the option the person chose; free text is never an approval, and text goes only with a clarification or with the reject option of an approval. The same answer sent again with the same idempotency_key returns the first decision.",
        "params": {
            "option_id": "The one option the person chose.",
            "option_ids": "The options the person chose when the request allows several.",
            "text": "The person's words, only for a clarification or for the reject option of an approval.",
            "idempotency_key": "Optional idempotency key; retries with the same answer return the first decision, different payload raises ERR-IDEMPOTENCY-CONFLICT.",
        },
    },
    "architect_run_finalize": {
        "capability": "review_evidence",
        "description": "Leader - recompute live Stage 4 evidence and sign a completion receipt only when every gate passes; transitions to FINALIZED_DONE only after the receipt is created. Markdown status is informational.",
        "params": {
            "idempotency_key": "Optional idempotency key; retries on the same run/pages return the first receipt, different payload raises ERR-IDEMPOTENCY-CONFLICT.",
        },
    },
    "architect_runs_observe": {
        "capability": "read",
        "description": "Read the current run state, version, leaf-frame count and origin-ledger size; starts no work.",
        "params": {},
    },
    "architect_runs_control": {
        "capability": "run_control",
        "description": "Leader - stop/abort (revoke all leases, block further commits), resume (validate signing key and state seal), repair (rebuild damaged runtime state), reopen (author again the pages a change or critic finding impacts), detect (sources changed since the run read them), impact (obligations, pages and tasks a source change touches), reopen_change (refresh the evidence and reopen only those pages), or archive_legacy (copy .aaf to .aaf-legacy-v4). Unknown actions fail closed with ERR-CONTROL-ACTION-UNKNOWN.",
        "params": {
            "action": "One of stop, abort, resume, repair, reopen, detect, impact, reopen_change, archive_legacy.",
            "idempotency_key": "Optional idempotency key; retries with the same action return the first result, different action raises ERR-IDEMPOTENCY-CONFLICT.",
        },
    },
    "architect_capabilities": {
        "capability": "read",
        "description": "Read the protocol version, stages, JEV rails, contract-derived attestation ceiling and the real exposed tool count.",
        "params": {},
    },
    "architect_harness_probe": {
        "capability": "read",
        "description": "Probe a declared harness descriptor (or the detected harness) and report dispatch strategy, conformance, max parallelism, MCP install mode, session-log attestation and hook support; unknown harnesses are reported honestly.",
        "params": {
            "harness": "Declared harness id; the detected harness is used when omitted.",
        },
    },
    "architect_doctor": {
        "capability": "read",
        "description": "Run read-only diagnostics - validate every indexed contract, audit leaf-frame integrity and scan the workspace for secrets.",
        "params": {},
    },
    "architect_skill": {
        "capability": "read",
        "description": "List the enumerable leaf frames, or inspect one skill_id from the frame catalog; metadata only, never payload execution or acceptance.",
        "params": {
            "action": "list or inspect.",
            "skill_id": "Skill id to inspect when action=inspect.",
        },
    },
}


def _annotation_schema(annotation: Any) -> dict[str, Any]:
    text = str(annotation).replace(" ", "")
    if text in {"str", "Optional[str]", "str|None"}:
        return {"type": "string"}
    if text in {"int", "Optional[int]", "int|None"}:
        return {"type": "integer"}
    if text in {"bool", "Optional[bool]", "bool|None"}:
        return {"type": "boolean"}
    for prefix in ("list[", "Optional[list[", "Sequence[", "Optional[Sequence["):
        if text.startswith(prefix):
            inner = text[text.index("[") + 1 : text.rindex("]")]
            if inner in {"str", "Optional[str]"}:
                return {"type": "array", "items": {"type": "string"}}
            return {"type": "array"}
    if text.startswith("Mapping[") or text.startswith("Optional[Mapping["):
        if "|str|" in text or text.endswith("|str"):
            return {"type": ["object", "string"]}
        return {"type": "object"}
    if text == "object":
        return {"type": "object"}
    return {}


def build_input_schema(method: Any, param_descriptions: Mapping[str, str]) -> dict[str, Any]:
    signature = inspect.signature(method)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in signature.parameters.values():
        if param.name == "self":
            continue
        prop = _annotation_schema(param.annotation)
        if param.default is not inspect.Parameter.empty and param.default is not None:
            prop["default"] = param.default
        if param.name in param_descriptions:
            prop["description"] = param_descriptions[param.name]
        if param.default is inspect.Parameter.empty:
            required.append(param.name)
        properties[param.name] = prop
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def build_tool_table(server_cls: type[Any], preferred_order: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Build the single MCP tool table from live ``architect_*`` methods on ``server_cls``."""
    discovered = {
        name: getattr(server_cls, name)
        for name in dir(server_cls)
        if name.startswith("architect_") and callable(getattr(server_cls, name))
    }
    preferred = tuple(preferred_order)
    ordered_names = [name for name in preferred if name in discovered] + sorted(
        name for name in discovered if name not in preferred
    )
    table: dict[str, dict[str, Any]] = {}
    for name in ordered_names:
        method = discovered[name]
        spec = TOOL_SPECS.get(name, {})
        capability = getattr(method, "mcp_capability", None) or spec.get("capability") or "read"
        doc_first = (inspect.getdoc(method) or "").splitlines()[0].strip() if inspect.getdoc(method) else ""
        description = (
            getattr(method, "mcp_description", None)
            or spec.get("description")
            or doc_first
            or f"Architect MCP tool {name}"
        )
        param_descriptions = dict(getattr(method, "mcp_param_descriptions", None) or spec.get("params") or {})
        if name == "architect_job_complete" and "payload" in param_descriptions:
            param_descriptions["payload"] = f"Optional job payload persisted under {layout_for(Path('.')).rel('jobs_dir')}/."
        table[name] = {
            "name": name,
            "capability": str(capability),
            "description": str(description),
            "input_schema": build_input_schema(method, param_descriptions),
        }
    return table
