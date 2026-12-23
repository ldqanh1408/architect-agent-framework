"""Observation, control and diagnostic tools of the MCP server.

Behaviour lives here unchanged from the former single server module; ``ArchitectMcpServer`` composes it.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from architect_framework import __version__
from architect_framework.application.change.drift import detect_drift
from architect_framework.application.change.impact import compute_impact
from architect_framework.application.change.rework import reopen_change
from architect_framework.application.documents.disk_sync import inspect_disk_vs_head, sync_disk_revisions
from architect_framework.application.kernel.idempotency import run_idempotent
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.session_audit import SESSION_LOG_ATTESTATION_CEILING
from architect_framework.application.kernel.state_repair import repair_runtime_state, verify_observed_state_integrity
from architect_framework.application.observability import (
    emit_structured_log,
    install_log_redaction,
    redact_log_text,
    resolve_catalog_code,
)
from architect_framework.application.observability_store import observe_observability
from architect_framework.application.stages.display_projections import project_display_artifacts
from architect_framework.application.stages.repair_impact import reopen_impacted
from architect_framework.application.stages.stage1_astgrep import astgrep_report
from architect_framework.application.stages.stage3_wave_audit import (
    audit_active_wave,
    has_wave_baseline_entry,
    retire_wave_baseline,
)
from architect_framework.domain.errors import AafError, PipelineError, SecurityError
from architect_framework.application.read_models.progress import attach_progress
from architect_framework.application.read_models.user_view import build_user_view, doctor_view
from architect_framework.application.workspace_schema import validate_workspace_schemas
from architect_framework.interfaces import harness_install
from architect_framework.interfaces.bootstrap import code_index_report_for, effective_skill_catalog, harness_doctor_rows
from architect_framework.interfaces.hook_protocol import marker_kind
from architect_framework.interfaces.runtime_config import runtime_configuration

# The logger keeps the name it had before the M6-06 split: operators and tests filter on it.
_LOG = logging.getLogger("architect_framework.interfaces.mcp.server")
install_log_redaction()

# The public MCP surface (decision D-10): the ledger in docs/project-docs.md and tests/test_mcp_tool_ledger.py pin it.
PUBLIC_TOOLS = (
    "architect_run_start",
    "architect_run_step",
    "architect_job_complete",
    "architect_ask_user",
    "architect_run_finalize",
    "architect_runs_observe",
    "architect_runs_control",
    "architect_capabilities",
    "architect_harness_probe",
    "architect_doctor",
    "architect_skill",
)

VALID_CONTROL_ACTIONS = (
    "stop",
    "abort",
    "resume",
    "repair",
    "reopen",
    "detect",
    "impact",
    "reopen_change",
    "archive_legacy",
)


class ObserveTools:
    """Read, control and diagnose: runs_observe, runs_control, capabilities, harness_probe, doctor, skill."""

    def _capabilities_payload(self) -> dict[str, Any]:
        return {
            "version": __version__,
            "protocol_version": "2025-06-18",
            "stages": ["stage0", "stage1", "stage2", "stage3", "stage4"],
            "tool_count": len(PUBLIC_TOOLS),
            "attestation_ceiling": self._probe_attestation_ceiling(),
        }

    def _harness_probe_payload(self) -> dict[str, Any]:
        if not self.active_harness_id:
            return {
                "harness": "unknown",
                "status": "UNKNOWN_HARNESS",
                "detection_source": self.harness_detection_source,
            }
        try:
            payload = self.architect_harness_probe(self.active_harness_id)
        except Exception as exc:  # pragma: no cover - probe failure is reported honestly
            # justified: probe boundary - a capability probe must report PROBE_FAILED with the message, never break the capabilities response
            code = resolve_catalog_code(getattr(exc, "code", None), default="ERR-INVALID-HARNESS")
            detail = redact_log_text(str(exc))
            emit_structured_log(_LOG, logging.WARNING, "harness_probe_failed", trace_id=self.fsm.ensure_trace_id(), code=code, message=detail)
            return {"harness": self.active_harness_id, "status": "PROBE_FAILED", "code": code, "detail": detail}
        payload["detection_source"] = self.harness_detection_source
        return payload

    def _reopen_impacted(self) -> dict[str, Any]:
        """Repair: reopen only the pages whose sources, clauses or content changed since the run was verified."""
        report = reopen_impacted(self.workspace_root, run_id=self.fsm.ensure_run_id())
        revoked = 0
        # Owner decision D1: the traceability graph is written only on a critic PASS, where every page is fresh by
        # construction, so it must also be refreshed here or it would keep claiming FRESH after a source changed.
        if report["reopened"]:
            revoked = self.lease_manager.revoke_all()
            project_display_artifacts(self.workspace_root)
        if report["reopened"] and self.fsm.current_state == "FINALIZED_DONE":
            self.fsm.apply_event(
                "REOPENED",
                "Repair reopened the impacted pages",
                expected_version=self.fsm.state_version,
                sources_changed=False,
                reopen=report["reopened"],
            )
        elif report["reopened"] and self.fsm.current_state == "STAGE4_VERIFICATION_AND_JEV":
            self.fsm.transition_to("STAGE3_WAVE_AUTHORING", "Repair reopened the impacted pages", expected_version=self.fsm.state_version)
        return {**report, "state": self.fsm.current_state, "leases_revoked": revoked}

    def _reopen_change(self) -> dict[str, Any]:
        """GJ-6: refresh the evidence of a source change and reopen only the pages that cite the impacted obligations."""
        report = reopen_change(self.stage_execution)
        revoked = 0
        if report["status"] == "CHANGE_OPEN":
            revoked = self.lease_manager.revoke_all()
        if report["status"] == "CHANGE_OPEN" and self.fsm.current_state == "FINALIZED_DONE":
            self.fsm.apply_event(
                "REOPENED",
                "A source change reopened the impacted pages",
                expected_version=self.fsm.state_version,
                sources_changed=False,
                reopen=report["reopened"],
            )
        elif report["status"] == "CHANGE_OPEN" and self.fsm.current_state == "STAGE4_VERIFICATION_AND_JEV":
            self.fsm.transition_to("STAGE3_WAVE_AUTHORING", "A source change reopened the impacted pages", expected_version=self.fsm.state_version)
        return {**report, "state": self.fsm.current_state, "leases_revoked": revoked}

    def architect_runs_observe(self) -> dict[str, Any]:
        self._authorize("architect_runs_observe")
        # D-DAMAGED (S25.71): a damaged lease store, tree preview or completion receipt is ERR-STATE-CORRUPT, not silence.
        verify_observed_state_integrity(self.workspace_root)
        disk_sync = inspect_disk_vs_head(self.workspace_root, layout=self.layout)
        payload: dict[str, Any] = {
            "current_state": self.fsm.current_state,
            "state_version": self.fsm.state_version,
            "legal_next_states": list(self.fsm.allowed_transitions.get(self.fsm.current_state, [])),
            "reconciliation_required": self.fsm.reconciliation_required,
            "reconciliation_reason": self.fsm.reconciliation_reason or None,
            "legacy_state": getattr(self.fsm, "legacy_state", None),
            "legacy_mapped_to": getattr(self.fsm, "legacy_mapped_to", None),
            "legacy_resumable": getattr(self.fsm, "legacy_resumable", False),
            "caller_role": self._role,
            "caller_role_source": self.caller_role_source,
            "capability_matrix": self.capability_matrix(),
            "version": __version__,
            "leaf_frames": len(self.frame_catalog.enumerate_leaf_frames()),
            "origin_ledger_entries": len(self.asset_resolver.origin_ledger),
            "harness": self.active_harness_id,
            "harness_detection_source": self.harness_detection_source,
            "stage_execution": (
                "TRUSTED_LOCAL_COMPOSITION_ROOT" if self.stage_execution_authority else "UNAVAILABLE_UNTIL_C03"
            ),
            # AAF-P1: surface the real stage artifacts a fresh bootstrap produces.
            "artifacts": self.stage_execution.artifacts_summary(),
        }
        if disk_sync.status != "NO_HISTORY":
            payload["head_vs_disk"] = disk_sync.to_dict()
        obs = observe_observability(
            self.workspace_root,
            run_id=self.fsm._persisted_run_id(),
            trace_id=self.fsm.trace_id,
            layout=self.layout,
        )
        if obs is not None:
            payload["trace_id"] = obs["trace_id"]
            payload["job_traces"] = obs["job_traces"]
            payload["error_codes"] = obs["error_codes"]
            payload["errors"] = obs["errors"]
            payload["observability"] = obs
        return attach_progress(self.workspace_root, payload, plugin_root=self.plugin_root, layout=self.layout)

    # 7. architect_runs_control

    def architect_runs_control(self, action: str, idempotency_key: str | None = None) -> dict[str, Any]:
        self._authorize("architect_runs_control")
        if action not in VALID_CONTROL_ACTIONS:
            raise PipelineError(
                "ERR-CONTROL-ACTION-UNKNOWN",
                f"Unknown control action {action!r}. Valid actions: {', '.join(VALID_CONTROL_ACTIONS)}.",
                details={"action": action, "valid_actions": list(VALID_CONTROL_ACTIONS)},
            )
        return run_idempotent(
            self.workspace_root,
            "architect_runs_control",
            {"action": action},
            idempotency_key,
            lambda: self._wrap_run_envelope(
                self._execute_runs_control(action),
                default_details={"control_action": action},
            ),
        )

    def _execute_runs_control(self, action: str) -> dict[str, Any]:
        if action in ("stop", "abort"):
            # S02.4 / KRN-015: validate STOPPED legality before revoking leases; emit STOPPED event.
            if self.fsm.current_state in ("UNINITIALIZED", "FINALIZED_DONE", "STOPPED_BY_USER") or (
                "STOPPED_BY_USER" not in self.fsm.allowed_transitions.get(self.fsm.current_state, [])
            ):
                self.fsm.apply_event("STOPPED", f"Control {action} requested", expected_version=self.fsm.state_version)
            # Retire a clean Stage 3 wave audit baseline before stop mutates leases/state so resume does not
            # misclassify stop/resume control updates as stray worker writes (S05.6, GJ-CTRL-01).
            if self.fsm.current_state == "STAGE3_WAVE_AUTHORING" and has_wave_baseline_entry(self.workspace_root):
                if not audit_active_wave(
                    self.workspace_root, contracts_repo=self.contracts_repo, run_id=self.fsm.ensure_run_id()
                ):
                    retire_wave_baseline(self.workspace_root)
            revoked = self.lease_manager.revoke_all()
            self.run_service.writes_blocked = True
            self.fsm.apply_event(
                "STOPPED",
                f"Control {action} requested",
                expected_version=self.fsm.state_version,
                leases_revoked=revoked,
            )
            return {"status": "SUCCESS", "control_action": action, "state": self.fsm.current_state, "leases_revoked": revoked}
        elif action == "resume":
            # KRN-015 (P0): resume validates key/state before transitioning.
            if not self.key_provider.is_available():
                raise SecurityError("ERR-UNAUTHORIZED-WRITE", "Resume blocked: signing key unavailable")
            if self.state_seal_mgr.seal_file.exists():
                self.state_seal_mgr.load_persisted_seal()  # raises TamperError on tamper/missing key
            self.fsm.read_persisted_version()  # raises TamperError on corrupt state file
            self.run_service.writes_blocked = False
            if self.fsm.current_state in ("BLOCKED_NEEDS_HUMAN", "STOPPED_BY_USER"):
                self.run_service.resume_from_block("control resume")
        elif action == "repair":
            return {"status": "SUCCESS", "control_action": action, **repair_runtime_state(self.workspace_root)}
        elif action == "reopen":
            return {"status": "SUCCESS", "control_action": action, **self._reopen_impacted()}
        elif action in ("detect", "impact"):
            sync_report = sync_disk_revisions(self.workspace_root, run_id=self.fsm.run_id, layout=self.layout)
            drift = detect_drift(self.workspace_root)
            impact = compute_impact(self.workspace_root, drift) if action == "impact" else None
            return {
                "status": "SUCCESS",
                "control_action": action,
                "drift": drift,
                "impact": impact,
                "head_vs_disk": sync_report.to_dict(),
            }
        elif action == "reopen_change":
            sync_report = sync_disk_revisions(self.workspace_root, run_id=self.fsm.run_id, layout=self.layout)
            return {"status": "SUCCESS", "control_action": action, **self._reopen_change(), "head_vs_disk": sync_report.to_dict()}
        elif action == "archive_legacy":
            legacy_src = self.layout.aaf_dir
            legacy_dest = self.layout.legacy_archive_dir
            if legacy_src.exists():
                if legacy_dest.exists():
                    shutil.rmtree(legacy_dest, ignore_errors=True)
                shutil.copytree(legacy_src, legacy_dest)
            else:
                legacy_dest.mkdir(parents=True, exist_ok=True)
        return {"status": "SUCCESS", "control_action": action, "state": self.fsm.current_state}

    # 8. architect_capabilities

    # 8. architect_capabilities
    def architect_capabilities(self) -> dict[str, Any]:
        self._authorize("architect_capabilities")
        return {
            "version": __version__,
            "protocol_version": "2025-06-18",
            "stages": ["stage0", "stage1", "stage2", "stage3", "stage4"],
            "jev_rails": ["deterministic", "rail_a", "rail_b", "human_gate"],
            # Ceiling reported from session_audit.SESSION_LOG_ATTESTATION_CEILING (P05-09).
            "attestation_ceiling": self._probe_attestation_ceiling(),
            "tool_count": len(PUBLIC_TOOLS),
            "tools": list(PUBLIC_TOOLS),
        }

    def _probe_attestation_ceiling(self) -> str:
        return SESSION_LOG_ATTESTATION_CEILING

    # 9. architect_harness_probe

    # 9. architect_harness_probe
    def architect_harness_probe(self, harness: str | None = None) -> dict[str, Any]:
        self._authorize("architect_harness_probe")
        # All detection and declared capabilities come from schema-validated descriptors.
        registry = self.harness_registry
        try:
            harness_id = harness or self.active_harness_id or registry.detect(workspace_root=self.workspace_root)
            PathGuard.sanitize_slug(harness_id)
            data = registry.get(harness_id)
        except (AafError, OSError, TypeError) as exc:
            return {
                "harness": harness or "unknown",
                "status": "UNKNOWN_HARNESS" if "Unknown harness" in str(exc) else "AMBIGUOUS_HARNESS",
                "dispatch_strategy": "unknown",
                "attestation_ceiling": "L0",
                "max_parallel": 1,
                "session_log_attestation": False,
                "hook_support": False,
                "violations": [str(exc)],
            }
        return self._known_harness_probe(harness_id, data)

    def _known_harness_probe(self, harness_id: str, data: dict[str, Any]) -> dict[str, Any]:
        dispatch = data.get("dispatch_strategy") or {}
        session_log = data.get("session_log") or {}
        has_session_log = bool(session_log.get("home_glob_patterns"))
        ceiling = data.get("attestation_ceiling")
        if not ceiling and has_session_log:
            ceiling = self._probe_attestation_ceiling()
        if not ceiling:
            ceiling = "L0"
        hook_events = data.get("hook_events") or {}
        hook_support = bool(data.get("hook_entrypoint")) or any(
            value not in (None, "none") for value in hook_events.values()
        )
        subagents = data.get("subagents") or {}
        mp = subagents["max_parallel"] if "max_parallel" in subagents else dispatch.get("max_parallel", 1)
        return {
            "harness": harness_id,
            "status": "known",
            "dispatch_strategy": dispatch.get("kind", "unknown"),
            "dispatch_tool": dispatch.get("tool_name"),
            "dispatch_conformance": dispatch.get("conformance", "experimental"),
            "call_shape": dispatch.get("call_shape"),
            "max_parallel": mp,
            "mcp_install": data.get("mcp_install", "manual"),
            "session_log_attestation": has_session_log,
            "attestation_ceiling": str(ceiling),
            "hook_support": bool(hook_support),
            "interaction": dict(data.get("interaction") or {"mode": "none"}),
        }

    # 10. architect_doctor
    def architect_doctor(self) -> dict[str, Any]:
        self._authorize("architect_doctor")
        # Validate all indexed contracts
        violations: dict[str, list[str]] = {}
        validated = 0
        for cid in self.contracts_repo.ids():
            rel = self.contracts_repo._entries[cid]["path"]
            errs = self.contracts_repo.validate(rel)
            if errs:
                violations[rel] = errs
            validated += 1

        # Check leaf frames
        frame_report = self.frame_catalog.audit_frames_integrity()

        # Check secret hygiene
        secret_findings = self.scanner.scan_distribution_surface(self.plugin_root)

        rail_report = self.jev_composition.report()
        schema_report = validate_workspace_schemas(self.workspace_root, contracts_repo=self.contracts_repo)
        # A key file anyone else can read is an error: the key is not used and the file must be fixed or removed (S04.3).
        healthy = (
            not violations
            and not secret_findings
            and frame_report.get("status") == "PASS"
            and not rail_report["secrets_files"]
            and bool(schema_report["valid"])
        )
        report = {
            "status": "HEALTHY" if healthy else "UNHEALTHY",
            "contracts": {
                "passed": not violations,
                "validated_count": validated,
                "violations": violations,
            },
            "frames": frame_report,
            "harnesses": harness_doctor_rows(self.harness_registry, self.plugin_root),
            "secret_hygiene": {
                "clean": not secret_findings,
                "findings": secret_findings,
            },
            "mcp_surface": {"tool_count": len(PUBLIC_TOOLS), "tools": sorted(PUBLIC_TOOLS)},
            # S18.8 / P02-16: for a harness without a plugin system, is the machine-level install in place.
            "harness_install": [harness_install.status("dsh", plugin_root=self.plugin_root)],
            # S18.8.1: under Claude Code the plugin launcher is `${CLAUDE_PLUGIN_ROOT}/...`; without the variable the host did not expand it and the server cannot start.
            "launcher": {"needs_plugin_root": bool(os.environ.get("CLAUDE_PROJECT_DIR")), "plugin_root_set": bool(os.environ.get("CLAUDE_PLUGIN_ROOT"))},
            # S04.3: the rail the decisions use, where that was set, and the key's source (never its value).
            "decision_rail": rail_report,
            # P02-05: the same resolver `architect-runtime config` uses, so the two cannot disagree.
            "config": runtime_configuration(self.workspace_root, self.plugin_root, harness=self.explicit_harness),
            # S25.60: the CodeGraph binary Stage 1 reads code with; missing or another version is a warning, code stays unparsed.
            # S25.61: ast-grep-py guards and completes what the index reads; without it that code is unparsed too.
            "code_index": {**code_index_report_for(self.workspace_root), "ast_grep": astgrep_report()},
            "workspace_schema": schema_report,
        }
        # S05.6 / S22.4: report whether the host descriptor provides a subagent marker for live run-guard blocking.
        active_harness = self.active_harness_id or "generic"
        active_marker = marker_kind(active_harness, self.plugin_root)
        report["run_guard"] = {
            "harness": active_harness,
            "marker_kind": active_marker,
            "guard_active": active_marker != "none",
            "helper_identity": "lease only" if active_marker == "none" else active_marker,
        }
        from architect_framework.application.jev_gate import doctor_jev_gates  # noqa: PLC0415

        report["jev_gates"] = doctor_jev_gates(eval_dir=getattr(self, "eval_dir", None))
        # S10.7: drift against the run's pinned catalog; reported only when a pinned run exists and schemas are valid.
        if schema_report["valid"]:
            from architect_framework.application.catalog_pin import catalog_drift  # noqa: PLC0415

            drift_report = catalog_drift(self.workspace_root)
            if drift_report is not None:
                report["catalog"] = drift_report
        legacy_skills_env = os.environ.get("ARCHITECT_AFF_SKILLS_PATH", "").strip()
        if legacy_skills_env:
            report["legacy_env"] = {"ARCHITECT_AFF_SKILLS_PATH": legacy_skills_env}

        # S10.8: package integrity from derived catalog
        try:
            if not schema_report["valid"]:
                derived = {}
            elif self.layout.path("derived_dir").exists():
                derived = self.frame_catalog.derived()
            else:
                with tempfile.TemporaryDirectory(prefix="aaf-doctor-derived-") as tmp_dir:
                    derived = self.frame_catalog.derived(derived_root=Path(tmp_dir))
            manifest = derived.get("manifest") or {}
            package_status: dict[str, Any] = {}
            for leaf in manifest.get("leaves", []):
                key = leaf.get("key")
                if not key:
                    continue
                status = leaf.get("package_status", "absent")
                entry: dict[str, Any] = {"status": status}
                if leaf.get("modified_files"):
                    entry["modified_files"] = leaf["modified_files"]
                package_status[key] = entry
            report["package_status"] = package_status
        except Exception:  # noqa: BLE001
            report["package_status"] = {}

        result = {**report, **doctor_view(report, build_user_view(self.workspace_root, self.plugin_root))}
        if self.active_harness_id and self.active_harness_id in self.harness_registry.ids():
            active_desc = self.harness_registry.get(self.active_harness_id)
            sub_cfg = active_desc.get("subagents") if isinstance(active_desc, dict) else None
            marker_cfg = sub_cfg.get("marker") if isinstance(sub_cfg, dict) else None
            if isinstance(marker_cfg, dict) and marker_cfg.get("kind") == "none":
                result["helper_identity"] = "lease only"
                result["lines"] = [*result["lines"], "✓ helper identity: lease only"]
        return result

    # 11. architect_skill
    def architect_skill(self, action: str = "list", skill_id: str = "") -> dict[str, Any]:
        self._authorize("architect_skill")
        bundled = self.frame_catalog.exported_skills_dir
        if action == "list":
            return effective_skill_catalog(bundled)
        if action == "inspect":
            if not skill_id:
                raise PipelineError(
                    "ERR-CONFIG-VALUE-INVALID",
                    "architect_skill inspect requires a non-empty skill_id",
                    details={"action": action},
                )
            frames = effective_skill_catalog(bundled)["frames"]
            matches = [f for f in frames if f["skill_id"] == skill_id or f["id"] == skill_id]
            return {"skill_id": skill_id, "found": bool(matches), "frame": matches[0] if matches else None}
        raise PipelineError(
            "ERR-CONFIG-SETTING-UNKNOWN",
            f"Unknown skill action {action!r}. Valid actions: list, inspect.",
            details={"action": action, "valid_actions": ["list", "inspect"]},
        )
