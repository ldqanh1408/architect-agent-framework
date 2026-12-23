#!/usr/bin/env python3
"""The one installer (task M16-01): place the bundle, create an isolated environment from the locked set,
register the host, run ``doctor``.

Standard library only. This file is the single source of truth for how the product is installed; it is
what ``install.sh`` and ``install.ps1`` call, and it is what the operator guide and the landing page must
name. It reads two things and nothing else: the locked dependency set (``requirements.lock.txt`` next to
this file, overridable with ``--lock``) and the plugin bundle (``dist/architect-agent-framework-plugin-*.zip``
built by ``scripts/build_plugin_bundle.py``, overridable with ``--bundle``).

What it does, in order, refusing early rather than half-installing:

1. preflight    Python version, bundle presence, lock presence, a target directory that is empty or ours
2. bundle       copy the bundle to ``<dest>/bundle`` and verify every file against ``BUNDLE-MANIFEST.json``
                (the check, not an unpack, is what makes a truncated or tampered download fail here)
3. environment  create ``<dest>/env`` with ``python -m venv`` and ``pip install --require-hashes
                -r <lock>`` inside it, so an install is bound to the digests the lock records
4. register     ``<env python> <bundle>/scripts/architect_runtime.py --workspace <workspace> onboard
                --harness <agent>``, i.e. the product's own onboarding, run with the isolated interpreter
5. doctor       ``<env python> <bundle>/scripts/architect_runtime.py --workspace <workspace> doctor`` and
                require ``status == "HEALTHY"``

Usage::

    python install.py --agent claude --workspace ~/projects/my-project
    bash install.sh --agent dsh --workspace .
    pwsh -NoProfile -File .\\install.ps1 -Agent claude -Workspace C:\\projects\\my-project

Exit codes: 0 installed and healthy, 1 the install ran and failed, 2 refused by preflight (nothing was
changed), 3 refused because the environment already exists (nothing was changed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

MIN_PYTHON = (3, 12)
ENGINE_VERSION = "1.0.0"
PACKAGE = "architect-agent-framework"
MANIFEST_NAME = "BUNDLE-MANIFEST.json"
DEST_DEFAULT = Path.home() / ".architect"
BUNDLE_DIR = "bundle"
ENV_DIR = "env"
MARKER_NAME = "install.json"

OK = 0
FAILED = 1
REFUSED = 2
ALREADY_INSTALLED = 3


class Refusal(Exception):
    """A preflight check says no. The message is printed as-is; nothing on disk has been changed."""

    def __init__(self, message: str, code: int = REFUSED) -> None:
        super().__init__(message)
        self.code = code


def say(message: str) -> None:
    print(f"[install] {message}", flush=True)


def _fail(message: str) -> None:
    print(f"[install] FAILED: {message}", file=sys.stderr, flush=True)


def repo_root() -> Path:
    """The install root: the directory holding this file (the repository, or an unpacked bundle)."""
    return Path(__file__).resolve().parent


def default_lock(root: Path) -> Path:
    return root / "requirements.lock.txt"


def find_bundle(root: Path) -> Path:
    """The newest bundle the build produced, so a rebuild is picked up without renaming anything."""
    pattern = f"{PACKAGE}-plugin-*.zip"
    candidates = sorted((root / "dist").glob(pattern), key=lambda item: item.stat().st_mtime)
    if not candidates:
        raise Refusal(
            f"no plugin bundle at {root / 'dist' / pattern}. "
            "Build it first with `python scripts/build_plugin_bundle.py`."
        )
    return candidates[-1]


def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        have = ".".join(str(part) for part in sys.version_info[:3])
        raise Refusal(f"Python {'.'.join(str(p) for p in MIN_PYTHON)} or newer is required; this is {have}.")


def check_lock(lock: Path) -> list[str]:
    """The lines the installer will hand to pip, after refusing any pin that carries no hash (M18-02).

    pip's ``--require-hashes`` is the enforcement, but the refusal belongs here: a lock with an
    unhashed requirement would make pip fail deep inside ``create_environment``, after the bundle
    was already placed. Refusing by preflight means nothing is written at all.
    """
    if not lock.is_file():
        raise Refusal(f"the locked dependency set is missing: {lock}")
    lines = [
        line
        for raw in lock.read_text(encoding="utf-8").splitlines()
        if not raw.lstrip().startswith("#")
        for line in [raw.split(" #", 1)[0].strip()]
        if line
    ]
    if not lines:
        raise Refusal(f"the locked dependency set carries no requirements: {lock}")
    pins = _pins(lines)
    unhashed = [pin for pin, hashed in pins.items() if not hashed]
    if unhashed:
        shown = ", ".join(unhashed[:3])
        raise Refusal(
            f"the locked dependency set is not hash-pinned: {len(unhashed)} requirement(s) carry no --hash "
            f"({shown}). Regenerate it with `python scripts/pin_dependencies.py --write`."
        )
    return lines


def _pins(lines: list[str]) -> dict[str, bool]:
    """Map each requirement line to whether at least one ``--hash=`` line belongs to it."""
    pins: dict[str, bool] = {}
    current: str | None = None
    for line in lines:
        if line.startswith("--hash="):
            if current is not None:
                pins[current] = True
            continue
        if line.startswith("-"):
            continue
        current = line.rstrip("\\").strip()
        pins.setdefault(current, False)
    return pins


def check_dest(dest: Path, force: bool) -> None:
    """Refuse a destination we cannot own, and an existing environment unless --force was passed."""
    if dest.exists() and not dest.is_dir():
        raise Refusal(f"{dest} exists and is not a directory.")
    marker = dest / MARKER_NAME
    if marker.exists() and not force:
        raise Refusal(
            f"{dest} already holds an installation ({MARKER_NAME} is there). "
            "Pass --force to replace it, or choose another --dest.",
            ALREADY_INSTALLED,
        )
    if dest.is_dir() and any(dest.iterdir()) and not marker.exists() and not force:
        raise Refusal(
            f"{dest} is not empty and was not created by this installer. "
            "Choose an empty directory with --dest, or pass --force to write into it."
        )


def check_bundle(bundle: Path) -> dict[str, str]:
    """Read the bundle's own manifest. Every path it names must exist with the recorded digest."""
    if not bundle.is_file():
        raise Refusal(f"the plugin bundle is missing: {bundle}")
    try:
        with zipfile.ZipFile(bundle) as archive:
            raw = archive.read(MANIFEST_NAME)
    except KeyError:
        raise Refusal(f"{bundle.name} has no {MANIFEST_NAME}; it is not a bundle this installer can place.")
    except zipfile.BadZipFile:
        raise Refusal(f"{bundle.name} is not a readable zip archive.")
    manifest = json.loads(raw.decode("utf-8"))
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise Refusal(f"{bundle.name} carries an empty {MANIFEST_NAME}.")
    return files


