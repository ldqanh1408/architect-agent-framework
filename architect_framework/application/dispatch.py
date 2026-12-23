"""Worker jobs the leader hands out, read from contracts (task M1-09, CON-04).

``contracts/pipeline-fsm.yml`` (``dispatch`` and ``state_dispatch``) names the job for each state; the job's
prompt, result schema and description come from ``contracts/tasks/<task_kind>/``. Nothing about a job (ID,
prompt, write scope, owner) is written in code: an entry that names no task kind carries its own instruction.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.document_language import resolve_document_language
from architect_framework.application.workspace_layout import WorkspaceLayout
from architect_framework.domain.errors import SchemaError, SecurityError
from architect_framework.domain.ports.contract_port import default_stage_owner, leader_agent_id

_FIELD = re.compile(r"\{(\w+)\}")


def assert_reviewer_not_leader(target_agent: str) -> str:
    """Enforce SPEC_05 S05.7: the orchestration leader never reviews."""
    reviewer = str(target_agent or "").strip()
    leader = leader_agent_id().strip()
    if not reviewer or reviewer.casefold() == leader.casefold():
        raise SecurityError(
            "ERR-RUBBER-STAMP-DETECTED",
            f"Reviewer agent {reviewer!r} cannot be the orchestration leader {leader!r}; a reviewer subagent is required.",
        )
    return reviewer


def reviewer_pages_for_dp07(
    pages: Sequence[str],
    dp07_report: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return only pages needing a reviewer subagent (abstain/not_met/unjudged, or all pages when Rail A is off)."""
    ordered = sorted({str(p).replace("\\", "/") for p in pages if str(p).strip()})
    if dp07_report is None:
        return ordered
    if not dp07_report.get("requires_reviewer", True):
        return []
    raw_reviewer = dp07_report.get("reviewer_pages")
    if isinstance(raw_reviewer, Sequence) and not isinstance(raw_reviewer, (str, bytes)):
        wanted = {str(p).replace("\\", "/") for p in raw_reviewer if str(p).strip()}
        return [p for p in ordered if p in wanted]
    if dp07_report.get("effective_rail") == "rail_b" and not dp07_report.get("pages_met"):
        return ordered
    abstain_or_not_met = {
        str(p).replace("\\", "/")
        for key in ("pages_abstain", "pages_not_met")
        for p in (dp07_report.get(key) or ())
        if str(p).strip()
    }
    return [p for p in ordered if p in abstain_or_not_met] if abstain_or_not_met else ordered


