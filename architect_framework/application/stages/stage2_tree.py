"""Stage 2 Two-Phase Document Tree Planner & Materializer (TREE-001, TREE-002, E2E-01, E2E-25).

The plan is solved from the selected frames and the global skeleton (stage2_solver); nothing is spelled here.

Invariants:
1. Preview in .aaf/tree-preview.json; zero writes to architecture/** prior to human approval.
2. A frame without a specialist payload is EMPTY_FRAME, not an active skill match.
3. Node contract envelope: owner_skill_state, capability_state, required_specialist_level, fallback_mode.
4. User files and unowned trees are preserved idempotently without destructive overwrite.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from architect_framework.domain.identity import canonical_json, workspace_id_for
from architect_framework.domain.models.agent_roles import ROLE_TOKENS

from architect_framework.application import ports as app_ports
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.plan_approval import approval_error, approval_fields
from architect_framework.application.read_models.plan_summary import count_plan_work
from architect_framework.application.stages.stage2_allocation import rebalance_allocations, write_plan_allocation
from architect_framework.application.stages.stage2_decision import ACTIVATE, Stage2Decision
from architect_framework.application.stages.stage2_form_class import assert_forms_fixed_for_approval
from architect_framework.application.stages.stage2_materialize import materialize_nodes
from architect_framework.application.stages.stage2_preview_summary import (
    PREVIEW_SCHEMA_VERSION,
    frames_with_catalog_origins,
    node_title_for,
    resolve_node_sections,
    summarize_preview_sections,
)
from architect_framework.application.stages.stage2_solver import PlanInputs, solve_plan
from architect_framework.domain.errors import PipelineError, SecurityError


@dataclass(frozen=True)
class PlannedNode:
    """Planned architecture document node with owner grants and capability routing."""

    path: str
    owner_skill: str
    page_class: str
    obligation: str = ""
    kind: str = ""
    context: str = ""
    module: str = ""
    source: str = "skeleton"  # skeleton | frame
    owner_skill_state: str = "ACTIVE"  # ACTIVE | EMPTY_FRAME
    contract_origin: str = "global_skeleton"  # global_skeleton | free_frame
    capability_state: str = "available"  # available | fallback
    required_specialist_level: str = "L1"  # L1 | L2
    fallback_mode: str = "neutral_b_template"
    status: str = "planned"
    wave: int = 0
    template: str = ""
    inputs: list[str] = field(default_factory=list)
    variant: str | None = None
    assumption: bool = False
    title: str = ""
    sections: list[str] = field(default_factory=list)
    section_count: int = 0
    clause_ids: list[str] = field(default_factory=list)
    clause_count: int = 0
    overflow_of: str | None = None
    form: str = ""
    form_source: str = ""
    form_assumption: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TreePreview:
    """Complete in-memory Tree Preview before human approval."""

    run_id: str
    profile: str
    nodes: list[PlannedNode]
    approved: bool = False
    generated_at: str = ""
    ledger_sha256: str = ""
    digest: str = ""
    inputs: dict[str, Any] = field(default_factory=dict)
    skipped: list[dict[str, str]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    workspace_id: str = ""
    schema_version: str = PREVIEW_SCHEMA_VERSION
    catalog_digest: str = ""
    section_count: int = 0
    totals: dict[str, Any] = field(default_factory=dict)
    deferred: list[dict[str, str]] = field(default_factory=list)
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    selected_tasks: list[dict[str, Any]] = field(default_factory=list)
    dropped_tasks: list[dict[str, str]] = field(default_factory=list)
    variants: dict[str, Any] = field(default_factory=dict)
    assumptions: list[dict[str, Any]] = field(default_factory=list)
    unresolved: list[dict[str, Any]] = field(default_factory=list)
    plan_allocation: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version, "run_id": self.run_id, "profile": self.profile,
            "catalog_digest": self.catalog_digest, "node_count": len(self.nodes), "section_count": self.section_count,
            "totals": self.totals, "nodes": [n.to_dict() for n in self.nodes], "deferred": self.deferred,
            "alternatives": self.alternatives, "selected_tasks": self.selected_tasks, "dropped_tasks": self.dropped_tasks,
            "variants": self.variants, "assumptions": self.assumptions, "unresolved": self.unresolved,
            "plan_allocation": self.plan_allocation, "approved": self.approved, "generated_at": self.generated_at,
            "ledger_sha256": self.ledger_sha256, "digest": self.digest, "inputs": self.inputs,
            "skipped": self.skipped, "decisions": self.decisions,
            "workspace_id": self.workspace_id,
        }


def plan_digest(plan: Mapping[str, Any]) -> str:
    """Digest of every input determining the plan, including deferred slots, variants, catalog, decisions, and allocation."""
    keys = (
        "schema_version", "catalog_digest", "ledger_sha256", "nodes", "profile", "inputs",
        "skipped", "deferred", "decisions", "variants", "assumptions", "unresolved",
        "selected_tasks", "dropped_tasks", "alternatives", "plan_allocation",
    )
    return hashlib.sha256(canonical_json({key: plan.get(key) for key in keys}).encode("utf-8")).hexdigest()


class Stage2TreePlannerService:
    """Plans document tree in two phases: preview first, materialization after human approval."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        frame_catalog: app_ports.FrameCatalogPort | None = None,
        jev_gateway: app_ports.JevGatewayPort | None = None,
        reviewer_rail: bool = False,
        form_reviewer_rail: bool = False,
        asset_resolver: app_ports.AssetResolverPort | None = None,
        harness_id: str | None = None,
        eval_dir: Path | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.frame_catalog = frame_catalog or app_ports.get_frame_catalog()
        self.jev_gateway = jev_gateway or app_ports.get_jev_gateway()
        self.asset_resolver = asset_resolver or app_ports.get_asset_resolver()
        self.harness_id = harness_id
        self.eval_dir = eval_dir
        self.form_reviewer_rail = form_reviewer_rail
        self.layout = layout_for(self.workspace_root)
        self.aaf_dir = self.layout.aaf_dir
        ensure_aaf_dir(self.aaf_dir)
        self.preview_file = self.layout.path("tree_preview")
        self.key_provider = KeyProvider.get_run_key()
        self.decision = Stage2Decision(
            self.workspace_root,
            self.aaf_dir,
            contracts_repo=self.contracts_repo,
            reviewer_rail=reviewer_rail,
            jev_gateway=self.jev_gateway,
            form_reviewer_rail=form_reviewer_rail,
            eval_dir=eval_dir,
        )

    def assert_no_unapproved_writes(self) -> None:
        """Asserts NO unapproved architecture files were written prior to approval."""
        if not self.preview_file.exists():
            return
        try:
            preview_data = json.loads(self.preview_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return

        if not preview_data.get("approved"):
            from architect_framework.application.stages.repair_impact import iter_architecture_pages

            planned_paths = {n["path"].replace("\\", "/") for n in preview_data.get("nodes", [])}
            for p in iter_architecture_pages(self.workspace_root):
                if p.stat().st_size > 0 and p.relative_to(self.workspace_root).as_posix() in planned_paths:
                    rel = p.relative_to(self.workspace_root).as_posix()
                    raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unapproved architecture write detected prior to human gate: {rel}")

    def _solver_inputs(
        self, passport: Mapping[str, Any] | None, contexts: list[str] | str, profile: str, ledger_doc: Mapping[str, Any]
    ) -> PlanInputs:
        tokens = ROLE_TOKENS
        derived = self.frame_catalog.derived()
        skeleton = derived.get("skeleton") or {}
        ctx_list = [contexts] if isinstance(contexts, str) else list(contexts or [])
        raw_variants = (passport or {}).get("variants")
        modules = {
            k: dict(v) if isinstance(v, Mapping) else v
            for k, v in (ledger_doc.get("modules") or {}).items()
        }
        audit_path = self.layout.path("harvest_audit_report")
        if audit_path.is_file():
            try:
                audit_doc = json.loads(audit_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                audit_doc = {}
            if isinstance(audit_doc, Mapping) and audit_doc.get("audit_passed") is True:
                known_contexts = sorted(set(ctx_list))
                for item in audit_doc.get("verified_evidence") or ():
                    if not isinstance(item, Mapping):
                        continue
                    kind = str(item.get("kind") or "").strip()
                    if not kind:
                        continue
                    ctx = str(item.get("context_slug") or "").strip() or None
                    if ctx:
                        if ctx not in modules:
                            modules[ctx] = {"context_slug": ctx, "evidence_tokens": []}
                        targets = [modules[ctx]]
                    else:
                        for c_slug in known_contexts:
                            if not any(isinstance(m, Mapping) and m.get("context_slug") == c_slug for m in modules.values()):
                                modules[c_slug] = {"context_slug": c_slug, "evidence_tokens": []}
                        targets = list(modules.values())
                    for mod in targets:
                        if not isinstance(mod, dict):
                            continue
                        existing = [str(t) for t in mod.get("evidence_tokens") or []]
                        if kind not in existing:
                            existing.append(kind)
                            mod["evidence_tokens"] = existing
        return PlanInputs(
            frames=self.frame_catalog.frame_projection().get("frames") or [],
            skeleton={**skeleton, "catalog": derived.get("catalog"), "manifest": derived.get("manifest")},
            role_tokens={str(k): str(v) for k, v in tokens.items()},
            selected_skills=[str(s["skill_id"]) for s in (passport or {}).get("skills") or [] if s.get("skill_id")],
            contexts=sorted(set(ctx_list)),
            ledger_modules=modules,
            level=profile,
            workspace_root=self.workspace_root,
            variants=raw_variants if isinstance(raw_variants, Mapping) else None,
            catalog_digest=str(derived.get("catalog_digest") or ""),
        )

    @staticmethod
    def _node_from(
        entry: Mapping[str, Any],
        frames: Mapping[str, Mapping[str, Any]],
        asset_resolver: Any = None,
        section_cache: dict[tuple[str, str, str], list[str]] | None = None,
    ) -> PlannedNode:
        frame = frames.get(str(entry["owner_skill"]))
        specialist = bool(frame and (frame.get("capabilities") or {}).get("specialist_payload"))
        fields: dict[str, Any] = {
            k: entry[k] for k in ("path", "owner_skill", "page_class", "obligation", "kind", "context", "module", "source")
        }
        sections = resolve_node_sections(entry, frames, asset_resolver, section_cache if section_cache is not None else {})
        clause_ids = [str(c) for c in (entry.get("clause_ids") or ()) if c]
        fields.update(
            wave=int(entry.get("wave") or 0), template=str(entry.get("template") or ""),
            inputs=list(entry.get("inputs") or ()),
            variant=str(entry["variant"]) if entry.get("variant") is not None else None,
            assumption=bool(entry.get("assumption")), title=node_title_for(str(entry["path"])),
            sections=sections, section_count=len(sections), clause_ids=clause_ids,
            clause_count=len(clause_ids), overflow_of=str(entry["overflow_of"]) if entry.get("overflow_of") else None,
            form=str(entry.get("form") or ""), form_source=str(entry.get("form_source") or ""),
            form_assumption=bool(entry.get("form_assumption")),
        )
        if frame is None or "capabilities" not in frame:
            return PlannedNode(**fields)
        if specialist:
            return PlannedNode(**fields, contract_origin="free_frame", required_specialist_level="L2", fallback_mode="specialist_pack")
        return PlannedNode(**fields, owner_skill_state="EMPTY_FRAME", contract_origin="free_frame", capability_state="fallback")

    def _plane_decisions(self, passport: Mapping[str, Any] | None, inputs: PlanInputs) -> tuple[list[dict[str, Any]], set[str]]:
        """DP-05 for the planes no verified rule stands behind: its state, and the planes the plan must hold back."""
        valid = {str(f["skill_id"]) for f in inputs.frames if f.get("kind") == "domain" and (f.get("availability") or {}).get("contract") == "VALID"}
        planes = [s for s in dict.fromkeys(inputs.selected_skills) if s in valid]
        state = self.decision.resolve(passport, planes)
        if state is None:
            return [], set()
        open_planes = set(state["planes"])
        return [state], set() if state["choice"] == ACTIVATE else open_planes

    def _open_planes(self) -> list[str]:
        data = json.loads(self.preview_file.read_text(encoding="utf-8"))
        return [p for d in data.get("decisions") or [] for p in d.get("planes") or []]

    def accept_decision_verdict(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Rail B: the reviewer's verdict on Stage 2 decisions. Returns the state of the decision."""
        res = self.decision.accept_verdict(job_id, agent_id, payload)
        return res if isinstance(res, dict) else self.decision.state(res, self._open_planes())

    def answer_decision(self, answer: str, *, question_id: str = "") -> dict[str, Any]:
        """The person's answer to an open Stage 2 decision. Preview again to apply it."""
        res = self.decision.accept_human(answer, question_id=question_id)
        return res if isinstance(res, dict) else self.decision.state(res, self._open_planes())

    def plan_tree(
        self,
        run_id: str = "run-default",
        passport: dict[str, Any] | None = None,
        candidate_contexts: list[str] | None = None,
        profile: str = "standard",
    ) -> TreePreview:
        """Phase 1: solve the plan from the frames and the skeleton into .aaf/tree-preview.json (NO writes to architecture/**)."""
        ledger_path = self.layout.path("canonical_ledger")
        ledger_doc: dict[str, Any] = {}
        if ledger_path.is_file() and not ledger_path.is_symlink():
            try:
                loaded = json.loads(ledger_path.read_text(encoding="utf-8"))
                ledger_doc = loaded if isinstance(loaded, dict) else {}
            except (OSError, ValueError):
                ledger_doc = {}
        ctxs = [candidate_contexts] if isinstance(candidate_contexts, str) else list(candidate_contexts or [])
        inputs = self._solver_inputs(passport, ctxs, profile, ledger_doc)
        decisions, held = self._plane_decisions(passport, inputs)
        solved = solve_plan(replace(inputs, selected_skills=[s for s in inputs.selected_skills if s not in held]))
        solved.skipped.extend({"source": plane, "reason": "DP-05: the plane is not activated (undecided or omitted)"} for plane in sorted(held))
        decisions.extend(getattr(solved, "decisions", []))
        ledger_clauses = [c for c in (ledger_doc.get("normative_clauses") or ledger_doc.get("clauses") or []) if isinstance(c, Mapping)]
        frames = frames_with_catalog_origins(inputs.frames, (inputs.skeleton or {}).get("catalog"))
        roots = ((inputs.skeleton or {}).get("manifest") or {}).get("roots") or []
        bundled_root = str(roots[0].get("path") or "") if roots and isinstance(roots[0], Mapping) else ""
        class_dec, slot_index = self.decision.resolve_user_slot_classes(
            solved, inputs, frames, ledger_doc.get("modules"), bundled_root=bundled_root
        )
        solved.nodes, plan_allocation = rebalance_allocations(solved.nodes, ledger_clauses)
        form_dec, form_asm = self.decision.resolve_node_forms(
            solved, inputs, ledger_doc.get("modules"), slot_index=slot_index
        )
        decisions.extend(class_dec)
        decisions.extend(form_dec)
        section_cache: dict[tuple[str, str, str], list[str]] = {}
        nodes = [self._node_from(entry, frames, self.asset_resolver, section_cache) for entry in solved.nodes]

        now_iso = datetime.now(timezone.utc).isoformat()
        # AAF-P2/RG-003b: the preview is digest-bound to the canonical ledger it
        # consumed, so downstream approval/verification can prove the exact inputs.
        ledger_sha256 = str(ledger_doc.get("ledger_sha256") or "")
        catalog_digest = str(getattr(solved, "catalog_digest", "") or inputs.catalog_digest or "")
        variants = dict(getattr(solved, "variants", None) or {})
        node_dicts = [node.to_dict() for node in nodes]
        work_counts = count_plan_work(
            node_dicts, solved.skipped,
            derived={"skeleton": inputs.skeleton, "catalog": (inputs.skeleton or {}).get("catalog")},
            contracts_repo=self.contracts_repo, workspace_root=self.workspace_root, harness_id=self.harness_id,
        )
        summary = summarize_preview_sections(
            node_dicts, solved.skipped, decisions, passport, variants, frames, inputs.selected_skills, work_counts=work_counts
        )
        summary["totals"]["clauses"] = plan_allocation["clause_count"]
        summary["totals"]["unallocated"] = plan_allocation["unallocated_count"]
        section_count = int(summary["totals"]["sections"])
        summary["assumptions"].extend(form_asm)
        plan_inputs = {"skills": list(inputs.selected_skills), "contexts": list(inputs.contexts)}
        self.decision.apply_rejection_context(plan_inputs, summary["assumptions"])
        preview_digest = plan_digest(
            {
                "schema_version": PREVIEW_SCHEMA_VERSION, "catalog_digest": catalog_digest,
                "ledger_sha256": ledger_sha256, "nodes": node_dicts, "profile": profile,
                "inputs": plan_inputs, "skipped": solved.skipped, "deferred": summary["deferred"],
                "decisions": decisions, "variants": variants, "assumptions": summary["assumptions"],
                "unresolved": summary["unresolved"], "selected_tasks": summary["selected_tasks"],
                "dropped_tasks": summary["dropped_tasks"], "alternatives": summary["alternatives"],
                "plan_allocation": plan_allocation,
            }
        )
        preview = TreePreview(
            run_id=run_id, profile=profile, nodes=nodes, approved=False, generated_at=now_iso,
            ledger_sha256=ledger_sha256, digest=preview_digest, inputs=plan_inputs, skipped=solved.skipped,
            decisions=decisions, workspace_id=workspace_id_for(self.workspace_root),
            schema_version=PREVIEW_SCHEMA_VERSION, catalog_digest=catalog_digest, section_count=section_count,
            totals=summary["totals"], deferred=summary["deferred"], alternatives=summary["alternatives"],
            selected_tasks=summary["selected_tasks"], dropped_tasks=summary["dropped_tasks"],
            variants=variants, assumptions=summary["assumptions"], unresolved=summary["unresolved"],
            plan_allocation=plan_allocation,
        )

        # Invariant: write preview to .aaf/tree-preview.json; NO files written to architecture/**
        write_plan_allocation(self.workspace_root, plan_allocation)
        atomic_write(self.preview_file, json.dumps(preview.to_dict(), indent=2))
        InteractionService(self.workspace_root).expire_stale_approvals(preview_digest)
        self.assert_no_unapproved_writes()
        return preview

    def handle_approval_action(
        self,
        action: str,
        profile: str = "standard",
        *,
        approval_answer: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Handles approval actions; approve needs the person's recorded `approve` answer to the request over this plan's digest."""
        if not self.preview_file.exists():
            raise PipelineError("ERR-TREE-PREVIEW-MISSING", "Tree preview missing; run plan_tree first.")

        data = json.loads(self.preview_file.read_text(encoding="utf-8"))

        if action == "stop":
            return {"status": "STOPPED", "approved": False}

        if action.startswith("switch:"):
            new_profile = action.split(":", 1)[1]
            self.plan_tree(run_id=data.get("run_id", "run-default"), profile=new_profile)
            return {"status": "PROFILE_SWITCHED", "profile": new_profile, "approved": False}

        if action == "approve":
            if not isinstance(data.get("nodes"), list) or not data.get("nodes"):
                raise SecurityError("ERR-TREE-APPROVAL-INVALID", "Cannot approve an empty or malformed plan. Recovery: preview the plan again.")
            self._assert_decided_and_intact(data)
            if not isinstance(approval_answer, Mapping):
                raise SecurityError(
                    "ERR-TREE-NOT-APPROVED",
                    "The plan has no recorded approval: it is approved by the person's answer to the approval request. "
                    "Recovery: answer the open approval request with the approve option.",
                )
            claimed = {**data, "approved": True, **approval_fields(approval_answer)}
            self._assert_approved(claimed)
            if data.get("approved") is True and data.get("approval_request_id") == claimed["approval_request_id"]:
                return {"status": "APPROVED", "approved": True, "ready_for_stage3": True}
            data.update(claimed)
            data["approved_at"] = datetime.now(timezone.utc).isoformat()
            data.pop("approval_signature", None)
            canonical = canonical_json(data)
            data["approval_signature"] = self.key_provider.sign(canonical)
            atomic_write(self.preview_file, json.dumps(data, indent=2, ensure_ascii=False))

            return {
                "status": "APPROVED",
                "approved": True,
                "ready_for_stage3": True,
            }

        raise PipelineError("ERR-UNKNOWN-ACTION", f"Unrecognized tree approval action: {action}")

    def assert_approvable(self) -> None:
        """Raise unless the previewed plan can be approved now: no open decision, and the plan still matches its digest."""
        if not self.preview_file.exists():
            raise PipelineError("ERR-TREE-PREVIEW-MISSING", "Tree preview missing; run plan_tree first.")
        self._assert_decided_and_intact(json.loads(self.preview_file.read_text(encoding="utf-8")))

    def current_digest(self) -> str | None:
        try:
            data = json.loads(self.preview_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return str(data.get("digest")) if isinstance(data, dict) and data.get("digest") else None

    def approved_request_id(self) -> str | None:
        """The request whose `approve` answer the previewed plan is approved by, if it is approved."""
        try:
            data = json.loads(self.preview_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(data, dict) and data.get("approved") is True:
            return str(data.get("approval_request_id") or "") or None
        return None

    def _assert_decided_and_intact(self, data: Mapping[str, Any]) -> None:
        open_decisions = [d["dp_id"] for d in data.get("decisions") or [] if d.get("status") != "DECIDED"]
        if open_decisions:
            raise SecurityError(
                "ERR-TREE-DECISION-OPEN",
                f"Decision {', '.join(open_decisions)} is still open, so the plan cannot be approved. "
                "Recovery: let the reviewer job answer it or answer the question yourself, then preview the plan again.",
            )
        assert_forms_fixed_for_approval(data)
        if plan_digest(data) != data.get("digest"):
            raise SecurityError(
                "ERR-TREE-DIGEST-MISMATCH",
                "The plan no longer matches its digest, so it was edited after it was previewed. "
                f"Recovery: discard {self.layout.rel('tree_preview')}, preview the plan again and approve the new digest.",
            )

    def _assert_approved(self, data: Mapping[str, Any]) -> None:
        refusal = approval_error(self.workspace_root, data)
        if refusal is not None:
            raise SecurityError(
                "ERR-TREE-NOT-APPROVED", f"{refusal[0].upper()}{refusal[1:]}. Recovery: answer the open approval request for the current plan."
            )

    def materialize_approved(self) -> dict[str, Any]:
        """Write the approved plan into ``architecture/**``: only after the approval still verifies, and only new pages."""
        if not self.preview_file.exists():
            raise PipelineError("ERR-TREE-PREVIEW-MISSING", "Tree preview missing; run plan_tree first.")
        data = json.loads(self.preview_file.read_text(encoding="utf-8"))
        if data.get("approved") is not True:
            raise SecurityError("ERR-TREE-NOT-APPROVED", "The plan is not approved. Recovery: approve the previewed digest through the host first.")
        self._assert_decided_and_intact(data)
        self._assert_approved(data)
        created, preserved = materialize_nodes(self.workspace_root, data["nodes"], self.aaf_dir)
        if created:
            RevisionStore(layout_for(self.workspace_root), str(data.get("run_id") or "") or None).record_runtime_files(
                self.workspace_root, created, reason="materialize"
            )
        receipt_path = self.aaf_dir / "materialization.json"
        try:
            previous = json.loads(receipt_path.read_text(encoding="utf-8")).get("owned") or []
        except (OSError, ValueError):
            previous = []
        owned = sorted(set(previous) | set(created))
        atomic_write(receipt_path, json.dumps({"plan_digest": data["digest"], "owned": owned}, indent=2))
        return {
            "status": "MATERIALIZED",
            "approved": True,
            "plan_digest": data["digest"],
            "materialized_nodes": created,
            "preserved_existing": preserved,
        }

    def approve_and_materialize(
        self,
        *,
        approval_answer: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Approve and materialize only after the person's recorded approval of the current plan digest."""
        self.handle_approval_action("approve", approval_answer=approval_answer)
        return self.materialize_approved()


Stage2TreePlanner = Stage2TreePlannerService

__all__ = ["PlannedNode", "Stage2TreePlanner", "Stage2TreePlannerService", "TreePreview", "plan_digest"]
