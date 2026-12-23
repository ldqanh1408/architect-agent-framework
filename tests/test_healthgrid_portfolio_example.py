"""End-to-end subprocess MCP regression test for the HealthGrid Portfolio SRS example (antigravity harness, zero mocks)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts" / "architect_runtime.py"
EXAMPLE_DIR = ROOT / "examples" / "healthgrid_portfolio"
SRS_PATH = EXAMPLE_DIR / "HealthGrid_SRS.md"
PREVIEW_DOC = EXAMPLE_DIR / "STAGE2-TREE-PREVIEW.md"
GOAL = (
    "Design enterprise portfolio architecture for HealthGrid Multi-Hospital Clinical Operations "
    "& Health Information Exchange Platform from HealthGrid_SRS.md"
)
CONTEXTS = (
    "patient-registry, clinical-encounter, orders, "
    "pharmacy, interoperability, revenue-cycle, platform-operations"
)
VERIFIED_EVIDENCE: tuple[dict[str, str], ...] = (
    {"kind": "use_case", "source_path": "HealthGrid_SRS.md", "quote": "Coordinate patient registration, scheduling, encounters, orders, results, medication workflows, bed management, discharge, and revenue-cycle operations."},
    {"kind": "domain_entity", "source_path": "HealthGrid_SRS.md", "quote": "Patient identity matching shall not rely on a single demographic attribute as a universal unique key."},
    {"kind": "persistence_requirement", "source_path": "HealthGrid_SRS.md", "quote": "The platform may store a governed copy, normalized representation, index, pointer, or event-derived projection of information received from a source system."},
    {"kind": "inbound_port", "source_path": "HealthGrid_SRS.md", "quote": "For 95% of interactive requests under the agreed nominal load, non-reporting API operations should complete within 500 ms, excluding external provider latency."},
    {"kind": "outbound_call", "source_path": "HealthGrid_SRS.md", "quote": "Outbound delivery shall record attempts, responses, correlation identifiers, and terminal state."},
    {"kind": "external_dependency", "source_path": "HealthGrid_SRS.md", "quote": "Integrate with existing EHR/EMR, LIS, RIS/PACS, pharmacy, payer, identity, and government services."},
    {"kind": "published_event", "source_path": "HealthGrid_SRS.md", "quote": "Consumers shall tolerate duplicate delivery for event classes designated at-least-once."},
    {"kind": "consumed_event", "source_path": "HealthGrid_SRS.md", "quote": "Consumers shall maintain processing evidence sufficient to identify received, applied, rejected, retried, and quarantined events."},
    {"kind": "lifecycle_state", "source_path": "HealthGrid_SRS.md", "quote": "Each lifecycle-managed entity shall have a documented state model, permitted transitions, guards, and terminal states."},
    {"kind": "access_control", "source_path": "HealthGrid_SRS.md", "quote": "Authorization shall follow least privilege and default-deny principles."},
    {"kind": "authorization_rule", "source_path": "HealthGrid_SRS.md", "quote": "Consent directives, purpose, recipient, data category, jurisdiction, and organization policy are evaluated."},
    {"kind": "derived_dataset", "source_path": "HealthGrid_SRS.md", "quote": "Search and analytics projections may be eventually consistent and shall display freshness metadata."},
    {"kind": "source_feed", "source_path": "HealthGrid_SRS.md", "quote": "Claims and external payer status shall be reconciled against payer-authoritative responses."},
    {"kind": "deployable_unit", "source_path": "HealthGrid_SRS.md", "quote": "HealthGrid is delivered as a hosted service, but some integration components may run within a hospital network or a regional data center."},
    {"kind": "managed_resource", "source_path": "HealthGrid_SRS.md", "quote": "Backup scope shall include databases, object metadata, configuration, encryption-key recovery dependencies, audit evidence, and interface state required for consistent restoration."},
    {"kind": "user_facing_view", "source_path": "HealthGrid_SRS.md", "quote": "The user interface shall visibly distinguish draft, preliminary, final, corrected, cancelled, and entered-in-error states where relevant."},
)


class _McpSession:
    """Real JSON-RPC stdio client talking to ``architect-runtime --bootstrap mcp --harness antigravity``."""

    def __init__(self, workspace: Path) -> None:
        env = {
            **os.environ,
            "AGY_SESSION_ID": "healthgrid-test-session",
            "AAF_DECISION_RAIL": "b",
            "AAF_DECISION_API_KEY": "",
            "PYTHONIOENCODING": "utf-8",
        }
        self._proc = subprocess.Popen(
            [sys.executable, str(LAUNCHER), "--bootstrap", "--workspace", str(workspace), "mcp", "--harness", "antigravity"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=str(ROOT),
            env=env,
        )
        self._next_id = 1
        self.rpc(
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "antigravity", "version": "1.0"}},
        )

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert self._proc.stdin and self._proc.stdout
        mid = self._next_id
        self._next_id += 1
        self._proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            err = self._proc.stderr.read() if self._proc.stderr else ""
            raise RuntimeError(f"MCP server exited prematurely: {err}")
        resp: dict[str, Any] = json.loads(line)
        if "error" in resp:
            raise RuntimeError(f"MCP RPC error: {resp['error']}")
        return resp

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self.rpc("tools/call", {"name": name, "arguments": arguments or {}})
        sc: dict[str, Any] = resp["result"]["structuredContent"]
        return sc

    def close(self) -> None:
        self._proc.terminate()
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait(timeout=5)


def _dp01_verdict_payload(contract_hash: str) -> dict[str, Any]:
    return {
        "schema_version": "jev-verdict-contract/v16.4",
        "dp_id": "DP-01",
        "contract_hash": contract_hash,
        "engine_kind": "harness_llm_subagent",
        "model_id": "antigravity-spec-critic",
        "verdicts": {
            "DP-01": {
                "question_id": "DP-01",
                "choice": "solution-architect",
                "confidence": 0.94,
                "probabilities": {"solution-architect": 0.94, "modernization-architect": 0.06},
                "abstained": False,
                "low_confidence": False,
                "margin": 0.88,
                "evidence_quotes": [
                    {"doc_path": "goal", "quote": GOAL},
                    {
                        "doc_path": "HealthGrid_SRS.md",
                        "quote": "HealthGrid shall provide a unified operational and information-exchange layer across a network of independent healthcare organizations without assuming that all organizations share the same clinical processes, identifiers, terminology systems, or existing IT vendors.",
                    },
                ],
                "rationale": "Enterprise multi-hospital clinical operations and HIE portfolio blueprint.",
                "ranking": [
                    {
                        "choice": "enterprise-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "**System class:** Enterprise, multi-organization, safety-critical information platform",
                            },
                        ],
                    },
                    {
                        "choice": "bounded-context-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "HealthGrid consists of a shared platform control plane and organization-scoped operational capabilities.",
                            },
                        ],
                    },
                    {
                        "choice": "master-data-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "Patient identity matching shall not rely on a single demographic attribute as a universal unique key.",
                            },
                        ],
                    },
                    {
                        "choice": "integration-adapter-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "Integrate with existing EHR/EMR, LIS, RIS/PACS, pharmacy, payer, identity, and government services.",
                            },
                        ],
                    },
                    {
                        "choice": "event-driven-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "Consumers shall tolerate duplicate delivery for event classes designated at-least-once.",
                            },
                        ],
                    },
                    {
                        "choice": "identity-access-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "A user shall not gain access to another organization's patient data solely because both organizations participate in HealthGrid.",
                            },
                        ],
                    },
                    {
                        "choice": "security-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "Authorization shall follow least privilege and default-deny principles.",
                            },
                        ],
                    },
                    {
                        "choice": "resilience-architect",
                        "evidence_quotes": [
                            {"doc_path": "goal", "quote": GOAL},
                            {
                                "doc_path": "HealthGrid_SRS.md",
                                "quote": "Maintain safe behavior during partial failures, delayed messages, retries, and partner outages.",
                            },
                        ],
                    },
                ],
            }
        },
    }


def _forensic_audit_payload(ws: Path) -> dict[str, Any]:
    job = json.loads((ws / ".aaf" / "jobs" / "audit_harvest.json").read_text(encoding="utf-8"))
    sample_ids = list(job["input"]["sample_manifest"])
    srs_lines = (ws / "HealthGrid_SRS.md").read_text(encoding="utf-8").splitlines()
    units_raw = json.loads((ws / ".aaf" / "source-units.json").read_text(encoding="utf-8"))
    units = {u["unit_id"]: u for u in (units_raw.get("units", units_raw) if isinstance(units_raw, dict) else units_raw)}
    ledger = json.loads((ws / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
    clauses = ledger.get("normative_clauses", [])
    disagreements: list[dict[str, str]] = []
    for uid in sample_ids:
        u = units.get(uid)
        if not u:
            disagreements.append({"claim_id": uid, "source_id": "HealthGrid_SRS.md", "reason": "missing unit"})
            continue
        disk_slice = "\n".join(srs_lines[int(u["line_start"]) - 1 : int(u["line_end"])])
        if str(u.get("content") or "").strip() not in disk_slice and disk_slice.strip() not in str(u.get("content") or ""):
            disagreements.append({"claim_id": uid, "source_id": "HealthGrid_SRS.md", "reason": "line slice mismatch"})
    sampled_clauses = [c for c in clauses if any(uid in sample_ids for uid in (c.get("source_unit_ids") or []))]
    verified = sum(
        1
        for c in sampled_clauses
        if any(
            str(c.get("summary") or "").strip()[:40] in str(units[u].get("content") or "")
            for u in (c.get("source_unit_ids") or [])
            if u in units
        )
    )
    return {
        "schema_version": "HarvestAuditReport/v1",
        "status": "PASS" if not disagreements else "REJECT",
        "audit_seed": int(job["input"]["audit_seed"]),
        "audited_at": datetime.now(timezone.utc).isoformat(),
        "audit_sample_units": sample_ids,
        "sampled_claims_count": len(sampled_clauses),
        "verified_claims_count": verified,
        "disagreements": disagreements,
        "precision": round(verified / len(sampled_clauses), 4) if sampled_clauses else 1.0,
        "recall": 1.0 if not disagreements else 0.0,
        "verified_evidence": list(VERIFIED_EVIDENCE),
    }


class HealthGridPortfolioExampleTests(unittest.TestCase):
    def test_example_files_exist_and_contain_no_runtime_state(self) -> None:
        self.assertTrue(SRS_PATH.is_file(), "HealthGrid_SRS.md must ship under examples/healthgrid_portfolio/")
        self.assertTrue(PREVIEW_DOC.is_file(), "STAGE2-TREE-PREVIEW.md must ship alongside HealthGrid_SRS.md")
        self.assertTrue((EXAMPLE_DIR / "stage2-tree-plan.json").is_file())
        self.assertTrue((EXAMPLE_DIR / "README.md").is_file())
        self.assertFalse((EXAMPLE_DIR / ".aaf").exists(), "Examples must never commit runtime .aaf/ state")

    def test_stage1_audit_rejects_unknown_kind_or_fabricated_quote_fail_closed(self) -> None:
        from architect_framework.application.stages.stage1_audit import Stage1Audit  # noqa: PLC0415

        with tempfile.TemporaryDirectory(prefix="aaf-audit-fc-") as tmp:
            ws = Path(tmp)
            (ws / "SRS.md").write_text("Authorization shall follow least privilege.\n", encoding="utf-8")
            (ws / ".aaf").mkdir()
            audit = Stage1Audit(ws, ws / ".aaf", contracts_repo=None)
            bad_kind, faults_kind = audit._verify_evidence_claims(
                [{"kind": "not_a_real_kind", "source_path": "SRS.md", "quote": "Authorization shall follow least privilege."}]
            )
            self.assertEqual(bad_kind, [])
            self.assertTrue(any("unknown evidence kind" in f for f in faults_kind))

            bad_quote, faults_quote = audit._verify_evidence_claims(
                [{"kind": "access_control", "source_path": "SRS.md", "quote": "Fabricated quote not on disk"}]
            )
            self.assertEqual(bad_quote, [])
            self.assertTrue(any("not found verbatim" in f for f in faults_quote))

            ok_items, ok_faults = audit._verify_evidence_claims(
                [{"kind": "access_control", "source_path": "SRS.md", "quote": "Authorization shall follow least privilege."}]
            )
            self.assertEqual(ok_faults, [])
            self.assertEqual(len(ok_items), 1)
            self.assertEqual(ok_items[0]["line_start"], 1)

    def test_healthgrid_srs_runs_cleanly_through_real_antigravity_mcp_to_stage2_tree(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aaf-healthgrid-mcp-") as tmp:
            ws = Path(tmp) / "healthgrid_portfolio"
            ws.mkdir()
            shutil.copy2(SRS_PATH, ws / "HealthGrid_SRS.md")

            mcp = _McpSession(ws)
            self.addCleanup(mcp.close)

            probe = mcp.call("architect_harness_probe", {"harness": "antigravity"})
            self.assertEqual(probe["harness"], "antigravity")
            self.assertIsNone(probe["max_parallel"])

            mcp.call("architect_run_start", {"goal": GOAL, "profile": "portfolio"})

            # Step 1: Stage 0 dispatches decide:DP-01 to spec-critic-agent
            step1 = mcp.call("architect_run_step")
            self.assertEqual(step1["action"]["action"], "DISPATCH")
            self.assertEqual(step1["action"]["job_id"], "decide:DP-01")
            dp01_job = json.loads((ws / ".aaf" / "jobs" / "decide_DP-01.json").read_text(encoding="utf-8"))
            self.assertEqual(dp01_job["input"]["candidates"][0]["key"], "solution-architect")
            done_dp01 = mcp.call(
                "architect_job_complete",
                {
                    "job_id": step1["action"]["job_id"],
                    "agent_id": step1["action"]["target_agent"],
                    "lease_token": step1["action"]["lease"],
                    "payload": _dp01_verdict_payload(dp01_job["input"]["contract_hash"]),
                },
            )
            self.assertEqual(done_dp01["status"], "ACCEPTED")

            # Step 2-3: Stage 0 clarification (contexts + document_language)
            st = mcp.call("architect_run_step")
            self.assertEqual(st["action"]["action"], "ASK_USER")
            self.assertEqual(st["action"]["question"]["question_id"], "contexts")
            mcp.call("architect_ask_user", {"request_id": st["action"]["question"]["request_id"], "text": CONTEXTS})

            st = mcp.call("architect_run_step")
            self.assertEqual(st["action"]["action"], "ASK_USER")
            self.assertEqual(st["action"]["question"]["question_id"], "document_language")
            mcp.call("architect_ask_user", {"request_id": st["action"]["question"]["request_id"], "option_id": "en"})

            # Step 4: Stage 1 dispatches forensic audit:harvest to harvest-auditor-agent
            st = mcp.call("architect_run_step")
            self.assertEqual(st["action"]["action"], "DISPATCH")
            self.assertEqual(st["action"]["job_id"], "audit:harvest")
            done_audit = mcp.call(
                "architect_job_complete",
                {
                    "job_id": st["action"]["job_id"],
                    "agent_id": st["action"]["target_agent"],
                    "lease_token": st["action"]["lease"],
                    "payload": _forensic_audit_payload(ws),
                },
            )
            self.assertEqual(done_audit["status"], "ACCEPTED")

            # Step 5-6: Stage 2 plans the full 6-band 301-page portfolio tree and completes through structured approve
            st = mcp.call("architect_run_step")
            if st["state"] == "STAGE2_TREE_PROPOSED":
                st = mcp.call("architect_run_step")
            self.assertEqual(st["state"], "STAGE2_AWAITING_TREE_APPROVAL")
            self.assertEqual(st["action"]["action"], "ASK_USER")
            self.assertEqual(st["action"]["question"]["question_id"], "approve_tree")

            approved = mcp.call(
                "architect_ask_user",
                {"request_id": st["action"]["question"]["request_id"], "option_id": "approve"},
            )
            self.assertEqual(approved["status"], "ANSWER_RECORDED")
            self.assertEqual(approved["state"], "STAGE3_WAVE_AUTHORING")

            # Materialize Stage 3 wave schedule without executing any Stage 3 authoring job.
            s3_entry = mcp.call("architect_run_step")
            self.assertEqual(s3_entry["state"], "STAGE3_WAVE_AUTHORING")
            self.assertEqual(s3_entry["action"]["action"], "DISPATCH")
            wave_files = sorted((ws / ".aaf" / "waves").glob("*.json"))
            self.assertGreaterEqual(len(wave_files), 70)

            coverage = json.loads((ws / ".aaf" / "coverage-ledger.json").read_text(encoding="utf-8"))
            self.assertEqual(coverage["status"], "PASS")

            preview = json.loads((ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
            self.assertEqual(preview["profile"], "portfolio")
            paths = {str(node["path"]) for node in preview["nodes"]}
            self.assertGreaterEqual(len(paths), 300)
            self.assertIn("architecture/00-system-views/01-context/c0-landscape.md", paths)
            self.assertIn("architecture/02-domains/00-overview/segments.md", paths)
            self.assertEqual(len([p for p in paths if "/03-cross-cutting/" in p]), 7)
            self.assertEqual(len([p for p in paths if "/04-delivery/" in p]), 5)
            self.assertEqual(len([p for p in paths if "/_shared-contracts/" in p]), 7)
            for ctx in (
                "patient-registry",
                "clinical-encounter",
                "orders",
                "pharmacy",
                "interoperability",
                "revenue-cycle",
                "platform-operations",
            ):
                self.assertTrue(any(f"/{ctx}/" in p for p in paths), f"Missing bounded context {ctx} in Stage 2 tree")

            # Must stop right after Stage 2 completion without authoring any Stage 3 pages.
            arch_dir = ws / "architecture"
            authored_md = list(arch_dir.rglob("*.md")) if arch_dir.is_dir() else []
            self.assertEqual(authored_md, [])


if __name__ == "__main__":
    unittest.main()
