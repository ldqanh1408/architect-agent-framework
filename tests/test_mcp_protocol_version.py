"""MCP stdio version negotiation and the lifecycle before `initialize` (SPEC_25 S25.56, CF-56)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from architect_framework.interfaces import workspace_resolution as wr
from architect_framework.interfaces.mcp import stdio_launch

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("version", ["2025-11-25", "2025-06-18", "2024-11-05"])
def test_a_supported_version_is_answered_with_that_version(version: str) -> None:
    assert stdio_launch.initialize_result({"protocolVersion": version})["protocolVersion"] == version


@pytest.mark.parametrize("version", ["2026-07-28", "2025-03-26", "9999-01-01", "", None])
def test_an_unsupported_version_is_answered_with_the_latest_supported_one(version: Any) -> None:
    assert stdio_launch.initialize_result({"protocolVersion": version})["protocolVersion"] == "2025-11-25"
    assert stdio_launch.SUPPORTED_PROTOCOL_VERSIONS[0] == "2025-11-25"
    assert "2025-03-26" not in stdio_launch.SUPPORTED_PROTOCOL_VERSIONS


class _NoMoreInput(RuntimeError):
    """The client has said all it will say until it hears back: reading again would block."""


class _ClientStdin(io.StringIO):
    def readline(self, size: int | None = -1) -> str:  # type: ignore[override]
        line = super().readline()
        if line == "":
            raise _NoMoreInput
        return line


def _lines(*messages: dict[str, Any]) -> str:
    return "".join(json.dumps(m) + "\n" for m in messages)


def test_before_initialize_ping_is_answered_and_other_requests_fail_at_once() -> None:
    stdin = _ClientStdin(_lines(
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 2, "method": "server/discover"},
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "architect_doctor", "arguments": {}}},
    ))
    out = io.StringIO()
    built: list[Path] = []
    with pytest.raises(_NoMoreInput):
        stdio_launch.serve(ROOT, built.append, stdin=stdin, stdout=out, environ={})
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert [(r["id"], r["error"]["code"], r["error"]["message"]) for r in replies[1:]] == [(2, -32002, "Server not initialized"), (3, -32002, "Server not initialized")]
    assert built == []


def test_initialize_after_a_probe_is_answered_with_a_negotiated_version() -> None:
    stdin = _ClientStdin(_lines(
        {"jsonrpc": "2.0", "id": "probe", "method": "server/discover"},
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-07-28", "capabilities": {}}},
    ))
    out = io.StringIO()
    with pytest.raises(_NoMoreInput):
        stdio_launch.serve(ROOT, lambda folder: None, stdin=stdin, stdout=out, environ={})
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32002
    assert replies[1]["id"] == 1 and replies[1]["result"]["protocolVersion"] == "2025-11-25"


def test_a_refused_workspace_still_answers_ping() -> None:
    error = wr.NotAProject(Path("/"), "a filesystem root")
    assert stdio_launch.refused_answer({"jsonrpc": "2.0", "id": 7, "method": "ping"}, error) == {"jsonrpc": "2.0", "id": 7, "result": {}}


def test_there_is_one_stdio_loop() -> None:
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    assert not hasattr(ArchitectMcpServer, "serve_stdio")
    package = ROOT / "architect_framework"
    users = [str(p.relative_to(ROOT)) for p in package.rglob("*.py") if "serve_stdio" in p.read_text(encoding="utf-8")]
    assert users == []
