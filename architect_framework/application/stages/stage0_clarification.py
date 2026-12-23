"""Clarification loop of Stage 0: which questions the person still owes, and what was answered (task M2-04, K4).

Questions come from the largest ambiguities: the skill choice (DP-01, only while undecided) and the list of
bounded contexts (when a candidate needs confirmation or none was found). They are ordered by ambiguity and
capped by ``clarification_policy.max_questions`` in ``contracts/dp/DP-01.yml``; the rest are listed as
``deferred``. Every question and answer is appended to the clarification log with the hash of the subject it was
about. An answer to an unchanged subject is replayed and never asked again; an answer to a changed subject stays
in the log, is marked ``stale``, and the question is asked again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from architect_framework.application import document_language as _doc_lang
from architect_framework.application import ports as app_ports
from architect_framework.application.interaction_helpers import stable_question_id
from architect_framework.application.stages.stage0_clarification_requests import (
    collect_dependents,
    re_derive_dependent_passport_fields,
    write_re_derived_passport,
)
from architect_framework.application.stages.stage0_contexts import ContextCandidate, derive_contexts
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage2_solver import LEVELS
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.identity import workspace_id_for

_LOG = logging.getLogger(__name__)
SKILL_QUESTION_ID = "DP-01-CLARIFICATION"
CONTEXTS_QUESTION_ID = "contexts"
DEPTH_QUESTION_ID = "depth"
DEPTH_PROMPT = "How deep should the documents go?"
NONE_WORDS = frozenset({"none", "no", "-"})
EVIDENCE_SHOWN = 3


@dataclass(frozen=True)
class Question:
    id: str
    kind: str
    prompt: str
    options: list[dict[str, Any]] | None
    why_asked: list[str]
    ambiguity: int
    decision_point: str | None = None
    depends_on: tuple[str, ...] = ()
    subject_kind: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": self.id,
            "decision_point": self.decision_point,
            "id": self.id,
            "kind": self.kind,
            "prompt": self.prompt,
            "options": self.options,
            "why_asked": list(self.why_asked),
            "ambiguity": self.ambiguity,
        }
        if self.depends_on:
            payload["depends_on"] = list(self.depends_on)
        if self.subject_kind is not None:
            payload["subject_kind"] = self.subject_kind
        return payload


@dataclass
class QuestionPlan:
    questions: list[Question] = field(default_factory=list)
    deferred: list[dict[str, Any]] = field(default_factory=list)


def order_and_cap(questions: Sequence[Question], max_questions: int) -> QuestionPlan:
    """Largest ambiguity first (stable on ties); questions beyond the cap are deferred with a reason."""
    ordered = sorted(questions, key=lambda q: -q.ambiguity)
    reason = f"beyond clarification_policy.max_questions={max_questions}; asked only if a later run still needs it"
    return QuestionPlan(
        ordered[:max_questions],
        [{"id": q.id, "kind": q.kind, "ambiguity": q.ambiguity, "reason": reason} for q in ordered[max_questions:]],
    )


def skill_question(raw: Mapping[str, Any]) -> Question:
    """The DP-01 question from the decision ladder, in the common shape."""
    options = [dict(o) for o in raw.get("options") or []]
    return Question(
        SKILL_QUESTION_ID,
        "skill",
        str(raw.get("prompt") or ""),
        options,
        list(raw.get("why_asked") or []),
        len(options),
        raw.get("decision_point"),
    )


def _anchors(cand: ContextCandidate) -> str:
    places = ", ".join(f"{e.path}:{e.line}" for e in cand.evidence[:EVIDENCE_SHOWN])
    kinds = sorted({e.kind for e in cand.evidence})
    return f"{cand.name}: seen only as {', '.join(kinds)} ({places})"


def contexts_question(cands: Sequence[ContextCandidate]) -> Question | None:
    unconfirmed = [c for c in cands if c.needs_confirmation]
    if cands and not unconfirmed:
        return None
    why = [_anchors(c) for c in unconfirmed] or ["no bounded context was found in the sources; name them"]
    listed = ", ".join(c.name for c in cands) or "none found"
    return Question(
        CONTEXTS_QUESTION_ID,
        "contexts",
        f"Confirm or edit the bounded contexts (candidates: {listed}). Answer with comma-separated names, or 'none'.",
        None,
        why,
        max(len(unconfirmed), 1),
    )


def unknown_question(unknown: Mapping[str, Any]) -> Question:
    """Turn an unresolved load-bearing unknown into a CLARIFICATION question (options=None)."""
    why = [str(unknown.get("reason") or "missing load-bearing fact")]
    searched = list(unknown.get("searched") or [])
    if searched:
        why.append(f"searched: {', '.join(str(p) for p in searched[:5])}")
    return Question(
        str(unknown["id"]),
        "unknown",
        str(unknown.get("question") or f"Clarify {unknown.get('subject') or unknown['id']}."),
        None,
        why,
        2,
    )


def depth_question(level_counts: Mapping[str, Mapping[str, Any]]) -> Question:
    """One-time Stage 0 depth SELECTION with dry-solve page and job counts per level (SPEC_03 S03.0)."""
    from architect_framework.application.read_models.plan_summary import format_depth_detail

    options = [
        {
            "option_id": level, "key": level, "label": level.title(),
            "detail": format_depth_detail(int(level_counts[level]["pages"]), int(level_counts[level]["jobs"])),
        }
        for level in LEVELS if level in level_counts
    ]
    return Question(
        DEPTH_QUESTION_ID, "depth", DEPTH_PROMPT, options,
        ["No document depth profile was given at start; choose how deep the documents should go."],
        max(len(options), 1), subject_kind="decision",
    )


class Stage0Clarification:
    def __init__(self, workspace_root: Path | str, contracts_repo: Any | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.path = layout_for(self.workspace_root).path("clarifications")

    def max_questions(self) -> int:
        policy = self.contracts_repo.load_file("dp/DP-01.yml").get("clarification_policy") or {}
        return int(policy["max_questions"])

    # -- the context candidates and their subject hash ---------------------------------------
    def derive(self) -> list[ContextCandidate]:
        inventory = layout_for(self.workspace_root).path("source_inventory")
        try:
            files = json.loads(inventory.read_text(encoding="utf-8")).get("files") or []
        except (OSError, ValueError, AttributeError):
            files = []
        rels = [str(f["rel_path"]) for f in files if isinstance(f, dict) and f.get("rel_path")]
        facts = FactExtractor(self.workspace_root, self.contracts_repo).extract(rels)
        return derive_contexts(facts, self.contracts_repo)

    @staticmethod
    def contexts_subject(cands: Sequence[ContextCandidate]) -> str:
        rows = [(c.name, c.needs_confirmation, [(e.fact_id, e.path, e.line) for e in c.evidence]) for c in cands]
        return hashlib.sha256(json.dumps(rows, sort_keys=True).encode("utf-8")).hexdigest()

    # -- the log -----------------------------------------------------------------------------
    def records(self) -> list[dict[str, Any]]:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []
        rows: list[dict[str, Any]] = []
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                _LOG.warning("clarification log %s has an unreadable line; it is ignored", self.path)
                continue
            if isinstance(row, dict):
                rows.append(row)
        return rows

    def _append(self, row: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stamped = {**row, "recorded_at": datetime.now(timezone.utc).isoformat()}
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(stamped, ensure_ascii=False) + "\n")

    def _live_answers(self, question_id: str) -> list[dict[str, Any]]:
        rows = self.records()
        stale = {r.get("stale_answer_seq") for r in rows if r.get("record") == "stale"}
        return [
            {**r, "seq": i}
            for i, r in enumerate(rows)
            if r.get("record") == "answer" and r.get("question_id") == question_id and i not in stale
        ]

    def answer_for(self, question_id: str, subject: str) -> dict[str, Any] | None:
        """The latest answer to ``question_id`` that was given for this exact subject, if any."""
        live = [r for r in self._live_answers(question_id) if r.get("subject_sha256") == subject]
        return live[-1] if live else None

    def sync_subject(self, question_id: str, subject: str) -> None:
        """Mark answers given for another subject stale (once); they stay in the log."""
        for row in self._live_answers(question_id):
            if row.get("subject_sha256") != subject:
                self._append(
                    {
                        "record": "stale",
                        "question_id": question_id,
                        "stale_answer_seq": row["seq"],
                        "subject_sha256": row.get("subject_sha256"),
                        "current_subject_sha256": subject,
                    }
                )

    def record_question(self, question: Question, subject: str) -> None:
        rows = self.records()
        answered_at = max(
            (i for i, r in enumerate(rows) if r.get("record") == "answer" and r.get("question_id") == question.id),
            default=-1,
        )
        open_ask = any(
            r.get("record") == "question" and r.get("question_id") == question.id and r.get("subject_sha256") == subject
            for r in rows[answered_at + 1 :]
        )
        if not open_ask:
            self._append(
                {"record": "question", "question_id": question.id, "subject_sha256": subject, **question.to_dict()}
            )

    def record_answer(
        self,
        question_id: str,
        answer: str,
        subject: str,
        value: Any = None,
        *,
        depends_on: Sequence[str] = (),
    ) -> None:
        row: dict[str, Any] = {
            "record": "answer",
            "question_id": question_id,
            "answer": answer,
            "value": value,
            "subject_sha256": subject,
        }
        if depends_on:
            row["depends_on"] = list(depends_on)
        self._append(row)

    @staticmethod
    def unknown_subject(unknown: Mapping[str, Any]) -> str:
        payload = [unknown.get("id"), unknown.get("subject"), unknown.get("reason"), unknown.get("searched") or []]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    @staticmethod
    def depth_subject(passport: Mapping[str, Any], contexts: Sequence[str]) -> str:
        skills = [str(s.get("skill_id") or "") for s in passport.get("skills") or [] if isinstance(s, Mapping)]
        payload = [passport.get("primary"), skills, passport.get("source_snapshot_sha256"), sorted(contexts)]
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    def answer_depth(self, answer: str, subject: str) -> str | None:
        val = answer.strip().lower()
        if val not in LEVELS:
            return None
        self.record_answer(DEPTH_QUESTION_ID, val, subject, value=val)
        return val

    def chosen_depth(self) -> str | None:
        live = self._live_answers(DEPTH_QUESTION_ID)
        return str(live[-1]["value"]) if live and live[-1].get("value") else None

    # -- the plan ----------------------------------------------------------------------------
    def pending(
        self,
        skill: Mapping[str, Any] | None,
        *,
        candidates: Sequence[ContextCandidate] | None = None,
        skill_subject: str = "",
        unknowns: Sequence[Mapping[str, Any]] | None = None,
        depth_provider: Callable[[], tuple[Mapping[str, Mapping[str, Any]], str] | None] | None = None,
    ) -> QuestionPlan:
        """The questions Stage 0 still needs answered, ordered and capped. ``skill`` is the open DP-01 question."""
        cands = self.derive() if candidates is None else list(candidates)
        subject = self.contexts_subject(cands)
        self.sync_subject(CONTEXTS_QUESTION_ID, subject)
        wanted: list[Question] = []
        unknown_subjects: dict[str, str] = {}
        if skill is not None:
            self.sync_subject(SKILL_QUESTION_ID, skill_subject)
            wanted.append(skill_question(skill))
        ctx = contexts_question(cands)
        if ctx is not None and self.answer_for(CONTEXTS_QUESTION_ID, subject) is None:
            wanted.append(ctx)
        for item in unknowns or ():
            uid = str(item.get("id") or "")
            if not uid or not item.get("load_bearing", True) or item.get("resolved") or uid in ("UNK-DP01-PRIMARY", "UNK-STAGE0-CONTEXTS"):
                continue
            u_subj = self.unknown_subject(item)
            self.sync_subject(uid, u_subj)
            if self.answer_for(uid, u_subj) is None:
                unknown_subjects[uid] = u_subj
                wanted.append(unknown_question(item))
        depth_subject = ""
        if not wanted and depth_provider is not None:
            provided = depth_provider()
            if provided is not None:
                depth_counts, depth_subject = provided
                wanted.append(depth_question(depth_counts))
        lang_subj = _doc_lang.append_pending_language(self, wanted, Question, skill=skill)
        plan = order_and_cap(wanted, self.max_questions())
        for q in plan.questions:
            self.record_question(q, _doc_lang.subject_for_question(q, contexts_subject=subject, depth_subject=depth_subject, lang_subject=lang_subj, unknown_subjects=unknown_subjects, skill_subject=skill_subject))
        return plan

    def answer_document_language(self, answer: str, *, custom: bool = False) -> tuple[str | None, list[str]]:
        return _doc_lang.record_language_answer(self, answer, custom=custom)

    @staticmethod
    def parse_names(answer: str) -> list[str] | None:
        """Normalised context names from a comma-separated answer; ``[]`` for 'none'; None when nothing is named."""
        if answer.strip().lower() in NONE_WORDS:
            return []
        names = [re.sub(r"[^a-z0-9]+", "-", part.lower()).strip("-") for part in answer.split(",")]
        unique = list(dict.fromkeys(n for n in names if n))
        return unique or None

    def answer_contexts(self, answer: str) -> list[str] | None:
        names = self.parse_names(answer)
        if names is not None:
            self.record_answer(CONTEXTS_QUESTION_ID, answer, self.contexts_subject(self.derive()), value=names)
        return names

    # -- what Stage 1 and Stage 2 may use ----------------------------------------------------
    def confirmed_contexts(self) -> list[str] | None:
        live = self._live_answers(CONTEXTS_QUESTION_ID)
        return list(live[-1]["value"]) if live else None

    def usable_contexts(self, candidates: Sequence[ContextCandidate] | None = None) -> list[str]:
        """The confirmed list first; else the derived candidates that need no confirmation."""
        confirmed = self.confirmed_contexts()
        if confirmed is not None:
            return confirmed
        cands = self.derive() if candidates is None else candidates
        return sorted(c.name for c in cands if not c.needs_confirmation)

    # -- request conversion, dependency invalidation, and partial passport re-derivation ------
    def to_clarification_requests(
        self,
        run_id: str,
        *,
        questions: Sequence[Question] | None = None,
        plan: QuestionPlan | None = None,
        interaction_service: Any | None = None,
        workspace_id: str = "",
        state_version: int = 0,
    ) -> dict[str, Any]:
        """Convert Stage 0 questions into capped CLARIFICATION/SELECTION requests with stable question_id."""
        if plan is None:
            plan = order_and_cap(questions, self.max_questions()) if questions is not None else self.pending(None)
        if interaction_service is None:
            from architect_framework.application.interaction_service import InteractionService  # noqa: PLC0415

            interaction_service = InteractionService(self.workspace_root)
        ws_id = workspace_id or workspace_id_for(self.workspace_root)
        requests = [
            interaction_service.raise_for_question(
                q.to_dict(),
                run_id=run_id,
                workspace_id=ws_id,
                state_version=state_version,
            )
            for q in plan.questions
        ]
        return {"requests": requests, "deferred": list(plan.deferred), "max_questions": self.max_questions()}

    def invalidate_dependents(
        self,
        question_id: str,
        *,
        reason: str = "upstream_answer_changed",
        include_self: bool = True,
        extra_dependencies: Mapping[str, Sequence[str]] | None = None,
    ) -> list[str]:
        """Mark prior live answers for ``question_id`` and its dependents stale in the clarification log."""
        dependents = collect_dependents(question_id, self.records(), extra_dependencies=extra_dependencies)
        targets = ([question_id] if include_self else []) + dependents
        for qid in targets:
            for row in self._live_answers(qid):
                self._append(
                    {
                        "record": "stale",
                        "question_id": qid,
                        "stale_answer_seq": row["seq"],
                        "subject_sha256": row.get("subject_sha256"),
                        "invalidated_by": question_id,
                        "reason": reason,
                    }
                )
        return dependents

    def change_answer(
        self,
        question_id: str,
        new_answer: str,
        *,
        subject: str | None = None,
        value: Any = None,
        extra_dependencies: Mapping[str, Sequence[str]] | None = None,
        frame_catalog: Any | None = None,
    ) -> dict[str, Any]:
        """Validate answer & passport re-derivation, then invalidate dependents, record answer, and write passport."""
        if not isinstance(new_answer, str) or not new_answer.strip():
            if question_id == CONTEXTS_QUESTION_ID and value is None:
                raise ValueError("name at least one context, or answer 'none'")
            raise ValueError("answer must not be blank")

        if question_id == CONTEXTS_QUESTION_ID and value is None:
            resolved_value = self.parse_names(new_answer)
            if resolved_value is None:
                raise ValueError("name at least one context, or answer 'none'")
        else:
            resolved_value = new_answer if value is None else value

        if subject is not None:
            resolved_subject = subject
        elif question_id == CONTEXTS_QUESTION_ID:
            resolved_subject = self.contexts_subject(self.derive())
        else:
            prior = [r for r in self.records() if r.get("question_id") == question_id and r.get("subject_sha256")]
            resolved_subject = str(prior[-1]["subject_sha256"]) if prior else ""

        planned_dependents = collect_dependents(question_id, self.records(), extra_dependencies=extra_dependencies)
        passport = re_derive_dependent_passport_fields(
            self.workspace_root,
            question_id=question_id,
            new_answer=new_answer,
            invalidated_ids=planned_dependents,
            subject_sha256=resolved_subject,
            contracts_repo=self.contracts_repo,
            frame_catalog=frame_catalog,
            write=False,
        )

        invalidated = self.invalidate_dependents(
            question_id,
            reason="answer_changed",
            include_self=True,
            extra_dependencies=extra_dependencies,
        )
        self.record_answer(question_id, new_answer, resolved_subject, value=resolved_value)
        if passport is not None:
            write_re_derived_passport(self.workspace_root, passport)
        return {
            "question_id": question_id,
            "answer": new_answer,
            "value": resolved_value,
            "invalidated": invalidated,
            "passport": passport,
        }


__all__ = [
    "CONTEXTS_QUESTION_ID",
    "DEPTH_PROMPT",
    "DEPTH_QUESTION_ID",
    "SKILL_QUESTION_ID",
    "Question",
    "QuestionPlan",
    "Stage0Clarification",
    "contexts_question",
    "depth_question",
    "order_and_cap",
    "skill_question",
    "stable_question_id",
]
