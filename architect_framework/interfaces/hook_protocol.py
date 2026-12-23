"""Unified hook decision entry for plugin hosts (Claude Code, Codex, and DeepSeek Harness).

Normalizes native host payloads into :class:`HookEvent`, evaluates shared policies
(``POL-RUN-STOPPED``, ``POL-JOB-SCOPE``, ``POL-RUN-GUARD``, ``POL-LEADER-NO-JOB``, ``POL-HOOK-UNJUDGEABLE``),
and serialises :class:`Decision` for Claude Code/Codex (exit 2 on deny) or DSH (exit 0 with JSON decision),
failing closed on unreadable write-class calls.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

EVENTS = ("session_start", "prompt_submit", "tool_pre", "subagent_start", "subagent_stop", "compact_pre", "stop", "observe")
_CLI = {"session-start": "session_start", "user-prompt-submit": "prompt_submit", "pre-tool-use": "tool_pre", "subagent-start": "subagent_start", "subagent-stop": "subagent_stop", "pre-compact": "compact_pre", "stop": "stop", "observe": "observe"}
_OBSERVED = ("subagent_start", "subagent_stop", "compact_pre", "stop", "observe")
_NATIVE_NAME = {"session_start": "SessionStart", "prompt_submit": "UserPromptSubmit", "tool_pre": "PreToolUse"}
HOOK_DECISION_BUDGET_S = 1.74  # p99 x 3 measured baseline (0.581 s); never above the 30 s hook timeout
BUDGET_ENV = "AAF_HOOK_BUDGET_S"  # a slower machine (or a loaded test run) may widen the budget, up to the 30 s hook timeout
HOOK_TIMEOUT_S = 30.0
_VALID_DECISIONS = ("allow", "deny", "none")
_PIPELINE_STATE_SCHEMA = "aaf-pipeline-state/v1"
MAX_CONTEXT_CHARS = 2000
JOB_COMPLETE = "architect_job_complete"
LOCK_WAIT_S = 5.0
LEGACY_WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "PowerShell", "apply_patch", "write_file", "edit_file", "shell", "exec_command", "local_shell", "pwsh", "bash", "sh", "write", "edit", "multiedit", "create_file", "replace_in_file", "notebookedit", "zsh", "cmd", "terminal"})
WRITE_AUTHORITY = "ArchitectMcpServer enforces PathGuard containment, role authorization, attempt-lease verification and idempotent atomic commit; this host hook is PARTIAL and grants no approval, lease or receipt authority."


class HookInputError(ValueError):
    """A payload or event name the hook cannot read (``ERR-HOOK-INPUT-INVALID``)."""


@dataclass(frozen=True)
class HookEvent:
    harness: str
    native_event: str | None
    event: str
    session_id: str | None
    agent_id: str | None
    parent_agent_id: str | None
    is_subagent: bool
    tool_name: str | None
    tool_input: Mapping[str, Any] | None
    cwd: str | None
    host_version: str | None
    provenance: str  # native | derived
    job_id: str | None = None
    detail: Mapping[str, str] = field(default_factory=dict)  # a few short scalars worth journalling (source, reason, trigger, agent_type)


@dataclass(frozen=True)
class Decision:
    decision: str  # allow | deny | none
    policy_id: str | None = None
    reason: str | None = None
    recovery: str | None = None
    context: str | None = None
    decision_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"decision": self.decision, "policy_id": self.policy_id, "reason": self.reason, "recovery": self.recovery, "context": self.context, "decision_id": self.decision_id}


@dataclass(frozen=True)
class Output:
    stdout: str
    stderr: str
    code: int


def plugin_root() -> Path:
    return Path(__file__).resolve().parents[2]


def cli_to_event(name: str) -> str:
    try:
        return _CLI[str(name or "").strip().lower()]
    except KeyError:
        raise HookInputError(f"unknown hook event {name!r}; the events are {', '.join(_CLI)}") from None


# -- descriptors -----------------------------------------------------------------------------------------------------
def _descriptor(harness: str, root: Path | None = None) -> dict[str, Any]:
    if not harness or not harness.replace("-", "").replace("_", "").isalnum():
        return {}
    try:
        import yaml
        document = yaml.safe_load(((root or plugin_root()) / "contracts" / "harnesses" / f"{harness}.yml").read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return document if isinstance(document, dict) else {}


def write_tools(harness: str, root: Path | None = None) -> frozenset[str]:
    """The descriptor's ``write_tools``; a harness that declares none keeps the shipped list of names."""
    names = _descriptor(harness, root).get("write_tools")
    return frozenset(n for n in names if isinstance(n, str)) if isinstance(names, list) and names else LEGACY_WRITE_TOOLS


