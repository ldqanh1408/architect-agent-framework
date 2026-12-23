"""Deterministic stage execution for the current RunFSM state (AAF-P1).

The product has application-layer Stage 0-4 producer services, but before AAF-P1
no production entry point invoked them: a fresh project only received
``.aaf/run.lock`` and ``.aaf/run_fsm_state.json``. This service is the single
trusted-composition-root dispatcher that executes the producer matching the
current FSM state and returns its ``stage_output`` dict.

Invariants:
1. It executes only deterministic, in-process producers; it never fabricates a
   host worker's stage output.
2. It never approves the tree, never materializes ``architecture/**`` without the
   host approval boundary, and never finalizes or signs a completion receipt.
3. It writes only inside the workspace through the producers' own atomic writes
   plus ``.aaf/stage-execution.json`` (a small audit record).
4. Repeating execution for the same state is safe: producers overwrite their own
   atomic artifacts deterministically, and a rerun never advances the FSM.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.kernel.atomic_commit import atomic_write, commit_files_idempotent
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application import observability as obs
from architect_framework.application import observability_store as obs_store
from architect_framework.application.stages.stage0_decision import Stage0Decision
from architect_framework.application.stages.stage1_audit import Stage1Audit
from architect_framework.application.stages.stage2_decision import Stage2Decision
from architect_framework.application.stages.stage2_tree import Stage2TreePlannerService
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage_runner_preflight import (
    STAGE_ARTIFACTS,
    build_artifacts_summary,
    build_preflight_report,
    sync_blocked_markers,
    write_blocked_doc as _write_blocked_doc,
)
from architect_framework.application.run_identity import RunJournal, duration_ms, new_run_id, redact_mapping
from architect_framework.application.stages.gates import planned_pages_missing, stage_gate
from architect_framework.application.stages.registry import StageRegistry, StageRequest
from architect_framework.application.stages.stage_runner_steps import (
    Stage0Handler,
    Stage1Handler,
    Stage2Handler,
    Stage3Handler,
    Stage4Handler,
    deferred_slots,
)
from architect_framework.application.workspace_layout import layout_for


class StageExecutionService:
    """Executes the existing Stage 0-4 producers for the current FSM state."""

    def __init__(
        self,
        workspace_root: Path | str,
        *,
        contracts_repo: Any = None,
        jev_gateway: Any = None,
        frame_catalog: Any = None,
        asset_resolver: Any = None,
        lease_manager: Any = None,
        harness_id: str | None = None,
        reviewer_rail: bool = False,
        eval_dir: Path | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo, self.jev_gateway = contracts_repo, jev_gateway
        self.frame_catalog, self.asset_resolver = frame_catalog, asset_resolver
        self.lease_manager, self.harness_id = lease_manager, harness_id
        self.reviewer_rail, self.eval_dir = reviewer_rail, eval_dir
        self._registry: StageRegistry | None = None
        self.run_id_provider: Callable[[], str] | None = None
        self._own_run_id: str | None = None
        self.layout = layout_for(self.workspace_root)
        self.aaf_dir, self.execution_file = self.layout.aaf_dir, self.layout.path("stage_execution")
        self.audit = Stage1Audit(self.workspace_root, self.aaf_dir, contracts_repo=contracts_repo)
        self.critic = CriticLineage(self.workspace_root, contracts_repo)
        self.decision = Stage0Decision(
            self.workspace_root, self.aaf_dir, contracts_repo=contracts_repo,
            frame_catalog=frame_catalog, reviewer_rail=reviewer_rail,
            jev_gateway=jev_gateway, harness_id=harness_id, eval_dir=eval_dir,
        )

    # ------------------------------------------------------------------ execute
    def execute_current_stage(
        self,
        fsm_state: str,
        *,
        goal: str = "",
        sources: list[str] | None = None,
        run_id: str | None = None,
        profile: str | None = None,
        rerun: bool = False,
    ) -> dict[str, Any]:
        """Execute the deterministic producer for ``fsm_state`` and return its output."""
        run_id = run_id or self.current_run_id()
        stage = self.stage_for_state(fsm_state)
        if stage is None:
            return {
                "status": "NO_PRODUCER",
                "executed": False,
                "fsm_state": fsm_state,
                "stage": None,
                "code": "ERR-STAGE-NO-PRODUCER",
                "reason": (
                    "this FSM state has no deterministic in-process producer; a human "
                    "decision, host worker output or a blocked condition is required"
                ),
            }
        cached = self._cached_execution(fsm_state)
        if cached is None and not rerun:
            ended = RunJournal.for_layout(self.layout).stage_execution_state(run_id, stage, fsm_state)["completed_ended"]
            if ended is not None and not self._stage2_replan_needed(fsm_state, ended):
                ts = ended.get("timestamp")
                exec_at = datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat() if isinstance(ts, (int, float)) else ""
                rebuilt = {
                    "status": ended.get("status"),
                    "advance_allowed": bool(ended.get("advance_allowed")),
                    "blocked_reason": ended.get("blocked_reason"),
                    "code": ended.get("code"),
                    "_executed_at": exec_at,
                }
                self._record_execution(rebuilt, fsm_state, stage, run_id)
                cached = self._cached_execution(fsm_state)
        if cached is not None and not rerun:
            cached_output = dict(cached)
            cached_output["status"] = "NOOP_ALREADY_EXECUTED"
            cached_output["executed"] = False
            cached_output["cached"] = True
            return cached_output
        preflight = self.preflight_required_artifacts(fsm_state)
        if not preflight["ok"]:
            return self._blocked_by_precondition(stage, fsm_state, preflight)
        request = StageRequest(run_id=run_id, goal=goal, sources=sources, profile=profile, rerun=rerun)
        output = self._run_journaled(stage, run_id, request, fsm_state=fsm_state)
        output.setdefault("advance_allowed", True)
        if output.get("awaiting"):
            # An open reviewer step is not an executed stage: the next step must look again.
            return dict(output, executed=True, fsm_state=fsm_state, stage=stage, artifacts=self.artifacts_summary())
        return self._record_execution(output, fsm_state, stage, run_id)

    def _blocked_by_precondition(self, stage: str, fsm_state: str, preflight: dict[str, Any]) -> dict[str, Any]:
        output = {
            "status": "BLOCKED",
            "executed": False,
            "fsm_state": fsm_state,
            "stage": stage,
            "advance_allowed": False,
            "code": "ERR-STAGE-PRECONDITION-FAILED",
            "blocked_reason": preflight["reason"],
            "preflight": preflight,
            "artifacts": self.artifacts_summary(),
        }
        self.write_blocked_marker(
            f"{stage}-precondition",
            {"stage": stage, "status": "BLOCKED", "reason": preflight["reason"], "preflight": preflight},
        )
        return output

    def _record_execution(self, output: dict[str, Any], fsm_state: str, stage: str, run_id: str) -> dict[str, Any]:
        output = dict(output)
        executed_at = str(output.pop("_executed_at", None) or datetime.now(timezone.utc).isoformat())
        record = {
            "schema_version": "aaf-stage-execution/v1",
            "run_id": run_id,
            "fsm_state": fsm_state,
            "stage": stage,
            "status": output.get("status"),
            "advance_allowed": bool(output.get("advance_allowed")),
            "blocked_reason": output.get("blocked_reason"),
            "code": output.get("code"),
            "executed_at": executed_at,
        }
        atomic_write(self.execution_file, json.dumps(record, indent=2))
        output["executed"] = True
        output["fsm_state"] = fsm_state
        output["stage"] = stage
        output["artifacts"] = self.artifacts_summary()
        return output

    def preflight_required_artifacts(self, fsm_state: str) -> dict[str, Any]:
        """Validate persisted inputs a stage depends on (schema + required keys)."""
        return build_preflight_report(self.layout, self.workspace_root, self.stage_for_state(fsm_state))

    def _cached_execution(self, fsm_state: str) -> dict[str, Any] | None:
        """Return the previous execution of this exact state, if any (A7 no double-run)."""
        record = read_state_json(self.layout.path("stage_execution"), "execution_record")
        if not record or record.get("fsm_state") != fsm_state:
            return None
        if not record.get("advance_allowed"):
            # A stage that was blocked did not pass; once the run is resumed it must be judged again, never skipped.
            return None
        if self._stage2_replan_needed(fsm_state, record):
            return None
        return {
            "status": "NOOP_ALREADY_EXECUTED",
            "stage": record.get("stage"),
            "fsm_state": fsm_state,
            "advance_allowed": bool(record.get("advance_allowed")),
            "blocked_reason": record.get("blocked_reason"),
            "code": record.get("code"),
            "executed_at": record.get("executed_at"),
            "artifacts": self.artifacts_summary(),
        }

    def _stage2_replan_needed(self, fsm_state: str, record: Mapping[str, Any]) -> bool:
        if fsm_state != "STAGE2_TREE_PROPOSED":
            return False
        from architect_framework.application.stages.stage2_decision import stage2_needs_replan  # noqa: PLC0415

        return stage2_needs_replan(self.layout, record)

    def advance_gate_for_state(self, fsm_state: str) -> dict[str, Any]:
        """Recompute the advancement gate from persisted artifacts only.

        Caller-supplied stage output is never trusted for progression: the gate is
        derived from the artifacts on disk (A2/A3/C05).
        """
        stage = self.stage_for_state(fsm_state)
        if stage is None:
            return {"allowed": False, "stage": None, "reason": "no deterministic producer for this state"}
        return stage_gate(self, stage)

    def current_run_id(self) -> str:
        """The run this service works for: the provider the composition root set, else one identity made on first use."""
        if self.run_id_provider is not None:
            return self.run_id_provider()
        if self._own_run_id is None:
            self._own_run_id = new_run_id()
        return self._own_run_id

    def _run_journaled(
        self, stage: str, run_id: str, request: StageRequest, *, fsm_state: str = ""
    ) -> dict[str, Any]:
        """Run the handler between a ``stage_started`` and a ``stage_ended`` journal event with its duration."""
        journal = RunJournal.for_layout(self.layout)
        jstate = journal.stage_execution_state(run_id, stage, fsm_state)
        open_started = jstate["open_started"]
        awaiting_recorded = jstate["awaiting_recorded"]
        started = float(open_started["timestamp"]) if open_started is not None else time.time()
        if open_started is None and not awaiting_recorded:
            journal.append("stage_started", run_id, stage=stage)
        output = self.registry.handler(stage).run(request)
        outcome = "AWAITING" if output.get("awaiting") else "BLOCKED" if output.get("advance_allowed") is False else "COMPLETED"
        if awaiting_recorded and open_started is None:
            if outcome == "AWAITING":
                return output
            journal.append("stage_started", run_id, stage=stage)
        if outcome == "COMPLETED":
            obs_store.reconcile_open_job_completions(self.workspace_root, self.layout, run_id, completed_stage=stage)
        ended = journal.append(
            "stage_ended",
            run_id,
            stage=stage,
            outcome=outcome,
            duration_ms=duration_ms(started, time.time()),
            code=obs.stage_event_code(output, outcome),
            fsm_state=fsm_state,
            status=output.get("status"),
            advance_allowed=bool(output.get("advance_allowed", True)),
            blocked_reason=output.get("blocked_reason"),
        )
        if outcome != "AWAITING":
            output = {**output, "_executed_at": datetime.fromtimestamp(float(ended["timestamp"]), tz=timezone.utc).isoformat()}
        return output

    @property
    def registry(self) -> StageRegistry:
        """Which handler runs in which state: read once from the contract the first time it is needed."""
        if self._registry is None:
            repo = self.contracts_repo or app_ports.get_contract_repo()
            handlers = {
                h.stage: h
                for h in (
                    Stage0Handler(self),
                    Stage1Handler(self),
                    Stage2Handler(self),
                    Stage3Handler(self),
                    Stage4Handler(self),
                )
            }
            self._registry = StageRegistry.from_contract(repo.load("pipeline-fsm"), handlers)
        return self._registry

    def stage_for_state(self, fsm_state: str) -> str | None:
        return self.registry.stage_for_state(fsm_state)

    # ------------------------------------------------------------------- stages
    def stage2_planner(self) -> Stage2TreePlannerService:
        """The Stage 2 planner of this composition root; it asks a reviewer job only where a reviewer can be dispatched."""
        return Stage2TreePlannerService(
            self.workspace_root, contracts_repo=self.contracts_repo, frame_catalog=self.frame_catalog,
            jev_gateway=self.jev_gateway, reviewer_rail=self.reviewer_rail,
            asset_resolver=self.asset_resolver, harness_id=self.harness_id, eval_dir=self.eval_dir,
        )

    def stage2_decision(self) -> Stage2Decision:
        return Stage2Decision(
            self.workspace_root, self.aaf_dir, contracts_repo=self.contracts_repo,
            reviewer_rail=self.reviewer_rail, jev_gateway=self.jev_gateway, eval_dir=self.eval_dir,
        )

    def _stage2(self, *, run_id: str, profile: str | None = None) -> dict[str, Any]:
        return Stage2Handler(self).run(StageRequest(run_id=run_id, profile=profile))

    def _deferred_slots(self) -> list[dict[str, str]]:
        return deferred_slots(self)

    def _planned_pages_missing(self) -> list[str]:
        return planned_pages_missing(self)

    def record_job_dispatched(self, job_record: Mapping[str, Any], attempt: int) -> None:
        """Append a ``job_dispatched`` journal event carrying job and run trace ids."""
        obs_store.record_job_dispatched_journal(
            self.layout, str(job_record.get("run_id") or self.current_run_id()), job_record, attempt
        )

    # ------------------------------------------------------------------ helpers
    def _record_decision(self, verdict: Mapping[str, Any]) -> None:
        """Append a decision trace and JEV telemetry line backed by the real gateway."""
        run_id = self.current_run_id()
        trace_id = obs_store.run_trace_id_for(self.workspace_root, run_id, layout=self.layout) or obs.new_trace_id()
        trace, telemetry = obs.build_decision_records(
            verdict, run_id=run_id, trace_id=trace_id, timestamp=datetime.now(timezone.utc).isoformat()
        )
        self._append_jsonl(self.layout.path("decision_traces"), trace)
        self._append_jsonl(self.layout.path("jev_telemetry"), telemetry)

    @staticmethod
    def _append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(redact_mapping(record), ensure_ascii=False) + "\n")

    def _write_marker(self, relative: str, payload: Mapping[str, Any]) -> None:
        """Write an explicit blocked/degraded marker; never a success claim."""

        document = dict(payload)
        document.setdefault("schema_version", "aaf-blocked-marker/v1")
        document.setdefault("written_at", datetime.now(timezone.utc).isoformat())
        document.setdefault("written_by", "StageExecutionService")
        target = self.workspace_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, json.dumps(document, indent=2))

    def write_blocked_marker(self, name: str, payload: Mapping[str, Any]) -> None:
        """Single writer for ``blocked_marker`` files (S02.1)."""
        _write_blocked_doc(self.layout, name, payload)

    def write_task_marker(self, name: str, payload: Mapping[str, Any]) -> None:
        """Single writer for ``task_marker`` files (S02.1)."""
        self._write_marker(self.layout.rel("task_marker", name=name), payload)

    def write_job_file(self, name: str, payload: Mapping[str, Any]) -> str:
        """Single writer for ``job_file`` envelopes (S02.1, S19.4)."""
        from architect_framework.application.document_language import resolve_document_language

        doc = dict(payload)
        if "document_language" not in doc:
            doc["document_language"] = resolve_document_language(self.workspace_root)
        relative = self.layout.rel("job_file", name=name)
        self._write_marker(relative, doc)
        return relative

    def commit_job_output_files(
        self,
        page_files: Mapping[str, str],
        payload: Mapping[str, Any],
        safe_job_filename: str,
        write_scopes: Sequence[str],
        idempotency_key: str | None,
        identity_fn: Callable[[dict[str, str]], tuple[dict[str, str], str]],
    ) -> tuple[dict[str, Any], dict[str, str], str]:
        """Single writer for ``job_file`` completion payloads committed atomically with pages (S02.1)."""
        files = dict(page_files)
        payload_rel = self.layout.rel("job_file", name=safe_job_filename)
        target_full = PathGuard.assert_within_root(self.workspace_root / payload_rel, self.workspace_root)
        PathGuard.assert_write_scope(target_full, list(write_scopes), self.workspace_root)
        files[payload_rel] = json.dumps(payload, indent=2)
        if idempotency_key:
            idem_key = idempotency_key
        else:
            files, idem_key = identity_fn(files)
        commit_receipt = commit_files_idempotent(self.workspace_root, files, idem_key)
        return commit_receipt, files, idem_key

    def clear_jev_blocked_marker(self, name: str) -> None:
        """Single mutator clearing ``jev_blocked_marker`` once decided (S02.1)."""
        self.layout.path("jev_blocked_marker", name=name).unlink(missing_ok=True)

    def _read_json(self, relative: str) -> dict[str, Any] | None:
        path = self.workspace_root / relative
        if not path.is_file() or path.is_symlink():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _candidate_contexts(self) -> list[str]:
        """The confirmed contexts first, else the derived ones that need no confirmation (task M2-04)."""
        return self.decision.clarification.usable_contexts()

    def artifacts_summary(self) -> dict[str, Any]:
        """Observe the known stage artifacts with existence/hash/count facts."""
        return build_artifacts_summary(self.layout, self.workspace_root)


def rebuild_stage_execution(workspace_root: Path | str, record: Mapping[str, Any]) -> None:
    """Single writer rebuilding ``stage_execution`` projection from canonical state + events (S02.1)."""
    atomic_write(layout_for(workspace_root).path("stage_execution"), json.dumps(dict(record), indent=2))


def clear_stage_execution(workspace_root: Path | str) -> None:
    """Single mutator clearing ``stage_execution`` when pages reopen (S02.1)."""
    layout_for(workspace_root).path("stage_execution").unlink(missing_ok=True)


def write_job_record(workspace_root: Path | str, name: str, record: Mapping[str, Any]) -> str:
    """Single writer for persisted ``job_file`` records (S02.1)."""
    root = Path(workspace_root).resolve()
    relative = layout_for(root).rel("job_file", name=name)
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(dict(record), indent=2, ensure_ascii=False))
    return relative


__all__ = [
    "StageExecutionService",
    "STAGE_ARTIFACTS",
    "clear_stage_execution",
    "rebuild_stage_execution",
    "sync_blocked_markers",
    "write_job_record",
]
