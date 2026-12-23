"""The Stage 4 critic: a reviewer job with attempt lineage (task M4-05; budget moved from pipeline-policy in P05-10).

The critic is dispatched through the same job path as every other job and its verdict is a worker result under a
lease; nothing here invents one. Every attempt records its number, its parent attempt, the findings that triggered it
and its verdict. A failing verdict reopens the pages it names for a new Stage 3 job. The rework is bounded by
``MAX_HEAL_ROUNDS``; the attempt after the budget blocks the run.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from architect_framework.application import ports as app_ports
from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.domain.identity import canonical_json
from architect_framework.application.kernel.state_repair import corrupt_error, read_state_json
from architect_framework.application.stages.plan_approval import approved_actor
from architect_framework.application.stages.display_projections import project_display_artifacts
from architect_framework.application.stages.repair_impact import (
    assert_person_edit_review_coverage, covered_page_revisions,
    digest_text, file_digest, page_digests, person_edit_impact, record_page_lineage,
)
from architect_framework.application.stages.stage4_dp07 import dp07_settled_pages_passed
from architect_framework.application.stages.stage4_findings import (
    normalize_critic_finding, normalize_finding, read_page_heads, update_findings_registry, validate_finding_entry,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError, SecurityError

LINEAGE_SCHEMA = "aaf-critic-lineage/v1"
MAX_HEAL_ROUNDS: int = 3  # critic rework rounds before the run is EXHAUSTED
MAX_EXTRA_ROUNDS: int = 1  # at most one person-authorized extra rework round (S03.4)
VERDICTS = ("PASS", "FAIL", "BLOCKED")
SEVERITIES = ("blocker", "major", "minor")
# Critic states that stop the run: the error code and what happened.
BLOCKING = {
    "EXHAUSTED": ("ERR-CRITIC-REWORK-EXHAUSTED", "the critic still failed the pages after the rework budget"),
    "BLOCKED": ("ERR-CRITIC-BLOCKED", "the critic reported BLOCKED"),
}


def _is_pos_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


class CriticLineage:
    def __init__(self, workspace_root: Path | str, contracts_repo: Any | None = None) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.layout = layout_for(self.workspace_root)
        self.repo = contracts_repo or app_ports.get_contract_repo()
        self.plan = DispatchPlan(self.layout, self.repo)

    def _corrupt(self, reason: str) -> Exception:
        return corrupt_error(self.layout.path("critic_lineage"), "critic_lineage", reason)

    def _check_lineage_path(self) -> Path:
        path = self.layout.path("critic_lineage")
        for candidate in (path, *path.parents):
            if candidate == self.workspace_root or candidate == candidate.parent:
                break
            if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
                raise self._corrupt("critic_lineage path or parent must not be a symlink or junction")
            if candidate != path and os.path.lexists(candidate) and not candidate.is_dir():
                raise self._corrupt("critic_lineage parent is not a directory")
        if os.path.lexists(path) and not path.is_file():
            raise self._corrupt("critic_lineage path is not a file")
        return path

    def _record(self) -> dict[str, Any]:
        path = self._check_lineage_path()
        raw = read_state_json(path, "critic_lineage")
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            raise self._corrupt("critic_lineage root must be a JSON object")
        if "schema_version" in raw and raw["schema_version"] != LINEAGE_SCHEMA:
            raise self._corrupt(f"invalid schema_version: {raw['schema_version']!r}")
        if "attempts" not in raw or not isinstance(raw["attempts"], list):
            raise self._corrupt("invalid or missing attempts")
        findings = raw.get("findings", [])
        if not isinstance(findings, list) or any(
            validate_finding_entry(item) is not None
            or not isinstance(item.get("finding_id"), str)
            or not item["finding_id"].strip()
            for item in findings
        ):
            raise self._corrupt("invalid findings registry")
        return dict(raw)

    def _write_record(
        self,
        attempts: Sequence[Mapping[str, Any]],
        *,
        extra_rounds_granted: int,
        exhaustion_decisions: Sequence[Mapping[str, Any]],
        findings: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        record = self._record()
        record.update(schema_version=LINEAGE_SCHEMA, attempts=[dict(attempt) for attempt in attempts])
        if findings is not None:
            record["findings"] = [dict(finding) for finding in findings]
        if extra_rounds_granted:
            record["extra_rounds_granted"] = int(extra_rounds_granted)
        if exhaustion_decisions:
            record["exhaustion_decisions"] = [dict(d) for d in exhaustion_decisions]
        self._persist_record(record)
        return record

    def _persist_record(self, record: Mapping[str, Any]) -> None:
        atomic_write(self._check_lineage_path(), json.dumps(record, indent=2, ensure_ascii=False))

    def record_dag_findings(self, findings: Sequence[Mapping[str, Any]], checks: Mapping[str, Mapping[str, Any]]) -> None:
        """Update deterministic findings without rewriting the critic attempts."""
        record = self._record()
        existing = record.get("findings", [])
        updated = update_findings_registry(self.workspace_root, existing, findings, dag_checks=checks)
        if updated != existing:
            self.attempts()
            self.extra_rounds_granted()
            self.exhaustion_decisions()
            record.setdefault("schema_version", LINEAGE_SCHEMA)
            record.setdefault("attempts", [])
            record["findings"] = updated
            self._persist_record(record)

    def extra_rounds_granted(self) -> int:
        rec = self._record()
        if "extra_rounds_granted" not in rec:
            return 0
        raw = rec["extra_rounds_granted"]
        if not isinstance(raw, int) or isinstance(raw, bool) or not (0 <= raw <= MAX_EXTRA_ROUNDS):
            raise self._corrupt(f"invalid extra_rounds_granted: {raw!r}")
        return raw

    def exhaustion_decisions(self) -> list[dict[str, Any]]:
        rec = self._record()
        if "exhaustion_decisions" not in rec:
            return []
        raw = rec["exhaustion_decisions"]
        if not isinstance(raw, list):
            raise self._corrupt("invalid exhaustion_decisions")
        validated: list[dict[str, Any]] = []
        for item in raw:
            if (
                not isinstance(item, Mapping)
                or not _is_pos_int(item.get("attempt"))
                or item.get("decision") not in ("extra_round", "stop")
                or not isinstance(item.get("pages_digest"), str)
                or not item["pages_digest"].strip()
                or ("reopened_pages" in item and (not isinstance(item["reopened_pages"], list) or not all(isinstance(p, str) for p in item["reopened_pages"])))
            ):
                raise self._corrupt("invalid exhaustion_decisions entry")
            validated.append(dict(item))
        return validated

    def budget(self) -> int:
        return MAX_HEAL_ROUNDS + self.extra_rounds_granted()

    def author_agent_id(self) -> str:
        return str(self.plan.job("wave")["target_agent"])

    def author_agent_ids(self, pages: Iterable[str] | None = None) -> set[str]:
        """Every author agent id for the pages under review (S03.4, S05.5 step 5)."""
        authors: set[str] = set()
        default_author = self.author_agent_id().strip()
        if default_author:
            authors.add(default_author)
        target_pages = (
            {Path(str(p)).as_posix() for p in pages}
            if pages is not None
            else set(page_digests(self.workspace_root))
        )
        store = RevisionStore(self.layout)
        if store.has_history():
            for rev in store._all():
                rev_path = Path(str(rev.path)).as_posix() if rev.path else ""
                author = rev.author_agent_id()
                if (not target_pages or rev_path in target_pages) and author:
                    authors.add(author)
        preview = read_state_json(self.layout.path("tree_preview"), "tree_preview")
        if preview:
            for node in preview.get("nodes") or []:
                if not isinstance(node, Mapping):
                    continue
                raw_path = str(node.get("path") or "")
                node_path = Path(raw_path).as_posix() if raw_path else ""
                if target_pages and node_path not in target_pages:
                    continue
                owner = node.get("owner_skill") or node.get("owner_skill_id")
                if isinstance(owner, str) and owner.strip():
                    authors.add(owner.strip())
        jobs_dir = self.layout.path("jobs_dir")
        if jobs_dir.is_dir():
            for entry in sorted(jobs_dir.glob("*.json")):
                doc = read_state_json(entry, "job_file")
                if not doc or str(doc.get("kind") or "") != "wave":
                    continue
                raw_targets = doc.get("target_paths")
                job_targets = (
                    {Path(str(t)).as_posix() for t in raw_targets}
                    if isinstance(raw_targets, Sequence) and not isinstance(raw_targets, (str, bytes))
                    else set()
                )
                if target_pages and job_targets and not (target_pages & job_targets):
                    continue
                agent = doc.get("agent_id")
                if isinstance(agent, str) and agent.strip():
                    authors.add(agent.strip())
        return authors

    def assert_reviewer_allowed(self, agent_id: Any, pages: Iterable[str] | None = None) -> str:
        """Fail closed unless ``agent_id`` is present and distinct from every author of the pages under review."""
        reviewer = agent_id.strip() if isinstance(agent_id, str) else ""
        if not reviewer:
            raise SecurityError(
                "ERR-RUBBER-STAMP-DETECTED",
                "critic review requires a non-empty reviewer agent_id; missing reviewer cannot pass.",
            )
        if reviewer.casefold() in {a.casefold() for a in self.author_agent_ids(pages)}:
            raise SecurityError(
                "ERR-RUBBER-STAMP-DETECTED",
                f"critic {reviewer} cannot be an author of the pages under review.",
            )
        return reviewer

    def _has_valid_reviewer(self, attempt: Mapping[str, Any]) -> bool:
        agent_id = attempt.get("agent_id")
        if not isinstance(agent_id, str) or not agent_id.strip():
            return False
        return agent_id.strip().casefold() not in {a.casefold() for a in self.author_agent_ids()}

    def attempts(self) -> list[dict[str, Any]]:
        rec = self._record()
        if "attempts" not in rec:
            return []
        raw = rec["attempts"]
        if not isinstance(raw, list):
            raise self._corrupt("invalid attempts")
        validated: list[dict[str, Any]] = []
        for item in raw:
            if (
                not isinstance(item, Mapping)
                or not _is_pos_int(item.get("attempt"))
                or not isinstance(item.get("verdict"), str)
                or item["verdict"] not in VERDICTS
                or not isinstance(item.get("pages_digest"), str)
                or not item["pages_digest"].strip()
            ):
                raise self._corrupt("invalid attempt entry")
            findings = item.get("findings")
            if not isinstance(findings, list) or any(validate_finding_entry(f) is not None for f in findings):
                raise self._corrupt("invalid attempt findings")
            parent, agent, triggered = item.get("parent_attempt"), item.get("agent_id"), item.get("triggered_by")
            if (
                (parent is not None and not _is_pos_int(parent))
                or (agent is not None and not isinstance(agent, str))
                or (triggered is not None and (not isinstance(triggered, list) or not all(isinstance(t, Mapping) for t in triggered)))
            ):
                raise self._corrupt("invalid attempt metadata")
            validated.append(dict(item))
        return validated

    def last_failing_pages(self) -> list[str]:
        """Sorted unique target pages from the most recent FAIL attempt."""
        for attempt in reversed(self.attempts()):
            if attempt.get("verdict") == "FAIL":
                return sorted({str(f["target_page"]) for f in (attempt.get("findings") or []) if isinstance(f, Mapping) and f.get("target_page")})
        return []

    def exhaustion_decision(self) -> str | None:
        """Latest person exhaustion decision (`extra_round` | `stop`) for the current attempt and pages digest, or None."""
        attempts = self.attempts()
        if not attempts:
            return None
        last = attempts[-1]
        current_digest = self.pages_digest()
        for entry in reversed(self.exhaustion_decisions()):
            if (
                entry.get("attempt") == last.get("attempt")
                and entry.get("pages_digest") == current_digest
                and entry.get("decision") in ("extra_round", "stop")
            ):
                return str(entry["decision"])
        return None

    def pages_digest(self) -> str:
        return digest_text(canonical_json(page_digests(self.workspace_root)))

    def status(self) -> dict[str, Any]:
        """NEEDS_CRITIC, PASSED (for the pages as they are now), EXHAUSTED or BLOCKED, with the next attempt's lineage."""
        attempts = self.attempts()
        last = attempts[-1] if attempts else None
        rounds = 0
        for attempt in reversed(attempts):
            if attempt["verdict"] != "FAIL":
                break
            rounds += 1
        extra = self.extra_rounds_granted()
        effective_budget = MAX_HEAL_ROUNDS + extra
        state = "NEEDS_CRITIC"
        if last and last["pages_digest"] == self.pages_digest():  # a person who fixed the pages gets a new attempt
            verdict = last["verdict"]
            if verdict == "PASS" and not self._has_valid_reviewer(last):
                state = "NEEDS_CRITIC"
            else:
                state = {"PASS": "PASSED", "BLOCKED": "BLOCKED", "FAIL": "EXHAUSTED" if rounds > effective_budget else state}[
                    verdict
                ]
        if state == "NEEDS_CRITIC" and dp07_settled_pages_passed(self.workspace_root):
            state = "PASSED"
        edit_info = person_edit_impact(self.workspace_root)
        if state == "PASSED" and edit_info["person_edited"]:
            state = "NEEDS_CRITIC"
        self.exhaustion_decisions()
        decision = self.exhaustion_decision() if state == "EXHAUSTED" else None
        return {
            "state": state,
            "attempt": len(attempts) + 1,
            "parent_attempt": last["attempt"] if last else None,
            "prior_findings": list(last["findings"]) if last and last["verdict"] == "FAIL" else [],
            "attempts": len(attempts),
            "rework_rounds": rounds,
            "budget": effective_budget,
            "base_budget": MAX_HEAL_ROUNDS,
            "extra_rounds_granted": extra,
            "can_grant_extra_round": state == "EXHAUSTED" and extra < MAX_EXTRA_ROUNDS and decision != "stop",
            "exhaustion_decision": decision,
            "failing_pages": self.last_failing_pages() if state == "EXHAUSTED" else [],
            "person_edited_pages": edit_info["person_edited"],
            "impacted_pages": edit_info["impacted_pages"],
        }

    def grant_extra_round(self, *, actor: str = "person") -> list[str]:
        """Grant at most one person-authorized extra rework round after exhaustion (S03.4, S06.3)."""
        st = self.status()
        if st["state"] != "EXHAUSTED":
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Cannot grant an extra rework round when critic state is {st['state']!r}; expected 'EXHAUSTED'.")
        if st["extra_rounds_granted"] >= MAX_EXTRA_ROUNDS:
            raise PipelineError("ERR-CRITIC-REWORK-EXHAUSTED", "Extra rework round already used; at most one extra round is allowed.")
        if st["exhaustion_decision"] == "stop":
            raise PipelineError("ERR-CRITIC-REWORK-EXHAUSTED", "The person already selected stop for this exhaustion.")
        failing = self.last_failing_pages()
        if not failing:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "Cannot grant extra rework round: exhausted attempt names no failing pages.")
        attempts = self.attempts()
        decisions = [
            *self.exhaustion_decisions(),
            {
                "attempt": attempts[-1]["attempt"],
                "decision": "extra_round",
                "decided_by": actor,
                "pages_digest": self.pages_digest(),
                "reopened_pages": failing,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            },
        ]
        self._write_record(
            attempts,
            extra_rounds_granted=st["extra_rounds_granted"] + 1,
            exhaustion_decisions=decisions,
        )
        return failing

    def record_exhaustion_stop(self, *, actor: str = "person") -> dict[str, Any]:
        """Record the person's `stop` decision on an exhausted rework loop (S03.4, S06.3)."""
        st = self.status()
        if st["state"] != "EXHAUSTED":
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"Cannot record exhaustion stop when critic state is {st['state']!r}; expected 'EXHAUSTED'.")
        attempts = self.attempts()
        entry = {
            "attempt": attempts[-1]["attempt"],
            "decision": "stop",
            "decided_by": actor,
            "pages_digest": self.pages_digest(),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        decisions = [*self.exhaustion_decisions(), entry]
        self._write_record(
            attempts,
            extra_rounds_granted=st["extra_rounds_granted"],
            exhaustion_decisions=decisions,
        )
        return entry

    def job(self, *, pages: Sequence[str] | None = None, dp07_report: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """The critic job for the next attempt, filtered to unjudged/abstain/not_met pages when DP-07 ran."""
        status = self.status()
        all_digests = page_digests(self.workspace_root)
        wanted = {str(p).replace("\\", "/") for p in pages} if pages is not None else None
        job_input: dict[str, Any] = {
            "attempt": status["attempt"], "parent_attempt": status["parent_attempt"],
            "prior_findings": status["prior_findings"], "impacted_pages": status["impacted_pages"],
            "pages": {p: d for p, d in all_digests.items() if wanted is None or p in wanted},
            "tree_preview": self.layout.rel("tree_preview"), "ledger": self.layout.rel("canonical_ledger"),
        }
        if dp07_report is not None:
            job_input["dp07"] = {k: dp07_report.get(k) if k == "effective_rail" else list(dp07_report.get(k) or ()) for k in ("effective_rail", "pages_met", "pages_abstain", "pages_not_met", "validators_shown")}
        awaited = self.plan.awaited("review", job_input)
        self.assert_reviewer_allowed(awaited.get("target_agent"))
        return awaited

    def accept(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Record one critic attempt. Returns PASSED, REWORK (with the pages to reopen), EXHAUSTED or BLOCKED."""
        status = self.status()
        if job_id != self.plan.job_id("review") or status["state"] != "NEEDS_CRITIC":
            raise PipelineError("ERR-STAGE-PRECONDITION-FAILED", f"no critic job {job_id!r} is pending; the verdict was not accepted.")
        pages = page_digests(self.workspace_root)
        reviewer = self.assert_reviewer_allowed(agent_id, pages=pages)
        verdict, findings = self._validated(payload)
        assert_person_edit_review_coverage(self.workspace_root, payload, verdict)
        heads = read_page_heads(self.workspace_root)
        findings = [normalize_finding(f, page_revision=heads.get(str(f.get("page") or ""))) for f in findings]
        named = sorted({str(f["page"]) for f in findings if f.get("page")})
        PathGuard.assert_page_paths(named, self.workspace_root)
        if verdict == "FAIL" and (not named or any(p not in pages for p in named)):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "a FAIL verdict must name, in its findings, the existing pages to rework.")
        attempt = {
            "attempt": status["attempt"],
            "parent_attempt": status["parent_attempt"],
            "triggered_by": status["prior_findings"],
            "verdict": verdict,
            "findings": findings,
            "agent_id": reviewer,
            "pages_digest": self.pages_digest(),
            "covered_revisions": covered_page_revisions(self.workspace_root),
            "covered_page_digests": pages,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        existing_top = self._record().get("findings")
        top_findings = update_findings_registry(
            self.workspace_root, existing_top if isinstance(existing_top, list) else [], findings, critic_passed=verdict == "PASS"
        )
        self._write_record(
            [*self.attempts(), attempt],
            extra_rounds_granted=self.extra_rounds_granted(),
            exhaustion_decisions=self.exhaustion_decisions(),
            findings=top_findings,
        )
        if verdict == "PASS":
            record_page_lineage(self.workspace_root)
            # Owner decision D1: pages are verified, so refresh both display projections the Console reads. The
            # projections are display-only, so a skipped one (an adopted V14 file) never changes the verdict.
            project_display_artifacts(self.workspace_root)
            return {"status": "PASSED", "attempt": attempt["attempt"], "reopen": []}
        if verdict == "BLOCKED":
            return {"status": "BLOCKED", "attempt": attempt["attempt"], "reopen": []}
        exhausted = status["rework_rounds"] + 1 > self.budget()
        return {"status": "EXHAUSTED" if exhausted else "REWORK", "attempt": attempt["attempt"], "reopen": [] if exhausted else named}

    @staticmethod
    def _validated(payload: Mapping[str, Any]) -> tuple[str, list[dict[str, Any]]]:
        verdict = payload.get("verdict")
        findings = payload.get("findings")
        if payload.get("schema_version") != "ReviewCriticResult/v1" or payload.get("status") != "COMPLETED" or verdict not in VERDICTS or not isinstance(findings, list):
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", "the critic result does not match ReviewCriticResult/v1; it was not recorded.")
        return str(verdict), [normalize_critic_finding(finding) for finding in findings]


def evidence_coverage(workspace_root: Path | str, contracts_repo: Any | None = None) -> dict[str, Any]:
    """What a completion receipt covers: the plan, the ledger, every page, the attempt lineage and the approving actor."""
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    preview_path, ledger_path, lineage_path = (layout.path(k) for k in ("tree_preview", "canonical_ledger", "critic_lineage"))
    preview = read_state_json(preview_path, "tree_preview") or {}

    def digest(path: Path) -> str:
        return file_digest(path) if path.is_file() else ""

    from architect_framework.application.catalog_pin import leaf_origins, pinned_digest  # noqa: PLC0415
    from architect_framework.application.jev_gate import receipt_rail_a_gates  # noqa: PLC0415

    cat_digest = pinned_digest(root) or ""
    return {
        "plan_digest": str(preview.get("digest", "")),
        "plan_file_digest": digest(preview_path),
        "ledger_digest": digest(ledger_path),
        "lineage_digest": digest(lineage_path),
        "page_digests": page_digests(root),
        "attempt_lineage": CriticLineage(root, contracts_repo).attempts(),
        "actor": approved_actor(preview),
        "catalog_digest": cat_digest,
        "leaf_origins": leaf_origins(root) if cat_digest else {},
        "rail_a_gates": receipt_rail_a_gates(),
    }


__all__ = ["BLOCKING", "CriticLineage", "MAX_EXTRA_ROUNDS", "MAX_HEAL_ROUNDS", "evidence_coverage"]
