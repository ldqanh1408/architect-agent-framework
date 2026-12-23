"""Stage 1 harvest audit as a dispatched job (decision D-07, task M1-05).

The harvester never audits itself. The server describes an ``audit:harvest`` job from the task contract, an
auditor other than the harvester returns a ``HarvestAuditReport/v1``, and the server checks that report before
it counts: it must match the schema, sample at least one unit when units exist, name real units, and not
understate the disagreements the server recomputes from the source units. A report whose author or form is
wrong is refused and nothing is saved (the job stays open). A well-formed report that rejects the harvest, or
whose disagreement rate is over the contract's limit, is saved as a failed audit. A saved report is bound to
the content of the ledger, so a changed harvest needs a new audit.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from architect_framework.application.kernel.atomic_commit import atomic_write
from architect_framework.application.workspace_layout import control_path
from architect_framework.domain.errors import StateCorruptError
from architect_framework.domain.ports.contract_port import default_stage_owner

JOB_ID = "audit:harvest"
TASK_FILE = "tasks/harvest.audit/task.yml"
_VOLATILE = ("merged_at", "ledger_sha256", "ledger_signature")


def write_harvest_audit_report(workspace_root: Path | str, report: Mapping[str, Any]) -> Path:
    """Single writer for ``harvest_audit_report`` (S02.1)."""
    from architect_framework.application.workspace_layout import layout_for

    target = layout_for(workspace_root).path("harvest_audit_report")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(dict(report), indent=2))
    return target


class Stage1Audit:
    """Product-issued Stage 1 audit job, sample manifest, and verification (SPEC_03 S03.1, SPEC_05 S05.1/S05.5)."""

    def __init__(
        self, workspace_root: Path, aaf_dir: Path, *, contracts_repo: Any, run_id: str | None = None
    ) -> None:
        self.workspace_root = workspace_root
        self.aaf_dir = aaf_dir
        self.contracts_repo = contracts_repo
        self.run_id = run_id
        self.ledger_file = control_path(aaf_dir, "canonical_ledger")
        self.units_file = control_path(aaf_dir, "source_units")
        self.report_file = control_path(aaf_dir, "harvest_audit_report")

    # -- identity and binding ---------------------------------------------------------------
    @staticmethod
    def harvester_agent() -> str:
        return default_stage_owner("stage1_harvesting")

    @staticmethod
    def auditor_agent() -> str:
        return default_stage_owner("stage1_auditing")

    def _read(self, path: Path) -> Any:
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StateCorruptError(
                "ERR-STATE-CORRUPT",
                f"{path.name} is unreadable or corrupt JSON ({exc}). Run `architect-cli repair` to quarantine it.",
            ) from exc

    def _resolve_run_id(self, run_id: str | None = None) -> str:
        if run_id:
            return str(run_id)
        if self.run_id:
            return str(self.run_id)
        for state_name in ("pipeline_state", "run_fsm_state"):
            data = self._read(control_path(self.aaf_dir, state_name))
            if isinstance(data, dict) and data.get("run_id"):
                return str(data["run_id"])
        return "run-default"

    def audit_seed(self, run_id: str | None = None) -> int:
        """Deterministic seed derived from ``run_id`` for sample manifest selection (S03.1 step 7)."""
        resolved = self._resolve_run_id(run_id)
        return int(hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:8], 16)

    def sample_manifest(self, run_id: str | None = None) -> list[str]:
        """Runtime-selected sample manifest of unit IDs using the deterministic ``run_id`` seed."""
        units = self._units()
        if not units:
            return []
        unit_ids = sorted(units)
        count = len(unit_ids) if len(unit_ids) <= 5 else max(5, math.ceil(len(unit_ids) * 0.25))
        return random.Random(self.audit_seed(run_id)).sample(unit_ids, min(count, len(unit_ids)))

    def ledger_sha256(self) -> str:
        """Digest of the ledger content without its timestamps and signature, so a rerun with the same findings matches."""
        ledger = self._read(self.ledger_file)
        if not isinstance(ledger, dict):
            return ""
        content = {k: v for k, v in ledger.items() if k not in _VOLATILE}
        return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    def state(self) -> dict[str, Any]:
        report = self._read(self.report_file)
        if not isinstance(report, dict) or report.get("independent") is not True:
            return {"status": "ABSENT"}
        if report.get("job_id") != JOB_ID:
            return {"status": "ABSENT"}
        auditor = report.get("auditor")
        if not isinstance(auditor, str) or auditor == self.harvester_agent() or auditor != self.auditor_agent():
            return {"status": "ABSENT"}
        if report.get("audit_seed") != self.audit_seed() or report.get("sample_manifest") != self.sample_manifest():
            return {"status": "ABSENT", "stale": True}
        if report.get("ledger_sha256") != self.ledger_sha256():
            return {"status": "ABSENT", "stale": True}
        return {"status": "ACCEPTED" if report.get("audit_passed") is True else "REJECTED", "report": report}

    # -- the job ----------------------------------------------------------------------------
    def limit(self) -> float:
        return float(self.contracts_repo.load_file(TASK_FILE)["limits"]["max_disagreement_rate"])

    def job(self, *, run_id: str | None = None) -> dict[str, Any]:
        task = self.contracts_repo.load_file(TASK_FILE)
        prompt = (Path(self.contracts_repo.root) / str(task["prompt_ref"])).read_text(encoding="utf-8")
        job_file = control_path(self.aaf_dir, "jobs_dir") / (JOB_ID.replace(":", "_") + ".json")

        def rel(path: Path) -> str:
            return path.relative_to(self.workspace_root).as_posix()

        return {
            "job_id": JOB_ID,
            "stage": "stage1",
            "target_agent": self.auditor_agent(),
            "prompt": prompt,
            "output_schema": task["output_schema_ref"],
            "write_scopes": [rel(job_file)],
            "input": {
                "ledger": rel(self.ledger_file),
                "source_units": rel(self.units_file),
                "max_disagreement_rate": self.limit(),
                "audit_seed": self.audit_seed(run_id),
                "sample_manifest": self.sample_manifest(run_id),
            },
        }

    # -- the report -------------------------------------------------------------------------
    def _units(self) -> dict[str, Mapping[str, Any]]:
        raw = self._read(self.units_file)
        items = raw.get("units", []) if isinstance(raw, dict) else raw
        return {u["unit_id"]: u for u in items or [] if isinstance(u, dict) and isinstance(u.get("unit_id"), str)}

    def _recomputed_counts(self, sample: set[str], units: Mapping[str, Mapping[str, Any]]) -> tuple[int, int]:
        ledger = self._read(self.ledger_file) or {}
        sampled_claims = 0
        disagreements = 0
        for clause in ledger.get("normative_clauses", []):
            cited = [u for u in clause.get("source_unit_ids") or [] if u in sample]
            if not cited:
                continue
            sampled_claims += 1
            summary = str(clause.get("summary", "")).strip()
            anchored = any(
                summary
                and summary in str(units[u].get("content", ""))
                and hashlib.sha256(str(units[u].get("content", "")).encode("utf-8")).hexdigest()
                == units[u].get("digest")
                for u in cited
            )
            disagreements += 0 if anchored else 1
        return sampled_claims, disagreements

    def accept(
        self, job_id: str, agent_id: str, payload: Mapping[str, Any], *, run_id: str | None = None
    ) -> dict[str, Any]:
        task = self.contracts_repo.load_file(TASK_FILE)
        units = self._units()
        raw_sample = payload.get("audit_sample_units") if isinstance(payload, Mapping) else None
        valid_sample = isinstance(raw_sample, list) and all(isinstance(u, str) for u in raw_sample)
        sample = set(raw_sample) if valid_sample else set()
        auditor_faults = [
            f"schema: {e}"
            for e in self.contracts_repo.violations_against(
                str(task["output_schema_ref"]).removeprefix("contracts/"), payload
            )
        ]
        if job_id != JOB_ID:
            auditor_faults.append(f"{job_id!r} is not the audit job")
        if agent_id == self.harvester_agent():
            auditor_faults.append("the auditor is the author of the harvest")
        elif agent_id != self.auditor_agent():
            auditor_faults.append(f"unexpected auditor identity {agent_id!r}; expected {self.auditor_agent()!r}")
        expected_seed = self.audit_seed(run_id)
        expected_manifest = self.sample_manifest(run_id)
        if units and valid_sample and not sample:
            auditor_faults.append("the audit sampled nothing while source units exist")
        unknown_units = sorted(sample - set(units))
        if unknown_units:
            auditor_faults.append(f"the sample names unknown units: {unknown_units}")
        if expected_manifest and sample:
            missing_units = sorted(set(expected_manifest) - sample)
            if missing_units:
                auditor_faults.append(f"the sample missed runtime-selected units: {missing_units}")
            extra_units = sorted(sample - set(expected_manifest))
            if extra_units:
                auditor_faults.append(f"the sample included units outside the runtime manifest: {extra_units}")
        if isinstance(payload, Mapping) and payload.get("audit_seed") is not None and payload.get("audit_seed") != expected_seed:
            auditor_faults.append(f"audit_seed mismatch: expected {expected_seed}, got {payload.get('audit_seed')!r}")
        raw_reported = payload.get("disagreements") if isinstance(payload, Mapping) else None
        valid_reported = isinstance(raw_reported, list)
        reported = raw_reported if valid_reported else []
        server_sampled, recomputed = (
            self._recomputed_counts(sample, units)
            if isinstance(payload, Mapping) and valid_sample and not unknown_units
            else (0, 0)
        )
        if valid_reported and len(reported) < recomputed:
            auditor_faults.append(
                f"the report understated the disagreements: it lists {len(reported)}, the units show {recomputed}"
            )
        raw_evidence = payload.get("verified_evidence") if isinstance(payload, Mapping) else None
        verified_evidence, ev_faults = self._verify_evidence_claims(raw_evidence)
        auditor_faults.extend(ev_faults)
        if auditor_faults:
            return {"audit_passed": False, "problems": auditor_faults, "saved": False}
        # S03.1 step 7: caller-supplied counts/precision/recall are ignored; use server-recomputed counts.
        disagreement_count = max(len(reported), recomputed)
        verified_count = max(0, server_sampled - disagreement_count)
        rate = round(disagreement_count / max(1, server_sampled), 4)
        problems = []
        if payload.get("status") != "PASS":
            problems.append("the auditor rejected the harvest")
        if rate > self.limit():
            problems.append(f"the disagreement rate {rate} is above the limit {self.limit()}")
        passed = not problems
        write_harvest_audit_report(
            self.workspace_root,
            {
                "audit_schema": "aaf-harvest-audit/v1",
                "independent": True,
                "audited_at": datetime.now(timezone.utc).isoformat(),
                "job_id": job_id,
                "auditor": agent_id,
                "audit_seed": expected_seed,
                "sample_manifest": expected_manifest,
                "ledger_sha256": self.ledger_sha256(),
                "sample_size": server_sampled,
                "verified_count": verified_count,
                "disagreements": disagreement_count,
                "disagreement_rate": rate,
                "problems": problems,
                "audit_passed": passed,
                "verified_evidence_count": len(verified_evidence),
                "verified_evidence": verified_evidence,
                "report": dict(payload),
            },
        )
        return {"audit_passed": passed, "problems": problems, "saved": True}

    def _verify_evidence_claims(
        self, raw_claims: Any
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Fail-closed verbatim verification of auditor-supplied ``verified_evidence`` entries."""
        if raw_claims is None:
            return [], []
        if not isinstance(raw_claims, list):
            return [], ["verified_evidence must be a list"]
        from architect_framework.application.evidence_vocabulary import EMITTED_EVIDENCE_KINDS  # noqa: PLC0415
        from architect_framework.domain.utils.source_encoding import read_source_file  # noqa: PLC0415

        ws_resolved = self.workspace_root.resolve()
        text_cache: dict[str, str] = {}
        verified: list[dict[str, Any]] = []
        faults: list[str] = []
        for idx, entry in enumerate(raw_claims):
            if not isinstance(entry, Mapping):
                faults.append(f"verified_evidence[{idx}] must be an object")
                continue
            kind = str(entry.get("kind") or "").strip()
            rel_path = str(entry.get("source_path") or "").strip()
            quote = str(entry.get("quote") or "").strip()
            ctx = str(entry.get("context_slug") or "").strip() or None
            if kind not in EMITTED_EVIDENCE_KINDS:
                faults.append(f"verified_evidence[{idx}] unknown evidence kind {kind!r}")
                continue
            if not rel_path or Path(rel_path).is_absolute() or ".." in Path(rel_path).parts:
                faults.append(f"verified_evidence[{idx}] unsafe source_path {rel_path!r}")
                continue
            target = (self.workspace_root / rel_path).resolve()
            if not target.is_relative_to(ws_resolved) or not target.is_file():
                faults.append(f"verified_evidence[{idx}] missing source file {rel_path!r}")
                continue
            if rel_path not in text_cache:
                decoded = read_source_file(target)
                if not decoded.ok or decoded.text is None:
                    faults.append(f"verified_evidence[{idx}] unreadable source file {rel_path!r}")
                    continue
                text_cache[rel_path] = decoded.text
            source_text = text_cache[rel_path]
            if not quote or quote not in source_text:
                faults.append(f"verified_evidence[{idx}] quote not found verbatim in {rel_path!r}")
                continue
            pos = source_text.find(quote)
            line_no = source_text.count("\n", 0, pos) + 1
            verified.append(
                {
                    "kind": kind,
                    "source_path": rel_path,
                    "quote": quote,
                    "context_slug": ctx,
                    "line_start": line_no,
                    "sha256": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                }
            )
        return verified, faults


__all__ = ["JOB_ID", "Stage1Audit", "write_harvest_audit_report"]
