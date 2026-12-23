"""Stage 3 Wave Authoring Service (AUTH-001, AUTH-002, E2E-13, E2E-14).

Invariants:
1. Owner write scopes: agent may only write to assigned path boundaries.
2. Minted lease ticket required for job dispatch and verification.
3. Template identity resolution: neutral templates resolved by identity with zero cross-page-class fallback.
4. Page blueprint validation: enforces template-derived H2 sections in order (S17.3/S09.5), diagram grammars, and reference leak hygiene before atomic commit.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application import ports as app_ports
from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.change.section_patch import rework_metadata_for_page
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.dispatch_strategy import harness_descriptor, render_dispatch
from architect_framework.application.dispatch_strategy import max_parallel as descriptor_max_parallel
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.context_broker import SkillContextBroker
from architect_framework.application.kernel.lease_manager import LeaseManager, LeaseTicket
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.observability import new_trace_id
from architect_framework.application.observability_store import run_trace_id_for
from architect_framework.application.runtime_defaults import MAX_PAGES_PER_BATCH as MAX_PAGES_PER_BATCH
from architect_framework.application.runtime_defaults import setting
from architect_framework.application.stages.stage2_allocation import slot_lookup_path
from architect_framework.application.stages.stage3_envelope import assemble_envelope, snapshot, wave_write_scopes
from architect_framework.application.stages.stage3_graph import TaskNode, build_task_graph, plan_waves
from architect_framework.application.stages.stage3_page_links import validate_page_links_and_ids
from architect_framework.application.stages.stage3_page_structure import is_non_prose_node
from architect_framework.application.stages.stage3_pointer_prompt import (
    MAX_SUBAGENT_PROMPT_CHARS,
    build_pointer_prompt,
    render_task_envelope_instructions,
)
from architect_framework.application.stages.stage3_wave_audit import (
    audit_wave_scopes_for_jobs,
    validate_page_blueprint_doc,
)
from architect_framework.application.stages.stage3_wave_budget import (
    aggregate_wave_reports,
    build_wave_budget_report,
    envelope_job_row,
    reconstruct_wave_reports_from_jobs_dir,
    resolve_frame_contract_text,
    resolve_slot_for_node,
    update_wave_reports_with_dispatch,
    validate_wave_batch_size,
)
from architect_framework.application.stages.stage3_wave_commit import (
    authored_pages as authored_pages,
)
from architect_framework.application.stages.stage3_wave_commit import (
    commit_wave_job_output,
)
from architect_framework.application.stages.stage3_wave_commit import (
    committed_digests as committed_digests,
)
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import BridgeError, SchemaError


def _find_contracts_root(workspace_root: Path) -> Path:
    if (workspace_root / "contracts" / "index.yml").exists():
        return workspace_root
    cwd = Path.cwd().resolve()
    if (cwd / "contracts" / "index.yml").exists():
        return cwd
    for parent in list(workspace_root.parents) + list(cwd.parents) + list(Path(__file__).resolve().parents):
        if (parent / "contracts" / "index.yml").exists():
            return parent
    return workspace_root


@dataclass(frozen=True)
class WaveJob:
    """Subagent wave job with lease ticket and assigned write scope."""

    job_id: str
    wave_id: str
    target_path: str
    agent_id: str
    page_class: str
    template_identity: str
    write_scopes: list[str]
    lease_ticket: LeaseTicket
    target_sections: list[str] | None = None
    base_revision: str | None = None
    trace_id: str | None = None
    run_trace_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out = {
            "job_id": self.job_id,
            "wave_id": self.wave_id,
            "target_path": self.target_path,
            "agent_id": self.agent_id,
            "page_class": self.page_class,
            "template_identity": self.template_identity,
            "write_scopes": self.write_scopes,
            "lease_ticket": asdict(self.lease_ticket),
        }
        if self.target_sections is not None:
            out["target_sections"] = list(self.target_sections)
        if self.base_revision is not None:
            out["base_revision"] = self.base_revision
        if self.trace_id is not None:
            out["trace_id"] = self.trace_id
        if self.run_trace_id is not None:
            out["run_trace_id"] = self.run_trace_id
        return out


class Stage3WaveAuthoringService:
    """Coordinates wave batches, resolves templates, authors jobs, and validates page blueprints."""

    def __init__(
        self,
        workspace_root: Path | str,
        lease_mgr: LeaseManager | None = None,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        context_broker: SkillContextBroker | None = None,
        asset_resolver: app_ports.AssetResolverPort | None = None,
        frame_catalog: Any = None,
        harness_id: str | None = None,
        max_parallel: int | None = None,
        deferred_slots: list[dict[str, str]] | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.lease_mgr = lease_mgr or LeaseManager()
        self.context_broker = context_broker or SkillContextBroker()
        self.asset_resolver = asset_resolver if asset_resolver is not None else app_ports.get_asset_resolver()
        self.layout = layout_for(self.workspace_root)
        self.aaf_dir = self.layout.aaf_dir
        ensure_aaf_dir(self.aaf_dir)
        self.jobs_dir = self.layout.path("jobs_dir")
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.frame_catalog = frame_catalog
        self.harness_id = harness_id
        self._max_parallel = max_parallel
        self._batch_size = setting("max_pages_per_batch")
        self._token_budget = SkillContextBroker.default_token_budget()
        self.deferred_slots = list(deferred_slots or [])
        self.task_graph: list[TaskNode] = []
        self._dispatch = DispatchPlan(self.layout, self.contracts_repo)
        self._clauses: list[dict[str, Any]] | None = None
        self._frames: list[dict[str, Any]] | None = None  # the frame projection is costly: read once per service
        self._derived: Mapping[str, Any] | None = None
        self._wave_reports: dict[str, dict[str, Any]] = {}

    def _catalog_leaf_ids(self, derived: Mapping[str, Any]) -> dict[str, str]:
        cat = derived.get("catalog") or {}
        leaves = [l for g in (cat.get("domains") or []) + (cat.get("task_families") or []) for l in g.get("leaves") or []]
        return {l["key"]: str(l.get("skill_id") or "") for l in leaves if isinstance(l, dict) and "key" in l}

    def _get_derived(self, run_id: str | None = None) -> Mapping[str, Any]:
        if self._derived is None:
            cat = self.frame_catalog
            if cat is None:
                try:
                    cat = app_ports.get_frame_catalog()
                except RuntimeError as exc:
                    raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Frame catalog port unavailable: {exc}") from exc
            try:
                pinned = pinned_digest(self.workspace_root, run_id)
                derived = cat.derived(run={"catalog_digest": pinned}) if pinned else cat.derived()
            except SchemaError as exc:
                if exc.code == "ERR-CATALOG-DERIVATION-FAILED":
                    raise
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Catalog derivation failed: {exc}") from exc
            except Exception as exc:
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", f"Catalog derivation failed: {exc}") from exc
            if not derived:
                raise SchemaError("ERR-CATALOG-DERIVATION-FAILED", "Derived catalog is empty")
            self._derived = derived
        return self._derived

    @property
    def max_parallel(self) -> int | None:
        """The host's concurrency limit, from its harness descriptor (None = host-managed) unless fixed by caller."""
        if not hasattr(self, "_max_parallel_resolved"):
            if self._max_parallel is None:
                _, descriptor = harness_descriptor(self.harness_id, self.workspace_root)
                self._max_parallel = descriptor_max_parallel(descriptor)
            self._max_parallel_resolved = True
        return self._max_parallel

    def resolve_template_identity(
        self, page_class: str, leaf_skill_id: str | None = None, rel_path: str | None = None,
        node: Mapping[str, Any] | None = None, source: str | None = None,
    ) -> str:
        """Resolves neutral template identity via AssetResolver (SPEC_10 S10.8, AUTH-002)."""
        derived = self._get_derived()
        lookup_rel = slot_lookup_path(node, rel_path)
        matched_slot = resolve_slot_for_node(
            derived,
            page_class=page_class,
            leaf_skill_id=leaf_skill_id,
            rel_path=lookup_rel,
            node=node,
            source=source,
            catalog_leaf_ids=self._catalog_leaf_ids(derived),
        )
        resolved = self.asset_resolver.resolve_slot_template(matched_slot)
        if resolved is None:
            target = lookup_rel or matched_slot.get("path") or page_class
            raise BridgeError("ERR-FRAME-INVALID", f"Slot for node '{target}' has no resolvable template")
        return Path(str(resolved.resolved_path)).name

    def coordinate_wave_batches(self, run_id: str = "run-default") -> list[dict[str, Any]]:
        """The waves of the approved plan: a task graph from the preview, batched per worker budget (M4-02)."""
        prev_file = self.layout.path("tree_preview")
        all_pages: list[dict[str, Any]] = []
        if prev_file.exists():
            try:
                raw_nodes = json.loads(prev_file.read_text(encoding="utf-8")).get("nodes", [])
            except (OSError, ValueError) as exc:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED", f"Tree preview {prev_file.name} is unreadable: {exc}"
                ) from exc
            derived = self._get_derived(run_id) if raw_nodes else None
            all_pages = [p for p in raw_nodes if not is_non_prose_node(p, derived)]
        rules = self._dispatch.task_rules("wave")["task_graph"]
        self.task_graph = build_task_graph(all_pages, self.deferred_slots, rules)
        mp = self.max_parallel
        batch_limit = self._batch_size if mp is None else min(mp, self._batch_size)
        return plan_waves(self.task_graph, batch_limit, rules)

    def prepare_wave(
        self,
        run_id: str,
        wave_id: str,
        nodes: list[dict[str, Any]],
        prompt: str = "",
    ) -> list[WaveJob]:
        """Prepares subagent wave jobs with minted leases, charters, and authorized write scopes."""
        validate_wave_batch_size(len(nodes), limit=self._batch_size, wave_id=wave_id)
        jobs: list[WaveJob] = []
        job_rows: list[dict[str, Any]] = []
        rules = self._dispatch.task_rules("wave")
        default_budget = self.context_broker.default_token_budget()
        rev_store = RevisionStore(self.layout)
        run_trace = run_trace_id_for(self.workspace_root, run_id) or new_trace_id()

        for i, n in enumerate(nodes):
            rel_path, agent_id, p_class = n["path"], n.get("owner_skill"), n.get("page_class")
            if not agent_id:
                raise BridgeError("ERR-FRAME-INVALID", f"Node '{rel_path}' has no owner_skill (reason: owner_skill)")
            if not p_class:
                raise BridgeError("ERR-FRAME-INVALID", f"Node '{rel_path}' has no page_class (reason: page_class)")
            tmpl_id = self.resolve_template_identity(p_class, leaf_skill_id=agent_id, rel_path=rel_path, node=n)
            job_id = rules["task_job_id"].format(wave_id=wave_id, index=i)
            charter_hash = hashlib.sha256(rules["charter"].format(path=rel_path, template=tmpl_id).encode("utf-8")).hexdigest()
            allowed_scopes = wave_write_scopes(self.workspace_root, job_id, [rel_path], include_job_dir=True)
            ticket = self.lease_mgr.mint_lease(
                run_id=run_id, job_id=job_id, agent_id=agent_id,
                charter_hash=charter_hash, write_scopes=allowed_scopes, duration_seconds=3600.0,
            )
            rework_meta = rework_metadata_for_page(self.workspace_root, rel_path)
            head_rev = None if rework_meta.get("base_revision") else rev_store.head(rel_path)
            base_rev = rework_meta.get("base_revision") or (head_rev.revision_id if head_rev is not None else None)
            job = WaveJob(
                job_id=job_id, wave_id=wave_id, target_path=rel_path, agent_id=agent_id,
                page_class=p_class, template_identity=tmpl_id, write_scopes=allowed_scopes,
                lease_ticket=ticket, target_sections=rework_meta.get("target_sections"),
                base_revision=base_rev,
                trace_id=new_trace_id(), run_trace_id=run_trace,
            )
            job_dir = self.jobs_dir / job_id
            job_dir.mkdir(parents=True, exist_ok=True)
            env_doc = self._task_envelope(job, n, prompt=prompt, run_id=run_id)
            atomic_write(job_dir / "job_envelope.json", json.dumps(job.to_dict(), indent=2))
            atomic_write(job_dir / "task_envelope.json", json.dumps(env_doc, indent=2))
            job_rows.append(envelope_job_row(job, env_doc, default_budget=default_budget))
            jobs.append(job)

        self._wave_reports[wave_id] = build_wave_budget_report(
            wave_id, job_rows, max_pages_per_batch=self._batch_size,
            token_budget_cap=self._token_budget, max_prompt_chars_cap=MAX_SUBAGENT_PROMPT_CHARS,
        )
        return jobs

    def _task_envelope(self, job: WaveJob, node: dict[str, Any], prompt: str = "", run_id: str | None = None) -> dict[str, Any]:
        """Context and skill injection for one page job: only its own sources, frame contract and scope (M4-03)."""
        ctx = self.context_broker.resolve_leaf_context(
            node=node, workspace_root=self.workspace_root, frame_catalog=self.frame_catalog, run_id=run_id, derived=self._get_derived(run_id),
        )
        task_prompt = prompt if isinstance(prompt, str) and prompt.strip() else str(node.get("instructions") or node.get("prompt") or "")
        env_doc = assemble_envelope(
            job_id=job.job_id, node=node, template_identity=job.template_identity,
            write_scopes=job.write_scopes, clauses=self._ledger_clauses(),
            frame_contract=self._frame_contract(str(node.get("owner_skill", ""))),
            budget=self.context_broker.default_token_budget(), context=ctx,
            instructions=task_prompt or None, workspace_root=self.workspace_root,
        )
        if job.trace_id:
            env_doc["trace_id"] = job.trace_id
        if job.run_trace_id:
            env_doc["run_trace_id"] = job.run_trace_id
        return env_doc

    def _ledger_clauses(self) -> list[dict[str, Any]]:
        if self._clauses is None:
            ledger = self.layout.path("canonical_ledger")
            try:
                doc = json.loads(ledger.read_text(encoding="utf-8")) if ledger.is_file() else {}
            except (OSError, ValueError) as exc:
                raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"ledger {ledger.name} is unreadable: {exc}") from exc
            self._clauses = [c for c in doc.get("normative_clauses") or doc.get("clauses") or [] if isinstance(c, dict)]
        return self._clauses

    def _frame_contract(self, skill_id: str) -> str | None:
        """The ``skill-contract.yml`` of the frame ``skill_id``; none for an owner that is not a frame."""
        if not skill_id or self.frame_catalog is None:
            return None
        if self._frames is None:
            derived = self._get_derived()
            key_to_sid = self._catalog_leaf_ids(derived)
            manifest_leaves = list((derived.get("manifest") or {}).get("leaves") or [])
            self._frames = [
                {**l, "skill_id": l.get("skill_id") or key_to_sid.get(l.get("key"))}
                for l in manifest_leaves
            ] or [{"key": k, "skill_id": sid} for k, sid in key_to_sid.items()]
        return resolve_frame_contract_text(skill_id, self._frames, getattr(self.frame_catalog, "exported_skills_dir", ""))

    def host_dispatch(self, jobs: list[WaveJob], prompt: str = "") -> dict[str, Any]:
        """The host calls that hand ``jobs`` to the worker host, under its descriptor's dispatch strategy (M4-04, S05.4)."""
        wave_counts: dict[str, int] = {}
        for job in jobs:
            wave_counts[job.wave_id] = wave_counts.get(job.wave_id, 0) + 1
        for wid, count in wave_counts.items():
            validate_wave_batch_size(count, limit=self._batch_size, wave_id=wid)
        harness, descriptor = harness_descriptor(self.harness_id, self.workspace_root)
        jobs_rel = self.layout.rel("jobs_dir")
        rows = [
            {
                "job_id": j.job_id,
                "label": j.job_id,
                "target_agent": j.agent_id,
                "prompt": build_pointer_prompt(j.job_id, j.lease_ticket, f"{jobs_rel}/{j.job_id}/task_envelope.json"),
            }
            for j in jobs
        ]
        if isinstance(prompt, str) and prompt.strip():
            for job in jobs:
                env_path = self.jobs_dir / job.job_id / "task_envelope.json"
                rendered = render_task_envelope_instructions(env_path, prompt)
                if rendered is not None:
                    atomic_write(env_path, rendered)
        update_wave_reports_with_dispatch(
            self._wave_reports, jobs, {r["job_id"]: len(r["prompt"]) for r in rows}, jobs_dir=self.jobs_dir,
            max_pages_per_batch=self._batch_size, token_budget_cap=self._token_budget, max_prompt_chars_cap=MAX_SUBAGENT_PROMPT_CHARS,
        )
        return render_dispatch(harness, descriptor, rows).to_dict()

    def wave_budget_report(self, wave_id: str | None = None) -> dict[str, Any]:
        """Return token, omitted-source, and prompt-char budget metrics for one wave or all waves."""
        reports = reconstruct_wave_reports_from_jobs_dir(
            self.workspace_root, self.jobs_dir, max_pages_per_batch=self._batch_size,
            token_budget_cap=self._token_budget, max_prompt_chars_cap=MAX_SUBAGENT_PROMPT_CHARS,
        )
        reports.update(self._wave_reports)
        if wave_id is not None:
            return dict(reports.get(wave_id) or build_wave_budget_report(
                wave_id, [], max_pages_per_batch=self._batch_size,
                token_budget_cap=self._token_budget, max_prompt_chars_cap=MAX_SUBAGENT_PROMPT_CHARS,
            ))
        return aggregate_wave_reports(reports)

    def snapshot_workspace(self) -> dict[str, tuple[int, int]]:
        """Taken before a wave is handed to the host; ``audit_write_scopes`` compares against it at completion."""
        return snapshot(self.workspace_root, self._dispatch.task_rules("wave")["task_graph"]["audit_ignore"])

    def audit_write_scopes(self, jobs: list[WaveJob], before: dict[str, tuple[int, int]]) -> None:
        """Refuse the completion of a wave whose workers wrote outside every declared write scope (M4-03)."""
        scopes = [scope for job in jobs for scope in job.write_scopes]
        ignore = self._dispatch.task_rules("wave")["task_graph"]["audit_ignore"]
        audit_wave_scopes_for_jobs(self.workspace_root, scopes, before, ignore)

    def validate_page_blueprint(
        self, page_path: str, content: str, page_class: str, *, slot: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Validates required template H2 sections in order, diagram syntax, and CIT-01 leak hygiene (SPEC_17 S17.3, S09.5)."""
        res = validate_page_blueprint_doc(
            page_path,
            content,
            page_class,
            slot=slot,
            asset_resolver=self.asset_resolver,
            control_prefix=f"{self.layout.root_name}/",
        )
        extra = validate_page_links_and_ids(self.workspace_root, page_path, content, slot=slot)
        if extra:
            res["violations"] = [*res["violations"], *[v["message"] for v in extra]]
            res["valid"] = False
            res["link_id_violations"] = extra
        return res

    def commit_job_output(
        self,
        job: WaveJob,
        content: str,
        *,
        base_revision: str | None = None,
        reason: str | None = None,
    ) -> Path:
        """Verifies lease and write scope, runs S09.3 3-way merge when needed, validates blueprint, commits, and records revision (S09.1, S09.3)."""
        return commit_wave_job_output(self, job, content, base_revision=base_revision, reason=reason)


def write_wave_audit_baseline(workspace_root: Path | str, payload: Mapping[str, Any]) -> Path:
    """Single writer persisting the Stage 3 wave audit baseline under ``jobs_dir`` (S02.1, S05.6)."""
    root = Path(workspace_root).resolve()
    target = layout_for(root).path("jobs_dir") / "_audit" / "wave_baseline.json"
    PathGuard.assert_within_root(target, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(dict(payload), indent=2, sort_keys=True))
    return target


Stage3WaveAuthoring = Stage3WaveAuthoringService

__all__ = ["MAX_PAGES_PER_BATCH", "Stage3WaveAuthoring", "Stage3WaveAuthoringService", "WaveJob", "write_wave_audit_baseline"]
