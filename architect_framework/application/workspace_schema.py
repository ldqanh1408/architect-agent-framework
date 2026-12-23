"""Workspace runtime schema version verification (SPEC_20 S20.6, S11.3 GJ-NEG-12, DD-02)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import SchemaError, StateCorruptError

SCHEMA_ERROR_CODE = "ERR-WORKSPACE-SCHEMA-UNSUPPORTED"
NEWER_PLUGIN_MESSAGE = "This folder was used with a newer version of the plugin; update the plugin"
_VERSION_RE = re.compile(r"^([a-z0-9-]+)/v(\d+)$")


@dataclass(frozen=True)
class _SchemaSpec:
    layout_key: str
    family: str
    supported_majors: frozenset[int]
    max_major: int
    schema_ref: str | None = None

    @property
    def expected(self) -> str:
        versions = ", ".join(f"{self.family}/v{major}" for major in sorted(self.supported_majors))
        return versions


_JSON_SPECS: tuple[_SchemaSpec, ...] = (
    _SchemaSpec("workspace_identity", "aaf-workspace", frozenset({1}), 1),
    _SchemaSpec("workspace_profile", "aaf-workspace-profile", frozenset({1}), 1),
    _SchemaSpec("workspace_config", "aaf-workspace-profile", frozenset({1}), 1),
    _SchemaSpec("harness_profile", "aaf-harness-profile", frozenset({1}), 1),
    _SchemaSpec("skill_registry", "aaf-skill-registry", frozenset({1, 12}), 12),
    _SchemaSpec("pipeline_state", "aaf-pipeline-state", frozenset({1}), 1),
    _SchemaSpec(
        "run_index",
        "aaf-run-index",
        frozenset({1}),
        1,
        schema_ref="schemas/run-surface.schema.json#/$defs/run_index",
    ),
    _SchemaSpec("stage_execution", "aaf-stage-execution", frozenset({1}), 1),
    _SchemaSpec("lease_store", "aaf-lease-store", frozenset({1}), 1),
)

_EVENTS_SPEC = _SchemaSpec(
    "events",
    "aaf-run-event",
    frozenset({1, 2}),
    2,
    schema_ref="schemas/run-surface.schema.json#/$defs/journal_event",
)


def _display_name(layout: WorkspaceLayout, path: Path) -> str:
    try:
        return path.relative_to(layout.aaf_dir).as_posix()
    except ValueError:
        return path.name


def _classify_version(raw_version: Any, spec: _SchemaSpec) -> tuple[str | None, str, bool]:
    if not isinstance(raw_version, str) or not raw_version.strip():
        return "missing", "missing schema_version", False
    found = raw_version.strip()
    match = _VERSION_RE.match(found)
    if match is None:
        return "unsupported_version", found, False
    family, major_str = match.groups()
    major = int(major_str)
    if family != spec.family:
        return "family_mismatch", found, False
    if major in spec.supported_majors:
        return None, found, False
    if major > spec.max_major:
        return "newer_plugin", found, True
    return "unsupported_version", found, False


def _structural_errors(data: Mapping[str, Any], spec: _SchemaSpec, contracts_repo: Any | None) -> list[str]:
    errors: list[str] = []
    if spec.layout_key == "workspace_identity" and data.get("workspace_id") is not None:
        if not isinstance(data.get("workspace_id"), str):
            errors.append("workspace_id must be a string")
    if contracts_repo is not None and spec.schema_ref:
        errors.extend(contracts_repo.violations_against(spec.schema_ref, dict(data)))
    elif spec.layout_key == "run_index":
        runs = data.get("runs")
        if not isinstance(runs, list) or any(
            not isinstance(item, dict) or not item.get("run_id") or "started_at" not in item or not item.get("state")
            for item in runs
        ):
            errors.append("runs must be a list of run index objects with run_id, started_at, and state")
    elif spec.layout_key == "events":
        if not isinstance(data.get("event"), str) or not data["event"].strip() or "timestamp" not in data:
            errors.append("journal event requires non-empty event and timestamp")
    return errors


def _issue(file_label: str, spec: _SchemaSpec, *, reason: str, found_schema: str, newer_plugin: bool, detail: str = "") -> dict[str, Any]:
    return {
        "file": file_label,
        "kind": spec.layout_key,
        "expected_schema": spec.expected,
        "found_schema": found_schema,
        "reason": reason,
        "newer_plugin": newer_plugin,
        "detail": detail,
    }


def _check_json_spec(
    layout: WorkspaceLayout,
    spec: _SchemaSpec,
    contracts_repo: Any | None,
    *,
    raise_on_corrupt: bool,
) -> tuple[bool, dict[str, Any] | None]:
    path = layout.path(spec.layout_key)
    if not path.exists():
        return False, None
    label = _display_name(layout, path)
    if not path.is_file():
        return True, _issue(label, spec, reason="unreadable_file", found_schema="not a file", newer_plugin=False)
    try:
        data = read_state_json(path, spec.layout_key)
    except (StateCorruptError, OSError, ValueError) as exc:
        if raise_on_corrupt:
            raise
        return True, _issue(label, spec, reason="corrupt_json", found_schema="corrupt json", newer_plugin=False, detail=str(exc))
    if data is None:
        return True, None
    reason, found, is_newer = _classify_version(data.get("schema_version"), spec)
    if reason is not None:
        return True, _issue(label, spec, reason=reason, found_schema=found, newer_plugin=is_newer)
    struct_errs = _structural_errors(data, spec, contracts_repo)
    if struct_errs:
        return True, _issue(
            label,
            spec,
            reason="invalid_structure",
            found_schema=found,
            newer_plugin=False,
            detail="; ".join(struct_errs),
        )
    return True, None


def _check_events(
    layout: WorkspaceLayout,
    contracts_repo: Any | None,
    *,
    raise_on_corrupt: bool,
) -> tuple[bool, list[dict[str, Any]]]:
    path = layout.path(_EVENTS_SPEC.layout_key)
    if not path.exists():
        return False, []
    label = _display_name(layout, path)
    issues: list[dict[str, Any]] = []
    if not path.is_file():
        return True, [_issue(label, _EVENTS_SPEC, reason="unreadable_file", found_schema="not a file", newer_plugin=False)]
    try:
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        if raise_on_corrupt:
            raise StateCorruptError("ERR-STATE-CORRUPT", f"Corrupt {label}: {exc}") from exc
        return True, [_issue(label, _EVENTS_SPEC, reason="corrupt_json", found_schema="unreadable", newer_plugin=False, detail=str(exc))]
    for lineno, line in enumerate(raw_lines, start=1):
        text = line.strip()
        if not text:
            continue
        try:
            row = json.loads(text)
        except ValueError as exc:
            if raise_on_corrupt:
                raise StateCorruptError("ERR-STATE-CORRUPT", f"Corrupt JSON on line {lineno} of {label}: {exc}") from exc
            issues.append(_issue(f"{label}:{lineno}", _EVENTS_SPEC, reason="corrupt_json", found_schema="corrupt json", newer_plugin=False, detail=str(exc)))
            break
        if not isinstance(row, dict):
            if raise_on_corrupt:
                raise StateCorruptError("ERR-STATE-CORRUPT", f"Journal entry on line {lineno} of {label} must be a JSON object")
            issues.append(_issue(f"{label}:{lineno}", _EVENTS_SPEC, reason="corrupt_json", found_schema="non-object", newer_plugin=False))
            break
        reason, found, is_newer = _classify_version(row.get("schema_version"), _EVENTS_SPEC)
        if reason is not None:
            issues.append(_issue(f"{label}:{lineno}", _EVENTS_SPEC, reason=reason, found_schema=found, newer_plugin=is_newer))
            continue
        struct_errs = _structural_errors(row, _EVENTS_SPEC, contracts_repo)
        if struct_errs:
            issues.append(
                _issue(
                    f"{label}:{lineno}",
                    _EVENTS_SPEC,
                    reason="invalid_structure",
                    found_schema=found,
                    newer_plugin=False,
                    detail="; ".join(struct_errs),
                )
            )
    return True, issues


def validate_workspace_schemas(
    workspace_root: Path | str,
    contracts_repo: Any | None = None,
    *,
    raise_on_corrupt: bool = False,
) -> dict[str, Any]:
    """Read-only verification of all runtime schemas present in a workspace."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    checked: list[str] = []
    issues: list[dict[str, Any]] = []
    if not layout.aaf_dir.exists():
        return {"valid": True, "newer_plugin": False, "checked": checked, "issues": issues}

    for spec in _JSON_SPECS:
        seen, issue = _check_json_spec(layout, spec, contracts_repo, raise_on_corrupt=raise_on_corrupt)
        if seen:
            checked.append(_display_name(layout, layout.path(spec.layout_key)))
        if issue is not None:
            issues.append(issue)

    events_seen, event_issues = _check_events(layout, contracts_repo, raise_on_corrupt=raise_on_corrupt)
    if events_seen:
        checked.append(_display_name(layout, layout.path(_EVENTS_SPEC.layout_key)))
    issues.extend(event_issues)

    newer = any(bool(item.get("newer_plugin")) for item in issues)
    return {
        "valid": not issues,
        "newer_plugin": newer,
        "checked": checked,
        "issues": issues,
    }


def assert_workspace_schemas_supported(
    workspace_root: Path | str,
    contracts_repo: Any | None = None,
) -> dict[str, Any]:
    """Refuse unsupported or newer-plugin workspace schemas before writing anything."""
    report = validate_workspace_schemas(workspace_root, contracts_repo=contracts_repo, raise_on_corrupt=True)
    if report["valid"]:
        return report
    issues = report["issues"]
    summary = ", ".join(f"{item['file']} ({item['found_schema']})" for item in issues)
    if report["newer_plugin"]:
        message = f"{NEWER_PLUGIN_MESSAGE}. Incompatible schema: {summary}."
    else:
        expected = ", ".join(f"{item['file']} -> {item['expected_schema']}" for item in issues)
        message = f"Unsupported workspace schema: {summary}. Expected {expected}."
    raise SchemaError(
        SCHEMA_ERROR_CODE,
        message,
        details={
            "newer_plugin": report["newer_plugin"],
            "checked": report["checked"],
            "issues": issues,
        },
    )


__all__ = [
    "NEWER_PLUGIN_MESSAGE",
    "SCHEMA_ERROR_CODE",
    "assert_workspace_schemas_supported",
    "validate_workspace_schemas",
]
