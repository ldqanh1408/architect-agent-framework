"""Run-driving tools of the MCP server: architect_run_start and architect_run_step.

Each tool authorizes the caller and hands the call to the run service in the application layer; the transitions of
the run are made there, not here.
"""

from __future__ import annotations

from typing import Any, Mapping

from architect_framework.application.kernel.idempotency import run_idempotent
from architect_framework.application.orchestrator import ActionEnvelope
from architect_framework.application.read_models.progress import attach_progress
from architect_framework.domain.errors import AafError
from architect_framework.interfaces.bootstrap import WorkspaceBootstrapService


class RunTools:
    """Run start and run step, plus the workspace bootstrap the run service calls."""

    def _wrap_run_envelope(
        self,
        payload: Mapping[str, Any],
        *,
        default_action: str = "WAIT",
        default_stage: str | None = None,
        default_details: Mapping[str, Any] | None = None,
        default_receipt: Mapping[str, Any] | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """Ensure run-driving tool results carry `state`, `state_version`, `run_id`, and an `ActionEnvelope` at `action` (S07.1)."""
        res = dict(payload)
        state, state_version, run_id = self._current_run_meta()
        res.setdefault("state", state)
        res.setdefault("state_version", state_version)
        res.setdefault("run_id", run_id)
        if not isinstance(res.get("action"), Mapping):
            if isinstance(res.get("envelope"), Mapping):
                res["action"] = dict(res["envelope"])
            else:
                res["action"] = ActionEnvelope(
                    action=default_action,
                    stage=default_stage or str(res.get("state") or state),
                    job_id=job_id,
                    receipt=default_receipt,
                    details=default_details,
                ).to_dict()
        return res

    _with_run_envelope = _wrap_run_envelope

    def _bootstrap_workspace(self) -> dict[str, Any]:
        """Identity/config/skill/harness bootstrap (never touches pipeline state)."""
        descriptor: dict[str, Any] | None = None
        if self.active_harness_id:
            try:
                descriptor = self.harness_registry.get(self.active_harness_id)
            except (AafError, OSError):
                descriptor = None
        service = WorkspaceBootstrapService(
            self.workspace_root,
            self.plugin_root,
            contracts_repo=self.contracts_repo,
            harness_id=self.active_harness_id,
            detection_source=self.harness_detection_source,
            detection_signals=getattr(self, "harness_detection_signals", []),
            harness_descriptor=descriptor,
            harness_probe=self._harness_probe_payload(),
            capabilities=self._capabilities_payload(),
        )
        return service.initialize()

    def architect_run_start(
        self,
        goal: str = "",
        profile: str | None = None,
        sources: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        self._authorize("architect_run_start")
        payload = {
            "goal": goal,
            "profile": profile,
            "sources": list(sources) if sources is not None else None,
        }
        result = run_idempotent(
            self.workspace_root,
            "architect_run_start",
            payload,
            idempotency_key,
            lambda: self._wrap_run_envelope(self.run_service.start(goal, profile, sources)),
        )
        return attach_progress(self.workspace_root, result, plugin_root=self.plugin_root, layout=self.layout)

    def architect_run_step(
        self,
        harness: str | None = None,
        stage_output: Mapping[str, Any] | None = None,
        rerun: bool = False,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        self._authorize("architect_run_step")
        payload = {
            "harness": harness,
            "stage_output": dict(stage_output) if isinstance(stage_output, Mapping) else stage_output,
            "rerun": bool(rerun),
        }
        result = run_idempotent(
            self.workspace_root,
            "architect_run_step",
            payload,
            idempotency_key,
            lambda: self._wrap_run_envelope(self.run_service.step(harness, stage_output, rerun)),
        )
        return attach_progress(self.workspace_root, result, plugin_root=self.plugin_root, layout=self.layout)