def marker_kind(harness: str, root: Path | None = None) -> str:
    marker = (_descriptor(harness, root).get("subagents") or {}).get("marker") or {}
    kind = marker.get("kind") if isinstance(marker, dict) else None
    return str(kind) if kind in ("env", "hook_field", "plugin_agent_identity") else "none"


def _project_dir_vars(harness: str, root: Path | None = None) -> list[str]:
    names = _descriptor(harness, root).get("project_dir_env_vars")
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


# -- payload in ------------------------------------------------------------------------------------------------------
def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _detail(payload: Mapping[str, Any]) -> dict[str, str]:
    return {k: payload[k] for k in ("source", "reason", "trigger", "agent_type") if isinstance(payload.get(k), str) and payload[k]}


def _check_opt_str(mapping: Mapping[str, Any], key: str, *, non_empty: bool = False) -> None:
    if (val := mapping.get(key)) is not None and (not isinstance(val, str) or "\x00" in val or (non_empty and not val.strip())):
        raise HookInputError(f"field {key!r} must be a valid string")


def validate_harness_fields(harness: str, payload: Mapping[str, Any]) -> None:
    """Validate harness-specific native fields at the adapter boundary; raises HookInputError."""
    _check_opt_str(payload, "cwd", non_empty=True)
    for key in (("sessionId", "jobId") if harness == "dsh" else ("session_id", "agent_id", "job_id")):
        _check_opt_str(payload, key)
    if harness == "dsh" and (agent := payload.get("agent")) is not None:
        if not isinstance(agent, Mapping):
            raise HookInputError("field 'agent' must be a JSON object")
        _check_opt_str(agent, "id")
        depth = agent.get("delegationDepth")
        if depth is not None and (isinstance(depth, bool) or not isinstance(depth, int) or depth < 0):
            raise HookInputError("field 'agent.delegationDepth' must be a non-negative integer")


def raw_tool_input(payload: Mapping[str, Any]) -> Any:
    return payload.get("tool_input")


def raw_tool_name(payload: Mapping[str, Any]) -> Any:
    return payload.get("tool_name")


def extract_scope_call(payload: Mapping[str, Any]) -> tuple[str | None, Any, str | None, str | None]:
    """Validate and unwrap native fields of a direct scope-check mapping at the adapter boundary."""
    if (tool_name := payload.get("tool_name")) is not None and (not isinstance(tool_name, str) or not tool_name.strip() or "\x00" in tool_name):
        raise HookInputError("tool_name must be a non-empty string")
    for key in ("agent_id", "job_id"):
        if payload.get(key) is not None and not isinstance(payload[key], str):
            raise HookInputError(f"{key} must be a string")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_name, str) and tool_input is not None and not isinstance(tool_input, Mapping):
        raise HookInputError("tool_input must be a mapping")
    return (tool_name if isinstance(tool_name, str) else None, tool_input, payload.get("agent_id"), payload.get("job_id"))


def normalize(harness: str, cli_event: str, payload: Any) -> HookEvent:
    """One native payload as one event; a field the host did not send is None and is never invented."""
    event = cli_to_event(cli_event)
    if not isinstance(payload, Mapping):
        raise HookInputError("the hook payload is not a JSON object")
    if harness == "dsh":
        agent = payload.get("agent") if isinstance(payload.get("agent"), Mapping) else {}
        depth = agent.get("delegationDepth")
        helper = agent.get("origin") == "subagent" or (isinstance(depth, int) and not isinstance(depth, bool) and depth > 0)
        tool, arguments = (payload.get("name") if event == "tool_pre" else None), payload.get("arguments")
        return HookEvent(harness, _text(payload.get("event")) or ("tools/pre-execute" if event == "tool_pre" else None), event, _text(payload.get("sessionId")), _text(agent.get("id")), _text(agent.get("parentAgentId")), helper, tool if isinstance(tool, str) else None, arguments if isinstance(arguments, Mapping) else None, _text(payload.get("cwd")), _text(payload.get("hostVersion")), "derived", _text(payload.get("jobId")), _detail(payload))
    agent_id, tool, tool_input = _text(payload.get("agent_id")), payload.get("tool_name"), payload.get("tool_input")
    return HookEvent(harness, _text(payload.get("hook_event_name")), event, _text(payload.get("session_id")), agent_id, None, agent_id is not None, tool if isinstance(tool, str) else None, tool_input if isinstance(tool_input, Mapping) else None, _text(payload.get("cwd")), None, "native", _text(payload.get("job_id")), _detail(payload))


