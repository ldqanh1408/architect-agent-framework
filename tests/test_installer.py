"""M16-01: the one installer, run end to end in a temporary location.

The installer is executed as a person would execute it — a subprocess, in a temp directory, with a temp
workspace — and the assertions are about what it left on disk plus what the installed environment reports.
Nothing here is skipped when a prerequisite is missing: a missing bundle or an unreachable index is a real
failure of the installer's own preflight, and the outcome asserted below is the refusal it must produce.

The fast tests (preflight, refusals, argument surface, exit codes) never touch the network. The end-to-end
install and the unavailable-dependency test do, so they are guarded by ``AAF_INSTALL_NETWORK``: set it to ``0``

    AAF_INSTALL_NETWORK=0 pytest tests/test_installer.py

to skip both on a machine with no package index. NOTE this docstring used to claim a ``install_network`` marker and
``-m "not install_network"``, which DOES NOT EXIST - ``pyproject.toml`` registers only ``ui``, so that command selects
every test including the two it promised to exclude. The environment variable is the mechanism that actually works.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.package_support import REPO_ROOT

INSTALLER = REPO_ROOT / "install.py"
LOCK = REPO_ROOT / "requirements.lock.txt"
BUNDLE_GLOB = "architect-agent-framework-plugin-*.zip"
MANIFEST_NAME = "BUNDLE-MANIFEST.json"


def clean_env(**extra: str) -> dict[str, str]:
    """No PYTHONPATH and no VIRTUAL_ENV: the installer must not be helped by the developer's shell."""
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return env


def run_installer(*args: str, cwd: Path, timeout: int = 240) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(INSTALLER), *args],
        cwd=cwd,
        env=clean_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


def build_bundle(target: Path) -> Path:
    """The bundle the installer places, built by the repository's own builder into a temp directory."""
    from scripts.build_plugin_bundle import build

    return build(target)


def env_python(dest: Path) -> Path:
    """The interpreter the installer created, probing every layout a venv uses in practice."""
    for directory in ("Scripts", "bin"):
        for name in ("python.exe", "python", "python3.exe", "python3"):
            candidate = dest / "env" / directory / name
            if candidate.is_file():
                return candidate
    raise AssertionError(f"no interpreter under {dest / 'env'}")


class _TempCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-m1601-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.workspace = self.root / "project"
        self.workspace.mkdir()
        self.dest = self.root / "dest"


