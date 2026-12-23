"""CLI `config` and `skills` command handlers (S04.3, S07.3, S10.4)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

from architect_framework.application.read_models.user_view import build_user_view, error_view
from architect_framework.application.recovery import recovery_for
from architect_framework.domain.errors import AafError
from architect_framework.interfaces.bootstrap import (
    add_skill_root,
    contract_repo_for,
    decision_key_names,
    effective_skill_catalog,
    key_store_for,
    remove_skill_root,
    scaffold_skill,
)

SETTABLE = ("decision-rail", "decision-model", "document-language")


def config_error(
    code: str,
    reason: str,
    emit: Callable[[Any], None],
    workspace: Path | None = None,
    **extra: Any,
) -> int:
    plugin_root = Path(__file__).resolve().parents[3]
    emit(
        {
            "status": "ERROR",
            "code": code,
            "message": reason,
            "reason": reason,
            "recovery": recovery_for(contract_repo_for(plugin_root), code, reason),
            "user_view": error_view(workspace or Path("."), plugin_root, code),
            **extra,
        }
    )
    return 2


def config_command(
    setting: str | None,
    workspace: Path,
    words: list[str] | None = None,
    here: bool = False,
    *,
    base_url: str = "",
    model: str = "",
    from_stdin: bool = False,
    emit: Callable[[Any], None],
    failure: Callable[[AafError, Path], dict[str, Any]],
) -> int:
    """`config` prints the effective configuration of the runtime or updates a setting/key/root."""
    from architect_framework.interfaces.runtime_config import runtime_configuration

    word_list = list(words or [])
    plugin_root = Path(__file__).resolve().parents[3]
    if word_list and word_list[0] in ("add", "remove"):
        return _config_skill_root(word_list, workspace, emit, failure)
    if word_list and word_list[0] == "set":
        return _config_set(word_list[1:], workspace, here, base_url, model, emit, failure)
    if word_list and word_list[0] in ("set-key", "remove-key"):
        return _config_key(word_list[0], word_list[1:], workspace, here, from_stdin, emit, failure)
    if word_list and word_list != ["get"]:
        return config_error(
            "ERR-CONFIG-SETTING-UNKNOWN",
            f"config takes `get` or `set <setting> <value>`, not {' '.join(word_list)!r}",
            emit,
            workspace,
        )
    resolved = runtime_configuration(workspace, plugin_root)
    view = build_user_view(workspace, plugin_root)
    if setting:
        rows = [row for row in resolved["settings"] if row["setting"] == setting]
        if not rows:
            return config_error(
                "ERR-CONFIG-SETTING-UNKNOWN",
                f"no declared setting named {setting!r}",
                emit,
                workspace,
                known=[row["setting"] for row in resolved["settings"]],
            )
        emit({"status": "SUCCESS", "precedence": resolved["precedence"], "setting": rows[0], "user_view": view})
        return 0
    emit({"status": "SUCCESS", **resolved, "user_view": view})
    return 0


def _config_skill_root(
    words: list[str],
    workspace: Path,
    emit: Callable[[Any], None],
    failure: Callable[[AafError, Path], dict[str, Any]],
) -> int:
    plugin_root = Path(__file__).resolve().parents[3]
    if len(words) != 3 or words[1] != "skill-root":
        return config_error("ERR-CONFIG-SETTING-UNKNOWN", f"config {words[0]} takes `skill-root <folder>`", emit, workspace, known=["skill-root"])
    try:
        if words[0] == "add":
            written = add_skill_root(words[2])
            emit({"status": "SUCCESS", "action": "config add skill-root", "root": words[2], "written": str(written), "user_view": build_user_view(workspace, plugin_root)})
        else:
            written, removed = remove_skill_root(words[2])
            emit({"status": "SUCCESS", "action": "config remove skill-root", "root": words[2], "removed": removed, "written": str(written), "user_view": build_user_view(workspace, plugin_root)})
    except AafError as exc:
        emit(failure(exc, workspace))
        return 2
    return 0


def skills_command(
    words: list[str],
    overrides: bool,
    *,
    root: str | None = None,
    workspace: Path | None = None,
    emit: Callable[[Any], None],
) -> int:
    """`skills list [--overrides]` or `skills new <domain|archetype|task> <id> --root <path>`."""
    if words and words[0] == "new":
        return scaffold_skill(words[1:], root=root)

    ws = workspace or Path(".")
    if words not in ([], ["list"]):
        return config_error("ERR-CONFIG-SETTING-UNKNOWN", f"skills takes `list` or `new`, not {' '.join(words)!r}", emit, ws, known=["list", "new"])
    plugin_root = Path(__file__).resolve().parents[3]
    payload = effective_skill_catalog(plugin_root / "exported_skills", overrides=overrides)
    payload["user_view"] = build_user_view(ws, plugin_root)
    emit(payload)
    return 0 if payload["status"] == "SUCCESS" else 2


def _config_set(
    words: list[str],
    workspace: Path,
    here: bool,
    base_url: str,
    model: str,
    emit: Callable[[Any], None],
    failure: Callable[[AafError, Path], dict[str, Any]],
) -> int:
    from architect_framework.application.decision_rail import write_decision_model, write_rail_setting
    from architect_framework.application.document_language import normalize_language_tag, write_document_language

    if not words or words[0] not in SETTABLE:
        return config_error("ERR-CONFIG-SETTING-UNKNOWN", f"no settable setting named {words[0] if words else ''!r}", emit, workspace, known=list(SETTABLE))
    if len(words) != 2:
        return config_error("ERR-CONFIG-VALUE-INVALID", f"config set {words[0]} takes exactly one value", emit, workspace)
    scope = "workspace" if here else "user"
    value = words[1].strip().lower()
    try:
        if words[0] == "decision-rail":
            written = write_rail_setting(words[1], workspace, here=here)
        elif words[0] == "document-language":
            value = normalize_language_tag(words[1])
            written = write_document_language(value, workspace)
            scope = "workspace"
        else:
            written = write_decision_model(value, workspace, base_url=base_url, model_id=model, here=here)
    except AafError as exc:
        emit(failure(exc, workspace))
        return 2
    emit(
        {
            "status": "SUCCESS",
            "action": "config set",
            "setting": words[0],
            "value": value,
            "scope": scope,
            "written": str(written),
            "user_view": build_user_view(workspace, Path(__file__).resolve().parents[3]),
        }
    )
    return 0


def _read_key(from_stdin: bool, name: str) -> str:
    """The key from a hidden prompt, or from standard input with --stdin. There is no argument that carries it."""
    if from_stdin:
        return sys.stdin.readline().strip()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise AafError("ERR-CONFIG-VALUE-INVALID", "there is no terminal for the hidden prompt; pipe the key with --stdin")
    import getpass

    return getpass.getpass(f"{name} API key (hidden): ").strip()


def _config_key(
    action: str,
    words: list[str],
    workspace: Path,
    here: bool,
    from_stdin: bool,
    emit: Callable[[Any], None],
    failure: Callable[[AafError, Path], dict[str, Any]],
) -> int:
    keys = decision_key_names()
    if len(words) == 0 and len(keys) == 1:
        name = keys[0]
    elif len(words) == 1 and words[0] in keys:
        name = words[0]
    else:
        return config_error("ERR-CONFIG-VALUE-INVALID", f"config {action} takes an optional key name: {', '.join(keys)}", emit, workspace, known=list(keys))
    store = key_store_for(workspace)
    try:
        if action == "set-key":
            written = store.set(name, _read_key(from_stdin, name), here=here)
            emit({"status": "SUCCESS", "action": action, "name": name, "scope": "workspace" if here else "user", "written": str(written)})
        else:
            removed = store.remove(name, here=here)
            emit({"status": "SUCCESS", "action": action, "name": name, "scope": "workspace" if here else "user", "removed": removed})
    except AafError as exc:
        emit(failure(exc, workspace))
        return 2
    return 0
