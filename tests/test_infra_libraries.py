"""P06-82 (S25.55): `.gitignore` and tier globs on pathspec, the FSM CAS and harness_events locks on filelock.

1. The ignore matcher agrees with `git check-ignore --no-index` on a case set (skipped, with the reason, where git is absent).
2. Fixed ignore cases that run without git: nested `.gitignore`, `.git/info/exclude`, a character class.
3. A tier glob has one meaning: `*` never crosses `/`, every depth is treated alike, and the OS never changes the case rule.
4. A lock held longer than the old 10 s stale window is never broken.
5. The lock of a process that died frees at once.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.state_seal import lock_file_path
from architect_framework.application.stages.stage0_scanner import (
    GitIgnoreMatcher,
    SourceInventoryScanner,
    is_builtin_excluded,
)
from architect_framework.domain.errors import PipelineError
from architect_framework.interfaces import hook_protocol

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"

# -- 1. agreement with git -------------------------------------------------------------------------------------------
ROOT_GITIGNORE = (
    "*.tmp\n"
    "[ab].txt\n"
    "  lead.txt\n"
    "trail\\ \n"
    "drafts/\n"
    "!drafts/keep.md\n"
    "ex2/*\n"
    "!ex2/keep.md\n"
    "**/gen/out.txt\n"
    "logs/**\n"
    "m/**/z.md\n"
    "doc/*.html\n"
    "ex/\n"
)
NESTED_GITIGNORE = "!keep.tmp\n/local.txt\n"
EXCLUDED_DIR_GITIGNORE = "!keep.md\n!*\n"
INFO_EXCLUDE = "secret/\n*.bak\n"

CASES: dict[str, list[str]] = {
    "nested_gitignore": ["a/keep.tmp", "b/keep.tmp", "a/x.tmp", "a/local.txt", "local.txt", "a/sub/local.txt", "a/sub/keep.tmp"],
    "info_exclude": ["secret/a.txt", "deep/secret/b.txt", "secretx/a.txt", "x.bak", "a/y.bak"],
    "character_class": ["a.txt", "b.txt", "c.txt", "sub/a.txt", "[ab].txt"],
    "whitespace": ["  lead.txt", "lead.txt", "trail ", "trail"],
    "reinclude": ["drafts/keep.md", "drafts/x.md", "ex2/keep.md", "ex2/x.md"],
    "double_star": ["gen/out.txt", "x/y/gen/out.txt", "logs/a/b.txt", "logs", "m/z.md", "m/p/q/z.md", "n/m/z.md"],
    "middle_slash": ["doc/x.html", "x/doc/x.html", "doc/sub/x.html"],
    "excluded_dir_with_gitignore": ["ex/keep.md", "ex/x.md"],
}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _build_tree(root: Path, *, git_dir_ready: bool) -> None:
    _write(root / ".gitignore", ROOT_GITIGNORE)
    _write(root / "a" / ".gitignore", NESTED_GITIGNORE)
    _write(root / "ex" / ".gitignore", EXCLUDED_DIR_GITIGNORE)
    if not git_dir_ready:
        (root / ".git" / "info").mkdir(parents=True, exist_ok=True)
    _write(root / ".git" / "info" / "exclude", INFO_EXCLUDE)


def _git_env(empty: Path) -> dict[str, str]:
    return {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty)}


@pytest.fixture(scope="module")
def git_verdicts(tmp_path_factory: pytest.TempPathFactory) -> tuple[GitIgnoreMatcher, set[str]]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not on PATH, so the agreement with `git check-ignore` cannot be measured here (CI has git)")
    base = tmp_path_factory.mktemp("gitparity")
    empty = base / "empty-config"
    empty.write_bytes(b"")
    root = base / "tree"
    root.mkdir()
    env = _git_env(empty)
    subprocess.run([git, "init", "-q", str(root)], check=True, env=env, capture_output=True)
    _build_tree(root, git_dir_ready=True)
    paths = sorted({p for group in CASES.values() for p in group})
    done = subprocess.run(
        [git, "-c", f"core.excludesFile={empty}", "-c", "core.ignorecase=false", "check-ignore", "--no-index", "-z", "--stdin"],
        cwd=root,
        input=b"".join(p.encode("utf-8") + b"\0" for p in paths),
        capture_output=True,
        env=env,
    )
    assert done.returncode in (0, 1), done.stderr.decode("utf-8", "replace")
    ignored = {p for p in done.stdout.decode("utf-8").split("\0") if p}
    return GitIgnoreMatcher.from_root(root), ignored


@pytest.mark.parametrize("case", sorted(CASES))
def test_ignore_results_equal_git_check_ignore(case: str, git_verdicts: tuple[GitIgnoreMatcher, set[str]]) -> None:
    matcher, git_ignored = git_verdicts
    ours = {p: matcher.is_ignored(p) for p in CASES[case]}
    theirs = {p: p in git_ignored for p in CASES[case]}
    assert ours == theirs


# -- 2. fixed cases, no git needed -----------------------------------------------------------------------------------
def test_nested_gitignore_info_exclude_and_character_class_without_git(tmp_path: Path) -> None:
    _write(tmp_path / "a" / ".gitignore", "*.log\n!keep.log\n")
    _write(tmp_path / ".git" / "info" / "exclude", "secret/\n")
    _write(tmp_path / ".gitignore", "[ab].txt\n")
    matcher = GitIgnoreMatcher.from_root(tmp_path)
    verdicts = {p: matcher.is_ignored(p) for p in ("a/x.log", "a/keep.log", "b/x.log", "secret/a.txt", "a.txt", "c.txt")}
    assert verdicts == {
        "a/x.log": True,
        "a/keep.log": False,
        "b/x.log": False,
        "secret/a.txt": True,
        "a.txt": True,
        "c.txt": False,
    }


# -- 3. tier globs ---------------------------------------------------------------------------------------------------
def test_tier_globs_have_one_meaning_on_every_os(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scanner = SourceInventoryScanner(tmp_path)
    assert scanner.classify_tier("READMEs/guide.md")[0] != "tier1_authority"
    assert scanner.classify_tier("README.md")[0] == "tier1_authority"
    assert scanner.classify_tier("pkg/docs/b.md")[0] == "tier1_authority"
    assert scanner.classify_tier("pkg/docs/a/b.md")[0] == "tier1_authority"

    per_os: dict[str, tuple[str, bool]] = {}
    for name, normcase in (("windows", ntpath.normcase), ("posix", posixpath.normcase)):
        monkeypatch.setattr(os.path, "normcase", normcase)
        per_os[name] = (scanner.classify_tier("Docs/api/Guide.md")[0], is_builtin_excluded("deps/X.LOCK"))
    assert per_os["windows"] == per_os["posix"], per_os


# -- 4./5. locks -----------------------------------------------------------------------------------------------------
HOLDER = """
import sys, time
from pathlib import Path
kind, workspace, contracts = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
if kind == "hook":
    from architect_framework.application.kernel.state_seal import lock_file_path
    from architect_framework.application.workspace_layout import layout_for
    from architect_framework.interfaces.hook_protocol import _acquire
    held = _acquire(lock_file_path(layout_for(workspace), "harness-events.lock"))
