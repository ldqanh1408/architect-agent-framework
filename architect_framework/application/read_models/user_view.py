"""`user_view`: what the person is told, built once from state the runtime holds (SPEC_18 S18.2, S18.3).

Every MCP tool result, every CLI document, the session-start hook and doctor use this one function, so the same state reads the same everywhere. The
words come from `contracts/pipeline-fsm.yml` (`pending` rows for the states that wait on the person, `plain_states` for the others); nothing is
composed here. A runtime path, a state id, a decision id or a job id never reaches these texts (rule 1).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import ports as app_ports
from architect_framework.application.read_models.plan_summary import (
    enrich_plan_totals,
    format_plan_summary_sentence,
)
from architect_framework.application.read_models.progress import build_progress
from architect_framework.application.recovery import (
    STATE_DAMAGED_CODES,
    is_runtime_path,
    plain_recovery_words,
    user_files_from_details,
)
from architect_framework.application.workspace_layout import WorkspaceLayout
from architect_framework.domain.errors import AafError, PipelineError

KIND = {"APPROVAL": "approval", "CONSENT": "approval", "CLARIFICATION": "question", "SELECTION": "choice", "INFORMATION": "info"}
DAMAGED = (
    "The run's saved progress is damaged.",
    "Your pages in architecture/ are not touched.",
    "In this chat, say repair; your pages are not touched. (code: ERR-STATE-CORRUPT)",
)
MAX_NAMED_SKIPS = 5
WHAT_LEAVES_SENTENCES = (
    "On Rail A, Architect sends only redacted decision requests (the question, option ids and labels, and quoted evidence) "
    "to your configured decision endpoint; on Rail B, nothing leaves the machine through Architect. "
    "Worker and reviewer text goes wherever your harness sends it."
)


def _state_info(layout: Any) -> tuple[str | None, str | None]:
    """Return ``(state, run_id)``; ``(None, None)`` when no run exists; raises ValueError when unreadable."""
    path = layout.path("pipeline_state")
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("state unreadable") from exc
    name = data.get("state") or data.get("current_state") if isinstance(data, dict) else None
    if not isinstance(name, str):
        raise ValueError("state missing")
    run_id = str(data.get("run_id") or "") if isinstance(data, dict) else ""
    return name, (run_id or None)


def _is_runtime_rel(path: str, *, control_dir: str = ".aaf") -> bool:
    return is_runtime_path(path, control_dir=control_dir)


def _sources(layout: Any) -> tuple[str, list[str]]:
    """The run-start sentence about the sources read and skipped, and the skipped files that belong to the person (never a runtime path)."""
    path = layout.path("source_inventory")
    try:
        inventory = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        inventory = None
    if not isinstance(inventory, dict) or "source_count" not in inventory:
        return "", []
    skipped = [
        row
        for row in inventory.get("skipped") or []
        if isinstance(row, dict) and row.get("path") and not _is_runtime_rel(str(row["path"]))
    ]
    text = f"Read {inventory['source_count']} source files."
    if skipped:
        named = ", ".join(f"{row['path']} ({row.get('reason', 'skipped')})" for row in skipped[:MAX_NAMED_SKIPS])
        more = f" and {len(skipped) - MAX_NAMED_SKIPS} more" if len(skipped) > MAX_NAMED_SKIPS else ""
        text += f" Skipped {len(skipped)}: {named}{more}."
    return text, [str(row["path"]).replace("\\", "/") for row in skipped]


def _needs_you(workspace: Path, why: str) -> dict[str, Any] | None:
    from architect_framework.application.interaction_service import InteractionService

    try:
        open_requests = InteractionService(workspace).open_requests()
    except OSError:
        return None
    if not open_requests:
        return None
    request = open_requests[0]
    return {
        "request_id": request["request_id"],
        "kind": KIND.get(str(request.get("type")), "info"),
        "why": why or "This needs your decision.",
        "text": request["prompt_intent"],
        "options": [{"option_id": o["option_id"], "label": o["label"], "detail": o.get("detail", "")} for o in request.get("options") or []],
        "allow_text": bool(request.get("allow_text")),
    }


def _contract(plugin_root: Path, name: str) -> dict[str, Any]:
    return app_ports.get_yaml_parser().safe_load((plugin_root / "contracts" / name).read_text(encoding="utf-8"))


def _read_json_if_present(path: Path, label: str) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{label} unreadable") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} malformed")
    return data


def _plan_view(layout: WorkspaceLayout, state: str | None, fsm: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    if state != "STAGE2_AWAITING_TREE_APPROVAL":
        return None
    preview = _read_json_if_present(layout.path("tree_preview"), "tree preview")
    if preview is None:
        return None
    passport = _read_json_if_present(layout.path("project_passport"), "project passport")
    from architect_framework.application.stages.stage2_preview_summary import build_user_plan_view

    plan = build_user_plan_view(layout, preview, passport)
    wave_rules = (((fsm or {}).get("dispatch") or {}).get("wave") or {}).get("task_graph")
    return enrich_plan_totals(plan, preview, workspace_root=layout.workspace_root, wave_rules=wave_rules)


def _included_user_sources(layout: WorkspaceLayout) -> list[str]:
    inventory = _read_json_if_present(layout.path("source_inventory"), "source inventory")
    if not isinstance(inventory, dict):
        return []
    control_dir = layout.aaf_dir.name
    files: list[str] = []
    for row in inventory.get("files") or []:
        if not isinstance(row, dict):
            continue
        raw = str(row.get("rel_path") or row.get("path") or "").replace("\\", "/")
        while raw.startswith("./"):
            raw = raw[2:]
        if raw and not is_runtime_path(raw, control_dir=control_dir) and raw not in files:
            files.append(raw)
    return files


def _latest_blocked_event(layout: WorkspaceLayout, run_id: str | None) -> dict[str, Any] | None:
    events_path = layout.path("events")
    if not events_path.is_file():
        return None
    latest: dict[str, Any] | None = None
    try:
        lines = events_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError("events unreadable") from exc
    for raw in lines:
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError as exc:
            raise ValueError("events corrupt") from exc
        if (
            isinstance(row, dict)
            and row.get("event") == "state_transition"
            and row.get("to") == "BLOCKED_NEEDS_HUMAN"
            and (not run_id or not row.get("run_id") or row.get("run_id") == run_id)
        ):
            latest = row
    return latest


def _active_block(layout: WorkspaceLayout, state: str | None, run_id: str | None) -> dict[str, Any] | None:
    """Read active blocker metadata for BLOCKED_NEEDS_HUMAN without writing state (SPEC_18 S18.3)."""
    if state != "BLOCKED_NEEDS_HUMAN":
        return None
    event = _latest_blocked_event(layout, run_id)
    blocked_dir = layout.path("blocked_dir")
    markers = sorted(p.stem for p in blocked_dir.glob("*.json") if p.is_file()) if blocked_dir.is_dir() else []
    event_marker = str(event.get("marker") or "").strip() if event else ""
    marker_name = event_marker if event_marker in markers else (markers[0] if markers else event_marker)
    marker_doc = _read_json_if_present(layout.path("blocked_marker", name=marker_name), "blocked marker") if marker_name in markers else None
    has_event_block = bool(event and event.get("fsm_event") == "BLOCKED" and event.get("code"))
    if not has_event_block and not marker_doc:
        return None
    code = str(
        (event.get("code") if has_event_block else None)
        or (marker_doc or {}).get("code")
        or ("ERR-STAGE-PRECONDITION-FAILED" if marker_name.endswith("-precondition") else "ERR-STAGE-EVIDENCE-BLOCKED")
    )
    control_dir = layout.aaf_dir.name
    files = user_files_from_details(marker_doc, workspace=layout.workspace_root, code=code, control_dir=control_dir)
    if isinstance(marker_doc, Mapping) and isinstance(marker_doc.get("stray_paths"), list):
        for path in user_files_from_details({"files": marker_doc["stray_paths"]}, workspace=layout.workspace_root, code=code, control_dir=control_dir):
            if path not in files:
                files.append(path)
    for path in user_files_from_details(event, workspace=layout.workspace_root, code=code, control_dir=control_dir):
        if path not in files:
            files.append(path)
    if not files and code == "ERR-STAGE-EVIDENCE-BLOCKED":
        files = _included_user_sources(layout)
    raw_stray = marker_doc.get("stray_paths") if isinstance(marker_doc, Mapping) and isinstance(marker_doc.get("stray_paths"), list) else []
    out_rel = layout.output_root.relative_to(layout.workspace_root).as_posix()
    editor_page_write = (
        code == "ERR-UNAUTHORIZED-WRITE"
        and bool(files)
        and (not raw_stray or len(raw_stray) == len(files))
        and all(f.startswith(f"{out_rel}/") for f in files)
    )
    return {"code": code, "files": files, "editor_page_write": editor_page_write}


def _editor_write_words(files: list[str], code: str) -> dict[str, Any]:
    """Plain S05.6/S18.5 user_view copy for direct editor writes to architecture pages."""
    shown = files[:MAX_NAMED_SKIPS]
    more = f" and {len(files) - MAX_NAMED_SKIPS} more" if len(files) > MAX_NAMED_SKIPS else ""
    label = ", ".join(shown) + more
    headline = "A page was edited outside the run." if len(files) == 1 else "Pages were edited outside the run."
    return {
        "headline": headline,
        "progress": f"Edited outside the run: {label}.",
        "next": f"Say resume to keep your edits; they are checked again before the run ends. (code: {code})",
        "command": None,
    }


def build_user_view(workspace: Path | str, plugin_root: Path | str) -> dict[str, Any]:
    """The view for the run in `workspace`. The words come from `plugin_root`/contracts/pipeline-fsm.yml; none are composed here."""
    workspace, plugin_root = Path(workspace), Path(plugin_root)
    layout = WorkspaceLayout(workspace, _contract(plugin_root, "workspace-layout.yml"))
    fsm = _contract(plugin_root, "pipeline-fsm.yml")
    try:
        state, run_id = _state_info(layout)
        plan = _plan_view(layout, state, fsm)
        block = _active_block(layout, state, run_id)
        progress_line = str(build_progress(workspace, plugin_root=plugin_root, layout=layout, fsm_contract=fsm)["line"])
    except (ValueError, AafError):
        return {
            "headline": DAMAGED[0],
            "progress": DAMAGED[1],
            "needs_you": None,
            "next": DAMAGED[2],
            "command": None,
            "files": [],
            "workspace": str(workspace),
        }
    if block is not None:
        if block.get("editor_page_write"):
            words = _editor_write_words(list(block["files"]), block["code"])
        else:
            catalog_errors = _contract(plugin_root, "error-catalog.yml").get("errors") or {}
            words = plain_recovery_words(catalog_errors, block["code"], user_files=block["files"])
        return {
            "headline": words["headline"],
            "progress": words["progress"],
            "needs_you": None,
            "next": words["next"],
            "command": words["command"],
            "files": list(block["files"]),
            "workspace": str(workspace.resolve()),
        }
    waiting = (fsm.get("pending") or {}).get(state or "") or {}
    phrase = waiting or (fsm.get("plain_states") or {}).get(state or "UNINITIALIZED") or {}
    sources, skipped_files = _sources(layout)
    source_note = sources if state in ("STAGE0_PROBING", "STAGE0_AWAITING_CLARIFICATION", "STAGE1_HARVESTING") else ""
    progress = " ".join(part for part in (progress_line, source_note) if part)
    next_text = phrase.get("next", "")
    if plan is not None:
        progress = " ".join(part for part in (progress, format_plan_summary_sentence(plan)) if part)
        next_text = " ".join(part for part in (next_text, str(plan.get("reject_hint") or "")) if part)
    if state == "FINALIZED_DONE":
        from architect_framework.application.read_models.run_report import summarize_finalize_view

        try:
            summary = summarize_finalize_view(workspace)
        except (ValueError, PipelineError):
            return {
                "headline": DAMAGED[0],
                "progress": DAMAGED[1],
                "needs_you": None,
                "next": DAMAGED[2],
                "command": None,
                "files": [],
                "workspace": str(workspace),
            }
        progress = " ".join(part for part in (summary["result_line"], progress) if part)
        report_rel = summary["report_rel"]
        if report_rel:
            next_text = f"Read {report_rel} for the full run report. {next_text}".strip()
            if report_rel not in skipped_files:
                skipped_files = [report_rel, *skipped_files]
    view: dict[str, Any] = {
        "headline": phrase.get("plain") or phrase.get("headline") or "",
        "progress": progress,
        "needs_you": _needs_you(workspace, waiting.get("why", "")) if state else None,
        "next": next_text,
        "command": phrase.get("slash") or None,
        "files": skipped_files,
        "workspace": str(workspace.resolve()),
    }
    if plan is not None:
        view["plan"] = plan
    return view


def error_view(workspace: Path | str, plugin_root: Path | str, code: str, details: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The view for a refused or blocked call: three plain sentences, user file if relevant, slash command if any, and trailing code (SPEC_18 S18.3, S18.5)."""
    workspace_path, plugin_path = Path(workspace), Path(plugin_root)
    layout = WorkspaceLayout(workspace_path, _contract(plugin_path, "workspace-layout.yml"))
    catalog_errors = _contract(plugin_path, "error-catalog.yml").get("errors") or {}
    user_files = user_files_from_details(details, workspace=workspace_path, code=code, control_dir=layout.aaf_dir.name)
    raw_stray = details.get("stray_paths") if isinstance(details, Mapping) and isinstance(details.get("stray_paths"), list) else []
    if raw_stray:
        for path in user_files_from_details({"files": raw_stray}, workspace=workspace_path, code=code, control_dir=layout.aaf_dir.name):
            if path not in user_files:
                user_files.append(path)
    if code in STATE_DAMAGED_CODES or code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED":
        user_files = []
    out_rel = layout.output_root.relative_to(layout.workspace_root).as_posix()
    is_editor_pages = (
        code == "ERR-UNAUTHORIZED-WRITE"
        and bool(raw_stray)
        and len(raw_stray) == len(user_files)
        and all(f.startswith(f"{out_rel}/") for f in user_files)
    )
    words = _editor_write_words(user_files, code) if is_editor_pages else plain_recovery_words(catalog_errors, code, user_files=user_files)
    headline = words["headline"]
    next_text = words["next"]
    if code == "ERR-WORKSPACE-SCHEMA-UNSUPPORTED" and isinstance(details, Mapping) and details.get("newer_plugin"):
        headline = "This folder was used with a newer version of the plugin; update the plugin."
        next_text = f"Update the plugin before starting or resuming a run here. (code: {code})"
    return {
        "headline": headline,
        "progress": words["progress"],
        "needs_you": None,
        "next": next_text,
        "command": words["command"],
        "files": user_files,
        "workspace": str(workspace_path.resolve()),
    }


