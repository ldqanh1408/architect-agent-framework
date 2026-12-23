"""Crash recovery and action-envelope helpers extracted from ``run_service`` (S02.6, S12.1 #8)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.change.recompute import open_change
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.documents.revisions import RevisionStore, digest_of
from architect_framework.application.kernel.atomic_commit import atomic_write, load_receipt, recover_journal
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.observability import emit_structured_log, redact_log_text, resolve_catalog_code
from architect_framework.application.observability_store import reconcile_open_job_completions
from architect_framework.application.orchestrator import ActionEnvelope
from architect_framework.application.recovery import recovery_for
from architect_framework.application.run_identity import RunIndex, RunJournal
from architect_framework.application.stages.display_projections import project_display_artifacts
from architect_framework.application.stages.repair_impact import record_page_lineage
from architect_framework.application.stages.stage0_decision import DP_ID
from architect_framework.application.stages.stage3_pointer_prompt import pointer_prompt_for_job
from architect_framework.application.stages.stage3_wave import committed_digests
from architect_framework.application.stages.stage3_wave_recovery import reconcile_wave_baseline_after_recovery
from architect_framework.application.stages.stage_summary import stage_output_summary

_LOG = logging.getLogger(__name__)


def mapped_state_fields(fsm: Any) -> dict[str, Any]:
    """POST-C03: explicit provenance when a legacy persisted state was mapped to the nearest current state."""
    legacy = getattr(fsm, "legacy_state", None)
    if not legacy:
        return {}
    reason = "legacy V14 pipeline state mapped to the nearest current RunFSM state; the persisted file was not rewritten"
    mapping = {
        "legacy_state": legacy,
        "legacy_mapped_to": fsm.legacy_mapped_to,
        "resumable": bool(fsm.legacy_resumable),
        "reason": reason,
        "schema_migrated": False,
    }
    return {"legacy_state": legacy, "legacy_mapping": mapping, "reconciliation_required_before_write": True}


def pending_fields(run_service: Any) -> dict[str, Any]:
    """Open decisions as explicit pending-verification fields; empty when every decision is settled."""
    record = run_service.stage_execution.decision.ladder().record()
    if not record or record.get("status") == "DECIDED":
        return {}
    marker = run_service.stage_execution.decision.ladder().path.relative_to(run_service.workspace_root).as_posix()
    return {
        "pending_verification": [DP_ID],
        "blocked_markers": [marker],
        "honest_state": "DECISION_OPEN",
        "reason": f"{DP_ID} is pending: no rule, judge, reviewer or person has settled the classification yet; nothing is verified.",
    }


def build_blocked_result(
    run_service: Any,
    *,
    reason: str,
    code: str,
    stage: str,
    selected_harness: str | None = None,
    artifact: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a structured fail-closed BLOCKED response with catalog recovery instructions."""
    clean_code = resolve_catalog_code(code, default="ERR-STAGE-EVIDENCE-BLOCKED")
    clean_reason = redact_log_text(reason)
    run_id, trace_id = run_service.fsm.ensure_run_id(), run_service.fsm.ensure_trace_id()
    emit_structured_log(_LOG, logging.WARNING, "run_blocked", run_id=run_id, trace_id=trace_id, code=clean_code, stage=stage, message=clean_reason)
    if run_service.fsm.current_state != "BLOCKED_NEEDS_HUMAN" and run_service.layout.aaf_dir.is_dir():
        RunJournal.for_layout(run_service.layout).record_error(run_id, code=clean_code, reason=clean_reason, stage=stage, trace_id=trace_id, source="run_service", status="BLOCKED")
    recovery = recovery_for(run_service.contracts_repo, clean_code, clean_reason, artifact=artifact)
    result: dict[str, Any] = {
        "status": "BLOCKED",
        "state": run_service.fsm.current_state,
        "harness": selected_harness,
        "action": ActionEnvelope(action="BLOCKED", stage=stage, details={"reason": clean_reason, "code": clean_code, "recovery": recovery}).to_dict(),
        "blocked_reason": clean_reason,
        "code": clean_code,
        "recovery": recovery,
        "artifacts": run_service.stage_execution.artifacts_summary(),
    }
    if extra:
        result.update(dict(extra))
    return result


