"""Stage 2 DP-CLASS decision engine for user slots with no page_class and no template (SPEC_21 S21.3)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy, Outcome
from architect_framework.application.stages.stage2_derived_plan import domain_wave_for, slot_template
from architect_framework.application.stages.stage2_form_guards import (
    DP_CLASS_ID,
    QUESTION_CLASS_PREFIX,
    VERDICT_SCHEMA,
    evaluate_jev_choice,
    load_catalog,
    reviewer_job_for,
    safe_decision_scope,
)
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.ports.contract_port import default_stage_owner

from architect_framework.domain.frame_constants import NON_PROSE_SLOT_KINDS as _NON_CONTENT_KINDS


def _wave_num(raw: Any) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    s = str(raw or "").strip().lower().removeprefix("w")
    return int(s) if s.isdigit() else int(domain_wave_for().lower().removeprefix("w"))


def _is_user_leaf(frame: Mapping[str, Any], bundled_root: str) -> bool:
    if str(frame.get("origin") or "") == "user":
        return True
    if str(frame.get("origin") or "") == "bundled":
        return False
    origin_root = str(frame.get("origin_root") or "").strip()
    if not origin_root or not bundled_root:
        return False
    return Path(origin_root).resolve() != Path(bundled_root).resolve()


def _exact_slot_paths(owns_root: str, raw_rel: str, contexts: Sequence[str], modules_by_ctx: Mapping[str, Sequence[str]], repeat: Any) -> list[tuple[str, str, str]]:
    """Expand a domain slot's exact output paths with (path, context, module) without suffix guessing."""
    rel = raw_rel.lstrip("/")
    out: list[tuple[str, str, str]] = []
    for ctx in contexts:
        mods = list(modules_by_ctx.get(ctx) or (ctx,)) if repeat == "per_module" else [""]
        for mod in mods:
            full = f"{owns_root}/{rel}".replace("{submodule}", ctx).replace("{context}", ctx)
            if mod:
                full = full.replace("{module}", mod)
            out.append((full, ctx, mod))
    return out


