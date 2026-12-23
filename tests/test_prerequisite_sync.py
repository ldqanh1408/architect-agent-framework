"""Prerequisite propagation and contract inventory drift checks."""

import shutil
from pathlib import Path

import pytest
import yaml

from scripts.check_contract_ledger import check_ledger
from scripts.sync_prerequisites import ADAPTER, ROOT, sync


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    for name in (
        "pyproject.toml",
        ADAPTER,
        "install.py",
        "install.sh",
        "install.ps1",
        "scripts/onboard.py",
        "scripts/build_notice.py",
        "scripts/render_language_support.py",
        ".github/workflows/ci.yml",
        "architect_framework/interfaces/runtime_config.py",
        "architect_framework/application/read_models/state_projections.py",
        "architect_framework/application/stages/stage_runner_steps.py",
    ):
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)
    return tmp_path


def test_prerequisite_refresh(checkout: Path) -> None:
    (checkout / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.99"')
    (checkout / ADAPTER).write_text('EXPECTED_VERSION = "9.8.7"')
    stale = sync(checkout, check=True)
    assert "3.99" not in (checkout / "install.sh").read_text()
    assert sync(checkout, check=False) == stale
    assert not sync(checkout, check=True)
    for source in checkout.rglob("*"):
        if not source.is_file() or source.name in {"pyproject.toml", "codegraph_adapter.py"}:
            continue
        text = source.read_text(encoding="utf-8")
        if source.name in {"install.py", "onboard.py"}:
            assert "(3, 99)" in text
        if source.name in {"install.ps1", "install.sh", "onboard.py"}:
            assert "3.99" in text
        elif source.name != "install.py":
            assert "9.8.7" in text


def test_missing_and_conflicting_pin(checkout: Path) -> None:
    adapter = checkout / ADAPTER
    adapter.unlink()
    with pytest.raises(FileNotFoundError):
        sync(checkout, check=True)
    adapter.write_text('EXPECTED_VERSION = "1.2.3"\nEXPECTED_VERSION = "1.2.4"')
    with pytest.raises(ValueError, match="EXPECTED_VERSION"):
        sync(checkout, check=False)


def test_contract_ledger(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "contracts", tmp_path / "contracts")
    check_ledger(tmp_path)
    path = tmp_path / "contracts/index.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["contracts"]["other"] = data["contracts"]["index"]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate contract path"):
        check_ledger(tmp_path)


def test_missing_floor_and_conflicting_ci_pin(checkout: Path) -> None:
    workflow = checkout / ".github/workflows/ci.yml"
    workflow.write_text(
        workflow.read_text(encoding="utf-8").replace("${{ env.CODEGRAPH_VERSION }}", "9.9.9", 1), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="CI CodeGraph"):
        sync(checkout, check=True)
    (checkout / "pyproject.toml").write_text("[project]\n")
    with pytest.raises(KeyError, match="requires-python"):
        sync(checkout, check=True)
