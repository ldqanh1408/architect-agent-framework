"""Read-only helpers for Stage 4 completion receipt assembly and schema validation (SPEC_04 S04.3, SPEC_08 S08.1/S08.3)."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from architect_framework import __version__
from architect_framework.application.decision_rail import (
    MODEL_KINDS,
    effective_rail,
    resolve_rail_setting,
)
from architect_framework.application.dp_registry import V1_DECISION_POINTS
from architect_framework.application.jev_gate import (
    GATE_STATUS_FAIL,
    GATE_STATUS_PASS,
    GATE_STATUS_UNMEASURED,
    LADDER_FALLBACK_REASONS,
)
from architect_framework.application.stages.repair_impact import file_digest
from architect_framework.application.stages.stage4_receipt_jobs import validate_receipt_jobs_field
from architect_framework.domain.errors import PipelineError

if TYPE_CHECKING:
    from architect_framework.application.stages.stage4_verify import Stage4VerificationService

RECEIPT_SCHEMA = "aaf-completion-receipt/v2"
SIGNATURE_KINDS: frozenset[str] = frozenset({"ed25519", "hmac"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _actual_report_sha256(workspace_root: Path) -> str:
    from architect_framework.application.workspace_layout import default_document_root  # noqa: PLC0415

    root = Path(workspace_root).resolve()
    arch_dir = root / default_document_root()
    report_path = arch_dir / "RUN-REPORT.md"
    for candidate in (arch_dir, report_path):
        if candidate.is_symlink() or getattr(candidate, "is_junction", lambda: False)():
            return ""
    if not report_path.is_file():
        return ""
    return file_digest(report_path)


def _schema_tampered_fields(data: dict[str, Any]) -> list[str]:
    """Check 1 (S08.3): validate receipt v2 structure and field types."""
    bad: list[str] = []
    if data.get("schema_version") != RECEIPT_SCHEMA:
        bad.append("schema_version")
    sk = data.get("signature_kind")
    if not isinstance(sk, str) or sk not in SIGNATURE_KINDS:
        bad.append("signature_kind")
    nonempty = (
        "hmac_signature",
        "receipt_id",
        "run_id",
        "workspace_id",
        "status",
        "attestation_level",
        "attestation_ceiling",
        "timestamp",
        "dag_status",
        "core_assurance",
        "specialist_assurance",
        "plan_digest",
        "plan_file_digest",
        "ledger_digest",
        "lineage_digest",
    )
    bad.extend(k for k in nonempty if not isinstance(data.get(k), str) or not data.get(k))
    bad.extend(k for k in ("actor", "catalog_digest") if not isinstance(data.get(k), str))
    vp = data.get("verified_pages")
    if not isinstance(vp, int) or isinstance(vp, bool) or vp < 0:
        bad.append("verified_pages")
    dict_fields = (
        "dp_verdicts",
        "c1_to_c6_coverage",
        "decision_model",
        "decision_rail",
        "approval",
        "page_digests",
        "leaf_origins",
    )
    bad.extend(k for k in dict_fields if not isinstance(data.get(k), dict))
    rail, dm, pd = data.get("decision_rail"), data.get("decision_model"), data.get("page_digests")
    if isinstance(rail, dict) and (
        rail.get("effective") not in ("a", "b") or not isinstance(rail.get("source"), str) or not rail.get("source")
    ):
        bad.append("decision_rail")
    if isinstance(dm, dict) and (
        not isinstance(dm.get("kind"), str)
        or dm.get("kind") not in MODEL_KINDS
        or not isinstance(dm.get("model_id"), str)
        or not dm.get("model_id").strip()
        or not isinstance(dm.get("endpoint_host"), str)
        or not dm.get("endpoint_host").strip()
    ):
        bad.append("decision_model")
    if "rail_fallback_reason" in data:
        rfr = data["rail_fallback_reason"]
        if not isinstance(rfr, str) or (rfr and rfr not in LADDER_FALLBACK_REASONS):
            bad.append("rail_fallback_reason")
    if "rail_a_gates" in data:
        gates = data["rail_a_gates"]
        valid_vals = (GATE_STATUS_PASS, GATE_STATUS_FAIL, GATE_STATUS_UNMEASURED)
        if not isinstance(gates, dict) or any(
            k not in V1_DECISION_POINTS or not isinstance(v, str) or v not in valid_vals
            for k, v in gates.items()
        ):
            bad.append("rail_a_gates")
    if isinstance(pd, dict) and not all(isinstance(k, str) and isinstance(v, str) for k, v in pd.items()):
        bad.append("page_digests")
    ui = data.get("unresolved_items")
    if not isinstance(ui, list) or any(
        not isinstance(item, dict) or item.get("status") == "ACCEPTED" or item.get("severity") == "blocker"
        for item in ui
    ):
        bad.append("unresolved_items")
    bad.extend(
        k
        for k in ("decisions", "attempt_lineage")
        if not isinstance(data.get(k), list) or not all(isinstance(x, dict) for x in data[k])
    )
    decisions = data.get("decisions")
    if isinstance(decisions, list) and all(isinstance(x, dict) for x in decisions):
        if any(
            ("rail_fallback_reason" in x and (not isinstance(x["rail_fallback_reason"], str) or x["rail_fallback_reason"] not in LADDER_FALLBACK_REASONS))
            or ("rail_a" in x and x["rail_a"] != GATE_STATUS_UNMEASURED)
            for x in decisions
        ):
            bad.append("decisions")
    if "artifact" not in data or (data["artifact"] is not None and not isinstance(data["artifact"], dict)):
        bad.append("artifact")
    if "supersedes" not in data or (data["supersedes"] is not None and not isinstance(data["supersedes"], str)):
        bad.append("supersedes")
    rsha = data.get("report_sha256")
    if not isinstance(rsha, str) or not _SHA256_RE.fullmatch(rsha):
        bad.append("report_sha256")
    if "jobs" in data and not validate_receipt_jobs_field(data["jobs"]):
        bad.append("jobs")
    return sorted(set(bad))


def _stale_paths(
    layout: Any,
    data: dict[str, Any],
    coverage: dict[str, Any],
    changed: list[str],
    dag_violations: list[str],
) -> list[str]:
    paths: set[str] = set()
    if "page_digests" in changed:
        old_pages = data.get("page_digests") if isinstance(data.get("page_digests"), dict) else {}
        new_pages = coverage.get("page_digests") if isinstance(coverage.get("page_digests"), dict) else {}
        paths.update(p for p in set(old_pages) | set(new_pages) if old_pages.get(p) != new_pages.get(p))
    key_to_rel = {
        "plan_digest": layout.rel("tree_preview"),
        "plan_file_digest": layout.rel("tree_preview"),
        "actor": layout.rel("tree_preview"),
        "ledger_digest": layout.rel("canonical_ledger"),
        "lineage_digest": layout.rel("critic_lineage"),
        "attempt_lineage": layout.rel("critic_lineage"),
        "catalog_digest": layout.rel("run_index"),
        "leaf_origins": layout.rel("run_index"),
    }
    paths.update(key_to_rel[k] for k in changed if k in key_to_rel)
    for v in dag_violations:
        for marker in ("source content drift detected: ", "source snapshot source is missing or unsafe: "):
            if marker in v:
                paths.add(v.split(marker, 1)[1].strip())
    return sorted(paths)


def _coverage_metrics(layout: Any) -> dict[str, Any]:
    cov_file = layout.path("coverage_ledger")
    if cov_file.exists() and cov_file.is_file() and not cov_file.is_symlink():
        try:
            loaded = json.loads(cov_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except (OSError, ValueError) as exc:
            raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt coverage ledger {cov_file}: {exc}") from exc
    return {}


def _decision_rail_record(svc: Stage4VerificationService) -> dict[str, str]:
    setting = resolve_rail_setting(svc.workspace_root, os.environ)
    key_present = bool(getattr(svc.gateway, "api_key", None))
    choice = effective_rail(setting, key_present=key_present)
    effective = "b" if (hasattr(svc.gateway, "rail_a") and not getattr(svc.gateway, "rail_a")) else choice.rail
    return {"effective": effective, "source": setting.source}


def _rail_fallback_reason(
    svc: Stage4VerificationService,
    rail_record: dict[str, str],
    decision_records: list[dict[str, str]],
) -> str:
    """Record why Rail A fell back to Rail B in the receipt (S04.3, S11.3 GJ-RAIL-01)."""
    for dec in decision_records:
        reason = str(dec.get("rail_fallback_reason") or "").strip()
        if reason in LADDER_FALLBACK_REASONS:
            return reason
    setting = resolve_rail_setting(svc.workspace_root, os.environ)
    key_present = bool(getattr(svc.gateway, "api_key", None))
    if setting.mode in ("auto", "a") and rail_record.get("effective") == "b" and not key_present:
        return "key_missing"
    return ""


def _decision_records(layout: Any) -> list[dict[str, str]]:
    dec_dir = layout.path("decisions_dir")
    if not dec_dir.is_dir():
        return []
    records: list[dict[str, str]] = []
    for path in sorted(dec_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt decision record {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise PipelineError("ERR-STATE-CORRUPT", f"Decision record {path} must be a JSON object")
        if data.get("status") != "DECIDED":
            continue
        item: dict[str, str] = {
            "dp": str(data.get("dp_id") or path.stem),
            "choice": str(data.get("choice") or ""),
            "decision_source": str(data.get("decision_source") or data.get("rail") or ""),
        }
        raw_reason = data.get("rail_fallback_reason")
        if raw_reason is not None:
            if not isinstance(raw_reason, str):
                raise PipelineError(
                    "ERR-STATE-CORRUPT",
                    f"Decision record {path} has non-string rail_fallback_reason: {raw_reason!r}",
                )
            reason = raw_reason.strip()
            if reason:
                if reason not in LADDER_FALLBACK_REASONS:
                    raise PipelineError(
                        "ERR-STATE-CORRUPT",
                        f"Decision record {path} has unknown rail_fallback_reason: {reason!r}",
                    )
                item["rail_fallback_reason"] = reason
        if data.get("rail_a") == GATE_STATUS_UNMEASURED or item.get("rail_fallback_reason") == GATE_STATUS_UNMEASURED:
            item["rail_a"] = GATE_STATUS_UNMEASURED
        records.append(item)
    return records


def _approval_record(layout: Any) -> dict[str, str]:
    preview_path = layout.path("tree_preview")
    if not preview_path.is_file():
        return {}
    try:
        preview = json.loads(preview_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt tree preview {preview_path}: {exc}") from exc
    if not isinstance(preview, dict):
        raise PipelineError("ERR-STATE-CORRUPT", f"Tree preview {preview_path} must be a JSON object")
    answer = preview.get("approval_answer") if isinstance(preview.get("approval_answer"), dict) else {}
    option_ids = answer.get("option_ids") or []
    return {
        "request_id": str(preview.get("approval_request_id") or answer.get("request_id") or ""),
        "option_id": str(option_ids[0]) if option_ids else "",
        "subject_digest": str(preview.get("digest") or ""),
        "assurance": str(answer.get("assurance") or ""),
    }


def _installed_artifact(contracts_repo: Any) -> dict[str, str] | None:
    plugin_root = getattr(contracts_repo, "root", None)
    if plugin_root is not None:
        manifest_path = Path(plugin_root) / "BUNDLE-MANIFEST.json"
        if manifest_path.is_file():
            try:
                raw = manifest_path.read_bytes()
                manifest = json.loads(raw.decode("utf-8"))
            except (OSError, ValueError) as exc:
                raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt bundle manifest {manifest_path}: {exc}") from exc
            if not isinstance(manifest, dict):
                raise PipelineError("ERR-STATE-CORRUPT", f"Bundle manifest {manifest_path} must be a JSON object")
            return {
                "name": str(manifest.get("name") or "architect-agent-framework"),
                "version": str(manifest.get("version") or __version__),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
    import architect_framework

    pkg_file = Path(architect_framework.__file__).resolve()
    if (pkg_file.parents[1] / "pyproject.toml").is_file():
        return None
    dist = next(
        (d for d in importlib.metadata.distributions() if d.metadata.get("Name") == "architect-agent-framework"),
        None,
    )
    if dist is None:
        return None
    direct_raw = dist.read_text("direct_url.json")
    if direct_raw:
        try:
            direct = json.loads(direct_raw)
        except ValueError as exc:
            raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt distribution direct_url.json: {exc}") from exc
        if isinstance(direct, dict) and (direct.get("dir_info") or {}).get("editable"):
            return None
    info: dict[str, str] = {
        "name": str(dist.metadata["Name"] or "architect-agent-framework"),
        "version": str(dist.version or __version__),
    }
    record_text = dist.read_text("RECORD")
    if record_text:
        info["sha256"] = hashlib.sha256(record_text.encode("utf-8")).hexdigest()
    return info


def _prior_receipt(layout: Any, new_receipt_id: str) -> dict[str, Any] | None:
    path = layout.path("completion_receipt")
    if not path.is_file() or path.is_symlink():
        return None
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PipelineError("ERR-STATE-CORRUPT", f"Corrupt prior completion receipt {path}: {exc}") from exc
    if not isinstance(old, dict):
        raise PipelineError("ERR-STATE-CORRUPT", f"Prior completion receipt {path} must be a JSON object")
    old_id = old.get("receipt_id")
    if isinstance(old_id, str) and old_id and old_id != new_receipt_id:
        return old
    return None


def _status_markdown(fields: dict[str, Any], check_rows: str) -> str:
    helper_line = f"\n- {fields['helper_agents_line']}" if fields.get("helper_agents_line") else ""
    return f"""# Architect Framework Completion Status

> **Run ID:** `{fields["run_id"]}`
> **Status:** `FINALIZED_DONE`
> **Attestation Level:** `{fields["level"]}` (Ceiling: `{fields["ceiling"]}`)
> **Timestamp:** `{fields["now_iso"]}`
> **Receipt ID:** `{fields["receipt_id"]}`
> **Verified Pages:** `{fields["pages"]}`
> **Decision Model:** `{fields["decision_model_label"]}`
> **Core Assurance:** `PASS`
> **Specialist Assurance:** `NOT_CONFIGURED`
> **Receipt HMAC:** `{fields["sig"]}`

## Evidence gates recomputed at finalization

{check_rows}{helper_line}

This file is informational and is not an authority for gate status. The signed
`{fields["aaf"]}/completion-receipt.json` covers every receipt field. Its ephemeral key is
available only in the originating process; a later process must report the
receipt as unverifiable unless the host securely restores that key.

Specialist assurance remains `NOT_CONFIGURED`; this receipt does not claim that
unconfigured specialist rubrics passed.
"""
