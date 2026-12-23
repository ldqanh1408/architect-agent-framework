"""Single read-only progress model and line renderer across MCP, CLI, and user_view (SPEC_14 S14.7, SPEC_18 S18.3, S18.5-1)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.stages.repair_impact import file_digest, pending_pages
from architect_framework.application.stages.stage3_wave import authored_pages
from architect_framework.application.workspace_layout import WorkspaceLayout
from architect_framework.domain.errors import StateCorruptError

_DP_TOKEN_RE = re.compile(r"\bDP-[A-Z0-9]+\b")
_WAVE_TOKEN_RE = re.compile(r"wave--[^\s\])\"',;]*")
_HEX_TOKEN_RE = re.compile(r"\b[0-9a-f]{12,}\b")
_RAW_JSON_RE = re.compile(r"[{\[]\s*\"[^\n]*")
_ERR_CODE_RE = re.compile(r"\bERR-[A-Z0-9]+(?:-[A-Z0-9]+)+\b")
_INTERNAL_TOOL_RE = re.compile(r"\b(?:architect-cli|architect-runtime|architect_[a-z_]+)\b")
_STAGE_NUM_RE = re.compile(r"^stage(\d+)$")
_MAX_SENT_BACK = 3


def _default_plugin_root(plugin_root: Path | str | None) -> Path:
    return Path(plugin_root).resolve() if plugin_root is not None else Path(__file__).resolve().parents[3]


def _load_contract(name: str, plugin_root: Path) -> Mapping[str, Any]:
    path = plugin_root / "contracts" / f"{name}.yml"
    loaded = app_ports.get_yaml_parser().safe_load(path.read_text(encoding="utf-8"))
    return loaded if isinstance(loaded, Mapping) else {}


def _resolve_layout(workspace_root: Path, layout: WorkspaceLayout | None, plugin_root: Path) -> WorkspaceLayout:
    if layout is not None:
        return layout
    return WorkspaceLayout(workspace_root, _load_contract("workspace-layout", plugin_root))


def _resolve_fsm(fsm_contract: Mapping[str, Any] | None, plugin_root: Path) -> Mapping[str, Any]:
    return fsm_contract if fsm_contract is not None else _load_contract("pipeline-fsm", plugin_root)


def _read_optional_dict(path: Path, label: str) -> dict[str, Any] | None:
    if not path.exists() and not path.is_symlink():
        return None
    data = read_state_json(path, label)
    if data is None:
        return None
    if not isinstance(data, dict):
        raise StateCorruptError("ERR-STATE-CORRUPT", f"{label} {path.name} must be a JSON object.")
    return data


def _read_state_and_run(layout: WorkspaceLayout) -> tuple[str, str]:
    data = _read_optional_dict(layout.path("pipeline_state"), "run_state")
    if data is None:
        return "UNINITIALIZED", ""
    raw_state = data.get("state") or data.get("current_state")
    if not isinstance(raw_state, str) or not raw_state.strip():
        raise StateCorruptError("ERR-STATE-CORRUPT", "pipeline-state is missing a valid state string.")
    run_id = str(data.get("run_id") or "")
    return raw_state.strip(), run_id


def _infer_stage(state: str, layout: WorkspaceLayout, fsm: Mapping[str, Any]) -> str:
    stage_map = fsm.get("stage_of_state") or {}
    if isinstance(stage_map, Mapping) and isinstance(stage_map.get(state), str):
        return str(stage_map[state])
    if state == "UNINITIALIZED":
        return "stage0"
    if state == "FINALIZED_DONE":
        return "stage4"
    exec_doc = _read_optional_dict(layout.path("stage_execution"), "execution_record")
    if exec_doc and isinstance(exec_doc.get("stage"), str) and _STAGE_NUM_RE.match(exec_doc["stage"]):
        return str(exec_doc["stage"])
    events_path = layout.path("events")
    if events_path.is_file() and not events_path.is_symlink():
        for raw in reversed(events_path.read_text(encoding="utf-8").splitlines()):
            if not raw.strip():
                continue
            try:
                ev = json.loads(raw)
            except ValueError as exc:
                raise StateCorruptError("ERR-STATE-CORRUPT", f"events journal is corrupt: {exc}") from exc
            if isinstance(ev, Mapping) and ev.get("event") == "state_transition":
                from_state = str(ev.get("from") or "")
                if isinstance(stage_map, Mapping) and isinstance(stage_map.get(from_state), str):
                    return str(stage_map[from_state])
    return "stage0"


def _wave_batches(layout: WorkspaceLayout) -> list[list[str]]:
    waves_dir = layout.path("waves_dir")
    if not waves_dir.is_dir() or waves_dir.is_symlink():
        return []
    batches: list[list[str]] = []
    for wave_file in sorted(waves_dir.glob("*.json")):
        batch = _read_optional_dict(wave_file, "wave_batch")
        if not batch:
            continue
        pages = [str(n["path"]) for n in (batch.get("pages") or ()) if isinstance(n, Mapping) and n.get("path")]
        if pages:
            batches.append(pages)
    return batches


def _pending_reopened(root: Path, layout: WorkspaceLayout) -> tuple[list[str], dict[str, list[str]]]:
    repair_path = layout.path("repair_state")
    if not repair_path.exists() and not repair_path.is_symlink():
        return [], {}
    repair_doc = _read_optional_dict(repair_path, "repair_state") or {}
    raw_pending = repair_doc.get("pending") if isinstance(repair_doc.get("pending"), Mapping) else {}
    reasons_by_page = {
        str(rel): [str(r) for r in (mark.get("reasons") or ())]
        for rel, mark in raw_pending.items()
        if isinstance(mark, Mapping)
    }
    try:
        app_ports.get_contract_repo()
    except RuntimeError:
        still: list[str] = []
        for rel, mark in sorted(raw_pending.items()):
            if not isinstance(mark, Mapping):
                continue
            target = root / str(rel)
            now = (file_digest(target), target.stat().st_mtime_ns) if target.is_file() else (None, None)
            if now == (mark.get("digest"), mark.get("mtime_ns")):
                still.append(str(rel))
        return still, reasons_by_page
    return pending_pages(root), reasons_by_page


def _authored_set(root: Path, layout: WorkspaceLayout, planned: list[str], pending_set: set[str]) -> set[str]:
    if not planned:
        return set()
    journal_path = layout.path("commit_journal")
    if not journal_path.is_file():
        return {p for p in planned if (root / p).is_file() and not (root / p).is_symlink()} - pending_set
    try:
        app_ports.get_contract_repo()
    except RuntimeError:
        prepared: dict[str, dict[str, str]] = {}
        recorded: dict[str, str] = {}
        for raw_line in journal_path.read_text(encoding="utf-8").splitlines():
            if not raw_line.strip():
                continue
            entry = json.loads(raw_line)
            key = str(entry.get("idempotency_key") or "")
            if entry.get("event") == "PREPARED" and isinstance(entry.get("files"), Mapping):
                prepared[key] = {Path(str(rel)).as_posix(): str(d) for rel, d in entry["files"].items()}
            elif entry.get("event") == "COMMITTED":
                recorded.update(prepared.get(key, {}))
        done: set[str] = set()
        for rel in planned:
            target = root / rel
            expected = recorded.get(rel)
            if not expected or not target.is_file() or target.is_symlink():
                continue
            raw = target.read_bytes()
            if expected in {hashlib.sha256(raw).hexdigest(), hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()}:
                done.add(rel)
        return done - pending_set
    return authored_pages(root, planned) - pending_set


def _open_interaction_kind(root: Path, layout: WorkspaceLayout, run_id: str) -> str | None:
    req_path = layout.path("interaction_requests")
    if not req_path.is_file():
        return None
    try:
        app_ports.get_contract_repo()
    except RuntimeError:
        ans_path = layout.path("interaction_answers")
        answered: set[str] = set()
        if ans_path.is_file():
            for raw in ans_path.read_text(encoding="utf-8").splitlines():
                if raw.strip():
                    row = json.loads(raw)
                    if isinstance(row, Mapping) and row.get("request_id"):
                        answered.add(str(row["request_id"]))
        open_reqs = []
        for raw in req_path.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                row = json.loads(raw)
                if isinstance(row, Mapping) and str(row.get("request_id") or "") not in answered:
                    if not run_id or not row.get("run_id") or row.get("run_id") == run_id:
                        open_reqs.append(row)
    else:
        open_reqs = [
            r for r in InteractionService(root).open_requests() if not run_id or not r.get("run_id") or r.get("run_id") == run_id
        ]
    if not open_reqs:
        return None
    return str(open_reqs[0].get("type") or "")


def _leased_jobs(layout: WorkspaceLayout, run_id: str) -> list[dict[str, Any]]:
    jobs_dir = layout.path("jobs_dir")
    if not jobs_dir.is_dir() or jobs_dir.is_symlink():
        return []
    lease_doc = _read_optional_dict(layout.path("lease_store"), "lease_store")
    leases = lease_doc.get("leases") if isinstance(lease_doc, Mapping) and isinstance(lease_doc.get("leases"), Mapping) else lease_doc
    leased: list[dict[str, Any]] = []
    for entry in sorted(jobs_dir.glob("*.json")):
        doc = _read_optional_dict(entry, "job_record")
        if not doc or doc.get("status") != "LEASED":
            continue
        if run_id and doc.get("run_id") and doc.get("run_id") != run_id:
            continue
        job_id = str(doc.get("job_id") or "")
        if isinstance(leases, Mapping) and job_id in leases and isinstance(leases[job_id], Mapping):
            if leases[job_id].get("status") != "active":
                continue
        leased.append(doc)
    return leased


def _critic_status(layout: WorkspaceLayout) -> tuple[str, dict[str, Any] | None]:
    doc = _read_optional_dict(layout.path("critic_lineage"), "critic_lineage")
    if not doc:
        return "NEEDS_CRITIC", None
    attempts = [a for a in (doc.get("attempts") or ()) if isinstance(a, Mapping)]
    if not attempts:
        return "NEEDS_CRITIC", None
    last = dict(attempts[-1])
    last_fail = next((dict(a) for a in reversed(attempts) if a.get("verdict") == "FAIL"), None)
    return str(last.get("verdict") or "NEEDS_CRITIC"), last_fail


def _waiting_on(
    root: Path, layout: WorkspaceLayout, state: str, run_id: str,
    pages_authored: int, pages_total: int, pending_count: int, critic_verdict: str,
) -> str:
    req_type = _open_interaction_kind(root, layout, run_id)
    if req_type:
        return {"APPROVAL": "plan approval", "CLARIFICATION": "your answer", "SELECTION": "your choice"}.get(
            req_type, "your input"
        )
    leased = _leased_jobs(layout, run_id)
    if leased:
        if state == "STAGE4_VERIFICATION_AND_JEV" and all(
            str(j.get("kind") or "") == "review" or str(j.get("job_id") or "").startswith("review:") for j in leased
        ):
            return "critic review"
        n = len(leased)
        return f"{n} {'job' if n == 1 else 'jobs'}"
    if state == "STAGE3_WAVE_AUTHORING":
        if pending_count > 0:
            return f"{pending_count} {'page' if pending_count == 1 else 'pages'}"
        remaining = max(0, pages_total - pages_authored)
        if remaining > 0:
            return f"{remaining} {'page' if remaining == 1 else 'pages'}"
        return "verification" if pages_total > 0 else "wave dispatch"
    if state == "STAGE4_VERIFICATION_AND_JEV":
        if critic_verdict == "PASS":
            return "finalize"
        if critic_verdict == "BLOCKED":
            return "your decision"
        return "critic review"
    return {
        "UNINITIALIZED": "run start",
        "STAGE0_PROBING": "source probe",
        "STAGE0_AWAITING_CLARIFICATION": "your answer",
        "STAGE1_HARVESTING": "harvest",
        "STAGE2_TREE_PROPOSED": "plan",
        "STAGE2_AWAITING_TREE_APPROVAL": "plan approval",
        "FINALIZED_DONE": "none",
        "STOPPED_BY_USER": "resume",
        "BLOCKED_NEEDS_HUMAN": "issue fix",
    }.get(state, "next step")


def _sanitize_s185(text: str, *, control_dir: str, fsm_states: Sequence[str]) -> str:
    cleaned = str(text or "")
    ctrl_pat = re.compile(
        r"(?:[A-Za-z]:)?[^\s(\[\"'`,;]*[\\/]" + re.escape(control_dir) + r"(?:[\\/][^\s)\[\]\"'`,;]*)?"
        + r"|" + re.escape(control_dir) + r"(?:[\\/][^\s)\[\]\"'`,;]*)?"
    )
    cleaned = ctrl_pat.sub("runtime state", cleaned)
    for st in fsm_states:
        if st and st in cleaned:
            cleaned = cleaned.replace(st, "current step")
    cleaned = _DP_TOKEN_RE.sub("decision", cleaned)
    cleaned = _WAVE_TOKEN_RE.sub("worker job", cleaned)
    cleaned = _ERR_CODE_RE.sub("", cleaned)
    cleaned = _INTERNAL_TOOL_RE.sub("runtime tool", cleaned)
    cleaned = _HEX_TOKEN_RE.sub("reference", cleaned)
    cleaned = _RAW_JSON_RE.sub("", cleaned)
    cleaned = re.sub(r"\bin\s+runtime state\b", "", cleaned)
    cleaned = re.sub(r"\bduring\s+current step\b", "", cleaned)
    cleaned = re.sub(r"\bfor\s+decision\b", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .;,-:")
    return cleaned or "review findings"


def _reason_for_sent_back(
    page: str, last_fail: Mapping[str, Any] | None, reasons_by_page: Mapping[str, list[str]],
    *, control_dir: str, fsm_states: Sequence[str],
) -> str:
    if last_fail:
        msgs = [
            str(f.get("message") or "").strip()
            for f in (last_fail.get("findings") or ())
            if isinstance(f, Mapping) and str(f.get("target_page") or "") == page and str(f.get("message") or "").strip()
        ]
        if msgs:
            return _sanitize_s185(msgs[0], control_dir=control_dir, fsm_states=fsm_states)
    raw_reasons = reasons_by_page.get(page) or []
    for raw in raw_reasons:
        if raw == "critic_finding":
            return "review findings"
        if raw.startswith("source_changed:"):
            src = _sanitize_s185(raw.split(":", 1)[1], control_dir=control_dir, fsm_states=fsm_states)
            return f"source {src} changed"
        return _sanitize_s185(raw, control_dir=control_dir, fsm_states=fsm_states)
    return "review findings"


def _wave_end_sentence(
    state: str, pages_authored: int, waves_done: int, completed_wave_sizes: Sequence[int],
    pending: Sequence[str], reasons_by_page: Mapping[str, list[str]], last_fail: Mapping[str, Any] | None,
    *, control_dir: str, fsm_states: Sequence[str],
) -> str:
    sent_back_pages = list(pending)
    if not sent_back_pages and state in ("STAGE4_VERIFICATION_AND_JEV", "BLOCKED_NEEDS_HUMAN") and last_fail:
        sent_back_pages = sorted(
            {
                str(f["target_page"])
                for f in (last_fail.get("findings") or ())
                if isinstance(f, Mapping) and f.get("target_page")
            }
        )
    if sent_back_pages and state in ("STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV", "BLOCKED_NEEDS_HUMAN"):
        items = [
            f"{page} ({_reason_for_sent_back(page, last_fail, reasons_by_page, control_dir=control_dir, fsm_states=fsm_states)})"
            for page in sent_back_pages[:_MAX_SENT_BACK]
        ]
        more = f" (+{len(sent_back_pages) - _MAX_SENT_BACK} more)" if len(sent_back_pages) > _MAX_SENT_BACK else ""
        noun = "page" if pages_authored == 1 else "pages"
        return f"Wave complete: {pages_authored} {noun} written; sent back {', '.join(items)}{more}."
    if waves_done > 0 and state in ("STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV"):
        written = completed_wave_sizes[-1] if completed_wave_sizes else pages_authored
        noun = "page" if written == 1 else "pages"
        return f"Wave {waves_done} complete: {written} {noun} written, none sent back."
    return ""


def render_progress_line(progress: Mapping[str, Any], *, wave_sentence: str = "") -> str:
    """Render the single cross-surface progress line without banners or capability strings."""
    stage = str(progress.get("stage") or "stage0")
    match = _STAGE_NUM_RE.match(stage)
    stage_label = f"Stage {match.group(1)}" if match else "Stage 0"
    base = (
        f"{stage_label} · {int(progress.get('pages_authored') or 0)}/{int(progress.get('pages_total') or 0)} pages"
        f" · wave {int(progress.get('waves_done') or 0)}/{int(progress.get('waves_total') or 0)}"
        f" · waiting on: {progress.get('waiting_on') or 'next step'}"
    )
    return f"{base}. {wave_sentence}" if wave_sentence else base


def build_progress(
    workspace_root: Path | str,
    *,
    plugin_root: Path | str | None = None,
    layout: WorkspaceLayout | None = None,
    fsm_contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only progress model `{stage, state, pages_authored, pages_total, waves_done, waves_total, waiting_on}` + line."""
    root = Path(workspace_root).resolve()
    resolved_plugin = _default_plugin_root(plugin_root)
    ws_layout = _resolve_layout(root, layout, resolved_plugin)
    fsm = _resolve_fsm(fsm_contract, resolved_plugin)
    fsm_states = [str(s) for s in (fsm.get("states") or ())]

    state, run_id = _read_state_and_run(ws_layout)
    stage = _infer_stage(state, ws_layout, fsm)
    preview = _read_optional_dict(ws_layout.path("tree_preview"), "tree_preview")
    wave_batches = _wave_batches(ws_layout)

    planned: list[str] = []
    if preview:
        seen_paths: set[str] = set()
        for node in preview.get("nodes") or ():
            if isinstance(node, Mapping) and node.get("path"):
                rel = str(node["path"])
                if rel not in seen_paths:
                    seen_paths.add(rel)
                    planned.append(rel)
    elif wave_batches:
        seen_paths = set()
        for batch in wave_batches:
            for rel in batch:
                if rel not in seen_paths:
                    seen_paths.add(rel)
                    planned.append(rel)

    pending, reasons_by_page = _pending_reopened(root, ws_layout)
    pending_set = set(pending)
    authored = _authored_set(root, ws_layout, planned, pending_set)
    pages_total = len(planned)
    pages_authored = len(authored)

    completed_wave_sizes: list[int] = []
    if wave_batches:
        waves_total = len(wave_batches)
        for batch in wave_batches:
            if all(p in authored for p in batch):
                completed_wave_sizes.append(len(batch))
        waves_done = len(completed_wave_sizes)
    elif preview:
        totals = preview.get("totals") if isinstance(preview.get("totals"), Mapping) else {}
        waves_total = int(totals.get("waves") or 0)
        waves_done = waves_total if (waves_total > 0 and pages_total > 0 and pages_authored >= pages_total and not pending_set) else 0
    else:
        waves_total = 0
        waves_done = 0

    critic_verdict, last_fail = _critic_status(ws_layout)
    waiting_on = _waiting_on(root, ws_layout, state, run_id, pages_authored, pages_total, len(pending_set), critic_verdict)
    progress = {
        "stage": stage,
        "state": state,
        "pages_authored": pages_authored,
        "pages_total": pages_total,
        "waves_done": waves_done,
        "waves_total": waves_total,
        "waiting_on": waiting_on,
    }
    wave_sentence = _wave_end_sentence(
        state, pages_authored, waves_done, completed_wave_sizes, pending, reasons_by_page, last_fail,
        control_dir=ws_layout.aaf_dir.name, fsm_states=fsm_states,
    )
    return {"progress": progress, "line": render_progress_line(progress, wave_sentence=wave_sentence)}


def attach_progress(
    workspace_root: Path | str,
    result: Mapping[str, Any],
    *,
    plugin_root: Path | str | None = None,
    layout: WorkspaceLayout | None = None,
    fsm_contract: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Attach `progress` and `progress_line` to a tool result dictionary."""
    data = build_progress(workspace_root, plugin_root=plugin_root, layout=layout, fsm_contract=fsm_contract)
    return {**dict(result), "progress": data["progress"], "progress_line": data["line"]}


__all__ = ["attach_progress", "build_progress", "render_progress_line"]
