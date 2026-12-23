"""Clean-environment install support (task M6-02, tier T4): the product runs from the installed artifact only.

The wheel goes into a fresh venv under a temp directory; the plugin bundle is extracted into another. Every
process runs with no PYTHONPATH of the repository and a working directory outside it, and the tests assert
where ``architect_framework`` was imported from. Install modes, in order of strictness:

* ``isolated-offline``   venv without system packages, ``pip install --no-index --find-links <wheelhouse>``
  (needs wheels of every dependency in ``AAF_WHEELHOUSE``; none exist on a plain developer machine).
* ``isolated-network``   same venv resolved from the package index; only when ``AAF_INSTALL_NETWORK=1``.
* ``system-site-packages`` the dependencies come from the base interpreter, the wheel is installed with
  ``--no-index --no-deps``; the product code still comes only from the wheel (asserted by ``__file__``).
"""

from __future__ import annotations

import atexit
import functools
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.package_support import REPO_ROOT

PACKAGE = "architect-agent-framework"
_TEMP_ROOTS: list[Path] = []


def _cleanup() -> None:
    for root in _TEMP_ROOTS:
        shutil.rmtree(root, ignore_errors=True)


atexit.register(_cleanup)


class InstallBlocked(Exception):
    """A prerequisite of the clean install is missing; the caller marks the test skipped with this reason."""


def temp_dir(prefix: str) -> Path:
    path = Path(tempfile.mkdtemp(prefix=prefix))
    _TEMP_ROOTS.append(path)
    return path


def clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return env


def run(
    args: list[str], *, cwd: Path, timeout: int = 240, env: dict[str, str] | None = None, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        env=env or clean_env(),
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        encoding="utf-8",
    )


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@functools.cache
def built_artifacts() -> tuple[Path, Path]:
    """(wheel, bundle) built by the repository builders into a private directory."""
    from scripts.build_plugin_bundle import build as build_bundle
    from scripts.package_wheel import build as build_wheel

    wheel = build_wheel()
    out = temp_dir("aaf-built-")
    return wheel, build_bundle(out)


@dataclass(frozen=True)
class InstalledWheel:
    python: Path
    scripts: Path
    site_packages: Path
    mode: str
    root: Path

    def tool(self, name: str) -> Path:
        for candidate in (self.scripts / f"{name}.exe", self.scripts / name):
            if candidate.is_file():
                return candidate
        raise InstallBlocked(f"console script {name} was not installed into {self.scripts}")

    def record_hash(self, relative: str) -> str:
        """The sha256 (hex) the installed RECORD manifest holds for one installed file."""
        import base64
        import csv

        record = next(self.site_packages.glob("*.dist-info/RECORD"))
        with record.open(encoding="utf-8", newline="") as handle:
            for row in csv.reader(handle):
                if row and row[0] == relative:
                    return base64.urlsafe_b64decode(row[1].split("=", 1)[1] + "==").hex()
        raise AssertionError(f"{relative} is not in {record}")


def _venv_paths(venv: Path) -> tuple[Path, Path]:
    scripts = venv / ("Scripts" if os.name == "nt" else "bin")
    return scripts / ("python.exe" if os.name == "nt" else "python"), scripts


@functools.cache
def installed_wheel() -> InstalledWheel:
    wheel, _ = built_artifacts()
    root = temp_dir("aaf-install-")
    wheelhouse = Path(os.environ.get("AAF_WHEELHOUSE") or root / "wheelhouse")
    wheelhouse.mkdir(exist_ok=True)
    local = wheelhouse / wheel.name
    if not local.exists():
        shutil.copy2(wheel, local)
    attempts: list[tuple[str, bool, list[str]]] = [
        ("isolated-offline", False, ["--no-index", "--find-links", str(wheelhouse), PACKAGE]),
    ]
    if os.environ.get("AAF_INSTALL_NETWORK") == "1":
        attempts.append(("isolated-network", False, ["--find-links", str(wheelhouse), PACKAGE]))
    attempts.append(("system-site-packages", True, ["--no-index", "--no-deps", str(local)]))
    failures = []
    for mode, system_packages, pip_args in attempts:
        venv = root / mode
        created = run(
            [sys.executable, "-m", "venv", *(["--system-site-packages"] if system_packages else []), str(venv)],
            cwd=root,
        )
        if created.returncode:
            raise InstallBlocked(f"python -m venv failed: {created.stderr.strip()[:300]}")
        python, scripts = _venv_paths(venv)
        installed = run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--quiet", *pip_args], cwd=root
        )
        if installed.returncode == 0:
            site = run(
                [str(python), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"], cwd=root
            ).stdout.strip()
            if system_packages and Path(sys.prefix) != Path(sys.base_prefix):
                import sysconfig

                (Path(site) / "_parent_venv.pth").write_text(f"{sysconfig.get_paths()['purelib']}\n", encoding="utf-8")
            return InstalledWheel(python, scripts, Path(site), mode, root)
        failures.append(f"{mode}: {(installed.stderr or installed.stdout).strip().splitlines()[-1][:200]}")
    raise InstallBlocked("no install mode worked: " + " | ".join(failures))


@functools.cache
def extracted_bundle() -> Path:
    """The plugin bundle unpacked as a host would install it, with every file checked against its manifest."""
    _, bundle = built_artifacts()
    target = temp_dir("aaf-plugin-") / "plugin"
    with zipfile.ZipFile(bundle) as archive:
        archive.extractall(target)
    manifest = json.loads((target / "BUNDLE-MANIFEST.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files"].items():
        if hashlib.sha256((target / name).read_bytes()).hexdigest() != digest:
            raise AssertionError(f"extracted {name} differs from BUNDLE-MANIFEST.json")
    return target


def sample_project(parent: Path) -> Path:
    """A fresh documented project, the same one GJ-1 starts from; it has no .aaf."""
    from tests.e2e.test_stage1_audit_flow import ORDERS

    root = parent / "orders"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "orders.md").write_text(ORDERS, encoding="utf-8")
    return root


def driver_copy() -> Path:
    """The hermetic host driver and its scripted workers, copied away from the repository so it imports no product code from it."""
    target = temp_dir("aaf-driver-")
    shutil.copytree(
        REPO_ROOT / "tests", target / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "fixtures_big")
    )
    return target


def last_json(text: str) -> Any:
    return json.loads(text.strip().splitlines()[-1])
