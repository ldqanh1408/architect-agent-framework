"""Stage 0 wiring of the decision ladder: who may classify the project when the rule cannot (task M1-04).

The classification is decision point DP-01. When neither the deterministic rule nor Rail A settles it, this
module hands the ranked candidates (or, when nothing matched, the whole domain catalog) to the ladder,
describes the reviewer job the host must dispatch, and applies the decided candidate to the project passport.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import ports as app_ports
from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy, Outcome, resolve_rail_a
from architect_framework.application.jev_gate import prepare_rail_a_call
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.stages.prompt_isolation import isolate_rail_a_subject
from architect_framework.application.document_language import DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID, DOCUMENT_LANGUAGE_QUESTION_ID
from architect_framework.application.stages.stage0_clarification import (
    CONTEXTS_QUESTION_ID,
    DEPTH_QUESTION_ID,
    SKILL_QUESTION_ID,
    QuestionPlan,
    Stage0Clarification,
)
from architect_framework.application.stages.stage2_dry_solve import depth_provider_for
from architect_framework.application.stages.stage0_evidence import (
    build_decision_record,
    ranking_problems,
    reconcile_clarified_unknowns,
    resolve_unknown_as_assumption,
)
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage0_probe import ProjectPassport, write_project_passport
from architect_framework.application.stages.stage0_select import SelectionPolicy
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.jev_cassette import MAX_JEV_QUESTIONS_PER_REQUEST
from architect_framework.domain.ports.contract_port import default_stage_owner

DP_ID = "DP-01"
TASK_FILE = "tasks/decision.review/task.yml"
VERDICT_SCHEMA = "schemas/jev_verdict_contract.schema.json"


class Stage0Decision:
    def __init__(
        self,
        workspace_root: Path,
        aaf_dir: Path,
        *,
        contracts_repo: Any,
        frame_catalog: Any,
        reviewer_rail: bool,
        jev_gateway: Any = None,
        harness_id: str | None = None,
        eval_dir: Path | None = None,
    ) -> None:
        self.workspace_root, self.aaf_dir = workspace_root, aaf_dir
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.frame_catalog = frame_catalog or app_ports.get_frame_catalog()
        self.reviewer_rail, self.jev_gateway = reviewer_rail, jev_gateway
        self.harness_id, self.eval_dir = harness_id, eval_dir
        self.clarification = Stage0Clarification(workspace_root, self.contracts_repo)

    # -- ladder -----------------------------------------------------------------------------
    def policy(self) -> DecisionPolicy:
        dp = self.contracts_repo.load_file(f"dp/{DP_ID}.yml")
        return DecisionPolicy(
            DP_ID, contract_hash=str(dp["contract_hash"]), min_confidence=float(dp["min_confidence"]),
            author_agent=default_stage_owner("stage0_clarification"),
        )

    def ladder(self) -> DecisionLadder:
        return DecisionLadder(
            self.aaf_dir / "decisions", self.policy(),
            reviewer_rail=self.reviewer_rail, validate_verdict=self.verdict_problems,
        )

    def verdict_problems(self, payload: Mapping[str, Any]) -> list[str]:
        """Schema violations, then (only for a well-formed choice) the deterministic evidence checks."""
        problems = list(self.contracts_repo.violations_against(VERDICT_SCHEMA, payload))
        entry = (payload.get("verdicts") or {}).get(DP_ID) if not problems else None
        if not isinstance(entry, Mapping) or entry.get("abstained") or entry.get("choice") == "abstain":
            return problems
        extractor = FactExtractor(self.workspace_root, self.contracts_repo)
        policy = SelectionPolicy.from_contract(self.contracts_repo.load_file(f"dp/{DP_ID}.yml"))
        skills = {a["skill_id"] for a in self.frame_catalog.load_domain_archetypes()["archetypes"]}
        return problems + ranking_problems(
            self.workspace_root,
            entry,
            minimum_kinds=policy.minimum_evidence_kinds,
            skills=skills,
            role_of=extractor.role_of,
            goal=self._goal(),
        )

    def _goal(self) -> str:
        path = layout_for(self.workspace_root).path("source_facts")
        if not path.is_file():
            return ""
        facts = json.loads(path.read_text(encoding="utf-8")).get("facts") or []
        return next((f["value"] for f in facts if f.get("kind") == "goal"), "")

    def _source_evidence_digest(self) -> dict[str, Any]:
        """Compact, sanitized Stage 0 evidence summary from source-facts.json (no raw code/txt bodies)."""
        path = layout_for(self.workspace_root).path("source_facts")
        facts: list[Mapping[str, Any]] = []
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8")).get("facts") or []
            facts = [f for f in raw if isinstance(f, Mapping)]

        def _collect(kinds: tuple[str, ...], limit: int | None, max_len: int = 120) -> list[str]:
            seen: list[str] = []
            for fact in facts:
                if str(fact.get("kind") or "") not in kinds:
                    continue
                val = str(fact.get("value") or "").strip()[:max_len]
                if val and val not in seen:
                    seen.append(val)
                    if limit is not None and len(seen) >= limit:
                        break
            return seen

        digest: dict[str, Any] = {"goal": self._goal()[:500]}
        for field, kinds, limit in (
            ("file_roles", ("role",), 15),
            ("languages", ("language",), 15),
            ("dependencies", ("dependency",), 30),
            ("structural_objects", ("schema_object", "infra_resource", "module"), 25),
            ("document_headings", ("heading", "section"), None),
        ):
            items = _collect(kinds, limit)
            if items:
                digest[field] = items
        return digest

    @staticmethod
    def _skill_option_label(archetype: Mapping[str, Any]) -> str:
        parts: list[str] = []
        raw_cl = str(archetype.get("cluster_id") or "").strip()
        if raw_cl:
            cl_clean = raw_cl.split("-", 1)[1].replace("-", " ").strip() if raw_cl[0].isdigit() and "-" in raw_cl else raw_cl.replace("-", " ")
            if cl_clean:
                parts.append(f"cluster: {cl_clean}")
        role = str(archetype.get("role") or "").strip()
        if role:
            parts.append(role)
        focus = str((archetype.get("profile") or {}).get("focus") or "").strip()
        if focus and focus not in role:
            parts.append(focus)
        concerns = [str(c).strip() for c in (archetype.get("concerns") or []) if str(c).strip()]
        if concerns:
            parts.append("concerns: " + ", ".join(concerns))
        fams = [
            (str(f).split("-", 1)[1] if str(f)[:1].isdigit() and "-" in str(f) else str(f)).replace("-", " ").strip()
            for f in (archetype.get("compatible_task_families") or [])
            if str(f).strip()
        ]
        if fams:
            parts.append("task families: " + ", ".join(fams[:4]))
        return " | ".join(parts) or str(archetype.get("skill_id") or "")

    def _resolve_rail_a_domains(
        self,
        passport: Mapping[str, Any],
        cands: list[dict[str, Any]],
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Score domain skills via dual-polarity Rail A without artificial caps or lossy cluster drops."""
        from architect_framework.application.stages.evidence_digest import (  # noqa: PLC0415
            spec_excerpt_chunks_from_workspace,
        )

        has_ranked = bool(passport.get("candidates"))
        top_key = cands[0]["key"] if has_ranked else ""
        min_conf = self.policy().min_confidence

        def _single_call_fallback() -> tuple[dict[str, Any] | None, str | None]:
            payload = isolate_rail_a_subject(
                DP_ID,
                {
                    "candidates": [{"id": c["key"], "score": c.get("score"), "evidence": c.get("evidence")} for c in cands[:5]],
                    "goal": self._goal(),
                },
            )
            return resolve_rail_a(
                self.workspace_root,
                DP_ID,
                payload,
                min_confidence=min_conf,
                pass_choice=top_key,
                valid_choices=[c["key"] for c in cands] if has_ranked else (),
                evidence=list(cands[0].get("evidence") or []) if has_ranked else (),
                jev_gateway=self.jev_gateway,
                has_ranked_candidate=has_ranked,
                eval_dir=self.eval_dir,
            )

        gateway, is_cassette, preflight_reason = prepare_rail_a_call(
            self.workspace_root, DP_ID, jev_gateway=self.jev_gateway, eval_dir=self.eval_dir
        )
        if gateway is None:
            return None, preflight_reason
        if is_cassette:
            return _single_call_fallback()

        archetypes_list = list(self.frame_catalog.load_domain_archetypes().get("archetypes") or [])
        by_cluster: dict[str, list[dict[str, Any]]] = {}
        archetypes_by_id: dict[str, dict[str, Any]] = {}
        for item in archetypes_list:
            sid = str(item.get("skill_id") or "").strip()
            cid = str(item.get("cluster_id") or "").strip()
            if not sid:
                continue
            archetypes_by_id[sid] = item
            by_cluster.setdefault(cid or "default", []).append(item)

        if len(by_cluster) < 2:
            return _single_call_fallback()

        base_digest = self._source_evidence_digest()
        spec_chunks = spec_excerpt_chunks_from_workspace(self.workspace_root)
        chunk_subjects = [
            isolate_rail_a_subject(DP_ID, {**base_digest, "source_unit_excerpts": chunk})
            for chunk in spec_chunks
        ] or [isolate_rail_a_subject(DP_ID, base_digest)]

        rule_scores = {c["key"]: int(c.get("score") or 0) for c in cands if has_ranked}
        batch_size = max(1, MAX_JEV_QUESTIONS_PER_REQUEST // 2)

        ordered_skill_ids = sorted(archetypes_by_id.keys())
        scored_skills: dict[str, float] = {}
        any_succeeded = False
        first_batch_fb: str | None = None
        last_fb: str | None = None
        systemic_failures = ("http_5xx", "timeout", "key_missing", "budget")

        def _score_domain_batch(subject: Any, batch_ids: list[str], *, retries_left: int = 1) -> str | None:
            nonlocal any_succeeded, last_fb
            if not batch_ids:
                return None
            batch_opts = [
                {"id": sid, "label": self._skill_option_label(archetypes_by_id[sid])}
                for sid in batch_ids
            ]
            if len(batch_opts) == 1:
                batch_opts.append({"id": "abstain", "label": "None of the candidates fit"})
            batch_verified, batch_fb = resolve_rail_a(
                self.workspace_root,
                DP_ID,
                subject,
                min_confidence=min_conf,
                pass_choice="",
                valid_choices=batch_ids,
                evidence=list(cands[0].get("evidence") or []) if has_ranked else (),
                jev_gateway=self.jev_gateway,
                has_ranked_candidate=True,
                eval_dir=self.eval_dir,
                options=batch_opts,
                multi_label=True,
                dual_polarity=True,
            )
            if batch_verified is None:
                if batch_fb in ("abstain",):
                    any_succeeded = True
                    return "abstain"
                last_fb = batch_fb or last_fb
                # Splitting a batch cannot recover a transport or budget failure.
                if batch_fb in systemic_failures:
                    return batch_fb
                # Binary stub servers (returning only {"verdict": ...}) trigger malformed immediately.
                if batch_fb == "malformed" and not any_succeeded:
                    return "malformed"
                if retries_left > 0:
                    return _score_domain_batch(subject, batch_ids, retries_left=retries_left - 1)
                if len(batch_ids) > 1:
                    mid = len(batch_ids) // 2
                    left_fb = _score_domain_batch(subject, batch_ids[:mid], retries_left=0)
                    if left_fb in systemic_failures:
                        return left_fb
                    right_fb = _score_domain_batch(subject, batch_ids[mid:], retries_left=0)
                    if right_fb in systemic_failures:
                        return right_fb
                return batch_fb
            any_succeeded = True
            b_scores: dict[str, float] = dict(batch_verified.get("scores") or {})
            if b_scores:
                for sid, sc in b_scores.items():
                    if sid in archetypes_by_id and sc >= min_conf:
                        scored_skills[sid] = max(scored_skills.get(sid, 0.0), float(sc))
            else:
                base_conf = float(batch_verified.get("confidence") or min_conf)
                b_rank = list(batch_verified.get("ranking") or [])
                b_choice = str(batch_verified.get("choice") or "")
                if b_choice and b_choice not in b_rank:
                    b_rank.insert(0, b_choice)
                for sid in b_rank:
                    if sid in archetypes_by_id:
                        scored_skills[sid] = max(scored_skills.get(sid, 0.0), base_conf)
            return None

        for subject in chunk_subjects:
            for idx in range(0, len(ordered_skill_ids), batch_size):
                fb = _score_domain_batch(subject, ordered_skill_ids[idx : idx + batch_size])
                if fb in systemic_failures:
                    return None, fb
                if idx == 0 and first_batch_fb is None:
                    first_batch_fb = fb
                if fb == "malformed" and not any_succeeded and has_ranked:
                    return _single_call_fallback()

        if not scored_skills:
            return _single_call_fallback() if has_ranked else (None, last_fb or first_batch_fb or "abstain")

        ranked_pairs = sorted(
            scored_skills.items(),
            key=lambda pair: (-pair[1], -rule_scores.get(pair[0], 0), pair[0]),
        )
        primary_id, primary_conf = ranked_pairs[0]
        ranking = [sid for sid, _ in ranked_pairs]
        return (
            {
                "choice": primary_id,
                "rail": "rail_a",
                "confidence": primary_conf,
                "evidence": self._signals(passport, primary_id),
                "ranking": ranking,
                "scores": {sid: sc for sid, sc in ranked_pairs},
            },
            None,
        )

    def candidates(self, passport: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Ranked candidates with their matched signals; the whole catalog when nothing matched."""
        archetypes = {a["skill_id"]: a for a in self.frame_catalog.load_domain_archetypes()["archetypes"]}
        ranked = [c for c in passport.get("candidates") or [] if c.get("skill_id") in archetypes]
        items = [
            (c["skill_id"], archetypes[c["skill_id"]], c["score"], self._signals(passport, c["skill_id"]))
            for c in ranked
        ]
        if not items:
            items = [(k, a, 0, []) for k, a in sorted(archetypes.items())]
        return [
            {
                "key": k, "option_id": k, "label": k,
                "detail": a.get("role") or k, "role": a.get("role") or k,
                "score": score, "cluster_id": a.get("cluster_id") or "",
                "matched_signals": list(sigs), "evidence": list(sigs),
            }
            for k, a, score, sigs in items
        ]

    @staticmethod
    def _signals(passport: Mapping[str, Any], skill_id: str) -> list[str]:
        skill = next((s for s in passport.get("skills") or [] if s.get("skill_id") == skill_id), {})
        return list(skill.get("evidence") or [])

    @staticmethod
    def subject_sha256(passport: Mapping[str, Any], snapshot_sha256: str) -> str:
        text = json.dumps([(passport.get("catalog") or {}).get("sha256"), snapshot_sha256], sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    # -- called by the stage runner ---------------------------------------------------------
    def settle(self, output: dict[str, Any]) -> Outcome:
        """Resolve DP-01 for a finished probe. Mutates ``output`` with the decided passport or the open step."""
        passport = dict(output["passport"])
        subject = self.subject_sha256(passport, str(output.get("source_snapshot_sha256") or ""))
        cands = self.candidates(passport)
        verified = None
        decision = passport.get("decision") or {}
        fallback = str(decision.get("rail_fallback_reason") or "") or None
        if decision.get("choice") == "pass" and decision.get("verified") and passport.get("primary"):
            verified = {
                "choice": passport["primary"],
                "rail": decision.get("rail") or "deterministic",
                "evidence": self._signals(passport, passport["primary"]),
            }
        elif cands:
            verified, rail_fb = self._resolve_rail_a_domains(passport, cands)
            fallback = rail_fb or fallback
        outcome = self.ladder().resolve(subject, cands, verified=verified, rail_fallback_reason=fallback)
        return self.apply(output, outcome)

    def apply(self, output: dict[str, Any], outcome: Outcome) -> Outcome:
        passport_in = dict(output["passport"])
        reconciled_u, reconciled_a = reconcile_clarified_unknowns(
            passport_in.get("unknowns") or [],
            passport_in.get("assumptions") or [],
            self.clarification,
            contexts_question_id=CONTEXTS_QUESTION_ID,
        )
        if reconciled_u != (passport_in.get("unknowns") or []) or reconciled_a != (passport_in.get("assumptions") or []):
            passport_in["unknowns"] = reconciled_u
            passport_in["assumptions"] = reconciled_a
            output["passport"] = passport_in
            if outcome.status != "DECIDED":
                write_project_passport(self.workspace_root, ProjectPassport(**passport_in).to_dict(self.contracts_repo))
        if outcome.status == "DECIDED":
            passport = self.decided_passport(passport_in, outcome)
            output["passport"] = passport
            write_project_passport(self.workspace_root, passport)
            self._ask(output, self.next_questions())
        elif outcome.status == "NEEDS_HUMAN":
            self._ask(output, self.next_questions())
        else:
            output["awaiting"] = "reviewer"
            output["dispatch_job"] = self.reviewer_job(output, outcome)
        return outcome

    def _ask(self, output: dict[str, Any], plan: QuestionPlan) -> None:
        output["deferred_questions"] = plan.deferred
        output["needs_clarification"] = bool(plan.questions)
        output["clarification_question"] = plan.questions[0].to_dict() if plan.questions else None

    def _read_passport(self) -> dict[str, Any] | None:
        path = layout_for(self.workspace_root).path("project_passport")
        if not path.is_file():
            return None
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else None

    def _resolve_passport_unknown(
        self, unknown_id: str, value: str, *, reason: str, subject_sha256: str, question_id: str,
    ) -> None:
        passport = self._read_passport()
        if not passport:
            return
        unknowns = passport.get("unknowns") or []
        if not any(isinstance(u, Mapping) and u.get("id") == unknown_id for u in unknowns):
            return
        updated_unknowns, updated_assumptions = resolve_unknown_as_assumption(
            unknowns, passport.get("assumptions") or [], unknown_id=unknown_id, value=value,
            recorded_by="human", reason=reason, subject_sha256=subject_sha256, question_id=question_id,
        )
        passport["unknowns"], passport["assumptions"] = updated_unknowns, updated_assumptions
        write_project_passport(self.workspace_root, ProjectPassport(**passport).to_dict(self.contracts_repo))

    def next_questions(self) -> QuestionPlan:
        """What the person still owes before Stage 1: DP-01, contexts, unknowns, then optional depth SELECTION."""
        record = self.ladder().record() or {}
        if record.get("status") == "REVIEW_REQUESTED":
            return QuestionPlan()  # the reviewer is asked first
        passport = self._read_passport() or {}
        return self.clarification.pending(
            self.ladder().open_question(),
            skill_subject=str(record.get("subject_sha256") or ""),
            unknowns=passport.get("unknowns") or (),
            depth_provider=lambda: depth_provider_for(
                self.workspace_root, passport=passport, clarification=self.clarification,
                contracts_repo=self.contracts_repo, frame_catalog=self.frame_catalog, harness_id=self.harness_id,
            ),
        )

    def decided_passport(self, passport: Mapping[str, Any], outcome: Outcome) -> dict[str, Any]:
        """The v3 passport after the ladder decided: a rule decision stands, a reviewer or human one re-ranks."""
        record = self.ladder().record() or {}
        if outcome.rail == "deterministic" or (
            outcome.rail == "rail_a"
            and passport.get("primary") == outcome.choice
            and (passport.get("decision") or {}).get("verified") is True
            and not record.get("ranking")
        ):
            return dict(passport)
        origin = "human" if outcome.rail == "human_gate" else "reviewer"
        decided = dict(passport)
        decisions = list(decided.get("decisions") or [])
        resolved_unknowns = [
            {**u, "resolved": True} if isinstance(u, Mapping) and u.get("id") == "UNK-DP01-PRIMARY" else dict(u)
            for u in (decided.get("unknowns") or [])
        ]

        def _append_decision(choice: str, confidence: float) -> None:
            decisions.append(
                build_decision_record(
                    decision_point=DP_ID, choice=choice, verified=True, origin=origin,
                    confidence=confidence, rail=outcome.rail,
                    catalog_sha256=str((decided.get("catalog") or {}).get("sha256") or ""),
                    source_snapshot_sha256=str(decided.get("source_snapshot_sha256") or ""),
                    recorded_by=origin,
                )
            )

        if outcome.choice == "none_of_these":
            _append_decision("abstain", 1.0)
            existing_assumptions = list(decided.get("assumptions") or [])
            if any(isinstance(a, Mapping) and a.get("unknown_id") == "UNK-DP01-PRIMARY" for a in existing_assumptions):
                unknowns, assumptions = resolved_unknowns, existing_assumptions
            else:
                unknowns, assumptions = resolve_unknown_as_assumption(
                    decided.get("unknowns") or [], existing_assumptions, unknown_id="UNK-DP01-PRIMARY",
                    value="abstain", recorded_by=origin, reason="Explicit none_of_these choice on DP-01",
                    question_id=SKILL_QUESTION_ID,
                )
            decided.update(
                skills=[], primary=None,
                decision={"choice": "abstain", "verified": True, "origin": origin, "confidence": 1.0,
                          "rail": outcome.rail},
                decisions=decisions, unknowns=unknowns, assumptions=assumptions,
            )
            return ProjectPassport(**decided).to_dict(self.contracts_repo)
        clusters = {
            a["skill_id"]: str(a.get("cluster_id") or "")
            for a in self.frame_catalog.load_domain_archetypes()["archetypes"]
        }
        prior = {s["skill_id"]: s for s in passport.get("skills") or []}
        ranking = [k for k in record.get("ranking") or [] if k in clusters] or list(prior)
        ordered = [outcome.choice] + [k for k in ranking if k != outcome.choice]
        skills = [
            {
                "skill_id": key, "rank": position,
                "role": "primary" if position == 1 else "supporting",
                "cluster": clusters[key], "origin": origin,
                "evidence": list((prior.get(key) or {}).get("evidence") or []),
            }
            for position, key in enumerate(ordered, start=1)
        ]
        confidence = float(record.get("confidence") or (passport.get("decision") or {}).get("confidence") or 0.0)
        clamped_confidence = min(max(confidence, 0.0), 1.0)
        _append_decision(outcome.choice, clamped_confidence)
        decided.update(
            skills=skills, primary=outcome.choice,
            decision={"choice": "pass", "verified": True, "origin": origin, "confidence": clamped_confidence,
                      "rail": outcome.rail},
            decisions=decisions, unknowns=resolved_unknowns,
        )
        return ProjectPassport(**decided).to_dict(self.contracts_repo)

    # -- called by the server ---------------------------------------------------------------
    def reviewer_job(self, output: Mapping[str, Any], outcome: Outcome) -> dict[str, Any]:
        task = self.contracts_repo.load_file(TASK_FILE)
        prompt = (Path(self.contracts_repo.root) / str(task["prompt_ref"])).read_text(encoding="utf-8")
        job_file = self.aaf_dir / "jobs" / (str(outcome.job_id).replace(":", "_") + ".json")
        policy = self.policy()
        layout = layout_for(self.workspace_root)
        atomic_write(layout.path("frame_projection"), json.dumps(self.frame_projection(), indent=2, ensure_ascii=False))
        return {
            "job_id": outcome.job_id,
            "stage": "stage0",
            "target_agent": default_stage_owner("stage4_verification"),
            "prompt": prompt,
            "output_schema": task["output_schema_ref"],
            "write_scopes": [job_file.relative_to(self.workspace_root).as_posix()],
            "input": {
                "dp_id": DP_ID,
                "contract_hash": policy.contract_hash,
                "min_confidence": policy.min_confidence,
                "candidates": outcome.candidates,
                "source_inventory": (self.aaf_dir / "source-inventory.json")
                .relative_to(self.workspace_root)
                .as_posix(),
                "facts": layout.rel("source_facts"),
                "frames": layout.rel("frame_projection"),
                "minimum_evidence_kinds": SelectionPolicy.from_contract(
                    self.contracts_repo.load_file(f"dp/{DP_ID}.yml")
                ).minimum_evidence_kinds,
            },
        }

    def frame_projection(self) -> dict[str, Any]:
        """What a reviewer needs to judge a skill: its role, triggers, concerns, focus and declared conditions."""
        frames = [
            {
                "skill": a["skill_id"],
                "role": a.get("role"),
                "triggers": a.get("triggers"),
                "anti_triggers": a.get("anti_triggers"),
                "concerns": a.get("concerns"),
                "focus": (a.get("profile") or {}).get("focus"),
                "selection": a.get("selection") or None,
            }
            for a in self.frame_catalog.load_domain_archetypes()["archetypes"]
        ]
        return {"schema_version": "aaf-frame-projection/v1", "frames": frames}

    def accept_verdict(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> Outcome:
        return self.ladder().accept_verdict(job_id, agent_id, payload)

    def answer_question(self, question_id: str, answer: str) -> dict[str, Any] | None:
        """Record one answer. None: nothing is left to ask. Else the rejection or the next question to put."""
        reasons: list[str] = []
        if question_id == SKILL_QUESTION_ID:
            subject = str((self.ladder().record() or {}).get("subject_sha256") or "")
            outcome = self.accept_human(answer)
            if outcome.status == "DECIDED":
                self.clarification.record_answer(question_id, answer, subject, value=outcome.choice)
            else:
                reasons = list(outcome.reasons)
        elif question_id == CONTEXTS_QUESTION_ID:
            if self.clarification.answer_contexts(answer) is None:
                reasons = ["name at least one context, or answer 'none'"]
            else:
                self._resolve_passport_unknown(
                    "UNK-STAGE0-CONTEXTS",
                    answer,
                    reason="Explicit bounded contexts clarification",
                    subject_sha256=self.clarification.contexts_subject(self.clarification.derive()),
                    question_id=CONTEXTS_QUESTION_ID,
                )
        elif question_id == DEPTH_QUESTION_ID:
            subj = self.clarification.depth_subject(self._read_passport() or {}, self.clarification.usable_contexts())
            if self.clarification.answer_depth(answer, subj) is None:
                reasons = ["choose one of the offered document depth levels"]
        elif question_id in (DOCUMENT_LANGUAGE_QUESTION_ID, DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID):
            _, reasons = self.clarification.answer_document_language(answer, custom=question_id == DOCUMENT_LANGUAGE_CUSTOM_QUESTION_ID)
        else:
            passport = self._read_passport() or {}
            matching = next(
                (u for u in (passport.get("unknowns") or []) if isinstance(u, Mapping) and u.get("id") == question_id),
                None,
            )
            if matching is None:
                return None
            if not answer.strip():
                reasons = ["provide a clarification answer"]
            else:
                u_subj = self.clarification.unknown_subject(matching)
                self.clarification.record_answer(question_id, answer, u_subj, value=answer)
                self._resolve_passport_unknown(
                    question_id,
                    answer,
                    reason="Explicit clarification of load-bearing unknown",
                    subject_sha256=u_subj,
                    question_id=question_id,
                )
        plan = self.next_questions()
        if not plan.questions:
            return None
        status = "ANSWER_REJECTED" if reasons else "ANSWER_RECORDED"
        return {"status": status, "reasons": reasons, "question": plan.questions[0].to_dict()}

    def accept_human(self, answer: str) -> Outcome:
        outcome = self.ladder().accept_human(answer)
        if outcome.status == "DECIDED":
            passport = json.loads(layout_for(self.workspace_root).path("project_passport").read_text(encoding="utf-8"))
            write_project_passport(self.workspace_root, self.decided_passport(passport, outcome))
        return outcome


__all__ = ["DP_ID", "Stage0Decision"]