def verify_placed(bundle_dir: Path, files: dict[str, str]) -> list[str]:
    """Digest every placed file. Returns the paths whose bytes differ from the manifest."""
    mismatched = []
    for relative, digest in files.items():
        placed = bundle_dir / relative
        if not placed.is_file():
            mismatched.append(relative)
            continue
        if hashlib.sha256(placed.read_bytes()).hexdigest() != digest:
            mismatched.append(relative)
    return sorted(mismatched)


def place_bundle(bundle: Path, dest: Path, files: dict[str, str]) -> Path:
    """Extract the bundle to <dest>/bundle and prove the result matches the manifest."""
    bundle_dir = dest / BUNDLE_DIR
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    say(f"placing the bundle in {bundle_dir}")
    with zipfile.ZipFile(bundle) as archive:
        archive.extractall(bundle_dir)
    mismatched = verify_placed(bundle_dir, files)
    if mismatched:
        shown = ", ".join(mismatched[:5])
        raise Refusal(f"{len(mismatched)} placed file(s) do not match {MANIFEST_NAME}: {shown}")
    say(f"placed {len(files)} files, all matching {MANIFEST_NAME}")
    return bundle_dir


def venv_python(env_dir: Path) -> Path:
    """The interpreter inside the environment.

    The layout is probed, not assumed from ``sys.platform``. Three arrangements occur in practice:
    a native Windows venv (``Scripts/python.exe``), a POSIX venv (``bin/python``), and an MSYS/Cygwin
    Python started from a Git Bash shell, which puts Windows executables under ``bin/`` (``bin/python.exe``).
    A hardcoded ``Scripts/python.exe`` missed the third and the install rolled back for real on 2026-11-17.
    """
    directories = ("Scripts", "bin")
    names = ("python.exe", "python", "python3.exe", "python3")
    for directory in directories:
        for name in names:
            candidate = env_dir / directory / name
            if candidate.is_file():
                return candidate
    return env_dir / ("Scripts" if sys.platform == "win32" else "bin") / (
        "python.exe" if sys.platform == "win32" else "python"
    )


def _interesting(lines: list[str]) -> list[str]:
    """The lines worth showing: pip puts the cause above a generic epilogue, so the tail alone hides it."""
    flagged = [line for line in lines if "error" in line.lower() or "no matching" in line.lower()]
    return (flagged or lines)[:4]