def resolve_workspace(event: HookEvent | None, explicit: Path | str | None = None, root: Path | None = None) -> Path:
    """Order: the ``--workspace`` argument, the event's folder, ``AAF_WORKSPACE``, the descriptor's project-dir variable, the process cwd (DF-02)."""
    if explicit:
        return Path(explicit).resolve()
    harness = event.harness if event else ""
    candidates = ([event.cwd] if event is not None and event.cwd else []) + [os.environ.get(name, "") for name in ["AAF_WORKSPACE", *_project_dir_vars(harness, root)]]
    for value in candidates:
        if value and Path(value).expanduser().is_dir():
            return Path(value).expanduser().resolve()
    return Path.cwd().resolve()


# -- run state (read without the run lock, never written) -------------------------------------------------------------
def _layout(workspace: Path, root: Path):  # noqa: ANN202
    from architect_framework.interfaces.bootstrap import workspace_layout_for

    return workspace_layout_for(workspace, root)


def read_state(workspace: Path, root: Path) -> dict[str, Any] | None:
    """The persisted pipeline state, None when the folder has no run; raises ValueError when unreadable or unsupported."""
    from architect_framework.domain.errors import AafError
    from architect_framework.interfaces.bootstrap import contract_repo_for

    layout = _layout(workspace, root)
    path = layout.path("pipeline_state")
    if not path.is_file():
        if layout.path("run_fsm_state").is_file():
            raise ValueError("legacy run_fsm_state.json exists without canonical pipeline-state.json")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        allowed = (contract_repo_for(root).load("pipeline-fsm") or {}).get("states")
    except (OSError, ValueError, AafError) as exc:
        raise ValueError(f"the run state cannot be read ({type(exc).__name__})") from exc
    schema = data.get("schema_version") if isinstance(data, dict) else None
    state_name = (data.get("state") or data.get("current_state")) if isinstance(data, dict) else None
    if not isinstance(data, dict) or (schema is not None and schema != _PIPELINE_STATE_SCHEMA) or not isinstance(state_name, str) or not state_name:
        raise ValueError(f"the run state file is invalid or uses unsupported schema {schema!r}")
    if not isinstance(allowed, list) or state_name not in allowed:
        raise ValueError(f"unsupported or legacy run state {state_name!r}")
    return data


def bounded_context(workspace: Path, root: Path) -> str:
    """What the model is told at session start and at each prompt: the same `user_view` every other surface shows (S18.3), then the write authority."""
    from architect_framework.application.read_models.user_view import build_user_view

    view = build_user_view(workspace, root)
    need = view["needs_you"]
    parts = [view["headline"], view["progress"], view["next"], f"Waiting for the person: {need['text']}" if need else ""]
    text = "Architect Agent Framework: " + " ".join(part for part in parts if part) + f" {WRITE_AUTHORITY}"
    return text[:MAX_CONTEXT_CHARS]


# -- the decision ----------------------------------------------------------------------------------------------------
def _new_id() -> str:
    return uuid.uuid4().hex[:16]


def _deny(policy: str, reason: str, recovery: str) -> Decision:
    return Decision("deny", policy, reason, recovery, None, _new_id())


def _is_job_complete(tool: str | None) -> bool:
    return bool(tool) and (tool == JOB_COMPLETE or str(tool).endswith("__" + JOB_COMPLETE))


def is_write_class(event: HookEvent, root: Path | None = None) -> bool:
    return event.event == "tool_pre" and (_is_job_complete(event.tool_name) or event.tool_name in write_tools(event.harness, root))


def unjudgeable(code: str, why: str) -> Decision:
    return _deny("POL-HOOK-UNJUDGEABLE", f"{code}: {why}", "Retry the call; if it repeats, run `architect-runtime doctor` and report what it shows.")