def bootstrap_failed_result(run_service: Any, bootstrap: Mapping[str, Any], *, version: str) -> dict[str, Any]:
    """Emit structured log + journal error on workspace bootstrap failure."""
    code, reason = "ERR-WORKSPACE-BOOTSTRAP-FAILED", "workspace identity/config/skill/harness bootstrap failed; refusing to claim readiness"
    run_id, trace_id = run_service.fsm.ensure_run_id(), run_service.fsm.ensure_trace_id()
    emit_structured_log(_LOG, logging.ERROR, "bootstrap_failed", run_id=run_id, trace_id=trace_id, code=code, message=reason)
    if run_service.layout.aaf_dir.is_dir():
        RunJournal.for_layout(run_service.layout).record_error(run_id, code=code, reason=reason, stage="bootstrap", trace_id=trace_id, source="run_service", status="FAILED")
    return {"status": "FAILED", "version": version, "state": run_service.fsm.current_state, "code": code, "reason": reason, "bootstrap": bootstrap}


def build_job_envelope(
    run_service: Any, job: Mapping[str, Any], details: dict[str, Any], *, host_required: str
) -> ActionEnvelope:
    """Build a DISPATCH (with minted lease) or WAIT action envelope for a stage worker job."""
    if not run_service.reviewer_rail:
        return ActionEnvelope(
            action="WAIT",
            stage=job["stage"],
            job_id=job["job_id"],
            details={**details, "reason": "a host must dispatch this job", "code": host_required},
        )
    lease = run_service.lease_for_job(job)
    return ActionEnvelope(
        action="DISPATCH",
        stage=job["stage"],
        job_id=job["job_id"],
        subagent_prompt=pointer_prompt_for_job(run_service.layout, job["job_id"], lease),
        target_agent=job["target_agent"],
        write_scopes=list(job["write_scopes"]),
        lease=lease,
        details=details,
    )


def build_awaiting_job(
    run_service: Any, status: str, produced: Mapping[str, Any], *, host_required: str, **extra: Any
) -> dict[str, Any]:
    """Build a STEPPED/STARTED payload when a stage awaits a worker verdict or authored pages."""
    job = produced["dispatch_job"]
    details = {"input": job["input"], "output_schema": job["output_schema"]}
    if "dp_id" in job["input"]:
        details["decision_point"] = job["input"]["dp_id"]
    envelope = build_job_envelope(run_service, job, details, host_required=host_required)
    return {
        "status": status,
        "state": run_service.fsm.current_state,
        "action": envelope.to_dict(),
        "stage_output": stage_output_summary(produced),
        "artifacts": produced.get("artifacts") or run_service.stage_execution.artifacts_summary(),
        **run_service.pending_fields(),
        **extra,
    }


def reconcile_uninitialized_run_id(run_service: Any) -> str:
    """Reuse an interrupted UNINITIALIZED run_id from RunIndex before minting a new one."""
    if run_service.fsm.run_id is None and not run_service.layout.path("pipeline_state").is_file():
        runs = RunIndex.for_layout(run_service.layout).runs()
        unstarted = [r for r in runs if r.get("state") == "UNINITIALIZED" and r.get("run_id")]
        if unstarted:
            run_service.fsm.run_id = str(unstarted[-1]["run_id"])
            if unstarted[-1].get("trace_id") and run_service.fsm.trace_id is None:
                run_service.fsm.trace_id = str(unstarted[-1]["trace_id"])
    return str(run_service.fsm.ensure_run_id())


