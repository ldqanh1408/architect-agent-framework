"""Stage 4: global DAG checks, DP-07 rubrics and the completion receipt (VER-001, E2E-01, E2E-09).

1. Deterministic DAG checks DTG-01..10 (``stage4_dag``).
2. DP-07 rubrics through the JEV gateway with explicit abstain; the deterministic check is a structural floor only.
3. The receipt is signed (ed25519 with a trust root, else HMAC with the run key) only after the evidence passes
   (``stage4_receipt``).

Elsewhere: the critic, its author separation and its rework budget are ``stage4_lineage.CriticLineage``
(round 4: P06-27); cross-document coherence is DP-COHERE (P08-25).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence
import os
import re

from architect_framework.application import ports as app_ports
from architect_framework.application.decision_ladder import RECORD_SCHEMA, resolve_rail_a, write_decision_record
from architect_framework.application.decision_rail import resolve_rail_setting
from architect_framework.application.dp_registry import V1_DECISION_POINTS, load_dp_contract
from architect_framework.application.jev_gate import LADDER_FALLBACK_REASONS
from architect_framework.application.recovery import recovery_for
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.path_guard import PathGuard
from architect_framework.application.kernel.session_audit import SessionLogAuditor
from architect_framework.application.stages import (
    stage4_attestations,
    stage4_dag,
    stage4_dp07,
    stage4_entailment,
    stage4_receipt,
    stage4_review_evidence,
)
from architect_framework.application.stages.stage4_review_evidence import verify_evidence, verify_review
from architect_framework.application.stages.prompt_isolation import isolate_rail_a_subject
from architect_framework.application.stages.repair_impact import iter_architecture_pages, person_edit_impact, reopen_pages
from architect_framework.application.stages.stage4_attestations import find_contracts_root as _find_contracts_root
from architect_framework.application.stages.stage4_lineage import BLOCKING, CriticLineage, MAX_EXTRA_ROUNDS, MAX_HEAL_ROUNDS
from architect_framework.application.stages.stage4_models import CompletionReceipt, DagVerificationReport
from architect_framework.application.workspace_layout import ensure_aaf_dir, layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.domain.ports.classifier_port import ClassifierPort

REWORK_EXHAUSTED_QUESTION_ID = "rework_exhausted"
REWORK_EXHAUSTED_OPTIONS = ("extra_round", "stop")


def rework_exhausted_question(
    failing_pages: Sequence[str],
    *,
    attempt: int,
    rounds_used: int,
    max_rounds: int = MAX_HEAL_ROUNDS,
    findings: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build the S03.4 / S06.3 SELECTION request after rework exhaustion (no accept-with-findings option)."""
    pages = sorted({str(p) for p in failing_pages if str(p).strip()})
    page_summary = ", ".join(pages[:5]) + (f" (+{len(pages) - 5} more)" if len(pages) > 5 else "")
    prompt = (
        f"Review still found issues in {page_summary or 'the failing pages'} after {rounds_used} of {max_rounds} "
        "rework rounds. Choose one extra rework round or stop the run."
    )
    return {
        "id": REWORK_EXHAUSTED_QUESTION_ID,
        "type": "SELECTION",
        "subject_kind": "decision",
        "prompt": prompt,
        "attempt": int(attempt),
        "rounds_used": int(rounds_used),
        "failing_pages": pages,
        "finding_count": len(findings),
        "options": [
            {
                "option_id": "extra_round",
                "label": "One extra round",
                "detail": "Reopen only the failing pages for one additional rework round.",
            },
            {
                "option_id": "stop",
                "label": "Stop",
                "detail": "Keep the run blocked with recovery instructions and open findings.",
            },
        ],
        "select_many": False,
        "allow_text": False,
    }


