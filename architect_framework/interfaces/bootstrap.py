"""Workspace identity, config, skill-registry and harness-profile bootstrap (AAF-P1).

This service writes ONLY identity/metadata artifacts into ``.aaf``:

    .aaf/workspace.json              stable workspace identity
    .aaf/workspace-config.json       neutral config (profile/policy/control dirs)
    .aaf/skill-registry.json         capability snapshot + frame-inventory digest
    .aaf/skill-contracts.lock.json   skill contract lock (via the existing SkillBridge)
    .aaf/harness-profile.json        harness descriptor + probe + detection provenance

It never writes RunFSM state and never executes a stage producer: the single
bootstrap authority for run state is ``RunFSM`` reached through
``architect_run_start``. This keeps exactly one writer for the pipeline state
(AAF-C1 A4/A8).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from architect_framework import __version__
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.domain.identity import workspace_id_for
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.decision_rail import DecisionModel, RailChoice, RailSetting, effective_rail, resolve_decision_model, resolve_rail_setting
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.workspace_layout import WorkspaceLayout, ensure_aaf_dir, layout_for
from architect_framework.infrastructure.security.redaction import (
    DEFAULT_REDACTION_MARKER as DEFAULT_REDACTION_MARKER,
    redact_text as redact_text,
    redact_value as redact_value,
)


def run_key_store_for(workspace: Path, contracts_root: Path | None = None) -> RunKeyStore:
    """The workspace's durable run key store, built from KeyPolicy defaults: what every shipped entry point uses."""
    del contracts_root
    return RunKeyStore(workspace)


@dataclass(frozen=True)
class JevComposition:
    """The judge gateway the run uses, and what chose it: shown by doctor, never carrying the key."""

    gateway: Any
    setting: RailSetting
    choice: RailChoice
    key_source: str  # "set (env | workspace file | user file)" or "missing"; the value is never kept
    model: DecisionModel
    key_name: str = "decision"
    secrets_problems: tuple[dict[str, str], ...] = ()
    model_problem: str = ""

    def report(self) -> dict[str, Any]:
        """What doctor prints: the mode, the layer that set it, the rail asked first and why, the model, the key's source."""
        wanted_without_key = self.setting.mode == "a" and self.key_source == "missing"
        return {
            "mode": self.setting.mode,
            "source": self.setting.source,
            "effective": self.choice.rail,
            "reason": self.choice.reason,
            "key": self.key_source,
            "model": {
                "kind": self.model.kind,
                "label": self.model.label,
                "source": self.model.source,
                "endpoint_host": self.model.endpoint_host,
                **({"model_id": self.model.model_id} if self.model.model_id else {}),
                **({"problem": self.model_problem} if self.model_problem else {}),
            },
            "secrets_files": [dict(p) for p in self.secrets_problems],
            **({"note": self.setting.note} if self.setting.note else {}),
            **(
                {"message": f"The decision service has no key. In a terminal, run `architect-runtime config set-key {self.key_name}`."}
                if wanted_without_key
                else {}
            ),
        }