class Stage2ClassDecision:
    """DP-CLASS: picks a catalog page class for a user slot with neither ``page_class`` nor ``template`` (S21.3)."""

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
        return self.contracts_repo.load_file(f"dp/{DP_CLASS_ID}.yml")

    def ladder(self, leaf_id: str = "") -> DecisionLadder:
        return self.ladder_for_scope(safe_decision_scope(leaf_id) if leaf_id else "")

    def ladder_for_scope(self, scope: str = "") -> DecisionLadder:
        dp = self.contract()
        policy = DecisionPolicy(
            DP_CLASS_ID,
            contract_hash=str(dp["contract_hash"]),
            min_confidence=float(dp["min_confidence"]),
            author_agent=default_stage_owner("stage2_tree_solving"),
            scope=scope,
        )
        return DecisionLadder(
            self.aaf_dir / "decisions",
            policy,
            reviewer_rail=self.reviewer_rail,
            validate_verdict=lambda payload: list(self.contracts_repo.violations_against(VERDICT_SCHEMA, payload)),
        )

    def ladder_for_job(self, job_id: str) -> DecisionLadder | None:
        prefix = f"decide:{DP_CLASS_ID}"
        if job_id == prefix:
            return self.ladder_for_scope("")
        if job_id.startswith(f"{prefix}:"):
            return self.ladder_for_scope(job_id[len(prefix) + 1 :])
        return None

    def _iter_ladders(self) -> list[DecisionLadder]:
        dec_dir = self.aaf_dir / "decisions"
        if not dec_dir.is_dir():
            return []
        ladders: list[DecisionLadder] = []
        prefix = f"{DP_CLASS_ID}--"
        for path in sorted(dec_dir.glob(f"{DP_CLASS_ID}*.json")):
            if path.name == f"{DP_CLASS_ID}.json":
                ladders.append(self.ladder_for_scope(""))
            elif path.name.startswith(prefix):
                ladders.append(self.ladder_for_scope(path.stem[len(prefix) :]))
        return ladders

    MAX_SELECTION_OPTIONS = 64
    BASE_CLASS_OPTION_PREFIX = "base_class:"

    def _group_path(self, leaf_id: str) -> Path:
        scope = safe_decision_scope(leaf_id) if leaf_id else ""
        suffix = f"--{scope}" if scope else ""
        return self.aaf_dir / "decisions" / f"{DP_CLASS_ID}{suffix}.group.json"

    def _read_selected_group(self, leaf_id: str) -> str:
        path = self._group_path(leaf_id)
        if not path.is_file():
            return ""
        try:
            import json  # noqa: PLC0415

            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return str(data.get("base_class") or "").strip() if isinstance(data, dict) else ""

    def _write_selected_group(self, leaf_id: str, base_class: str) -> None:
        import json  # noqa: PLC0415

        path = self._group_path(leaf_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"base_class": base_class}, sort_keys=True) + "\n", encoding="utf-8")

    def _clear_selected_group(self, leaf_id: str) -> None:
        self._group_path(leaf_id).unlink(missing_ok=True)

    @staticmethod
    def _candidates(page_classes: Mapping[str, Any], *, suggested: str = "") -> list[dict[str, Any]]:
        ordered = sorted(str(cid) for cid in page_classes)
        if suggested and suggested in ordered:
            ordered = [suggested, *[cid for cid in ordered if cid != suggested]]
        return [
            {
                "key": cid,
                "option_id": cid,
                "label": cid.replace("_", " ").title(),
                "detail": "Recommended first choice" if cid == suggested else "",
                "base_class": str((page_classes.get(cid) or {}).get("base_class") or "other"),
                "score": None,
                "matched_signals": [],
            }
            for cid in ordered
        ]

    def resolve_leaf(
        self,
        leaf_id: str,
        leaf_role: str,
        slots: Sequence[Mapping[str, Any]],
        *,
        catalog: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve DP-CLASS for one user leaf's classless slots (Rung 1=none, Rung 2=JEV, Rung 3=Rail B, Rung 4=SELECTION)."""
        cat = load_catalog(catalog)
        page_classes = cat.get("page_classes") or {}
        if not page_classes:
            raise SchemaError("ERR-FRAME-INVALID", "Page classes catalog is empty.")
        slot_paths = [str(s.get("path") or "") for s in slots]
        checklist = [str(item) for s in slots for item in (s.get("checklist") or ()) if str(item).strip()]
        subject_payload = {
            "leaf_id": leaf_id,
            "leaf_role": leaf_role,
            "slot_paths": slot_paths,
            "slot_checklist": checklist,
        }
        subject = hashlib.sha256(canonical_json(subject_payload).encode("utf-8")).hexdigest()
        ladder = self.ladder(leaf_id)
        existing = ladder.record()
        if existing and existing.get("subject_sha256") == subject and existing.get("status") == "DECIDED":
            return self._state(ladder._outcome(existing), leaf_id, slot_paths, "")

        dp = self.contract()
        valid_classes = sorted(str(cid) for cid in page_classes)
        verified, fallback, suggested = evaluate_jev_choice(
            self.workspace_root,
            DP_CLASS_ID,
            subject_payload,
            min_confidence=float(dp["min_confidence"]),
            valid_choices=valid_classes,
            evidence=[subject_payload],
            jev_gateway=self.jev_gateway,
            eval_dir=self.eval_dir,
        )
        cands = self._candidates(page_classes, suggested=suggested)
        ev_item = {**subject_payload, **({"suggested": suggested} if suggested else {})}
        outcome = ladder.resolve(subject, cands, verified=verified, rail_fallback_reason=fallback, evidence=[ev_item])
        rec = ladder.record() or {}
        rec_ev = (rec.get("evidence") or [{}])[0] if rec.get("evidence") else {}
        effective_suggested = suggested or str(rec.get("suggested") or (rec_ev.get("suggested") if isinstance(rec_ev, Mapping) else "") or "")
        return self._state(outcome, leaf_id, slot_paths, effective_suggested)

    def _group_members(self, candidates: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
        groups: dict[str, list[Mapping[str, Any]]] = {}
        for cand in candidates:
            group = str(cand.get("base_class") or "").strip() or "other"
            groups.setdefault(group, []).append(cand)
        return groups

    def _state(
        self,
        outcome: Outcome,
        leaf_id: str,
        slot_paths: list[str],
        suggested: str,
        *,
        selected_base_class: str | None = None,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {
            "dp_id": DP_CLASS_ID,
            "leaf_id": leaf_id,
            "slots": list(slot_paths),
            "planes": [leaf_id],
            "status": outcome.status,
            "choice": outcome.choice,
            "rail": outcome.rail,
            "decision_source": outcome.decision_source,
            "rail_fallback_reason": outcome.rail_fallback_reason,
            "reasons": list(outcome.reasons),
        }
        if outcome.status == "NEEDS_REVIEWER":
            out["job"] = reviewer_job_for(
                self.workspace_root,
                self.aaf_dir,
                self.contracts_repo,
                DP_CLASS_ID,
                self.contract(),
                str(outcome.job_id or f"decide:{DP_CLASS_ID}"),
                outcome.candidates,
                {"leaf_id": leaf_id, "slots": list(slot_paths)},
            )
        elif outcome.status == "NEEDS_HUMAN":
            active_group = self._read_selected_group(leaf_id) if selected_base_class is None else selected_base_class
            slot_list = ", ".join(slot_paths[:3]) + (f" (+{len(slot_paths) - 3} more)" if len(slot_paths) > 3 else "")
            use_two_step = len(outcome.candidates) > self.MAX_SELECTION_OPTIONS
            groups = self._group_members(outcome.candidates) if use_two_step else {}

            if use_two_step and active_group not in groups:
                sugg_group = next(
                    (g for g, members in groups.items() if any(str(m["key"]) == suggested for m in members)),
                    "",
                )
                ordered_groups = sorted(groups)
                if sugg_group and sugg_group in ordered_groups:
                    ordered_groups = [sugg_group, *[g for g in ordered_groups if g != sugg_group]]
                options = []
                for group in ordered_groups[: self.MAX_SELECTION_OPTIONS]:
                    members = groups[group]
                    preview = ", ".join(str(m["key"]) for m in members[:4]) + (
                        f" (+{len(members) - 4} more)" if len(members) > 4 else ""
                    )
                    detail = f"Includes recommended '{suggested}': {preview}" if group == sugg_group and suggested else preview
                    opt_key = f"{self.BASE_CLASS_OPTION_PREFIX}{group}"
                    options.append(
                        {
                            "key": opt_key,
                            "option_id": opt_key,
                            "label": f"{group.replace('_', ' ').title()} ({len(members)} types)",
                            "detail": detail,
                        }
                    )
                effective_sugg = f"{self.BASE_CLASS_OPTION_PREFIX}{sugg_group}" if sugg_group else ""
                prompt = f"Choose a document category for {leaf_id} ({slot_list}), then pick its exact document type."
                selection_stage = "base_class"
            else:
                scoped = groups[active_group] if (use_two_step and active_group in groups) else outcome.candidates
                options = [
                    {
                        "key": c["key"],
                        "option_id": c["key"],
                        "label": c.get("label") or c["key"].replace("_", " ").title(),
                        "detail": c.get("detail") or "",
                    }
                    for c in scoped[: self.MAX_SELECTION_OPTIONS]
                ]
                valid_keys = {o["key"] for o in options}
                effective_sugg = suggested if suggested in valid_keys else ""
                if effective_sugg:
                    options = [
                        {**o, "detail": o["detail"] or "Recommended first choice"} if o["key"] == effective_sugg else o
                        for o in ([x for x in options if x["key"] == effective_sugg] + [x for x in options if x["key"] != effective_sugg])
                    ]
                if use_two_step and active_group in groups:
                    prompt = f"Choose a {active_group.replace('_', ' ')} document type for {leaf_id} ({slot_list})."
                    selection_stage = "page_class"
                else:
                    prompt = f"Choose a document type for {leaf_id} ({slot_list})."
                    selection_stage = "page_class"
            out["question"] = {
                "type": "SELECTION",
                "id": f"{QUESTION_CLASS_PREFIX}:{leaf_id}",
                "question_id": f"{QUESTION_CLASS_PREFIX}:{leaf_id}",
                "decision_point": DP_CLASS_ID,
                "leaf_id": leaf_id,
                "slots": list(slot_paths),
                "selection_stage": selection_stage,
                **({"base_class": active_group} if (use_two_step and active_group in groups) else {}),
                "suggested": effective_sugg,
                "prompt": prompt,
                "options": options,
                "why_asked": list(outcome.reasons) or ["Custom page slots need a document type before approval."],
            }
        return out

    def accept_verdict(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        ladder = self.ladder_for_job(job_id)
        if ladder is None:
            raise ValueError(f"no reviewer job {job_id!r} is pending for {DP_CLASS_ID}")
        outcome = ladder.accept_verdict(job_id, agent_id, payload)
        rec = ladder.record() or {}
        entry = (payload.get("verdicts") or {}).get(DP_CLASS_ID) if isinstance(payload, Mapping) else None
        raw_sugg = str(entry.get("choice") or "") if isinstance(entry, Mapping) and entry.get("choice") != "abstain" else ""
        suggested = str(rec.get("suggested") or raw_sugg)
        ev = (rec.get("evidence") or [{}])[0] if rec.get("evidence") else {}
        return self._state(outcome, str(ev.get("leaf_id") or ""), list(ev.get("slot_paths") or ()), suggested)

    def accept_human(
        self,
        answer: str | Sequence[str],
        *,
        leaf_id: str = "",
        question_id: str = "",
    ) -> dict[str, Any]:
        target_leaf = leaf_id
        prefix = f"{QUESTION_CLASS_PREFIX}:"
        if not target_leaf and question_id.startswith(prefix):
            target_leaf = question_id[len(prefix) :]
        if target_leaf:
            ladder = self.ladder(target_leaf)
        else:
            open_ladders = [ldr for ldr in self._iter_ladders() if ldr.open_question() is not None]
            ladder = open_ladders[0] if open_ladders else self.ladder("")
        rec = ladder.record() or {}
        ev = (rec.get("evidence") or [{}])[0] if rec.get("evidence") else {}
        resolved_leaf = str(ev.get("leaf_id") or target_leaf)
        slot_paths = list(ev.get("slot_paths") or ())
        raw_answer = str(answer[0] if isinstance(answer, (list, tuple)) and answer else answer).strip()
        if raw_answer.startswith(self.BASE_CLASS_OPTION_PREFIX):
            chosen_group = raw_answer[len(self.BASE_CLASS_OPTION_PREFIX) :].strip()
            existing_outcome = ladder._outcome(rec)
            groups = self._group_members(existing_outcome.candidates)
            if chosen_group not in groups:
                raise ValueError(f"unknown document category {chosen_group!r}; choose one of {sorted(groups)}")
            self._write_selected_group(resolved_leaf, chosen_group)
            suggested = str(rec.get("suggested") or (ev.get("suggested") if isinstance(ev, Mapping) else "") or "")
            return self._state(existing_outcome, resolved_leaf, slot_paths, suggested, selected_base_class=chosen_group)
        outcome = ladder.accept_human(answer)
        self._clear_selected_group(resolved_leaf)
        return self._state(outcome, resolved_leaf, slot_paths, "", selected_base_class="")

    def has_open_question(self, *, question_id: str = "") -> bool:
        prefix = f"{QUESTION_CLASS_PREFIX}:"
        if question_id.startswith(prefix):
            return self.ladder(question_id[len(prefix) :]).open_question() is not None
        return any(ldr.open_question() is not None for ldr in self._iter_ladders())


def apply_user_slot_class_decisions(
    class_decision: Stage2ClassDecision,
    solved: Any,
    frames: Mapping[str, Mapping[str, Any]],
    selected_skills: Sequence[str],
    contexts: Sequence[str],
    ledger_modules: Mapping[str, Mapping[str, Any]] | None,
    *,
    bundled_root: str = "",
    catalog: Mapping[str, Any] | None = None,
    domain_wave: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, Mapping[str, Any]]]:
    """Run DP-CLASS on selected user leaves' slots that lack both ``page_class`` and ``template`` (S21.3)."""
    class_decisions: list[dict[str, Any]] = []
    slot_index: dict[str, Mapping[str, Any]] = {}
    selected = set(selected_skills)
    ctx_list = sorted(set(str(c) for c in contexts)) or ["core"]
    modules_by_ctx: dict[str, list[str]] = {}
    for mod_name, mod in (ledger_modules or {}).items():
        if isinstance(mod, Mapping) and mod.get("context_slug"):
            modules_by_ctx.setdefault(str(mod["context_slug"]), []).append(str(mod_name))

    existing_paths = {str(n.get("path") or "") for n in solved.nodes}
    skipped_no_class = {
        (str(skip.get("source") or ""), str(skip.get("path") or ""))
        for skip in solved.skipped
        if isinstance(skip, Mapping) and "no page class" in str(skip.get("reason") or "")
    }
    for skill_id in sorted(frames):
        frame = frames[skill_id]
        if skill_id not in selected or frame.get("kind") != "domain":
            continue
        owns = ((frame.get("ownership") or {}).get("owns") or [""])[0]
        owns_root = str(owns).removeprefix("<output_root>/").removesuffix("**").rstrip("/")
        raw_slots = (frame.get("workspace") or {}).get("slots") or []
        for s in raw_slots:
            if not isinstance(s, Mapping) or str(s.get("kind") or "") in _NON_CONTENT_KINDS or str(s.get("path") or "").endswith("/"):
                continue
            if owns_root:
                for full_path, _, _ in _exact_slot_paths(owns_root, str(s.get("path") or ""), ctx_list, modules_by_ctx, s.get("repeat")):
                    if full_path in existing_paths:
                        slot_index[full_path] = s

        if not _is_user_leaf(frame, bundled_root):
            continue
        classless: list[Mapping[str, Any]] = []
        for s in raw_slots:
            if (
                not isinstance(s, Mapping)
                or str(s.get("kind") or "") in _NON_CONTENT_KINDS
                or str(s.get("path") or "").endswith("/")
                or s.get("page_class")
                or s.get("template")
            ):
                continue
            expanded = (
                _exact_slot_paths(owns_root, str(s.get("path") or ""), ctx_list, modules_by_ctx, s.get("repeat"))
                if owns_root
                else []
            )
            if any((skill_id, full_path) in skipped_no_class for full_path, _, _ in expanded):
                classless.append(s)
        if not classless:
            continue
        res = class_decision.resolve_leaf(skill_id, str(frame.get("role") or ""), classless, catalog=catalog)
        class_decisions.append(res)
        if res["status"] == "DECIDED" and res.get("choice"):
            chosen_class = str(res["choice"])
            promoted_map: dict[str, tuple[Mapping[str, Any], str, str]] = {}
            for slot_meta in classless:
                for full_path, ctx, mod in _exact_slot_paths(owns_root, str(slot_meta.get("path") or ""), ctx_list, modules_by_ctx, slot_meta.get("repeat")):
                    promoted_map[full_path] = (slot_meta, ctx, mod)
            for skip in list(solved.skipped):
                spath = str(skip.get("path") or "")
                if skip.get("source") == skill_id and spath in promoted_map and "no page class" in str(skip.get("reason") or ""):
                    solved.skipped.remove(skip)
                    slot_meta, ctx, mod = promoted_map[spath]
                    slot_index[spath] = slot_meta
                    solved.nodes.append(
                        {
                            "path": spath,
                            "owner_skill": skill_id,
                            "page_class": chosen_class,
                            "obligation": str(slot_meta.get("obligation") or "mandatory"),
                            "kind": "domain",
                            "wave": _wave_num(slot_meta.get("wave") or frame.get("wave") or domain_wave),
                            "template": slot_template(slot_meta, chosen_class),
                            "inputs": list(frame.get("required_inputs") or ()),
                            "context": ctx,
                            "module": mod,
                            "source": "frame",
                        }
                    )
                    existing_paths.add(spath)
    return class_decisions, slot_index


__all__ = ["Stage2ClassDecision", "apply_user_slot_class_decisions"]
