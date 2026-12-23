"""Worker-result and human-answer tools of the MCP server: job_complete, ask_user and run_finalize.

Behaviour lives here unchanged from the former single server module; ``ArchitectMcpServer`` composes it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from architect_framework.application.change.recompute import open_change
from architect_framework.application.change.rework import reopen_for_findings
from architect_framework.application.fsm.blocked_resolution import record_blocked_transition
from architect_framework.application.kernel.idempotency import run_ask_user_idempotent, run_finalize_idempotent
from architect_framework.application.read_models.progress import attach_progress
from architect_framework.application.run_service_recovery import (
    finalize_run_with_recovery,
    reconcile_committed_revisions,
)
from architect_framework.application.stages.repair_impact import generation, pending_pages
from architect_framework.application.stages.stage1_audit import JOB_ID as AUDIT_JOB_ID
from architect_framework.application.stages.stage0_decision import DP_ID
from architect_framework.application.stages.stage3_wave import authored_pages, committed_digests
from architect_framework.application.stages.stage3_wave_audit import (
    has_wave_baseline_entry,
    reconcile_and_audit_wave_complete,
    runtime_complete_snapshot,
)
from architect_framework.application.stages.stage4_lineage import BLOCKING as CRITIC_BLOCKING
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import PipelineError, SecurityError
from architect_framework.interfaces.mcp.http_limits import MAX_CALL_BYTES, MAX_PAGE_BYTES, MAX_PAGES_PER_CALL
from architect_framework.interfaces.mcp.tools_jobs_interactions import (
    check_host_log_evidence,
    execute_answer_interaction,
    repair_plan_approval,
    session_log_entry,
)
from architect_framework.interfaces.mcp.tools_jobs_order import complete_job_in_order


class JobTools:
    """Hand-in of finished jobs, answers to the person, and the signed completion receipt."""

    # 3. architect_job_complete
    def architect_job_complete(
        self,
        job_id: str,
        agent_id: str = "",
        payload: Mapping[str, Any] | None = None,
        pages: Mapping[str, Any] | None = None,
        lease_token: Mapping[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        self._authorize("architect_job_complete")
        track_wave = self.fsm.current_state == "STAGE3_WAVE_AUTHORING" and (
            job_id.startswith("wave:") or has_wave_baseline_entry(self.workspace_root)
        )
        pre_runtime = runtime_complete_snapshot(self.workspace_root, job_id) if track_wave else None
        if hasattr(self, "run_service"):
            self.run_service.recover_workspace()
        def _post_commit() -> dict[str, Any] | None:
            if hasattr(self, "run_service"):
                reconcile_committed_revisions(self.run_service)
            return reconcile_and_audit_wave_complete(self, pre_runtime, job_id) if pre_runtime is not None else None

        res = complete_job_in_order(
            self, job_id=job_id, agent_id=agent_id, payload=payload, pages=pages,
            lease_token=lease_token, idempotency_key=idempotency_key, post_commit=_post_commit,
        )
        return attach_progress(self.workspace_root, res, plugin_root=self.plugin_root, layout=self.layout)

    def _refuse_unsafe_content(self, pages: Mapping[str, Any] | None, payload: Mapping[str, Any] | None) -> None:
        """Size limits (http_limits constants) and the secret scan, before the lease is spent and before any write."""
        texts = {str(path): str(content) for path, content in (pages or {}).items()}
        if payload:
            texts["payload"] = json.dumps(payload, indent=2)
        sizes = {name: len(text.encode("utf-8")) for name, text in texts.items()}
        oversized = [name for name, size in sizes.items() if size > MAX_PAGE_BYTES]
        if oversized or len(pages or {}) > MAX_PAGES_PER_CALL or sum(sizes.values()) > MAX_CALL_BYTES:
            raise SecurityError(
                "ERR-CONTENT-TOO-LARGE",
                f"{len(texts)} item(s), {sum(sizes.values())} bytes; limits: {MAX_PAGE_BYTES} bytes per page, "
                f"{MAX_CALL_BYTES} per call, {MAX_PAGES_PER_CALL} pages per call; too large: {oversized[:5]}. "
                "No files were written.",
            )
        findings = [finding for name, text in texts.items() for finding in self.scanner.scan_text(text, name)]
        if findings:
            raise SecurityError("ERR-SECRET-IN-ARTIFACT", f"{'; '.join(findings[:5])}. No files were written.")

    def _safe_job_filename(self, job_id: str) -> str:
        # KRN-015: after stop/abort no further commits are accepted.
        if self.run_service.writes_blocked:
            raise PipelineError("ERR-RUN-STOPPED", "Run is stopped; job commits are blocked.")
        # KRN-009 (P0): job_id is a logical ID; only its on-disk filename form is sanitized.
        safe = job_id.replace(":", "_").replace("/", "_").replace("\\", "_")
        if ".." in safe or not safe or "\x00" in job_id:
            raise SecurityError("ERR-UNAUTHORIZED-WRITE", f"Unsafe job_id: {job_id!r}")
        return safe

    def _pending_reviews(self, job_id: str, payload: Mapping[str, Any] | None) -> frozenset[str]:
        """Which reviewer verdict a payload for this job is; each must be the one the run is waiting for."""
        kinds: set[str] = set()
        if not payload:
            return frozenset(kinds)
        decision = self.stage_execution.decision
        if job_id == decision.policy().job_id:
            if not decision.ladder().expects(job_id):
                raise PipelineError(
                    "ERR-STAGE-PRECONDITION-FAILED",
                    f"no reviewer job {job_id!r} is pending; the verdict was not accepted.",
                )
            kinds.add("decision")
        stage2_dec = self.stage_execution.stage2_decision()
        s2_ladder = stage2_dec.reviewer_ladder_for_job(job_id)
        if s2_ladder is not None:
            if not s2_ladder.expects(job_id):
                raise PipelineError(
                    "ERR-STAGE-PRECONDITION-FAILED",
                    f"no reviewer job {job_id!r} is pending; the verdict was not accepted.",
                )
            kinds.add("planes")
        if job_id == AUDIT_JOB_ID:
            reaudit = self.fsm.current_state == "STAGE3_WAVE_AUTHORING" and open_change(self.workspace_root)
            if self.fsm.current_state != "STAGE1_HARVESTING" and not reaudit:
                raise PipelineError(
                    "ERR-STAGE-PRECONDITION-FAILED",
                    f"no audit job is pending in state {self.fsm.current_state}; the report was not accepted.",
                )
            kinds.add("audit")
        if job_id == self.stage_execution.critic.plan.job_id("review"):
            if (
                self.fsm.current_state != "STAGE4_VERIFICATION_AND_JEV"
                or self.stage_execution.critic.status()["state"] != "NEEDS_CRITIC"
            ):
                raise PipelineError(
                    "ERR-STAGE-PRECONDITION-FAILED",
                    f"no critic job is pending in state {self.fsm.current_state}; the verdict was not accepted.",
                )
            kinds.add("critic")
        return frozenset(kinds)

    @staticmethod
    def _inert_completion(job_id: str, agent_id: str, idempotency_key: str | None) -> dict[str, Any]:
        # C04 explicit inert no-write path: no pages, no payload -> provably no
        # file mutation; labelled and harmless for idempotent retries.
        return {
            "status": "ACCEPTED",
            "job_id": job_id,
            "agent_id": agent_id,
            "pages_committed": 0,
            "payload_accepted": False,
            "lease_verified": False,
            "lease": "not_required_no_writes",
            "writes_performed": 0,
            "no_write_completion": True,
            "idempotency_key": idempotency_key or f"job_complete:{job_id}",
            "receipt_id": None,
        }

    def _accept_reviews(
        self, reviews: frozenset[str], job_id: str, who: str, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Hand the verdict to the service that waits for it; a blocking critic verdict stops the completion."""
        fields: dict[str, Any] = {}
        verdict = None
        if "critic" in reviews:
            critic_result = self._accept_critic(job_id, who, payload)
            if critic_result.get("status") == "BLOCKED":
                return {"blocked": critic_result, "fields": fields}
            fields["critic"] = critic_result
        if "audit" in reviews:
            audit_result = self.stage_execution.audit.accept(job_id, who, payload)
            if audit_result:
                fields["audit"] = audit_result
        if "decision" in reviews:
            outcome = self.stage_execution.decision.accept_verdict(job_id, who, payload)
            verdict = {"status": outcome.status, "choice": outcome.choice, "rail": outcome.rail, "reasons": outcome.reasons}
        if "planes" in reviews:
            verdict = self.stage_execution.stage2_planner().accept_decision_verdict(job_id, who, payload)
        if verdict:
            fields["decision"] = verdict
        return {"blocked": None, "fields": fields}

    def _completion_identity(
        self, job_id: str, files: dict[str, str], page_args: set[str]
    ) -> tuple[dict[str, str], str]:
        base = f"job_complete:{job_id}{self._attempt_tag()}"
        pages = [p for p in files if Path(p).as_posix() in {Path(a).as_posix() for a in page_args}]
        if not pages:
            return files, f"{base}:{self._digest(files)}"
        recorded = committed_digests(self.workspace_root)
        # reopened pages are not protected
        held = authored_pages(self.workspace_root, pages) - set(pending_pages(self.workspace_root))
        mine = {p: recorded[p][0] for p in held if p in recorded and recorded[p][0].startswith(f"job_complete:{job_id}:")}
        fresh = {p: c for p, c in files.items() if p not in mine}
        if not any(p in fresh for p in pages):
            return files, mine[pages[0]]  # a replay: the original key answers with the original receipt, no write
        # A stale file under a new page (a truncated leftover) is part of the identity: healing it is a new commit.
        on_disk = {
            p: (self.workspace_root / p).read_bytes().hex() if (self.workspace_root / p).is_file() else ""
            for p in fresh
        }
        return fresh, f"{base}:{self._digest({p: [fresh[p], on_disk[p]] for p in pages if p in fresh})}"

    @staticmethod
    def _digest(files: Mapping[str, str]) -> str:
        return hashlib.sha256(json.dumps(files, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    def _attempt_tag(self) -> str:
        """A re-dispatched job (a critic attempt, a reopened page) is a new commit, never a replay of the first."""
        rounds, attempts = generation(self.workspace_root), len(self.stage_execution.critic.attempts())
        return f":g{rounds}a{attempts}" if rounds or attempts else ""

    def _accept_critic(self, job_id: str, agent_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Record the critic's attempt; a failing verdict reopens its pages, an exhausted budget blocks the run."""
        outcome = self.stage_execution.critic.accept(job_id, agent_id, payload)
        if outcome["status"] == "REWORK":
            reopen_for_findings(self.workspace_root, payload.get("findings") or [], pages=outcome["reopen"], run_id=self.fsm.ensure_run_id())
            self.fsm.transition_to("STAGE3_WAVE_AUTHORING", f"Critic attempt {outcome['attempt']} failed pages; rework", expected_version=self.fsm.state_version)
        elif outcome["status"] in CRITIC_BLOCKING:
            code, reason = CRITIC_BLOCKING[outcome["status"]]
            record_blocked_transition(
                self.fsm, self.contracts_repo, reason=reason, code=code, stage="stage4", current_state=self.fsm.current_state
            )
            return {**self.run_service.blocked_result(reason=reason, code=code, stage="stage4"), "attempt": outcome["attempt"]}
        return outcome

    # 4. architect_ask_user
    def architect_ask_user(
        self,
        request_id: str,
        option_id: str | None = None,
        option_ids: Sequence[str] | None = None,
        text: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """The person's structured answer to an open interaction request, relayed by the model (SPEC_06 S06.4)."""
        return self.answer_interaction(
            request_id,
            option_ids=[*(option_ids or []), *([option_id] if option_id else [])],
            text=text,
            idempotency_key=idempotency_key,
            assurance="model_relayed",
        )

    def answer_interaction(
        self,
        request_id: str,
        *,
        option_ids: Sequence[str] = (),
        text: str | None = None,
        idempotency_key: str | None = None,
        assurance: str = "model_relayed",
    ) -> dict[str, Any]:
        """One use case for the MCP tool and the CLI verb: the same validation, the binding is only the recorded assurance.

        Not named `architect_*`, so no tool call can reach it with an assurance of its own choosing.
        """
        self._authorize("architect_ask_user")
        return run_ask_user_idempotent(
            self, request_id, option_ids, text, idempotency_key,
            lambda: self._wrap_run_envelope(
                self._execute_answer_interaction(request_id, option_ids, text, idempotency_key, assurance)
            ),
        )

    def _execute_answer_interaction(
        self, request_id: str, option_ids: Sequence[str], text: str | None, idempotency_key: str | None, assurance: str
    ) -> dict[str, Any]:
        return execute_answer_interaction(self, request_id, option_ids, text, idempotency_key, assurance)

    def _repair_plan_approval(self, request: Mapping[str, Any], answer: Mapping[str, Any]) -> None:
        repair_plan_approval(self, request, answer)

    def _check_host_log_evidence(
        self, question_id: str, host_session_log: Mapping[str, Any] | str | None
    ) -> dict[str, Any]:
        return check_host_log_evidence(self, question_id, host_session_log)

    def _session_log_entry(self, candidate: Path, question_id: str) -> dict[str, Any] | None:
        return session_log_entry(self, candidate, question_id)
    def _pending_verification_state(self) -> dict[str, Any]:
        """POST-C04: unresolved pending verification markers for downstream honesty."""
        pending: list[dict[str, Any]] = []
        for relative, status in (
            (self.layout.rel("blocked_marker", name="DP-01-default-assumed"), "JEV_UNAVAILABLE_DEFAULT_ASSUMED"),
            (self.layout.rel("jev_blocked_marker", name=DP_ID), "BLOCKED_WAITING_FOR_JEV"),
        ):
            path = self.workspace_root / relative
            if path.is_file() and not path.is_symlink():
                raw = path.read_bytes()
                pending.append({"decision_point": "DP-01", "marker": relative, "status": status, "sha256": hashlib.sha256(raw).hexdigest()})
        fields = self.run_service.pending_fields()
        if fields:
            pending.append({"decision_point": DP_ID, "marker": fields["blocked_markers"][0], "status": "DECISION_OPEN"})
        return {"pending": pending, "pending_count": len(pending)}

    # 5. architect_run_finalize
    def architect_run_finalize(self, idempotency_key: str | None = None) -> dict[str, Any]:
        self._authorize("architect_run_finalize")
        def _finalize() -> dict[str, Any]:
            res = self._execute_run_finalize()
            rid = res.get("receipt_id")
            return self._wrap_run_envelope(
                res,
                default_action="FINALIZE",
                default_receipt={"receipt_id": rid} if rid else None,
            )

        res = run_finalize_idempotent(self, idempotency_key, _finalize)
        return attach_progress(self.workspace_root, res, plugin_root=self.plugin_root, layout=self.layout)

    def _execute_run_finalize(self) -> dict[str, Any]:
        from architect_framework.application.documents.disk_sync import sync_disk_revisions  # noqa: PLC0415

        if hasattr(self, "run_service"):
            self.run_service.recover_workspace()
        sync_disk_revisions(self.workspace_root, run_id=self.fsm.ensure_run_id(), layout=self.layout)
        # POST-C04/CB-01: a receipt must never be PASS-shaped while DP-01 live JEV
        # verification is still pending. Fail closed before any signing.
        pending = self._pending_verification_state()
        if pending["pending_count"]:
            raise PipelineError(
                "ERR-JEV-VERIFICATION-PENDING",
                "Cannot finalize: pending verification remains unresolved ("
                + ", ".join(f"{item['marker']} ({item['status']})" for item in pending["pending"])
                + "). Resolve live JEV verification or the human gate before signing a receipt.",
            )
        # KRN-015 (P0): finalize is NOT unconditional — only from a state that allows FINALIZED_DONE.
        allowed_next = self.fsm.allowed_transitions.get(self.fsm.current_state, [])
        if self.fsm.current_state != "FINALIZED_DONE" and "FINALIZED_DONE" not in allowed_next:
            raise PipelineError(
                "ERR-STAGE-PRECONDITION-FAILED",
                f"Cannot finalize from state {self.fsm.current_state}. Allowed next: {allowed_next}",
            )
        if self.stage_execution.stage_for_state(self.fsm.current_state):
            gate = self.stage_execution.advance_gate_for_state(self.fsm.current_state)
            if not gate["allowed"]:
                raise PipelineError(str(gate["code"]), f"Cannot finalize: {gate['reason']}")
        verify_service = Stage4VerificationService(
            workspace_root=self.workspace_root, contracts_repo=self.contracts_repo, gateway=self.jev_gateway, harness_id=self.active_harness_id,
        )
        return finalize_run_with_recovery(self, verify_service)