def decide(event: HookEvent, workspace: Path, root: Path) -> Decision:
    """The decision for one event. Only ``tool_pre`` can deny."""
    if event.event in ("session_start", "prompt_submit"):
        return Decision("none", None, None, None, bounded_context(workspace, root), _new_id())
    if event.event != "tool_pre":
        return Decision("none", None, None, None, None, _new_id())
    if not is_write_class(event, root):
        return Decision("allow", None, None, None, None, _new_id())
    if event.tool_input is None:
        return unjudgeable("ERR-HOOK-INPUT-INVALID", f"the input of {event.tool_name} is missing or not an object, so the call cannot be judged")
    try:
        state = read_state(workspace, root)
    except ValueError as exc:
        return unjudgeable("ERR-HOOK-INPUT-INVALID", f"{exc}, so the call cannot be judged")
    from architect_framework.interfaces import hook_guard, hook_scope

    marker = marker_kind(event.harness, root)
    completing = _is_job_complete(event.tool_name)
    worker = event.is_subagent or bool(event.job_id) or bool(os.environ.get("AAF_JOB_ID"))
    scope_event = event if event.is_subagent else replace(event, agent_id=None)
    try:
        targets = hook_guard.guard_targets(scope_event, workspace)
    except (ValueError, hook_scope.HookScopeParseError) as exc:
        return unjudgeable("ERR-HOOK-INPUT-INVALID", f"{exc}, so the call cannot be judged")
    output_rel = hook_guard.output_root_rel(workspace, root)
    into_pages = completing or hook_guard.targets_output_pages(targets, output_rel)
    name = str((state or {}).get("state") or (state or {}).get("current_state") or "")
    if name == "STOPPED_BY_USER" and into_pages:
        return _deny("POL-RUN-STOPPED", "the run is stopped by the user: no page write and no job completion until it is resumed", "Resume the run through the architect tools, or ask the person who stopped it.")
    if completing and not worker and marker != "none":
        return _deny("POL-LEADER-NO-JOB", "the leader session cannot complete a job: a helper agent does the job and hands it in", "Dispatch the job to a helper agent; it calls architect_job_complete itself.")
    explicit_jid = str(event.job_id or os.environ.get("AAF_JOB_ID") or "")

    def _guard_denial(is_worker: bool) -> Decision | None:
        try:
            g = hook_guard.evaluate_run_guard(name, targets, workspace, root, marker=marker, completing=completing, worker=is_worker, explicit_job_id=explicit_jid)
        except ValueError as exc:
            return unjudgeable("ERR-HOOK-INPUT-INVALID", f"{exc}, so the call cannot be judged")
        return _deny(g["policy_id"], g["reason"], g["recovery"]) if g else None

    if not worker and (denial := _guard_denial(False)):
        return denial
    try:
        scope = hook_scope.check_write_scope(scope_event, workspace, root)
    except Exception as exc:  # fail closed: a call whose scope cannot be judged is not allowed
        # justified: write-scope boundary - a call whose scope cannot be judged is denied, and the reason names the type
        return unjudgeable("ERR-HOOK-INPUT-INVALID", f"the write scope could not be checked ({type(exc).__name__})")
    if scope:
        return _deny("POL-JOB-SCOPE", scope["reason"], scope["recovery"])
    if worker and (denial := _guard_denial(True)):
        return denial
    return Decision("allow", None, None, None, None, _new_id())


# -- harness_events (single writer) ----------------------------------------------------------------------------------
def _acquire(lock: Path) -> FileLock:
    """Take the OS lock (``filelock``): a holder is never broken, and a holder that dies frees it at once."""
    held = FileLock(lock, timeout=LOCK_WAIT_S)
    try:
        held.acquire()
    except Timeout as exc:
        raise TimeoutError("the harness_events lock was not free in time") from exc
    return held


