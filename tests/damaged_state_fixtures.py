"""Damaged-state fixtures and the three surface readers for M16-11 (support, not a spec).

Every fixture is a FINALIZED_DONE workspace built by walking `contracts/pipeline-fsm.yml`'s own
`allowed_transitions` - never a `pipeline-state.json` stamped with a state name - then damaged in one file. Each
reader is a product entry point, not a re-implementation: the CLI through `interfaces.cli.main`, the MCP tool
through one JSON-RPC `tools/call` on `ArchitectMcpServer`, the Console through `/api/model` on a real loopback
server.

Keeping the fixtures here leaves `tests/test_one_truth_damaged_state.py` to the assertions, which is what a reader
of that module is looking for. Nothing in this file asserts anything about agreement.
"""

from __future__ import annotations

import io
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"

# The catalogue is the authority for codes. Read once, never restated: a code a test invented could not be caught
# by comparing it against the catalogue it came from.
CATALOG: dict[str, Any] = yaml.safe_load((CONTRACTS / "error-catalog.yml").read_text(encoding="utf-8"))["errors"]

# The states a run is walked through to build a FINALIZED_DONE fixture. The FSM refuses a path the contract does
# not allow, so this cannot drift from `allowed_transitions` silently.
FINALIZED_PATH = (
    "STAGE0_PROBING",
    "STAGE1_HARVESTING",
    "STAGE2_TREE_PROPOSED",
    "STAGE2_AWAITING_TREE_APPROVAL",
    "STAGE3_WAVE_AUTHORING",
    "STAGE4_VERIFICATION_AND_JEV",
    "FINALIZED_DONE",
)

# The Console section whose failure block carries the damaged code for each artifact class, from
# `contracts/console-runtime.yml`'s `runtime_projections.sections`. A section that never reads the artifact could
# not report a code for it, so asserting one did would be inventing agreement.
CONSOLE_SECTION = {
    "run_state": "fsm",
    "execution_record": "fsm",
    "lease_store": "leases",
    "receipt": "completion",
    "tree_preview": "stage2_approval",
}

# The layout keys `repair_runtime_state` is asked about when deriving its scope.
REPAIR_SCOPE_KEYS = (
    "pipeline_state",
    "run_fsm_state",
    "stage_execution",
    "lease_store",
    "receipts_dir",
    "tree_preview",
    "completion_receipt",
)


@dataclass(frozen=True)
class Damaged:
    """One fixture: the layout key it damages, the kind `state_repair` files it under, and how it is damaged."""

    layout_key: str
    kind: str
    damage: Callable[[Path], None]
    # "damage" for a file the product's repair calls damaged state; "repaired_shape" for one repair produces itself.
    nature: str = "damage"


def truncate(relative: str) -> Callable[[Path], None]:
    """Overwrite the artifact with a truncated JSON document: the shape ERR-STATE-CORRUPT describes."""

    def apply(workspace: Path) -> None:
        target = workspace / ".aaf" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{not json", encoding="utf-8")

    return apply


def remove(relative: str) -> Callable[[Path], None]:
    """Delete the artifact: the shape `architect-cli repair` legitimately leaves behind."""

    def apply(workspace: Path) -> None:
        target = workspace / ".aaf" / relative
        if target.exists():
            target.unlink()

    return apply


def disagree(relative: str) -> Callable[[Path], None]:
    """Write a projection naming a DIFFERENT state than the canonical file, which the FSM refuses to reconcile."""

    def apply(workspace: Path) -> None:
        (workspace / ".aaf" / relative).write_text(
            json.dumps({"current_state": "STOPPED_BY_USER", "state_version": 2}), encoding="utf-8"
        )

    return apply


# THE INVENTORY, as it was actually found by measurement. The three artifacts after `tree_preview_truncated` are
# damaged state by the product's own definition (repair quarantines them) even where no `observe` surface reads
# them; that difference is asserted in the module, not hidden here.
DAMAGE: dict[str, Damaged] = {
    "canonical_run_state_truncated": Damaged("pipeline_state", "run_state", truncate("pipeline-state.json")),
    "projection_truncated": Damaged("run_fsm_state", "run_state", truncate("run_fsm_state.json")),
    "projection_disagrees_with_canonical": Damaged("run_fsm_state", "run_state", disagree("run_fsm_state.json")),
    "execution_record_truncated": Damaged("stage_execution", "execution_record", truncate("stage-execution.json")),
    "lease_store_truncated": Damaged("lease_store", "lease_store", truncate("leases.json")),
    "receipt_truncated": Damaged("receipts_dir", "receipt", truncate("receipts/0123456789abcdef.json")),
    "tree_preview_truncated": Damaged("tree_preview", "tree_preview", truncate("tree-preview.json")),
    # The receipt the `completion` section actually reads, distinct from a file in `receipts/`, which is addressed
    # by digest and therefore read only for a receipt the workspace recorded.
    "completion_receipt_truncated": Damaged("completion_receipt", "receipt", truncate("completion-receipt.json")),
    # Not damage: repair quarantines each runtime file independently, so this is a shape the product produces.
    "projection_missing_canonical_intact": Damaged(
        "run_fsm_state", "run_state", remove("run_fsm_state.json"), nature="repaired_shape"
    ),
}

DAMAGED_ONLY = tuple(name for name, row in DAMAGE.items() if row.nature == "damage")


def build_workspace(root: Path, name: str) -> Path:
    """A FINALIZED_DONE workspace, walked through the contract's own transitions (never a stamped JSON file)."""
    from architect_framework.application.fsm.run_fsm import RunFSM

    workspace = root / name
    workspace.mkdir(parents=True)
    fsm = RunFSM(CONTRACTS, workspace)
    fsm.ensure_run_id()
    for state in FINALIZED_PATH:
        fsm.transition_to(state, reason="M16-11 damaged-state fixture", expected_version=fsm.state_version)
    if fsm.current_state != "FINALIZED_DONE":
        raise AssertionError(f"the contract walk reached {fsm.current_state}, not FINALIZED_DONE")
    return workspace


def cli_run(workspace: Path, *argv: str) -> dict[str, Any]:
    """`architect-cli <argv>` through the product's own entry point: the exit code and the one JSON document."""
    from architect_framework.interfaces.cli.main import main

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["--workspace", str(workspace), *argv])
    try:
        payload = json.loads(out.getvalue())
    except ValueError:
        payload = {"status": "UNPARSEABLE", "raw": out.getvalue()[:400]}
    payload["_exit"] = code
    return payload


