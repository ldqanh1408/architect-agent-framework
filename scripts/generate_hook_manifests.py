#!/usr/bin/env python3
"""Generate and verify the host hook artifacts from live server tools and descriptors.

Inputs (single sources of truth):
    ArchitectMcpServer.tool_table()  MCP tool names, capabilities, and schemas
    contracts/harnesses/*.yml        which events each host declares

Outputs (checked in, deterministic):
    hooks/hooks.json                 Claude Code hook configuration
    .codex-plugin/plugin.json        updated `hooks` block only

Modes:
    (default)  write the outputs, report changed/unchanged
    --check    never write; exit 1 when an output is stale, when the server tool
               table is inconsistent, or when a declared plugin-manifest path does not resolve

Exit codes: 0 ok, 1 stale/inconsistent, 2 unreadable input.
"""
from __future__ import annotations

import argparse
import inspect
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HARNESS_DIR_REL = "contracts/harnesses"
REGISTERED_EVENT_STATES = ("verified", "declared")
TOOL_PREFIX = "architect_"
TIMEOUT_SECONDS = 30
PYTHON_COMMAND = "${AAF_PYTHON:-python3}"
RUNTIME_SCRIPT = "scripts/architect_runtime.py"
RUNTIME_COMMAND_TEMPLATE = '{python_command} "${{{plugin_root_var}}}/scripts/architect_runtime.py" --bootstrap'
RUNTIME_ARGS = ("hook", "{cli_event}", "--harness", "{harness}")
BASE_GUARDED_TOOL_MATCHER = (
    "Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|apply_patch|write_file|edit_file|"
    "shell|exec_command|local_shell|pwsh|bash|sh|write|edit|multiedit|create_file|"
    "replace_in_file|notebookedit|zsh|cmd|terminal"
)
EVENTS: dict[str, dict[str, Any]] = {
    "PreToolUse": {"cli_event": "pre-tool-use", "guarded": True},
    "SessionStart": {"cli_event": "session-start", "guarded": False},
    "UserPromptSubmit": {"cli_event": "user-prompt-submit", "guarded": False},
    "SubagentStart": {"cli_event": "subagent-start", "guarded": False},
    "SubagentStop": {"cli_event": "subagent-stop", "guarded": False},
    "PreCompact": {"cli_event": "pre-compact", "guarded": False},
    "Stop": {"cli_event": "stop", "guarded": False},
}
NOT_REGISTERED_EVENTS = ("PermissionRequest", "PostToolUse", "PostToolUseFailure", "SessionEnd")
RECORDED_CLAUDE_MCP_JOB_COMPLETE = "mcp__plugin_architect-agent-framework_architect-runtime__architect_job_complete"
TARGETS: dict[str, dict[str, Any]] = {
    "claude": {
        "harness": "claude",
        "path": "hooks/hooks.json",
        "plugin_root_var": "CLAUDE_PLUGIN_ROOT",
        "wrapper": ("hooks",),
    },
    "codex": {
        "harness": "codex",
        "path": ".codex-plugin/plugin.json",
        "plugin_root_var": "CODEX_PLUGIN_ROOT",
        "json_key": "hooks",
        "wrapper": ("hooks",),
    },
}


def _read_yaml(path: Path) -> dict[str, Any]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must define a mapping")
    return data


