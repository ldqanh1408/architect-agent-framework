"""Shared pytest configuration for the backend test suite (task M0-04)."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
# Sample projects are inputs for the golden journeys, not tests of this repository.
collect_ignore_glob = ["fixtures/*"]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    """The repository root, for tests that read contracts or frames."""
    return REPO_ROOT


@pytest.fixture(scope="session", autouse=True)
def _key_store_in_a_temp_dir(tmp_path_factory: pytest.TempPathFactory) -> None:
    """No test writes a key into the user's real key store (rule: keys only in temp dirs); subprocesses inherit it."""
    import os

    os.environ.setdefault("AAF_KEY_STORE", str(tmp_path_factory.mktemp("aaf-key-store")))


@pytest.fixture(scope="session", autouse=True)
def _isolate_default_frame_catalog(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Keep the package-bootstrapped FrameCatalog off REPO_ROOT so no test leaks REPO_ROOT/.aaf."""
    from architect_framework.application import ports as app_ports
    from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

    scratch_ws = tmp_path_factory.mktemp("aaf-bootstrap-ws")
    app_ports.bind_ports(frame_catalog=FrameCatalog(scratch_ws, plugin_root=REPO_ROOT))


@pytest.fixture(autouse=True)
def _restore_app_ports(_isolate_default_frame_catalog: None) -> Iterator[None]:
    """Save and restore process-global app_ports bindings around every test function."""
    from architect_framework.application import ports as app_ports

    prev = app_ports.bind_ports()
    try:
        yield
    finally:
        app_ports.bind_ports(**prev)
