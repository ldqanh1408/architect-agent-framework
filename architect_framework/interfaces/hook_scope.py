"""Write-scope and command-route enforcement of the ``pre-tool-use`` host hook (task M4-09).

Restricts worker calls (``agent_id``, ``job_id``, or ``AAF_JOB_ID``) to their live job envelope ``write_scopes``
while blocking protected runtime state, terminal-only ``approve``/``trust`` shell calls (``T-01``), Console routes/tokens
(``C-06``), and signing-key store reads (``T-05``) across all callers.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import time
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.kernel.trust_root import KeyPolicy
from architect_framework.domain.identity import workspace_id_for
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.stages.stage3_envelope import safe_job_name
from architect_framework.application.workspace_layout import WorkspaceLayout
from architect_framework.domain.errors import AafError, SecurityError
from architect_framework.interfaces import hook_protocol as _hp
from architect_framework.interfaces.bootstrap import workspace_layout_for

IMPLEMENTED_LEVEL = "blocks_out_of_scope_writes_and_authority_calls"
_PATH_KEYS = ("file_path", "notebook_path", "path", "filePath", "target_file")
_READ_TOOLS = frozenset({"read", "read_file", "notebookread", "notebook_read", "view", "view_file", "get_file"})
_PROTECTED_KEYS = ("run_lock", "run_state_seal", "lease_store", "commit_journal", "receipts_dir", "run_fsm_state", "pipeline_state", "events", "locks_dir", "stage_execution", "completion_receipt", "workspace_identity", "passkey_registry", "public_keys_dir")
_ENVELOPE_NAMES = ("task_envelope.json", "job_envelope.json")
_ALL_ARGS = frozenset({"rm", "touch", "mkdir", "rmdir", "mv", "tee", "truncate", "del", "erase", "move", "ren", "rename"})
_LAST_ARG = frozenset({"cp", "install", "ln", "copy"})
_REDIRECT = re.compile(r"^\d*>>?&?(.*)$")
_SEPARATORS = frozenset({";", "|", "&&", "||", "&"})
_JOB_ID = re.compile(r"^[A-Za-z0-9_.:-]+$")
# T-01: the approval verb, in the forms a shell command can spell it. `architect approve`, `architect-cli approve` and a
# direct `.../cli/approve.py` all approve a plan, so all three are matched; `trust` is the other terminal-only verb.
_APPROVAL_CALL = re.compile(r"(?:^|[\s;&|(])(?:architect|architect-cli|python[\w.]*)\b[^\n;&|]*\b(?:approve|trust)\b", re.IGNORECASE)
# C-06: a Console command route, or the header that authorizes one. The route shape is declared in
# contracts/console-runtime.yml (`commands.items[].route` = /api/commands/<id>), so the prefix is matched as data.
_COMMAND_ROUTE = re.compile(r"/api/commands/[\w.]+", re.IGNORECASE)
_TOKEN_HEADER = re.compile(r"x-console-token", re.IGNORECASE)
_LEGACY_WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "PowerShell", "apply_patch", "write_file", "edit_file", "shell", "exec_command", "local_shell", "pwsh", "bash", "sh", "write", "edit", "multiedit", "create_file", "replace_in_file", "notebookedit", "zsh", "cmd", "terminal"})
_WRITE_MATCHER_EXACT = _LEGACY_WRITE_TOOLS | frozenset({"str_replace_editor", "terminal_open", "terminal_send"})
_WRITE_MATCHER_TOKENS = frozenset({"write", "edit", "multiedit", "notebookedit", "bash", "powershell", "pwsh", "shell", "sh", "zsh", "cmd", "terminal", "patch", "apply_patch", "create_file", "replace_in_file", "exec_command", "local_shell", "str_replace_editor", "delete", "truncate", "rmdir", "mkdir", "unlink", "mv", "rm"})
_FILE_WRITE_TOOLS = frozenset({"write", "edit", "multiedit", "notebookedit", "apply_patch", "write_file", "edit_file", "create_file", "replace_in_file", "str_replace_editor"})
_SHELL_WRITE_TOOLS = frozenset({"bash", "powershell", "pwsh", "sh", "shell", "zsh", "cmd", "exec_command", "local_shell"})
_JOB_COMPLETE_NAME = "architect_job_complete"
_MCP_JOB_COMPLETE_RE = re.compile(r"^mcp__.*architect_job_complete", re.IGNORECASE)


class HookScopeParseError(SecurityError, ValueError):
    """Malformed payload, unparseable shell write command, or unknown write-matcher tool (``ERR-HOOK-INPUT-INVALID``)."""

    def __init__(self, code: str, message: str, details: Mapping[str, Any] | None = None) -> None:
        SecurityError.__init__(self, code, message, details)


class _Deny(Exception):
    def __init__(self, reason: str, recovery: str) -> None:
        super().__init__(reason)
        self.reason = reason
        self.recovery = recovery


def _bash_targets(command: str) -> list[str]:
    if "\x00" in command:
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", "shell command contains NUL byte")
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError as exc:
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"shell command parse error: {exc}") from exc
    targets: list[str] = []
    segment: list[str] = []
    for token in [*tokens, ";"]:
        if token in _SEPARATORS:
            targets.extend(_segment_targets(segment))
            segment = []
        else:
            segment.append(token)
    return targets


def _segment_targets(segment: list[str]) -> list[str]:
    targets: list[str] = []
    args: list[str] = []
    take_next = False
    for token in segment:
        match = _REDIRECT.match(token)
        if take_next:
            targets.append(token)
            take_next = False
        elif match and not token.startswith("-"):
            if match.group(1):
                targets.append(match.group(1))
            else:
                take_next = True
        else:
            args.append(token)
    verb = Path(args[0]).name.lower().removesuffix(".exe") if args else ""
    operands = [a for a in args[1:] if not a.startswith("-")]
    if verb in _ALL_ARGS:
        targets.extend(operands)
    elif verb in _LAST_ARG or (verb == "sed" and any(a.startswith("-i") for a in args)):
        targets.extend(operands[-1:])
    return targets


def _targets_from_args(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, Mapping):
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", "tool input must be a mapping")
    found = [str(raw[key]) for key in _PATH_KEYS if isinstance(raw.get(key), str) and raw[key].strip()]
    command = raw.get("command") or raw.get("cmd") or raw.get("script")
    if isinstance(command, list):
        command = " ".join(str(part) for part in command)
    if isinstance(command, str) and command.strip():
        found.extend(_bash_targets(command))
    for key in ("patch", "input"):
        if isinstance(raw.get(key), str):
            found.extend(re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", raw[key], re.MULTILINE))
    return found


def _targets(payload: Any) -> list[str]:
    raw = payload.tool_input if isinstance(payload, _hp.HookEvent) else _hp.raw_tool_input(payload)
    return _targets_from_args(raw)


def _is_job_complete_tool(tool_name: str) -> bool:
    if tool_name == _JOB_COMPLETE_NAME:
        return True
    parts = tool_name.split("__") if tool_name.startswith("mcp__") else []
    return len(parts) >= 3 and bool(parts[1]) and parts[-1] == _JOB_COMPLETE_NAME


def _split_tool_tokens(tool_name: str) -> list[str]:
    tokens: list[str] = []
    for chunk in re.split(r"[^A-Za-z0-9]+", tool_name):
        if chunk:
            tokens.extend(part.lower() for part in re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", chunk).split("_") if part)
    return tokens


def matches_write_matcher(tool_name: str) -> bool:
    """True when ``tool_name`` matches the write-class matcher patterns (SPEC_12 S12.1 #5)."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        return False
    lowered = tool_name.lower()
    if any(name.lower() == lowered for name in _WRITE_MATCHER_EXACT) or _MCP_JOB_COMPLETE_RE.search(tool_name) or _JOB_COMPLETE_NAME in lowered:
        return True
    tokens = _split_tool_tokens(tool_name)
    if any(tok in _WRITE_MATCHER_TOKENS for tok in tokens):
        return True
    return any(
        f"{tokens[i]}_{tokens[i + 1]}" in _WRITE_MATCHER_TOKENS
        or (i + 2 < len(tokens) and f"{tokens[i]}_{tokens[i + 1]}_{tokens[i + 2]}" in _WRITE_MATCHER_TOKENS)
        for i in range(len(tokens) - 1)
    )


def _harness_write_tools(harness: str | None, root: Path | None) -> frozenset[str]:
    if not harness:
        return _WRITE_MATCHER_EXACT
    if not harness.replace("-", "").replace("_", "").isalnum():
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"invalid harness name {harness!r}")
    path = (root or Path(__file__).resolve().parents[2]) / "contracts" / "harnesses" / f"{harness}.yml"
    if not path.is_file():
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"unknown harness descriptor {harness!r}")
    try:
        import yaml

        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"cannot read harness descriptor {harness!r}") from exc
    if not isinstance(document, Mapping):
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"harness descriptor {harness!r} must be a mapping")
    names = document.get("write_tools")
    return frozenset(n for n in names if isinstance(n, str)) if isinstance(names, list) and names else _LEGACY_WRITE_TOOLS


