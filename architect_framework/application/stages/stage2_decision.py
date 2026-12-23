"""Stage 2 wiring of the decision ladder for DP-05, the activation of the planes (task M3-04).

A plane is a selected domain frame. When Stage 0 settled the skills with a verified decision, every plane is active
by that rule. When it did not, the planes are not guessed: the ladder (D-17) asks a reviewer job, then the person, and
the plan keeps those planes out and stays blocked for approval until the decision is made.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy, Outcome, resolve_rail_a
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.prompt_isolation import isolate_rail_a_subject
from architect_framework.application.stages.stage0_clarification import Stage0Clarification
from architect_framework.application.stages.stage2_class_decision import (
    Stage2ClassDecision,
    apply_user_slot_class_decisions,
)
from architect_framework.application.stages.stage2_derived_plan import build_derived_frames, domain_wave_for
from architect_framework.application.stages.stage2_form_class import (
    DP_CLASS_ID,
    DP_FORM_ID,
    QUESTION_CLASS_PREFIX,
    Stage2FormDecision,
)
from architect_framework.domain.errors import TamperError
from architect_framework.domain.ports.contract_port import default_stage_owner

DP_ID = "DP-05"
QUESTION_ID = f"{DP_ID}-CLARIFICATION"
DP_TASK_ID = "DP-TASK"
QUESTION_TASK_ID = f"{DP_TASK_ID}-CLARIFICATION"
TASK_FILE = "tasks/decision.review/task.yml"
VERDICT_SCHEMA = "schemas/jev_verdict_contract.schema.json"
ACTIVATE = "activate_plane"
OMIT = "omit_plane"


class Stage2Decision:
    def __init__(
        self,
        workspace_root: Path,
        aaf_dir: Path,
        *,
        contracts_repo: Any,
        reviewer_rail: bool,
        jev_gateway: Any = None,
        form_reviewer_rail: bool = False,
        eval_dir: Path | None = None,
    ) -> None:
        self.workspace_root = workspace_root
        self.aaf_dir = aaf_dir
        self.contracts_repo = contracts_repo
        self.reviewer_rail = reviewer_rail
        self.jev_gateway = jev_gateway
        self.eval_dir = eval_dir
        self.task_decision = Stage2TaskDecision(
            workspace_root, aaf_dir, contracts_repo=contracts_repo, reviewer_rail=reviewer_rail, jev_gateway=jev_gateway, eval_dir=eval_dir
        )
        self.class_decision = Stage2ClassDecision(
            workspace_root, aaf_dir, contracts_repo=contracts_repo, reviewer_rail=reviewer_rail, jev_gateway=jev_gateway, eval_dir=eval_dir
        )
        self.form_decision = Stage2FormDecision(
            workspace_root, aaf_dir, contracts_repo=contracts_repo, reviewer_rail=form_reviewer_rail, jev_gateway=jev_gateway, eval_dir=eval_dir
        )

    def contract(self) -> Mapping[str, Any]:
        return self.contracts_repo.load_file(f"dp/{DP_ID}.yml")

    def ladder(self) -> DecisionLadder:
        dp = self.contract()
        policy = DecisionPolicy(
            DP_ID,
            contract_hash=str(dp["contract_hash"]),
            min_confidence=float(dp["min_confidence"]),
            author_agent=default_stage_owner("stage2_tree_solving"),
        )
        return DecisionLadder(
            self.aaf_dir / "decisions",
            policy,
            reviewer_rail=self.reviewer_rail,
            validate_verdict=lambda payload: list(self.contracts_repo.violations_against(VERDICT_SCHEMA, payload)),
        )

    def candidates(self) -> list[dict[str, Any]]:
        options = {str(o["key"]): str(o.get("description") or o["key"]) for o in self.contract().get("options") or []}
        return [
            {"key": key, "label": options.get(key, key), "score": None, "matched_signals": []}
            for key in (ACTIVATE, OMIT)
        ]

    @staticmethod
    def unsettled(passport: Mapping[str, Any] | None, planes: Sequence[str]) -> list[str]:
        """The planes no verified Stage 0 decision stands behind."""
        decision = (passport or {}).get("decision") or {}
        return [] if decision.get("verified") is True else sorted(set(planes))

    def resolve(self, passport: Mapping[str, Any] | None, planes: Sequence[str]) -> dict[str, Any] | None:
        """The state of DP-05 for ``planes``, or ``None`` when a verified rule already settles them."""
        open_planes = self.unsettled(passport, planes)
        if not open_planes:
            return None
        subject = hashlib.sha256(
            json.dumps([open_planes, (passport or {}).get("catalog")], sort_keys=True).encode("utf-8")
        ).hexdigest()
        cands = self.candidates()
        dp = self.contract()
        evidence: list[dict[str, Any]] = [{"planes": open_planes}]
        rejections = self.rejection_clarifications()
        if rejections:
            evidence.append({"plan_rejection_clarifications": rejections})
        verified, fallback = resolve_rail_a(
            self.workspace_root,
            DP_ID,
            isolate_rail_a_subject(DP_ID, {"planes": open_planes}),
            min_confidence=float(dp["min_confidence"]),
            pass_choice=ACTIVATE,
            valid_choices=[c["key"] for c in cands],
            evidence=evidence,
            jev_gateway=self.jev_gateway,
            eval_dir=self.eval_dir,
        )
        outcome = self.ladder().resolve(
            subject, cands, verified=verified, rail_fallback_reason=fallback, evidence=evidence
        )
        return self.state(outcome, open_planes)

    def rejection_clarifications(self) -> list[dict[str, Any]]:
        """Return recorded APPROVAL reject answers as CLARIFICATION items for Stage 2 (SPEC_03 S03.2)."""
        return InteractionService(self.workspace_root).plan_rejections()

    def record_rejection_clarifications(self) -> list[dict[str, Any]]:
        """Persist any unrecorded APPROVAL reject reasons as CLARIFICATION answers in clarifications.jsonl."""
        rejections = self.rejection_clarifications()
        if not rejections:
            return []
        clarification = Stage0Clarification(self.workspace_root, self.contracts_repo)
        recorded_ids = {
            str(row["value"].get("request_id"))
            for row in clarification.records()
            if row.get("record") == "answer"
            and row.get("question_id") == "approve_tree"
            and isinstance(row.get("value"), Mapping)
            and row["value"].get("request_id")
        }
        for rej in rejections:
            req_id = str(rej["request_id"])
            if req_id in recorded_ids:
                continue
            clarification.record_answer(
                str(rej["question_id"]),
                str(rej["reason"]),
                str(rej["rejected_digest"]),
                value={
                    "kind": "plan_rejection",
                    "request_id": req_id,
                    "rejected_digest": str(rej["rejected_digest"]),
                    "reason": str(rej["reason"]),
                },
            )
            recorded_ids.add(req_id)
        return rejections

    def rejection_assumptions(self) -> list[dict[str, Any]]:
        """Build provenance-carrying assumption records from APPROVAL reject clarifications."""
        assumptions: list[dict[str, Any]] = []
        for idx, rej in enumerate(self.rejection_clarifications(), start=1):
            req_id = str(rej["request_id"])
            digest = str(rej["rejected_digest"])
            reason = str(rej["reason"])
            assumptions.append(
                {
                    "id": f"ASM-REJECT-{idx:03d}",
                    "unknown_id": f"PLAN-REJECTION-{req_id}",
                    "request_id": req_id,
                    "rejected_digest": digest,
                    "summary": (
                        f"Plan {digest[:12]} rejected by person: {reason}"
                        if digest
                        else f"Plan rejected by person: {reason}"
                    ),
                    "value": reason,
                    "recorded_by": "person",
                    "reason": reason,
                    "provenance": {
                        "request_id": req_id,
                        "question_id": str(rej["question_id"]),
                        "subject_sha256": digest,
                        "recorded_by": "person",
                        "answer_type": "CLARIFICATION",
                    },
                }
            )
        return assumptions

    def apply_rejection_context(
        self, plan_inputs: dict[str, Any], assumptions: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Record rejection clarifications and inject them into Stage 2 plan inputs and assumptions."""
        rejections = self.record_rejection_clarifications()
        if not rejections:
            return []
        plan_inputs["clarifications"] = [
            {
                "request_id": str(rej["request_id"]),
                "rejected_digest": str(rej["rejected_digest"]),
                "reason": str(rej["reason"]),
            }
            for rej in rejections
        ]
        existing = {str(a.get("unknown_id") or "") for a in assumptions if isinstance(a, Mapping)}
        for asm in self.rejection_assumptions():
            if asm["unknown_id"] not in existing:
                assumptions.append(asm)
                existing.add(asm["unknown_id"])
        return rejections

    def state(self, outcome: Outcome, planes: Sequence[str] = ()) -> dict[str, Any]:
        if outcome.dp_id == DP_TASK_ID:
            return self.task_decision.state(outcome)
        state: dict[str, Any] = {
            "dp_id": DP_ID,
            "status": outcome.status,
            "planes": list(planes),
            "choice": outcome.choice,
            "rail": outcome.rail,
            "decision_source": outcome.decision_source,
            "rail_fallback_reason": outcome.rail_fallback_reason,
            "reasons": list(outcome.reasons),
        }
        if outcome.status == "NEEDS_HUMAN":
            state["question"] = outcome.question
        elif outcome.status == "NEEDS_REVIEWER":
            state["job"] = self.reviewer_job(outcome, planes)
        return state

    def reviewer_job(self, outcome: Outcome, planes: Sequence[str]) -> dict[str, Any]:
        task = self.contracts_repo.load_file(TASK_FILE)
        prompt = (Path(self.contracts_repo.root) / str(task["prompt_ref"])).read_text(encoding="utf-8")
        job_file = self.aaf_dir / "jobs" / (str(outcome.job_id).replace(":", "_") + ".json")
        dp = self.contract()
        return {
            "job_id": outcome.job_id,
            "stage": "stage2",
            "target_agent": default_stage_owner("stage4_verification"),
            "prompt": prompt,
            "output_schema": task["output_schema_ref"],
            "write_scopes": [job_file.relative_to(self.workspace_root).as_posix()],
            "input": {
                "dp_id": DP_ID,
                "contract_hash": dp["contract_hash"],
                "min_confidence": dp["min_confidence"],
                "candidates": outcome.candidates,
                "planes": list(planes),
            },
        }

    def reviewer_ladder_for_job(self, job_id: str) -> DecisionLadder | None:
        if job_id == f"decide:{DP_ID}":
            return self.ladder()
        return self.class_decision.ladder_for_job(job_id) or self.form_decision.ladder_for_job(job_id)

    def accept_verdict(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> Outcome | dict[str, Any]:
        if self.class_decision.ladder_for_job(job_id) is not None:
            return self.class_decision.accept_verdict(job_id, agent_id, payload)
        if self.form_decision.ladder_for_job(job_id) is not None:
            return self.form_decision.accept_verdict(job_id, agent_id, payload)
        return self.ladder().accept_verdict(job_id, agent_id, payload)

    def accept_human(self, answer: str | Sequence[str], *, question_id: str = "") -> Outcome | dict[str, Any]:
        if question_id.startswith(f"{QUESTION_CLASS_PREFIX}:") or question_id == QUESTION_CLASS_PREFIX:
            return self.class_decision.accept_human(answer, question_id=question_id)
        if question_id == QUESTION_TASK_ID:
            return self.task_decision.accept_human(answer)
        if question_id == QUESTION_ID:
            return self.ladder().accept_human(answer)
        if self.class_decision.has_open_question():
            return self.class_decision.accept_human(answer)
        if self.task_decision.has_open_question():
            return self.task_decision.accept_human(answer)
        return self.ladder().accept_human(answer)

    def resolve_user_slot_classes(
        self,
        solved: Any,
        inputs: Any,
        frames: Mapping[str, Mapping[str, Any]],
        ledger_modules: Mapping[str, Mapping[str, Any]] | None,
        *,
        bundled_root: str = "",
    ) -> tuple[list[dict[str, Any]], dict[str, Mapping[str, Any]]]:
        """Run DP-CLASS on selected user leaves' classless slots before clause allocation (S21.3)."""
        derived_frames = build_derived_frames(inputs)
        merged_frames = {
            sid: {**derived_frames.get(sid, {}), **frames.get(sid, {})}
            for sid in set(derived_frames) | set(frames)
        }
        domain_wave = domain_wave_for(inputs.skeleton)
        class_decisions, slot_index = apply_user_slot_class_decisions(
            self.class_decision,
            solved,
            merged_frames,
            inputs.selected_skills,
            inputs.contexts,
            ledger_modules,
            bundled_root=bundled_root,
            domain_wave=domain_wave,
        )
        return [d for d in class_decisions if d.get("status") != "DECIDED"], slot_index

    def resolve_node_forms(
        self,
        solved: Any,
        inputs: Any,
        ledger_modules: Mapping[str, Mapping[str, Any]] | None,
        *,
        slot_index: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Run DP-FORM on multi-form planned pages before APPROVAL (S21.3)."""
        rejections = self.rejection_clarifications()
        updated_nodes, form_assumptions, open_form_decisions = self.form_decision.resolve_plan_nodes(
            solved.nodes,
            ledger_modules=ledger_modules,
            level=inputs.level,
            rejections=rejections,
            slot_index=slot_index,
        )
        solved.nodes = updated_nodes
        return open_form_decisions, form_assumptions


class Stage2TaskDecision:
    def __init__(
        self,
        workspace_root: Path,
        aaf_dir: Path,
        *,
        contracts_repo: Any,
        reviewer_rail: bool = False,
        jev_gateway: Any = None,
        eval_dir: Path | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root)
        self.aaf_dir = Path(aaf_dir)
        self.contracts_repo = contracts_repo
        self.reviewer_rail = reviewer_rail
        self.jev_gateway = jev_gateway
        self.eval_dir = eval_dir

    def contract(self) -> Mapping[str, Any]:
        return self.contracts_repo.load_file("dp/DP-TASK.yml")

    def ladder(self) -> DecisionLadder:
        dp = self.contract()
        policy = DecisionPolicy(
            DP_TASK_ID,
            contract_hash=str(dp["contract_hash"]),
            min_confidence=float(dp["min_confidence"]),
            author_agent=default_stage_owner("stage2_tree_solving"),
        )
        return DecisionLadder(
            self.aaf_dir / "decisions",
            policy,
            reviewer_rail=self.reviewer_rail,
            validate_verdict=lambda payload: list(self.contracts_repo.violations_against(VERDICT_SCHEMA, payload)),
        )

    def resolve(
        self,
        subject: str,
        candidates: Sequence[Mapping[str, Any]],
        verified: Mapping[str, Any] | None = None,
        rail_fallback_reason: str | None = None,
        evidence: Sequence[Any] | None = None,
    ) -> Outcome:
        cands = list(candidates)
        fallback = rail_fallback_reason
        if verified is None and cands:
            dp = self.contract()
            verified, rail_fb = resolve_rail_a(
                self.workspace_root,
                DP_TASK_ID,
                isolate_rail_a_subject(DP_TASK_ID, {"candidates": list(cands)}),
                min_confidence=float(dp["min_confidence"]),
                pass_choice="",
                valid_choices=[str(c.get("key") or c.get("skill_id") or "") for c in cands],
                evidence=list(evidence) if evidence is not None else [],
                jev_gateway=self.jev_gateway,
                has_ranked_candidate=False,
                eval_dir=self.eval_dir,
            )
            fallback = rail_fb or fallback
        return self.ladder().resolve(subject, cands, verified=verified, rail_fallback_reason=fallback, evidence=evidence)

    def state(self, outcome: Outcome) -> dict[str, Any]:
        state: dict[str, Any] = {
            "dp_id": DP_TASK_ID,
            "status": outcome.status,
            "choice": outcome.choice,
            "rail": outcome.rail,
            "decision_source": outcome.decision_source,
            "rail_fallback_reason": outcome.rail_fallback_reason,
            "reasons": list(outcome.reasons),
        }
        if outcome.status == "NEEDS_HUMAN":
            state["question"] = outcome.question
        return state

    def accept_human(self, answer: str | Sequence[str]) -> Outcome:
        return self.ladder().accept_human(answer)

    def has_open_question(self) -> bool:
        return self.ladder().open_question() is not None


def stage2_needs_replan(layout: Any, record: Mapping[str, Any]) -> bool:
    """Return True when a REJECTED transition happened after the last completed Stage 2 run (S02.4, S03.2)."""
    events_path = layout.path("events")
    if not events_path.is_file():
        return False
    run_id = record.get("run_id")
    needs_replan = False
    for lineno, raw in enumerate(events_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except ValueError as exc:
            raise TamperError("ERR-STATE-TAMPERED", f"Corrupt journal line {lineno} in {events_path}: {exc}") from exc
        if not isinstance(row, Mapping):
            raise TamperError("ERR-STATE-TAMPERED", f"Non-object journal line {lineno} in {events_path}")
        if run_id is not None and row.get("run_id") != run_id:
            continue
        ev = row.get("event")
        if (
            ev == "stage_ended"
            and row.get("stage") == "stage2"
            and row.get("outcome") != "AWAITING"
            and row.get("fsm_state") == "STAGE2_TREE_PROPOSED"
        ):
            needs_replan = False
        elif ev == "state_transition" and (
            row.get("fsm_event") == "REJECTED"
            or (row.get("from") == "STAGE2_AWAITING_TREE_APPROVAL" and row.get("to") == "STAGE2_TREE_PROPOSED")
        ):
            needs_replan = True
    return needs_replan


__all__ = [
    "ACTIVATE",
    "DP_CLASS_ID",
    "DP_FORM_ID",
    "DP_ID",
    "DP_TASK_ID",
    "OMIT",
    "QUESTION_CLASS_PREFIX",
    "QUESTION_ID",
    "QUESTION_TASK_ID",
    "Stage2ClassDecision",
    "Stage2Decision",
    "Stage2FormDecision",
    "Stage2TaskDecision",
    "stage2_needs_replan",
]