class ArgumentSurfaceTests(_TempCase):
    def test_help_names_the_installer_and_its_contract(self) -> None:
        done = run_installer("--help", cwd=self.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        for flag in ("--agent", "--workspace", "--dest", "--bundle", "--lock", "--force", "--dry-run"):
            self.assertIn(flag, done.stdout, flag)

    def test_the_installer_imports_only_the_standard_library(self) -> None:
        """No third-party import at module level: the installer must run on a machine with only Python."""
        source = INSTALLER.read_text(encoding="utf-8")
        allowed = {
            "argparse",
            "hashlib",
            "json",
            "shutil",
            "subprocess",
            "sys",
            "zipfile",
            "pathlib",
            "__future__",
        }
        imported = set()
        for line in source.splitlines():
            stripped = line.strip()
            for prefix in ("import ", "from "):
                if stripped.startswith(prefix):
                    name = stripped[len(prefix) :].split()[0].split(".")[0]
                    imported.add(name)
        self.assertEqual(sorted(imported - allowed), [], "the installer reached outside the standard library")

    def test_the_two_stub_entry_points_call_this_installer(self) -> None:
        """install.sh and install.ps1 are the names the landing page advertises; they must reach install.py."""
        for name, needle in (("install.sh", "install.py"), ("install.ps1", "install.py")):
            stub = REPO_ROOT / name
            self.assertTrue(stub.is_file(), f"{name} is missing from the repository root")
            self.assertIn(needle, stub.read_text(encoding="utf-8"), name)

    def test_the_landing_page_and_the_guide_can_name_one_real_path(self) -> None:
        """M15-07 binds the landing copy to the installer's source: the source must be on disk and named."""
        self.assertTrue(INSTALLER.is_file(), "install.py is missing")
        self.assertTrue(LOCK.is_file(), "requirements.lock.txt is missing")


class PreflightRefusalTests(_TempCase):
    def test_a_missing_bundle_is_refused_before_anything_is_written(self) -> None:
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(self.root / "absent.zip"),
            cwd=self.root,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("missing", done.stderr)
        self.assertFalse(self.dest.exists(), "a refused install must not create the destination")

    def test_a_missing_lock_is_refused_before_anything_is_written(self) -> None:
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--lock",
            str(self.root / "absent.txt"),
            cwd=self.root,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("locked dependency set is missing", done.stderr)
        self.assertFalse(self.dest.exists())

    def test_a_lock_with_no_requirements_is_refused(self) -> None:
        empty = self.root / "empty.txt"
        empty.write_text("# only a comment\n\n", encoding="utf-8")
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--lock",
            str(empty),
            cwd=self.root,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("no requirements", done.stderr)

    def test_a_workspace_that_is_not_a_directory_is_refused(self) -> None:
        done = run_installer(
            "--agent", "claude", "--workspace", str(self.root / "nope"), "--dest", str(self.dest), cwd=self.root
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("workspace is not a directory", done.stderr)

    def test_a_destination_that_is_not_ours_and_not_empty_is_refused(self) -> None:
        foreign = self.root / "foreign"
        foreign.mkdir()
        (foreign / "someone-elses-file.txt").write_text("keep me", encoding="utf-8")
        done = run_installer(
            "--agent", "claude", "--workspace", str(self.workspace), "--dest", str(foreign), cwd=self.root
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("not empty and was not created by this installer", done.stderr)
        self.assertEqual([p.name for p in foreign.iterdir()], ["someone-elses-file.txt"], "the file was touched")

    def test_a_bundle_that_is_not_a_zip_is_refused(self) -> None:
        fake = self.root / "not-a-bundle.zip"
        fake.write_bytes(b"this is not a zip archive")
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(fake),
            cwd=self.root,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("not a readable zip archive", done.stderr)

    def test_a_zip_without_the_bundle_manifest_is_refused(self) -> None:
        import zipfile

        hollow = self.root / "hollow.zip"
        with zipfile.ZipFile(hollow, "w") as archive:
            archive.writestr("README.md", "not a bundle")
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(hollow),
            cwd=self.root,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(MANIFEST_NAME, done.stderr)

    def test_a_dry_run_reports_preflight_and_writes_nothing(self) -> None:
        built = self.root / "dist"
        bundle = build_bundle(built)
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(bundle),
            "--dry-run",
            cwd=self.root,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("preflight passed", done.stdout)
        self.assertIn("dry run", done.stdout)
        self.assertFalse(self.dest.exists(), "a dry run must not write")


class VenvLayoutTests(_TempCase):
    """The interpreter is probed, not assumed from sys.platform.

    Running install.sh from a Git Bash shell starts an MSYS Python, which builds a POSIX ``bin/python``
    environment on Windows. A hardcoded ``Scripts/python.exe`` missed it and the install rolled back; that
    happened for real (2026-11-17) before this test existed.
    """

    def _installer(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("aaf_installer_under_test", INSTALLER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_a_posix_layout_is_found(self) -> None:
        venv = self.root / "env"
        (venv / "bin").mkdir(parents=True)
        interpreter = venv / "bin" / "python"
        interpreter.write_text("", encoding="utf-8")
        self.assertEqual(self._installer().venv_python(venv), interpreter)

    def test_a_native_windows_layout_is_found(self) -> None:
        venv = self.root / "env"
        (venv / "Scripts").mkdir(parents=True)
        interpreter = venv / "Scripts" / "python.exe"
        interpreter.write_text("", encoding="utf-8")
        self.assertEqual(self._installer().venv_python(venv), interpreter)

    def test_an_msys_layout_with_a_windows_executable_under_bin_is_found(self) -> None:
        """Git Bash's MSYS Python puts python.exe under bin/, not Scripts/. This is the layout that broke."""
        venv = self.root / "env"
        (venv / "bin").mkdir(parents=True)
        interpreter = venv / "bin" / "python.exe"
        interpreter.write_text("", encoding="utf-8")
        self.assertEqual(self._installer().venv_python(venv), interpreter)

    def test_a_platform_default_is_returned_when_the_environment_is_empty(self) -> None:
        venv = self.root / "env"
        venv.mkdir()
        found = self._installer().venv_python(venv)
        self.assertTrue(found.parent.name in {"Scripts", "bin"}, found)
        self.assertFalse(found.is_file(), "the probe must not invent a file that is not there")


class LockFileTests(unittest.TestCase):
    def test_the_lock_names_exactly_the_direct_dependencies_of_the_project(self) -> None:
        """The lock and pyproject must not drift: same names, same floors."""
        import tomllib

        project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        declared = {}
        for entry in project["project"]["dependencies"]:
            name = entry.split(">")[0].split("<")[0].split("=")[0].strip().lower().replace("-", "_")
            declared[name] = entry
        # M18-02: the lock is now a hash-pinned resolve, so a pin is `name==version`, not the
        # `name>=floor` specifier of pyproject. Every direct dependency must still be pinned here,
        # and the pin must be an exact version rather than a range.
        locked = {}
        for raw in LOCK.read_text(encoding="utf-8").splitlines():
            if raw.lstrip().startswith("#") or raw.strip().startswith("--hash="):
                continue
            line = raw.split(" #", 1)[0].rstrip().rstrip("\\").strip()
            if not line:
                continue
            name = line.split(";")[0].split("==")[0].strip().lower().replace("-", "_")
            locked[name] = line
        for name in declared:
            self.assertIn(name, locked, f"{name} is declared in pyproject and absent from the lock")
            self.assertIn("==", locked[name], f"{name} is not pinned to an exact version in the lock")
        transitive = set(locked) - set(declared)
        self.assertTrue(transitive, "the lock pins only the direct dependencies, so it is not a lock")


@unittest.skipUnless(os.environ.get("AAF_INSTALL_NETWORK") != "0", "network installs disabled by AAF_INSTALL_NETWORK=0")
class EndToEndInstallTests(_TempCase):
    """The real install: bundle placed, isolated environment built from the lock, doctor healthy."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._bundle_tmp = tempfile.TemporaryDirectory(prefix="aaf-m1601-bundle-")
        cls.bundle = build_bundle(Path(cls._bundle_tmp.name) / "dist")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._bundle_tmp.cleanup()

    def install(self) -> subprocess.CompletedProcess[str]:
        return run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(self.bundle),
            cwd=self.root,
            timeout=900,
        )

    def test_the_install_places_the_bundle_builds_the_environment_and_doctor_is_healthy(self) -> None:
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        env_py = env_python(self.dest)
        self.assertTrue(env_py.is_file(), f"no interpreter at {env_py}")
        self.assertTrue((self.dest / "bundle" / MANIFEST_NAME).is_file(), "the bundle was not placed")
        marker = json.loads((self.dest / "install.json").read_text(encoding="utf-8"))
        self.assertEqual(marker["doctor_status"], "HEALTHY")
        self.assertEqual(marker["onboard_status"], "SUCCESS")
        self.assertEqual(marker["agent"], "claude")
        self.assertTrue(marker["contracts"]["passed"])
        self.assertGreater(marker["contracts"]["validated_count"], 0)
        # M18-02: the marker records the pins the installer read, which are `name==version` lines.
        marker = json.loads((self.dest / "install.json").read_text(encoding="utf-8"))
        self.assertTrue(marker["requirements"], "the marker records no requirement")
        self.assertTrue(
            all("==" in pin for pin in marker["requirements"]),
            f"the marker records something that is not a pin: {marker['requirements'][:3]}",
        )
        self.assertGreater(marker["lock_hashes"], 0, "the marker records no hash, so the lock was not hash-pinned")
        # P02-21 (S18.8): onboarding is a read-only check of the folder; the host is registered once per machine, not written into the workspace
        self.assertFalse((self.workspace / ".aaf" / "harness-profile.json").exists(), "onboarding wrote into the workspace")

    def test_the_installed_environment_is_isolated_from_the_source_tree(self) -> None:
        """The product code comes from the placed bundle, the dependencies from the environment."""
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        env_py = env_python(self.dest)
        probe = (
            "import json,sys;"
            f"sys.path.insert(0, {str(self.dest / 'bundle')!r});"
            "import architect_framework;"
            "print(json.dumps({'module':architect_framework.__file__,'prefix':sys.prefix}))"
        )
        out = subprocess.run(
            [str(env_py), "-c", probe],
            cwd=str(self.dest),
            env=clean_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        facts = json.loads(out.stdout.strip().splitlines()[-1])
        module = Path(facts["module"]).resolve()
        self.assertTrue(module.is_relative_to((self.dest / "bundle").resolve()), f"imported {module}")
        self.assertFalse(module.is_relative_to(REPO_ROOT.resolve()), f"imported the source tree: {module}")
        self.assertTrue(Path(facts["prefix"]).resolve().is_relative_to(self.dest.resolve()), facts["prefix"])

    def test_a_second_run_against_the_same_destination_is_refused_as_already_installed(self) -> None:
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stdout[-2000:] + first.stderr[-2000:])
        second = self.install()
        self.assertEqual(second.returncode, 3, second.stdout + second.stderr)
        self.assertIn("already holds an installation", second.stderr)

    def test_a_dependency_that_cannot_be_installed_fails_and_rolls_back(self) -> None:
        """A hash-pinned lock fails this at preflight, before anything is written (M18-02).

        Before M18-02 this case reached pip and rolled back. Now the added line carries no hash, so
        the trusted-up-front rule refuses it first - and refusing early is the stronger behaviour:
        nothing was placed, so there is nothing to roll back.
        """
        lock = self.root / "bad-lock.txt"
        lock.write_text(LOCK.read_text(encoding="utf-8") + "\narchitect-not-a-real-package==9.9.9\n", encoding="utf-8")
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(self.bundle),
            "--lock",
            str(lock),
            cwd=self.root,
            timeout=900,
        )
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("not hash-pinned", done.stderr)
        self.assertIn("architect-not-a-real-package==9.9.9", done.stderr)
        self.assertFalse(self.dest.exists(), "a refused install must not create the destination")

    def test_a_package_that_does_not_exist_with_a_valid_hash_fails_at_pip_and_rolls_back(self) -> None:
        """The rollback path still exists: a *pinned and hashed* line the index cannot serve reaches pip."""
        lock = self.root / "absent-package-lock.txt"
        lock.write_text(
            LOCK.read_text(encoding="utf-8")
            + "\narchitect-not-a-real-package==9.9.9 \\\n"
            + "    --hash=sha256:"
            + "0" * 64
            + "\n",
            encoding="utf-8",
        )
        done = run_installer(
            "--agent",
            "claude",
            "--workspace",
            str(self.workspace),
            "--dest",
            str(self.dest),
            "--bundle",
            str(self.bundle),
            "--lock",
            str(lock),
            cwd=self.root,
            timeout=900,
        )
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("rolled back", done.stdout + done.stderr)
        self.assertFalse(self.dest.exists(), "a failed install left the destination behind")


if __name__ == "__main__":
    unittest.main()