class DispatchPlan:
    def __init__(self, layout: WorkspaceLayout, contracts_repo: Any | None = None) -> None:
        self.layout = layout
        self.repo = contracts_repo or app_ports.get_contract_repo()
        fsm = self.repo.load("pipeline-fsm")
        self._jobs: Mapping[str, Mapping[str, Any]] = fsm.get("dispatch") or {}
        self._by_state: Mapping[str, str] = fsm.get("state_dispatch") or {}

    def name_for_state(self, state: str) -> str:
        try:
            return self._by_state[state]
        except KeyError as exc:
            raise SchemaError(
                "ERR-SCHEMA-VALIDATION-FAILED", f"pipeline-fsm.yml state_dispatch has no job for {state}"
            ) from exc

    def job_id(self, name: str) -> str:
        return str(self._entry(name)["job_id"])

    def document_language(self) -> str:
        """Configured workspace document language tag, defaulting to ``en`` (SPEC_19 S19.4, P06-40)."""
        return resolve_document_language(self.layout.workspace_root)

    def job(self, name: str, *, target_paths: Sequence[str] = ()) -> dict[str, Any]:
        """Everything a host needs to run job ``name``: ID, owner, prompt, result schema and write scope."""
        entry = self._entry(name)
        job_id = str(entry["job_id"])
        task = self._task(entry.get("task_kind"))
        prompt = self._text(task["prompt_ref"]) if task else str(entry["instruction"])
        target_agent = default_stage_owner(str(entry["owner"]))
        stage = str(entry["stage"])
        if name == "review" or stage == "stage4":
            assert_reviewer_not_leader(target_agent)
        return {
            "job_id": job_id,
            "stage": stage,
            "target_agent": target_agent,
            "task_kind": entry.get("task_kind"),
            "executed_by": str(entry["executed_by"]),
            "charter": str(task["description"]) if task else str(entry["instruction"]),
            "subagent_prompt": prompt,
            "output_schema_ref": task.get("output_schema_ref") if task else None,
            "write_scopes": self._scopes(entry.get("write_scopes") or [], job_id, target_paths),
            "document_language": self.document_language(),
        }

    def awaited(self, name: str, job_input: Mapping[str, Any]) -> dict[str, Any]:
        """A worker job the stage is waiting for, in the form the server hands to a host with a lease."""
        raw_pages = job_input.get("target_paths") if "target_paths" in job_input else job_input.get("pages")
        if isinstance(raw_pages, Mapping):
            targets: Sequence[Any] = sorted(raw_pages, key=str)
        elif isinstance(raw_pages, Sequence) and not isinstance(raw_pages, (str, bytes)):
            targets = list(raw_pages)
        else:
            targets = ()
        job = self.job(name, target_paths=targets)
        if name == "review" or job["stage"] == "stage4":
            assert_reviewer_not_leader(job["target_agent"])
        return {
            "job_id": job["job_id"],
            "stage": job["stage"],
            "target_agent": job["target_agent"],
            "prompt": job["subagent_prompt"],
            "output_schema": job["output_schema_ref"],
            "write_scopes": job["write_scopes"],
            "document_language": job["document_language"],
            "input": dict(job_input),
        }

    def review_subagent_jobs(
        self,
        job_input: Mapping[str, Any],
        *,
        dp07_report: Mapping[str, Any] | None = None,
        name: str = "review",
    ) -> list[dict[str, Any]]:
        """Build reviewer subagent jobs ONLY for pages with abstain/not_met items or when Rail A is off."""
        raw_pages = job_input.get("pages")
        if isinstance(raw_pages, Mapping):
            all_pages = [str(p) for p in raw_pages]
        elif isinstance(raw_pages, Sequence) and not isinstance(raw_pages, (str, bytes)):
            all_pages = [str(p) for p in raw_pages]
        else:
            all_pages = [str(p) for p in ((dp07_report or {}).get("reviewer_pages") or ())]
        filtered_pages = reviewer_pages_for_dp07(all_pages, dp07_report)
        if dp07_report is not None and not filtered_pages:
            return []
        scoped_input = dict(job_input)
        if isinstance(raw_pages, Mapping):
            norm_map = {str(k).replace("\\", "/"): v for k, v in raw_pages.items()}
            scoped_input["pages"] = {p: norm_map[p] for p in filtered_pages if p in norm_map}
        elif filtered_pages:
            scoped_input["pages"] = list(filtered_pages)
        if dp07_report is not None:
            scoped_input["dp07"] = {
                "effective_rail": dp07_report.get("effective_rail"),
                "pages_met": list(dp07_report.get("pages_met") or ()),
                "pages_abstain": list(dp07_report.get("pages_abstain") or ()),
                "pages_not_met": list(dp07_report.get("pages_not_met") or ()),
                "validators_shown": list(dp07_report.get("validators_shown") or ()),
            }
        awaited_job = self.awaited(name, scoped_input)
        target_agent = assert_reviewer_not_leader(str(awaited_job.get("target_agent") or ""))
        author_agent = str(job_input.get("author_agent") or "").strip()
        if author_agent and author_agent.casefold() == target_agent.casefold():
            raise SecurityError(
                "ERR-RUBBER-STAMP-DETECTED",
                f"Reviewer subagent {target_agent!r} cannot review pages it authored.",
            )
        awaited_job["executed_by"] = "worker"
        awaited_job["review_pages"] = list(filtered_pages)
        return [awaited_job]

    def review_dispatch_for_dp07(
        self,
        job_input: Mapping[str, Any],
        *,
        dp07_report: Mapping[str, Any] | None = None,
        name: str = "review",
    ) -> dict[str, Any]:
        """Dispatch summary for Stage 4 reviewer subagent gating after DP-07 Rail A."""
        jobs = self.review_subagent_jobs(job_input, dp07_report=dp07_report, name=name)
        return {
            "dispatched": bool(jobs),
            "reviewer_job_count": len(jobs),
            "reviewer_pages": list(jobs[0]["review_pages"]) if jobs else [],
            "jobs": jobs,
            "effective_rail": (dp07_report or {}).get("effective_rail", "rail_b"),
        }

    def task_rules(self, name: str) -> dict[str, Any]:
        """How a job fans out into per-page tasks: their ID format, charter and the task-graph rules."""
        entry = self._entry(name)
        missing = [key for key in ("task_job_id", "charter", "task_graph") if key not in entry]
        if missing:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"pipeline-fsm.yml dispatch.{name} lacks {missing}")
        return {key: entry[key] for key in ("task_job_id", "charter", "task_graph")}

    def job_dispatch(self, name: str) -> dict[str, Any]:
        """The short form a stage result carries so a host can dispatch the job."""
        job = self.job(name)
        return {key: job[key] for key in ("job_id", "target_agent", "charter", "write_scopes", "document_language")}

    def _entry(self, name: str) -> Mapping[str, Any]:
        try:
            return self._jobs[name]
        except KeyError as exc:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"pipeline-fsm.yml dispatch has no job {name!r}") from exc

    def _task(self, task_kind: Any) -> Mapping[str, Any] | None:
        if not task_kind:
            return None
        return self.repo.load_file(f"tasks/{task_kind}/task.yml")  # type: ignore[no-any-return]

    def _text(self, reference: str) -> str:
        return (Path(self.repo.root) / reference).read_text(encoding="utf-8")

    def _scopes(self, templates: Sequence[str], job_id: str, target_paths: Sequence[str]) -> list[str]:
        from architect_framework.application.stages.stage3_envelope import validate_wave_target  # noqa: PLC0415

        scopes: list[str] = []
        for template in templates:
            if template == "{target_paths}":
                for raw in target_paths:
                    exact = validate_wave_target(raw, workspace_root=self.layout.workspace_root)
                    if exact not in scopes:
                        scopes.append(exact)
            else:
                resolved = self._scope(template, job_id)
                if resolved not in scopes:
                    scopes.append(resolved)
        return scopes

    def _scope(self, template: str, job_id: str) -> str:
        job_dir = job_id.replace(":", "--").replace("/", "_").replace("\\", "_")

        def fill(match: re.Match[str]) -> str:
            key = match.group(1)
            if key == "job_file":  # where a completed job's payload is stored
                return self.layout.rel("job_file", name=job_id.replace(":", "_").replace("/", "_").replace("\\", "_"))
            return job_dir if key == "job_dir" else self.layout.rel(key)

        return _FIELD.sub(fill, template)
