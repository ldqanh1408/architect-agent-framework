"""Read-only workspace record collector for `architecture/RUN-REPORT.md` (SPEC_18 S18.4)."""

from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.decision_rail import resolve_decision_model
from architect_framework.application.dispatch_strategy import helper_agent_job_counts
from architect_framework.application.document_language import read_document_language
from architect_framework.application.recovery import is_runtime_path
from architect_framework.application.run_identity import RunIndex
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError


def title_for_path(path: str) -> str:
    """Plain-language title derived from a page path."""
    stem = Path(path).stem.replace("-", " ").replace("_", " ").strip()
    return stem.title() if stem else "Overview"


def top_folder_for_path(path: str) -> str:
    """Top-level folder under architecture/ for a page path."""
    from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

    prefix = default_document_prefix()
    norm = path.replace("\\", "/").lstrip("/")
    if norm.startswith(prefix):
        norm = norm[len(prefix) :]
    return norm.split("/", 1)[0] if "/" in norm else "root"


from architect_framework.application.workspace_layout import default_run_report_rel  # noqa: E402

RUN_REPORT_REL = default_run_report_rel()

def _derive_dp_plain_labels() -> dict[str, str]:
    from architect_framework.application import ports as app_ports  # noqa: PLC0415
    from architect_framework.application.dp_registry import V1_DECISION_POINTS, load_dp_contract  # noqa: PLC0415

    repo = app_ports.get_contract_repo()
    labels: dict[str, str] = {}
    for dp_id in V1_DECISION_POINTS:
        doc = load_dp_contract(repo, dp_id)
        slug = str(doc.get("slug") or dp_id).replace("_", " ").strip()
        labels[dp_id] = slug[:1].upper() + slug[1:] if slug else dp_id
    return labels


def _derive_harness_names() -> dict[str, str]:
    from architect_framework.application import ports as app_ports  # noqa: PLC0415

    repo = app_ports.get_contract_repo()
    names: dict[str, str] = {}
    contracts_root = getattr(repo, "contracts_root", None)
    if contracts_root is None:
        contracts_root = Path(__file__).resolve().parents[3] / "contracts"
    hdir = Path(contracts_root) / "harnesses"
    if hdir.is_dir():
        for path in sorted(hdir.glob("*.yml")):
            data = repo.load_file(f"harnesses/{path.name}")
            if isinstance(data, dict):
                hid = str(data.get("id") or path.stem).strip().lower()
                display = str(data.get("display_name") or hid).strip()
                names[hid] = display
    if "claude" in names:
        names.setdefault("claude-code", names["claude"])
    return names


