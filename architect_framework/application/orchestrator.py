"""Ultra-Thin Stateless Relay Leader Automaton (KRN-009, KRN-010, KRN-011).

Invariants:
1. Leader relays DISPATCH, ASK_USER, and FINALIZE actions only.
2. Leader never reads source files, .aaf/, ledgers, or generated pages.
3. Leader never executes shell commands.
4. Leader holds zero stage business logic.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping

from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.dispatch_strategy import harness_descriptor, render_dispatch
from architect_framework.application.fsm.advance_table import AdvanceTable
from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.stage3_pointer_prompt import pointer_prompt_for_job, validate_pointer_prompt
from architect_framework.domain.identity import workspace_id_for
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError


# Seen by hosts on every envelope; the shape is `action_envelope` in contracts/schemas/run-surface.schema.json.
ACTION_ENVELOPE_VERSION = "aaf-action-envelope/v2"


@dataclass(frozen=True)
class ActionEnvelope:
    action: str  # DISPATCH | ASK_USER | FINALIZE | WAIT | BLOCKED
    stage: str
    job_id: str | None = None
    subagent_prompt: str | None = None
    target_agent: str | None = None
    write_scopes: list[str] | None = None
    question: Mapping[str, Any] | None = None
    receipt: Mapping[str, Any] | None = None
    details: Mapping[str, Any] | None = None
    lease: Mapping[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": ACTION_ENVELOPE_VERSION,
            "action": self.action,
            "stage": self.stage,
            "job_id": self.job_id,
            "subagent_prompt": self.subagent_prompt,
            "target_agent": self.target_agent,
            "write_scopes": self.write_scopes or [],
            "question": dict(self.question or {}),
            "receipt": dict(self.receipt or {}),
            "details": dict(self.details or {}),
            "lease": dict(self.lease or {}) or None,
        }


class UltraThinLeader:
    """Stateless Relay Automaton forwarding stage action envelopes to the host harness."""

    def __init__(
        self,
        fsm: RunFSM,
        plan_approved: Callable[[], bool] | None = None,
        harness_id: str | None = None,
    ) -> None:
        self.fsm = fsm
        self.table = AdvanceTable.from_contract(fsm.contract)
        self.prompts: Mapping[str, str] = dict(fsm.contract.get("prompts") or {})
        self.layout = layout_for(fsm.workspace_root)
        self.plan = DispatchPlan(self.layout)
        self.harness_id = harness_id
        # Set by the server that can hand a worker a lease; a job the runtime does itself never gets one.
        self.lease_factory: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None
        # Whether the plan on disk is approved is answered by the application (the person's recorded `approve` for the current
        # digest, P02-12), never by what a caller passes in. With none supplied nothing is approved.
        self.plan_approved: Callable[[], bool] = plan_approved or (lambda: False)
        self.interactions = InteractionService(fsm.workspace_root)

    def _ask_envelope(
        self, stage: str, request: Mapping[str, Any], why: list[str] | None = None
    ) -> ActionEnvelope:
        details: dict[str, Any] = {"why_asked": why} if why else {}
        harness, descriptor = harness_descriptor(self.harness_id, self.fsm.workspace_root)
        interaction = descriptor.get("interaction")
        if isinstance(interaction, Mapping) and interaction.get("mode") == "ask_tool" and interaction.get("tool_name"):
            details["how"] = dict(interaction)
            max_opts = interaction.get("max_options")
            limit = max_opts if isinstance(max_opts, int) and not isinstance(max_opts, bool) and max_opts > 0 else None
            raw_opts = [o for o in (request.get("options") or []) if isinstance(o, Mapping)]
            pages = [raw_opts[i : i + limit] for i in range(0, len(raw_opts), limit)] if (limit and raw_opts) else [raw_opts]
            questions = [
                {
                    "question": str(request.get("prompt_intent") or ""),
                    "header": str(request.get("question_id") or request.get("type") or "Question")[:12],
                    "options": [
                        {"label": str(o.get("label") or ""), "description": str(o.get("detail") or "")}
                        for o in page
                    ],
                    "multiSelect": bool(request.get("select_many", False)),
                }
                for page in pages
            ]
            details["host_call"] = {
                "harness_id": harness,
                "mode": "ask_tool",
                "tool": str(interaction["tool_name"]),
                "max_options": max_opts,
                "args": {"questions": questions},
            }
        return ActionEnvelope(action="ASK_USER", stage=stage, question=request, details=details or None)

    def ask(self, stage: str, question: Mapping[str, Any] | None) -> ActionEnvelope:
        """An ASK_USER envelope whose `question` is the interaction request the runtime raised for it (SPEC_06 S06.4 step 1)."""
        request = self.interactions.raise_for_question(
            question,
            run_id=self.fsm.ensure_run_id(),
            workspace_id=workspace_id_for(self.fsm.workspace_root),
            state_version=self.fsm.state_version,
        )
        # Why the runtime asks is shown with the request, not inside it: the request is the durable record of the question.
        why = [str(item) for item in (question or {}).get("why_asked") or []]
        return self._ask_envelope(stage, request, why=why or None)

    def _dispatch(self, state: str) -> ActionEnvelope:
        """The worker job for ``state``: ID, prompt, owner and write scope all come from contracts."""
        job = self.plan.job(self.plan.name_for_state(state))
        details: dict[str, Any] = {
            key: job[key] for key in ("task_kind", "charter", "output_schema_ref", "executed_by")
        }
        lease = self.lease_factory(job) if job["executed_by"] == "worker" and self.lease_factory else None
        if job["executed_by"] == "worker":
            harness, descriptor = harness_descriptor(self.harness_id, self.fsm.workspace_root)
            if self.lease_factory is not None:
                prompt = pointer_prompt_for_job(self.layout, job["job_id"], lease)
                dispatch_job = {
                    "job_id": job["job_id"],
                    "label": job["job_id"],
                    "prompt": prompt,
                    "target_agent": str(job.get("target_agent") or ""),
                }
                host_plan = render_dispatch(harness, descriptor, [dispatch_job])
                batches = (host_plan.args.get("args") or {}).get("batches") if isinstance(host_plan.args.get("args"), Mapping) else None
                if isinstance(host_plan.args.get("calls"), list) and host_plan.args["calls"]:
                    prompt = str(host_plan.args["calls"][0].get("prompt") or prompt)
                elif isinstance(batches, list) and batches:
                    prompt = str(batches[0].get("p") or prompt)
                details["host_call"] = host_plan.to_dict()
            else:
                prompt = validate_pointer_prompt(job["subagent_prompt"])
                details["host_call"] = render_dispatch(
                    harness,
                    descriptor,
                    [{"job_id": job["job_id"], "label": job["job_id"], "prompt": prompt}],
                ).to_dict()
        else:
            prompt = job["subagent_prompt"]
        return ActionEnvelope(
            action="DISPATCH",
            stage=job["stage"],
            job_id=job["job_id"],
            target_agent=job["target_agent"],
            subagent_prompt=prompt,
            write_scopes=job["write_scopes"],
            lease=lease,
            details=details,
        )

    def _refusal(self, current: str, out: Mapping[str, Any] | None) -> ActionEnvelope | None:
        """Terminal or blocked runs and blocked stage outputs: nothing is relayed (A2/A3/C05)."""
        if current == self.table.stop:
            raise PipelineError("ERR-RUN-STOPPED", "Run is stopped by user; progression is blocked.")
        if current == self.table.block:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", "Run is blocked awaiting human operator.")
        if current == RunFSM.RECONCILIATION_STATE:
            return ActionEnvelope(
                action="BLOCKED",
                stage="reconciliation",
                details={
                    "code": "ERR-STATE-RECONCILIATION-REQUIRED",
                    "reason": "persisted run state requires human reconciliation; no transition is made",
                },
            )
        # A2/A3/C05: the single advance authority. A stage output that reports a
        # blocked/incomplete gate can never be relayed into a state transition,
        # regardless of caller-supplied claims.
        if isinstance(out, Mapping) and (out.get("advance_allowed") is False or out.get("status") == "BLOCKED"):
            return ActionEnvelope(
                action="BLOCKED",
                stage=str(out.get("stage") or current.lower()),
                details={
                    "reason": str(out.get("blocked_reason") or "stage output did not satisfy its advancement gate"),
                    "code": str(out.get("code") or "ERR-STAGE-EVIDENCE-BLOCKED"),
                },
            )
        return None

    def _advance(self, current: str, key: str, reason: str) -> str:
        """Move to the state the ``advance`` table of the contract names for ``(current, key)``; no table entry, no move."""
        target = self.table.next_state(current, key)
        if target is None:
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"the contract has no move from {current} on {key}")
        return str(self.fsm.transition_to(target, reason, expected_version=self.fsm.state_version))

    def _hold(self, current: str, out: Mapping[str, Any] | None) -> ActionEnvelope | None:
        """A stage output that hands the run to the person: ask, and move only where the contract says so."""
        if not isinstance(out, Mapping):
            return None
        keys = self.table.keys_of(current)
        stage = self.table.stage_of(current) or current.lower()
        if out.get("needs_clarification") and "AWAITING.user" in keys:
            self._advance(current, "AWAITING.user", "Ambiguity threshold exceeded")
            return self.ask(stage, out.get("clarification_question") or {})
        if out.get("awaiting") == "user" and ("COMPLETED" in keys or "FINALIZED" in keys):
            # An open plane/rework decision is the person's to settle before advancing.
            return self.ask(stage, dict(out.get("decision_question") or {}))
        if out.get("fsm_event") == "REWORK" and "REWORK" in keys and not out.get("awaiting"):
            self._advance(current, "REWORK", "DP-07 findings reopened sections for rework")
            from architect_framework.application.stages.stage_runner import clear_stage_execution  # noqa: PLC0415

            clear_stage_execution(self.fsm.workspace_root)
            return ActionEnvelope(
                action="WAIT",
                stage="stage3",
                details={"reason": "DP-07 findings scheduled section rework", "rework": dict(out.get("rework") or {})},
            )
        return None

    def _step_blocked_selection(self, current: str, out: Mapping[str, Any] | None) -> ActionEnvelope | None:
        """Resolve an answered Stage 4 rework-exhaustion SELECTION while in BLOCKED_NEEDS_HUMAN (S03.4, S06.3)."""
        if current != self.table.block or not isinstance(out, Mapping) or "answer" not in out:
            return None
        from architect_framework.application.stages.stage4_verify import (  # noqa: PLC0415
            REWORK_EXHAUSTED_QUESTION_ID,
            resolve_rework_exhausted,
        )

        if str(out.get("question_id") or "") != REWORK_EXHAUSTED_QUESTION_ID:
            return None
        resolved = resolve_rework_exhausted(self.fsm.workspace_root, str(out["answer"]), fsm=self.fsm)
        if resolved["decision"] == "extra_round":
            return ActionEnvelope(
                action="WAIT",
                stage="stage3",
                details={
                    "decision": "extra_round",
                    "reopened_pages": list(resolved["reopened_pages"]),
                    "extra_rounds_granted": resolved["extra_rounds_granted"],
                    "remaining_extra_rounds": resolved["remaining_extra_rounds"],
                },
            )
        return ActionEnvelope(
            action="BLOCKED",
            stage="stage4",
            details={
                "decision": "stop",
                "code": resolved["code"],
                "reason": resolved["reason"],
                "recovery": resolved["recovery"],
            },
        )

    def _step_answer(self, current: str, out: Mapping[str, Any] | None) -> ActionEnvelope:
        if not (out and ("answer" in out or "answers" in out)):
            # Stepping again while the person has not answered repeats the question that is open; it never invents another.
            open_now = [r for r in self.interactions.open_requests() if r["run_id"] == self.fsm.ensure_run_id()]
            if open_now:
                stage = self.table.stage_of(current) or current.lower()
                return self._ask_envelope(stage, open_now[-1])
            return self.ask(
                self.table.stage_of(current) or current.lower(), {"type": "clarify", "prompt": self.prompts["clarify"]}
            )
        self._advance(current, "ANSWERED", "Human answer recorded")
        return self._dispatch(current)

    def _step_approval(self, current: str, out: Mapping[str, Any] | None) -> ActionEnvelope:
        if not self.plan_approved():
            current_digest = self.interactions.current_plan_digest()
            open_now = [
                r
                for r in self.interactions.open_requests()
                if r["run_id"] == self.fsm.ensure_run_id()
                and r["question_id"] == "approve_tree"
                and (current_digest is None or r["subject_digest"] == current_digest)
            ]
            if open_now:
                stage = self.table.stage_of(current) or current.lower()
                return self._ask_envelope(stage, open_now[-1])
            return self.ask(
                self.table.stage_of(current) or current.lower(),
                {"type": "approve_tree", "prompt": self.prompts["approve_tree"], "reason": self.prompts["approve_tree_reason"]},
            )
        self._advance(current, "APPROVED", "The person approved the current plan digest")
        return self._dispatch(current)

    def _step_complete(self, current: str) -> ActionEnvelope:
        if current == "STAGE3_WAVE_AUTHORING":
            open_conflicts = [
                r
                for r in self.interactions.open_requests()
                if r["run_id"] == self.fsm.ensure_run_id()
                and str(r.get("question_id") or "").startswith("proposal_conflict:")
            ]
            if open_conflicts:
                return self._ask_envelope("stage3", open_conflicts[-1])
        target = self._advance(current, "COMPLETED", f"{current} completed")
        if "APPROVED" in self.table.keys_of(target):
            # The next state is a gate only a person can open: ask for it instead of handing a worker a job.
            return self.ask(
                self.table.stage_of(target) or target.lower(),
                {"type": "approve_tree", "prompt": self.prompts["approve_tree"]},
            )
        return self._dispatch(current)

    def _step_final(self, current: str) -> ActionEnvelope:
        if "FINALIZED" in self.table.keys_of(current):
            # Stage 4 is only a request to run the authoritative verifier. The relay
            # must never infer a passing gate or advance the FSM on an action string.
            # The MCP/application finalize boundary creates and verifies the signed
            # completion receipt before it performs the move the contract names for FINALIZED.
            return ActionEnvelope(
                action="FINALIZE",
                stage=self.table.stage_of(current) or current.lower(),
                receipt={
                    "status": "PENDING_VERIFICATION",
                    "authority": "Stage4VerificationService",
                    "required": "live_dag_pass_and_signed_completion_receipt",
                },
            )
        if current in self.table.targets_of("FINALIZED"):
            return ActionEnvelope(action="FINALIZE", stage="stage4", receipt={"status": "ALREADY_FINALIZED"})
        return ActionEnvelope(
            action="BLOCKED",
            stage="blocked",
            details={"code": "ERR-STAGE-PRECONDITION-FAILED", "reason": f"Run in blocked state: {current}"},
        )

    def reject_plan(
        self,
        reason: str,
        *,
        plan_digest: str | None = None,
        request_id: str | None = None,
    ) -> ActionEnvelope:
        """The person rejected the plan (event REJECTED): back to proposing it. The run waits for the next step to plan again."""
        current = self.fsm.current_state
        resolved_digest = plan_digest
        resolved_request_id = request_id
        if resolved_digest is None or resolved_request_id is None:
            rejections = self.interactions.plan_rejections()
            latest = rejections[-1] if rejections else None
            if resolved_request_id is None and latest is not None:
                resolved_request_id = str(latest["request_id"])
            if resolved_digest is None:
                resolved_digest = str(latest["rejected_digest"]) if latest is not None else self.interactions.current_plan_digest()
        self.fsm.apply_event(
            "REJECTED",
            f"The person rejected the plan: {reason[:200]}",
            expected_version=self.fsm.state_version,
            actor="user",
            plan_digest=resolved_digest,
            request_id=resolved_request_id,
        )
        from architect_framework.application.stages.stage_runner import clear_stage_execution  # noqa: PLC0415

        clear_stage_execution(self.fsm.workspace_root)
        return ActionEnvelope(
            action="WAIT",
            stage=self.table.stage_of(current) or current.lower(),
            details={"reason": "the plan was rejected; call architect_run_step to plan again", "rejection": reason[:400]},
        )

    def step(self, stage_service_output: Mapping[str, Any] | None = None) -> ActionEnvelope:
        current = self.fsm.current_state
        selected = self._step_blocked_selection(current, stage_service_output)
        if selected is not None:
            return selected
        refused = self._refusal(current, stage_service_output)
        if refused is not None:
            return refused
        held = self._hold(current, stage_service_output)
        if held is not None:
            return held
        keys = self.table.keys_of(current)
        if "APPROVED" in keys:
            return self._step_approval(current, stage_service_output)
        if "ANSWERED" in keys:
            return self._step_answer(current, stage_service_output)
        if "COMPLETED" in keys:
            return self._step_complete(current)
        return self._step_final(current)


__all__ = ["ACTION_ENVELOPE_VERSION", "ActionEnvelope", "UltraThinLeader"]