def is_unknown_write_matcher_tool(tool_name: str, *, harness: str | None = None, root: Path | None = None) -> bool:
    """True if ``tool_name`` is unknown to ``harness`` yet matches a write-class matcher (fail closed)."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        return False
    if _is_job_complete_tool(tool_name) or tool_name.lower() in _READ_TOOLS or tool_name in _harness_write_tools(harness, root):
        return False
    return matches_write_matcher(tool_name)


def _require_str(value: Any, label: str, *, non_empty: bool = True) -> str:
    if not isinstance(value, str) or "\x00" in value or (non_empty and not value.strip()):
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"{label} must be a non-empty string")
    return value


def validate_write_input(tool_name: str, tool_input: Any) -> None:
    """Strict type and syntax checks on write-class ``tool_input``; raises HookScopeParseError on invalid input."""
    if not isinstance(tool_input, Mapping):
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"tool_input for {tool_name!r} must be a mapping")
    for key in _PATH_KEYS:
        if key in tool_input:
            _require_str(tool_input[key], f"{key} for {tool_name!r}")
    for key in ("command", "cmd", "script"):
        if key in tool_input:
            val = tool_input[key]
            if isinstance(val, list):
                if not val:
                    raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"{key} list for {tool_name!r} is empty")
                _bash_targets(" ".join(_require_str(part, f"{key} item for {tool_name!r}") for part in val))
            else:
                _bash_targets(_require_str(val, f"{key} for {tool_name!r}"))
    for key in ("patch", "input"):
        if key in tool_input:
            _require_str(tool_input[key], f"{key} for {tool_name!r}", non_empty=False)
    lowered = tool_name.lower()
    if _is_job_complete_tool(tool_name):
        jid = tool_input.get("job_id")
        if jid is not None and (not isinstance(jid, str) or not _JOB_ID.match(jid) or ".." in jid):
            raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"job_id {jid!r} is not valid")
        return
    if lowered in _FILE_WRITE_TOOLS and not _targets_from_args(tool_input):
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"{tool_name!r} is missing a valid target path")
    if lowered in _SHELL_WRITE_TOOLS and not any(k in tool_input for k in ("command", "cmd", "script")):
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"{tool_name!r} is missing a shell command")


def _relative(raw: str, workspace: Path) -> str:
    """Workspace-relative POSIX path of ``raw``; refuses traversal, escapes and symlinks."""
    if ".." in re.split(r"[\\/]+", raw):
        raise _Deny(f"path {raw!r} contains '..'", "Use a plain path inside your declared write scope.")
    joined = Path(raw) if Path(raw).is_absolute() else workspace / raw
    lexical = Path(os.path.abspath(joined))
    try:
        PathGuard.assert_within_root(lexical, workspace)
        relative = lexical.relative_to(workspace)
    except (SecurityError, ValueError) as exc:
        raise _Deny(f"path {raw!r} escapes the workspace or is refused", "Write inside the workspace only.") from exc
    if os.path.normcase(str(lexical.resolve())) != os.path.normcase(str(lexical)):
        raise _Deny(f"path {raw!r} passes through a symlink", "Write to the real path, not through a link.")
    return relative.as_posix()


def _protected(layout: WorkspaceLayout) -> list[str]:
    return [layout.rel(key) for key in _PROTECTED_KEYS]


def _active_jobs(layout: WorkspaceLayout, explicit: str) -> list[str]:
    store = layout.path("lease_store")
    if not store.exists():
        if explicit:
            raise _Deny(f"job {explicit} holds no lease", "Step the run again to obtain a lease.")
        return []
    try:
        leases = json.loads(store.read_text(encoding="utf-8"))["leases"]
        live = [j for j, r in leases.items() if r["status"] == "active" and float(r["expires_at"]) > time.time()]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise _Deny(f"lease file {store.name} cannot be read ({type(exc).__name__})", "Run `architect repair` for this workspace, then retry.") from exc
    if explicit:
        if explicit not in live:
            raise _Deny(f"lease of job {explicit} is not active", "Step the run again to obtain a new lease.")
        return [explicit]
    return live


def _job_scopes(layout: WorkspaceLayout, job_id: str) -> list[str]:
    if not _JOB_ID.match(job_id) or ".." in job_id:
        raise _Deny(f"job id {job_id!r} is not valid", "Run `architect repair` for this workspace.")
    envelope = layout.path("jobs_dir") / job_id / "task_envelope.json"
    job_file = layout.path("job_file", name=safe_job_name(job_id))
    path = envelope if (":" not in job_id and (envelope.exists() or envelope.is_symlink() or not job_file.exists())) else job_file
    try:
        scopes = json.loads(path.read_text(encoding="utf-8"))["write_scopes"]
        if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
            raise TypeError("write_scopes is not a list of strings")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _Deny(f"task envelope of job {job_id} cannot be read ({type(exc).__name__})", "Step the run again so the server rewrites the envelope; do not write meanwhile.") from exc
    return scopes


def _norm_rel(path: str) -> str:
    return path.lower() if os.name == "nt" else path


def _check(rel: str, scopes: list[str], layout: WorkspaceLayout) -> None:
    for prefix in _protected(layout):
        if rel == prefix or rel.startswith(prefix + "/"):
            raise _Deny(f"{rel} is protected runtime state", "Runtime state changes only through the server tools.")
    rel_path = Path(rel)
    jobs_dir = layout.rel("jobs_dir")
    is_job_file = _norm_rel(rel_path.parent.as_posix()) == _norm_rel(jobs_dir) and rel_path.suffix.lower() == ".json"
    if (_norm_rel(rel).startswith(_norm_rel(layout.root_name + "/")) and _norm_rel(rel_path.name) in _ENVELOPE_NAMES) or is_job_file:
        raise _Deny(f"{rel} is a job envelope", "A worker cannot change its own envelope.")
    try:
        PathGuard.assert_write_scope(layout.workspace_root / rel, scopes, layout.workspace_root)
    except SecurityError as exc:
        raise _Deny(f"{rel} is outside the write scope of the running job {scopes}", "Write only to your page path or your job folder; ask the leader to widen the scope.") from exc


def _shell_text(payload: Any) -> str:
    """The command text of a shell tool call, whatever the host calls the field."""
    raw = (payload.tool_input if isinstance(payload, _hp.HookEvent) else _hp.raw_tool_input(payload)) or {}
    if not isinstance(raw, Mapping):
        return ""
    command = raw.get("command") or raw.get("cmd") or raw.get("script")
    if isinstance(command, list):
        command = " ".join(str(part) for part in command)
    return command if isinstance(command, str) else ""


def check_authority_call(payload: Mapping[str, Any]) -> dict[str, str] | None:
    """None to allow, or a denial when a shell call invokes terminal-only approval/trust (T-01) or Console routes/tokens (C-06)."""
    command = _shell_text(payload)
    if not command:
        return None
    if _APPROVAL_CALL.search(command):
        return {"reason": "the approval and trust verbs are terminal-only and are refused for a host agent", "recovery": "Ask the person who owns this project to run it themselves in their own terminal."}
    if _COMMAND_ROUTE.search(command) or _TOKEN_HEADER.search(command):
        return {"reason": "a Console command route and its token are not reachable from a host agent's shell", "recovery": "Ask the person to use the Console in their browser, or use your own MCP tools."}
    return None


def key_store_roots(root: Path, workspace: Path | None) -> list[Path]:
    """Directories holding private signing keys on this host per KeyPolicy (T-05)."""
    keys = KeyPolicy()
    bases: list[Path] = []
    default_xdg = str(Path.home() / ".local" / "state")
    probe = "ws-0000000000000000"  # a placeholder so the path ends in the workspace-id segment
    for workspace_id in ([probe, workspace_id_for(workspace)] if workspace is not None else [probe]):
        try:
            expanded = str(keys.key_dir(workspace_id))
        except (OSError, KeyError, ValueError):
            continue
        expanded = expanded.replace("$XDG_STATE_HOME", os.environ.get("XDG_STATE_HOME") or default_xdg)
        base = Path(expanded).expanduser().parent
        if base not in bases:
            bases.append(base)
    override = os.environ.get(keys.store_override_env or "", "")
    if keys.store_override_env and override:
        candidate = Path(override).expanduser()
        if candidate not in bases:
            bases.append(candidate)
    resolved: list[Path] = []
    for base in bases:
        try:
            candidate = base.resolve()
        except OSError:
            continue
        if candidate not in resolved:
            resolved.append(candidate)
    return resolved


def check_key_read(payload: Mapping[str, Any], workspace: Path, root: Path) -> dict[str, str] | None:
    """None to allow, or a denial when a read tool targets the signing-key store (``T-05``)."""
    value = payload.tool_name if isinstance(payload, _hp.HookEvent) else _hp.raw_tool_name(payload)
    tool = value.lower() if isinstance(value, str) else ""
    if tool and tool not in _READ_TOOLS:
        return None
    roots = key_store_roots(root, workspace)
    if not roots:
        return None
    for raw in _targets(payload):
        try:
            candidate = Path(raw if Path(raw).is_absolute() else workspace / raw).expanduser().resolve()
        except OSError:
            continue
        for store in roots:
            if candidate == store or candidate.is_relative_to(store):
                return {"reason": f"{raw} is inside the workspace signing-key store, which no tool of this product reads", "recovery": "Approvals are made by the CLI in a person's terminal; ask them to run it."}
    return None


def check_write_scope(
    payload: Mapping[str, Any] | _hp.HookEvent,
    workspace: Path,
    root: Path,
    *,
    harness: str | None = None,
) -> dict[str, str] | None:
    """None to allow, or ``{"reason", "recovery"}`` to deny; raises HookScopeParseError on malformed/unknown write inputs."""
    if isinstance(payload, _hp.HookEvent):
        tool_name, tool_input, agent_id, job_id = payload.tool_name, payload.tool_input, payload.agent_id, payload.job_id
    else:
        if not isinstance(payload, Mapping):
            raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", "hook payload must be a mapping")
        try:
            tool_name, tool_input, agent_id, job_id = _hp.extract_scope_call(payload)
        except _hp.HookInputError as exc:
            raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", str(exc)) from exc
    if isinstance(tool_name, str):
        if is_unknown_write_matcher_tool(tool_name, harness=harness, root=root):
            raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"unknown tool {tool_name!r} matches write-class matcher")
        if tool_name in _harness_write_tools(harness, root) or _is_job_complete_tool(tool_name):
            validate_write_input(tool_name, tool_input)
    authority = check_authority_call(payload)
    if authority is not None:
        return authority
    key_read = check_key_read(payload, workspace, root)
    if key_read is not None:
        return key_read
    targets = _targets(payload)
    explicit = str(job_id or os.environ.get("AAF_JOB_ID") or "")
    if not targets or not (explicit or agent_id):
        return None
    workspace = workspace.resolve()
    try:
        layout = workspace_layout_for(workspace, root)
    except (OSError, ValueError, AafError) as exc:
        raise HookScopeParseError("ERR-HOOK-INPUT-INVALID", f"workspace layout cannot be loaded ({type(exc).__name__})") from exc
    try:
        jobs = _active_jobs(layout, explicit)
        if not jobs:
            return None
        scopes = [scope for job in jobs for scope in _job_scopes(layout, job)]
        for raw in targets:
            _check(_relative(raw, workspace), scopes, layout)
    except _Deny as deny:
        return {"reason": deny.reason, "recovery": deny.recovery}
    return None
