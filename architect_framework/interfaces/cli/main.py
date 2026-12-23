"""CLI entrypoint for Architect Agent Framework v1.0.0 (V15 security model).

Every command prints exactly one JSON document on stdout. The CLI and the MCP server are two bindings of the
same run service (decision D-08): the same trusted role and the same stage execution; only a host can dispatch
a worker, so only the ``mcp`` binding offers reviewer jobs.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from architect_framework import __version__
from architect_framework.application import observability as obs
from architect_framework.application.export_snapshot import export_snapshot, verify_snapshot
from architect_framework.application.recovery import recovery_for
from architect_framework.application.stages.stage2_solver import LEVELS
from architect_framework.domain.errors import AafError, PipelineError
from architect_framework.interfaces.bootstrap import (
    build_mcp_server,
    contract_repo_for,
    redact_text,
    redact_value,
)
from architect_framework.interfaces.cli.commands_config import SETTABLE as SETTABLE

if TYPE_CHECKING:  # typing only: build_server imports it at call time so the CLI never loads jsonschema
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

RUN_COMMANDS = ("start", "step", "observe", "doctor", "control", "change", "ask-user", "finalize", "mcp")
CHANGE_ACTIONS = {"detect": "detect", "impact": "impact", "reopen": "reopen_change"}  # CLI word -> runs_control action
OK_STATUSES = {
    "start": ("STARTED", "RESUMED", "PARTIAL"),
    "step": ("STEPPED", "STEP_NOOP", "AWAITING_USER"),
    "ask-user": ("ANSWER_RECORDED",),
    "finalize": ("FINALIZED",),
    "control": ("SUCCESS",),
    "change": ("SUCCESS", "CHANGE_OPEN", "NO_DRIFT"),
}


def build_server(command: str, workspace: Path | str, harness: str | None = None) -> ArchitectMcpServer:
    """Bind the run service for ``command``: one trusted role for every entry point.

    The server is imported lazily inside ``bootstrap.build_mcp_server`` so importing the CLI never loads jsonschema.
    """
    return build_mcp_server(command, workspace, harness=harness)


def _parser() -> argparse.ArgumentParser:
    from architect_framework.application.workspace_layout import layout_for

    receipts_dir = f"{layout_for(Path('.')).rel('receipts_dir')}/"
    parser = argparse.ArgumentParser(description=f"Architect Agent Framework {__version__}")
    parser.add_argument("--version", action="version", version=f"architect {__version__}")
    parser.add_argument("--workspace", default=None, help="Workspace root directory (default: the current folder; the MCP server asks its harness first)")
    sub = parser.add_subparsers(dest="command")

    doctor = sub.add_parser("doctor", help="Run contracts, schemas, and secret diagnostics")
    doctor.add_argument("--harness", default=None, help="Host to use; wins over detection")
    # M16-04: the effective configuration - what the product will actually use, not what a file says.
    config = sub.add_parser("config", help="Show the effective configuration after defaults, contract values and environment overrides")
    config.add_argument("--setting", default=None, help="One setting by name (default: every declared setting)")
    config.add_argument(
        "words",
        nargs="*",
        help="`get`; `add skill-root <folder>`; `remove skill-root <folder>`; `set decision-rail <auto|a|b>`; `set decision-model <jev|openai-compatible>`; `set document-language <tag>`; `set-key [decision]`; `remove-key [decision]`",
    )
    config.add_argument("--here", action="store_true", help="With set, set-key and remove-key: this folder's .aaf file, not the user's")
    config.add_argument("--base-url", default="", help="With `set decision-model openai-compatible`: the https base URL (http only on localhost)")
    config.add_argument("--model", default="", help="With `set decision-model openai-compatible`: the model id sent to that endpoint")
    config.add_argument("--stdin", action="store_true", help="With `set-key`: read the key from standard input instead of a hidden prompt")
    skills = sub.add_parser("skills", help="List the skill roots and the leaf frames each one gives (read-only)")
    skills.add_argument("words", nargs="*", help="`list`; `new <domain|archetype|task> <id> --root <path>`")
    skills.add_argument("--overrides", action="store_true", help="With list: only the leaves a higher-priority root replaced")
    skills.add_argument("--root", default=None, help="Root folder for skills new")
    verify = sub.add_parser("verify", help="Check a finished run offline: the Stage 4 gate and the completion receipt (exit 0 verified, 1 not, 2 error)")
    verify.add_argument("workspace_path", nargs="?", default=None, help="Workspace root (default: --workspace, then the current folder)")
    verify.add_argument("--receipt-id", default=None, help=f"Specific receipt id (including superseded receipts in {receipts_dir})")
    onboard = sub.add_parser("onboard", help="Check this folder and say what is in it; writes nothing unless --archive-legacy is given")
    onboard.add_argument("--harness", default=None, help="Target harness identifier declared by contracts/harnesses/*.yml")
    onboard.add_argument("--archive-legacy", action="store_true", help="Set old runtime state aside (the only write); your pages are checked unchanged")
    onboard.add_argument("--json", action="store_true", help="Accepted for compatibility; output is always JSON")

    install = sub.add_parser("install", help="Once per machine: register the MCP server with a harness that has no plugin system of its own (DSH)")
    install.add_argument("--harness", required=True, help="Harness identifier declared by contracts/harnesses/*.yml (dsh)")
    install.add_argument("--dry-run", action="store_true", help="Print the diff and write nothing")
    install.add_argument("--uninstall", action="store_true", help="Remove what install added (a backup of the earlier file is restored when nothing else changed)")

    start = sub.add_parser("start", help="Start an architecture run")
    start.add_argument("--goal", default="", help="Run goal")
    start.add_argument("--profile", default=None, choices=LEVELS, help="Run profile (document level); omit to choose interactively in Stage 0")
    start.add_argument("--harness", default=None, help="Host to use; wins over detection")
    start.add_argument("--sources", nargs="*", default=None, help="Source paths to scan in Stage 0")
    step = sub.add_parser("step", help="Step run state machine")
    step.add_argument("--harness", default=None, help="Harness id used for dispatch")
    step.add_argument("--rerun", action="store_true", help="Run the current stage again; on a blocked run, leave the block first")
    sub.add_parser("observe", help="Observe pipeline state and stage artifacts")
    control = sub.add_parser(
        "control", help="Stop, resume, repair, archive the legacy state of the run, or reopen the pages a change impacted"
    )
    control.add_argument("control_action", choices=("stop", "resume", "repair", "reopen", "archive_legacy"))

    def _control_error(msg: str) -> Any:
        raise PipelineError("ERR-CONTROL-ACTION-UNKNOWN", msg)

    control.error = _control_error  # type: ignore[method-assign]
    change = sub.add_parser(
        "change", help="After a source change: detect the drift, show the impact, reopen only what it touches"
    )
    change.add_argument("change_action", choices=tuple(CHANGE_ACTIONS))
    change.add_argument("--json", action="store_true", help="Accepted for compatibility; output is always JSON")
    ask = sub.add_parser("ask-user", help="Record the person's choice for an open interaction request")
    ask.add_argument("--request-id", required=True, help="The request id `observe` or a step result shows")
    ask.add_argument("--option", action="append", default=[], help="The option id chosen; repeat only where the request allows several")
    ask.add_argument("--text", help="The person's words: for a clarification, or the reason with the reject option")
    ask.add_argument("--idempotency-key", help="Sending the same answer again with the same key returns the first decision")
    snap = sub.add_parser("snapshot", help="Write or verify an offline snapshot of the run (NOT_LIVE, not a receipt)")
    snap_actions = snap.add_subparsers(dest="snapshot_action")
    snap_export = snap_actions.add_parser("export", help="Write the snapshot to an empty folder outside .aaf")
    snap_export.add_argument("--out", required=True, help="Empty or new folder for the snapshot")
    snap_verify = snap_actions.add_parser("verify", help="Check a snapshot folder against its recorded hash")
    snap_verify.add_argument("path", help="Snapshot folder")
    repair = sub.add_parser("repair", help="Quarantine unreadable runtime state files and rebuild what can be derived")
    finalize = sub.add_parser("finalize", help="Verify the run and sign its completion receipt")
    for subp in (start, step, control, change, snap_export, repair, finalize):
        subp.add_argument("--idempotency-key", help="Idempotency key; retries return first result, different payload raises ERR-IDEMPOTENCY-CONFLICT")
    mcp = sub.add_parser("mcp", help="Run MCP stdio server")
    mcp.add_argument("--harness", default=None, help="The host that starts this server (dsh); a host that sets no session signal must say so here")
    hook = sub.add_parser("hook", help="Run harness hook handler")
    hook.add_argument("event", nargs="?", default="", help="Hook event name (session-start, user-prompt-submit, pre-tool-use, subagent-start, subagent-stop, pre-compact, stop, observe)")
    hook.add_argument("--harness", default="claude", help="Harness descriptor id whose payload arrives on stdin (e.g. claude, codex, dsh; codex uses the Claude-compatible hook JSON format)")
    return parser


def _emit(payload: Any) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # the doctor marks and a person's words are not ASCII; a Windows console defaults to a legacy code page
    print(json.dumps(redact_value(payload, include_env=True), indent=2, ensure_ascii=False))


def _verify(workspace: Path, receipt_id: str | None = None) -> int:
    """`verify`: run the Stage 4 gate and check the active or superseded completion receipt, writing nothing (S08.3, S08.6)."""
    from architect_framework.interfaces.cli.commands_change import verify_command

    return verify_command(workspace, receipt_id=receipt_id, emit=_emit, failure=lambda exc: _failure(exc, workspace))


def _snapshot(args: argparse.Namespace, workspace: Path) -> int:
    if args.snapshot_action == "verify":
        verdict = verify_snapshot(Path(args.path))
        _emit({"status": "PASS" if verdict["valid"] else "FAIL", **verdict, "live_verification": False})
        return 0 if verdict["valid"] else 1
    if args.snapshot_action == "export":
        from architect_framework.application.kernel.idempotency import run_idempotent

        out_dir = Path(args.out).resolve()
        try:
            payload = run_idempotent(
                workspace,
                "cli:snapshot_export",
                {"out": out_dir.as_posix()},
                getattr(args, "idempotency_key", None),
                lambda: {"status": "EXPORTED_NOT_LIVE", "result": export_snapshot(workspace, Path(args.out), datetime.now(timezone.utc)), "live_verification": False},
            )
        except AafError as exc:
            _emit(_failure(exc, workspace))
            return 1
        _emit(payload)
        return 0
    _emit({"status": "ERROR", "code": "ERR-UNKNOWN-ACTION", "reason": "snapshot needs an action: export or verify"})
    return 2


def _install(args: argparse.Namespace) -> int:
    """The machine-level step (S18.8): one JSON document, the diff inside it; exit 0 only when the host now matches what was asked."""
    from architect_framework.interfaces import harness_install

    root = Path(__file__).resolve().parents[3]
    if args.uninstall:
        res = harness_install.uninstall(args.harness, plugin_root=root)
    else:
        res = harness_install.install(args.harness, plugin_root=root, dry_run=args.dry_run)
    _emit(res)
    if res.get("diff"):
        print(redact_text(str(res["diff"]), include_env=True), file=sys.stderr, end="")
    return 0 if res["status"] in ("INSTALLED", "ALREADY_INSTALLED", "UNINSTALLED", "NOT_INSTALLED", "DRY_RUN") else 1


def _onboard(args: argparse.Namespace, workspace: Path) -> int:
    from architect_framework.interfaces.cli.onboarding import WorkspaceOnboarder
    import yaml
    from architect_framework.interfaces.cli.onboard_check import check, page_hashes

    plugin_root = Path(__file__).resolve().parents[3]
    root = workspace.resolve()
    if args.harness is not None:
        from architect_framework.interfaces.bootstrap import harness_registry_for

        # Validate before any optional workspace mutation.
        harness_registry_for(plugin_root, root).get(args.harness)
    archived = None
    if args.archive_legacy:
        # the one write onboarding makes, and only when asked: the old state is set aside and the pages are proved unchanged
        before = page_hashes(root)
        archived = WorkspaceOnboarder(root, plugin_root).archive_legacy()
        if page_hashes(root) != before:
            print("ERR-TAMPER-DETECTED: a page changed while the old state was set aside.", file=sys.stderr)
            return 1
    doc = check(root, plugin_root, yaml.safe_load((plugin_root / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8")))
    if args.harness is not None:
        doc = {**doc, "harness": args.harness}
    if archived:
        doc = {**doc, "archived_to": archived}
    if doc["status"] == "SUCCESS":
        health = WorkspaceOnboarder(root, plugin_root).health()
        doc = {**doc, **health, "user_data_preserved": True, "version": __version__, "next_command": "architect-cli start --goal <goal>"}
        if not all(health.values()):
            doc["status"] = "FAILED"
    _emit(doc)
    return 0 if doc["status"] == "SUCCESS" else 1


def _say_host_required(res: dict[str, Any]) -> None:
    """A job only a host can dispatch: name the catalog code and the command to run there (F-PRD-08)."""
    action = res.get("action") if isinstance(res.get("action"), dict) else {}
    details = action.get("details") if isinstance(action.get("details"), dict) else {}
    if details.get("code") == "ERR-HOST-REQUIRED":
        entry = recovery_for(contract_repo_for(Path(__file__).resolve().parents[3]), "ERR-HOST-REQUIRED")
        print(f"ERR-HOST-REQUIRED: {entry.get('next_action')}", file=sys.stderr)


def _run_command(args: argparse.Namespace, workspace: Path) -> int:
    if args.command == "control" and args.control_action == "repair":
        return _repair(workspace, idempotency_key=args.idempotency_key, control_mode=True)
    if args.command == "mcp":
        from architect_framework.interfaces.mcp.stdio_launch import serve

        return serve(Path(__file__).resolve().parents[3], lambda folder: build_server("mcp", folder, getattr(args, "harness", None)), explicit=args.workspace)
    server = build_server(args.command, workspace, getattr(args, "harness", None))
    calls = {
        "doctor": lambda: server.architect_doctor(),
        "start": lambda: server.architect_run_start(goal=args.goal, profile=args.profile, sources=args.sources, idempotency_key=args.idempotency_key),
        "step": lambda: server.architect_run_step(harness=args.harness, rerun=args.rerun, idempotency_key=args.idempotency_key),
        "observe": lambda: server.architect_runs_observe(),
        "control": lambda: server.architect_runs_control(action=args.control_action, idempotency_key=args.idempotency_key),
        "change": lambda: server.architect_runs_control(action=CHANGE_ACTIONS[getattr(args, "change_action", "detect")], idempotency_key=args.idempotency_key),
        "ask-user": lambda: server.answer_interaction(args.request_id, option_ids=args.option, text=args.text, idempotency_key=args.idempotency_key, assurance="cli_relayed"),
        "finalize": lambda: server.architect_run_finalize(idempotency_key=args.idempotency_key),
    }
    res = server.with_user_view(calls[args.command]())
    _emit(res)
    _say_host_required(res)
    if args.command == "observe" and res.get("progress_line"):
        print(redact_text(str(res["progress_line"]), include_env=True), file=sys.stderr)
    if args.command == "doctor":
        return 0 if res.get("status") == "HEALTHY" else 1
    if args.command == "observe" or res.get("status") in OK_STATUSES[args.command]:
        return 0
    summary = f"{res.get('code') or 'ERR-' + args.command.upper()}: {res.get('reason') or res.get('blocked_reason') or res.get('status')}"
    print(redact_text(summary, include_env=True), file=sys.stderr)
    return 1


def _main(argv: list[str] | None = None, _ws_out: list[Path] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    workspace = Path(getattr(args, "workspace_path", None) or args.workspace or ".")
    if _ws_out is not None:
        _ws_out[0] = workspace
    if args.command == "verify":
        return _verify(workspace, receipt_id=getattr(args, "receipt_id", None))
    if args.command == "snapshot":
        return _snapshot(args, workspace)
    if args.command == "onboard":
        return _onboard(args, workspace)
    if args.command == "install":
        return _install(args)
    if args.command == "hook":
        from architect_framework.interfaces.hooks import main as hook_main

        return hook_main([args.event, "--harness", args.harness, "--workspace", str(workspace)])
    if args.command == "repair" or (args.command == "control" and args.control_action == "repair"):
        return _repair(
            workspace,
            idempotency_key=getattr(args, "idempotency_key", None),
            control_mode=args.command == "control",
        )
    if args.command == "skills":
        from architect_framework.interfaces.cli.commands_config import skills_command

        return skills_command(args.words, args.overrides, root=getattr(args, "root", None), workspace=workspace, emit=_emit)
    if args.command == "config":
        from architect_framework.interfaces.cli.commands_config import config_command

        return config_command(args.setting, workspace, args.words, args.here, base_url=args.base_url, model=args.model, from_stdin=args.stdin, emit=_emit, failure=_failure)
    if args.command in RUN_COMMANDS:
        return _run_command(args, workspace)
    parser.print_help()
    return 0


def _repair(workspace: Path, *, idempotency_key: str | None = None, control_mode: bool = False) -> int:
    """Runs without a server: a corrupt state file is exactly what stops the server from starting."""
    from architect_framework.interfaces.cli.commands_change import repair_command

    return repair_command(workspace, emit=_emit, idempotency_key=idempotency_key, control_mode=control_mode)


def _failure(exc: AafError, workspace: Path | None = None) -> dict[str, Any]:
    """A domain failure as one JSON document that says what to do next."""
    from architect_framework.application.read_models.user_view import error_view

    plugin_root = Path(__file__).resolve().parents[3]
    code = obs.resolve_catalog_code(exc.code)
    safe_reason = redact_text(exc.message, include_env=True)
    rec = redact_value(
        recovery_for(contract_repo_for(plugin_root), code, safe_reason, details=exc.details),
        include_env=True,
    )
    view = redact_value(
        error_view(workspace or Path("."), plugin_root, code, exc.details),
        include_env=True,
    )
    return {
        "status": "ERROR",
        "code": code,
        "message": safe_reason,
        "reason": safe_reason,
        "recovery": rec,
        "user_view": view,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: report domain failures with their stable ERR code and how to recover."""
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    obs.install_log_redaction()
    args_list = list(sys.argv[1:] if argv is None else argv)
    ws = Path(args_list[args_list.index("--workspace") + 1]) if "--workspace" in args_list and args_list.index("--workspace") + 1 < len(args_list) else Path(".")
    ws_out = [ws]
    try:
        return _main(args_list, ws_out)
    except AafError as exc:
        _emit(_failure(exc, ws_out[0]))
        print(f"{obs.resolve_catalog_code(exc.code)}: {redact_text(exc.message, include_env=True)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