else:
    from architect_framework.application.fsm.run_fsm import RunFSM
    held = RunFSM(contracts, workspace)._cas_lock()
    held.__enter__()
print("held", flush=True)
time.sleep(120)
"""


def _lock_path(kind: str, workspace: Path) -> Path:
    from architect_framework.application.workspace_layout import layout_for

    return lock_file_path(layout_for(workspace), "harness-events.lock" if kind == "hook" else "fsm-cas.lock")


def _start_holder(kind: str, workspace: Path) -> subprocess.Popen[str]:
    lock = _lock_path(kind, workspace)
    lock.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    proc = subprocess.Popen(
        [sys.executable, "-c", HOLDER, kind, str(workspace), str(CONTRACTS)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    line = proc.stdout.readline() if proc.stdout else ""
    if line.strip() != "held":
        proc.kill()
        _, err = proc.communicate(timeout=30)
        pytest.fail(f"the holder process never took the {kind} lock: {err}")
    return proc


def _stop(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.kill()
    proc.communicate(timeout=30)


def _contend(kind: str, workspace: Path, wait_s: float, monkeypatch: pytest.MonkeyPatch) -> None:
    """Take and release the lock in this process, waiting at most ``wait_s``; raises the product's own timeout error."""
    if kind == "hook":
        monkeypatch.setattr(hook_protocol, "LOCK_WAIT_S", wait_s)
        held = hook_protocol._acquire(_lock_path(kind, workspace))
        if held is not None:
            held.release()
        return
    monkeypatch.setattr(RunFSM, "_CAS_LOCK_WAIT_S", wait_s)
    with RunFSM(CONTRACTS, workspace)._cas_lock():
        pass


@pytest.mark.parametrize("kind", ["hook", "fsm"])
def test_a_lock_held_past_the_old_stale_window_is_never_broken(kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proc = _start_holder(kind, tmp_path)
    try:
        lock = _lock_path(kind, tmp_path)
        past = time.time() - 60  # what the old code read as "held for more than 10 s, so abandoned"
        os.utime(lock, (past, past))
        expected = TimeoutError if kind == "hook" else PipelineError
        with pytest.raises(expected) as caught:
            _contend(kind, tmp_path, 1.0, monkeypatch)
        if kind == "fsm":
            assert caught.value.code == "ERR-RUN-BLOCKED"
        assert proc.poll() is None, "the holder must still be alive and holding"
    finally:
        _stop(proc)


@pytest.mark.parametrize("kind", ["hook", "fsm"])
def test_the_lock_of_a_dead_holder_frees_at_once(kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proc = _start_holder(kind, tmp_path)
    _stop(proc)
    started = time.monotonic()
    _contend(kind, tmp_path, 3.0, monkeypatch)
    assert time.monotonic() - started < 3.0
