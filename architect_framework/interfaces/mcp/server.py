"""Clean Hexagonal MCP Server exposing the 12 standard Architect tools (V32 Section 3.1 & 3.2).

Invariants:
1. Exposes exactly the 12 standard MCP tools (the ledger in docs/project-docs.md, decision D-10).
2. Ultra-Thin Relay: advances state machine and forwards action envelopes.
3. Zero shell commands or direct file mutations by Leader.
4. Server is the trust boundary (§17.9): every handler authorizes the caller role
   bound at construction (never a tools/call argument); every file-mutating
   completion requires a verified single-use lease and passes PathGuard
   containment + idempotent journaled commit. A completion with no pages/payload
   is an explicit inert no-write path.

The tools live in cohesive modules (tools_run, tools_jobs, tools_observe); this module composes them, binds the
caller authority and speaks the JSON-RPC protocol.
"""

from __future__ import annotations

import inspect
import json
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from architect_framework.application.documents.disk_sync import enrich_user_view_with_disk_sync
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager
from architect_framework.application.kernel.lease_store import LeaseStore
from architect_framework.application.kernel.role_authz import ROLE_ALIASES, TOOL_ROLES, RoleAuthorizer
from architect_framework.application.kernel.session_audit import SessionLogAuditor
from architect_framework.application.kernel.state_seal import StateSealManager
from architect_framework.application.observability import (
    emit_structured_log,
    install_log_redaction,
    redact_log_text,
    resolve_catalog_code,
)
from architect_framework.application.orchestrator import UltraThinLeader
from architect_framework.application.recovery import recovery_for
from architect_framework.application.run_service import RunService
from architect_framework.application.stages.plan_approval import approval_error
from architect_framework.application.stages.stage_runner import StageExecutionService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import AafError
from architect_framework.interfaces.bootstrap import (
    DEFAULT_REDACTION_MARKER,
    compose_server_runtime,
    redact_text,
    redact_value,
)
from architect_framework.interfaces.hook_scope import IMPLEMENTED_LEVEL
from architect_framework.interfaces.mcp.tools_jobs import JobTools
from architect_framework.application.read_models.user_view import build_user_view, error_view
from architect_framework.interfaces.mcp.stdio_launch import initialize_result, serve
from architect_framework.interfaces.mcp.tool_registry import build_tool_table
from architect_framework.interfaces.mcp.tools_observe import PUBLIC_TOOLS, ObserveTools
from architect_framework.interfaces.mcp.tools_run import RunTools