def append_line(workspace: Path, root: Path, document: Mapping[str, Any]) -> None:
    """One whole line in ``harness_events`` under a short lock in ``locks_dir``; never the run journal."""
    from architect_framework.application.kernel.state_seal import lock_file_path
    from architect_framework.domain.utils.aaf_dir import ensure_aaf_dir
    from architect_framework.interfaces.bootstrap import DEFAULT_REDACTION_MARKER, redact_value

    layout = _layout(workspace, root)
    target, lock = layout.path("harness_events"), lock_file_path(layout, "harness-events.lock")
    ensure_aaf_dir(target.parent)
    lock.parent.mkdir(parents=True, exist_ok=True)
    marker = getattr(layout, "redaction_marker", DEFAULT_REDACTION_MARKER)
    safe_doc = redact_value(document, marker, include_env=True)
    line = json.dumps(safe_doc, ensure_ascii=False, separators=(",", ":")) + "\n"
    held = _acquire(lock)
    try:
        with open(target, "a", encoding="utf-8", newline="") as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        held.release()


def _run_id(workspace: Path, root: Path) -> str | None:
    """The id of the run in this folder, None when there is none or its state cannot be read (a journal line is never refused for that)."""
    try:
        value = (read_state(workspace, root) or {}).get("run_id")
    except ValueError:
        return None
    return value if isinstance(value, str) and value else None


def _journal(event: HookEvent, workspace: Path, root: Path, decision: Decision | None = None, note: str | None = None) -> None:
    from architect_framework.application.observability_store import build_hook_journal_entry

    entry = build_hook_journal_entry(event, workspace, layout=_layout(workspace, root), run_id=_run_id(workspace, root), decision=decision, note=note)
    append_line(workspace, root, entry)


# -- decision out ----------------------------------------------------------------------------------------------------
def _reason_text(decision: Decision) -> str:
    return f"{decision.reason} Recovery: {decision.recovery} [{decision.policy_id} {decision.decision_id}]"


def _valid_decision(decision: Any, *, allow_none: bool = True) -> bool:
    return isinstance(decision, Decision) and decision.decision in _VALID_DECISIONS and (allow_none or decision.decision != "none") and (decision.decision != "deny" or bool(decision.policy_id and decision.reason))


def _fail_decision(kind: str, risky: bool, code: str, why: str) -> tuple[Decision, str]:
    decision = unjudgeable(code, why) if risky else Decision("none" if kind != "tool_pre" else "allow", None, None, None, None, _new_id())
    return decision, f"{code}: {why}"


def _fail_out(event: HookEvent, harness: str, kind: str, risky: bool, code: str, why: str) -> Output:
    dec, note = _fail_decision(kind, risky, code, why)
    out = serialise(event, harness, dec)
    return Output(out.stdout, out.stderr + note + "\n", 0) if out.code == 0 else out


