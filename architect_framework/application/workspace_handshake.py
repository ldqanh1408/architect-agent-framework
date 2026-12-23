"""Workspace handshake binding and resume verification (SPEC_03 S03.0, SPEC_02 S02.1, P06-01)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, TamperError
from architect_framework.domain.identity import workspace_id_for

INDEX_VERSION = "aaf-run-index/v1"
EVENT_VERSION = "aaf-run-event/v2"
HANDSHAKE_VERSION = "aaf-workspace-handshake/v1"
HANDSHAKE_ERROR_CODE = "ERR-WORKSPACE-BOOTSTRAP-FAILED"


def plugin_root_for(contracts_repo: Any = None, fsm: Any = None) -> Path:
    """Resolve the active plugin root from the bound contract repository or FSM contracts directory."""
    root = getattr(contracts_repo, "root", None)
    if root is not None:
        return Path(root).resolve()
    contracts_dir = getattr(fsm, "contracts_dir", None)
    if contracts_dir is not None:
        return Path(contracts_dir).resolve().parent
    raise PipelineError(HANDSHAKE_ERROR_CODE, "plugin_root could not be resolved for workspace handshake")


def goal_digest_for(goal: str) -> str:
    """Return the deterministic SHA-256 hex digest of a run goal string."""
    return hashlib.sha256(goal.encode("utf-8")).hexdigest()


def schema_versions_for(contracts_repo: Any = None, layout: Any = None) -> dict[str, str]:
    """Collect the schema versions bound into the workspace handshake (P06-01)."""
    versions: dict[str, str] = {
        "handshake": HANDSHAKE_VERSION,
        "run_index": INDEX_VERSION,
        "run_event": EVENT_VERSION,
    }
    if layout is not None and isinstance(getattr(layout, "spec", None), Mapping) and layout.spec.get("schema_version"):
        versions["workspace_layout"] = str(layout.spec["schema_version"])
    if contracts_repo is not None and callable(getattr(contracts_repo, "load", None)):
        fsm_doc = contracts_repo.load("pipeline-fsm")
        if isinstance(fsm_doc, Mapping) and fsm_doc.get("schema_version"):
            versions["pipeline_fsm"] = str(fsm_doc["schema_version"])
    return versions


def _assert_distinct_source_and_output(source: Path, output: Path, aaf_dir: Path) -> None:
    src, out, aaf = source.resolve(), output.resolve(), aaf_dir.resolve()
    if src == out or out in src.parents or src == aaf or aaf in src.parents:
        raise PipelineError(
            HANDSHAKE_ERROR_CODE,
            f"source_root ({src.as_posix()}) must not equal or sit inside output_root ({out.as_posix()}) or {aaf.name}/",
        )


def handshake_for(workspace_root: Path | str, run_id: str, *, layout: Any = None) -> dict[str, Any] | None:
    """Return the stored handshake dictionary for ``run_id`` if present."""
    from architect_framework.application.run_identity import RunIndex

    lay = layout or layout_for(workspace_root)
    entry = RunIndex.for_layout(lay).entry(run_id)
    hs = entry.get("handshake") if isinstance(entry, Mapping) else None
    return dict(hs) if isinstance(hs, Mapping) else None


def run_profile_state(
    workspace_root: Path | str, run_id: str | None = None, *, layout: Any = None
) -> tuple[str | None, bool]:
    """Return ``(explicit_profile, needs_depth_choice)`` for the active run from its handshake."""
    from architect_framework.application.run_identity import RunIndex

    lay = layout or layout_for(workspace_root)
    resolved_id = run_id
    if not resolved_id:
        doc = read_state_json(lay.path("pipeline_state"), "pipeline_state")
        if isinstance(doc, Mapping) and doc.get("run_id"):
            resolved_id = str(doc["run_id"])
    index = RunIndex.for_layout(lay)
    entry = index.entry(resolved_id) if resolved_id else None
    if entry is None:
        runs = index.runs()
        entry = runs[-1] if runs else None
    hs = entry.get("handshake") if isinstance(entry, Mapping) else None
    if not isinstance(hs, Mapping):
        return None, False
    explicit = str(hs.get("profile") or "").strip() or None
    needs_depth = (hs.get("profile_explicit") is False) and explicit is None
    return explicit, needs_depth


def bind_handshake(
    workspace_root: Path | str,
    plugin_root: Path | str,
    run_id: str,
    *,
    goal: str = "",
    profile: str | None = None,
    source_root: Path | str | None = None,
    output_root: Path | str | None = None,
    source_snapshot: str = "",
    layout: Any = None,
    contracts_repo: Any = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Bind and persist the workspace handshake in ``RunIndex`` (S03.0, S02.1, P06-01)."""
    from architect_framework.application.run_identity import RunIndex

    ws = Path(workspace_root).resolve()
    lay = layout or layout_for(ws)
    src = Path(source_root).resolve() if source_root is not None else ws
    out = Path(output_root).resolve() if output_root is not None else lay.output_root.resolve()
    _assert_distinct_source_and_output(src, out, lay.aaf_dir)
    run_index = RunIndex.for_layout(lay)
    existing = run_index.entry(run_id)
    if existing and isinstance(existing.get("handshake"), Mapping):
        verify_handshake(ws, plugin_root, run_id, layout=lay)
    prev = existing.get("handshake") if existing and isinstance(existing.get("handshake"), Mapping) else {}
    if profile is not None:
        resolved_profile = str(profile).strip()
        profile_explicit = bool(resolved_profile)
    elif "profile_explicit" in prev:
        resolved_profile = str(prev.get("profile") or "").strip()
        profile_explicit = bool(prev.get("profile_explicit"))
    else:
        resolved_profile = ""
        profile_explicit = False
    payload: dict[str, Any] = {
        "schema_version": HANDSHAKE_VERSION,
        "plugin_root": Path(plugin_root).resolve().as_posix(),
        "source_root": src.as_posix(),
        "output_root": out.as_posix(),
        "workspace_id": workspace_id_for(ws),
        "run_id": run_id,
        "goal": goal or str(prev.get("goal") or ""),
        "goal_digest": str(prev.get("goal_digest") or "") if not goal and prev.get("goal_digest") else goal_digest_for(goal),
        "profile": resolved_profile,
        "profile_explicit": profile_explicit,
        "source_snapshot": source_snapshot or str(prev.get("source_snapshot") or ""),
        "schema_versions": schema_versions_for(contracts_repo, lay),
    }
    state = str(existing.get("state") or "UNINITIALIZED") if existing else "UNINITIALIZED"
    run_index.upsert(run_id, state=state, handshake=payload, trace_id=trace_id)
    return payload