def run_step(args: list[str], what: str, cwd: Path) -> str:
    """Run one subprocess step, echoing its command. A non-zero status ends the install with its own words."""
    shown = " ".join(str(part) for part in args)
    say(shown)
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        detail = [line.strip() for line in (done.stderr or done.stdout).splitlines() if line.strip()]
        tail = " | ".join(_interesting(detail)) if detail else "no output"
        raise InstallationFailed(f"{what} failed (exit {done.returncode}): {tail}")
    return done.stdout


class InstallationFailed(Exception):
    """A step ran and returned non-zero. Nothing is hidden: the step's own message is carried."""


def create_environment(dest: Path, requirements: list[str], lock: Path) -> Path:
    """A fresh virtual environment holding exactly what the lock names."""
    env_dir = dest / ENV_DIR
    say(f"creating the isolated environment in {env_dir}")
    run_step([sys.executable, "-m", "venv", str(env_dir)], "creating the virtual environment", dest)
    python = venv_python(env_dir)
    if not python.is_file():
        raise InstallationFailed(
            f"python -m venv returned success but no interpreter is in {env_dir} "
            "(looked for Scripts/python.exe, bin/python and bin/python3)"
        )
    pip_args = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--quiet", "--require-hashes"]
    if not requirements:
        raise InstallationFailed(f"{lock} carries no requirements")
    run_step([*pip_args, "-r", str(lock)], f"installing the locked set from {lock.name}", dest)
    say(f"installed {len(_pins(requirements))} locked requirement(s) into {python}")
    return python


def resolve_launcher(bundle_dir: Path) -> Path:
    """The bundle's own launcher. Every later step runs through it, with the isolated interpreter."""
    launcher = bundle_dir / "scripts" / "architect_runtime.py"
    if not launcher.is_file():
        raise InstallationFailed(f"the placed bundle has no launcher at {launcher}")
    return launcher



# THE STATIC CONFIG IN THE REPOSITORY CANNOT NAME THIS, AND MUST NOT PRETEND TO. Task M16-02's acceptance is "a machine without `python` on the path
# starts the server". A config file shipped in git is written BEFORE any install, so it cannot contain an interpreter path that only exists afterwards
# - and an MCP host does not expand `${...}` in `command`, it execs the string. Measured: the static configs briefly carried a made-up variable name
# that nothing in the repository defined, so the server would have failed to start EVERYWHERE rather than on some machines.
#
# The interpreter path first becomes knowable HERE, inside the install, so this is where a config that actually starts the server is written.
def write_mcp_config(python: Path, launcher: Path, dest: Path) -> Path:
    """Write an MCP config whose command is the ABSOLUTE interpreter this install created.

    An absolute path is the only form that satisfies both clauses of the acceptance: it names no bare interpreter, and it needs nothing from PATH.
    It is written beside the record so the file works for whichever host reads it, and it is regenerable without reinstalling.
    """
    config = {
        "mcpServers": {
            "architect-runtime": {
                "command": str(python),
                "args": [str(launcher), "mcp"],
            }
        }
    }
    destination = dest / "mcp.json"
    destination.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="")
    return destination

def register_host(python: Path, launcher: Path, workspace: Path, agent: str, dest: Path) -> dict[str, object]:
    """Run the product's own onboarding with the isolated interpreter, and read its JSON verdict."""
    out = run_step(
        [str(python), str(launcher), "--workspace", str(workspace), "onboard", "--harness", agent],
        f"registering the host {agent}",
        dest,
    )
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        raise InstallationFailed(f"onboard did not print JSON: {out.strip()[:200]}")


def check_doctor(python: Path, launcher: Path, workspace: Path, dest: Path) -> dict[str, object]:
    """Run doctor and require the product's own healthy verdict."""
    out = run_step(
        [str(python), str(launcher), "--workspace", str(workspace), "doctor"],
        "running doctor",
        dest,
    )
    try:
        report = json.loads(out)
    except json.JSONDecodeError:
        raise InstallationFailed(f"doctor did not print JSON: {out.strip()[:200]}")
    status = report.get("status")
    if status != "HEALTHY":
        raise InstallationFailed(f"doctor reported {status!r}, not 'HEALTHY'")
    return report


