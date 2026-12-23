"""Start the MCP stdio server on the folder the run belongs to (SPEC_18 S18.8.1).

An explicit folder or a harness project variable decides at once. Otherwise the server answers `initialize`, asks a client that offers the roots
capability for its roots, and binds the first one; with no roots it falls back to the working directory. A folder that cannot be a project gets a
server that answers every tool call with `ERR-WORKSPACE-NOT-A-PROJECT` and the words to fix it, so the person sees why instead of a dead server.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, TextIO

from architect_framework import __version__
from architect_framework.interfaces import workspace_resolution as wr

ROOTS_REQUEST_ID = "aaf-roots-1"
# newest first; `2025-03-26` is left out because it allows JSON-RPC batches, which `_read` does not take
SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2024-11-05")
NOT_INITIALIZED = {"code": -32002, "message": "Server not initialized"}


def initialize_result(params: Mapping[str, Any]) -> dict[str, Any]:
    asked = params.get("protocolVersion")
    return {
        "protocolVersion": asked if asked in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0],
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "architect-runtime", "version": __version__},
    }


def refused_answer(message: Mapping[str, Any], error: wr.NotAProject) -> dict[str, Any] | None:
    mid, method = message.get("id"), message.get("method")
    if mid is None:
        return None
    if method == "initialize":
        result: dict[str, Any] = initialize_result(message.get("params") or {})
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": []}
    elif method == "tools/call":
        view = {"headline": f"This folder cannot hold a run: it is {error.why}.", "progress": "Nothing was started.", "needs_you": None, "next": wr.NEXT_ACTION, "command": "/architect-onboard", "files": [], "workspace": str(error.path)}
        doc = {"status": "BLOCKED", "code": wr.NOT_A_PROJECT, "reason": str(error), "user_view": view}
        result = {"content": [{"type": "text", "text": json.dumps(doc, ensure_ascii=False)}], "structuredContent": doc, "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _send(out: TextIO, message: Mapping[str, Any]) -> None:
    out.write(json.dumps(message, ensure_ascii=False) + "\n")
    out.flush()


def _read(stdin: TextIO) -> Mapping[str, Any] | None:
    """The next JSON object on stdin; None at end of input."""
    while True:
        line = stdin.readline()
        if line == "":
            return None
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, Mapping):
            return message


def _ask_roots(stdin: TextIO, out: TextIO, held: list[Mapping[str, Any]]) -> list[Path]:
    """Ask the client for its roots; messages that arrive before the answer are held for the server."""
    _send(out, {"jsonrpc": "2.0", "id": ROOTS_REQUEST_ID, "method": "roots/list"})
    while (message := _read(stdin)) is not None:
        if message.get("id") == ROOTS_REQUEST_ID and "method" not in message:
            return wr.roots_from_result(message.get("result"))
        held.append(message)
    return []


def serve(plugin_root: Path, build: Callable[[Path], Any], *, explicit: str | None = None, stdin: TextIO | None = None, stdout: TextIO | None = None, environ: Mapping[str, str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr, stdin, stdout):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    stdin, out = stdin or sys.stdin, stdout or sys.stdout
    held: list[Mapping[str, Any]] = []
    roots: list[Path] = []
    if not explicit and wr.from_environment(plugin_root, environ) is None:
        while (message := _read(stdin)) is not None:
            mid, method = message.get("id"), message.get("method")
            if method != "initialize":
                # nothing waits for `initialize`: a probing client hears back at once (ping included) and can fall back
                if mid is not None and method is not None:
                    _send(out, {"jsonrpc": "2.0", "id": mid, "result": {}} if method == "ping" else {"jsonrpc": "2.0", "id": mid, "error": NOT_INITIALIZED})
                continue
            caps = (message.get("params") or {}).get("capabilities") or {}
            _send(out, {"jsonrpc": "2.0", "id": mid, "result": initialize_result(message.get("params") or {})})
            if "roots" in caps:
                # wait for `notifications/initialized` before asking, as the protocol requires
                while (note := _read(stdin)) is not None:
                    if note.get("method") == "notifications/initialized":
                        break
                    held.append(note)
                roots = _ask_roots(stdin, out, held)
            break
    try:
        folder = wr.resolve(plugin_root, explicit=explicit, environ=environ, roots=roots).path
    except wr.NotAProject as error:
        for message in [*held]:
            if (reply := refused_answer(message, error)) is not None:
                _send(out, reply)
        while (message := _read(stdin)) is not None:
            if (reply := refused_answer(message, error)) is not None:
                _send(out, reply)
        return 0
    server = build(folder)
    for message in held:
        if (reply := server.handle_message(message)) is not None:
            _send(out, reply)
    while (message := _read(stdin)) is not None:
        if (reply := server.handle_message(message)) is not None:
            _send(out, reply)
    return 0