def _job_actor_for_commit(run_service: Any, idempotency_key: str) -> tuple[str, str]:
    jobs_dir = run_service.layout.path("jobs_dir")
    if jobs_dir.is_dir():
        for entry in sorted(jobs_dir.glob("*.json")):
            doc = read_state_json(entry, "job_record")
            if isinstance(doc, Mapping) and doc.get("idempotency_key") == idempotency_key:
                job_id = str(doc.get("job_id") or "")
                actor = str(doc.get("agent_id") or doc.get("owner_skill") or "")
                if job_id and actor:
                    return job_id, actor
    parts = idempotency_key.split(":")
    job_id = ":".join(parts[1:3]) if len(parts) >= 3 and parts[0] == "job_complete" else idempotency_key
    actor = str(DispatchPlan(run_service.layout, run_service.contracts_repo).job("wave")["target_agent"])
    return job_id, actor


def _latest_revisions_by_path(store: RevisionStore) -> dict[str, Any]:
    latest: dict[str, Any] = {}
    for rev in store._all():
        prev = latest.get(rev.path)
        if prev is None or (rev.created_at, rev.revision_id) > (prev.created_at, prev.revision_id):
            latest[rev.path] = rev
    return latest


def reconcile_committed_revisions(run_service: Any) -> None:
    """Ensure every journal-committed architecture page has a RevisionStore entry and event."""
    if not run_service.layout.path("pipeline_state").is_file():
        return
    recorded = committed_digests(run_service.workspace_root)
    if not recorded:
        return
    run_id = run_service.fsm.ensure_run_id()
    store = RevisionStore(run_service.layout, run_id)
    heads = _latest_revisions_by_path(store)
    recorded_events = {
        str(ev.get("revision_id"))
        for ev in store._journal._read_events()
        if ev.get("run_id") == run_id and ev.get("event") == "revision" and ev.get("revision_id")
    }
    from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

    out_prefix = default_document_prefix()
    for page_path, (idem_key, committed_digest) in sorted(recorded.items()):
        if not page_path.startswith(out_prefix) or not page_path.endswith(".md"):
            continue
        target = run_service.workspace_root / page_path
        if not target.is_file() or target.is_symlink():
            continue
        raw_text = target.read_bytes().decode("utf-8")
        lf_text = raw_text.replace("\r\n", "\n")
        raw_digest = digest_of(raw_text)
        lf_digest = digest_of(lf_text)
        if committed_digest not in {raw_digest, lf_digest}:
            continue
        content = lf_text if raw_digest != committed_digest and lf_digest == committed_digest else raw_text
        head = heads.get(page_path)
        content_digest = digest_of(content)
        if head is not None and head.content_digest == content_digest and head.revision_id in recorded_events:
            continue
        job_id, actor = _job_actor_for_commit(run_service, idem_key)
        history = store.history(page_path)
        if head is not None and any(
            r.actor != "person" and (r.content_digest == content_digest or (job_id and r.job_id == job_id))
            for r in history
        ):
            if head.content_digest == content_digest and head.revision_id not in recorded_events:
                store._journal.append("revision", run_id, revision_id=head.revision_id, path=page_path)
                recorded_events.add(head.revision_id)
            continue
        rev = store.record_worker_commit(page_path, content, agent_id=actor, job_id=job_id)
        heads[page_path] = rev
        recorded_events.add(rev.revision_id)
    reconcile_open_job_completions(run_service.workspace_root, run_service.layout, run_id, committed_pages=recorded)


def reconcile_pending_critic_lineage(run_service: Any) -> None:
    """Backfill page_lineage/display projections when a crash followed critic_lineage PASSED."""
    if run_service.fsm.current_state not in ("STAGE4_VERIFICATION_AND_JEV", "FINALIZED_DONE"):
        return
    if not run_service.layout.path("critic_lineage").is_file():
        return
    if run_service.layout.path("page_lineage").is_file():
        return
    if run_service.stage_execution.critic.status()["state"] == "PASSED":
        record_page_lineage(run_service.workspace_root)
        project_display_artifacts(run_service.workspace_root)