def rollback(dest: Path, created_dest: bool) -> None:
    """Remove the directories this attempt made, so a failed install does not block the next one.

    Only the two directories the installer owns are removed. A ``--force`` run into a directory that
    already held other files keeps those files; the destination itself is removed only when this run
    created it and it is now empty.
    """
    removed = []
    for name in (BUNDLE_DIR, ENV_DIR):
        target = dest / name
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
            removed.append(name)
    if created_dest and dest.is_dir() and not any(dest.iterdir()):
        dest.rmdir()
        removed.append(dest.name)
    if removed:
        say(f"rolled back {', '.join(removed)}; nothing is left half-installed, so the same command can be retried")


def write_marker(dest: Path, facts: dict[str, object]) -> Path:
    """Leave a record of what was installed, so a second run can refuse instead of guessing."""
    marker = dest / MARKER_NAME
    marker.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return marker


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Install Architect Agent Framework: place the bundle, create an isolated environment "
        "from the locked dependencies, register the host, run doctor.",
    )
    parser.add_argument("--agent", default="generic", help="Host to register (a contracts/harnesses/*.yml id)")
    parser.add_argument("--workspace", default=".", help="Project directory to onboard (default: current)")
    parser.add_argument("--dest", default=str(DEST_DEFAULT), help=f"Install root (default: {DEST_DEFAULT})")
    parser.add_argument("--bundle", default=None, help="Plugin bundle zip (default: newest in dist/)")
    parser.add_argument("--lock", default=None, help="Locked dependency set (default: requirements.lock.txt)")
    parser.add_argument("--force", action="store_true", help="Replace an existing installation")
    parser.add_argument("--dry-run", action="store_true", help="Run the preflight checks and stop")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = repo_root()
    dest = Path(args.dest).expanduser().resolve()
    workspace = Path(args.workspace).expanduser().resolve()
    created_dest = False
    try:
        # A REFUSAL MUST NAME THE FIRST THING WRONG, IN THE ORDER A PERSON WOULD HIT IT. The bundle is looked for BEFORE the workspace and the
        # destination are validated, so a typo in `--workspace` reported "no plugin bundle at ..." instead: the reader is told to build a bundle when
        # the real problem is their path. It also made two tests that are about PREFLIGHT REFUSAL silently depend on a bundle existing - they passed
        # only on a machine that happened to hold one, and failed on a clean checkout where `dist/` is gitignored.
        #
        # The cheap local checks now run first, then the expensive search across `dist/`.
        check_python()
        lock = Path(args.lock).expanduser().resolve() if args.lock else default_lock(root)
        requirements = check_lock(lock)
        if not workspace.is_dir():
            raise Refusal(f"the workspace is not a directory: {workspace}")
        check_dest(dest, args.force)
        bundle = Path(args.bundle).expanduser().resolve() if args.bundle else find_bundle(root)
        files = check_bundle(bundle)
        pins = _pins(requirements)
        say(
            f"preflight passed: {len(pins)} locked requirement(s), {len(files)} bundle file(s); "
            "every requirement is hash-pinned and pip runs with --require-hashes"
        )
        if args.dry_run:
            say("dry run: stopping before anything is written")
            return OK
        created_dest = not dest.exists()
        dest.mkdir(parents=True, exist_ok=True)
        bundle_dir = place_bundle(bundle, dest, files)
        python = create_environment(dest, requirements, lock)
        launcher = resolve_launcher(bundle_dir)
        onboard = register_host(python, launcher, workspace, args.agent, dest)
        report = check_doctor(python, launcher, workspace, dest)
    except Refusal as refusal:
        _fail(str(refusal))
        return refusal.code
    except (InstallationFailed, OSError) as failure:
        _fail(str(failure))
        rollback(dest, created_dest)
        return FAILED
    marker = write_marker(
        dest,
        {
            "engine_version": ENGINE_VERSION,
            "agent": args.agent,
            "workspace": str(workspace),
            "bundle": bundle.name,
            "lock": lock.name,
            "requirements": list(pins),
            "lock_hashes": sum(1 for line in requirements if line.startswith("--hash=")),
            "python": str(python),
            "launcher": str(launcher),
            "onboard_status": onboard.get("status"),
            "doctor_status": report.get("status"),
            "contracts": report.get("contracts", {}),
        },
    )
    say("")
    say(f"installed. record: {marker}")
    say(f"  bundle      {bundle_dir}")
    say(f"  environment {dest / ENV_DIR}")
    say(f"  interpreter {python}")
    say(f"  agent       {args.agent}")
    say(f"  doctor      {report.get('status')}")
    say(f"  mcp config  {write_mcp_config(python, launcher, dest)}")
    say("")
    say("Start the server with the installed environment's interpreter:")
    say(f'  {python} "{launcher}" mcp')
    return OK


if __name__ == "__main__":
    sys.exit(main())
