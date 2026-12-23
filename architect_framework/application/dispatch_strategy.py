"""How a host is handed a wave of worker jobs, read from its harness descriptor (task M4-04, CODE-04).

``contracts/harnesses/<host>.yml`` ``dispatch_strategy`` names the tool, the call shape (``per_job``: one call per
job; ``one_call``: one script call carrying every job), the argument templates and ``max_parallel``. The strategy is
chosen by that shape; no host name, tool name or prompt is written here. ``run_scripted`` drives a plan against a
recording stand-in for the host, so both hosts are testable with no process or network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.ports import HarnessRegistryPort
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.ports.harness_port import DispatchPlan

_JOBS = "{jobs}"
SUBAGENT_DISPATCH_KINDS: frozenset[str] = frozenset({"native_parallel", "script_parallel"})
VALID_MARKER_KINDS: frozenset[str] = frozenset({"env", "hook_field", "plugin_agent_identity", "none"})
ERR_HARNESS_NO_SUBAGENTS = "ERR-HARNESS-NO-SUBAGENTS"
_MAX_POINTER_PROMPT_CHARS = 520


def _fill(value: Any, fields: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        if value == _JOBS:
            return fields["jobs"]
        for key, text in fields.items():
            value = value.replace("{" + key + "}", str(text)) if key != "jobs" else value
        return value
    if isinstance(value, Mapping):
        return {k: _fill(v, fields) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, fields) for v in value]
    return value


def subagents_config(descriptor: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the validated S05.7 ``subagents`` block from ``descriptor``, or None when absent/invalid."""
    raw = descriptor.get("subagents")
    if not isinstance(raw, Mapping):
        return None
    dispatch = raw.get("dispatch")
    named_agents = raw.get("named_agents")
    marker = raw.get("marker")
    limit = raw.get("max_parallel")
    if dispatch not in SUBAGENT_DISPATCH_KINDS:
        return None
    if not isinstance(named_agents, bool):
        return None
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        return None
    if not isinstance(marker, Mapping):
        return None
    marker_kind = marker.get("kind")
    if marker_kind not in VALID_MARKER_KINDS:
        return None
    marker_name = marker.get("name")
    if marker_kind != "none" and (not isinstance(marker_name, str) or not marker_name.strip()):
        return None
    return {
        "dispatch": str(dispatch),
        "named_agents": named_agents,
        "marker": {"kind": str(marker_kind), **({"name": str(marker_name).strip()} if marker_kind != "none" else {})},
        "max_parallel": limit,
    }


def has_subagents(descriptor: Mapping[str, Any]) -> bool:
    """True iff ``descriptor`` declares a complete S05.7 ``subagents`` block."""
    return subagents_config(descriptor) is not None


def require_subagents(harness_id: str, descriptor: Mapping[str, Any]) -> dict[str, Any]:
    """Fail closed with ``ERR-HARNESS-NO-SUBAGENTS`` when ``descriptor`` lacks ``subagents`` (S05.7 #4)."""
    cfg = subagents_config(descriptor)
    if cfg is None:
        raise SchemaError(
            ERR_HARNESS_NO_SUBAGENTS,
            f"harness {harness_id!r} cannot start helper agents (missing valid subagents block)",
            details={"harness": harness_id},
        )
    return cfg


def supported_subagent_tools(registry: HarnessRegistryPort | None = None) -> list[str]:
    """Return display names of supported tools from the support matrix descriptors that declare ``subagents``."""
    reg = registry or app_ports.get_harness_registry()
    supported: list[str] = []
    for hid in reg.ids():
        desc = reg.get(hid)
        if not has_subagents(desc):
            continue
        conformance = str((desc.get("dispatch_strategy") or {}).get("conformance") or "")
        if conformance in ("supported", "supported_unverified"):
            supported.append(str(desc.get("display_name") or hid))
    return supported


def no_subagents_user_view(workspace: Path | str, supported_tools: Sequence[str]) -> dict[str, Any]:
    """Plain ``user_view`` for ``ERR-HARNESS-NO-SUBAGENTS`` naming supported tools from the support matrix (S05.7 #4)."""
    tools_text = ", ".join(supported_tools) if supported_tools else "none configured"
    headline = f"This tool cannot start helper agents, so the architect cannot run here. Supported tools: {tools_text}."
    return {
        "headline": headline,
        "progress": "No files were changed in this folder.",
        "needs_you": None,
        "next": f"Open this project in a supported tool ({tools_text}) and start the run there. (code: {ERR_HARNESS_NO_SUBAGENTS})",
        "command": None,
        "files": [],
        "workspace": str(Path(workspace).resolve()),
    }