def _read_json_optional(path: Path, label: str) -> dict[str, Any] | None:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt {label} {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PipelineError("ERR-STATE-CORRUPT", f"{label} {path} must be a JSON object")
    return data


def _read_jsonl_optional(path: Path, label: str) -> list[dict[str, Any]]:
    if not path.is_file() or path.is_symlink():
        return []
    rows: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Unreadable {label} {path}: {exc}") from exc
    for raw in lines:
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except ValueError as exc:
            raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt {label} {path}: {exc}") from exc
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _first_h1(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Unreadable architecture page {path}: {exc}") from exc
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""


def _source_kind(rel: str) -> str:
    ext = Path(rel).suffix.lower()
    if ext in (".mmd", ".mermaid", ".puml", ".plantuml", ".iuml"):
        return "diagrams"
    if ext in (".sql", ".graphql", ".proto", ".avsc"):
        return "schema"
    if ext in (".md", ".txt", ".rst", ".adoc"):
        return "docs"
    if ext in (".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".xml"):
        return "config"
    return "code"


def _short_time(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%H:%M")
    except ValueError:
        return text[:16]


def _format_date(raw: Any) -> str:
    text = str(raw or "").strip()
    if text:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return text[:16]
    return "unknown date"


def _parse_ts(raw: Any) -> float | None:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Invalid ISO timestamp {text!r}: {exc}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _unwrap_receipt(raw: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    inner = raw.get("receipt")
    if raw.get("schema_version") == "aaf-superseded-receipt/v1" and isinstance(inner, Mapping):
        return dict(inner)
    return dict(raw)


def _source_deltas(layout: Any, receipt_id: str) -> dict[str, int]:
    doc = _read_json_optional(layout.path("change_ledger"), "change ledger") or {}
    entries = [e for e in (doc.get("changes") or ()) if isinstance(e, Mapping)]
    if not entries:
        return {"sources_added": 0, "sources_changed": 0, "sources_removed": 0}
    entry = next((e for e in reversed(entries) if receipt_id and e.get("receipt_id") == receipt_id), None)
    if entry is None:
        entry = next((e for e in reversed(entries) if e.get("status") == "OPEN"), None)
    if entry is None and not entries[-1].get("receipt_id"):
        entry = entries[-1]
    if entry is None:
        return {"sources_added": 0, "sources_changed": 0, "sources_removed": 0}
    return {
        "sources_added": len(entry.get("added") or ()),
        "sources_changed": len(entry.get("changed") or ()),
        "sources_removed": len(entry.get("removed") or ()),
    }


def _collect_decisions_and_choices(
    layout: Any,
    pages: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    dec_dir = layout.path("decisions_dir")
    taken: list[dict[str, Any]] = []
    seen_decisions: set[tuple[str, str]] = set()
    answered, fell_back, reasons = 0, 0, []
    if dec_dir.is_dir():
        for p in sorted(dec_dir.glob("*.json")):
            data = _read_json_optional(p, "decision record") or {}
            if data.get("status") != "DECIDED":
                continue
            dp = str(data.get("dp_id") or p.stem)
            dec_key = (dp, p.stem)
            if dec_key in seen_decisions:
                continue
            seen_decisions.add(dec_key)
            what = _derive_dp_plain_labels().get(dp, dp)
            src = str(data.get("decision_source") or data.get("rail") or "rule")
            if src in ("rail_a", "jev"):
                answered += 1
            reason = str(data.get("rail_fallback_reason") or "").strip()
            if reason:
                fell_back += 1
                if reason not in reasons:
                    reasons.append(reason)
            why = str(data.get("rationale") or data.get("reason") or data.get("evidence") or "matched workspace evidence")
            taken.append(
                {
                    "what": what,
                    "choice": str(data.get("choice") or ""),
                    "decided_by": src,
                    "why": why,
                    "shaped_pages": list(pages[:3]),
                }
            )
    reqs = _read_jsonl_optional(layout.path("interaction_requests"), "interaction requests")
    ans_rows = _read_jsonl_optional(layout.path("interaction_answers"), "interaction answers")
    ans_by_id = {str(a["request_id"]): a for a in ans_rows if a.get("request_id")}
    choices: list[dict[str, Any]] = []
    open_qs: list[dict[str, Any]] = []
    seen_req: set[str] = set()
    for req in reqs:
        rid = str(req.get("request_id") or "")
        if not rid or rid in seen_req:
            continue
        seen_req.add(rid)
        prompt = str(req.get("prompt_intent") or req.get("question_id") or "")
        ans = ans_by_id.get(rid)
        if ans is not None:
            opts = {
                str(o.get("option_id")): str(o.get("label") or o.get("option_id"))
                for o in (req.get("options") or ())
                if isinstance(o, Mapping)
            }
            chosen = [opts.get(str(o), str(o)) for o in (ans.get("option_ids") or ())]
            answer_text = str(ans.get("text") or "").strip() or ", ".join(chosen)
            choices.append(
                {
                    "question": prompt,
                    "answer": answer_text,
                    "when": _short_time(ans.get("answered_at") or ans.get("timestamp")),
                }
            )
        elif str(req.get("type") or "") == "CLARIFICATION":
            open_qs.append({"text": prompt, "pages": list(pages[:1])})
    return {"answered": answered, "fell_back": fell_back, "reasons": reasons}, taken, choices, open_qs


def _collect_pages(
    root: Path,
    preview: Mapping[str, Any],
    rec: Mapping[str, Any],
    prev: Mapping[str, Any] | None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    prev_digests = prev.get("page_digests") if isinstance(prev, Mapping) and isinstance(prev.get("page_digests"), Mapping) else {}
    cur_digests = rec.get("page_digests") if isinstance(rec.get("page_digests"), Mapping) else {}
    nodes_by_path = {
        str(n["path"]).replace("\\", "/"): n
        for n in (preview.get("nodes") or ())
        if isinstance(n, Mapping) and n.get("path")
    }
    ordered_paths = [p for p in nodes_by_path if p != RUN_REPORT_REL and (not cur_digests or p in cur_digests)]
    for p in sorted(cur_digests):
        norm = str(p).replace("\\", "/")
        if norm != RUN_REPORT_REL and norm not in ordered_paths:
            ordered_paths.append(norm)
    pages: list[dict[str, Any]] = []
    added = changed = unchanged = 0
    for rel in ordered_paths:
        node = nodes_by_path.get(rel) or {}
        title = _first_h1(root / rel) or str(node.get("title") or title_for_path(rel))
        if not prev_digests or rel not in prev_digests:
            mark, added = "new", added + 1
        elif cur_digests.get(rel) != prev_digests.get(rel):
            mark, changed = "changed", changed + 1
        else:
            mark, unchanged = "unchanged", unchanged + 1
        pages.append({"path": rel, "title": title, "change": mark, "note": str(node.get("overflow_note") or "")})
    return pages, {"pages_added": added, "pages_changed": changed, "pages_unchanged": unchanged}


def collect_run_report_records(
    workspace_root: Path | str,
    *,
    receipt: Mapping[str, Any] | None = None,
    verified: bool = True,
    failure_reason: str = "",
    state_damaged: bool = False,
    dag_report: Any = None,
    previous_receipt: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Read-only collector assembling S18.4 report records from workspace state."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    if isinstance(receipt, Mapping):
        rec: dict[str, Any] = dict(receipt)
    elif verified:
        rec = _read_json_optional(layout.path("completion_receipt"), "completion receipt") or {}
    else:
        rec = {}
    prev = _unwrap_receipt(previous_receipt)
    if prev is None and isinstance(rec.get("supersedes"), str) and rec["supersedes"]:
        prev = _unwrap_receipt(
            _read_json_optional(layout.path("receipts_dir") / f"{rec['supersedes']}.json", "prior receipt")
        )
    preview = _read_json_optional(layout.path("tree_preview"), "tree preview") or {}
    passport = _read_json_optional(layout.path("project_passport"), "project passport") or {}
    inventory = _read_json_optional(layout.path("source_inventory"), "source inventory") or {}
    lineage = _read_json_optional(layout.path("critic_lineage"), "critic lineage") or {}
    dp_cite = _read_json_optional(layout.path("reviews_dir") / "dp-cite-audit.json", "dp-cite audit") or {}
    harness_prof = _read_json_optional(layout.path("harness_profile"), "harness profile") or {}
    ws_cfg = _read_json_optional(layout.path("workspace_config"), "workspace config") or {}
    ledger = _read_json_optional(layout.path("canonical_ledger"), "canonical ledger") or {}

    pages, page_deltas = _collect_pages(root, preview, rec, prev)
    jev_summary, taken, choices, open_qs = _collect_decisions_and_choices(layout, pages)
    assumptions = [
        {
            "text": str(a.get("statement") or a.get("text") or a) if isinstance(a, Mapping) else str(a),
            "pages": list(pages[:1]),
        }
        for a in (passport.get("assumptions") or ())
        if a
    ]
    for unk in passport.get("unknowns") or ():
        txt = str(unk.get("question") or unk.get("summary") or unk) if isinstance(unk, Mapping) else str(unk)
        if txt and all(q["text"] != txt for q in open_qs):
            open_qs.append({"text": txt, "pages": list(pages[:1])})

    control_dir = layout.aaf_dir.name
    kind_counts: Counter[str] = Counter()
    for row in inventory.get("files") or ():
        if isinstance(row, Mapping):
            rel = str(row.get("rel_path") or row.get("path") or "")
            if rel and not is_runtime_path(rel, control_dir=control_dir):
                kind_counts[_source_kind(rel)] += 1
    not_read = [
        {"path": str(row["path"]).replace("\\", "/"), "reason": str(row.get("reason") or "skipped")}
        for row in (inventory.get("skipped") or ())
        if isinstance(row, Mapping) and row.get("path") and not is_runtime_path(str(row["path"]), control_dir=control_dir)
    ]
    ignored_by_folder = inventory.get("ignored_by_folder") if isinstance(inventory.get("ignored_by_folder"), Mapping) else {}
    attempts = [a for a in (lineage.get("attempts") or ()) if isinstance(a, Mapping)]
    fixed_counts: Counter[str] = Counter()
    open_findings: list[dict[str, Any]] = []
    for idx, att in enumerate(attempts):
        is_last = idx == len(attempts) - 1
        for fnd in att.get("findings") or ():
            if not isinstance(fnd, Mapping):
                continue
            if is_last and (att.get("verdict") != "PASS" or not verified):
                pg = str(fnd.get("page") or fnd.get("path") or "")
                open_findings.append(
                    {
                        "page": pg,
                        "title": title_for_path(pg),
                        "line": int(fnd.get("line") or 0),
                        "severity": str(fnd.get("severity") or "major"),
                        "description": str(fnd.get("description") or fnd.get("message") or ""),
                    }
                )
            else:
                fixed_counts[str(fnd.get("kind") or fnd.get("category") or "review")] += 1
    if not verified and dag_report is not None:
        for viol in getattr(dag_report, "violations", ()) or ():
            open_findings.append({"page": "", "title": "Verification check", "line": 0, "severity": "blocker", "description": str(viol)})
    dp_cite_fixed = int(dp_cite.get("fixed_findings") or 0) if isinstance(dp_cite, Mapping) else 0
    if dp_cite_fixed > 0:
        fixed_counts["citation entailment"] += dp_cite_fixed
    for fnd in (dp_cite.get("findings") or ()) if isinstance(dp_cite, Mapping) else ():
        if not isinstance(fnd, Mapping):
            continue
        pg = str(fnd.get("page") or "")
        open_findings.append({"page": pg, "title": title_for_path(pg), "line": int(fnd.get("line") or 0), "severity": str(fnd.get("severity") or "major"), "description": str(fnd.get("description") or fnd.get("message") or "")})
    if isinstance(dp_cite, Mapping) and dp_cite.get("canary_missed") and not verified:
        open_findings.append({"page": "", "title": "Citation check", "line": 0, "severity": "blocker", "description": "Entailment check missed a canary trap, so judge answers were discarded."})
    if isinstance(dp_cite, Mapping):
        cite_reason = str(dp_cite.get("rail_fallback_reason") or "").strip()
        if cite_reason and dp_cite.get("effective_rail") == "rail_b":
            jev_summary["fell_back"] = int(jev_summary.get("fell_back") or 0) + 1
            if cite_reason not in jev_summary["reasons"]:
                jev_summary["reasons"].append(cite_reason)

    index = RunIndex.for_layout(layout)
    runs = index.runs()
    run_id = str(rec.get("run_id") or "")
    run_entry = index.entry(run_id) if run_id else None
    duration = "< 1 min"
    start_ts = _parse_ts(run_entry.get("started_at")) if isinstance(run_entry, Mapping) else None
    end_ts = _parse_ts(run_entry.get("ended_at")) if isinstance(run_entry, Mapping) else None
    if end_ts is None:
        end_ts = _parse_ts(rec.get("timestamp"))
    if start_ts is not None and end_ts is not None:
        mins = max(1, int(round((end_ts - start_ts) / 60.0)))
        duration = f"{mins} min"
    raw_harness = str(harness_prof.get("display_name") or harness_prof.get("harness_id") or "runtime")
    dm = rec.get("decision_model") if isinstance(rec.get("decision_model"), Mapping) else resolve_decision_model(root, os.environ).record()
    configured_lang = read_document_language(root)
    doc_lang = str(rec.get("document_language") or passport.get("document_language") or configured_lang or ws_cfg.get("document_language") or "en")
    receipt_jobs = rec.get("jobs")
    total_jobs: int | None = None
    jobs_dir = layout.path("jobs_dir")
    job_docs = [
        d for jf in (sorted(jobs_dir.glob("*.json")) if jobs_dir.is_dir() else ())
        if isinstance(d := _read_json_optional(jf, f"job {jf.name}"), Mapping)
    ]
    refused_hand_ins = sum(int(d.get("refusal_count") or 0) for d in job_docs)
    if isinstance(receipt_jobs, list):
        helper_jobs, total_jobs = helper_agent_job_counts(receipt_jobs)
    else:
        helper_jobs = sum(1 for _ in jobs_dir.glob("*.json")) if jobs_dir.is_dir() else 0
    dag_checks = getattr(dag_report, "checks", None) if dag_report is not None else None
    clones_check = dag_checks.get("DTG-08_no_clones") if isinstance(dag_checks, Mapping) else None
    near_dups_found = int(clones_check.get("count") or 0) if isinstance(clones_check, Mapping) else 0
    from architect_framework.application.stages.stage3_page_normalize import count_repaired_links  # noqa: PLC0415

    src_deltas = _source_deltas(layout, str(rec.get("receipt_id") or "")) if prev else None
    return {
        "project_name": str(passport.get("project_slug") or root.name),
        "verified": verified,
        "failure_reason": failure_reason,
        "state_damaged": state_damaged,
        "document_language": doc_lang,
        "run_number": max(1, len(runs)),
        "date": _format_date(rec.get("timestamp")),
        "duration": duration,
        "harness": _derive_harness_names().get(raw_harness.lower(), raw_harness),
        "depth": str(preview.get("level") or passport.get("level") or "standard"),
        "decision_model": dict(dm),
        "receipt": rec,
        "previous_receipt": prev,
        "changes": {**page_deltas, **src_deltas} if prev and src_deltas is not None else None,
        "pages": pages,
        "jev_summary": jev_summary,
        "decisions_taken": taken,
        "user_choices": choices,
        "assumptions": assumptions,
        "open_questions": open_qs,
        "sources": {
            "read_total": int(inventory.get("source_count") or sum(kind_counts.values())),
            "read_by_kind": dict(sorted(kind_counts.items())),
            "not_read": not_read,
            "ignored_total": int(inventory.get("ignored_total") or sum(int(v) for v in ignored_by_folder.values() if isinstance(v, int))),
            "ignored_by_folder": dict(ignored_by_folder),
        },
        "findings": {"fixed_total": sum(fixed_counts.values()), "fixed_by_kind": dict(sorted(fixed_counts.items())), "open": open_findings},
        "checks": {
            "diagram_nodes": int((ledger.get("metrics") or {}).get("diagram_nodes") or 0),
            "diagram_edges": int((ledger.get("metrics") or {}).get("diagram_edges") or 0),
            "table_rows": int((ledger.get("metrics") or {}).get("table_rows") or 0),
            "citations_checked": len(ledger.get("normative_clauses") or ()),
            "citations_fixed": int(fixed_counts.get("citations", 0)),
            "sections_reworked": sum(1 for a in attempts if a.get("verdict") != "PASS"),
            "overflow_pages": sum(1 for p in pages if p.get("note")),
            "near_duplicates_found": near_dups_found,
            "near_duplicates_fixed": int(fixed_counts.get("near-duplicate page", 0)),
            "links_repaired": int(fixed_counts.get("links", 0)) + count_repaired_links(root, run_id),
            "claims_checked": int(dp_cite.get("claims_checked") or 0) if isinstance(dp_cite, Mapping) else 0,
            "drift_pairs_checked": 0,
            "page_forms_by_kind": {},
            "helper_jobs": helper_jobs,
            **({"total_jobs": total_jobs} if total_jobs is not None else {}),
            "refused_hand_ins": refused_hand_ins,
            "hand_in_refusals": refused_hand_ins,
            "hand_in_reworks": sum(1 for a in attempts if a.get("verdict") != "PASS") + refused_hand_ins,
        },
    }


def summarize_finalize_view(workspace_root: Path | str) -> dict[str, Any]:
    """Build the S18.3/S18.4 Result summary + RUN-REPORT.md link for FINALIZED_DONE user_view."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    rec = _read_json_optional(layout.path("completion_receipt"), "completion receipt")
    if not isinstance(rec, Mapping):
        return {
            "result_line": "Result: NOT VERIFIED — no completion receipt found.",
            "report_rel": RUN_REPORT_REL if (root / RUN_REPORT_REL).is_file() else "",
        }
    verified = rec.get("status") == "FINALIZED_DONE" and rec.get("dag_status") == "PASS"
    pages_n = int(rec.get("verified_pages") or len(rec.get("page_digests") or ()))
    decisions_n = len(rec.get("decisions") or ())
    open_n = len(rec.get("unresolved_items") or ())
    status_word = "VERIFIED" if verified else "NOT VERIFIED"
    return {
        "result_line": f"Result: {status_word} — {pages_n} pages written, {decisions_n} decisions taken for you, {open_n} open items.",
        "report_rel": RUN_REPORT_REL,
    }


if False:  # pragma: no cover
    DP_PLAIN_LABELS: dict[str, str]


def __getattr__(name: str) -> Any:
    if name == "DP_PLAIN_LABELS":
        return _derive_dp_plain_labels()
    if name == "_HARNESS_NAMES":
        return _derive_harness_names()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DP_PLAIN_LABELS",
    "RUN_REPORT_REL",
    "collect_run_report_records",
    "summarize_finalize_view",
    "title_for_path",
    "top_folder_for_path",
]
