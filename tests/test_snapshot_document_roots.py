"""M11-09 defect: the snapshot silently dropped every page under a declared document root.

The exporter scanned only `architecture/` while the Console read every root declared in
`contracts/console-runtime.yml` (`documents.roots` = architecture, documents). A run whose pages lived in `documents/`
exported a snapshot that verified cleanly and contained none of them - a wrong answer that passed every existing test,
because the tests only ever used `architecture/`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from architect_framework.application.export_snapshot import export_snapshot, verify_snapshot
from architect_framework.application.workspace_layout import layout_for

ROOT = Path(__file__).resolve().parents[1]


def _run_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "ws"
    (workspace / "architecture").mkdir(parents=True)
    (workspace / "documents" / "nested").mkdir(parents=True)
    (workspace / "architecture" / "overview.md").write_text("# Overview\n", encoding="utf-8")
    (workspace / "documents" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (workspace / "documents" / "nested" / "detail.md").write_text("# Detail\n", encoding="utf-8")
    layout_for(workspace).aaf_dir.mkdir(parents=True, exist_ok=True)
    return workspace


def test_the_roots_come_from_the_contract_not_from_this_module() -> None:
    """The root list is contract data; the exporter must not restate `architecture` as a fact."""
    roots = layout_for(ROOT).document_roots  # P02-07: declared in contracts/workspace-layout.yml now
    assert "architecture" in roots
    assert "documents" in roots, "the declared documents root is missing from the exporter's scan"


def test_pages_under_every_declared_root_are_exported(tmp_path: Path) -> None:
    workspace = _run_workspace(tmp_path)
    out = tmp_path / "out"
    result = export_snapshot(workspace, out, datetime.now(timezone.utc))
    pages = sorted(p.relative_to(out).as_posix() for p in (out / "pages").rglob("*.html"))
    assert result["page_count"] == 3, pages
    assert "pages/overview.md.html" in pages
    assert "pages/documents/guide.md.html" in pages
    assert "pages/documents/nested/detail.md.html" in pages


def test_the_export_with_every_root_still_verifies(tmp_path: Path) -> None:
    workspace = _run_workspace(tmp_path)
    out = tmp_path / "out"
    export_snapshot(workspace, out, datetime.now(timezone.utc))
    verdict = verify_snapshot(out)
    assert verdict["valid"], verdict["problems"]


def test_a_workspace_with_only_architecture_still_exports(tmp_path: Path) -> None:
    """The absent-root case: a run that never wrote documents/ must not fail or report a missing page."""
    workspace = tmp_path / "ws"
    (workspace / "architecture").mkdir(parents=True)
    (workspace / "architecture" / "one.md").write_text("# One\n", encoding="utf-8")
    layout_for(workspace).aaf_dir.mkdir(parents=True, exist_ok=True)
    out = tmp_path / "out"
    result = export_snapshot(workspace, out, datetime.now(timezone.utc))
    assert result["page_count"] == 1
    assert verify_snapshot(out)["valid"]


def test_a_credential_in_a_documents_page_is_redacted_too(tmp_path: Path) -> None:
    """The second root must not be a hole in the redaction the first root already had.

    The value uses the same shape `tests/test_export_snapshot.py` uses (`api_key = '<40 chars>'`), because redaction
    matches declared credential patterns - a made-up `sk-...` string is not one, and asserting on it would only prove
    that the test picked a value the redactor never claimed to catch.
    """
    workspace = _run_workspace(tmp_path)
    secret = "k" * 40
    (workspace / "documents" / "guide.md").write_text(f"# Guide\napi_key = '{secret}'\n", encoding="utf-8")
    out = tmp_path / "out"
    export_snapshot(workspace, out, datetime.now(timezone.utc))
    exported = (out / "pages" / "documents" / "guide.md.html").read_text(encoding="utf-8")
    assert secret not in exported, "a credential under documents/ reached the snapshot"