def agent_file_for(target_agent: str | None, *, plugin_root: Path | None = None) -> str | None:
    """Return ``agents/<target_agent>.md`` when ``target_agent`` matches a shipped plugin agent (SPEC_19 S19.3)."""
    if not isinstance(target_agent, str) or not target_agent.strip():
        return None
    name = target_agent.strip()
    if "/" in name or "\\" in name or ".." in name or "\x00" in name:
        return None
    root = plugin_root or Path(__file__).resolve().parents[2]
    candidate = root / "agents" / f"{name}.md"
    return f"agents/{name}.md" if candidate.is_file() else None


def _prepend_agent_file(prompt: str, agent_file: str) -> str:
    cleaned = agent_file.strip().replace("\\", "/")
    if cleaned in prompt and (prompt.find(cleaned) < prompt.find("job_file:") or "job_file:" not in prompt):
        result = prompt
    else:
        result = f"agent_file: {cleaned}; read the agent file first, then {prompt}"
    if len(result) > _MAX_POINTER_PROMPT_CHARS:
        raise SchemaError(
            "ERR-LIMIT-EXCEEDED",
            f"subagent_prompt is {len(result)} chars, exceeding max_subagent_prompt_chars ({_MAX_POINTER_PROMPT_CHARS})",
        )
    return result


def _prepare_jobs_for_descriptor(
    descriptor: Mapping[str, Any], jobs: Sequence[Mapping[str, str]]
) -> list[dict[str, str]]:
    """Apply S05.7 #2 agent routing: named agents where supported, else put agent_file first in the pointer brief."""
    cfg = subagents_config(descriptor)
    use_named = bool(cfg and cfg["named_agents"])
    prepared: list[dict[str, str]] = []
    for job in jobs:
        row = dict(job)
        target_agent = str(row.get("target_agent") or "").strip()
        agent_file = agent_file_for(target_agent) if target_agent else None
        if use_named and agent_file:
            row["agent"] = target_agent
        elif not use_named and agent_file and row.get("prompt"):
            row["prompt"] = _prepend_agent_file(str(row["prompt"]), agent_file)
        prepared.append(row)
    return prepared


class _PerJobCalls:
    """One host call per job (``Task``, ``spawn_agent``, a direct job completion)."""

    def args(self, d: Mapping[str, Any], jobs: Sequence[Mapping[str, str]]) -> dict[str, Any]:
        calls: list[dict[str, Any]] = []
        for j in jobs:
            rendered = _fill(d.get("call_args") or {}, {"label": j["label"], "prompt": j["prompt"], "agent": j.get("agent", "")})
            if isinstance(rendered, dict) and j.get("agent") and "subagent_type" in rendered:
                rendered["subagent_type"] = j["agent"]
            calls.append(rendered)
        return {"calls": calls}


class _OneScriptCall:
    """One call whose script fans the jobs out itself (the DSH ``workflow`` tool)."""

    def args(self, d: Mapping[str, Any], jobs: Sequence[Mapping[str, str]]) -> dict[str, Any]:
        rows = [
            _fill(d.get("job_args") or {}, {"label": j["label"], "prompt": j["prompt"], "agent": j.get("agent", "")})
            for j in jobs
        ]
        return _fill(d.get("call_args") or {}, {"jobs": rows})  # type: ignore[no-any-return]


_BY_SHAPE: dict[str, _PerJobCalls | _OneScriptCall] = {"per_job": _PerJobCalls(), "one_call": _OneScriptCall()}


def harness_descriptor(
    harness_id: str | None, workspace_root: Path | str | None = None, registry: HarnessRegistryPort | None = None
) -> tuple[str, dict[str, Any]]:
    """The harness to dispatch to (explicit, else detected from descriptors) and its descriptor."""
    registry = registry or app_ports.get_harness_registry()
    chosen = harness_id or registry.detect(workspace_root=workspace_root)
    return chosen, registry.get(chosen)


def max_parallel(descriptor: Mapping[str, Any]) -> int | None:
    """Return explicit concurrency limit, optional ``AAF_MAX_PARALLEL`` override, or ``None`` (host-managed / unbounded)."""
    import os  # noqa: PLC0415

    sub = descriptor.get("subagents") if isinstance(descriptor.get("subagents"), Mapping) else {}
    ds = descriptor.get("dispatch_strategy") if isinstance(descriptor.get("dispatch_strategy"), Mapping) else {}
    for candidate in (ds.get("max_parallel"), sub.get("max_parallel")):
        if candidate is None:
            continue
        if isinstance(candidate, bool) or not isinstance(candidate, int) or candidate < 1:
            raise SchemaError("ERR-INVALID-HARNESS", f"max_parallel must be a positive integer or null, got {candidate!r}")
    env_raw = str(os.environ.get("AAF_MAX_PARALLEL") or "").strip()
    if env_raw:
        if not env_raw.isdigit() or int(env_raw) < 1:
            raise SchemaError("ERR-INVALID-HARNESS", f"AAF_MAX_PARALLEL must be a positive integer, got {env_raw!r}")
        return int(env_raw)
    if "max_parallel" in sub:
        return int(sub["max_parallel"]) if sub["max_parallel"] is not None else None
    if "max_parallel" in ds:
        return int(ds["max_parallel"]) if ds["max_parallel"] is not None else None
    return 1 if ds.get("kind") == "direct" else None