def verify_handshake(
    workspace_root: Path | str,
    plugin_root: Path | str,
    run_id: str,
    *,
    layout: Any = None,
    check_workspace_id: bool = True,
) -> dict[str, Any] | None:
    """Verify the workspace handshake on resume; refuse with a typed error on plugin_root or workspace_id mismatch."""
    ws = Path(workspace_root).resolve()
    lay = layout or layout_for(ws)
    current_plugin = Path(plugin_root).resolve().as_posix()
    current_ws_id = workspace_id_for(ws)
    ws_file = lay.path("workspace_identity")
    stored_ws_id: str | None = None
    if ws_file.is_file():
        try:
            ws_doc = json.loads(ws_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise TamperError("ERR-STATE-TAMPERED", f"Corrupt workspace identity {ws_file}: {exc}") from exc
        if not isinstance(ws_doc, Mapping):
            raise TamperError("ERR-STATE-TAMPERED", f"Workspace identity {ws_file} must be a JSON object")
        raw_id = ws_doc.get("workspace_id")
        stored_ws_id = str(raw_id) if raw_id else None
        if check_workspace_id and stored_ws_id and stored_ws_id != current_ws_id:
            raise PipelineError(
                HANDSHAKE_ERROR_CODE,
                f"workspace_id mismatch on resume: expected {stored_ws_id!r}, got {current_ws_id!r}",
            )
    hs = handshake_for(ws, run_id, layout=lay)
    if hs is None:
        return None
    if hs.get("plugin_root") != current_plugin:
        raise PipelineError(
            HANDSHAKE_ERROR_CODE,
            f"plugin_root mismatch on resume: expected {hs.get('plugin_root')!r}, got {current_plugin!r}",
        )
    if stored_ws_id and hs.get("workspace_id") != stored_ws_id:
        raise PipelineError(
            HANDSHAKE_ERROR_CODE,
            f"workspace_id mismatch between workspace identity ({stored_ws_id!r}) and handshake ({hs.get('workspace_id')!r})",
        )
    if check_workspace_id and hs.get("workspace_id") != current_ws_id:
        raise PipelineError(
            HANDSHAKE_ERROR_CODE,
            f"workspace_id mismatch on resume: expected {hs.get('workspace_id')!r}, got {current_ws_id!r}",
        )
    if hs.get("run_id") != run_id:
        raise PipelineError(
            HANDSHAKE_ERROR_CODE,
            f"run_id mismatch in handshake: expected {hs.get('run_id')!r}, got {run_id!r}",
        )
    _assert_distinct_source_and_output(Path(str(hs["source_root"])), Path(str(hs["output_root"])), lay.aaf_dir)
    return hs