def resolve_rework_exhausted(
    workspace_root: Path | str,
    answer: str,
    *,
    contracts_repo: Any | None = None,
    fsm: Any | None = None,
) -> dict[str, Any]:
    """Apply the person's `extra_round` or `stop` decision on an exhausted rework loop (S03.4, S06.3)."""
    choice = str(answer).strip()
    if choice not in REWORK_EXHAUSTED_OPTIONS:
        raise PipelineError(
            "ERR-INTERACTION-OPTION-UNKNOWN",
            f"Invalid rework exhaustion option {choice!r}; expected one of {', '.join(REWORK_EXHAUSTED_OPTIONS)}.",
        )
    root = Path(workspace_root).resolve()
    layout = layout_for(root)
    repo = contracts_repo or app_ports.get_contract_repo()
    lineage = CriticLineage(root, repo)
    st = lineage.status()
    if st["state"] != "EXHAUSTED":
        raise PipelineError(
            "ERR-STAGE-PRECONDITION-FAILED",
            f"Rework exhaustion decision requires critic state 'EXHAUSTED', got {st['state']!r}.",
        )
    attempts = lineage.attempts()
    last_attempt = attempts[-1]
    attempt_no = int(last_attempt["attempt"])
    findings = [dict(f) for f in (last_attempt.get("findings") or []) if isinstance(f, Mapping)]
    pages_digest = lineage.pages_digest()

    if choice == "extra_round":
        failing = lineage.grant_extra_round(actor="person")
    else:
        lineage.record_exhaustion_stop(actor="person")
        failing = []

    write_decision_record(
        root,
        f"rework-exhausted-attempt-{attempt_no}.json",
        {
            "schema_version": RECORD_SCHEMA,
            "dp_id": "REWORK-EXHAUSTED",
            "status": "DECIDED",
            "choice": choice,
            "rail": "human_gate",
            "decision_source": "person",
            "candidates": [
                {"key": "extra_round", "label": "One extra round"},
                {"key": "stop", "label": "Stop"},
            ],
            "evidence": findings,
            "subject_sha256": pages_digest,
            "rail_fallback_reason": "",
            "attempt": attempt_no,
        },
    )

    if choice == "extra_round":
        reopened = reopen_pages(root, {page: ["critic_finding"] for page in failing})
        from architect_framework.application.fsm.blocked_resolution import archive_blocked_markers
        from architect_framework.application.stages.stage_runner import clear_stage_execution

        clear_stage_execution(root)
        archived = archive_blocked_markers(layout)
        marker = archived[0] if archived else "stage4-rework-exhausted"
        if fsm is not None and fsm.current_state == "BLOCKED_NEEDS_HUMAN":
            fsm.apply_event(
                "RESOLVED",
                f"Resolved {marker}: person authorized one extra critic rework round",
                expected_version=fsm.state_version,
                actor="user",
                marker=marker,
                resume_state="STAGE3_WAVE_AUTHORING",
            )
        granted = lineage.extra_rounds_granted()
        return {
            "decision": "extra_round",
            "reopened_pages": reopened,
            "extra_rounds_granted": granted,
            "remaining_extra_rounds": max(0, MAX_EXTRA_ROUNDS - granted),
        }

    code, reason = BLOCKING["EXHAUSTED"]
    return {
        "decision": "stop",
        "code": code,
        "reason": reason,
        "recovery": recovery_for(repo, code, reason),
    }