def code_in_text(text: str) -> str | None:
    """The first declared catalogue code a surface's free text names, or None.

    Reading the code out of text is what an operator must do with the MCP transport, so the module does exactly
    that rather than assuming the code arrives as a field.
    """
    return next((code for code in sorted(CATALOG) if code in text), None)


def mcp_observe(workspace: Path) -> dict[str, Any]:
    """`architect_runs_observe` as a HOST receives it: one JSON-RPC ``tools/call`` on the product's own server.

    The wire is measured, not the in-process method, because they are different facts: a failing ``tools/call``
    answers ``isError`` with the typed message in ``content`` and, for a raised domain error, no
    ``structuredContent`` at all. A damaged RUN STATE has no wire at all - the FSM refuses at construction - and
    that refusal is captured as a code rather than as a test error.
    """
    from architect_framework.domain.errors import AafError
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    try:
        server = ArchitectMcpServer(workspace)
    except AafError as error:  # the binding's typed refusal for a workspace it will not serve
        return {"status": "ERROR", "code": error.code, "reason": error.message, "_transport": "construction_refused"}
    result = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "architect_runs_observe", "arguments": {}}}
    )
    envelope = (result or {}).get("result") or {}
    structured = envelope.get("structuredContent") or {}
    if structured:
        return {**structured, "_transport": "structuredContent"}
    text = " ".join(str(part.get("text") or "") for part in envelope.get("content") or [])
    return {"status": "ERROR", "code": code_in_text(text), "reason": text[:400], "_transport": "content_text_only"}


def console_model(workspace: Path) -> dict[str, Any]:
    """The Console's real read-only HTTP contract, `/api/model`, on a loopback server with an ephemeral port."""
    import http.client

    from architect_framework.console.server_http import ConsoleService, make_server

    server = make_server(ConsoleService(workspace, 0))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", int(server.server_address[1]), timeout=60)
        connection.request("GET", "/api/model")
        response = connection.getresponse()
        body = response.read()
        connection.close()
        assert response.status == 200, (response.status, body[:300])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=20)
    return json.loads(body)  # type: ignore[no-any-return]


def console_failure(model: dict[str, Any], kind: str) -> dict[str, Any]:
    """The failure block the Console carries for one artifact class, from the section that reads that artifact."""
    section = model["sections"][CONSOLE_SECTION[kind]]
    return (section.get("data") or {}).get("failure") or {}  # type: ignore[no-any-return]


def console_code(model: dict[str, Any], kind: str) -> str | None:
    return console_failure(model, kind).get("code")  # type: ignore[no-any-return]


def repair_scope(root: Path) -> set[str]:
    """The layout keys `repair_runtime_state` treats as damaged state, derived by watching it work.

    Each runtime file is put into the shape repair exists to handle, one at a time, and the report names what it
    quarantined. Reading the function's own target list would let a change there silently outgrow the fixtures.
    """
    from architect_framework.application.kernel.state_repair import repair_runtime_state
    from architect_framework.application.workspace_layout import layout_for

    scope: set[str] = set()
    for key in REPAIR_SCOPE_KEYS:
        fresh = build_workspace(root, f"scope-{key}")
        target = (
            layout_for(fresh).path("receipts_dir") / "0123456789abcdef.json"
            if key == "receipts_dir"
            else layout_for(fresh).path(key)
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{not json", encoding="utf-8")
        if repair_runtime_state(fresh)["quarantined"]:
            scope.add(key)
    return scope


__all__ = [
    "CATALOG",
    "CONSOLE_SECTION",
    "DAMAGE",
    "DAMAGED_ONLY",
    "Damaged",
    "cli_run",
    "code_in_text",
    "console_code",
    "console_failure",
    "console_model",
    "build_workspace",
    "mcp_observe",
    "repair_scope",
]