def doctor_lines(report: Mapping[str, Any]) -> list[tuple[bool, str, str]]:
    """(ok, what was checked, the fix in one sentence) for each doctor check, in plain words."""
    rail = report.get("decision_rail") or {}
    lines = [
        (not (report.get("contracts") or {}).get("violations"), "The plugin's contracts are valid.", "Reinstall the plugin: a contract file is damaged."),
        ((report.get("frames") or {}).get("status") == "PASS", "The skill frames are intact.", "Reinstall the plugin: a skill frame is damaged."),
        ((report.get("secret_hygiene") or {}).get("clean", True), "No secret-like file ships with the plugin.", "Remove the secret-like file from the plugin folder."),
        (not rail.get("secrets_files"), "Your key file is private to you.", "Make the key file readable by you only, or remove it."),
        (True, WHAT_LEAVES_SENTENCES, ""),
    ]
    launcher = report.get("launcher") or {}
    if launcher.get("needs_plugin_root"):
        lines.append((bool(launcher.get("plugin_root_set")), "The plugin knows where it is installed.", "Reinstall the plugin: the host did not tell it its own folder (CLAUDE_PLUGIN_ROOT is missing)."))
    run_guard = report.get("run_guard") or {}
    if run_guard.get("marker_kind") == "none":
        lines.append((
            False,
            "Helper identity: lease only (direct page write guard is off for this host).",
            "The audit layer catches direct edits to pages; use Claude Code or DeepSeek Harness to block them before writing.",
        ))
    ws_schema = report.get("workspace_schema") or {}
    if ws_schema.get("checked") or not ws_schema.get("valid", True):
        issues = ws_schema.get("issues") or []
        failing = ", ".join(
            f"{item.get('file', '?')} ({item.get('found_schema', 'unknown')})"
            for item in issues
        )
        if ws_schema.get("newer_plugin"):
            fix_text = f"This folder was used with a newer version of the plugin; update the plugin ({failing})."
        elif failing:
            fix_text = f"Unsupported workspace schema: {failing}."
        else:
            fix_text = ""
        lines.append((bool(ws_schema.get("valid", True)), "The workspace state schemas are supported.", fix_text))
    catalog = report.get("catalog") or {}
    if catalog and catalog.get("pinned_digest"):
        has_drift = bool(catalog.get("drift"))
        lines.append((
            not has_drift,
            "The installed skill frames match this run.",
            "Installed skill frames have drifted from the run's pinned catalog; new leaves apply to new runs.",
        ))
    legacy_env = report.get("legacy_env") or {}
    if legacy_env.get("ARCHITECT_AFF_SKILLS_PATH"):
        lines.append((
            False,
            "Legacy ARCHITECT_AFF_SKILLS_PATH is set.",
            "ARCHITECT_AFF_SKILLS_PATH is no longer read; run architect-runtime config add skill-root <path>",
        ))
    packages = report.get("package_status") or {}
    modified = [k for k, v in packages.items() if (v if isinstance(v, dict) else {}).get("status") == "modified"]
    if modified:
        lines.append((
            False,
            "The skill packages match their package.yml manifests.",
            f"Modified skill package(s): {', '.join(sorted(modified))}. Warning only; user roots may be edited freely.",
        ))
    for row in report.get("harness_install") or []:
        name = "DeepSeek Harness" if row.get("harness") == "dsh" else str(row.get("harness"))
        if not row.get("detected"):
            lines.append((True, f"{name} is not on this machine, so nothing to register.", ""))
        else:
            lines.append((bool(row.get("mcp_server_configured")), f"{name} knows the Architect server.", f"Run {row.get('fix') or 'architect-runtime install'} once on this machine."))
            if row.get("harness") == "dsh" and row.get("mcp_server_configured"):
                loaded = bool(row.get("plugin_configured"))
                version = f" (version {row['plugin_version']})" if row.get("plugin_version") else ""
                lines.append((loaded, f"{name} loads the Architect plugin{version}.", f"Run {row.get('fix') or 'architect-runtime install'} again so the plugin is added."))
    jev_gates = report.get("jev_gates") or {}
    if isinstance(jev_gates, Mapping) and jev_gates.get("decision_points"):
        blocked = len(jev_gates.get("not_measured") or ()) + len(jev_gates.get("failed") or ())
        if blocked == 0:
            lines.append((True, "Offline Rail A quality gates passed for every decision point.", ""))
        else:
            lines.append((
                False,
                f"Rail A decision evaluation is not measured for {blocked} decision point(s) (Rail B fallback active).",
                "Record offline JEV answers with your key before relying on Rail A.",
            ))
    return lines


def doctor_view(report: Mapping[str, Any], view: dict[str, Any]) -> dict[str, Any]:
    """The doctor document's two extra fields: one line per check (`✓` or `✗` + the fix) and a `user_view` that says how many need attention."""
    checks = doctor_lines(report)
    failing = [(what, fix) for ok, what, fix in checks if not ok]
    lines = [("✓ " + what) if ok else ("✗ " + what + " - " + fix) for ok, what, fix in checks]
    headline = "Everything checks out." if not failing else f"{len(failing)} {'check needs' if len(failing) == 1 else 'checks need'} attention."
    return {"lines": lines, "user_view": {**view, "headline": headline, "progress": f"{len(checks) - len(failing)} of {len(checks)} checks passed.", "next": failing[0][1] if failing else view["next"]}}