def reconcile_finalized_index(run_service: Any) -> None:
    """Ensure RunIndex carries ended_at and receipt_id if a crash followed FINALIZED_DONE transition."""
    if run_service.fsm.current_state != "FINALIZED_DONE":
        return
    run_id = run_service.fsm.ensure_run_id()
    entry = RunIndex.for_layout(run_service.layout).entry(run_id)
    if entry is not None and entry.get("receipt_id") and entry.get("ended_at") is not None:
        return
    receipt = read_state_json(run_service.layout.path("completion_receipt"), "receipt")
    if isinstance(receipt, Mapping) and receipt.get("run_id") == run_id and receipt.get("receipt_id"):
        run_service.record_finalized(str(receipt["receipt_id"]))


def sync_job_attempt(run_service: Any, job: Mapping[str, Any]) -> None:
    """Keep RunService's in-memory job attempt counter at least at LeaseStore's persisted attempt."""
    run_id = run_service.fsm.ensure_run_id()
    job_id = str(job["job_id"])
    store = getattr(run_service.lease_manager, "store", None)
    lease_attempt = store.current_attempt(job_id) if store is not None else 0
    if lease_attempt > 0:
        attempts = run_service.__dict__.setdefault("_job_attempts", {})
        attempts[(run_id, job_id)] = max(int(attempts.get((run_id, job_id), 0)), lease_attempt)


def _reset_rolled_back_job_files(run_service: Any, rolled_back_keys: list[str]) -> None:
    if not rolled_back_keys:
        return
    jobs_dir = run_service.layout.path("jobs_dir")
    store = getattr(run_service.lease_manager, "store", None)
    if not jobs_dir.is_dir() or store is None:
        return
    leases = store._load()
    rolled_set = set(rolled_back_keys)
    for entry in sorted(jobs_dir.glob("*.json")):
        doc = read_state_json(entry, "job_record")
        if not isinstance(doc, Mapping) or doc.get("status") != "COMPLETED":
            continue
        idem_key = doc.get("idempotency_key")
        job_id = str(doc.get("job_id") or "")
        lease_entry = leases.get(job_id) if job_id else None
        if (
            isinstance(idem_key, str)
            and idem_key in rolled_set
            and load_receipt(run_service.workspace_root, idem_key) is None
            and isinstance(lease_entry, Mapping)
            and lease_entry.get("status") == "active"
        ):
            reverted = dict(doc)
            reverted["status"] = "LEASED"
            reverted["idempotency_key"] = None
            reverted["result_ref"] = None
            reverted.pop("result", None)
            run_service.stage_execution.write_job_file(entry.stem, reverted)


def recover_run_workspace(run_service: Any) -> None:
    """Recover pending commit journals, interrupted FSM state/events, revisions, and lineage."""
    summary = recover_journal(run_service.workspace_root)
    _reset_rolled_back_job_files(run_service, summary["rolled_back"])
    run_service.fsm.reconcile_persisted()
    reconcile_committed_revisions(run_service)
    reconcile_pending_critic_lineage(run_service)
    if run_service.layout.path("pipeline_state").is_file() and run_service.layout.path("critic_lineage").is_file():
        c_state = run_service.stage_execution.critic.status()["state"]
        if c_state == "PASSED" or (run_service.fsm.current_state != "STAGE4_VERIFICATION_AND_JEV" and bool(run_service.stage_execution.critic.attempts())):
            reconcile_open_job_completions(
                run_service.workspace_root, run_service.layout, run_service.fsm.ensure_run_id(), critic_passed=True
            )
    reconcile_finalized_index(run_service)
    reconcile_wave_baseline_after_recovery(
        run_service, journal_recovered=bool(summary["completed"] or summary["rolled_back"])
    )


