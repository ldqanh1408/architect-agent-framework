"""Recovery guidance for a blocked or failed result (decision D-05, SPEC_07 S07.1, SPEC_18 S18.3, S18.5)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

_OBSERVE = {"cli": "architect-cli observe", "mcp": {"tool": "architect_runs_observe", "arguments": {}}}
STATE_DAMAGED_CODES = frozenset({"ERR-STATE-CORRUPT", "ERR-STATE-TAMPERED"})
_MAX_INLINE_FILES = 3


def is_runtime_path(path: str, *, control_dir: str = ".aaf") -> bool:
    """Return True when ``path`` points inside the runtime's private control folder (SPEC_18 S18.1, S18.5-1)."""
    norm = path.strip().replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm:
        return False
    parts = [part for part in norm.split("/") if part]
    return control_dir in parts


def _normalize_user_path(raw: str, *, workspace: Path | None, control_dir: str) -> str | None:
    norm = raw.strip().replace("\\", "/")
    if not norm:
        return None
    if workspace is not None:
        candidate = Path(raw.strip())
        if candidate.is_absolute():
            resolved_ws = workspace.resolve()
            resolved_cand = candidate.resolve()
            if not resolved_cand.is_relative_to(resolved_ws):
                return None
            norm = resolved_cand.relative_to(resolved_ws).as_posix()
    while norm.startswith("./"):
        norm = norm[2:]
    if not norm or is_runtime_path(norm, control_dir=control_dir):
        return None
    return norm


def user_files_from_details(
    details: Mapping[str, Any] | None,
    *,
    workspace: Path | None = None,
    code: str = "",
    control_dir: str = ".aaf",
) -> list[str]:
    """Extract workspace-relative user file paths from error/block details, never returning runtime control paths."""
    if code in STATE_DAMAGED_CODES or not isinstance(details, Mapping):
        return []
    runtime_flagged = any(
        isinstance(details.get(key), str) and is_runtime_path(str(details[key]), control_dir=control_dir)
        for key in ("relative_path", "path", "artifact")
    )
    candidates: list[str] = []
    for list_key in ("files", "failing_pages", "missing_pages"):
        seq = details.get(list_key)
        if isinstance(seq, Sequence) and not isinstance(seq, (str, bytes)):
            candidates.extend(str(item) for item in seq if isinstance(item, str))
    scalar_keys = ("relative_path", "path", "artifact") if runtime_flagged else ("file", "relative_path", "path", "artifact")
    for key in scalar_keys:
        value = details.get(key)
        if isinstance(value, str):
            candidates.append(value)
    result: list[str] = []
    for raw in candidates:
        cleaned = _normalize_user_path(raw, workspace=workspace, control_dir=control_dir)
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


def plain_recovery_words(
    catalog_errors: Mapping[str, Any],
    code: str,
    *,
    user_files: Sequence[str] = (),
) -> dict[str, Any]:
    """Build the three plain S18.3 sentences (`headline`, `progress`, `next`) and optional slash `command` for ``code``."""
    entry = catalog_errors.get(code) or {}
    words = entry.get("user_view") or {}
    if user_files:
        shown = list(user_files[:_MAX_INLINE_FILES])
        more = f" and {len(user_files) - _MAX_INLINE_FILES} more" if len(user_files) > _MAX_INLINE_FILES else ""
        file_label = ", ".join(shown) + more
    else:
        file_label = "the file"
    if code in STATE_DAMAGED_CODES:
        headline = str(words.get("headline") or "The run's saved progress is damaged.")
        affects = str(words.get("affects") or "Your pages in architecture/ are not touched.")
        next_body = str(words.get("next") or "In this chat, say repair; your pages are not touched.")
        command: str | None = None
    else:
        headline = str(words.get("headline") or "This step could not go on.")
        affects = str(words.get("affects") or "This blocks the current step; nothing was changed in your pages.")
        raw_next = str(words.get("next") or entry.get("next_action") or "Check the run status and fix the problem before continuing.")
        next_body = raw_next.replace("{file}", file_label)
        raw_cmd = words.get("command")
        command = str(raw_cmd) if isinstance(raw_cmd, str) and raw_cmd.startswith("/") else None
    return {
        "headline": headline.strip(),
        "progress": affects.strip(),
        "next": f"{next_body.strip()} (code: {code})",
        "command": command,
    }


def _named_corrupt_artifact(
    default_artifact: Any,
    code: str,
    reason: str,
    details: Mapping[str, Any] | None = None,
) -> Any:
    if code not in STATE_DAMAGED_CODES or not isinstance(default_artifact, str) or not default_artifact.endswith("/"):
        return default_artifact
    sources = [
        str((details or {}).get("relative_path") or ""),
        str((details or {}).get("path") or ""),
        str((details or {}).get("file") or ""),
        reason,
    ]
    normalized_sources = [text.replace("\\", "/") for text in sources if text]
    for normalized in normalized_sources:
        rel_match = re.search(r"(?:^|[\s/\"'(\[<])" + re.escape(default_artifact) + r"([^\s:,;\"')\]>]+)", normalized)
        if rel_match:
            return f"{default_artifact}{rel_match.group(1)}"
    for normalized in normalized_sources:
        file_match = re.search(r"([A-Za-z0-9_.-]+\.json(?:l)?)\b", normalized)
        if file_match:
            return f"{default_artifact}{file_match.group(1)}"
    return default_artifact


def recovery_for(
    contracts_repo: Any,
    code: str,
    reason: str = "",
    artifact: str | None = None,
    *,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the recovery block for ``code`` from ``contracts/error-catalog.yml``.

    A code the catalog has no recovery for still points at ``observe``, so no result is a dead end.
    """
    entry = (contracts_repo.load("error-catalog").get("errors") or {}).get(code) or {}
    steps = entry.get("recovery") or {}
    resolved_artifact = artifact or _named_corrupt_artifact(steps.get("artifact"), code, reason, details)
    return {
        "cause": {"code": code, "reason": reason, "category": entry.get("category")},
        "artifact": resolved_artifact,
        "next_command": {"cli": steps.get("cli", _OBSERVE["cli"]), "mcp": steps.get("mcp", _OBSERVE["mcp"])},
        "next_action": entry.get("next_action"),
    }


__all__ = [
    "STATE_DAMAGED_CODES",
    "is_runtime_path",
    "plain_recovery_words",
    "recovery_for",
    "user_files_from_details",
]
