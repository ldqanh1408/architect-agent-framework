"""The five stage handlers run by ``StageExecutionService`` (decision D-26, task M12-02; behaviour unchanged).

Each handler holds the runner (the composition root that owns the layout, ports and markers); ``run`` does the stage's
work once. Which handler owns a state is read from the contract by ``registry.py``, not decided here.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Mapping

from architect_framework.domain.models.stage_outcome import GateVerdict

from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.observability import new_trace_id
from architect_framework.application.observability_store import run_trace_id_for
from architect_framework.application.run_identity import handshake_for
from architect_framework.application.change.recompute import open_change
from architect_framework.application.stages.gates import gate_verdict, stage_gate
from architect_framework.application.stages.registry import StageRequest
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage2_decision import QUESTION_ID
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.stages.stage3_wave_audit import (
    check_stage3_wave_audit,
    mark_wave_baseline_phase,
    retire_wave_baseline,
)
from architect_framework.application.stages.stage4_lineage import BLOCKING
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.stages.display_projections import project_display_artifacts

if TYPE_CHECKING:
    from architect_framework.application.stages.stage_runner import StageExecutionService


# ------------------------------------------------------------------ stage 0
def _write_stage0_job_envelope(runner: StageExecutionService, output: dict[str, Any]) -> None:
    # RG-001: persist the Stage 0 dispatch job envelope for a host worker, not
    # only returning it in the call result.
    dispatch = output.get("job_dispatch") if isinstance(output.get("job_dispatch"), dict) else {}
    if not dispatch:
        return
    job_id = str(dispatch["job_id"])
    envelope_name = job_id.replace(":", "--").replace("/", "_").replace("\\", "_")
    run_trace = run_trace_id_for(runner.workspace_root, layout=runner.layout) or new_trace_id()
    output["job_envelope"] = runner.write_job_file(
        envelope_name,
        {
            "schema_version": "aaf-job-envelope/v1",
            "job_id": job_id,
            "trace_id": new_trace_id(),
            "run_trace_id": run_trace,
            "stage": "stage0",
            "status": "PENDING",
            "target_agent": dispatch.get("target_agent"),
            "charter": dispatch.get("charter"),
            "write_scopes": list(dispatch.get("write_scopes") or []),
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
    )


# ------------------------------------------------------------------ stage 1
def _incomplete_harvest_actions(harvest_gate: Mapping[str, Any], metrics: Mapping[str, Any] | None = None) -> list[str]:
    actions = [
        "add authoritative source documents under the workspace source roots",
        "rerun the stage after sources are available",
    ]
    unparsed = (metrics or {}).get("unparsed_by_language")
    if isinstance(unparsed, Mapping) and unparsed:
        actions.append(
            "install CodeGraph v1.6.5 (`codegraph` on PATH or set AAF_CODEGRAPH_BIN) so source code files are parsed"
        )
    return actions


def _block_incomplete_harvest(
    runner: StageExecutionService,
    output: dict[str, Any],
    reason: str,
    *,
    metrics: Mapping[str, Any] | None = None,
) -> None:
    output["status"] = "BLOCKED"
    output["blocked_reason"] = reason
    output["code"] = "ERR-STAGE-EVIDENCE-BLOCKED"
    output["fsm_event"] = "BLOCKED"
    runner.write_blocked_marker(
        "stage1-evidence-incomplete",
        {
            "stage": "stage1",
            "status": "BLOCKED",
            "reason": reason,
            "harvest_gate": output["harvest_gate"],
            "next_actions": _incomplete_harvest_actions(output["harvest_gate"], metrics),
        },
    )
    runner.write_task_marker(
        "stage1-review",
        {
            "schema_version": "aaf-task-envelope/v1",
            "task_id": "stage1-review",
            "kind": "blocked_review",
            "status": "PENDING",
            "owner": "user",
            "reason": reason,
        },
    )


# ------------------------------------------------------------------ stage 2
def open_plane_decision(decision: Mapping[str, Any]) -> dict[str, Any]:
    """DP-05 is not settled: the stage waits for the reviewer job or for the person, and the plan stays unapproved."""
    output: dict[str, Any] = {
        "status": "AWAITING_DECISION",
        "dp_id": decision["dp_id"],
        "planes": list(decision["planes"]),
    }
    if decision.get("status") == "NEEDS_REVIEWER":
        return {**output, "awaiting": "reviewer", "dispatch_job": decision["job"]}
    question = dict(decision.get("question") or {})
    qid = question.get("question_id") or question.get("id") or question.get("type", QUESTION_ID)
    return {**output, "awaiting": "user", "decision_question": {**question, "id": qid}}


# ------------------------------------------------------------------ stage 3
def deferred_slots(runner: StageExecutionService) -> list[dict[str, str]]:
    preview = runner._read_json(runner.layout.rel("tree_preview")) or {}
    return [
        {"path": str(s["path"]), "owner": str(s.get("source", "")), "reason": str(s["reason"])}
        for s in preview.get("skipped") or []
        if isinstance(s, Mapping) and s.get("path") and "left to the Stage 3 workers" in str(s.get("reason"))
    ]


def _prepare_waves(
    runner: StageExecutionService, service: Stage3WaveAuthoringService, batches: list[Any], run_id: str
) -> tuple[int, list[Any]]:
    waves_dir = runner.layout.path("waves_dir")
    waves_dir.mkdir(parents=True, exist_ok=True)
    job_count = 0
    wave_jobs: list[Any] = []
    for batch in batches:
        atomic_write(waves_dir / f"{batch['batch_id']}.json", json.dumps(batch, indent=2))
        nodes = [node for node in batch.get("pages", []) if isinstance(node, Mapping) and node.get("path")]
        jobs = service.prepare_wave(run_id=run_id, wave_id=str(batch["batch_id"]), nodes=nodes)
        for job in jobs:
            # A9/C04: a job envelope may only be written inside the leased job
            # scope; page bodies can only be committed by commit_job_output,
            # which verifies the lease and write scope first.
            envelope = runner.layout.path("jobs_dir") / job.job_id / "job_envelope.json"
            PathGuard.assert_write_scope(envelope, job.write_scopes, runner.workspace_root)
            job_count += 1
        wave_jobs.extend(jobs)
    # Owner decision D1: the wave files are on disk, so the Console's checkpoint can show planned batches. Pages are
    # not authored yet, so their artifacts read UNVERIFIED - which is the truth at this point in the run.
    if job_count:
        project_display_artifacts(runner.workspace_root)
    return job_count, wave_jobs


# ------------------------------------------------------------------ stage 4


# ------------------------------------------------------------------ the five handlers
class StageProducer:
    """Base of the five stage handlers: one stage, run against the runner that owns the ports and markers."""

    stage = ""

    def __init__(self, runner: StageExecutionService) -> None:
        self.runner = runner

    def gate(self) -> GateVerdict:
        """May the stage advance? Recomputed from the files on disk (see ``gates.py``)."""
        return gate_verdict(stage_gate(self.runner, self.stage))


class Stage0Handler(StageProducer):
    """Stage 0."""

    stage = "stage0"

    def run(self, request: StageRequest) -> dict[str, Any]:
        runner = self.runner
        hs = handshake_for(runner.workspace_root, request.run_id, layout=runner.layout) or {}
        goal = request.goal or runner.decision._goal() or str(hs.get("goal") or "")
        sources = request.sources
        service = Stage0ProbeService(
            runner.workspace_root,
            contracts_repo=runner.contracts_repo,
            jev_gateway=runner.jev_gateway,
            frame_catalog=runner.frame_catalog,
        )
        output = service.execute_probe(sources=sources, goal=goal)
        passport = output.get("passport") if isinstance(output.get("passport"), dict) else {}
        decision = passport.get("decision") or {}
        verdict = {
            "decision_point": "DP-01",
            "subject": "project_passport_classification",
            "rail": decision.get("rail") or "abstained",
            "verified": decision.get("verified") is True,
            "confidence": decision.get("confidence", 0.0),
            "choice": decision.get("choice") or "abstain",
        }
        runner._record_decision(verdict)
        outcome = runner.decision.settle(output)
        if outcome.status != "DECIDED":
            # The rule and the judge abstained: the ladder asks a reviewer job or the person. Nothing
            # is defaulted to pass.
            output["advance_allowed"] = output.get("awaiting") is None
            output["status"] = "AWAITING_DECISION"
            return output
        passport = output["passport"]
        if outcome.rail not in ("deterministic", "rail_a"):
            verdict.update(
                rail=outcome.rail, verified=True, choice="pass", confidence=passport["decision"]["confidence"]
            )
            runner._record_decision(verdict)
        runner.clear_jev_blocked_marker("DP-01")
        _write_stage0_job_envelope(runner, output)
        output["advance_allowed"] = True
        live_verified = passport["decision"]["verified"] and passport["decision"]["rail"] in ("rail_a", "rail_b")
        output["verification_status"] = (
            f"DECIDED_BY_{outcome.rail.upper()}"
            if outcome.rail not in ("deterministic", "rail_a")
            else "LIVE_JEV_VERIFIED"
            if live_verified
            else "DETERMINISTIC_EVIDENCE_VERIFIED"
        )
        return output


class Stage1Handler(StageProducer):
    """Stage 1."""

    stage = "stage1"

    def run(self, request: StageRequest) -> dict[str, Any]:
        runner = self.runner
        run_id, rescan = request.run_id, request.rerun
        if rescan:
            # A run again after a block: the person may have added or fixed sources, so look at them again.
            Stage0ProbeService(runner.workspace_root, contracts_repo=runner.contracts_repo).refresh_inventory()
        service = Stage1HarvestService(
            runner.workspace_root,
            contracts_repo=runner.contracts_repo,
            jev_gateway=runner.jev_gateway,
        )
        candidate_contexts = runner._candidate_contexts()
        output = service.execute_harvest(candidate_contexts=candidate_contexts, run_id=run_id, self_audit=False)
        coverage = runner._read_json(runner.layout.rel("coverage_ledger")) or {}
        metrics = coverage.get("metrics") or {}
        scored = {
            key: value.get("score")
            for key, value in metrics.items()
            if isinstance(value, dict) and value.get("score") is not None
        }
        audit = runner.audit.state()
        audit_passed = audit["status"] == "ACCEPTED"
        coverage_passed = output.get("coverage_status") == "PASS"
        source_units = int(output.get("source_unit_count") or 0)
        inventory = runner._read_json(runner.layout.rel("source_inventory")) or {}
        source_count = int(inventory.get("source_count") or 0)
        # Honesty gate: harvested evidence that cannot pass coverage/audit must never
        # advance as accepted evidence (AAF-C1 A2/A3). A workspace with ZERO sources
        # has no evidence to audit at all; it may proceed only to the Stage 2 preview
        # request, which still stops at the host tree-approval gate and claims no
        # acceptance. Every project with real sources must pass audit+coverage.
        empty_project = source_count == 0 and source_units == 0
        advance_allowed = (audit_passed and coverage_passed and source_units > 0) or empty_project
        output["audit_passed"] = audit_passed
        output["advance_allowed"] = advance_allowed
        if coverage_passed and source_units > 0 and audit["status"] == "ABSENT":
            # D-07: a required worker result that has not arrived is a job to dispatch, not a failed gate.
            output.update(awaiting="auditor", status="AWAITING_AUDIT", dispatch_job=runner.audit.job())
            return output
        output["harvest_gate"] = {
            "audit_passed": audit_passed,
            "audit_status": audit["status"],
            "coverage_status": output.get("coverage_status"),
            "coverage_scores": scored,
            "source_count": source_count,
            "source_unit_count": source_units,
            "mode": "NO_SOURCES_EMPTY_PASS" if empty_project else "AUDITED_EVIDENCE_REQUIRED",
            "required": "audit_passed is True and coverage_status == PASS and source_unit_count > 0",
        }
        if not advance_allowed:
            reason = (
                "Stage 1 harvest evidence is incomplete/unaudited: "
                f"audit_passed={audit_passed}, coverage_status={output.get('coverage_status')}, "
                f"source_unit_count={source_units}. Accepted evidence cannot advance to Stage 2; "
                "add authoritative sources or resolve the flagged coverage gaps."
            )
            _block_incomplete_harvest(runner, output, reason, metrics=metrics)
        return output


class Stage2Handler(StageProducer):
    """Stage 2."""

    stage = "stage2"

    def run(self, request: StageRequest) -> dict[str, Any]:
        runner = self.runner
        run_id = request.run_id
        hs = handshake_for(runner.workspace_root, run_id, layout=runner.layout) or {}
        profile = request.profile or runner.decision.clarification.chosen_depth() or str(hs.get("profile") or "") or "standard"
        service = runner.stage2_planner()
        passport = runner._read_json(runner.layout.rel("project_passport"))
        contexts = runner._candidate_contexts()
        if not contexts:
            reason = "The harvest found no bounded context, so there is no domain to plan; the tree would be empty."
            runner.write_blocked_marker(
                "stage2-no-bounded-context",
                {
                    "stage": "stage2",
                    "status": "BLOCKED",
                    "reason": reason,
                    "next_actions": ["add source documents that describe at least one domain, then rerun Stage 1"],
                },
            )
            return {
                "status": "BLOCKED",
                "advance_allowed": False,
                "code": "ERR-STAGE-EVIDENCE-BLOCKED",
                "blocked_reason": reason,
                "fsm_event": "BLOCKED",
            }
        preview = service.plan_tree(run_id=run_id, passport=passport, candidate_contexts=contexts, profile=profile)
        data = preview.to_dict()
        open_decision = next((d for d in data.get("decisions") or [] if d.get("status") != "DECIDED"), None)
        if open_decision is not None:
            return open_plane_decision(open_decision)
        return {
            "status": "TREE_PREVIEWED",
            "preview_path": str(runner.layout.path("tree_preview")),
            "node_count": len(data.get("nodes", [])),
            "approved": bool(data.get("approved", False)),
            "materialized": False,
            "note": "preview only; architecture/** materialization requires the host approval boundary",
        }


class Stage3Handler(StageProducer):
    """Stage 3."""

    stage = "stage3"

    def run(self, request: StageRequest) -> dict[str, Any]:
        runner = self.runner
        run_id = request.run_id
        blocked = check_stage3_wave_audit(
            runner.workspace_root, runner, runner.contracts_repo, step_context=True, run_id=run_id
        )
        if blocked is not None:
            return blocked
        if open_change(runner.workspace_root) and runner.audit.state()["status"] != "ACCEPTED":
            # M7-01: the re-harvest after a source change is audited by an auditor other than the harvester before pages are redone.
            return {"status": "AWAITING_AUDIT", "awaiting": "auditor", "dispatch_job": runner.audit.job()}
        service = Stage3WaveAuthoringService(
            runner.workspace_root,
            lease_mgr=runner.lease_manager,
            contracts_repo=runner.contracts_repo,
            asset_resolver=runner.asset_resolver,
            frame_catalog=runner.frame_catalog,
            harness_id=runner.harness_id,
            deferred_slots=runner._deferred_slots(),
        )
        mark_wave_baseline_phase(runner.workspace_root, "preparing")
        batches = service.coordinate_wave_batches(run_id=run_id)
        job_count, wave_jobs = _prepare_waves(runner, service, batches, run_id)
        missing = runner._planned_pages_missing()
        if missing:
            # D-07: pages a worker has not authored yet are a job to dispatch, not a stage that is done.
            job = DispatchPlan(runner.layout).awaited(
                "wave",
                {
                    "tree_preview": runner.layout.rel("tree_preview"),
                    "ledger": runner.layout.rel("canonical_ledger"),
                    "pages": missing,
                    # Slots without a page class have no template to author against: optional, not gating (see M3-06).
                    "deferred_slots": runner._deferred_slots(),
                },
            )
            return {
                "status": "AWAITING_PAGES",
                "awaiting": "authors",
                "dispatch_job": job,
                "host_dispatch": service.host_dispatch(wave_jobs, job["prompt"]),
                "missing_pages": len(missing),
            }
        retire_wave_baseline(runner.workspace_root)
        return {
            "status": "WAVES_PREPARED",
            "batch_count": len(batches),
            "job_count": job_count,
            "waves_dir": str(runner.layout.path("waves_dir")),
            "jobs_dir": str(runner.layout.path("jobs_dir")),
        }


class Stage4Handler(StageProducer):
    """Stage 4."""

    stage = "stage4"

    def run(self, request: StageRequest) -> dict[str, Any]:
        runner = self.runner
        verifier = Stage4VerificationService(
            runner.workspace_root,
            contracts_repo=runner.contracts_repo,
            gateway=runner.jev_gateway,
            harness_id=runner.harness_id,
            eval_dir=runner.eval_dir,
            frame_catalog=runner.frame_catalog,
        )
        report = verifier.verify_dag(record_findings=True)
        receipt = verifier.verify_completion_receipt()
        output = {
            "status": "VERIFIED" if report.status == "PASS" else "VERIFICATION_FAILED",
            "dag_status": report.status,
            "checks": report.checks,
            "violations": report.violations,
            "total_pages": report.total_pages,
            "receipt_status": receipt.get("status"),
            "finalized": False,
            "note": "verification only; finalization/signing stays behind the host trust boundary",
        }
        if report.status != "PASS":
            return output
        dp_cite = verifier.audit_entailment(run_id=request.run_id)
        output["dp_cite"] = dp_cite
        pre_critic = runner.critic.status()
        dp07 = verifier.evaluate_dp07_pages(
            run_id=request.run_id,
            attempt=int(pre_critic.get("attempt") or 1),
            parent_attempt=pre_critic.get("parent_attempt"),
            prior_findings=list(pre_critic.get("prior_findings") or ()),
            author_agent=runner.critic.author_agent_id(),
        )
        output["dp_07"] = {
            k: dp07.get(k)
            for k in (
                "effective_rail",
                "configured_mode",
                "rail_fallback_reason",
                "requires_reviewer",
                "pages_met",
                "pages_abstain",
                "pages_not_met",
                "reviewer_pages",
                "reviewer_job_count",
                "validators_shown",
                "findings",
                "audit_path",
            )
        }
        critic = runner.critic.status()
        output["critic"] = critic
        if critic["state"] == "NEEDS_CRITIC":
            if dp07.get("findings") and not dp07.get("pages_abstain"):
                rework = verifier.apply_dp07_rework(
                    dp07["findings"],
                    current_round=int(critic.get("rework_rounds") or 0) + 1,
                    max_rounds=int(critic.get("budget") or 3),
                    run_id=request.run_id,
                )
                if rework.get("status") == "EXHAUSTED":
                    return {
                        **output,
                        "status": "BLOCKED",
                        "advance_allowed": False,
                        "awaiting": "user",
                        "code": rework["code"],
                        "blocked_reason": rework["reason"],
                        "interaction_request": rework["interaction_request"],
                        "fsm_event": "BLOCKED",
                    }
                return {**output, "status": "REWORK_REQUIRED", "fsm_event": "REWORK", "rework": rework}
            # The critic is a reviewer job: only abstain/not_met/unjudged pages (or all pages when Rail A is off).
            scoped = list(dp07.get("reviewer_pages") or ()) if dp07.get("requires_reviewer") else None
            dispatch_job = runner.critic.job(pages=scoped, dp07_report=dp07)
            result = {**output, "status": "AWAITING_CRITIC", "awaiting": "reviewer", "dispatch_job": dispatch_job}
            if int(critic.get("rework_rounds") or 0) > 0:
                result["fsm_event"] = "REWORK"
                result["rework"] = {
                    "attempt": critic["attempt"],
                    "rework_rounds": critic["rework_rounds"],
                    "budget": critic["budget"],
                    "prior_findings": list(critic.get("prior_findings") or []),
                }
            return result
        blocked = BLOCKING.get(critic["state"])
        if blocked:
            return {
                **output,
                "status": "BLOCKED",
                "advance_allowed": False,
                "code": blocked[0],
                "blocked_reason": blocked[1],
                "fsm_event": "BLOCKED",
            }
        return output