def _json_text(document: Mapping[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _descriptor_path(root: Path, harness_id: str) -> Path:
    base = root / HARNESS_DIR_REL
    for suffix in (".yml", ".yaml"):
        candidate = base / f"{harness_id}{suffix}"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"no descriptor for harness {harness_id!r} under {HARNESS_DIR_REL}/")


def _harness_events(descriptor: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    declared = descriptor.get("hook_events") or {}
    unknown = sorted(set(declared) - set(EVENTS))
    if unknown:
        raise ValueError(f"descriptor {descriptor.get('id')!r} declares unknown hook events {unknown}")
    registered: list[str] = []
    unsupported: list[str] = []
    for event in EVENTS:
        state = declared.get(event)
        if state in REGISTERED_EVENT_STATES:
            registered.append(event)
        elif state in (None, "none"):
            unsupported.append(event)
        else:
            raise ValueError(
                f"descriptor {descriptor.get('id')!r} declares unknown hook state {state!r} for {event}"
            )
    return registered, unsupported


def _command(target: Mapping[str, Any], event: str) -> str:
    cli_event = str((EVENTS.get(event) or {}).get("cli_event") or "")
    if not cli_event:
        raise ValueError(f"events.{event}.cli_event is required")
    plugin_root_var = str(target.get("plugin_root_var") or "")
    if not plugin_root_var:
        raise ValueError(f"target {target.get('name')} has no plugin_root_var")
    harness = str(target.get("harness") or "")
    if not harness:
        raise ValueError(f"target {target.get('name')} has no harness")
    command = RUNTIME_COMMAND_TEMPLATE.format(
        plugin_root_var=plugin_root_var,
        cli_event=cli_event,
        python_command=PYTHON_COMMAND,
    )
    tail = [arg.format(cli_event=cli_event, harness=harness) for arg in RUNTIME_ARGS]
    return " ".join([command, *tail])


def _matcher(tool_table: Mapping[str, Mapping[str, Any]], event: str) -> str | None:
    if not (EVENTS.get(event) or {}).get("guarded"):
        return None
    from architect_framework.interfaces.mcp.tool_registry import GUARDED_WRITE_CAPABILITY

    guarded_tools = sorted(
        name for name, spec in tool_table.items() if spec.get("capability") == GUARDED_WRITE_CAPABILITY
    )
    parts = [BASE_GUARDED_TOOL_MATCHER, *(f"mcp__.*{name}" for name in guarded_tools)]
    return "|".join(parts)


def build_hooks_block(
    tool_table: Mapping[str, Mapping[str, Any]],
    descriptor: Mapping[str, Any],
    target: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the {Event: [ {matcher?, hooks: [...]} ]} block for one host."""
    registered, _unsupported = _harness_events(descriptor)
    block: dict[str, Any] = {}
    for event in registered:
        entry: dict[str, Any] = {}
        matcher = _matcher(tool_table, event)
        if matcher:
            entry["matcher"] = matcher
        entry["hooks"] = [
            {
                "type": "command",
                "command": _command(target, event),
                "timeout": TIMEOUT_SECONDS,
            }
        ]
        block[event] = [entry]
    return block


def _apply_wrapper(block: Mapping[str, Any], target: Mapping[str, Any]) -> dict[str, Any]:
    wrapped: Any = dict(block)
    for key in reversed(list(target.get("wrapper") or [])):
        wrapped = {str(key): wrapped}
    return wrapped


def render_claude(
    root: Path, tool_table: Mapping[str, Mapping[str, Any]], target: Mapping[str, Any]
) -> tuple[Path, dict[str, Any]]:
    descriptor = _read_yaml(_descriptor_path(root, str(target.get("harness") or "")))
    block = build_hooks_block(tool_table, descriptor, target)
    document = _apply_wrapper(block, target)
    return root / str(target["path"]), document


def render_codex(
    root: Path, tool_table: Mapping[str, Mapping[str, Any]], target: Mapping[str, Any]
) -> tuple[Path, dict[str, Any]]:
    descriptor = _read_yaml(_descriptor_path(root, str(target.get("harness") or "")))
    block = build_hooks_block(tool_table, descriptor, target)
    path = root / str(target["path"])
    if not path.is_file():
        raise FileNotFoundError(f"codex plugin manifest not found: {path}")
    document = json.loads(path.read_text(encoding="utf-8"))
    json_key = str(target.get("json_key") or "hooks")
    document[json_key] = _apply_wrapper(block, target)
    return path, document


def _type_schema(annotation: Any) -> tuple[list[str], dict[str, Any]] | None:
    """Map a simple signature annotation to JSON-schema type(s), or None if unknown."""
    text = str(annotation).replace(" ", "")
    if text in {"str", "Optional[str]", "str|None"}:
        return ["string"], {}
    if text in {"int", "Optional[int]", "int|None"}:
        return ["integer"], {}
    if text in {"bool", "Optional[bool]", "bool|None"}:
        return ["boolean"], {}
    for prefix in ("list[", "Optional[list[", "Sequence[", "Optional[Sequence["):
        if text.startswith(prefix):
            inner = text[text.index("[") + 1 : text.rindex("]")]
            if inner in {"str", "Optional[str]"}:
                return ["array"], {"items": {"type": "string"}}
            return ["array"], {}
    if text.startswith("Mapping[") or text.startswith("Optional[Mapping["):
        if "|str|" in text or text.endswith("|str"):
            return ["object", "string"], {}
        return ["object"], {}
    if text == "object":
        return ["object"], {}
    return None


def _tool_methods() -> dict[str, Any]:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    methods: dict[str, Any] = {}
    for name in dir(ArchitectMcpServer):
        if not name.startswith(TOOL_PREFIX):
            continue
        value = getattr(ArchitectMcpServer, name)
        if callable(value):
            methods[name] = value
    return methods


def _tool_table() -> dict[str, dict[str, Any]]:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    return ArchitectMcpServer.tool_table()


def validate_mcp_registry(tool_table: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Fail when the derived tool table drifts from live ArchitectMcpServer method signatures."""
    errors: list[str] = []
    try:
        methods = _tool_methods()
    except Exception as exc:  # pragma: no cover - import failure is reported, not hidden
        return [f"cannot import ArchitectMcpServer: {exc}"]
    if not isinstance(tool_table, Mapping):
        return ["tool_table must be a mapping"]
    missing = sorted(set(methods) - set(tool_table))
    extra = sorted(set(tool_table) - set(methods))
    for name in missing:
        errors.append(f"registered server tool missing from tool_table: {name}")
    for name in extra:
        errors.append(f"tool_table declares a tool the server does not register: {name}")
    for name in sorted(set(methods) & set(tool_table)):
        method = methods[name]
        spec = tool_table[name] or {}
        if not isinstance(spec, Mapping):
            errors.append(f"tool_table.{name} must be a mapping")
            continue
        if not str(spec.get("capability") or "").strip():
            errors.append(f"tool_table.{name}.capability is empty")
        if not str(spec.get("description") or "").strip():
            errors.append(f"tool_table.{name}.description is empty")
        schema = spec.get("input_schema") or {}
        if schema.get("type") != "object":
            errors.append(f"tool_table.{name}.input_schema.type must be object")
            continue
        properties = schema.get("properties") or {}
        required = list(schema.get("required") or [])
        if not isinstance(properties, dict):
            errors.append(f"tool_table.{name}.input_schema.properties must be a mapping")
            continue
        signature = inspect.signature(method)
        params = [p for p in signature.parameters.values() if p.name != "self"]
        param_names = [p.name for p in params]
        if sorted(properties) != sorted(param_names):
            errors.append(
                f"tool_table.{name} properties {sorted(properties)} do not match signature "
                f"parameters {sorted(param_names)}"
            )
            continue
        expected_required = [p.name for p in params if p.default is inspect.Parameter.empty]
        if sorted(required) != sorted(expected_required):
            errors.append(
                f"tool_table.{name} required {sorted(required)} do not match signature "
                f"required parameters {sorted(expected_required)}"
            )
        for param in params:
            prop = properties.get(param.name) or {}
            mapped = _type_schema(param.annotation)
            if mapped is not None:
                expected_types, extra_schema = mapped
                actual = prop.get("type")
                actual_types = actual if isinstance(actual, list) else [actual]
                if sorted(actual_types) != sorted(expected_types):
                    errors.append(
                        f"tool_table.{name}.{param.name} type {actual!r} does not match "
                        f"signature annotation {param.annotation!r} (expected {expected_types!r})"
                    )
                for key, value in extra_schema.items():
                    if prop.get(key) != value:
                        errors.append(
                            f"tool_table.{name}.{param.name}.{key} does not match signature annotation "
                            f"{param.annotation!r}"
                        )
            if param.default is not inspect.Parameter.empty and param.default is not None:
                if prop.get("default") != param.default:
                    errors.append(
                        f"tool_table.{name}.{param.name} default {prop.get('default')!r} does not match "
                        f"signature default {param.default!r}"
                    )
    return errors


def validate_event_support(root: Path, pending: set[Path] | None = None) -> list[str]:
    """Validate harness hook_events, S24.2 excluded events, CLI mapping, and PreToolUse matcher coverage."""
    del pending
    from architect_framework.interfaces.hook_protocol import HookInputError, cli_to_event

    errors: list[str] = []
    disallowed = sorted(set(NOT_REGISTERED_EVENTS) & set(EVENTS))
    if disallowed:
        errors.append(f"EVENTS must not register disallowed S24.2 events: {disallowed}")
    for event, spec in EVENTS.items():
        try:
            cli_to_event(str(spec.get("cli_event") or ""))
        except HookInputError as exc:
            errors.append(f"EVENTS.{event}.cli_event invalid: {exc}")
    harness_dir = root / HARNESS_DIR_REL
    if not harness_dir.is_dir():
        return [*errors, f"missing harness descriptor directory: {HARNESS_DIR_REL}"]
    known: dict[str, dict[str, Any]] = {}
    for path in sorted(harness_dir.glob("*.y*ml")):
        data = _read_yaml(path)
        harness_id = str(data.get("id") or path.stem)
        known[harness_id] = data
        try:
            _harness_events(data)
        except ValueError as exc:
            errors.append(str(exc))
    for target_name, target in sorted(TARGETS.items()):
        harness_id = str(target.get("harness") or "")
        if harness_id not in known:
            errors.append(f"targets.{target_name}.harness {harness_id!r} has no descriptor")
    if "claude" in known:
        matcher_re = re.compile(_matcher(_tool_table(), "PreToolUse") or "")
        for name in [*list(known["claude"].get("write_tools") or []), RECORDED_CLAUDE_MCP_JOB_COMPLETE]:
            if not matcher_re.search(str(name)):
                errors.append(f"claude PreToolUse matcher does not match {name!r}")
    return errors


def validate_plugin_manifests(root: Path, pending: set[Path] | None = None) -> list[str]:
    """Every checked-in plugin activation path must resolve to an existing file."""
    pending = pending or set()
    errors: list[str] = []

    def resolves(relative: str) -> bool:
        candidate = (root / relative).resolve()
        return candidate.exists() or candidate in pending

    claude_path = root / ".claude-plugin" / "plugin.json"
    codex_path = root / ".codex-plugin" / "plugin.json"
    if not claude_path.is_file():
        errors.append("missing .claude-plugin/plugin.json")
    else:
        claude = json.loads(claude_path.read_text(encoding="utf-8"))
        for key in ("commands", "agents", "hooks", "mcpServers", "skills", "icon"):
            value = claude.get(key)
            if value is None:
                continue
            if isinstance(value, list):
                for item in value:
                    rel = str(item)
                    if rel.startswith("./"):
                        rel = rel[2:]
                    if not resolves(rel):
                        errors.append(f".claude-plugin/plugin.json {key} path does not exist: {item}")
                continue
            relative = str(value)
            if relative.startswith("./"):
                relative = relative[2:]
            if not resolves(relative):
                errors.append(f".claude-plugin/plugin.json {key} path does not exist: {value}")
    if not codex_path.is_file():
        errors.append("missing .codex-plugin/plugin.json")
    else:
        codex = json.loads(codex_path.read_text(encoding="utf-8"))
        for key in ("commands", "agents", "skills", "mcpServers"):
            value = codex.get(key)
            if value is None:
                continue
            relative = str(value)
            if relative.startswith("./"):
                relative = relative[2:]
            if not resolves(relative):
                errors.append(f".codex-plugin/plugin.json {key} path does not exist: {value}")
    if not (root / RUNTIME_SCRIPT).is_file():
        errors.append(f"runtime script does not exist: {RUNTIME_SCRIPT}")
    return errors


def render_all(root: Path) -> tuple[dict[Path, str], list[str]]:
    """Render every target output. Returns ({path: text}, errors)."""
    errors: list[str] = []
    try:
        tool_table = _tool_table()
    except (ImportError, AttributeError, TypeError, ValueError) as exc:  # pragma: no cover - import failure is reported, not hidden
        return {}, [f"cannot load ArchitectMcpServer tool table: {exc}"]
    outputs: dict[Path, str] = {}
    for target_name, target in TARGETS.items():
        try:
            if "json_key" in target:
                path, document = render_codex(root, tool_table, target)
            else:
                path, document = render_claude(root, tool_table, target)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            errors.append(f"targets.{target_name}: {exc}")
            continue
        if "json_key" in target:
            existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            existing[str(target["json_key"])] = document.get(str(target["json_key"]))
            outputs[path] = _json_text(existing)
        else:
            outputs[path] = _json_text(document)
    errors.extend(validate_mcp_registry(tool_table))
    pending = {path.resolve() for path in outputs}
    errors.extend(validate_event_support(root, pending))
    errors.extend(validate_plugin_manifests(root, pending))
    return outputs, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(ROOT), help="repository root (default: script parent)")
    parser.add_argument("--check", action="store_true", help="fail when generated outputs are stale; never write")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    try:
        outputs, errors = render_all(root)
    except (OSError, ValueError) as exc:
        print(f"HOOK_MANIFESTS=FAIL error={exc}", file=sys.stderr)
        return 2

    stale: list[str] = []
    written: list[str] = []
    unchanged: list[str] = []
    for path, text in sorted(outputs.items()):
        relative = path.relative_to(root).as_posix()
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        if current == text:
            unchanged.append(relative)
            continue
        if args.check:
            stale.append(relative)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            written.append(relative)

    ok = not errors and not stale
    report = {
        "status": "OK" if ok else "FAIL",
        "mode": "check" if args.check else "write",
        "written": written,
        "unchanged": unchanged,
        "stale": stale,
        "errors": errors,
    }
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        for relative in written:
            print(f"wrote    : {relative}")
        for relative in unchanged:
            print(f"unchanged: {relative}")
        for relative in stale:
            print(f"STALE    : {relative} (run scripts/generate_hook_manifests.py)", file=sys.stderr)
        for error in errors:
            print(f"error    : {error}", file=sys.stderr)
        print(f"HOOK_MANIFESTS={'OK' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
