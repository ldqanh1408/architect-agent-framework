"""Helpers of the M6-04 security negative suite (tests/test_security_*.py).

Every refusal test asserts the refusal AND that the disk did not change: ``snapshot`` hashes every file under a root (symlinks are
not followed) and ``assert_unchanged`` names what differs. Tool names live here only, so a renamed MCP tool is a one-line fix.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

from architect_framework.application.kernel.key_provider import KeyProvider
from tests.e2e.host_driver import HostDriver, ToolError

ROOT = Path(__file__).resolve().parent.parent

TOOL_RUN_START = "architect_run_start"
TOOL_RUN_STEP = "architect_run_step"
TOOL_RUN_FINALIZE = "architect_run_finalize"
TOOL_ASK_USER = "architect_ask_user"
TOOL_JOB_COMPLETE = "architect_job_complete"

CANARY = "AAF-SECURITY-CANARY-7f3a9c"


class DrivenProject:
    """A sample project driven ONCE per process to a stage (the slow part of a setUp), plus what the run key and trust root were.

    ``copy_to`` gives a test its own byte-identical directory and re-installs the run key that signed the project, so a fresh
    server on the copy accepts the state and leases of the original. Nothing is shared between tests except this read-only template.
    """

    _cache: dict[str, "DrivenProject"] = {}

    def __init__(self, path: Path, trust: Any, key: KeyProvider | None, payload: Any, holder: Any) -> None:
        self.path, self.trust, self.key, self.payload, self._holder = path, trust, key, payload, holder

    @classmethod
    def get(
        cls, name: str, build: Callable[[Path], tuple[Any, Any]], *, fresh_key: bool = False
    ) -> "DrivenProject":
        """``build(tmp)`` drives a new sample project under ``tmp`` and returns (None, payload); the first slot is kept for the callers that still return one; it is called once per name."""
        if name not in cls._cache:
            holder = tempfile.TemporaryDirectory()
            if fresh_key:
                KeyProvider.reset()  # a separate server process has its own run key
            trust, payload = build(Path(holder.name))
            cls._cache[name] = cls(Path(holder.name) / "orders", trust, KeyProvider.active_run_key(), payload, holder)
        return cls._cache[name]

    def copy_to(self, parent: Path) -> Path:
        """Own copy of the project below ``parent``; the run key of the original is the process key again."""
        KeyProvider._instance = self.key
        return Path(shutil.copytree(self.path, Path(parent) / self.path.name))


def snapshot(root: Path) -> dict[str, str]:
    """relative path -> sha256 of every file, plus ``->target`` entries for links; never follows a link."""
    found: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in [*dirnames, *filenames]:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            if full.is_symlink():
                found[rel] = "->" + os.readlink(full)
            elif full.is_file():
                found[rel] = hashlib.sha256(full.read_bytes()).hexdigest()
    return found


def diff(before: Mapping[str, str], after: Mapping[str, str]) -> dict[str, list[str]]:
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "changed": sorted(p for p in set(before) & set(after) if before[p] != after[p]),
    }


class SecurityCase(unittest.TestCase):
    def assert_unchanged(
        self, root: Path, before: Mapping[str, str], what: str = "a refused request", ignore: tuple[str, ...] = ()
    ) -> None:
        """``ignore`` lists paths the TEST itself legitimately writes (for example the lease registry when it mints a lease)."""
        changes = diff(before, snapshot(root))
        changes = {k: [p for p in v if p not in ignore] for k, v in changes.items()}
        self.assertEqual({k: v for k, v in changes.items() if v}, {}, f"{what} changed the disk")

    def make_link(self, link: Path, target: Path) -> None:
        """A directory link that escapes: a symlink if the OS allows it, else an NTFS junction; else the test is skipped."""
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(target, link, target_is_directory=target.is_dir())
            return
        except (OSError, NotImplementedError):
            pass
        if os.name == "nt" and target.is_dir():
            done = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False
            )
            if done.returncode == 0:
                return
        self.skipTest("neither a symlink nor a junction can be created in this environment")

    def tmp(self) -> Path:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        return Path(holder.name).resolve()


def raw(
    port: int,
    method: str,
    path: str,
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    host: str | None = "",
) -> tuple[int, dict[str, str], bytes]:
    """One request exactly as written: the path is NOT normalised and the Host header can be set to anything.

    ``host=""`` sends 127.0.0.1:<port>; a string sends that Host; ``None`` sends no Host header at all.
    """
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        if host is not None:
            conn.putheader("Host", host or f"127.0.0.1:{port}")
        for key, value in (headers or {}).items():
            conn.putheader(key, value)
        if body is not None:
            conn.putheader("Content-Length", str(len(body)))
        conn.endheaders(body)
        response = conn.getresponse()
        return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
    finally:
        conn.close()


@contextmanager
def console(workspace: Path) -> Iterator[int]:
    """The real read-only console on an ephemeral loopback port (the same composition as the product, plugin root = repo)."""
    from architect_framework.console.server_http import ConsoleService, make_server

    server = make_server(ConsoleService(workspace, port=0, plugin_root=ROOT))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def small_workspace(root: Path, canary: str = CANARY) -> Path:
    """A console workspace with two documents and a state directory, enough for every route."""
    (root / "documents").mkdir(parents=True)
    (root / "architecture").mkdir()
    (root / ".aaf").mkdir()
    (root / "documents" / "inside.md").write_text(
        f"# Inside\n\nA document of this workspace. {canary}\n", encoding="utf-8"
    )
    (root / "architecture" / "overview.md").write_text("# Overview\n\nThe overview.\n", encoding="utf-8")
    (root / ".aaf" / "state-secret.json").write_text('{"internal": "run state"}', encoding="utf-8")
    return root


def call_error(driver: HostDriver, tool: str, **arguments: Any) -> str:
    """The error text of a call that must be refused; fails the test when the call succeeds."""
    try:
        driver.call(tool, **arguments)
    except ToolError as refused:
        return refused.message
    raise AssertionError(f"{tool} was accepted but must be refused")