def reconstruct_stage0_outcome(run_service: Any) -> dict[str, Any] | None:
    """Reconstruct Stage 0 clarification payload when Stage 0 executed before a crash prior to relay."""
    if run_service.fsm.current_state != "STAGE0_PROBING":
        return None
    plan = run_service.stage_execution.decision.next_questions()
    if not plan.questions:
        return None
    return {
        "needs_clarification": True,
        "clarification_question": plan.questions[0].to_dict(),
        "deferred_questions": plan.deferred,
    }


def recover_awaiting_interaction_step(run_service: Any, selected_harness: str | None) -> dict[str, Any] | None:
    """Finish an interrupted ask_user or Stage 0/2 request creation when stepping an awaiting state."""
    state = run_service.fsm.current_state
    interactions = run_service.leader.interactions
    run_id = run_service.fsm.ensure_run_id()
    if state == "STAGE3_WAVE_AUTHORING":
        open_conflicts = [r for r in interactions.open_requests() if r["run_id"] == run_id and str(r.get("question_id") or "").startswith("proposal_conflict:")]
        if open_conflicts:
            return {"status": "AWAITING_USER", "state": state, "harness": selected_harness, "action": ActionEnvelope(action="ASK_USER", stage="stage3", question=open_conflicts[-1]).to_dict(), "artifacts": run_service.stage_execution.artifacts_summary()}
    if state == "STAGE0_AWAITING_CLARIFICATION":
        if any(r["run_id"] == run_id for r in interactions.open_requests()):
            return None
        answered = [
            v
            for v in interactions._views().values()
            if v["run_id"] == run_id and v["status"] == "ANSWERED" and v.get("subject_kind") in ("question", "decision")
        ]
        if answered:
            req = answered[-1]
            ans = interactions.answer_of(str(req["request_id"]))
            if ans is not None:
                qid = str(req["question_id"])
                said = str(ans.get("text") or ",".join(ans.get("option_ids") or ()))
                step = run_service.stage_execution.decision.answer_question(qid, said)
                if step is not None:
                    reopened = run_service.leader.ask("stage0", step["question"])
                    return {
                        "status": step["status"],
                        "state": run_service.fsm.current_state,
                        "harness": selected_harness,
                        "action": reopened.to_dict(),
                        "artifacts": run_service.stage_execution.artifacts_summary(),
                    }
                envelope = run_service.leader.step({"question_id": qid, "answer": said})
                return {
                    "status": "STEPPED",
                    "state": run_service.fsm.current_state,
                    "harness": selected_harness,
                    "action": envelope.to_dict(),
                    "artifacts": run_service.stage_execution.artifacts_summary(),
                }
        plan = run_service.stage_execution.decision.next_questions()
        if plan.questions:
            envelope = run_service.leader.ask("stage0", plan.questions[0].to_dict())
            return {
                "status": "AWAITING_USER",
                "state": run_service.fsm.current_state,
                "harness": selected_harness,
                "action": envelope.to_dict(),
                "artifacts": run_service.stage_execution.artifacts_summary(),
            }
    if state == "STAGE2_AWAITING_TREE_APPROVAL":
        if run_service.leader.plan_approved():
            run_service.leader.step({})
            return None
        digest = interactions.current_plan_digest()
        approvals = [
            v
            for v in interactions._views().values()
            if v["run_id"] == run_id
            and v["question_id"] == "approve_tree"
            and v["status"] == "ANSWERED"
            and (digest is None or v["subject_digest"] == digest)
        ]
        if approvals:
            ans = interactions.answer_of(str(approvals[-1]["request_id"]))
            if ans is not None:
                chosen = list(ans.get("option_ids") or [])
                if chosen == ["approve"]:
                    run_service.stage_execution.stage2_planner().handle_approval_action("approve", approval_answer=ans)
                    run_service.leader.step({})
                    return None
                if chosen == ["reject"]:
                    envelope = run_service.leader.reject_plan(str(ans.get("text") or "the plan was rejected"))
                    return {
                        "status": "STEPPED",
                        "state": run_service.fsm.current_state,
                        "harness": selected_harness,
                        "action": envelope.to_dict(),
                        "artifacts": run_service.stage_execution.artifacts_summary(),
                    }
    return None