def refuse_without_subagents(
    workspace_root: Path | str,
    active_harness_id: str | None,
    harness_registry: HarnessRegistryPort | None,
    blocked_result_fn: Callable[..., dict[str, Any]],
) -> dict[str, Any] | None:
    """S05.7 #4: refuse run_start when the active harness descriptor lacks a valid ``subagents`` block."""
    if not active_harness_id or harness_registry is None:
        return None
    descriptor = harness_registry.get(active_harness_id)
    if has_subagents(descriptor):
        return None
    supported = supported_subagent_tools(harness_registry)
    view = no_subagents_user_view(workspace_root, supported)
    return blocked_result_fn(
        reason=view["headline"],
        code=ERR_HARNESS_NO_SUBAGENTS,
        stage="stage0",
        selected_harness=active_harness_id,
        extra={"user_view": view, "supported_tools": supported},
    )


def render_dispatch(harness_id: str, descriptor: Mapping[str, Any], jobs: Sequence[Mapping[str, str]]) -> DispatchPlan:
    """The host calls for ``jobs`` (each ``{"job_id", "label", "prompt"}``) under the descriptor's strategy."""
    require_subagents(harness_id, descriptor)
    spec = descriptor.get("dispatch_strategy") or {}
    strategy = _BY_SHAPE.get(str(spec.get("call_shape")))
    if strategy is None:
        raise SchemaError(
            "ERR-INVALID-HARNESS", f"harness {harness_id!r} declares no known call_shape: {spec.get('call_shape')!r}"
        )
    prepared_jobs = _prepare_jobs_for_descriptor(descriptor, jobs)
    return DispatchPlan(
        harness_id=harness_id,
        strategy_kind=str(spec.get("kind", "unknown")),
        tool=str(spec.get("tool_name", "")),
        run_in_background=bool(spec.get("run_in_background", False)),
        max_parallel=max_parallel(descriptor),
        instruction=str(spec.get("instruction_summary", "")),
        args=strategy.args(spec, prepared_jobs),
        script=spec.get("script_template"),
    )


def render_dispatch_batches(
    harness_id: str, descriptor: Mapping[str, Any], jobs: Sequence[Mapping[str, str]]
) -> list[DispatchPlan]:
    """Split ``jobs`` into ``max_parallel``-sized batches when capped, or one full parallel batch when unbounded (S05.4)."""
    require_subagents(harness_id, descriptor)
    limit = max_parallel(descriptor)
    spec = descriptor.get("dispatch_strategy") or {}
    if _BY_SHAPE.get(str(spec.get("call_shape"))) is None:
        raise SchemaError(
            "ERR-INVALID-HARNESS", f"harness {harness_id!r} declares no known call_shape: {spec.get('call_shape')!r}"
        )
    if not jobs:
        return []
    if limit is None:
        return [render_dispatch(harness_id, descriptor, jobs)]
    return [render_dispatch(harness_id, descriptor, jobs[i : i + limit]) for i in range(0, len(jobs), limit)]


def run_scripted(plan: DispatchPlan, host_call: Callable[[str, dict[str, Any]], Any]) -> list[Any]:
    """Hand ``plan`` to a stand-in host: per-job calls in groups of ``max_parallel`` (or all at once if unbounded), a script call as one."""
    calls = plan.args.get("calls")
    if calls is None:
        return [host_call(plan.tool, dict(plan.args))]
    if plan.max_parallel is None:
        return [host_call(plan.tool, dict(call)) for call in calls]
    results: list[Any] = []
    for i in range(0, len(calls), plan.max_parallel):
        results.extend(host_call(plan.tool, dict(call)) for call in calls[i : i + plan.max_parallel])
    return results


def helper_agent_job_counts(jobs: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
    """Return ``(helper_jobs, total_jobs)`` for S05.7 #6 / S18.4 section 9."""
    total = len(jobs)
    helpers = sum(
        1
        for row in jobs
        if isinstance(row, Mapping)
        and str(row.get("agent") or "").strip()
        and str(row.get("dispatch") or "") in SUBAGENT_DISPATCH_KINDS
    )
    return helpers, total
