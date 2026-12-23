"""Stage 4 completion receipt: verification and signing (split from stage4_verify)."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from architect_framework.application.catalog_pin import pinned_digest
from architect_framework.application.change.recompute import assert_recomputed, close_change, supersede_receipt
from architect_framework.application.decision_rail import resolve_decision_model
from architect_framework.application.documents.disk_sync import inspect_disk_vs_head, sync_disk_revisions
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.kernel.session_audit import SESSION_LOG_ATTESTATION_CEILING
from architect_framework.application.kernel.state_repair import read_state_json
from architect_framework.application.kernel.state_seal import sign_receipt_ed25519, verify_receipt_ed25519
from architect_framework.application.read_models.run_report import (
    RUN_REPORT_REL,
    collect_run_report_records,
    render_run_report,
)
from architect_framework.application.run_identity import RunIndex
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.plan_approval import approved_actor
from architect_framework.application.stages.repair_impact import (
    digest_text,
    file_digest,
    iter_architecture_pages,
    page_digests,
    person_edit_impact,
)
from architect_framework.application.stages.stage4_entailment import AUDIT_FILENAME as DP_CITE_AUDIT_FILENAME
from architect_framework.application.stages.stage4_findings import open_blocker_findings, unresolved_receipt_items
from architect_framework.application.stages.stage4_lineage import CriticLineage, evidence_coverage
from architect_framework.application.stages.stage4_models import CompletionReceipt
from architect_framework.application.stages.stage4_receipt_helpers import (
    RECEIPT_SCHEMA,
    SIGNATURE_KINDS as SIGNATURE_KINDS,
    _actual_report_sha256,
    _approval_record,
    _coverage_metrics,
    _decision_rail_record,
    _decision_records,
    _installed_artifact,
    _prior_receipt,
    _rail_fallback_reason,
    _schema_tampered_fields,
    _stale_paths,
    _status_markdown,
)
from architect_framework.application.stages.stage4_receipt_jobs import (
    collect_receipt_jobs,
    helper_agents_report_line,
    receipt_jobs_match,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, TamperError
from architect_framework.domain.identity import canonical_json, workspace_id_for

if TYPE_CHECKING:
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService

MINIMUM_PRODUCTION_LEVEL = "L1"
ATTESTATION_LEVELS: frozenset[str] = frozenset({"L0", "L1", "L2", "L3"})


def _tampered(status: str, fields: list[str], reason: str) -> dict[str, Any]:
    return {"status": status, "verdict": "TAMPERED", "field": fields[0], "tampered_fields": fields, "reason": reason}


def _stale(reason: str, changed: list[str], changed_paths: list[str], **extra: Any) -> dict[str, Any]:
    return {"status": "STALE_GATE", "verdict": "STALE", "reason": reason, "changed": changed, "changed_paths": changed_paths, **extra}


def _verify_coverage(svc: Stage4VerificationService) -> dict[str, Any]:
    """Read-only evidence coverage for offline verify (S08.3: never derives or writes)."""
    root = svc.workspace_root
    layout = layout_for(root)
    preview_path, ledger_path, lineage_path = (layout.path(k) for k in ("tree_preview", "canonical_ledger", "critic_lineage"))
    preview = read_state_json(preview_path, "tree_preview") or {}
    cat_digest = pinned_digest(root) or ""
    origins: dict[str, Any] = {}
    if cat_digest:
        manifest_path = layout.path("derived_dir") / cat_digest / "manifest.json"
        if manifest_path.is_file() and not manifest_path.is_symlink():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt derived manifest {manifest_path}: {exc}") from exc
            for leaf in manifest.get("leaves") or []:
                if leaf.get("key"):
                    digests = leaf.get("descriptor_digests") or {}
                    origins[leaf["key"]] = {
                        "root": leaf.get("origin_root", ""),
                        "digest": hashlib.sha256("\n".join(f"{k}:{v}" for k, v in sorted(digests.items())).encode("utf-8")).hexdigest(),
                    }
    return {
        "plan_digest": str(preview.get("digest", "")),
        "plan_file_digest": file_digest(preview_path) if preview_path.is_file() else "",
        "ledger_digest": file_digest(ledger_path) if ledger_path.is_file() else "",
        "lineage_digest": file_digest(lineage_path) if lineage_path.is_file() else "",
        "page_digests": page_digests(root),
        "attempt_lineage": CriticLineage(root, svc.contracts_repo).attempts(),
        "actor": approved_actor(preview),
        "catalog_digest": cat_digest,
        "leaf_origins": origins,
    }


def _tampered_fields(svc: Stage4VerificationService, data: dict[str, Any]) -> list[str]:
    """Diagnose which receipt field(s) disagree with workspace truth when signature verification fails."""
    layout = layout_for(svc.workspace_root)
    coverage = _verify_coverage(svc)
    found = [k for k, expected in coverage.items() if data.get(k) != expected]
    expected_approval, actual_approval = _approval_record(layout), data.get("approval")
    if actual_approval != expected_approval:
        sub_diff = isinstance(actual_approval, dict) and (
            actual_approval.get("subject_digest") != expected_approval.get("subject_digest")
            or (actual_approval.get("subject_digest") != data.get("plan_digest") and "plan_digest" not in found)
        )
        found.append("approval.subject_digest" if sub_diff else "approval")
    expected_scalars: dict[str, Any] = {
        "workspace_id": workspace_id_for(svc.workspace_root), "status": "FINALIZED_DONE", "dag_status": "PASS",
        "core_assurance": "PASS", "specialist_assurance": "NOT_CONFIGURED", "attestation_ceiling": SESSION_LOG_ATTESTATION_CEILING,
        "verified_pages": len(coverage["page_digests"]), "unresolved_items": unresolved_receipt_items(svc.workspace_root),
        "c1_to_c6_coverage": _coverage_metrics(layout).get("metrics", {}), "decisions": _decision_records(layout), "artifact": _installed_artifact(svc.contracts_repo),
    }
    found.extend(k for k, expected in expected_scalars.items() if data.get(k) != expected)
    expected_run_id = (read_state_json(layout.path("pipeline_state"), "pipeline_state") or {}).get("run_id")
    if isinstance(expected_run_id, str) and expected_run_id and data.get("run_id") != expected_run_id:
        found.append("run_id")
    run_entry = RunIndex.for_layout(layout).entry(str(expected_run_id or data.get("run_id") or ""))
    if run_entry and run_entry.get("receipt_id") and data.get("receipt_id") != run_entry["receipt_id"]:
        found.append("receipt_id")
    actual_report = _actual_report_sha256(svc.workspace_root)
    if not actual_report or data.get("report_sha256") != actual_report:
        found.append("report_sha256")
    dp_verdicts = data.get("dp_verdicts")
    if isinstance(dp_verdicts, dict) and {str(k).replace("\\", "/") for k in dp_verdicts} != set(coverage["page_digests"]):
        found.append("dp_verdicts")
    sk, sig = data.get("signature_kind"), str(data.get("hmac_signature") or "")
    if (sk == "hmac" and sig.startswith("ed25519:")) or (sk == "ed25519" and not sig.startswith("ed25519:")):
        found.append("signature_kind")
    if isinstance(data.get("supersedes"), str) and not (layout.path("receipts_dir") / f"{data['supersedes']}.json").is_file():
        found.append("supersedes")
    if "jobs" in data:
        expected_jobs = collect_receipt_jobs(
            svc.workspace_root,
            contracts_repo=svc.contracts_repo,
            harness_id=svc.harness_id,
            run_id=str(expected_run_id or data.get("run_id") or "") or None,
        )
        if not receipt_jobs_match(data.get("jobs"), expected_jobs):
            found.append("jobs")
    return sorted(set(found)) or ["hmac_signature"]


def _receipt_signature_problem(svc: Stage4VerificationService) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Return ``(receipt, None)`` when it loads, schema-validates and verifies, else ``({}, verdict)``."""
    path = layout_for(svc.workspace_root).path("completion_receipt")
    if not path.is_file() or path.is_symlink():
        return {}, {"status": "MISSING", "verdict": "NO_RECEIPT", "reason": "completion receipt is missing or unsafe"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {}, _tampered("INVALID", ["completion_receipt"], f"receipt JSON malformed: {type(exc).__name__}")
    if not isinstance(data, dict):
        return {}, _tampered("INVALID", ["completion_receipt"], "receipt must be a JSON object")
    schema_bad = _schema_tampered_fields(data)
    if schema_bad:
        return {}, _tampered("INVALID", schema_bad, f"receipt failed schema validation on {', '.join(schema_bad)}")
    signature_kind, signature = data["signature_kind"], data["hmac_signature"]
    canonical = canonical_json({k: v for k, v in data.items() if k != "hmac_signature"})
    if signature_kind == "ed25519":
        store = RunKeyStore(svc.workspace_root)
        trust_root = store.trust_root()
        if not trust_root.exists():
            return {}, {"status": "UNVERIFIABLE_KEY_UNAVAILABLE", "verdict": "UNVERIFIABLE_KEY_UNAVAILABLE", "reason": "the workspace trust-root key store is not available"}
        try:
            verify_receipt_ed25519(trust_root, store.public_dir, canonical, signature)
        except TamperError:
            return {}, _tampered("INVALID_SIGNATURE", _tampered_fields(svc, data), "receipt signature does not cover the current receipt fields")
        return data, None
    if not svc._key_was_active_at_construction:
        return {}, {"status": "UNVERIFIABLE_KEY_UNAVAILABLE", "verdict": "UNVERIFIABLE_KEY_UNAVAILABLE", "reason": "the ephemeral signing key is not available in this process"}
    try:
        svc.key_provider.verify(canonical, signature)
    except (TamperError, TypeError):
        return {}, _tampered("INVALID_SIGNATURE", _tampered_fields(svc, data), "receipt signature does not cover the current receipt fields")
    return data, None


def _receipt_staleness(svc: Stage4VerificationService, data: dict[str, Any]) -> dict[str, Any] | None:
    layout = layout_for(svc.workspace_root)
    actual_report = _actual_report_sha256(svc.workspace_root)
    if not actual_report or data.get("report_sha256") != actual_report:
        active = read_state_json(layout.path("completion_receipt"), "receipt") or {}
        is_superseded = (
            bool(actual_report)
            and isinstance(active.get("receipt_id"), str)
            and bool(active.get("receipt_id"))
            and active.get("receipt_id") != data.get("receipt_id")
            and active.get("report_sha256") == actual_report
        )
        if not is_superseded:
            return _tampered("INVALID", ["report_sha256"], f"{RUN_REPORT_REL} digest does not match receipt report_sha256")
    approval = data.get("approval")
    if not isinstance(approval, dict) or not approval.get("subject_digest") or approval.get("subject_digest") != data.get("plan_digest"):
        return _tampered("INVALID", ["approval.subject_digest"], "approval subject_digest does not match plan_digest")
    for field, expected in (("status", "FINALIZED_DONE"), ("dag_status", "PASS")):
        if data.get(field) != expected:
            return _tampered("INVALID", [field], f"receipt {field} is not {expected}")
    coverage = _verify_coverage(svc)
    disk_sync = inspect_disk_vs_head(svc.workspace_root, layout=layout)
    changed = sorted(key for key, value in coverage.items() if data[key] != value)
    if changed:
        paths = sorted(set(_stale_paths(layout, data, coverage, changed, [])) | set(disk_sync.changed_paths))
        extra: dict[str, Any] = {"head_vs_disk": disk_sync.to_dict()} if disk_sync.has_differences else {}
        edit_info = person_edit_impact(svc.workspace_root)
        if edit_info["impacted_pages"]:
            extra["impacted_pages"] = edit_info["impacted_pages"]
        return _stale("evidence the receipt covers has changed since signing", changed, paths, **extra)
    if disk_sync.has_differences:
        return _stale(
            "planned page(s) on disk differ from their revision head",
            ["head_vs_disk"],
            disk_sync.changed_paths,
            head_vs_disk=disk_sync.to_dict(),
        )
    current = svc.verify_dag()
    if current.status != "PASS":
        paths = _stale_paths(layout, data, coverage, [], current.violations)
        return _stale("current evidence no longer passes verification", paths or ["dag"], paths, current_dag_status=current.status)
    if data.get("verified_pages") != current.total_pages:
        return _stale("receipt page count differs from current workspace", ["verified_pages"], _stale_paths(layout, data, coverage, ["page_digests"], []), current_page_count=current.total_pages)
    return None


def verify_completion_receipt(svc: Stage4VerificationService) -> dict[str, Any]:
    """Verify the receipt offline (6 checks of SPEC_08 S08.3) without writing anything to disk."""
    data, verdict = _receipt_signature_problem(svc)
    if verdict is not None:
        return verdict
    verdict = _receipt_staleness(svc, data)
    if verdict is not None:
        return verdict
    return {
        "status": "VERIFIED", "verdict": "VERIFIED", "receipt_id": data.get("receipt_id"), "run_id": data.get("run_id"),
        "attestation_level": data.get("attestation_level"), "verified_pages": data.get("verified_pages"),
        "signature_kind": data.get("signature_kind"), "signature_scope": "all_receipt_fields",
        "catalog_digest": data.get("catalog_digest"), "decision_rail": data.get("decision_rail"), "approval": data.get("approval"),
    }


def _attestation_policy(svc: Stage4VerificationService) -> tuple[str, str, str]:
    """Return ``(attestation_level, ceiling, minimum)``."""
    ceiling = SESSION_LOG_ATTESTATION_CEILING
    minimum = MINIMUM_PRODUCTION_LEVEL
    if ceiling not in ATTESTATION_LEVELS:
        ceiling = MINIMUM_PRODUCTION_LEVEL
    # No cryptographic host-log verifier is configured in this free runtime.
    # Therefore, an asserted caller bool or plain JSONL record cannot produce L2.
    audited = svc.session_auditor.has_valid_session_log(harness=svc.harness_id)
    return (ceiling if audited else minimum), ceiling, minimum


def _write_run_report(
    svc: Stage4VerificationService,
    *,
    receipt: dict[str, Any] | None,
    verified: bool,
    failure_reason: str = "",
    dag_report: Any = None,
    previous_receipt: dict[str, Any] | None = None,
    run_id: str | None = None,
) -> tuple[Path, str]:
    """Render and atomically write LF `architecture/RUN-REPORT.md` and record a runtime revision (S09.1)."""
    records = collect_run_report_records(
        svc.workspace_root,
        receipt=receipt,
        verified=verified,
        failure_reason=failure_reason,
        dag_report=dag_report,
        previous_receipt=previous_receipt,
    )
    report_text = render_run_report(records)
    report_bytes = report_text.encode("utf-8")
    report_path = svc.workspace_root / RUN_REPORT_REL
    atomic_write(report_path, report_bytes)
    RevisionStore(layout_for(svc.workspace_root), run_id).record_runtime_rewrite(
        RUN_REPORT_REL,
        report_text,
        reason="run_report",
    )
    return report_path, hashlib.sha256(report_bytes).hexdigest()


def finalize_and_sign_receipt(svc: Stage4VerificationService, run_id: str) -> CompletionReceipt:
    """Sign the full receipt only after live, fail-closed evidence verification."""
    sync_disk_revisions(svc.workspace_root, run_id=run_id)
    dag_result: Any = None
    try:
        assert_recomputed(svc.workspace_root)
        dag_result = svc.verify_dag(record_findings=True)
        if dag_result.status != "PASS":
            raise PipelineError(
                "ERR-DAG-VERIFICATION-FAILED",
                f"Global DAG verification failed with {len(dag_result.violations)} violations: {dag_result.violations[:8]}",
            )
        critic = CriticLineage(svc.workspace_root, svc.contracts_repo).status()
        if critic["state"] != "PASSED":
            raise PipelineError(
                "ERR-CRITIC-RESULT-MISSING",
                f"No critic verdict passes the pages as they are now (critic state {critic['state']}); no receipt was signed.",
            )
        blockers = open_blocker_findings(svc.workspace_root)
        if blockers:
            ids = ", ".join(str(blocker["finding_id"]) for blocker in blockers)
            raise PipelineError("ERR-STAGE-EVIDENCE-BLOCKED", f"Unresolved blocker finding(s) block finalization: {ids}")
    except PipelineError as exc:
        _write_run_report(
            svc,
            receipt=None,
            verified=False,
            failure_reason=str(exc),
            dag_report=dag_result,
            run_id=run_id,
        )
        raise
    layout = layout_for(svc.workspace_root)
    pages = iter_architecture_pages(svc.workspace_root)
    audit_path = layout.path("reviews_dir") / DP_CITE_AUDIT_FILENAME
    existing_audit = read_state_json(audit_path, "dp_cite_audit")
    current_pages_digest = digest_text(canonical_json(page_digests(svc.workspace_root)))
    if not (
        isinstance(existing_audit, dict)
        and existing_audit.get("run_id") == run_id
        and existing_audit.get("pages_digest") == current_pages_digest
    ):
        svc.audit_entailment(pages, run_id=run_id)
    rubrics = svc.evaluate_specialist_rubrics(pages)
    now_iso = datetime.now(timezone.utc).isoformat()
    receipt_id = f"receipt-{hashlib.sha256((run_id + now_iso).encode()).hexdigest()[:12]}"
    coverage_data = _coverage_metrics(layout)
    attestation_level, ceiling, _ = _attestation_policy(svc)
    decision_model = resolve_decision_model(svc.workspace_root, os.environ)
    rail_record = _decision_rail_record(svc)
    decisions = _decision_records(layout)
    prior_receipt = _prior_receipt(layout, receipt_id)
    job_records = collect_receipt_jobs(
        svc.workspace_root,
        contracts_repo=svc.contracts_repo,
        harness_id=svc.harness_id,
        run_id=run_id,
    )
    receipt_data: dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA,
        "receipt_id": receipt_id,
        "run_id": run_id,
        "workspace_id": workspace_id_for(svc.workspace_root),
        "status": "FINALIZED_DONE",
        "attestation_level": attestation_level,
        "attestation_ceiling": ceiling,
        "timestamp": now_iso,
        "verified_pages": len(pages),
        "dag_status": dag_result.status,
        "core_assurance": "PASS",
        "specialist_assurance": "NOT_CONFIGURED",
        "dp_verdicts": rubrics,
        "c1_to_c6_coverage": coverage_data.get("metrics", {}),
        "unresolved_items": unresolved_receipt_items(svc.workspace_root),
        "decision_model": decision_model.record(),
        "decision_rail": rail_record,
        "rail_fallback_reason": _rail_fallback_reason(svc, rail_record, decisions),
        "decisions": decisions,
        "approval": _approval_record(layout),
        "artifact": _installed_artifact(svc.contracts_repo),
        "supersedes": str(prior_receipt["receipt_id"]) if prior_receipt else None,
        "jobs": job_records,
        **evidence_coverage(svc.workspace_root, svc.contracts_repo),
    }
    _, report_sha256 = _write_run_report(
        svc,
        receipt=receipt_data,
        verified=True,
        dag_report=dag_result,
        previous_receipt=prior_receipt,
        run_id=run_id,
    )
    receipt_data["report_sha256"] = report_sha256
    store = RunKeyStore(svc.workspace_root)
    trust_root = store.trust_root()
    if trust_root.exists():
        trust_root.export_public(store.public_dir)
        receipt_data["signature_kind"] = "ed25519"
        sig = sign_receipt_ed25519(trust_root, canonical_json(receipt_data))
    else:
        receipt_data["signature_kind"] = "hmac"
        sig = svc.key_provider.sign(canonical_json(receipt_data))
    supersede_receipt(svc.workspace_root, receipt_id)
    receipt = CompletionReceipt(**receipt_data, hmac_signature=sig)
    atomic_write(layout.path("completion_receipt"), json.dumps(receipt.to_dict(), indent=2, ensure_ascii=False))
    close_change(svc.workspace_root, receipt_id)
    check_rows = "\n".join(
        f"- `{name}`: `{'PASS' if check.get('passed') else 'FAIL'}`" for name, check in dag_result.checks.items()
    )
    fields = {
        "run_id": run_id,
        "level": attestation_level,
        "ceiling": ceiling,
        "now_iso": now_iso,
        "receipt_id": receipt_id,
        "pages": len(pages),
        "decision_model_label": decision_model.label,
        "sig": sig,
        "aaf": layout.root_name,
        "helper_agents_line": helper_agents_report_line(job_records),
    }
    atomic_write(svc.workspace_root / "COMPLETION-STATUS.md", _status_markdown(fields, check_rows))
    return receipt


__all__ = [
    "ATTESTATION_LEVELS",
    "MINIMUM_PRODUCTION_LEVEL",
    "RECEIPT_SCHEMA",
    "SIGNATURE_KINDS",
    "collect_receipt_jobs",
    "finalize_and_sign_receipt",
    "helper_agents_report_line",
    "verify_completion_receipt",
]