class Stage4VerificationService:
    """Verifies the DAG, evaluates DP-07 rubrics and signs the completion receipt."""

    def __init__(
        self,
        workspace_root: Path | str,
        contracts_repo: app_ports.ContractRepoPort | None = None,
        gateway: app_ports.JevGatewayPort | None = None,
        key_provider: KeyProvider | None = None,
        harness_id: str | None = None,
        eval_dir: Path | None = None,
        classifier: ClassifierPort | None = None,
        frame_catalog: app_ports.FrameCatalogPort | None = None,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.contracts_repo = contracts_repo or app_ports.get_contract_repo()
        self.gateway = gateway or app_ports.get_jev_gateway()
        self.classifier = classifier
        active_key = KeyProvider.active_run_key()
        self._key_was_active_at_construction = key_provider is not None or active_key is not None
        self.key_provider = key_provider or active_key or KeyProvider.get_run_key()
        self.harness_id = harness_id
        self.eval_dir = eval_dir
        self.frame_catalog = frame_catalog
        contracts_root = _find_contracts_root(self.workspace_root) / "contracts"
        self.session_auditor = SessionLogAuditor(contracts_root)
        self.layout = layout_for(self.workspace_root)
        self.aaf_dir = self.layout.aaf_dir
        ensure_aaf_dir(self.aaf_dir)

    def _verify_tree_approval(self) -> tuple[bool, dict[str, Any], str]:
        return stage4_attestations.verify_tree_preview(self)

    def _verify_source_snapshot(self) -> tuple[bool, str]:
        return stage4_attestations.verify_source_snapshot(self)

    def _verify_canonical_ledger(self) -> tuple[bool, list[dict[str, Any]], str]:
        return stage4_attestations.verify_canonical_ledger(self)

    def record_dag_findings(self, report: DagVerificationReport) -> None:
        """Persist DAG findings and resolve findings that pass on a newer revision."""
        CriticLineage(self.workspace_root, self.contracts_repo).record_dag_findings(report.findings, report.checks)

    def verify_dag(self, *, record_findings: bool = False) -> DagVerificationReport:
        """Fail-closed verification of graph, signed plan, source snapshot and ledger."""
        report = stage4_dag.verify_dag(self)
        if record_findings:
            self.record_dag_findings(report)
        return report

    def person_edit_impact(self) -> dict[str, Any]:
        """Return unreviewed person-edited pages and downstream dependents (S09.2, S08.5)."""
        return person_edit_impact(self.workspace_root)

    def audit_entailment(
        self, pages: Sequence[Path | str] | None = None, *, run_id: str = "", hmac_secret: str | None = None,
        sample_size: int | None = None, min_confidence: float | None = None, classifier: ClassifierPort | None = None,
    ) -> dict[str, Any]:
        """Run Stage 4 DP-CITE entailment audit across pages via `EntailmentAuditSpec` (`SPEC_21 S21.4`)."""
        return stage4_entailment.run_entailment_audit(
            self, pages=pages, run_id=run_id, hmac_secret=hmac_secret,
            sample_size=sample_size, min_confidence=min_confidence, classifier=classifier,
        )

    def resolve_verification_rail(
        self,
        pages: Sequence[Path | str] | None = None,
        *,
        dp_id: str = "DP-07",
        min_confidence: float | None = None,
        rail_b_verdict: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve Stage 4 verification using the configured decision rail (S03.4, S04.3).

        Mode ``b`` (or ``auto`` without a Rail A key) routes directly to Rail B (critic job) without calling Rail A.
        Mode ``a`` (or ``auto`` with a key) queries Rail A; any error, missing key, empty page set, or abstain records
        ``rail_fallback_reason`` and falls back to Rail B — never to PASS.
        """
        if dp_id not in V1_DECISION_POINTS:
            raise SchemaError("ERR-SCHEMA-VALIDATION-FAILED", f"Unknown Stage 4 decision point {dp_id!r}.")
        contract = load_dp_contract(self.contracts_repo, dp_id)
        if min_confidence is None:
            min_confidence = float(contract["min_confidence"])
        if dp_id == stage4_entailment.DP_ID:
            return self.audit_entailment(pages=pages, min_confidence=min_confidence)
        setting = resolve_rail_setting(self.workspace_root, os.environ)
        if pages is None:
            raw_pages: Sequence[Path | str] = iter_architecture_pages(self.workspace_root)
        else:
            raw_pages = pages
        validated_pages: list[tuple[str, Path]] = []
        for raw_p in raw_pages:
            resolved = PathGuard.assert_within_root(raw_p, self.workspace_root, allow_symlinks=False)
            rel = resolved.relative_to(self.workspace_root).as_posix()
            if not resolved.is_file() or resolved.is_symlink():
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Verification page is missing or not a regular file: {rel}",
                )
            validated_pages.append((rel, resolved))

        def _rail_b_result(fallback_reason: str, seen_verdicts: dict[str, dict[str, Any]], seen_findings: list[dict[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {
                "configured_mode": setting.mode,
                "effective_rail": "rail_b",
                "rail_fallback_reason": fallback_reason,
                "requires_critic_job": True,
                "verdicts": seen_verdicts,
                "findings": seen_findings,
            }
            if rail_b_verdict is not None:
                checked = self.verify_review(rail_b_verdict, dp_id=dp_id, min_confidence=min_confidence)
                result["verdict_valid"] = checked["valid"]
                result["verdict_problems"] = checked["problems"]
                result["review_result"] = checked
            return result

        if setting.mode == "b":
            return _rail_b_result("", {}, [])
        if not validated_pages:
            gateway = self.gateway
            has_key = gateway is not None and bool(getattr(gateway, "rail_a", False)) and (
                not hasattr(gateway, "api_key") or bool(getattr(gateway, "api_key", None))
            )
            fallback_reason = (
                "key_missing"
                if setting.mode == "a" and not has_key
                else ("" if setting.mode == "auto" and not has_key else "abstain")
            )
            return _rail_b_result(fallback_reason, {}, [])
        verdicts: dict[str, dict[str, Any]] = {}
        findings: list[dict[str, Any]] = []
        for rel, resolved in validated_pages:
            try:
                content = resolved.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise SchemaError(
                    "ERR-SCHEMA-VALIDATION-FAILED",
                    f"Verification page {rel} could not be read as UTF-8: {exc}",
                ) from exc
            verified, reason = resolve_rail_a(
                self.workspace_root,
                dp_id,
                isolate_rail_a_subject(dp_id, {"path": rel, "content": content}),
                min_confidence=min_confidence,
                pass_choice="pass",
                valid_choices=("pass", "fail"),
                jev_gateway=self.gateway,
                eval_dir=self.eval_dir,
            )
            if verified is None:
                fallback_reason = reason or ""
                if fallback_reason and fallback_reason not in LADDER_FALLBACK_REASONS:
                    fallback_reason = "abstain"
                return _rail_b_result(fallback_reason, verdicts, findings)
            verdicts[rel] = dict(verified)
            if verified["choice"] == "fail":
                findings.append(
                    {
                        "severity": "major",
                        "error_code": "ERR-SPINE-INCOMPLETE",
                        "message": f"Rail A verification failed {rel}.",
                        "target_page": rel,
                    }
                )
        return {
            "configured_mode": setting.mode,
            "effective_rail": "rail_a",
            "rail_fallback_reason": "",
            "requires_critic_job": False,
            "verdicts": verdicts,
            "findings": findings,
        }

    def verify_evidence(
        self,
        evidence: Mapping[str, Any],
        *,
        packet: Mapping[str, Any] | None = None,
        goal: str = "",
        default_doc_path: str = "",
    ) -> None:
        """Verify one evidence quote against the workspace or review packet (S09.7)."""
        stage4_review_evidence.verify_evidence(
            self.workspace_root, evidence, packet=packet, goal=goal, default_doc_path=default_doc_path
        )

    def verify_review(
        self,
        payload: Mapping[str, Any],
        *,
        packet: Mapping[str, Any] | None = None,
        dp_id: str | None = None,
        min_confidence: float | None = None,
        author_agent: str = "",
        goal: str = "",
    ) -> dict[str, Any]:
        """Verify a Stage 4 review packet, Rail B verdict, or critic verdict/findings (S09.7, S04.1)."""
        if min_confidence is None:
            min_confidence = float(load_dp_contract(self.contracts_repo, dp_id or "DP-07")["min_confidence"])
        return stage4_review_evidence.verify_review(
            self.workspace_root,
            payload,
            packet=packet,
            dp_id=dp_id,
            min_confidence=min_confidence,
            author_agent=author_agent,
            goal=goal,
        )

    def evaluate_specialist_rubrics(self, pages: list[Path]) -> dict[str, str]:
        """Evaluates deterministic DP-07 structural rubrics across generated pages (S03.4)."""
        root_prefix = f"{self.layout.root_name}/"

        def dp07_rubric_check(subject: dict[str, Any]) -> bool:
            c = subject.get("content", "")
            lines = c.splitlines()
            if not c or len(lines) < 15:
                return False
            if "{{EACH_" in c or "<PLACEHOLDER>" in c or "TODO: " in c:
                return False
            if root_prefix in c or "SKILL.md" in c or "domain-rules.md" in c:
                return False
            secs = set(re.findall(r"^##\s+([1-9]|10)\.\s+", c, re.MULTILINE))
            if len(secs) < 8:
                return False
            return True

        results: dict[str, str] = {}
        for p in pages:
            rel = p.resolve().relative_to(self.workspace_root).as_posix()
            content = p.read_text(encoding="utf-8", errors="ignore")
            results[rel] = "pass" if dp07_rubric_check({"path": rel, "content": content}) else "fail"
        return results

    def evaluate_dp07_checklist(
        self, page_path: Path | str, *, slot_checklist: Sequence[str] | str = (),
        completion_evidence: Sequence[str] | str = (), validators: Sequence[str] = (),
        environ: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """Evaluate each DP-07 checklist and completion_evidence item for one page without running validators."""
        return stage4_dp07.evaluate_dp07_checklist_items(
            self.workspace_root, self.contracts_repo, self.gateway, page_path,
            slot_checklist=slot_checklist, completion_evidence=completion_evidence, validators=validators,
            environ=environ if environ is not None else os.environ,
            eval_dir=self.eval_dir, frame_catalog=self.frame_catalog,
        )

    def evaluate_dp07_pages(
        self, *, pages: Sequence[Path | str] | None = None, page_specs: Mapping[str, Mapping[str, Any]] | None = None,
        environ: Mapping[str, str] | None = None, run_id: str | None = None, attempt: int = 1,
        parent_attempt: int | None = None, prior_findings: Sequence[Mapping[str, Any]] = (), author_agent: str = "",
    ) -> dict[str, Any]:
        """Evaluate DP-07 checklist & completion_evidence across workspace pages before critic dispatch."""
        return stage4_dp07.evaluate_dp07_pages(
            self.workspace_root, self.contracts_repo, self.gateway, pages=pages, page_specs=page_specs,
            environ=environ, eval_dir=self.eval_dir, frame_catalog=self.frame_catalog, run_id=run_id,
            attempt=attempt, parent_attempt=parent_attempt, prior_findings=prior_findings, author_agent=author_agent,
        )

    def apply_dp07_rework(
        self, findings: Sequence[Mapping[str, Any]], *, current_round: int = 1,
        max_rounds: int = MAX_HEAL_ROUNDS, run_id: str = "run-default", state_version: int = 0,
    ) -> dict[str, Any]:
        """Schedule section-scoped rework for DP-07 not_met findings."""
        return stage4_dp07.apply_dp07_rework(
            self.workspace_root, findings, current_round=current_round, max_rounds=max_rounds,
            run_id=run_id, state_version=state_version,
        )

    def verify_completion_receipt(self) -> dict[str, Any]:
        """Verify the receipt signature and compare it with current evidence (see stage4_receipt)."""
        return stage4_receipt.verify_completion_receipt(self)

    def finalize_and_sign_receipt(
        self,
        run_id: str = "run-default",
    ) -> CompletionReceipt:
        """Sign the full receipt only after live, fail-closed evidence verification.

        L2 requires a verifier-backed host session event supplied by the host
        integration, never a caller boolean.
        """
        return stage4_receipt.finalize_and_sign_receipt(self, run_id)


__all__ = [
    "CompletionReceipt",
    "DagVerificationReport",
    "MAX_HEAL_ROUNDS",
    "REWORK_EXHAUSTED_OPTIONS",
    "REWORK_EXHAUSTED_QUESTION_ID",
    "Stage4VerificationService",
    "resolve_rework_exhausted",
    "rework_exhausted_question",
    "verify_evidence",
    "verify_review",
]
