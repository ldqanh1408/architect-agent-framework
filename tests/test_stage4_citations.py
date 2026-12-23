"""Stage 4 citation checks CIT-01..04 tests (SPEC_14 S14.3, task P08-13)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application.stages import stage4_citations
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import SchemaError

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_page(ws: Path, rel: str, text: str) -> Path:
    target = ws / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _write_ledger(ws: Path, payload: dict) -> Path:
    aaf = ws / ".aaf"
    aaf.mkdir(parents=True, exist_ok=True)
    path = aaf / "canonical-architecture-ledger.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _write_tree_preview(ws: Path, nodes: list[dict]) -> Path:
    aaf = ws / ".aaf"
    aaf.mkdir(parents=True, exist_ok=True)
    path = aaf / "tree-preview.json"
    path.write_text(json.dumps({"node_count": len(nodes), "nodes": nodes}), encoding="utf-8")
    return path


class TestStage4Citations(unittest.TestCase):
    def test_cit01_internal_path_flagged_with_line_and_blocks_verify_dag(self) -> None:
        """AC1 (S14.3 probe 1): page citing .aaf/state/run.json on line 6 is critical CIT-01 and blocks verify_dag."""
        page_text = "\n".join(
            [
                "# Architecture Overview",
                "",
                "## 1. Context",
                "Service boundaries are documented here.",
                "",
                "Runtime state lives in `.aaf/state/run.json` during execution.",
            ]
        )
        ledger = stage4_citations.LedgerCitations()
        findings = stage4_citations.check_page_citations(
            "architecture/overview.md",
            page_text,
            ledger=ledger,
            control_prefix=".aaf/",
        )
        cit01 = [f for f in findings if f.code == "CIT-01"]
        self.assertEqual(len(cit01), 1)
        self.assertEqual(cit01[0].severity, "critical")
        self.assertEqual(cit01[0].line, 6)
        self.assertEqual(cit01[0].page, "architecture/overview.md")

        # Frontmatter offsets are preserved so line numbers match exact 1-based file lines,
        # and internal framework paths inside fenced code blocks are still flagged.
        with_fm = "\n".join(
            [
                "---",
                "title: Overview",
                "---",
                "# Overview",
                "```text",
                "see SKILL.md and .tmp/scratch",
                "```",
            ]
        )
        fm_findings = [
            f
            for f in stage4_citations.check_page_citations(
                "architecture/overview.md",
                with_fm,
                ledger=ledger,
                control_prefix=".aaf/",
            )
            if f.code == "CIT-01"
        ]
        self.assertEqual(len(fm_findings), 2)
        self.assertEqual({f.line for f in fm_findings}, {6})

        # End-to-end verify_dag join to DTG-09 with page and line.
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/overview.md", page_text)
            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertGreaterEqual(report.checks["DTG-09_no_reference_leaks"]["count"], 1)
            self.assertTrue(
                any(
                    "DTG-09" in v and "CIT-01" in v and "architecture/overview.md:6" in v
                    for v in report.violations
                ),
                report.violations,
            )

    def test_cit03_table_metrics_flagged_and_provenance_labels_checked(self) -> None:
        """AC2 (S14.3 probe 2a): table cells 200 ms, 30 s, 5 min flagged; [Derived:] verified against ledger."""
        page_text = "\n".join(
            [
                "# Performance Targets",
                "",
                "| Metric | Value | Notes |",
                "|---|---|---|",
                "| Read latency | 200 ms | p99 |",
                "| Request timeout | 30 s | gateway |",
                "| Cache TTL | 5 min | edge |",
                "| Grounded latency | 200 ms | [Derived: SRC-ORD-01] |",
                "| Budgeted throughput | 1000 req/s | [Target Budget: max_rps] |",
                "| Bad derived | 99.9% | [Derived: SRC-ORD-99] |",
                "| Empty budget | 512 MiB | [Target Budget: ] |",
            ]
        )
        ledger = stage4_citations.LedgerCitations(
            anchors=frozenset({"SRC-ORD-01", "SRC-ORD-02"}),
            prefixes=frozenset({"SRC"}),
        )
        findings = stage4_citations.check_page_citations(
            "architecture/perf.md",
            page_text,
            ledger=ledger,
            control_prefix=".aaf/",
        )
        cit03 = [f for f in findings if f.code == "CIT-03"]
        flagged_lines = {f.line for f in cit03}
        # Lines 5 (200 ms), 6 (30 s), 7 (5 min), 10 (invalid [Derived: SRC-ORD-99]), 11 (empty Target Budget)
        self.assertEqual(flagged_lines, {5, 6, 7, 10, 11})
        self.assertTrue(all(f.severity == "critical" for f in cit03))
        # Valid [Derived: SRC-ORD-01] (line 8) and [Target Budget: max_rps] (line 9) must not trigger CIT-03.
        self.assertNotIn(8, flagged_lines)
        self.assertNotIn(9, flagged_lines)

        # End-to-end verify_dag reports blocking DTG-09 CIT-03 findings with page and line.
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_ledger(ws, {"valid_source_anchors": ["SRC-ORD-01", "SRC-ORD-02"]})
            _write_page(ws, "architecture/perf.md", page_text)
            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            for line_no in (5, 6, 7, 10, 11):
                self.assertTrue(
                    any(
                        "DTG-09" in v and "CIT-03" in v and f"architecture/perf.md:{line_no}" in v
                        for v in report.violations
                    ),
                    f"Missing CIT-03 violation for line {line_no}: {report.violations}",
                )

    def test_cit03_versions_ports_prose_and_fences_not_flagged(self) -> None:
        """AC3 (S14.3 probe 2b): 1.0.0, 8080, v2, 6379, prose metrics, and fenced blocks stay unflagged."""
        page_text = "\n".join(
            [
                "# Runtime Ports and Versions",
                "",
                "In prose, latency is 200 ms, timeout is 30 s, and retry window is 5 min.",
                "",
                "| Component | Setting |",
                "|---|---|",
                "| Schema | 1.0.0 |",
                "| HTTP Port | 8080 |",
                "| API Version | v2 |",
                "| Redis Port | 6379 |",
                "",
                "```markdown",
                "| Latency | 200 ms |",
                "| Origin | SRC-FAKE-77 |",
                "REQ-404 inside fenced block",
                "```",
                "",
                "~~~markdown",
                "| Timeout | 30 s |",
                "~~~",
            ]
        )
        ledger = stage4_citations.LedgerCitations(
            anchors=frozenset({"SRC-ORD-01", "REQ-001"}),
            prefixes=frozenset({"SRC", "REQ"}),
        )
        findings = stage4_citations.check_page_citations(
            "architecture/ports.md",
            page_text,
            ledger=ledger,
            control_prefix=".aaf/",
        )
        self.assertEqual(findings, [])

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_ledger(ws, {"valid_source_anchors": ["SRC-ORD-01", "REQ-001"]})
            _write_page(ws, "architecture/ports.md", page_text)
            report = Stage4VerificationService(ws).verify_dag()
            self.assertTrue(report.checks["DTG-09_no_reference_leaks"]["passed"], report.violations)
            self.assertEqual(report.checks["DTG-09_no_reference_leaks"]["count"], 0)

    def test_cit02_unknown_anchor_under_source_column_flagged(self) -> None:
        """AC4 (S14.3 probe 3): ledger has SRC-ORD-01/02; SRC-ORD-99 under Source column is flagged as CIT-02."""
        page_text = "\n".join(
            [
                "# Order Domain",
                "",
                "| Rule | Source |",
                "|---|---|",
                "| Create order | SRC-ORD-01 |",
                "| Cancel order | SRC-ORD-02 |",
                "| Ghost rule | SRC-ORD-99 |",
            ]
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_ledger(ws, {"valid_source_anchors": ["SRC-ORD-01", "SRC-ORD-02"]})
            _write_page(ws, "architecture/orders.md", page_text)
            findings = stage4_citations.check_workspace_citations(
                ws, {"architecture/orders.md": page_text}
            )
            cit02 = [f for f in findings if f.code == "CIT-02"]
            self.assertEqual(len(cit02), 1)
            self.assertEqual(cit02[0].line, 7)
            self.assertIn("SRC-ORD-99", cit02[0].message)

            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(
                any(
                    "DTG-09" in v and "CIT-02" in v and "architecture/orders.md:7" in v and "SRC-ORD-99" in v
                    for v in report.violations
                ),
                report.violations,
            )

    def test_cit02_unknown_anchor_under_origin_and_traceability_flagged(self) -> None:
        """AC5 (S14.3 probe 4): SRC-FAKE-77 under Origin (any column name) and ## Traceability shapes are flagged."""
        page_text = "\n".join(
            [
                "# Order Traceability",
                "",
                "| Rule | Origin |",
                "|---|---|",
                "| Valid rule | SRC-ORD-01 |",
                "| Fake origin | SRC-FAKE-77 |",
                "| Valid clause | FR-0001 |",
                "| Unknown clause | FR-9999 |",
                "| Valid line anchor | requirements/brief.md#L3 |",
                "| Bad line anchor | requirements/brief.md#L99 |",
                "| Registered artifact | ART-PAY-01 |",
                "",
                "## Traceability",
                "- Grounded: `SRC-ORD-02` and `requirements/brief.md#L3`",
                "- Unresolved trace: `SRC-FAKE-88` and `FR-8888` and `requirements/missing.md#L4`",
            ]
        )
        ledger_payload = {
            "schema_version": "aaf-canonical-ledger/v1",
            "valid_source_anchors": ["SRC-ORD-01", "SRC-ORD-02"],
            "normative_clauses": [
                {
                    "clause_id": "FR-0001",
                    "summary": "Orders must be persisted.",
                    "anchors": [
                        {
                            "file": "requirements/brief.md",
                            "line_start": 3,
                            "line_end": 5,
                            "sha256": "0" * 64,
                        }
                    ],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_ledger(ws, ledger_payload)
            _write_tree_preview(
                ws,
                [
                    {
                        "path": "architecture/trace.md",
                        "owner_skill": "system-architect",
                        "artifact_id": "ART-PAY-01",
                    }
                ],
            )
            _write_page(ws, "architecture/trace.md", page_text)
            findings = stage4_citations.check_workspace_citations(
                ws,
                {"architecture/trace.md": page_text},
                planned_pages={
                    "architecture/trace.md": {
                        "path": "architecture/trace.md",
                        "artifact_id": "ART-PAY-01",
                    }
                },
            )
            cit02 = [f for f in findings if f.code == "CIT-02"]
            cit02_pairs = {(f.line, tok) for f in cit02 for tok in ("SRC-FAKE-77", "FR-9999", "requirements/brief.md#L99", "SRC-FAKE-88", "FR-8888", "requirements/missing.md#L4") if tok in f.message}
            self.assertEqual(
                cit02_pairs,
                {
                    (6, "SRC-FAKE-77"),
                    (8, "FR-9999"),
                    (10, "requirements/brief.md#L99"),
                    (15, "SRC-FAKE-88"),
                    (15, "FR-8888"),
                    (15, "requirements/missing.md#L4"),
                },
            )
            # Valid tokens (SRC-ORD-01, FR-0001, requirements/brief.md#L3, ART-PAY-01, SRC-ORD-02) must NOT be flagged.
            for valid_tok in ("SRC-ORD-01", "SRC-ORD-02", "FR-0001", "requirements/brief.md#L3", "ART-PAY-01"):
                self.assertFalse(any(valid_tok in f.message for f in cit02), f"False positive on {valid_tok}: {cit02}")

            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(
                any(
                    "DTG-09" in v and "CIT-02" in v and "architecture/trace.md:6" in v and "SRC-FAKE-77" in v
                    for v in report.violations
                ),
                report.violations,
            )

    def test_cit04_invented_id_from_ledger_derived_prefix_flagged(self) -> None:
        """AC6 (S14.3 probe 5): ledger has REQ-001; page prose REQ-404 is flagged as CIT-04 via derived prefixes."""
        page_text = "\n".join(
            [
                "# Payment Service",
                "",
                "The service satisfies REQ-001 and uses REQ-based routing.",
                "However, it also claims compliance with REQ-404 without ledger backing.",
                "An unrelated prose mention like FR-0001 is ignored by CIT-04 when FR is not a ledger prefix.",
            ]
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_ledger(
                ws,
                {
                    "schema_version": "aaf-canonical-ledger/v1",
                    "normative_clauses": [
                        {
                            "clause_id": "REQ-001",
                            "summary": "Payments require idempotency keys.",
                            "anchors": [],
                        }
                    ],
                },
            )
            _write_page(ws, "architecture/payments.md", page_text)
            findings = stage4_citations.check_workspace_citations(
                ws, {"architecture/payments.md": page_text}
            )
            cit04 = [f for f in findings if f.code == "CIT-04"]
            self.assertEqual(len(cit04), 1)
            self.assertEqual(cit04[0].line, 4)
            self.assertIn("REQ-404", cit04[0].message)
            self.assertEqual(cit04[0].severity, "critical")

            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(
                any(
                    "DTG-09" in v and "CIT-04" in v and "architecture/payments.md:4" in v and "REQ-404" in v
                    for v in report.violations
                ),
                report.violations,
            )

    def test_fail_closed_on_corrupt_symlink_and_junction_ledger(self) -> None:
        """T10: corrupt JSON, non-object JSON, directory, symlink, and junction ledgers fail closed."""
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/ok.md", "# Clean Page\n\nNo leaks here.\n")
            aaf = ws / ".aaf"
            aaf.mkdir(parents=True, exist_ok=True)
            ledger_path = aaf / "canonical-architecture-ledger.json"

            # 1. Corrupt JSON
            ledger_path.write_text("{not-valid-json", encoding="utf-8")
            with self.assertRaises(SchemaError) as ctx:
                stage4_citations.load_ledger_citations(ledger_path)
            self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")
            report = Stage4VerificationService(ws).verify_dag()
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(any("DTG-09" in v for v in report.violations))

            # 2. Non-object JSON
            ledger_path.write_text("[]", encoding="utf-8")
            with self.assertRaises(SchemaError):
                stage4_citations.load_ledger_citations(ledger_path)

            # 3. Malformed clauses field
            ledger_path.write_text(json.dumps({"normative_clauses": "bad"}), encoding="utf-8")
            with self.assertRaises(SchemaError):
                stage4_citations.load_ledger_citations(ledger_path)

            # 4. Directory in place of ledger
            ledger_path.unlink()
            ledger_path.mkdir()
            with self.assertRaises(SchemaError):
                stage4_citations.load_ledger_citations(ledger_path)
            dir_report = Stage4VerificationService(ws).verify_dag()
            self.assertFalse(dir_report.checks["DTG-09_no_reference_leaks"]["passed"])
            ledger_path.rmdir()

            # 5. Symlinked ledger (real symlink when permitted, else mocked is_symlink)
            target = ws / "outside-ledger.json"
            target.write_text(json.dumps({"valid_source_anchors": ["REQ-001"]}), encoding="utf-8")
            try:
                ledger_path.symlink_to(target)
                symlink_created = True
            except OSError:
                symlink_created = False
            if symlink_created:
                with self.assertRaises(SchemaError):
                    stage4_citations.load_ledger_citations(ledger_path)
                sym_report = Stage4VerificationService(ws).verify_dag()
                self.assertFalse(sym_report.checks["DTG-09_no_reference_leaks"]["passed"])
                ledger_path.unlink()
            else:
                ledger_path.write_text(json.dumps({"valid_source_anchors": ["REQ-001"]}), encoding="utf-8")
                with mock.patch.object(Path, "is_symlink", return_value=True):
                    with self.assertRaises(SchemaError):
                        stage4_citations.load_ledger_citations(ledger_path)
                ledger_path.unlink()

            # 6. Windows NTFS junction in place of ledger
            if os.name == "nt":
                junc_target = ws / "junc-target"
                junc_target.mkdir()
                res = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(ledger_path), str(junc_target)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode == 0:
                    try:
                        with self.assertRaises(SchemaError):
                            stage4_citations.load_ledger_citations(ledger_path)
                        junc_report = Stage4VerificationService(ws).verify_dag()
                        self.assertFalse(junc_report.checks["DTG-09_no_reference_leaks"]["passed"])
                    finally:
                        subprocess.run(["cmd", "/c", "rmdir", str(ledger_path)], check=False)

    def test_e2e_materialized_pipeline_passes_and_blocks_on_citation_defect(self) -> None:
        """Real Stage 0..3 materialized workspace passes verify_dag, then fails DTG-09 when CIT-03/04 defect is added."""
        from architect_framework.application import ports as app_ports
        from architect_framework.infrastructure.contracts.repository import ContractRepository
        from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
        from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
        from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
        from tests.e2e_support import materialize_valid_pipeline_evidence

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            repo = ContractRepository(REPO_ROOT)
            gateway = UnifiedJevGateway()
            fc = FrameCatalog(ws, plugin_root=REPO_ROOT)
            prev = app_ports.bind_ports(frame_catalog=fc)
            try:
                written = materialize_valid_pipeline_evidence(
                    ws,
                    contracts_repo=repo,
                    jev_gateway=gateway,
                    frame_catalog=fc,
                    asset_resolver=AssetResolver(ws, plugin_root=REPO_ROOT),
                    run_id="run-cit-e2e",
                )
            finally:
                if prev.get("frame_catalog") is not None:
                    app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
            svc = Stage4VerificationService(ws, contracts_repo=repo, gateway=gateway)
            clean_report = svc.verify_dag()
            self.assertEqual(clean_report.status, "PASS", clean_report.violations)
            self.assertTrue(clean_report.checks["DTG-09_no_reference_leaks"]["passed"])

            # Inject an ungrounded metric row and an invented FR-9999 into the first page.
            target_page = written[0]
            rel_page = target_page.relative_to(ws).as_posix()
            original = target_page.read_text(encoding="utf-8")
            target_page.write_text(
                original + "\n| Metric | Value | Origin |\n|---|---|---|\n| Latency | 200 ms | FR-9999 |\n",
                encoding="utf-8",
            )
            bad_report = svc.verify_dag()
            self.assertEqual(bad_report.status, "FAIL")
            self.assertFalse(bad_report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(
                any("CIT-03" in v and rel_page in v for v in bad_report.violations),
                bad_report.violations,
            )
            self.assertTrue(
                any("CIT-02" in v and "FR-9999" in v and rel_page in v for v in bad_report.violations),
                bad_report.violations,
            )

    def test_fail_closed_on_non_utf8_workspace_registry(self) -> None:
        """F1 regression (T10): non-UTF-8 sdd-workspace.yml raises SchemaError and fails DTG-09."""
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/ok.md", "# Clean Page\n\nNo leaks here.\n")
            (ws / "sdd-workspace.yml").write_bytes(b"\xff\xfe\x00\x01")
            with self.assertRaises(SchemaError) as ctx:
                stage4_citations.load_registered_artifacts(ws)
            self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(any("DTG-09" in v for v in report.violations), report.violations)

    def test_fail_closed_on_malformed_nested_ledger_containers(self) -> None:
        """F2 regression (T10): scalar/string nested ledger containers raise SchemaError and fail DTG-09."""
        malformed_payloads = [
            {"normative_clauses": [{"clause_id": "FR-0001", "anchors": 123}]},
            {"normative_clauses": [{"clause_id": "FR-0001", "anchors": "SRC-01"}]},
            {"clauses": [{"clause_id": "FR-0001", "anchors": {"file": "a.py"}}]},
            {"exclusions": [{"anchor_ref": "EX-01", "anchors": 123}]},
            {"exclusions": [{"anchor_ref": "EX-01", "anchors": "SRC-01"}]},
            {"modules": {"orders": {"source_ids": 123}}},
            {"modules": {"orders": {"source_ids": "SRC-01"}}},
            {"modules": {"orders": {"anchors": 123}}},
            {"modules": {"orders": {"anchors": "SRC-01"}}},
            {"modules": {"orders": {"endpoint_anchors": 123}}},
            {"modules": {"orders": {"endpoint_anchors": ["SRC-01"]}}},
            {"modules": {"orders": {"endpoint_anchors": {"GET /orders": 123}}}},
            {"modules": {"orders": {"endpoint_anchors": {"GET /orders": "SRC-01"}}}},
            {"modules": {"orders": {"state_anchors": "bad"}}},
            {"modules": {"orders": {"state_anchors": {"PENDING": 123}}}},
            {"modules": {"orders": {"state_anchors": {"PENDING": "SRC-01"}}}},
            {"tables": [{"table_name": "orders", "anchors": 123}]},
            {"tables": [{"table_name": "orders", "anchors": "SRC-01"}]},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_page(ws, "architecture/ok.md", "# Clean Page\n\nNo leaks here.\n")
            for payload in malformed_payloads:
                with self.subTest(payload=payload):
                    ledger_path = _write_ledger(ws, payload)
                    with self.assertRaises(SchemaError) as ctx:
                        stage4_citations.load_ledger_citations(ledger_path)
                    self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

            _write_ledger(ws, malformed_payloads[0])
            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            self.assertTrue(any("DTG-09" in v for v in report.violations), report.violations)

    def test_cit01_flags_internal_path_in_yaml_frontmatter(self) -> None:
        """F3 regression (S14.3): CIT-01 scans full normalized page lines including YAML frontmatter."""
        page_text = "\r\n".join(
            [
                "---",
                "title: Overview",
                "source: .aaf/state/run.json",
                "template: SKILL.md",
                "note: REQ-404",
                "---",
                "# Overview",
                "Body cites REQ-001.",
            ]
        )
        ledger = stage4_citations.LedgerCitations(
            anchors=frozenset({"REQ-001"}),
            prefixes=frozenset({"REQ"}),
        )
        findings = stage4_citations.check_page_citations(
            "architecture/fm-leak.md",
            page_text,
            ledger=ledger,
            control_prefix=".aaf/",
        )
        cit01 = [f for f in findings if f.code == "CIT-01"]
        self.assertEqual([(f.line, f.severity) for f in cit01], [(3, "critical"), (4, "critical")])
        # CIT-02..04 still scan body only, so REQ-404 in frontmatter metadata is not a CIT-04 finding.
        self.assertEqual([f for f in findings if f.code == "CIT-04"], [])

        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            _write_ledger(ws, {"valid_source_anchors": ["REQ-001"]})
            fm_page = ws / "architecture" / "fm-leak.md"
            fm_page.parent.mkdir(parents=True, exist_ok=True)
            fm_page.write_bytes(page_text.encode("utf-8"))
            report = Stage4VerificationService(ws).verify_dag()
            self.assertEqual(report.status, "FAIL")
            self.assertFalse(report.checks["DTG-09_no_reference_leaks"]["passed"])
            for line_no in (3, 4):
                self.assertTrue(
                    any(
                        "DTG-09" in v and "CIT-01" in v and f"architecture/fm-leak.md:{line_no}" in v
                        for v in report.violations
                    ),
                    report.violations,
                )


if __name__ == "__main__":
    unittest.main()