def existing_verified_receipt(job_tools: Any, verify_service: Any) -> dict[str, Any] | None:
    """Return an already-VERIFIED completion receipt for the current run after an interrupted finalize."""
    layout = job_tools.layout
    existing = read_state_json(layout.path("completion_receipt"), "receipt")
    if not isinstance(existing, Mapping):
        return None
    run_id = job_tools.fsm.ensure_run_id()
    if existing.get("run_id") != run_id or open_change(job_tools.workspace_root):
        return None
    verdict = verify_service.verify_completion_receipt()
    if verdict.get("status") != "VERIFIED":
        return None
    status_file = Path(job_tools.workspace_root) / "COMPLETION-STATUS.md"
    if not status_file.is_file():
        status_file_body = (
            f"# Architect Framework Completion Status\n\n"
            f"> **Run ID:** `{run_id}`\n"
            f"> **Status:** `FINALIZED_DONE`\n"
            f"> **Attestation Level:** `{existing.get('attestation_level')}` "
            f"(Ceiling: `{existing.get('attestation_ceiling')}`)\n"
            f"> **Timestamp:** `{existing.get('timestamp')}`\n"
            f"> **Receipt ID:** `{existing.get('receipt_id')}`\n"
            f"> **Verified Pages:** `{existing.get('verified_pages')}`\n"
        )
        atomic_write(status_file, status_file_body)
    return dict(existing)


def finalize_run_with_recovery(job_tools: Any, verify_service: Any) -> dict[str, Any]:
    """Finalize and sign receipt (reusing an already-VERIFIED receipt for the current run on crash retry)."""
    reused = existing_verified_receipt(job_tools, verify_service)
    if reused is not None:
        if job_tools.fsm.current_state != "FINALIZED_DONE":
            job_tools.fsm.transition_to("FINALIZED_DONE", "Finalize completed", expected_version=job_tools.fsm.state_version)
        job_tools.run_service.record_finalized(str(reused["receipt_id"]))
        return {
            "status": "FINALIZED",
            "receipt_id": reused["receipt_id"],
            "attestation_level": reused["attestation_level"],
            "attestation_ceiling": reused["attestation_ceiling"],
            "state": job_tools.fsm.current_state,
            "seal_signature": reused["hmac_signature"],
            "core_assurance": reused["core_assurance"],
        }
    receipt = verify_service.finalize_and_sign_receipt(job_tools.fsm.ensure_run_id())
    if job_tools.fsm.current_state != "FINALIZED_DONE":
        job_tools.fsm.transition_to("FINALIZED_DONE", "Finalize completed", expected_version=job_tools.fsm.state_version)
    job_tools.run_service.record_finalized(receipt.receipt_id)
    return {
        "status": "FINALIZED",
        "receipt_id": receipt.receipt_id,
        "attestation_level": receipt.attestation_level,
        "attestation_ceiling": receipt.attestation_ceiling,
        "state": job_tools.fsm.current_state,
        "seal_signature": receipt.hmac_signature,
        "core_assurance": receipt.core_assurance,
    }


__all__ = [
    "build_awaiting_job",
    "build_blocked_result",
    "build_job_envelope",
    "existing_verified_receipt",
    "finalize_run_with_recovery",
    "mapped_state_fields",
    "pending_fields",
    "reconcile_committed_revisions",
    "reconcile_uninitialized_run_id",
    "reconstruct_stage0_outcome",
    "recover_awaiting_interaction_step",
    "recover_run_workspace",
    "sync_job_attempt",
]
