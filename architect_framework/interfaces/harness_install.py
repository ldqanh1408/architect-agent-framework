"""The machine-level install of a harness that has no plugin system of its own (SPEC_18 S18.8, SPEC_23 S23.2).

DSH layers the bundle patches, the profile's own patch and then `<DSH home>/cordis.patch.yml`, the one patch every profile reads (measured on
0.2.1-rc.4, dsh-app-boot `readProfilePatches`). `install` adds one managed block to that file: the `@deepseek-ai/dsh-mcp-client` entry that
starts the Architect MCP server, once per machine. The block holds no workspace path: the server takes the folder from the session at run time (S18.8.1).

Rules: the file outside our block is never parsed for meaning, never printed and never rewritten (it may hold model keys); the diff shown is
only the changed lines; a first install of an existing file keeps a backup; uninstall removes exactly our block.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Mapping

from architect_framework.interfaces.bootstrap import harness_registry_for

BEGIN = "# >>> architect-agent-framework (managed by `architect-runtime install --harness dsh`; remove with `--uninstall`)"
END = "# <<< architect-agent-framework"
BACKUP_SUFFIX = ".aaf-backup"
ENTRY_ID = "aaf-runtime-mcp"
PLUGIN_ID = "aaf-dsh-plugin"
PLUGIN_REL = ("integrations", "dsh")


def _descriptor(harness_id: str, plugin_root: Path) -> dict[str, Any] | None:
    try:
        return dict(harness_registry_for(plugin_root, plugin_root).get(harness_id))
    except Exception:  # noqa: BLE001
        # justified: an unknown harness id is an answer of this command (UNSUPPORTED), whatever the registry raises for it
        return None


def dsh_home(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    return Path(env["DSH_HOME"]).expanduser() if env.get("DSH_HOME") else Path.home() / ".dsh"


def patch_path(harness_id: str, plugin_root: Path, env: Mapping[str, str] | None = None) -> Path:
    """`<DSH home>/cordis.patch.yml`: the descriptor's `mcp_profile.home_patch_rel` under the person's DSH home."""
    rel = ((_descriptor(harness_id, plugin_root) or {}).get("mcp_profile") or {}).get("home_patch_rel") or ".dsh/cordis.patch.yml"
    parts = Path(rel).parts[1:] if Path(rel).parts[:1] == (".dsh",) else Path(rel).parts
    return dsh_home(env).joinpath(*parts)


def _quote(text: str) -> str:
    return "'" + text.replace("\\", "/").replace("'", "''") + "'"


def _write_tools(plugin_root: Path) -> list[str]:
    """The write-class tools of the DSH descriptor: the plugin judges exactly these (SPEC_23 S23.3 #2)."""
    import yaml

    try:
        data = yaml.safe_load(plugin_root.joinpath("contracts", "harnesses", "dsh.yml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return []
    tools = data.get("write_tools") if isinstance(data, dict) else None
    return [t for t in tools if isinstance(t, str)] if isinstance(tools, list) else []


def _block(plugin_root: Path) -> str:
    launcher = plugin_root / "scripts" / "architect_runtime.py"
    lines = [
        BEGIN,
        "- insert:",
        f"    - id: {ENTRY_ID}",
        "      name: '@deepseek-ai/dsh-mcp-client'",
        "      config:",
        "        serverName: architect-runtime",
        "        transport: stdio",
        f"        command: {_quote(sys.executable)}",
        "        args:",
        f"          - {_quote(str(launcher))}",
        "          - --bootstrap",
        "          - mcp",
        "          - --harness",
        "          - dsh",
        "        env:",
        "          PYTHONUTF8: '1'",
    ]
    built = plugin_root.joinpath(*PLUGIN_REL, "lib", "index.js")
    if built.is_file():
        # The plugin loads by its file URL: a package name does not resolve from a profile folder (measured in P02-26). It gets the launcher that starts
        # architect-runtime on this machine and no folder: the session decides the folder (S18.8.1).
        lines += [
            f"    - id: {PLUGIN_ID}",
            f"      name: {_quote(built.resolve().as_uri())}",
            "      config:",
            "        launcher:",
            f"          - {_quote(sys.executable)}",
            f"          - {_quote(str(launcher))}",
            "          - --bootstrap",
        ]
        tools = _write_tools(plugin_root)
        if tools:
            lines += ["        writeTools:"] + [f"          - {_quote(t)}" for t in tools]
    lines.append(END)
    return "\n".join(lines) + "\n"


def _split(text: str) -> tuple[str, str | None, str]:
    """(before, our block, after); the block is None when the file has none."""
    pattern = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"[ \t]*(\r?\n|$)", re.S)
    found = pattern.search(text)
    return (text[: found.start()], found.group(0), text[found.end():]) if found else (text, None, "")


def _manual_lines(text: str) -> list[int]:
    """Line numbers (not the lines) where text outside our block already starts the Architect MCP server: an entry the person added by hand."""
    return [number for number, line in enumerate(text.splitlines(), 1) if "architect_runtime.py" in line and not line.lstrip().startswith("#")]


def _is_a_list(text: str) -> bool:
    """Whether appending a list item keeps the file a patch list: empty, or its first meaningful line starts a block sequence."""
    for line in text.lstrip(chr(0xFEFF)).splitlines():  # a byte order mark is not content
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped.startswith("- ") or stripped == "-"
    return True


def _diff(before: str, after: str, path: Path) -> str:
    """Only the changed lines (no context), so nothing else in the file is shown."""
    return "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"{path.name} (before)", f"{path.name} (after)", n=0))


def _unsupported(harness_id: str, descriptor: dict[str, Any] | None) -> dict[str, Any] | None:
    if descriptor is None:
        return {"status": "UNSUPPORTED", "harness": harness_id, "reason": f"no harness descriptor named {harness_id!r}"}
    if descriptor.get("mcp_install") != "home_patch":
        return {"status": "UNSUPPORTED", "harness": harness_id, "reason": f"{descriptor.get('display_name', harness_id)} installs the plugin itself; use its own plugin install, nothing is written here"}
    if harness_id != "dsh":
        return {
            "status": "UNSUPPORTED",
            "harness": harness_id,
            "reason": (
                f"automated home_patch installation is currently implemented only for DeepSeek Harness (dsh); "
                f"configure {descriptor.get('display_name', harness_id)} manually using docs/operator/HARNESS_ONBOARDING.md"
            ),
        }
    return None


def install(harness_id: str, *, plugin_root: Path, env: Mapping[str, str] | None = None, dry_run: bool = False) -> dict[str, Any]:
    descriptor = _descriptor(harness_id, plugin_root)
    refused = _unsupported(harness_id, descriptor)
    if refused:
        return refused
    path = patch_path(harness_id, plugin_root, env)
    existed = path.is_file()
    before = path.read_bytes().decode("utf-8") if existed else ""
    head, block, tail = _split(before)
    if block is None and re.sub(r"(?m)^\s*#.*$", "", before).strip() == "[]":
        head, tail = "", ""
    elif not _is_a_list(head + tail):
        return {
            "status": "BLOCKED",
            "code": "ERR-CONFIG-VALUE-INVALID",
            "harness": harness_id,
            "patch": str(path),
            "reason": "the profile patch is not a list of operations, so a list item cannot be added to it safely; nothing was changed",
        }
    manual = _manual_lines(head + tail)
    if manual:
        return {"status": "CONFLICT", "harness": harness_id, "patch": str(path), "manual_entry_lines": manual,
                "reason": "the patch already starts the Architect MCP server (an entry added by hand, around the lines listed); a second entry would run two servers. Remove that entry, then install again. Nothing was changed."}
    new_block = _block(plugin_root)
    if block is not None and block.replace("\r\n", "\n") == new_block:
        return {"status": "ALREADY_INSTALLED", "harness": harness_id, "patch": str(path), "backup": None, "diff": ""}
    if block is None and head and not head.endswith("\n"):
        head += "\n"
    if "\r\n" in before:
        new_block = new_block.replace("\n", "\r\n")  # the file keeps its own line endings
    after = head + new_block + tail
    diff = _diff(before, after, path)
    if dry_run:
        return {"status": "DRY_RUN", "harness": harness_id, "patch": str(path), "backup": None, "diff": diff}
    backup: Path | None = None
    if existed:
        backup = Path(str(path) + BACKUP_SUFFIX)
        if not backup.exists():
            shutil.copy2(path, backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(after.encode("utf-8"))
    return {"status": "INSTALLED", "harness": harness_id, "patch": str(path), "backup": str(backup) if backup else None, "diff": diff,
            "restore": f"architect-runtime install --harness {harness_id} --uninstall (removes the block; the backup, if any, is {backup})" if backup else f"architect-runtime install --harness {harness_id} --uninstall"}


def uninstall(harness_id: str, *, plugin_root: Path, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    refused = _unsupported(harness_id, _descriptor(harness_id, plugin_root))
    if refused:
        return refused
    path = patch_path(harness_id, plugin_root, env)
    if not path.is_file():
        return {"status": "NOT_INSTALLED", "harness": harness_id, "patch": str(path), "backup": None}
    before = path.read_bytes().decode("utf-8")
    head, block, tail = _split(before)
    if block is None:
        return {"status": "NOT_INSTALLED", "harness": harness_id, "patch": str(path), "backup": None}
    rest = head + tail
    backup = Path(str(path) + BACKUP_SUFFIX)
    kept: Path | None = None
    if backup.exists():
        if backup.read_bytes().decode("utf-8") == rest:
            backup.unlink()  # the file is back to what it was before the install
        else:
            kept = backup  # the person changed the file since: their edits stay, and so does the backup
    if rest.strip() == "" and not kept:
        path.unlink()
    else:
        path.write_bytes(rest.encode("utf-8"))
    return {"status": "UNINSTALLED", "harness": harness_id, "patch": str(path), "backup": str(kept) if kept else None, "diff": _diff(before, rest, path)}


def dsh_version(executable: str | None) -> str | None:
    """The installed DSH version, read from its package.json beside the launcher: the process is not started."""
    if not executable:
        return None
    try:
        start = Path(executable).resolve()
    except OSError:
        return None
    for folder in [start.parent, *start.parents][:5]:
        for candidate in (folder / "node_modules" / "@deepseek-ai" / "dsh" / "package.json", folder / "@deepseek-ai" / "dsh" / "package.json"):
            if candidate.is_file():
                try:
                    return str(json.loads(candidate.read_text(encoding="utf-8")).get("version") or "") or None
                except (OSError, ValueError):
                    return None
    return None


def status(harness_id: str, *, plugin_root: Path, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What doctor reports for an install of a harness without a plugin system: detected, version, MCP entry, hooks."""
    env = os.environ if env is None else env
    descriptor = _descriptor(harness_id, plugin_root) or {}
    path = patch_path(harness_id, plugin_root, env)
    executable = shutil.which("dsh") if harness_id == "dsh" else None
    configured, entry = False, None
    if path.is_file():
        try:
            head, block, tail = _split(path.read_bytes().decode("utf-8"))
        except OSError:
            head, block, tail = "", None, ""
        entry = "managed block" if block is not None else "entry added by hand" if _manual_lines(head + tail) else None
        configured = entry is not None
    plugin_package = plugin_root.joinpath(*PLUGIN_REL, "package.json")
    plugin_version = None
    if plugin_package.is_file():
        try:
            plugin_version = str(json.loads(plugin_package.read_text(encoding="utf-8")).get("version") or "") or None
        except (OSError, ValueError):
            plugin_version = None
    plugin_configured = False
    if path.is_file():
        try:
            plugin_configured = PLUGIN_ID in (_split(path.read_bytes().decode("utf-8"))[1] or "")
        except OSError:
            plugin_configured = False
    by = "dsh on PATH" if executable else "DSH_HOME" if env.get("DSH_HOME") and dsh_home(env).is_dir() else "DSH home folder" if dsh_home(env).is_dir() else None
    declared = [event for event, mode in (descriptor.get("hook_events") or {}).items() if mode not in (None, "none")]
    return {
        "harness": harness_id,
        "detected": by is not None,
        "detected_by": by,
        "version": dsh_version(executable),
        "patch": str(path),
        "mcp_server_configured": configured,
        "mcp_entry": entry,
        "plugin_configured": plugin_configured,
        "plugin_version": plugin_version if plugin_configured else None,
        "hooks": {"declared_events": declared, "registered": [], "note": f"{harness_id} has no command hooks; its enforcement point is the Cordis plugin"},
        "fix": None if configured else f"architect-runtime install --harness {harness_id}",
    }