def build_decision_gateway(
    workspace: Path | None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
    *,
    transport: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> JevComposition:
    """Wire Rail A by the configured rail and model (SPEC_04 S04.3): the one place the mode, the key and the transport meet.

    ``transport`` is a seam for tests. With the mode `b`, or `auto` and no key, Rail A is switched off so the transport is never
    called; with `a` and no key the gateway records ``key_missing``. The key comes from `infrastructure/llm/key_store.py` (env, then
    the workspace file, then the user file) and goes to the transport and nowhere else.
    """
    env = os.environ if environ is None else environ
    from architect_framework.infrastructure.llm.decision_transport import build_decision_transport
    from architect_framework.infrastructure.llm.key_store import KeyStore
    from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway

    store = KeyStore(workspace, home) if workspace is not None else None
    model = resolve_decision_model(workspace, env, home)
    key_name = "decision"
    found = store.find(key_name, env) if store else KeyStore.from_env(key_name, env)
    setting = resolve_rail_setting(workspace, env, home)
    choice = effective_rail(setting, key_present=bool(found.value))
    call, problem = transport, ""
    if call is None:
        try:
            call = build_decision_transport(model.kind, found.value, base_url=model.base_url, model_id=model.model_id, environ=env)
        except ValueError as exc:  # an unusable model configuration: Rail B, and doctor says why
            problem = str(exc)
            choice = RailChoice("b", "the decision model is not usable")
    gateway = UnifiedJevGateway(transport_call=call, rail_a=not problem and (setting.mode == "a" or choice.rail == "a"), api_key=found.value)
    return JevComposition(gateway, setting, choice, found.label, model, key_name, tuple(store.problems()) if store else (), problem)


# Compatibility for callers using the historical JEV composition name.
build_jev_gateway = build_decision_gateway


def install_run_key_if_present(approval: RunKeyStore) -> bool:
    """Make the workspace's run key available to this process without creating it (a read-only check must write nothing).

    `RunKeyStore.durable_run_key` creates the key store and exports the public half on first use; `verify` uses this
    instead, so a machine without the key reports the receipt as unverifiable and stays unchanged.
    """
    root = approval.trust_root()
    if not root.exists():
        return False
    KeyProvider.install(root.derived_secret(approval.keys.run_key_context))
    return True


def verify_gate(workspace: Path, harness_id: str | None = None, *, receipt_id: str | None = None) -> dict[str, Any]:
    """Run the Stage 4 verification service on ``workspace`` and return its verdict; raises when it cannot run."""
    from architect_framework.application.change.recompute import verify_receipt
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService

    if not layout_for(workspace).aaf_dir.is_dir():
        # The service creates the control folder when it is built; a check of a folder that has no run must not do that.
        return {"status": "BLOCKED", "checks": {}, "violations": ["this folder has no run: the control folder is missing"], "total_pages": 0, "receipt": {"status": "MISSING"}, "source": "live_application_verifier"}
    verifier = Stage4VerificationService(
        workspace,
        contracts_repo=contract_repo_for(Path(__file__).resolve().parents[2]),
        gateway=build_decision_gateway(workspace).gateway,
        harness_id=harness_id,
    )
    report = verifier.verify_dag()
    receipt = verify_receipt(workspace, receipt_id=receipt_id) if receipt_id is not None else verifier.verify_completion_receipt()
    return {"status": report.status, "checks": report.checks, "violations": report.violations, "total_pages": report.total_pages, "receipt": receipt, "source": "live_application_verifier"}


@dataclass(frozen=True)
class ServerComposition:
    """Concrete adapters composed once for an ArchitectMcpServer instance."""

    contracts_repo: Any
    harness_registry: Any
    frame_catalog: Any
    asset_resolver: Any
    scanner: Any
    jev_composition: JevComposition
    jev_gateway: Any


def compose_server_runtime(workspace_root: Path | str, plugin_root: Path | str) -> ServerComposition:
    """Single composition root for MCP/CLI server dependencies and application port bindings."""
    from architect_framework.application import ports as app_ports
    from architect_framework.domain.ports import classifier_port
    from architect_framework.infrastructure.llm.unified_jev_gateway import JevGatewayClassifierAdapter

    ws, root = Path(workspace_root).resolve(), Path(plugin_root).resolve()
    repo, reg, cat, res, scan, jev = contract_repo_for(root), harness_registry_for(root, ws), frame_catalog_for(ws, root), asset_resolver_for(ws, root), secret_scanner(), build_decision_gateway(ws)
    classifier_port.bind_classifier_factory(JevGatewayClassifierAdapter)
    classifier_port.bind_classifier(JevGatewayClassifierAdapter(jev.gateway))
    app_ports.bind_ports(contract_repo=repo, jev_gateway=jev.gateway, scanner=scan, frame_catalog=cat, asset_resolver=res, harness_registry=reg)
    return ServerComposition(repo, reg, cat, res, scan, jev, jev.gateway)


def build_mcp_server(command: str, workspace: Path | str, harness: str | None = None) -> Any:
    """Bind the run key and construct ``ArchitectMcpServer`` for ``command`` (lazy import keeps CLI startup cheap)."""
    from architect_framework.interfaces.mcp.server import ArchitectMcpServer

    store = run_key_store_for(Path(workspace))
    if command in ("observe", "doctor", "mcp", "start"):
        install_run_key_if_present(store)
    else:
        KeyProvider.install(store.durable_run_key())
    server = ArchitectMcpServer(workspace, stage_execution_authority=True, caller_role="leader", reviewer_rail=command == "mcp", harness=harness)
    if command in ("mcp", "start"):
        server.set_durable_key_binder(lambda: KeyProvider.install(store.durable_run_key()))
    return server


def contract_repo_for(plugin_root: Path | str) -> Any:
    from architect_framework.infrastructure.contracts.repository import ContractRepository
    return ContractRepository(Path(plugin_root).resolve())


def harness_registry_for(plugin_root: Path | str, workspace_root: Path | str | None = None) -> Any:
    from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
    return HarnessRegistry(Path(plugin_root).resolve(), Path(workspace_root).resolve() if workspace_root is not None else None)


def frame_catalog_for(workspace_root: Path | str, plugin_root: Path | str) -> Any:
    from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
    return FrameCatalog(Path(workspace_root).resolve(), plugin_root=Path(plugin_root).resolve())


def asset_resolver_for(workspace_root: Path | str, plugin_root: Path | str) -> Any:
    from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
    return AssetResolver(Path(workspace_root).resolve(), plugin_root=Path(plugin_root).resolve())


def secret_scanner() -> Any:
    from architect_framework.infrastructure.security.secret_scanner import SecretScanner
    return SecretScanner()


def distribution_surface_roots() -> tuple[str, ...]:
    from architect_framework.infrastructure.security.secret_scanner import DISTRIBUTION_SURFACE_ROOTS
    return tuple(DISTRIBUTION_SURFACE_ROOTS)


def workspace_layout_for(workspace_root: Path | str, plugin_root: Path | str) -> WorkspaceLayout:
    return WorkspaceLayout(Path(workspace_root).resolve(), contract_repo_for(plugin_root).load("workspace-layout"))


def key_store_for(workspace_root: Path | str, home: Path | str | None = None) -> Any:
    from architect_framework.infrastructure.llm.key_store import KeyStore
    return KeyStore(workspace_root, home)


def decision_key_names() -> tuple[str, ...]:
    from architect_framework.infrastructure.llm.key_store import KEYS
    return tuple(KEYS)


def display_decision_url(kind: str, url: str) -> str:
    """Validate before reporting even when a missing key skipped transport construction."""
    from architect_framework.infrastructure.llm.decision_transport import OpenAICompatibleTransport
    from architect_framework.infrastructure.llm.jev_transport import validate_egress_endpoint

    if not url:
        return ""
    try:
        if kind == "jev":
            validate_egress_endpoint(url)
        else:
            OpenAICompatibleTransport.validate_base_url(url)
    except ValueError:
        return DEFAULT_REDACTION_MARKER
    return url


def jev_transport_defaults() -> tuple[str, str, int]:
    from architect_framework.infrastructure.llm.jev_transport import DEFAULT_ENDPOINT, DEFAULT_MODEL, MAX_STATE_CHARS
    return DEFAULT_ENDPOINT, DEFAULT_MODEL, MAX_STATE_CHARS


def code_index_config(workspace_root: Path | str, environ: Mapping[str, str] | None = None, home: Path | None = None) -> tuple[str, str, str, str]:
    from architect_framework.infrastructure.code_index.codegraph_adapter import BIN_ENV, CONFIG_KEY, resolve_binary
    binary, origin = resolve_binary(workspace_root, environ, home)
    return BIN_ENV, CONFIG_KEY, binary, origin


def code_index_report_for(workspace_root: Path | str) -> dict[str, Any]:
    from architect_framework.infrastructure.code_index.codegraph_adapter import code_index_report
    return code_index_report(workspace_root)


def harness_doctor_rows(harness_registry: Any, plugin_root: Path) -> list[dict[str, Any]]:
    from architect_framework.infrastructure.harnesses.capability_sheet import doctor_rows
    return doctor_rows(harness_registry, plugin_root)


def add_skill_root(folder: str) -> Path:
    from architect_framework.infrastructure.skills import skill_roots
    return skill_roots.add_root(folder)


def remove_skill_root(folder: str) -> tuple[Path, bool]:
    from architect_framework.infrastructure.skills import skill_roots
    return skill_roots.remove_root(folder)


def inspect_skill_roots(bundled: Path, *, overrides: bool = False) -> tuple[bool, dict[str, Any]]:
    from architect_framework.infrastructure.skills import skill_roots

    roots = skill_roots.resolve(bundled)
    rows = [row for row in skill_roots.leaves(roots) if row["overridden"]] if overrides else skill_roots.leaves(roots)
    payload = {"status": "SUCCESS" if skill_roots.can_start(roots) else "ERROR", "roots": [r.as_dict() for r in roots], "errors": skill_roots.errors(roots), "leaf_count": len(rows), "leaves": rows}
    return bool(skill_roots.can_start(roots)), payload


def scaffold_skill(words: list[str], *, root: str | None = None) -> int:
    from architect_framework.infrastructure.skills.frame_scaffold import run_skills_new
    return run_skills_new(words, root=root)


def effective_skill_catalog(bundled: Path, *, overrides: bool = False) -> dict[str, Any]:
    from architect_framework.infrastructure.skills import skill_roots
    return skill_roots.effective_catalog(bundled, overrides=overrides)


def harness_support(descriptor: Mapping[str, Any], probe: Mapping[str, Any], detection_source: str) -> dict[str, str]:
    """One label for what is known about the host: ``conformance`` and ``support_level`` always agree.

    A host that was only guessed (fallback) or is unknown is ``unknown`` on both. Otherwise both take the
    descriptor's declared conformance (``supported`` needs live-host evidence recorded in the descriptor).
    """
    if detection_source in {"fallback", "unknown"}:
        return {"conformance": "unknown", "support_level": "unknown"}
    conformance = str((descriptor.get("dispatch_strategy") or {}).get("conformance") or probe.get("dispatch_conformance") or "unknown")
    return {"conformance": conformance, "support_level": conformance}


class WorkspaceBootstrapService:
    """Create the real workspace identity/config/skill/harness artifacts."""

    def __init__(
        self,
        workspace_root: Path | str,
        plugin_root: Path | str,
        *,
        contracts_repo: Any,
        harness_id: str | None,
        detection_source: str,
        detection_signals: list[str] | None = None,
        harness_descriptor: Mapping[str, Any] | None = None,
        harness_probe: Mapping[str, Any] | None = None,
        capabilities: Mapping[str, Any] | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.plugin_root = Path(plugin_root).resolve()
        self.contracts_repo = contracts_repo
        self.harness_id = harness_id
        self.detection_source = detection_source
        self.detection_signals = list(detection_signals or [])
        self.harness_descriptor = dict(harness_descriptor or {})
        self.harness_probe = dict(harness_probe or {})
        self.capabilities = dict(capabilities or {})
        self.layout = layout_for(self.workspace_root)
        self.aaf_dir = self.layout.aaf_dir

    # ------------------------------------------------------------------ public
    def initialize(self, *, force: bool = False) -> dict[str, Any]:
        """Write/refresh the metadata artifacts; never touches pipeline state."""
        ensure_aaf_dir(self.aaf_dir)
        created: dict[str, str] = {}
        failures: list[str] = []
        now = datetime.now(timezone.utc).isoformat()
        workspace_id = workspace_id_for(self.workspace_root)

        def write(relative: str, payload: Mapping[str, Any]) -> None:
            target = self.workspace_root / relative
            if target.exists() and not force:
                created[relative] = hashlib.sha256(target.read_bytes()).hexdigest()
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(target, json.dumps(dict(payload), indent=2))
            created[relative] = hashlib.sha256(target.read_bytes()).hexdigest()

        try:
            write(
                self.layout.rel("workspace_identity"),
                {
                    "schema_version": "aaf-workspace/v1",
                    "workspace_id": workspace_id,
                    "workspace_root": str(self.workspace_root),
                    "project_slug": self.workspace_root.name,
                    "plugin_version": __version__,
                    "harness": self.harness_id,
                    "created_at": now,
                },
            )
        except Exception as exc:  # noqa: BLE001 - report honestly, never fake readiness
            # justified: per-artifact bootstrap isolation - one metadata artifact failing must not abort the others; the failure is collected into `failures` with its type and the status becomes FAILED
            failures.append(f"workspace identity: {type(exc).__name__}: {exc}")

        try:
            profile_payload = {
                "schema_version": "aaf-workspace-profile/v1",
                "workspace_id": workspace_id,
                "workspace_root": str(self.workspace_root),
                "project_slug": self.workspace_root.name,
                "profile": "standard",
                "policy": {},
                "runtime": {},
                "control_directories": list(self.harness_descriptor.get("config_dirs") or []),
                "sdd_workspace_yaml_equivalent": (
                    "The V14 root sdd-workspace.yml is superseded by this profile plus "
                    f"{self.layout.rel('workspace_config')}. RunFSM stays the single pipeline-state authority."
                ),
                "created_at": now,
            }
            # POST-C09: workspace-profile.json is the canonical identity/config
            # document (V14 sdd-workspace.yml equivalent); workspace-config.json is a
            # documented byte-identical mirror kept for existing consumers, written by
            # the same single bootstrap writer.
            write(
                self.layout.rel("workspace_profile"),
                profile_payload,
            )
            write(self.layout.rel("workspace_config"), profile_payload)
        except Exception as exc:  # noqa: BLE001
            # justified: per-artifact bootstrap isolation - same contract as the workspace identity block
            failures.append(f"workspace config: {type(exc).__name__}: {exc}")

        try:
            from architect_framework.infrastructure.skills.skill_bridge import SkillBridge

            bridge = SkillBridge(self.workspace_root, plugin_root=self.plugin_root)
            snapshot = bridge.get_capability_snapshot(run_id="bootstrap")
            capability_states: dict[str, int] = {}
            for state in snapshot.capability_states.values():
                capability_states[state] = capability_states.get(state, 0) + 1
            existing_lock = self.aaf_dir / "skill-contracts.lock.json"
            if force or not existing_lock.is_file():
                lock_path = bridge.write_contracts_lock(self.workspace_root, [], run_id="bootstrap")
            else:
                lock_path = existing_lock
            reg_rel = self.layout.rel("skill_registry")
            reg_path = bridge.write_bootstrap_snapshot(
                {
                    "generated_at": now,
                    "run_id": "bootstrap",
                    "snapshot_id": snapshot.snapshot_id,
                    "frames_total": len(snapshot.frame_inventory),
                    "capability_states": capability_states,
                    "active_skills": len(snapshot.active_skills),
                    "frame_inventory_digest": snapshot.frame_inventory_digest,
                    "contract_manifest_digest": snapshot.contract_manifest_digest,
                    "contracts_lock": lock_path.relative_to(self.workspace_root).as_posix(),
                },
                force=force,
            )
            created[reg_rel] = hashlib.sha256(reg_path.read_bytes()).hexdigest()
        except Exception as exc:  # noqa: BLE001
            # justified: per-artifact bootstrap isolation - same contract as the workspace identity block
            failures.append(f"skill registry/lock: {type(exc).__name__}: {exc}")

        try:
            write(
                self.layout.rel("harness_profile"),
                {
                    "schema_version": "aaf-harness-profile/v1",
                    "generated_at": now,
                    "harness": self.harness_id,
                    # A6: provenance of the harness id. A default descriptor fallback
                    # must never be presented as a detected host.
                    "detection_source": self.detection_source,
                    "detection_signals": self.detection_signals,
                    # Fallback/unknown detection must never read as fully supported.
                    **harness_support(self.harness_descriptor, self.harness_probe, self.detection_source),
                    "descriptor": f"contracts/harnesses/{self.harness_id}.yml" if self.harness_id else None,
                    "plugin_manifest_rel": self.harness_descriptor.get("plugin_manifest_rel"),
                    "probe": self.harness_probe,
                    "capabilities": {
                        "protocol_version": self.capabilities.get("protocol_version"),
                        "stages": self.capabilities.get("stages"),
                        "tool_count": self.capabilities.get("tool_count"),
                        "attestation_ceiling": self.capabilities.get("attestation_ceiling"),
                    },
                },
            )
        except Exception as exc:  # noqa: BLE001
            # justified: per-artifact bootstrap isolation - same contract as the workspace identity block
            failures.append(f"harness profile: {type(exc).__name__}: {exc}")

        try:
            ignore_entry = self.layout.ensure_ignored()
        except OSError as exc:
            ignore_entry = "failed"
            failures.append(f"ignore entry: {type(exc).__name__}: {exc}")
        return {
            "status": "INITIALIZED" if not failures else "FAILED",
            "ignore_entry": ignore_entry,
            "workspace_id": workspace_id,
            "detection_source": self.detection_source,
            "created": created,
            "failures": failures,
        }


__all__ = [
    "DEFAULT_REDACTION_MARKER", "JevComposition", "ServerComposition", "WorkspaceBootstrapService",
    "add_skill_root", "asset_resolver_for", "build_decision_gateway", "build_jev_gateway", "build_mcp_server",
    "code_index_config", "code_index_report_for", "compose_server_runtime", "contract_repo_for",
    "decision_key_names", "display_decision_url", "distribution_surface_roots", "effective_skill_catalog", "frame_catalog_for",
    "harness_doctor_rows", "harness_registry_for", "harness_support", "inspect_skill_roots",
    "install_run_key_if_present", "jev_transport_defaults", "key_store_for", "redact_text",
    "redact_value", "remove_skill_root", "run_key_store_for", "scaffold_skill",
    "secret_scanner", "verify_gate", "workspace_layout_for",
]