class ArchitectMcpServer(RunTools, JobTools, ObserveTools):
    """Standard 12-tool MCP Server for Architect Agent Framework.

    C03 caller authority: the caller role is bound at construction by the trusted
    composition root (``caller_role``) and never read from ``tools/call`` params.
    Direct in-process construction defaults to the Leader role (CLI/test composition
    root). The host-facing MCP stdio entrypoint (``architect_runtime.py mcp``) is
    constructed with ``caller_role="user"`` (least privilege: read/observe/ask
    tools only); privileged tools (run_start, job_complete, run_finalize,
    runs_control) then fail closed with ERR-UNAUTHORIZED-WRITE until an explicit
    in-process ``set_role`` elevation by a trusted caller.
    """

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_dir: Path | str | None = None,
        *,
        stage_execution_authority: bool = True,
        caller_role: str = "leader",
        reviewer_rail: bool = True,
        harness: str | None = None,
        eval_dir: Path | str | None = None,
    ) -> None:
        if caller_role == "leader" and not stage_execution_authority:
            # A leader that executes no stage would move the state machine with no work behind it.
            raise ValueError("a leader must be able to execute stages: use caller_role='user' for an untrusted caller")
        self.workspace_root = Path(workspace_root).resolve()
        self.eval_dir = Path(eval_dir).resolve() if eval_dir is not None else None
        self.layout = layout_for(self.workspace_root)
        self._locate_contracts(contracts_dir)
        composed = compose_server_runtime(self.workspace_root, self.plugin_root)
        self.contracts_repo = composed.contracts_repo
        self.harness_registry = composed.harness_registry
        self.frame_catalog = composed.frame_catalog
        self.asset_resolver = composed.asset_resolver
        self.scanner = composed.scanner
        self.jev_composition = composed.jev_composition
        self.jev_gateway = composed.jev_gateway
        self.explicit_harness = harness
        self._detect_harness(harness)
        self.fsm = RunFSM(self.contracts_dir, self.workspace_root)
        self.leader = UltraThinLeader(
            self.fsm, plan_approved=self._plan_is_approved, harness_id=self.active_harness_id
        )
        self.key_provider = KeyProvider.get_run_key()
        self._durable_key_binder: Callable[[], KeyProvider] | None = None
        self.state_seal_mgr = StateSealManager(self.workspace_root, self.key_provider)
        # M4-01: leases are persisted in the workspace, so a restarted server still refuses a stale worker.
        self.lease_manager = LeaseManager(self.key_provider, store=LeaseStore(self.workspace_root))
        install_log_redaction()
        self._bind_authority(caller_role, stage_execution_authority, reviewer_rail)

    def _locate_contracts(self, contracts_dir: Path | str | None) -> None:
        repo_root = Path(__file__).resolve().parents[3]
        if contracts_dir:
            self.contracts_dir = Path(contracts_dir).resolve()
        elif (self.workspace_root / "contracts" / "index.yml").is_file():
            self.contracts_dir = self.workspace_root / "contracts"
        elif (repo_root / "contracts" / "index.yml").is_file():
            self.contracts_dir = repo_root / "contracts"
        elif (self.workspace_root / "contracts").is_dir():
            self.contracts_dir = self.workspace_root / "contracts"
        elif (repo_root / "contracts").is_dir():
            self.contracts_dir = repo_root / "contracts"
        else:
            self.contracts_dir = self.workspace_root / "contracts"
        if self.contracts_dir == repo_root / "contracts":
            plugin_root = repo_root
        elif (self.contracts_dir.parent / "contracts" / "index.yml").is_file():
            plugin_root = self.contracts_dir.parent
        else:
            plugin_root = repo_root
        self.plugin_root = Path(plugin_root).resolve()

    def _detect_harness(self, harness: str | None) -> None:
        try:
            (
                self.active_harness_id,
                self.harness_detection_source,
                self.harness_detection_signals,
            ) = self.harness_registry.detect_with_details(workspace_root=self.workspace_root, explicit=harness)
            self.harness_detection_error = None
        except (AafError, OSError) as exc:
            self.active_harness_id = None
            self.harness_detection_source = "unknown"
            self.harness_detection_signals = []
            self.harness_detection_error = str(exc)

    def _bind_authority(
        self,
        caller_role: str,
        stage_execution_authority: bool,
        reviewer_rail: bool,
    ) -> None:
        # KRN-011 (P0): Leader/Subagent/User roles resolved from agents/*.md front matter and ROLE_TOKENS.
        self.role_authz = RoleAuthorizer(self.contracts_dir)
        # C03: least privilege is chosen by the caller's construction context, never
        # by an untrusted tool payload. Unknown roles are rejected here.
        self._role = self.role_authz.normalize_role(caller_role)
        self.caller_role_source = "trusted_construction_root"
        # KRN-014: host session-log auditor for human-answer attestation.
        self.session_auditor = SessionLogAuditor(self.contracts_dir)
        # KRN-015: once stopped/aborted, no further commits are accepted.
        # A1/C03: deterministic stage execution is a trusted-composition-root action.
        # Direct in-process construction (CLI start/step, application bootstrap) is
        # trusted; the host-facing MCP stdio entrypoint (`architect_runtime.py mcp`)
        # is created with this False until an out-of-band caller elevation exists.
        self.stage_execution_authority = bool(stage_execution_authority)
        self.reviewer_rail = reviewer_rail
        # AAF-P1: deterministic in-process Stage 0-4 execution for the trusted
        # composition root (MCP/CLI), so a fresh workspace is actually bootstrapped.
        self.stage_execution = StageExecutionService(
            self.workspace_root,
            contracts_repo=self.contracts_repo,
            jev_gateway=self.jev_gateway,
            frame_catalog=self.frame_catalog,
            asset_resolver=self.asset_resolver,
            lease_manager=self.lease_manager,
            harness_id=self.active_harness_id,
            reviewer_rail=reviewer_rail,
            eval_dir=self.eval_dir,
        )
        self.run_service = RunService(
            workspace_root=self.workspace_root,
            layout=self.layout,
            fsm=self.fsm,
            leader=self.leader,
            stage_execution=self.stage_execution,
            lease_manager=self.lease_manager,
            contracts_repo=self.contracts_repo,
            harness_registry=self.harness_registry,
            state_seal=self.state_seal_mgr,
            bootstrap=self._bootstrap_workspace,
            active_harness_id=self.active_harness_id,
            harness_detection_source=self.harness_detection_source,
            stage_execution_authority=self.stage_execution_authority,
            reviewer_rail=reviewer_rail,
            ensure_run_key=self._ensure_durable_key,
        )
        self.stage_execution.run_id_provider = self.fsm.ensure_run_id
        if reviewer_rail:
            self.leader.lease_factory = self.run_service.lease_for_job

    # Backward-compatible views over the contract-driven role map (tests inspect these).
    @property
    def _roles(self) -> set[str]:
        return (
            {"orchestrator", "leader", "subagent", "user"} | set(ROLE_ALIASES.keys()) | set(self.role_authz.agent_ids)
        )

    @property
    def _tool_roles(self) -> dict[str, set[str]]:
        res: dict[str, set[str]] = {}
        for tool, roles in TOOL_ROLES.items():
            if roles == frozenset({"leader"}):
                res[tool] = {"orchestrator"}
            else:
                res[tool] = {r.replace("leader", "orchestrator") for r in roles}
        return res

    def _plan_is_approved(self) -> bool:
        """True when the plan on disk carries the person's recorded `approve` answer for its current digest."""
        preview_path = self.layout.path("tree_preview")
        if not preview_path.is_file() or preview_path.is_symlink():
            return False
        try:
            preview = json.loads(preview_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(preview, dict) and approval_error(self.workspace_root, preview) is None

    def capability_matrix(self) -> dict[str, Any]:
        """Honest capability/enforcement matrix for the current caller and host."""
        privileged = (
            "architect_run_start",
            "architect_job_complete",
            "architect_run_finalize",
            "architect_runs_control",
        )
        return {
            "caller_role": self._role,
            "elevation_path": "trusted in-process construction (caller_role) or explicit set_role by the composition root; never a tools/call argument",
            "privileged_tools": list(privileged),
            "privileged_allowed": all(self._role in TOOL_ROLES.get(tool, frozenset()) for tool in privileged),
            "stage_execution": "TRUSTED_LOCAL_COMPOSITION_ROOT"
            if self.stage_execution_authority
            else "UNAVAILABLE_UNTIL_C03",
            "write_enforcement": "PARTIAL: server-side PathGuard/role/lease/atomic-commit are authoritative; the pre-tool-use hook also blocks a worker's out-of-scope writes but is registered-not-verified in a live host",
            "hook_enforcement": f"{IMPLEMENTED_LEVEL}:NOT_HOST_VERIFIED",
            "programmatic_defaults": (
                "Direct in-process ArchitectMcpServer() construction is the trusted composition root "
                "(stage_execution_authority=True, caller_role=leader). Embedders that host untrusted callers "
                "must pass stage_execution_authority=False and caller_role='user'; the CLI `mcp` entrypoint "
                "does exactly that."
            ),
            "relay_mode_fsm_advancement": (
                "In relay mode (stage_execution_authority=False) start/step only advance the RunFSM state and "
                "persist canonical state/events; they execute no producer and claim no artifact acceptance. "
                "This is intended (host worker dispatches), documented, and NOT a P1/P2 acceptance signal."
            ),
        }

    def set_role(self, role: str) -> None:
        # Normalizes leader/subagent/user (and registered agent ids) via agents/*.md front matter;
        # raises SecurityError on unknown role.
        self._role = self.role_authz.normalize_role(role)

    def set_durable_key_binder(self, binder: Callable[[], KeyProvider]) -> None:
        self._durable_key_binder = binder

    def rebind_key_provider(self, key_provider: KeyProvider) -> None:
        self.key_provider = key_provider
        self.state_seal_mgr.key_provider = key_provider
        self.lease_manager.key_provider = key_provider

    def _ensure_durable_key(self) -> None:
        if self._durable_key_binder is not None:
            binder = self._durable_key_binder
            self._durable_key_binder = None
            self.rebind_key_provider(binder())

    def _current_run_meta(self) -> tuple[str, int, str | None]:
        return self.fsm.current_state, self.fsm.state_version, self.fsm.run_id

    def _authorize(self, tool: str) -> None:
        # KRN-011 (P0): handler-level role authorization; deny by default.
        self._role = self.role_authz.authorize(tool, self._role)
        if tool in ("architect_run_step", "architect_job_complete", "architect_ask_user", "architect_run_finalize", "architect_runs_control"):
            self._ensure_durable_key()

    @classmethod
    def tool_table(cls) -> dict[str, dict[str, Any]]:
        """Single MCP tool table derived from live ArchitectMcpServer methods and capabilities (S17.2 A-07)."""
        return build_tool_table(cls, PUBLIC_TOOLS)

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec["name"],
                "description": spec["description"],
                "inputSchema": spec["input_schema"],
            }
            for spec in self.tool_table().values()
        ]

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        args = dict(arguments or {})
        method = getattr(self, name, None)
        if not callable(method) or not name.startswith("architect_"):
            trace_id = self.fsm.ensure_trace_id()
            msg = redact_log_text(f"Unknown tool: {name}")
            emit_structured_log(
                logging.getLogger("architect_framework.interfaces.mcp.server"),
                logging.WARNING,
                "unknown_tool",
                run_id=self.fsm.ensure_run_id(),
                trace_id=trace_id,
                code="ERR-UNKNOWN-ACTION",
                message=msg,
            )
            return {
                "status": "ERROR",
                "code": "ERR-UNKNOWN-ACTION",
                "trace_id": trace_id,
                "message": msg,
                "recovery": recovery_for(self.contracts_repo, "ERR-UNKNOWN-ACTION", msg),
            }
        sig = inspect.signature(method)
        call_kwargs = {k: v for k, v in args.items() if k in sig.parameters}
        return self.with_user_view(method(**call_kwargs))

    def with_user_view(self, result: Any) -> Any:
        """S18.2: every result carries the one `user_view`, built from the state the runtime holds after the call."""
        if isinstance(result, dict) and "user_view" not in result:
            view = build_user_view(self.workspace_root, self.plugin_root)
            if isinstance(result.get("head_vs_disk"), Mapping):
                view = enrich_user_view_with_disk_sync(
                    view,
                    result["head_vs_disk"],
                    control_dir=self.layout.aaf_dir.name,
                )
            result = {**result, "user_view": view}
        return result

    def handle_message(self, message: Mapping[str, Any]) -> dict[str, Any] | None:
        mid = message.get("id")
        if mid is None:
            return None
        method = str(message.get("method") or "")
        params = message.get("params") if isinstance(message.get("params"), Mapping) else {}
        if method == "initialize":
            result: dict[str, Any] = initialize_result(params)
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": self.list_tools()}
        elif method == "tools/call":
            result = self._tools_call_result(params)
        else:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _tools_call_result(self, params: Mapping[str, Any]) -> dict[str, Any]:
        tname = str(params.get("name") or "")
        targs = params.get("arguments") if isinstance(params.get("arguments"), Mapping) else {}
        marker = getattr(getattr(self, "layout", None), "redaction_marker", DEFAULT_REDACTION_MARKER)
        try:
            res = self.call_tool(tname, targs)
            if isinstance(res, dict):
                res = redact_value(res, marker, include_env=True)
            is_err = isinstance(res, dict) and res.get("status") in {"ERROR", "FAILED", "BLOCKED"}
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "structuredContent": res if isinstance(res, dict) else {},
                "isError": is_err,
            }
        except Exception as exc:
            # justified: JSON-RPC method boundary - a tool that raises must become an `isError` result so the stdio loop keeps serving, never a protocol-level crash
            trace_id = self.fsm.ensure_trace_id()
            run_id = self.fsm.ensure_run_id()
            safe_exc = redact_text(str(exc), marker, include_env=True)
            code = resolve_catalog_code(getattr(exc, "code", None))
            emit_structured_log(
                logging.getLogger("architect_framework.interfaces.mcp.server"),
                logging.ERROR,
                "mcp_tool_error",
                run_id=run_id,
                trace_id=trace_id,
                code=code,
                message=safe_exc,
                tool=tname,
            )
            result: dict[str, Any] = {"content": [{"type": "text", "text": safe_exc}], "isError": True}
            if isinstance(exc, AafError):
                # S18.2: a refusal reaches the person in the catalog's words, with the file to act on, never as a raw error text
                view = redact_value(error_view(self.workspace_root, self.plugin_root, code, exc.details), marker, include_env=True)
                rec = redact_value(recovery_for(self.contracts_repo, code, safe_exc, details=exc.details), marker, include_env=True)
                result["structuredContent"] = {
                    "status": "ERROR",
                    "code": code,
                    "trace_id": trace_id,
                    "message": safe_exc,
                    "recovery": rec,
                    "user_view": view,
                }
            else:
                result["structuredContent"] = {
                    "status": "ERROR",
                    "code": code,
                    "trace_id": trace_id,
                    "message": safe_exc,
                }
            return result


__all__ = ["ArchitectMcpServer"]

def main(argv: list[str] | None = None) -> int:
    """Serve MCP over stdio through the one composition the CLI uses (DF-03): `build_server("mcp", workspace)`."""
    import argparse

    from architect_framework.interfaces.cli.main import build_server

    parser = argparse.ArgumentParser(description="Architect Agent Framework MCP Server")
    parser.add_argument("--workspace", default=None, help="Workspace root directory (default: the harness's project folder, then its roots, then the current folder)")
    args = parser.parse_args(argv)
    return serve(Path(__file__).resolve().parents[3], lambda folder: build_server("mcp", folder), explicit=args.workspace)


if __name__ == "__main__":
    sys.exit(main())
