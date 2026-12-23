"""The run use cases: start a run, step it, and the helpers every run-driving entry point shares.

Application layer. It owns the transitions of the run for ``start`` and ``step``; an interface (the MCP tools, the
command line) authorizes its caller, calls this service and shapes nothing else. It holds no concrete adapter: every
collaborator is handed in by the composition root.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Mapping

from architect_framework import __version__
from architect_framework.application.dispatch_strategy import refuse_without_subagents
from architect_framework.application.documents.disk_sync import sync_step_disk_revisions
from architect_framework.application.fsm.blocked_resolution import (
    record_blocked_transition,
    resolve_and_rerun,
    step_blocked_response,
)
from architect_framework.application.observability import resolve_catalog_code
from architect_framework.application.orchestrator import ActionEnvelope
from architect_framework.application.run_identity import RunIndex, bind_handshake, plugin_root_for, verify_handshake
from architect_framework.application.run_service_recovery import (
    bootstrap_failed_result,
    build_awaiting_job,
    build_blocked_result,
    build_job_envelope,
    mapped_state_fields,
    pending_fields,
    reconcile_uninitialized_run_id,
    reconstruct_stage0_outcome,
    recover_awaiting_interaction_step,
    recover_run_workspace,
    sync_job_attempt,
)
from architect_framework.application.stages.stage0_decision import DP_ID
from architect_framework.application.stages.stage2_solver import LEVELS
from architect_framework.application.stages.stage_summary import stage_output_summary
from architect_framework.application.workspace_schema import assert_workspace_schemas_supported
from architect_framework.domain.errors import PipelineError

STAGE_EXECUTION_TRUSTED = "TRUSTED_LOCAL_COMPOSITION_ROOT"
STAGE_EXECUTION_RELAY = "UNAVAILABLE_UNTIL_C03"
HOST_REQUIRED = "ERR-HOST-REQUIRED"
_BOOTSTRAP_KEYS = ("status", "workspace_id", "detection_source")


class RunService:
    """Run start, run step and the helpers they share. State of the run stays in the FSM; this keeps one flag."""

    def __init__(
        self,
        *,
        workspace_root: Path,
        layout: Any,
        fsm: Any,
        leader: Any,
        stage_execution: Any,
        lease_manager: Any,
        contracts_repo: Any,
        harness_registry: Any,
        state_seal: Any,
        bootstrap: Callable[[], Mapping[str, Any]],
        active_harness_id: str | None,
        harness_detection_source: str,
        stage_execution_authority: bool,
        reviewer_rail: bool,
        ensure_run_key: Callable[[], None] | None = None,
    ) -> None:
        self.workspace_root = workspace_root
        self.layout = layout
        self.fsm = fsm
        self.leader = leader
        self.stage_execution = stage_execution
        self.lease_manager = lease_manager
        self.contracts_repo = contracts_repo
        self.harness_registry = harness_registry
        self.state_seal = state_seal
        self.bootstrap = bootstrap
        self.active_harness_id = active_harness_id
        self.harness_detection_source = harness_detection_source
        self.stage_execution_authority = stage_execution_authority
        self.reviewer_rail = reviewer_rail
        self._ensure_run_key = ensure_run_key
        self.writes_blocked = False

    def recover_workspace(self) -> None:
        """Replay pending commit journals and reconcile interrupted FSM/revision/lineage state."""
        recover_run_workspace(self)

    def record_finalized(self, receipt_id: str) -> None:
        """Close the run in the index: end time, final state and the receipt that signed it."""
        RunIndex.for_layout(self.layout).upsert(self.fsm.ensure_run_id(), str(self.fsm.current_state), ended_at=time.time(), receipt_id=receipt_id)

    def mapped_state_fields(self) -> dict[str, Any]:
        """POST-C03: explicit provenance when a legacy persisted state was mapped to the nearest current state."""
        return mapped_state_fields(self.fsm)

    def pending_fields(self) -> dict[str, Any]:
        """Open decisions as explicit pending-verification fields; empty when every decision is settled."""
        return pending_fields(self)

    def blocked_result(
        self,
        *,
        reason: str,
        code: str,
        stage: str,
        selected_harness: str | None = None,
        artifact: str | None = None,
        extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return build_blocked_result(
            self, reason=reason, code=code, stage=stage, selected_harness=selected_harness, artifact=artifact, extra=extra
        )

    def reconciliation_block(self, selected_harness: str | None = None) -> dict[str, Any] | None:
        """A4/C06: never reset an unmappable persisted state; the run is blocked until it is reconciled."""
        if not self.fsm.reconciliation_required:
            return None
        return self.blocked_result(
            reason=self.fsm.reconciliation_reason,
            code="ERR-STATE-RECONCILIATION-REQUIRED",
            stage="reconciliation",
            selected_harness=selected_harness,
            extra={"status": "BLOCKED_NEEDS_RECONCILIATION"},
        )

    def lease_for_job(self, job: Mapping[str, Any]) -> dict[str, Any]:
        from architect_framework.application.stages.stage3_envelope import issue_job_lease  # noqa: PLC0415

        sync_job_attempt(self, job)
        return issue_job_lease(self, job)

    def job_envelope(self, job: Mapping[str, Any], details: dict[str, Any]) -> ActionEnvelope:
        return build_job_envelope(self, job, details, host_required=HOST_REQUIRED)

    def awaiting_job(self, status: str, produced: Mapping[str, Any], **extra: Any) -> dict[str, Any]:
        """A stage needs a worker result (reviewer verdict, audit report): dispatch it; the state does not move."""
        return build_awaiting_job(self, status, produced, host_required=HOST_REQUIRED, **extra)

    def resume_from_block(self, reason: str) -> str:
        """Leave STOPPED_BY_USER via RESUMED, or accept a pure editor page-write block via RESOLVED (S02.4, S05.6)."""
        self.recover_workspace()
        verify_handshake(self.workspace_root, plugin_root_for(self.contracts_repo, self.fsm), self.fsm.ensure_run_id(), layout=self.layout)
        if self.fsm.current_state == "BLOCKED_NEEDS_HUMAN":
            from architect_framework.application.fsm.blocked_resolution import archive_blocked_markers, resume_target_for_block
            from architect_framework.application.stages.stage3_editor_edits import accept_editor_edits_for_resume, editor_write_block_paths
            from architect_framework.application.stages.stage3_wave_audit import WAVE_BLOCK_MARKER

            if editor_write_block_paths(self.workspace_root):
                resume_state, marker_name = resume_target_for_block(self.fsm)
                accept_editor_edits_for_resume(self.workspace_root, run_id=self.fsm.ensure_run_id(), contracts_repo=self.contracts_repo)
                self.lease_manager.revoke_all()
                archived = archive_blocked_markers(self.layout, [WAVE_BLOCK_MARKER])
                resolved_marker = archived[0] if archived else marker_name
                self.writes_blocked = False
                return str(
                    self.fsm.apply_event(
                        "RESOLVED",
                        f"Resolved {resolved_marker}: kept editor edits on resume",
                        expected_version=self.fsm.state_version,
                        actor="person",
                        marker=resolved_marker,
                        resume_state=resume_state,
                    )
                )
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED",
                "BLOCKED_NEEDS_HUMAN is left only by RESOLVED (step --rerun after fixing the blocker); control resume is for STOPPED_BY_USER",
            )
        self.writes_blocked = False
        return str(self.fsm.apply_event("RESUMED", f"Resume requested by {reason}", expected_version=self.fsm.state_version))

    # 1. start
    def start(self, goal: str = "", profile: str | None = None, sources: list[str] | None = None) -> dict[str, Any]:
        # S05.7 #4: a harness without subagents cannot start a run; refuse before touching workspace state.
        no_subagents = refuse_without_subagents(
            self.workspace_root, self.active_harness_id, self.harness_registry, self.blocked_result
        )
        if no_subagents is not None:
            return no_subagents
        # S20.6 / DD-02: refuse unsupported or newer-plugin schemas before touching locks or recovery.
        assert_workspace_schemas_supported(self.workspace_root, contracts_repo=self.contracts_repo)
        # KRN-002/005: single-writer run lock (old lock archived, never blind-overwritten)
        # and crash recovery of any pending multi-file commit journal.
        if profile is not None and profile not in LEVELS:
            raise PipelineError("ERR-CONFIG-VALUE-INVALID", f"unknown profile {profile!r}; expected one of {', '.join(LEVELS)}")
        if self._ensure_run_key is not None:
            self._ensure_run_key()
        run_id = reconcile_uninitialized_run_id(self)
        self.state_seal.acquire_run_lock(run_id, reentrant=True)
        self.recover_workspace()
        self.writes_blocked = False
        blocked = self.reconciliation_block()
        if blocked:
            return blocked
        if self.fsm.current_state != "UNINITIALIZED":
            verify_handshake(self.workspace_root, plugin_root_for(self.contracts_repo, self.fsm), self.fsm.ensure_run_id(), layout=self.layout)
        if not self.stage_execution_authority:
            # A1/C03: the host tools/call surface may not execute producers until an
            # out-of-band caller elevation exists. Relay-only behaviour is explicit.
            envelope = self.leader.step()
            return {
                "status": "STARTED",
                "version": __version__,
                "state": self.fsm.current_state,
                "action": envelope.to_dict(),
                "stage_execution": STAGE_EXECUTION_RELAY,
                "stage_output": None,
                "artifacts": self.stage_execution.artifacts_summary(),
            }
        bootstrap = self.bootstrap()
        if bootstrap.get("status") != "INITIALIZED":
            return bootstrap_failed_result(self, bootstrap, version=__version__)
        if self.fsm.current_state == "UNINITIALIZED":
            return self._start_fresh(goal, profile, sources, bootstrap)
        return self._resume_started(goal, profile, sources, bootstrap)

    def _start_fresh(
        self, goal: str, profile: str | None, sources: list[str] | None, bootstrap: Mapping[str, Any]
    ) -> dict[str, Any]:
        from architect_framework.application.catalog_pin import pin_catalog  # noqa: PLC0415

        filtered_sources = self.layout.effective_sources(sources)
        if filtered_sources is not None and not filtered_sources:
            return self.blocked_result(reason=f"all provided source paths were excluded ({self.layout.root_name}/ or {self.layout.output_root.name}/)", code="ERR-STAGE-PRECONDITION-FAILED", stage="stage0")
        run_id = self.fsm.ensure_run_id()
        trace_id = self.fsm.ensure_trace_id()
        plugin_root = plugin_root_for(self.contracts_repo, self.fsm)
        bind_handshake(self.workspace_root, plugin_root, run_id, goal=goal, profile=profile, layout=self.layout, contracts_repo=self.contracts_repo, trace_id=trace_id)
        try:
            pin_catalog(self.workspace_root, run_id)
        except Exception as exc:
            return self.blocked_result(reason=str(exc), code=getattr(exc, "code", "ERR-CATALOG-DERIVATION-FAILED"), stage="stage0")
        self.leader.step()  # UNINITIALIZED -> STAGE0_PROBING
        stage_output = self.stage_execution.execute_current_stage(
            self.fsm.current_state, goal=goal, sources=filtered_sources, run_id=run_id, profile=profile, rerun=True
        )
        if not stage_output.get("executed"):
            return self.blocked_result(
                reason=str(stage_output.get("blocked_reason") or "Stage 0 producer did not execute"),
                code=str(stage_output.get("code") or "ERR-STAGE-PRECONDITION-FAILED"),
                stage="stage0",
                extra={"stage_output": stage_output_summary(stage_output)},
            )
        bind_handshake(self.workspace_root, plugin_root, run_id, goal=goal, source_snapshot=str(stage_output.get("source_snapshot_sha256") or ""), layout=self.layout, contracts_repo=self.contracts_repo, trace_id=trace_id)
        if stage_output.get("awaiting"):
            return self.awaiting_job("STARTED", stage_output, version=__version__, stage_execution=STAGE_EXECUTION_TRUSTED)
        if stage_output.get("advance_allowed") is False:
            return self._start_blocked_for_jev(stage_output)
        return self._started_result(stage_output, bootstrap)

    def _start_blocked_for_jev(self, stage_output: Mapping[str, Any]) -> dict[str, Any]:
        # CB-01 hard block (abstained/required-live-JEV): no transition, no
        # success-shaped start; the FSM records the honest blocked state.
        reason = str(stage_output.get("blocked_reason") or "JEV verification is required before progress")
        code = str(stage_output.get("code") or "ERR-JEV-VERIFICATION-PENDING")
        record_blocked_transition(
            self.fsm, self.contracts_repo, reason=reason, code=code, stage="stage0", current_state=self.fsm.current_state
        )
        return self.blocked_result(
            reason=reason,
            code=code,
            stage="stage0",
            extra={
                "status": "BLOCKED_WAITING_FOR_JEV",
                "stage_output": stage_output_summary(stage_output),
                "blocked_markers": [self.layout.rel("jev_blocked_marker", name=DP_ID)],
                "pending_verification": ["DP-01"],
            },
        )

    def _started_result(self, stage_output: Mapping[str, Any], bootstrap: Mapping[str, Any]) -> dict[str, Any]:
        # The Stage 0 producer has run; the relay performs the transition it
        # decides from that output. The returned `action` remains the Stage 0
        # dispatch that was actually fulfilled, while `state` reports the real
        # post-producer FSM position.
        envelope = self.leader.step(stage_output)
        result: dict[str, Any] = {
            # The deterministic Stage 0 probe genuinely completed, so the run is
            # STARTED; when live JEV verification is unavailable the response
            # carries explicit degraded/pending fields and marker paths instead
            # of implying trust-verified classification (CB-01).
            "status": "STARTED",
            "version": __version__,
            "state": self.fsm.current_state,
            "action": envelope.to_dict(),
            "stage_output": stage_output_summary(stage_output),
            "artifacts": stage_output.get("artifacts") or self.stage_execution.artifacts_summary(),
            "bootstrap": {key: bootstrap.get(key) for key in _BOOTSTRAP_KEYS},
            "harness_detection_source": self.harness_detection_source,
            "stage_execution": STAGE_EXECUTION_TRUSTED,
            **self.mapped_state_fields(),
        }
        if stage_output.get("verification_status") == "DEGRADED_DEFAULT_ASSUMED":
            result.update(self._degraded_fields())
        result.update(self.pending_fields())
        return result

    def _degraded_fields(self) -> dict[str, Any]:
        markers = [
            relative
            for relative in (
                self.layout.rel("blocked_marker", name="DP-01-default-assumed"),
                self.layout.rel("task_marker", name="jev-DP-01"),
            )
            if (self.workspace_root / relative).is_file()
        ]
        return {
            "reason": (
                "JEV_UNAVAILABLE_DEFAULT_ASSUMED: no live JEV verification is configured; the "
                "deterministic Stage 0 probe completed and its artifacts are valid, but project "
                "classification used the explicitly authorized default. Live verification is pending."
            ),
            "pending_verification": ["DP-01"],
            "blocked_markers": markers,
            "honest_state": "DETERMINISTIC_PROGRESS_WITH_PENDING_LIVE_JEV",
        }

    def _resume_started(
        self, goal: str, profile: str | None, sources: list[str] | None, bootstrap: Mapping[str, Any]
    ) -> dict[str, Any]:
        from architect_framework.application.catalog_pin import pin_catalog  # noqa: PLC0415

        filtered_sources = self.layout.effective_sources(sources)
        if filtered_sources is not None and not filtered_sources:
            return self.blocked_result(reason=f"all provided source paths were excluded ({self.layout.root_name}/ or {self.layout.output_root.name}/)", code="ERR-STAGE-PRECONDITION-FAILED", stage="stage0")
        run_id = self.fsm.ensure_run_id()
        pin_catalog(self.workspace_root, run_id)
        # Idempotent resume on an initialized project: refresh the source inventory without advancing state.
        refreshed: dict[str, Any] | None = None
        if self.fsm.current_state in ("STAGE0_PROBING", "STAGE0_AWAITING_CLARIFICATION", "STAGE1_HARVESTING"):
            refreshed = self.stage_execution.execute_current_stage(
                "STAGE0_PROBING", goal=goal, sources=filtered_sources, run_id=run_id, profile=profile, rerun=True
            )
            if refreshed and refreshed.get("source_snapshot_sha256"):
                bind_handshake(self.workspace_root, plugin_root_for(self.contracts_repo, self.fsm), run_id, goal=goal, source_snapshot=str(refreshed["source_snapshot_sha256"]), layout=self.layout, contracts_repo=self.contracts_repo)
        return {
            "status": "RESUMED",
            "version": __version__,
            "state": self.fsm.current_state,
            "action": ActionEnvelope(
                action="WAIT",
                stage=self.fsm.current_state.lower(),
                details={"reason": "run already initialized; start re-inventoried sources and did not transition state"},
            ).to_dict(),
            "stage_output": stage_output_summary(refreshed) if refreshed else None,
            "artifacts": self.stage_execution.artifacts_summary(),
            "bootstrap": {key: bootstrap.get(key) for key in _BOOTSTRAP_KEYS},
            "harness_detection_source": self.harness_detection_source,
            "stage_execution": STAGE_EXECUTION_TRUSTED,
            **self.mapped_state_fields(),
        }

    # 2. step
    def step(
        self,
        harness: str | None = None,
        stage_output: Mapping[str, Any] | None = None,
        rerun: bool = False,
    ) -> dict[str, Any]:
        selected_harness = harness or self.active_harness_id
        if harness is not None:
            self.harness_registry.get(harness)  # reject unknown IDs before workflow dispatch
        run_id = reconcile_uninitialized_run_id(self)
        self.state_seal.acquire_run_lock(run_id, reentrant=True)
        self.recover_workspace()
        verify_handshake(self.workspace_root, plugin_root_for(self.contracts_repo, self.fsm), self.fsm.ensure_run_id(), layout=self.layout, check_workspace_id=False)
        blocked = self.reconciliation_block(selected_harness) or self._step_block(selected_harness, rerun) or sync_step_disk_revisions(self, selected_harness)
        if blocked:
            return blocked
        if not self.stage_execution_authority:
            return self._relay_step(selected_harness, stage_output)
        if stage_output is not None:
            return self._step_host_output(selected_harness, stage_output)
        recovered_step = recover_awaiting_interaction_step(self, selected_harness)
        if recovered_step is not None:
            return recovered_step
        produced = self.stage_execution.execute_current_stage(
            self.fsm.current_state, run_id=self.fsm.ensure_run_id(), rerun=rerun
        )
        if produced.get("status") == "NOOP_ALREADY_EXECUTED":
            return self._step_already_executed(selected_harness, produced)
        if produced.get("awaiting") and produced.get("dispatch_job"):
            return self.awaiting_job("STEPPED", produced, harness=selected_harness, host_stage_output_supplied=False)
        executed_and_blocked = produced.get("executed") and produced.get("advance_allowed") is False
        preflight_blocked = produced.get("status") == "BLOCKED" and not produced.get("executed")
        if executed_and_blocked or preflight_blocked:
            return self._step_blocked(selected_harness, produced)
        return self._step_advance(selected_harness, produced)

    def _step_block(self, selected_harness: str | None, rerun: bool) -> dict[str, Any] | None:
        if rerun and self.fsm.current_state == "FINALIZED_DONE":
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "the run is finished; there is no stage to run again")
        if rerun and self.fsm.current_state == "BLOCKED_NEEDS_HUMAN":
            return resolve_and_rerun(self, selected_harness)
        if self.fsm.current_state == "BLOCKED_NEEDS_HUMAN":
            return step_blocked_response(self, selected_harness)
        return None

    def _relay_step(self, selected_harness: str | None, stage_output: Mapping[str, Any] | None) -> dict[str, Any]:
        # A1/C03: relay-only host surface, exactly the pre-AAF behaviour.
        legacy = self.mapped_state_fields()
        envelope = self.leader.step(stage_output)
        return {
            "status": "STEPPED",
            "state": self.fsm.current_state,
            "harness": selected_harness,
            "action": envelope.to_dict(),
            "host_stage_output_supplied": stage_output is not None,
            "stage_execution": STAGE_EXECUTION_RELAY,
            **legacy,
        }

    def _step_host_output(self, selected_harness: str | None, stage_output: Mapping[str, Any]) -> dict[str, Any]:
        # A2/A3/C05: caller claims are never trusted for progression. The gate is
        # recomputed from persisted artifacts; only then is host output relayed.
        gate = self.stage_execution.advance_gate_for_state(self.fsm.current_state)
        if not gate.get("allowed"):
            return self.blocked_result(
                reason=str(gate.get("reason") or "persisted evidence does not satisfy the advancement gate"),
                code=str(gate.get("code") or "ERR-STAGE-EVIDENCE-BLOCKED"),
                stage=str(gate.get("stage") or "stage"),
                selected_harness=selected_harness,
                extra={"gate": gate, "host_stage_output_supplied": True},
            )
        envelope = self.leader.step(stage_output)
        return {
            "status": "STEPPED",
            "state": self.fsm.current_state,
            "harness": selected_harness,
            "action": envelope.to_dict(),
            "host_stage_output_supplied": True,
            "gate": gate,
            "artifacts": self.stage_execution.artifacts_summary(),
        }

    def _step_already_executed(self, selected_harness: str | None, produced: Mapping[str, Any]) -> dict[str, Any]:
        # A7: do not execute the same stage twice without a state transition.
        # A pending deferred transition (e.g. Stage 0 dispatched by `start`) is
        # still performed by the relay, reconstructing Stage 0's clarification payload.
        before = self.fsm.current_state
        reconstructed = reconstruct_stage0_outcome(self)
        envelope = self.leader.step(reconstructed)
        result: dict[str, Any] = {
            "status": "STEP_NOOP",
            "state": self.fsm.current_state,
            "harness": selected_harness,
            "executed": False,
            "cached": True,
            "stage_output": stage_output_summary(produced),
            "artifacts": produced.get("artifacts") or self.stage_execution.artifacts_summary(),
        }
        if self.fsm.current_state != before:
            result.update({"status": "STEPPED", "action": envelope.to_dict(), "deferred_transition": True})
        elif envelope.action in ("FINALIZE", "ASK_USER", "DISPATCH"):
            result["action"] = envelope.to_dict()
        return result

    def _step_blocked(self, selected_harness: str | None, produced: Mapping[str, Any]) -> dict[str, Any]:
        reason = str(produced.get("blocked_reason") or "stage output did not satisfy its advancement gate")
        code = str(produced.get("code") or "ERR-STAGE-EVIDENCE-BLOCKED")
        current = self.fsm.current_state
        stage = str(produced.get("stage") or current.lower())
        record_blocked_transition(
            self.fsm, self.contracts_repo, reason=reason, code=code, stage=stage, current_state=current
        )
        return self.blocked_result(
            reason=reason, code=code, stage=stage, selected_harness=selected_harness,
            extra={"stage_output": stage_output_summary(produced)},
        )

    def _step_advance(self, selected_harness: str | None, produced: Mapping[str, Any]) -> dict[str, Any]:
        state_before = self.fsm.current_state
        legacy = self.mapped_state_fields()
        envelope = self.leader.step(produced if produced.get("executed") else None)
        result: dict[str, Any] = {
            # A step that only repeats a question moved nothing: it must not look like progress.
            "status": "AWAITING_USER"
            if envelope.action in ("ASK_USER", "WAIT") and self.fsm.current_state == state_before
            else "STEPPED",
            "state": self.fsm.current_state,
            "harness": selected_harness,
            "action": envelope.to_dict(),
            "host_stage_output_supplied": False,
            "stage_output": stage_output_summary(produced),
            "artifacts": produced.get("artifacts") or self.stage_execution.artifacts_summary(),
            **legacy,
        }
        if envelope.action == "BLOCKED":
            result["status"] = "BLOCKED"
            result["code"] = resolve_catalog_code(envelope.details.get("code") if envelope.details else None, default="ERR-STAGE-EVIDENCE-BLOCKED")
            result["blocked_reason"] = str((envelope.details or {}).get("reason") or "stage output blocked advancement")
        return result
