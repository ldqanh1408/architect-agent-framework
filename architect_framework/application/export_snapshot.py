"""Offline export of a run to a static, read-only snapshot folder (task M7-05, tier T2).

The snapshot is a copy to read, never a receipt and never a gate. It holds the pages (source view), the plan, a ledger
summary and the receipt status of a run in any state. Every page carries the machine-readable ``NOT_LIVE`` marker.
It has no script and no network reference. Credentials are replaced with the marker the Console uses.

The content hash is SHA-256 over the canonical file list (one ``sha256  path`` line per file, sorted by path). The
files ``snapshot.json`` and ``header.html`` carry the declared timestamp and the hash itself, so they are outside that
list; ``verify_snapshot`` re-renders the header from ``snapshot.json`` and fails on any difference.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.atomic_commit import extended
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.path_guard_rules import _strip_extended
from architect_framework.application.stages.repair_impact import RUN_REPORT_REL
from architect_framework.application.workspace_layout import WorkspaceLayout, layout_for
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError, StateCorruptError
from architect_framework.domain.utils.credential_patterns import (
    FORBIDDEN_CONTENT_PATTERNS,
    is_secret_path,
    redact_credentials,
)

MARKER = "NOT_LIVE"
MANIFEST = "snapshot.json"
HEADER = "header.html"
RUN_REPORT_OUT = "run-report.html"
UNHASHED = (MANIFEST, HEADER)
SCHEMA = "aaf-snapshot/v1"
STYLE = "body{font:15px/1.5 system-ui,sans-serif;margin:1rem auto;max-width:60rem;padding:0 1rem}pre{white-space:pre-wrap}.not-live{border:2px solid;padding:.5rem}"
_FORBIDDEN_HTML_RE = re.compile(r"<script|<link|<iframe|<img|<form|src=|href\s*=\s*['\"]?(?:https?:|//)", re.IGNORECASE)
_MARKER_META = f'<meta name="aaf-snapshot" content="{MARKER}">'
_MARKER_ATTR = f'data-aaf-marker="{MARKER}"'


def _is_secret_rel(rel_posix: str) -> bool:
    """Classify a workspace/snapshot relative path by name only, never opening it (S12.1 #2, #14)."""
    return any(is_secret_path(part) for part in Path(rel_posix).parts)


def _exists_or_link(path: Path) -> bool:
    """Return True if ``path`` exists or is a symlink/junction (using extended path on Windows)."""
    io_path = extended(path)
    return bool(io_path.exists() or io_path.is_symlink() or getattr(io_path, "is_junction", lambda: False)())


def _canonical_root(path: Path | str) -> Path:
    """Resolve ``path`` through Windows extended-length I/O and strip ``\\\\?\\`` to match PathGuard."""
    try:
        return _strip_extended(extended(_strip_extended(path)).resolve())
    except (OSError, RuntimeError) as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot resolve workspace root {path!r}: {exc}") from exc


def _raise_walk_error(exc: OSError) -> None:
    """Fail closed when directory traversal encounters an OS error during export."""
    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot inspect directory during snapshot export: {exc}") from exc


def _redact_text(text: str, marker: str) -> str:
    try:
        return app_ports.get_scanner().redact_text(text, marker)
    except RuntimeError:
        return redact_credentials(text, marker)


def _scan_domain_patterns(candidates: list[str], name: str) -> list[str]:
    return [
        f"{name} contains an unredacted credential ({pat_name})"
        for pat_name, pattern in FORBIDDEN_CONTENT_PATTERNS
        if any(pattern.search(candidate) for candidate in candidates)
    ]


def _scan_candidates(candidates: list[str], name: str) -> list[str]:
    found = _scan_domain_patterns(candidates, name)
    if found:
        return found
    try:
        scanner = app_ports.get_scanner()
    except RuntimeError:
        return _scan_domain_patterns(candidates, name)
    return list(dict.fromkeys(finding for candidate in candidates for finding in scanner.scan_text(candidate, name)))


def _redact_value(value: Any, marker: str) -> Any:
    """Recursively redact credential patterns inside strings before JSON/HTML serialization."""
    if isinstance(value, str):
        return _redact_text(value, marker)
    if isinstance(value, list):
        return [_redact_value(item, marker) for item in value]
    if isinstance(value, dict):
        return {(_redact_value(k, marker) if isinstance(k, str) else k): _redact_value(v, marker) for k, v in value.items()}
    return value


def _iter_strings(value: Any) -> list[str]:
    """Collect all string keys and values from a decoded JSON structure."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for elem in value for item in _iter_strings(elem)]
    if isinstance(value, dict):
        return [item for k, v in value.items() for item in (*_iter_strings(k), *_iter_strings(v))]
    return []


def _validate_export_target(
    out_dir: Path | str, workspace_root: Path | str, *, root_name: str, rel_files: tuple[str, ...] = ()
) -> Path:
    """Enforce PathGuard export boundaries and map forbidden control-dir targets to ERR-SNAPSHOT-INSIDE-AAF."""
    try:
        return PathGuard.assert_export_target(
            out_dir, workspace_root, forbid_subdirs=(root_name,), rel_files=rel_files, case_insensitive=True
        )
    except SecurityError as exc:
        if "Export target forbidden inside" in exc.message:
            raise SecurityError("ERR-SNAPSHOT-INSIDE-AAF", f"a snapshot is never written inside {root_name}") from exc
        raise


def _page(title: str, body: str, back: str) -> str:
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
        f'<meta name="aaf-snapshot" content="{MARKER}">\n<title>{html.escape(title)}</title>\n<style>{STYLE}</style></head>\n'
        f'<body><p class="not-live" data-aaf-marker="{MARKER}"><strong>{MARKER}</strong>: an offline snapshot to read. '
        "It is not a receipt and not a gate.</p>\n"
        f'<p><a href="{back}index.html">Index</a> | <a href="{back}header.html">Snapshot header</a></p>\n{body}</body></html>\n'
    )


def _json(data: Any, marker: str) -> str:
    dumped = json.dumps(_redact_value(data, marker), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return _redact_text(dumped, marker)


def _read_json(path: Path, workspace_root: Path) -> Any:
    """Read a workspace JSON state file safely; symlinks raise SecurityError, corrupt JSON raises StateCorruptError."""
    if not _exists_or_link(path):
        return None
    rel = path.relative_to(workspace_root).as_posix()
    safe_path = PathGuard.assert_import_path(rel, workspace_root)
    io_safe = extended(safe_path)
    if not io_safe.is_file():
        raise StateCorruptError("ERR-STATE-CORRUPT", f"{safe_path.name} is not a regular file")
    try:
        return json.loads(io_safe.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise StateCorruptError("ERR-STATE-CORRUPT", f"{safe_path.name} is unreadable or corrupt: {exc}") from exc


def _counts(data: Any) -> dict[str, int]:
    return {k: len(v) for k, v in sorted(data.items()) if isinstance(v, (list, dict))} if isinstance(data, dict) else {}


def _run_state(layout: WorkspaceLayout) -> str:
    """The run state of this workspace, from the same two artifacts the Console reads, in the same order.

    THE DEFECT THIS FIXES. This used to read ``run_fsm_state.json`` alone. That file is a read-only PROJECTION of
    ``pipeline-state.json``, as ``run_fsm.py`` states in its own note: pipeline-state.json is the canonical persisted
    state and run_fsm_state.json is its backward-compatible projection. The Console's ``runs`` section reads the
    CANONICAL file first (``artifact_sections.runs``), and its ``fsm`` section reads canonical ``state`` before the
    projection (``runtime_sections_run._run_state``). So the export disagreed with every screen whenever the
    projection was missing - which the product's own ``architect-cli repair`` produces, because
    ``repair_runtime_state`` quarantines each file INDEPENDENTLY and run_fsm_state.json is the one it may re-derive.
    Measured on a real workspace driven four transitions and then repaired: the screens said
    ``STAGE3_WAVE_AUTHORING`` and the export said ``UNKNOWN``.

    The order below is the screens' order, so the same workspace exports the same state it displays. A workspace with
    neither file still reports ``UNKNOWN``: "no run" is not a state the contract declares, and inventing
    ``UNINITIALIZED`` would be a claim about a run that does not exist.
    """
    canonical = _read_json(layout.path("pipeline_state"), layout.workspace_root)
    if isinstance(canonical, dict):
        state = canonical.get("state") or canonical.get("current_state")
        if isinstance(state, str) and state:
            return state
    projection = _read_json(layout.path("run_fsm_state"), layout.workspace_root)
    if isinstance(projection, dict):
        state = projection.get("current_state") or projection.get("state")
        if isinstance(state, str) and state:
            return state
    return "UNKNOWN"


def _receipt_status(layout: WorkspaceLayout) -> dict[str, Any]:
    receipt = _read_json(layout.path("completion_receipt"), layout.workspace_root)
    status: dict[str, Any] = {
        "state": _run_state(layout),
        "receipt_status": "NO_RECEIPT",
        "snapshot_verifies_receipt": False,
        "note": "Copied from the workspace. The receipt is verified by the runtime, not by this snapshot.",
    }
    if isinstance(receipt, dict):
        status["receipt_status"] = str(receipt.get("status", "UNKNOWN"))
        for key in (
            "receipt_id", "core_assurance", "specialist_assurance", "attestation_level", "verified_pages", "timestamp"
        ):
            status[key] = receipt.get(key)
    return status


def _plan(layout: WorkspaceLayout) -> dict[str, Any]:
    tree = _read_json(layout.path("tree_preview"), layout.workspace_root)
    if not isinstance(tree, dict):
        return {"present": False, "nodes": []}
    return {
        "present": True,
        "approved": tree.get("approved"),
        "node_count": tree.get("node_count"),
        "digest": tree.get("digest"),
        "nodes": tree.get("nodes", []),
    }


def _ledger_summary(layout: WorkspaceLayout) -> dict[str, Any]:
    coverage = _read_json(layout.path("coverage_ledger"), layout.workspace_root)
    return {
        "canonical_ledger": _counts(_read_json(layout.path("canonical_ledger"), layout.workspace_root)),
        "coverage": {k: coverage.get(k) for k in ("status", "metrics")} if isinstance(coverage, dict) else None,
    }


def _render_markdown_page(io_source: Path, title: str, back: str, marker: str) -> bytes:
    """Read, redact, and HTML-wrap a Markdown source file as a NOT_LIVE snapshot page."""
    text = _redact_text(io_source.read_text(encoding="utf-8", errors="replace"), marker)
    safe_title = _redact_text(title, marker)
    return _page(safe_title, f"<h1>{html.escape(safe_title)}</h1>\n<pre>{html.escape(text)}</pre>\n", back).encode("utf-8")


def _page_files(layout: WorkspaceLayout, marker: str) -> dict[str, bytes]:
    """Collect document pages under declared document roots, excluding secret paths and non-page RUN-REPORT.md (S12.1 #2/#14, S18.4)."""
    workspace = layout.workspace_root
    files: dict[str, bytes] = {}
    for root in layout.document_roots:
        base = workspace / root
        if not _exists_or_link(base):
            continue
        PathGuard.assert_import_path(root, workspace)
        io_base = extended(base)
        if not io_base.is_dir():
            continue
        root_prefix = root.strip("/")
        for dirpath, dirnames, filenames in os.walk(io_base, followlinks=False, onerror=_raise_walk_error):
            kept_dirs: list[str] = []
            dir_p = Path(dirpath)
            for dname in sorted(dirnames):
                rel_dir = f"{root_prefix}/{(dir_p / dname).relative_to(io_base).as_posix()}"
                if _is_secret_rel(rel_dir):
                    continue
                PathGuard.assert_import_path(rel_dir, workspace)
                kept_dirs.append(dname)
            dirnames[:] = kept_dirs
            for fname in sorted(filenames):
                rel_sub = (dir_p / fname).relative_to(io_base).as_posix()
                rel_ws = f"{root_prefix}/{rel_sub}"
                if _is_secret_rel(rel_ws) or not fname.endswith(".md") or rel_ws == RUN_REPORT_REL:
                    continue
                io_source = extended(PathGuard.assert_import_path(rel_ws, workspace))
                if not io_source.is_file():
                    continue
                from architect_framework.application.workspace_layout import default_document_root  # noqa: PLC0415

                rel = rel_ws if root != default_document_root() else rel_sub
                files[f"pages/{rel}.html"] = _render_markdown_page(io_source, rel, "../" * (rel.count("/") + 1), marker)
    return files


def _run_report_file(layout: WorkspaceLayout, marker: str) -> bytes | None:
    """Render non-page ``architecture/RUN-REPORT.md`` at snapshot root when present (S18.4, P06-38 M2)."""
    workspace = layout.workspace_root
    if not _exists_or_link(workspace / RUN_REPORT_REL):
        return None
    io_safe = extended(PathGuard.assert_import_path(RUN_REPORT_REL, workspace))
    if not io_safe.is_file():
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"{RUN_REPORT_REL} is not a regular file")
    return _render_markdown_page(io_safe, RUN_REPORT_REL, "", marker)


def _index(
    pages: list[str], receipt: dict[str, Any], plan: dict[str, Any], *, marker: str = MARKER, has_run_report: bool = False
) -> str:
    links = "\n".join(
        f'<li><a href="{quote(p)}">{html.escape(_redact_text(p[len("pages/") : -len(".html")], marker))}</a></li>'
        for p in pages
    )
    safe_facts = _redact_value({"state": receipt["state"], "receipt_status": receipt["receipt_status"]}, marker)
    facts = html.escape(_redact_text(json.dumps(safe_facts), marker))
    node_count = html.escape(_redact_text(str(plan.get("node_count") or 0), marker))
    report_link = f' <a href="{RUN_REPORT_OUT}">Run report</a>.' if has_run_report else ""
    body = (
        f"<h1>Run snapshot</h1>\n<p>{facts}</p>\n"
        f'<p>Plan: {node_count} nodes (<a href="plan.json">plan.json</a>). '
        f'<a href="ledger-summary.json">Ledger summary</a>. <a href="receipt-status.json">Receipt status</a>.{report_link}</p>\n'
        f"<h2>Pages ({len(pages)}, source view)</h2>\n<ul>\n{links}\n</ul>\n"
    )
    return _page("Run snapshot", body, "")


def _content_sha256(hashes: dict[str, str]) -> str:
    listing = "\n".join(f"{hashes[path]}  {path}" for path in sorted(hashes))
    return hashlib.sha256(listing.encode("utf-8")).hexdigest()


def _header(manifest: dict[str, Any]) -> str:
    body = (
        "<h1>Snapshot header</h1>\n<ul>\n"
        f"<li>Marker: <code>{html.escape(manifest['marker'])}</code> (a snapshot, not a receipt, not a gate)</li>\n"
        f"<li>Generated (UTC): <code>{html.escape(manifest['generated_at_utc'])}</code>, excluded from the hash</li>\n"
        f"<li>Content SHA-256: <code>{html.escape(manifest['content_sha256'])}</code></li>\n"
        f"<li>Files: {len(manifest['files'])}</li>\n</ul>\n"
    )
    return _page("Snapshot header", body, "")


def _hashes(files: dict[str, bytes]) -> dict[str, str]:
    return {path: hashlib.sha256(data).hexdigest() for path, data in files.items() if path not in UNHASHED}


def export_snapshot(workspace_root: Path | str, out_dir: Path | str, now: datetime) -> dict[str, Any]:
    """Write a portable, secret-free snapshot of ``workspace_root`` into new/empty ``out_dir`` (SPEC_12 S12.1 #14)."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise SchemaError("ERR-SNAPSHOT-TIMESTAMP", "the snapshot timestamp must carry a time zone")
    PathGuard.assert_export_target(out_dir, workspace_root, case_insensitive=True)
    workspace = _canonical_root(workspace_root)
    layout = layout_for(workspace)
    out = _validate_export_target(out_dir, workspace, root_name=layout.root_name)
    aaf = layout.aaf_dir
    if _exists_or_link(aaf):
        PathGuard.assert_import_path(layout.root_name, workspace)
    io_aaf = extended(aaf)
    if not io_aaf.is_dir():
        raise PipelineError("ERR-SNAPSHOT-NO-RUN", f"{workspace} has no run to export ({layout.root_name} is missing)")
    io_out = extended(out)
    try:
        if io_out.is_file() or (io_out.is_dir() and any(io_out.iterdir())):
            raise SecurityError("ERR-SNAPSHOT-NOT-EMPTY", f"{out} exists and is not an empty folder; nothing was written")
    except OSError as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot inspect export target {out!r}: {exc}") from exc
    marker = layout.redaction_marker
    receipt, plan = _receipt_status(layout), _plan(layout)
    files = _page_files(layout, marker)
    page_paths = sorted(files)
    run_report = _run_report_file(layout, marker)
    if run_report is not None:
        files[RUN_REPORT_OUT] = run_report
    files["plan.json"] = _json(plan, marker).encode("utf-8")
    files["ledger-summary.json"] = _json(_ledger_summary(layout), marker).encode("utf-8")
    files["receipt-status.json"] = _json(receipt, marker).encode("utf-8")
    files["index.html"] = _redact_text(
        _index(page_paths, receipt, plan, marker=marker, has_run_report=run_report is not None), marker
    ).encode("utf-8")
    hashes = _hashes(files)
    manifest = {
        "schema": SCHEMA,
        "marker": MARKER,
        "is_receipt": False,
        "is_gate": False,
        "generated_at_utc": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "content_sha256": _content_sha256(hashes),
        "files": hashes,
    }
    files[MANIFEST] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    files[HEADER] = _header(manifest).encode("utf-8")
    _validate_export_target(out, workspace, root_name=layout.root_name, rel_files=tuple(sorted(files)))
    current_path = ""
    try:
        for current_path, data in files.items():
            target = extended(out / current_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    except OSError as exc:
        raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Cannot write snapshot file {current_path!r}: {exc}") from exc
    return {
        "out_dir": str(out),
        "content_sha256": manifest["content_sha256"],
        "generated_at_utc": manifest["generated_at_utc"],
        "marker": MARKER,
        "page_count": len(page_paths),
        "file_count": len(files),
    }


def _scan_verified_content(root: Path, actual_names: list[str]) -> list[str]:
    """Check verified snapshot files for unredacted credentials, forbidden HTML/network refs, and NOT_LIVE markers."""
    problems: list[str] = []
    for name in actual_names:
        file_path = extended(root / name)
        try:
            text = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(f"{name} is unreadable UTF-8: {exc}")
            continue
        lower_name = name.lower()
        is_html = lower_name.endswith((".html", ".htm"))
        candidates: list[str] = [text]
        if is_html:
            candidates.append(html.unescape(text))
        elif lower_name.endswith(".json"):
            try:
                candidates.extend(_iter_strings(json.loads(text)))
            except ValueError as exc:
                problems.append(f"{name} is invalid JSON: {exc}")
        problems.extend(_scan_candidates(candidates, name))
        if is_html:
            if "<script" in text.lower():
                problems.append(f"{name} contains a script")
            elif _FORBIDDEN_HTML_RE.search(text):
                problems.append(f"{name} contains forbidden HTML or network reference")
            if _MARKER_META not in text or _MARKER_ATTR not in text:
                problems.append(f"{name} is missing the {MARKER} marker")
    return problems


def verify_snapshot(path: Path | str) -> dict[str, Any]:
    """Verify a snapshot folder against its manifest and safety boundaries (SPEC_12 S12.1 #4, #14).

    Path-boundary violations (UNC, traversal, symlinks/junctions, case collisions) raise ``SecurityError``;
    integrity, schema, HTML, and redaction failures are returned in ``problems`` with ``valid=False``.
    """
    manifest_path = PathGuard.assert_import_path(MANIFEST, path)
    root = manifest_path.parent
    io_manifest = extended(manifest_path)
    problems: list[str] = []
    if not io_manifest.is_file():
        return {"valid": False, "problems": [f"{MANIFEST} is missing"], "content_sha256": None, "marker": None}
    try:
        manifest = json.loads(io_manifest.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
            raise TypeError("manifest must be a JSON object with a 'files' mapping")
        declared = {str(k): str(v) for k, v in manifest["files"].items()}
        marker = manifest.get("marker")
        header_expected = _header(manifest)
    except (OSError, UnicodeDecodeError, ValueError, KeyError, AttributeError, TypeError) as exc:
        return {"valid": False, "problems": [f"{MANIFEST} is unreadable: {exc}"], "content_sha256": None, "marker": None}
    seen_declared: list[str] = []
    for rel_name in declared:
        PathGuard.assert_import_path(rel_name, root, existing_paths=seen_declared, case_insensitive=True)
        seen_declared.append(rel_name)
    io_header = extended(PathGuard.assert_import_path(HEADER, root, case_insensitive=True))
    if manifest.get("schema") != SCHEMA:
        problems.append(f"unsupported snapshot schema: {manifest.get('schema')!r}")
    if marker != MARKER or manifest.get("is_receipt") is not False or manifest.get("is_gate") is not False:
        problems.append(f"the manifest is not marked {MARKER} as a non-receipt, non-gate snapshot")
    io_root = extended(root)
    actual: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(
        io_root, followlinks=False, onerror=lambda exc: problems.append(f"{exc.filename or root} is unreadable: {exc}")
    ):
        dir_p = Path(dirpath)
        for dname in sorted(dirnames):
            rel_dir = (dir_p / dname).relative_to(io_root).as_posix()
            PathGuard.assert_import_path(rel_dir, root, case_insensitive=True)
        for fname in sorted(filenames):
            file_path = dir_p / fname
            rel = file_path.relative_to(io_root).as_posix()
            PathGuard.assert_import_path(rel, root, case_insensitive=True)
            if rel in UNHASHED:
                continue
            if _is_secret_rel(rel):
                problems.append(f"{rel} is a forbidden secret path")
                continue
            try:
                actual[rel] = hashlib.sha256(extended(file_path).read_bytes()).hexdigest()
            except OSError as exc:
                problems.append(f"{rel} is unreadable: {exc}")
    problems += [f"{name} is missing" for name in sorted(set(declared) - set(actual))]
    problems += [f"{name} is not in the manifest" for name in sorted(set(actual) - set(declared))]
    problems += [
        f"{name} was changed" for name in sorted(set(actual) & set(declared)) if actual[name] != declared[name]
    ]
    recomputed = _content_sha256(actual)
    if recomputed != manifest.get("content_sha256"):
        problems.append("the content hash does not match the files")
    header_ok = False
    try:
        header_ok = io_header.is_file() and io_header.read_text(encoding="utf-8") == header_expected
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{HEADER} is unreadable ({exc}); differs from the header rendered from {MANIFEST}")
    else:
        if not header_ok:
            problems.append(f"{HEADER} differs from the header rendered from {MANIFEST}")
    scan_targets = [MANIFEST, *([HEADER] if header_ok else []), *sorted(actual)]
    problems += _scan_verified_content(root, scan_targets)
    return {"valid": not problems, "problems": problems, "content_sha256": recomputed, "marker": marker}


__all__ = ["export_snapshot", "verify_snapshot"]
