"""The checkout helper must use the read-only runtime workspace check."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "onboard.py"


def test_onboard_summary_uses_singular_and_plural_file_names() -> None:
    from architect_framework.interfaces.cli.onboard_check import _sentence

    assert _sentence({"documents": 1, "code": 2, "settings": 1}) == (
        "Found 1 document file, 2 code files, 1 settings file."
    )
    assert _sentence({}) == "Found no source files yet."


def test_checkout_onboard_preserves_existing_state(tmp_path: Path) -> None:
    state = tmp_path / ".aaf"
    state.mkdir()
    (state / "active.lock").write_text("active", encoding="utf-8")
    (state / "pipeline-state.json").write_text('{"state":"unknown"}', encoding="utf-8")
    pages = tmp_path / "architecture"
    pages.mkdir()
    (pages / "design.md").write_text("# Design", encoding="utf-8")

    def snapshot() -> dict[str, bytes]:
        return {p.relative_to(tmp_path).as_posix(): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = snapshot()
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspace", str(tmp_path), "--harness", "generic", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    assert document["status"] == "SUCCESS"
    assert document["harness"] == "generic"
    assert snapshot() == before
    assert not list(tmp_path.glob(".aaf-*"))


def test_checkout_onboard_does_not_install_packages(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspace", str(tmp_path), "--install-wheel"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "install wheels separately" in result.stderr
    assert not list(tmp_path.iterdir())


def test_checkout_onboard_rejects_empty_harness(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--workspace", str(tmp_path), "--harness", ""],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["code"] == "ERR-INVALID-HARNESS"
    assert not list(tmp_path.iterdir())


def test_runtime_rejects_unknown_harness_before_any_archive(tmp_path: Path) -> None:
    state = tmp_path / ".aaf"
    state.mkdir()
    (state / "pipeline-state.json").write_text('{"state":"unknown"}', encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(tmp_path),
         "onboard", "--harness", "not-a-host", "--archive-legacy"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["code"] == "ERR-INVALID-HARNESS"
    assert (state / "pipeline-state.json").read_text(encoding="utf-8") == '{"state":"unknown"}'
    assert sorted(p.name for p in tmp_path.iterdir()) == [".aaf"]


def test_cli_reports_unicode_errors_with_utf8_stderr(tmp_path: Path) -> None:
    import os

    result = subprocess.run(
        [sys.executable, "-m", "architect_framework.interfaces.cli.main", "--workspace", str(tmp_path),
         "onboard", "--harness", "架构"],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 1
    assert "架构" in result.stderr
