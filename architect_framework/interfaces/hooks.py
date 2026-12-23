"""Host hook entry: ``architect-runtime hook <event> --harness <claude|codex|dsh>``.

Enforces strict payload parsing, write-matcher fail-closed denial, 30 s host hook timeout ceiling,
and bounded execution inside ``HOOK_DECISION_BUDGET_S`` while delegating normalization and
protocol serialisation to ``interfaces/hook_protocol.py``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.interfaces import hook_protocol as _hp
from architect_framework.interfaces import hook_scope as _hs
from architect_framework.interfaces.hook_subagent import (
    enforce_leader_no_job,
    enrich_event_with_marker,
    should_record_marker,
)

HOOK_DECISION_BUDGET_S = _hp.HOOK_DECISION_BUDGET_S
HOOK_TIMEOUT_S = _hp.HOOK_TIMEOUT_S
MAX_CONTEXT_CHARS = _hp.MAX_CONTEXT_CHARS
WRITE_AUTHORITY = _hp.WRITE_AUTHORITY
MAX_PAYLOAD_BYTES = 1_048_576
MAX_PAYLOAD_DEPTH = 64


class HookPayloadError(_hp.HookInputError, SchemaError):
    """Strict hook payload parsing or schema validation failure (``ERR-HOOK-INPUT-INVALID``)."""

    def __init__(self, message: str, *, code: str = "ERR-HOOK-INPUT-INVALID", details: Mapping[str, Any] | None = None) -> None:
        SchemaError.__init__(self, code, message, details)


class HookExecutionError(SecurityError):
    """Typed hook execution, policy, or boundary failure."""


class HookTimeoutError(HookExecutionError):
    """Hook decision exceeded its budget or 30 s timeout ceiling (``ERR-HOOK-DECISION-TIMEOUT``)."""

    def __init__(self, message: str, *, code: str = "ERR-HOOK-DECISION-TIMEOUT", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(code, message, details)


def _reject_nonfinite(token: str) -> Any:
    raise HookPayloadError(f"non-standard JSON constant {token!r} is not allowed")


def _check_depth(obj: Any, max_depth: int) -> None:
    stack: list[tuple[Any, int]] = [(obj, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > max_depth:
            raise HookPayloadError(f"hook payload exceeds maximum nesting depth {max_depth}")
        if isinstance(current, dict):
            for value in current.values():
                if isinstance(value, (dict, list)):
                    stack.append((value, depth + 1))
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, (dict, list)):
                    stack.append((item, depth + 1))


def parse_payload(stdin_text: str) -> dict[str, Any]:
    """Strictly decode a hook JSON object payload; raises HookPayloadError on malformed, oversized, or non-object input."""
    if not isinstance(stdin_text, str):
        raise HookPayloadError("hook payload must be a string")
    if len(stdin_text.encode("utf-8", errors="surrogatepass")) > MAX_PAYLOAD_BYTES:
        raise HookPayloadError(f"hook payload exceeds {MAX_PAYLOAD_BYTES} bytes")
    if not stdin_text.strip():
        raise HookPayloadError("hook payload is empty")
    try:
        parsed = json.loads(stdin_text, parse_constant=_reject_nonfinite)
    except HookPayloadError:
        raise
    except (ValueError, RecursionError) as exc:
        raise HookPayloadError(f"the hook payload is not valid JSON ({type(exc).__name__})") from exc
    _check_depth(parsed, MAX_PAYLOAD_DEPTH)
    if not isinstance(parsed, dict):
        raise HookPayloadError("the hook payload is not a JSON object")
    return parsed


def _is_safe_non_write_event(kind: str, harness: str, event: _hp.HookEvent, root: Path) -> bool:
    if kind != "tool_pre" or not event.tool_name or not event.tool_name.strip() or "\x00" in event.tool_name:
        return False
    return not _hp.is_write_class(event, root) and not _hs.is_unknown_write_matcher_tool(
        event.tool_name, harness=harness, root=root
    )


def parse_hook_event(cli_event: str, harness: str, stdin_text: str, *, root: Path | None = None) -> _hp.HookEvent:
    """Strictly parse and validate a hook event and payload; raises HookPayloadError on any schema/type violation."""
    root = root or _hp.plugin_root()
    try:
        kind = _hp.cli_to_event(cli_event)
    except _hp.HookInputError as exc:
        raise HookPayloadError(str(exc)) from exc
    try:
        known_write_tools = _hs._harness_write_tools(harness, root)
    except _hs.HookScopeParseError as exc:
        raise HookPayloadError(exc.message, code=exc.code) from exc
    payload = parse_payload(stdin_text)
    event = enrich_event_with_marker(harness, payload, _hp.normalize(harness, cli_event, payload), root)
    safe_details = {"non_write_event": event} if _is_safe_non_write_event(kind, harness, event, root) else None
    try:
        _hp.validate_harness_fields(harness, payload)
    except _hp.HookInputError as exc:
        raise HookPayloadError(str(exc), details=safe_details) from exc
    if kind == "tool_pre":
        if not event.tool_name or not event.tool_name.strip() or "\x00" in event.tool_name:
            raise HookPayloadError("the tool call has no valid tool name")
        if event.tool_input is None:
            raise HookPayloadError(
                f"the input of {event.tool_name} is missing or not a JSON object",
                details=safe_details,
            )
        if event.tool_name in known_write_tools or _hs._is_job_complete_tool(event.tool_name):
            try:
                _hs.validate_write_input(event.tool_name, event.tool_input)
            except _hs.HookScopeParseError as exc:
                raise HookPayloadError(exc.message, code=exc.code) from exc
    return event


def validate_budget(budget_s: float | int | None) -> float:
    """Return an effective decision budget inside (0, HOOK_TIMEOUT_S]; raises HookTimeoutError if invalid."""
    if budget_s is None:
        return float(HOOK_DECISION_BUDGET_S)
    if isinstance(budget_s, bool) or not isinstance(budget_s, (int, float)):
        raise HookTimeoutError(f"invalid hook budget {budget_s!r}")
    value = float(budget_s)
    if not math.isfinite(value) or value <= 0.0:
        raise HookTimeoutError(f"invalid hook budget {budget_s!r}")
    return min(float(HOOK_TIMEOUT_S), value)


def _emit_journal(event: _hp.HookEvent | None, workspace: Path, root: Path, decision: _hp.Decision, note: str | None) -> str | None:
    if event is None:
        return note
    try:
        _hp._journal(event, workspace, root, decision, note)
    except (OSError, TimeoutError, ValueError, KeyError) as exc:
        return (note + "; " if note else "") + f"harness_events line not written ({type(exc).__name__})"
    return note


def _unjudgeable_out(event: _hp.HookEvent | None, harness: str, workspace: Path | None, root: Path, code: str, why: str) -> _hp.Output:
    decision = _hp.unjudgeable(code, why)
    if event is not None and workspace is not None:
        _emit_journal(event, workspace, root, decision, f"{code}: {why}")
    return _hp.serialise(event, harness, decision)


def run_hook(
    cli_event: str,
    harness: str,
    stdin_text: str,
    *,
    workspace: Path | str | None = None,
    root: Path | None = None,
    budget_s: float | int | None = None,
) -> _hp.Output:
    """Strictly parse, decide within budget <= 30 s, journal, and serialise; write-class/unknown-matcher errors fail closed."""
    root = root or _hp.plugin_root()
    try:
        kind = _hp.cli_to_event(cli_event)
    except _hp.HookInputError as exc:
        return _hp._diagnostic(harness, f"ERR-HOOK-INPUT-INVALID: {exc}")
    try:
        event = parse_hook_event(cli_event, harness, stdin_text, root=root)
        safe_non_write = event if _is_safe_non_write_event(kind, harness, event, root) else None
    except HookPayloadError as exc:
        safe_event = exc.details.get("non_write_event")
        if kind == "tool_pre":
            if isinstance(safe_event, _hp.HookEvent):
                note = f"ERR-HOOK-INPUT-INVALID: {exc.message}"
                target = _hp.resolve_workspace(safe_event, workspace, root)
                decision = _hp.Decision("allow", None, None, None, None, _hp._new_id())
                note = _emit_journal(safe_event, target, root, decision, note) or note
                out = _hp.serialise(safe_event, harness, decision)
                return _hp.Output(out.stdout, out.stderr + note + "\n", 0)
            return _hp.serialise(None, harness, _hp.unjudgeable("ERR-HOOK-INPUT-INVALID", exc.message))
        return _hp._diagnostic(harness, f"ERR-HOOK-INPUT-INVALID: {exc.message}")

    try:
        budget = validate_budget(budget_s)
    except HookTimeoutError as exc:
        if kind == "tool_pre":
            if safe_non_write is not None:
                out = _hp.serialise(safe_non_write, harness, _hp.Decision("allow", None, None, None, None, _hp._new_id()))
                return _hp.Output(out.stdout, out.stderr + f"ERR-HOOK-DECISION-TIMEOUT: {exc.message}\n", 0)
            return _hp.serialise(None, harness, _hp.unjudgeable("ERR-HOOK-DECISION-TIMEOUT", exc.message))
        return _hp._diagnostic(harness, f"ERR-HOOK-DECISION-TIMEOUT: {exc.message}")

    target = _hp.resolve_workspace(event, workspace, root)
    if kind == "tool_pre" and _hs.is_unknown_write_matcher_tool(event.tool_name or "", harness=harness, root=root):
        return _unjudgeable_out(
            event, harness, target, root, "ERR-HOOK-INPUT-INVALID",
            f"unknown tool {event.tool_name!r} matches write-class matcher for harness {harness!r}",
        )

    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["decision"] = _hp.decide(event, target, root)
        except BaseException as exc:  # noqa: BLE001  # justified: hook boundary - failure must become ERR-HOOK-INPUT-INVALID deny for write tools
            box["error"] = exc

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(budget)
    risky = _hp.is_write_class(event, root)
    note = None
    if thread.is_alive():
        decision = (
            _hp.unjudgeable("ERR-HOOK-DECISION-TIMEOUT", f"no decision within {budget:g} s")
            if risky
            else _hp.Decision("none" if kind != "tool_pre" else "allow", None, None, None, None, _hp._new_id())
        )
        note = f"ERR-HOOK-DECISION-TIMEOUT: no decision within {budget:g} s"
    elif "error" in box:
        err = box["error"]
        why = f"the decision failed ({type(err).__name__}: {err})"
        decision = (
            _hp.unjudgeable("ERR-HOOK-INPUT-INVALID", why)
            if risky
            else _hp.Decision("none" if kind != "tool_pre" else "allow", None, None, None, None, _hp._new_id())
        )
        note = f"ERR-HOOK-INPUT-INVALID: {why}"
    else:
        decision = enforce_leader_no_job(event, box["decision"], root)

    if kind in _hp._OBSERVED or note or decision.decision == "deny" or should_record_marker(event, root):
        note = _emit_journal(event, target, root, decision, note)
    out = _hp.serialise(event, harness, decision)
    if note and out.code == 0:
        out = _hp.Output(out.stdout, out.stderr + note + "\n", 0)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Architect Agent Framework host hook handler")
    parser.add_argument("event", help="session-start, user-prompt-submit, pre-tool-use, subagent-start, subagent-stop, pre-compact, stop or observe")
    parser.add_argument("--harness", default="claude", help="the harness descriptor id whose payload arrives on stdin (e.g. claude, codex, dsh)")
    parser.add_argument("--workspace", default=None, help="workspace root override")
    args = parser.parse_args(argv)
    try:
        text = sys.stdin.read()
    except (OSError, UnicodeDecodeError) as exc:
        err_msg = f"cannot read hook stdin ({type(exc).__name__})"
        if str(args.event or "").strip().lower() == "pre-tool-use":
            out = _hp.serialise(None, args.harness, _hp.unjudgeable("ERR-HOOK-INPUT-INVALID", err_msg))
        else:
            out = _hp._diagnostic(args.harness, f"ERR-HOOK-INPUT-INVALID: {err_msg}")
    else:
        raw_budget = os.environ.get(_hp.BUDGET_ENV)
        budget_arg: Any = None
        if raw_budget is not None and raw_budget.strip():
            try:
                budget_arg = float(raw_budget)
            except ValueError:
                budget_arg = raw_budget
        out = run_hook(args.event, args.harness, text, workspace=args.workspace, budget_s=budget_arg)
    sys.stdout.write(out.stdout + "\n")
    sys.stdout.flush()
    if out.stderr:
        sys.stderr.write(out.stderr)
    return out.code


__all__ = [
    "HOOK_DECISION_BUDGET_S",
    "HOOK_TIMEOUT_S",
    "HookExecutionError",
    "HookPayloadError",
    "HookTimeoutError",
    "MAX_CONTEXT_CHARS",
    "MAX_PAYLOAD_BYTES",
    "MAX_PAYLOAD_DEPTH",
    "WRITE_AUTHORITY",
    "main",
    "parse_hook_event",
    "parse_payload",
    "run_hook",
    "validate_budget",
]