def serialise(event: HookEvent | None, harness: str, decision: Decision) -> Output:
    """The decision in the harness's own format: DSH decision object, or Claude Code-compatible JSON (used by claude and codex)."""
    if not _valid_decision(decision, allow_none=not (event is not None and is_write_class(event))):
        if event is None or is_write_class(event):
            return serialise(event, harness, unjudgeable("ERR-HOOK-INPUT-INVALID", "the hook produced an invalid decision output"))
        return Output(serialise(None, harness, Decision("none", None, None, None, None, _new_id())).stdout if harness == "dsh" else "{}", "ERR-HOOK-INPUT-INVALID: invalid hook decision output\n", 0)
    if harness == "dsh":
        return Output(json.dumps(decision.as_dict(), ensure_ascii=False), "", 0)
    name = event.event if event else "tool_pre"
    if decision.decision == "deny":
        text = _reason_text(decision)
        return Output(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": text}}, ensure_ascii=False), text + "\n", 2)
    if decision.context and name in ("session_start", "prompt_submit"):
        native = (event.native_event if event and event.native_event else None) or _NATIVE_NAME[name]
        return Output(json.dumps({"hookSpecificOutput": {"hookEventName": native, "additionalContext": decision.context}}, ensure_ascii=False), "", 0)
    return Output("{}", "", 0)  # an allow never says `permissionDecision: allow`: that would skip the person's own permission prompt


def _diagnostic(harness: str, text: str) -> Output:
    return Output(serialise(None, harness, Decision("none", None, None, None, None, _new_id())).stdout, text + "\n", 0)


def run_hook(cli_event: str, harness: str, stdin_text: str, *, workspace: Path | str | None = None, root: Path | None = None, budget_s: float | None = None) -> Output:
    """Read, decide within the budget, journal, serialise. Never raises: a failure is a deny only for a write-class call."""
    root = root or plugin_root()
    try:
        kind = cli_to_event(cli_event)
    except HookInputError as exc:
        return _diagnostic(harness, f"ERR-HOOK-INPUT-INVALID: {exc}")
    try:
        try:
            payload = json.loads(stdin_text, parse_constant=lambda tok: (_ for _ in ()).throw(ValueError(tok))) if stdin_text.strip() else None
        except ValueError as exc:
            raise HookInputError(f"the hook payload is not JSON ({type(exc).__name__})") from exc
        event = normalize(harness, cli_event, payload)
        if kind == "tool_pre" and not event.tool_name:
            raise HookInputError("the tool call has no tool name")
    except HookInputError as exc:
        return serialise(None, harness, unjudgeable("ERR-HOOK-INPUT-INVALID", str(exc))) if kind == "tool_pre" else _diagnostic(harness, f"ERR-HOOK-INPUT-INVALID: {exc}")
    risky = is_write_class(event, root)
    raw_budget = HOOK_DECISION_BUDGET_S if budget_s is None else budget_s
    if isinstance(raw_budget, bool) or not isinstance(raw_budget, (int, float)) or not math.isfinite(float(raw_budget)) or float(raw_budget) <= 0.0:
        return _fail_out(event, harness, kind, risky, "ERR-HOOK-DECISION-TIMEOUT", f"invalid hook budget {budget_s!r}")
    budget = min(HOOK_TIMEOUT_S, float(raw_budget))
    try:
        target = resolve_workspace(event, workspace, root)
    except (OSError, ValueError) as exc:
        return _fail_out(event, harness, kind, risky, "ERR-HOOK-INPUT-INVALID", f"workspace cannot be resolved ({type(exc).__name__})")
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["decision"] = decide(event, target, root)
        except BaseException as exc:  # noqa: BLE001  # justified: hook boundary - a crash must become a decision, not a host failure
            box["error"] = exc

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(budget)
    note = None
    if thread.is_alive():
        decision, note = _fail_decision(kind, risky, "ERR-HOOK-DECISION-TIMEOUT", f"no decision within {budget:g} s")
    elif "error" in box:
        decision, note = _fail_decision(kind, risky, "ERR-HOOK-INPUT-INVALID", f"the decision crashed ({type(box['error']).__name__})")
    elif not _valid_decision(box.get("decision"), allow_none=not risky):
        decision, note = _fail_decision(kind, risky, "ERR-HOOK-INPUT-INVALID", "the hook produced an invalid decision output")
    else:
        decision = box["decision"]
    if kind in _OBSERVED or note or decision.decision == "deny":
        try:
            _journal(event, target, root, decision, note)
        except (OSError, TimeoutError, ValueError, KeyError) as exc:
            note = (note + "; " if note else "") + f"harness_events line not written ({type(exc).__name__})"
    out = serialise(event, harness, decision)
    return Output(out.stdout, out.stderr + note + "\n", 0) if (note and out.code == 0) else out


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Architect Agent Framework host hook handler")
    parser.add_argument("event", help="session-start, user-prompt-submit, pre-tool-use, subagent-start, subagent-stop, pre-compact, stop or observe")
    parser.add_argument("--harness", default="claude", help="the harness descriptor id whose payload arrives on stdin (e.g. claude, codex, dsh)")
    parser.add_argument("--workspace", default=None, help="workspace root override")
    args = parser.parse_args(argv)
    try:
        text = sys.stdin.read()
    except (OSError, UnicodeDecodeError):
        text = ""
    raw_budget = os.environ.get(BUDGET_ENV)
    try:
        budget: float | None = float(raw_budget) if (raw_budget is not None and raw_budget.strip()) else None
    except ValueError as exc:
        logging.getLogger(__name__).warning("Invalid %s=%r (%s); failing closed with 0s budget", BUDGET_ENV, raw_budget, exc)
        budget = 0.0
    out = run_hook(args.event, args.harness, text, workspace=args.workspace, budget_s=budget)
    sys.stdout.write(out.stdout + "\n")
    sys.stdout.flush()
    if out.stderr:
        sys.stderr.write(out.stderr)
    return out.code


__all__ = ["Decision", "EVENTS", "HOOK_DECISION_BUDGET_S", "HookEvent", "HookInputError", "Output", "cli_to_event", "decide", "main", "marker_kind", "normalize", "run_hook", "serialise", "write_tools"]
