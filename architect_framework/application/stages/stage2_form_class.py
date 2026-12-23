"""Stage 2 DP-FORM decision engine and rejection-clarification form overrides (SPEC_21 S21.3, SPEC_04 S04.2)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.decision_ladder import DecisionLadder, DecisionPolicy
from architect_framework.application.read_models.plan_summary import plain_form_label
from architect_framework.domain.conditions import PlanFacts, evaluate_condition
from architect_framework.application.stages.stage2_form_guards import (
    CassetteJevTransport,
    CassetteMissError,
    DP_CLASS_ID,
    DP_FORM_ID,
    MAX_FORM_EVIDENCE_QUOTES,
    QUESTION_CLASS_PREFIX,
    VERDICT_SCHEMA,
    assert_forms_fixed_for_approval,
    assert_page_form_fixed,
    cassette_question_key,
    class_requires_form,
    deterministic_option_order,
    evaluate_jev_choice,
    load_catalog,
    reviewer_job_for,
    safe_decision_scope,
)
from architect_framework.application.stages.stage2_preview_summary import node_title_for
from architect_framework.application.stages.stage3_page_validation import language_aliases
from architect_framework.domain.errors import SchemaError
from architect_framework.domain.identity import canonical_json
from architect_framework.domain.ports.contract_port import default_stage_owner

_REJECT_PATTERNS = (
    re.compile(r"^\s*([^:->]+?)\s*(?::|->)\s*(?:use\s+)?([A-Za-z0-9_ .-]+?)\s*$", re.IGNORECASE),
    re.compile(r"^\s*use\s+([A-Za-z0-9_ .-]+?)\s+(?:for|on)\s+([A-Za-z0-9_./ -]+?)\s*$", re.IGNORECASE),
)


def collect_form_evidence_summary(
    node: Mapping[str, Any],
    ledger_modules: Mapping[str, Mapping[str, Any]] | None,
    rejections: Sequence[Mapping[str, Any]] = (),
    *,
    slot: Mapping[str, Any] | None = None,
    max_quotes: int = MAX_FORM_EVIDENCE_QUOTES,
) -> dict[str, Any]:
    """Collect bounded context evidence (fact kinds with file and line, <= 5 quotes) for DP-FORM Rung 2 (S21.3)."""
    context = str(node.get("context") or "")
    evidence_facts: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()
    for mod_name in sorted(ledger_modules or ()):
        mod = (ledger_modules or {})[mod_name]
        if not isinstance(mod, Mapping):
            continue
        if context and mod.get("context_slug") and str(mod.get("context_slug")) != context:
            continue
        for anchor in mod.get("anchors") or ():
            if not isinstance(anchor, Mapping):
                continue
            kind = str(anchor.get("kind") or (mod.get("evidence_tokens") or ["source"])[0])
            file_path = str(anchor.get("file") or "")
            line_no = int(anchor.get("line") or 1)
            quote = str(anchor.get("quote") or anchor.get("text") or anchor.get("summary") or "")[:240]
            sig = (kind, file_path, line_no)
            if sig in seen:
                continue
            seen.add(sig)
            evidence_facts.append({"kind": kind, "file": file_path, "line": line_no, "quote": quote})
            if len(evidence_facts) >= max_quotes:
                break
        if len(evidence_facts) >= max_quotes:
            break
    checklist = [str(item) for item in ((slot or {}).get("checklist") or ()) if str(item).strip()]
    rej_reasons = [str(r.get("reason") or "") for r in rejections if isinstance(r, Mapping) and r.get("reason")]
    return {
        "page_title": str(node.get("title") or node_title_for(str(node.get("path") or ""))),
        "page_path": str(node.get("path") or ""),
        "page_class": str(node.get("page_class") or ""),
        "context": context,
        "slot_checklist": checklist,
        "evidence_facts": evidence_facts[:max_quotes],
        "plan_rejections": rej_reasons,
    }


def _match_form_token(raw_form: str, forms: Mapping[str, Mapping[str, Any]]) -> str | None:
    needle = re.sub(r"[^a-z0-9]+", " ", raw_form.lower()).strip()
    if not needle:
        return None
    for fid in forms:
        if needle == fid.lower() or needle == re.sub(r"[^a-z0-9]+", " ", fid.lower()).strip():
            return str(fid)
    matches: list[str] = []
    aliases_by_fence = language_aliases()
    for fid, fspec in forms.items():
        label = re.sub(r"[^a-z0-9]+", " ", plain_form_label(fid).lower()).strip()
        fence = str((fspec or {}).get("fence") or "").lower()
        aliases = aliases_by_fence.get(fence, {fence}) if fence else set()
        if needle == label or needle in aliases or (label and needle in label.split()):
            matches.append(str(fid))
    return matches[0] if len(matches) == 1 else None


def _node_matches_target(node: Mapping[str, Any], raw_target: str) -> bool:
    target = raw_target.strip().lower()
    if not target:
        return False
    from architect_framework.application.workspace_layout import default_document_prefix  # noqa: PLC0415

    out_prefix = default_document_prefix()
    norm_path = str(node.get("path") or "").replace("\\", "/").lower()
    rel_arch = norm_path[len(out_prefix) :] if norm_path.startswith(out_prefix) else norm_path
    stem = Path(norm_path).stem.lower()
    title = str(node.get("title") or "").strip().lower()
    context = str(node.get("context") or "").strip().lower()
    return target in {norm_path, rel_arch, stem, title, context} or target in stem.replace("-", " ").split()


def parse_form_rejection_overrides(
    rejections: Sequence[Mapping[str, Any]],
    nodes: Sequence[Mapping[str, Any]],
    catalog: Mapping[str, Any],
) -> dict[str, tuple[str, str]]:
    """Extract per-page form overrides from APPROVAL reject clarifications (e.g. ``orders: use SQL``; S21.3)."""
    page_classes = catalog.get("page_classes") or {}
    overrides: dict[str, tuple[str, str]] = {}
    for rej in rejections:
        if not isinstance(rej, Mapping):
            continue
        reason = str(rej.get("reason") or "").strip()
        if not reason:
            continue
        for clause in re.split(r"[;\n]+", reason):
            text = clause.strip()
            if not text:
                continue
            target_str, form_str = "", ""
            m1 = _REJECT_PATTERNS[0].match(text)
            if m1:
                target_str, form_str = m1.group(1).strip(), m1.group(2).strip()
            else:
                m2 = _REJECT_PATTERNS[1].match(text)
                if m2:
                    form_str, target_str = m2.group(1).strip(), m2.group(2).strip()
            if not target_str or not form_str:
                continue
            for node in nodes:
                if not isinstance(node, Mapping) or not _node_matches_target(node, target_str):
                    continue
                cdef = page_classes.get(str(node.get("page_class") or ""))
                forms = cdef.get("forms") if isinstance(cdef, Mapping) else None
                if not isinstance(forms, Mapping) or len(forms) <= 1:
                    continue
                matched_form = _match_form_token(form_str, forms)
                if matched_form:
                    overrides[str(node.get("path") or "")] = (matched_form, reason)
    return overrides


class Stage2FormDecision:
    """DP-FORM: picks an executable contract form per multi-form planned page before APPROVAL (S21.3)."""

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
        return self.contracts_repo.load_file(f"dp/{DP_FORM_ID}.yml")

    def ladder(self, page_path: str = "") -> DecisionLadder:
        return self.ladder_for_scope(safe_decision_scope(page_path, include_hash=True) if page_path else "")

    def ladder_for_scope(self, scope: str = "") -> DecisionLadder:
        dp = self.contract()
        policy = DecisionPolicy(
            DP_FORM_ID,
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
        prefix = f"decide:{DP_FORM_ID}"
        if job_id == prefix:
            return self.ladder_for_scope("")
        if job_id.startswith(f"{prefix}:"):
            return self.ladder_for_scope(job_id[len(prefix) + 1 :])
        return None

    @staticmethod
    def _rung1_rule_form(forms: Mapping[str, Mapping[str, Any]], facts: PlanFacts | None) -> str | None:
        """Return the unique conditional form whose ``when`` holds, or None if 0 or >1 hold (S21.3)."""
        if facts is None:
            return None
        matched: list[str] = []
        for fid, fspec in forms.items():
            spec = fspec or {}
            if str(spec.get("selection_mode") or "rule").strip() != "rule":
                continue
            raw_when = spec.get("when")
            if raw_when is None:
                continue
            when_expr = str(raw_when).strip()
            if not when_expr or when_expr.lower() == "always":
                continue
            if evaluate_condition(when_expr, facts):
                matched.append(str(fid))
        return matched[0] if len(matched) == 1 else None

    def resolve_page(
        self,
        node: Mapping[str, Any],
        *,
        slot: Mapping[str, Any] | None = None,
        facts: PlanFacts | None = None,
        ledger_modules: Mapping[str, Mapping[str, Any]] | None = None,
        rejections: Sequence[Mapping[str, Any]] = (),
        rejection_override: tuple[str, str] | None = None,
        catalog: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve the form of one planned page through Rung 0 (slot) -> clarification -> Rung 1 -> 2 -> 3 -> 4."""
        cat = load_catalog(catalog)
        pclass = str(node.get("page_class") or "")
        path = str(node.get("path") or "")
        cdef = (cat.get("page_classes") or {}).get(pclass)
        forms = cdef.get("forms") if isinstance(cdef, Mapping) else None
        if not isinstance(forms, Mapping) or not forms:
            return {"path": path, "page_class": pclass, "status": "DECIDED", "form": "", "rail": "", "decision_source": "", "assumption": False, "dp_ran": False, "rail_fallback_reason": "", "reasons": []}

        slot_form = str((slot or {}).get("form") or "").strip()
        if slot_form:
            if slot_form not in forms:
                raise SchemaError("ERR-FRAME-INVALID", f"Slot {path!r} declares unknown form {slot_form!r} for page class {pclass!r}.")
            return {"path": path, "page_class": pclass, "status": "DECIDED", "form": slot_form, "rail": "deterministic", "decision_source": "slot", "assumption": False, "dp_ran": False, "rail_fallback_reason": "", "reasons": []}

        if len(forms) == 1:
            only = next(iter(forms))
            return {"path": path, "page_class": pclass, "status": "DECIDED", "form": str(only), "rail": "deterministic", "decision_source": "single_form", "assumption": False, "dp_ran": False, "rail_fallback_reason": "", "reasons": []}

        default_form = str(cdef.get("form_default") or "").strip()
        if not default_form or default_form not in forms:
            raise SchemaError("ERR-FRAME-INVALID", f"Page class {pclass!r} has multiple forms but invalid form_default {default_form!r}.")

        if rejection_override is not None:
            override_form, reason = rejection_override
            if override_form in forms:
                return {"path": path, "page_class": pclass, "status": "DECIDED", "form": override_form, "rail": "human_gate", "decision_source": "person", "assumption": False, "dp_ran": True, "rail_fallback_reason": "", "reasons": [reason]}

        rule_choice = self._rung1_rule_form(forms, facts)
        if rule_choice is not None:
            return {"path": path, "page_class": pclass, "status": "DECIDED", "form": rule_choice, "rail": "deterministic", "decision_source": "deterministic", "assumption": False, "dp_ran": True, "rail_fallback_reason": "", "reasons": []}

        ev_summary = collect_form_evidence_summary(node, ledger_modules, rejections, slot=slot)
        dp = self.contract()
        valid_forms = sorted(str(fid) for fid in forms)
        verified, fallback, _ = evaluate_jev_choice(
            self.workspace_root,
            DP_FORM_ID,
            ev_summary,
            min_confidence=float(dp["min_confidence"]),
            valid_choices=valid_forms,
            evidence=[ev_summary],
            jev_gateway=self.jev_gateway,
            eval_dir=self.eval_dir,
        )
        if verified and verified.get("choice") in forms:
            return {"path": path, "page_class": pclass, "status": "DECIDED", "form": str(verified["choice"]), "rail": "rail_a", "decision_source": "rail_a", "assumption": False, "dp_ran": True, "rail_fallback_reason": "", "reasons": []}

        if self.reviewer_rail:
            subject = hashlib.sha256(canonical_json(ev_summary).encode("utf-8")).hexdigest()
            cands = [{"key": fid, "label": plain_form_label(fid), "detail": str((forms[fid] or {}).get("describe") or "")} for fid in valid_forms]
            ladder = self.ladder(path)
            rec = ladder.record()
            if rec and rec.get("subject_sha256") == subject:
                if rec.get("status") == "DECIDED":
                    chosen = str(rec.get("choice") or default_form)
                    src = str(rec.get("decision_source") or rec.get("rail") or "rail_b")
                    return {"path": path, "page_class": pclass, "status": "DECIDED", "form": chosen, "rail": str(rec.get("rail") or src), "decision_source": src, "assumption": src == "default", "dp_ran": True, "rail_fallback_reason": str(rec.get("rail_fallback_reason") or fallback or ""), "reasons": list(rec.get("reasons") or ())}
                if rec.get("status") == "ESCALATED_TO_HUMAN":
                    return {"path": path, "page_class": pclass, "status": "DECIDED", "form": default_form, "rail": "default", "decision_source": "default", "assumption": True, "dp_ran": True, "rail_fallback_reason": str(rec.get("rail_fallback_reason") or fallback or ""), "reasons": list(rec.get("reasons") or ())}
            outcome = ladder.resolve(subject, cands, verified=None, rail_fallback_reason=fallback, evidence=[{**ev_summary, "form_default": default_form}])
            if outcome.status == "NEEDS_REVIEWER":
                return {
                    "dp_id": DP_FORM_ID, "path": path, "page_class": pclass, "planes": [path], "status": "NEEDS_REVIEWER",
                    "form": "", "rail": None, "decision_source": "", "assumption": False, "dp_ran": True,
                    "rail_fallback_reason": str(fallback or ""), "reasons": list(outcome.reasons),
                    "job": reviewer_job_for(
                        self.workspace_root, self.aaf_dir, self.contracts_repo, DP_FORM_ID, dp,
                        str(outcome.job_id or f"decide:{DP_FORM_ID}"), outcome.candidates,
                        {"page_path": path, "page_class": pclass, "evidence": ev_summary, "form_default": default_form},
                    ),
                }

        return {"path": path, "page_class": pclass, "status": "DECIDED", "form": default_form, "rail": "default", "decision_source": "default", "assumption": True, "dp_ran": True, "rail_fallback_reason": str(fallback or ""), "reasons": ["assumed default form"]}

    def accept_verdict(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Accept a Rail B reviewer verdict for DP-FORM; abstain/invalid settles to Rung 4 form_default (never NEEDS_HUMAN)."""
        ladder = self.ladder_for_job(job_id)
        if ladder is None:
            raise ValueError(f"no reviewer job {job_id!r} is pending for {DP_FORM_ID}")
        rec_before = ladder.record() or {}
        ev = (rec_before.get("evidence") or [{}])[0] if rec_before.get("evidence") else {}
        path = str(ev.get("page_path") or "")
        pclass = str(ev.get("page_class") or "")
        default_form = str(ev.get("form_default") or "")
        outcome = ladder.accept_verdict(job_id, agent_id, payload)
        if outcome.status == "DECIDED":
            return {"dp_id": DP_FORM_ID, "path": path, "page_class": pclass, "status": "DECIDED", "form": str(outcome.choice or ""), "rail": "rail_b", "decision_source": "rail_b", "assumption": False, "reasons": []}
        fallback_form = default_form or str((load_catalog().get("page_classes") or {}).get(pclass, {}).get("form_default") or "")
        if not fallback_form:
            raise SchemaError("ERR-FRAME-INVALID", f"DP-FORM has no valid form_default for page class {pclass!r}.")
        subject = str(rec_before.get("subject_sha256") or "")
        ladder.resolve(
            subject,
            outcome.candidates,
            verified={"choice": fallback_form, "rail": "default", "decision_source": "default", "evidence": [ev]},
            rail_fallback_reason=outcome.rail_fallback_reason or None,
        )
        return {"dp_id": DP_FORM_ID, "path": path, "page_class": pclass, "status": "DECIDED", "form": fallback_form, "rail": "default", "decision_source": "default", "assumption": True, "reasons": list(outcome.reasons)}

    def resolve_plan_nodes(
        self,
        nodes: Sequence[Mapping[str, Any]],
        *,
        ledger_modules: Mapping[str, Mapping[str, Any]] | None,
        level: str,
        rejections: Sequence[Mapping[str, Any]] = (),
        slot_index: Mapping[str, Mapping[str, Any]] | None = None,
        catalog: Mapping[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Resolve DP-FORM across all planned nodes; persist DP-FORM summary via DecisionLadder (single-writer)."""
        cat = load_catalog(catalog)
        overrides = parse_form_rejection_overrides(rejections, nodes, cat)
        updated: list[dict[str, Any]] = []
        assumptions: list[dict[str, Any]] = []
        open_decisions: list[dict[str, Any]] = []
        settled_records: list[dict[str, Any]] = []

        for raw in nodes:
            node = dict(raw)
            ctx = str(node.get("context") or "")
            tokens: set[str] = set()
            mod_count = 0
            for mod in (ledger_modules or {}).values():
                if not isinstance(mod, Mapping):
                    continue
                if not ctx or not mod.get("context_slug") or str(mod.get("context_slug")) == ctx:
                    mod_count += 1
                    tokens.update(str(t) for t in (mod.get("evidence_tokens") or ()))
            facts = PlanFacts(mod_count or 1, frozenset(tokens), level)
            path = str(node.get("path") or "")
            res = self.resolve_page(
                node,
                slot=(slot_index or {}).get(path),
                facts=facts,
                ledger_modules=ledger_modules,
                rejections=rejections,
                rejection_override=overrides.get(path),
                catalog=cat,
            )
            if res["status"] != "DECIDED":
                open_decisions.append(res)
                node["form"] = ""
                node["form_source"] = ""
                node["form_assumption"] = False
            else:
                node["form"] = str(res["form"])
                node["form_source"] = str(res["decision_source"])
                node["form_assumption"] = bool(res["assumption"])
                if res.get("dp_ran"):
                    settled_records.append(
                        {
                            "path": path, "page_class": str(node.get("page_class") or ""), "form": str(res["form"]),
                            "rail": str(res["rail"]), "decision_source": str(res["decision_source"]), "assumption": bool(res["assumption"]),
                        }
                    )
                if res["assumption"]:
                    title = str(node.get("title") or node_title_for(path))
                    assumptions.append(
                        {
                            "id": f"form:{path}", "subject": path, "page_class": str(node.get("page_class") or ""),
                            "form": str(res["form"]), "recorded_by": "form_default",
                            "summary": f"Assumed {plain_form_label(str(res['form']))} form for {title}",
                        }
                    )
            updated.append(node)

        if settled_records and not open_decisions:
            summary_subject = hashlib.sha256(canonical_json(settled_records).encode("utf-8")).hexdigest()
            top_source = next(
                (src for src in ("person", "rail_a", "rail_b", "deterministic", "default") if any(r["decision_source"] == src for r in settled_records)),
                "default",
            )
            top_rail = "human_gate" if top_source == "person" else top_source
            self.ladder().resolve(
                summary_subject,
                [{"key": r["form"], "label": plain_form_label(r["form"])} for r in settled_records],
                verified={
                    "choice": f"{len(settled_records)} page forms fixed",
                    "rail": top_rail,
                    "decision_source": top_source,
                    "evidence": settled_records,
                },
            )
        return updated, assumptions, open_decisions


__all__ = [
    "CassetteJevTransport",
    "CassetteMissError",
    "DP_CLASS_ID",
    "DP_FORM_ID",
    "MAX_FORM_EVIDENCE_QUOTES",
    "QUESTION_CLASS_PREFIX",
    "Stage2FormDecision",
    "assert_forms_fixed_for_approval",
    "assert_page_form_fixed",
    "cassette_question_key",
    "class_requires_form",
    "collect_form_evidence_summary",
    "deterministic_option_order",
    "evaluate_jev_choice",
    "load_catalog",
    "parse_form_rejection_overrides",
    "reviewer_job_for",
]
