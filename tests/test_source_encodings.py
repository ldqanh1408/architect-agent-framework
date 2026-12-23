"""P06-42: Source encodings (UTF-8, UTF-8 BOM, UTF-16 LE/BE BOM, CR/CRLF->LF, binary/encoding skips, vietnamese_brief)."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.read_models.run_report import (
    collect_run_report_records,
    render_run_report,
)
from architect_framework.application.read_models.user_view import build_user_view
from architect_framework.application.stages.stage0_evidence import ranking_problems
from architect_framework.application.stages.stage0_facts import FactExtractor
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.application.stages.stage0_scanner import SourceInventoryScanner
from architect_framework.application.stages.stage1_anchors import anchor_rehashes, source_lines
from architect_framework.application.stages.stage1_coverage import calculate_coverage
from architect_framework.application.stages.stage1_harvest import Stage1HarvestService
from architect_framework.application.stages.stage1_units import HarvestDemand, SourceUnit
from architect_framework.application.stages.stage4_attestations import verify_canonical_ledger
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.security.secret_scanner import SecretScanner

REPO_ROOT = Path(__file__).resolve().parents[1]
VIETNAMESE_BRIEF = REPO_ROOT / "tests" / "fixtures" / "projects" / "vietnamese_brief"
ENCODING_SKIP_REASON = "encoding not supported; save it as UTF-8"


def _copy_fixture(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, dirs_exist_ok=True)
    return dst


def _section_block(report: str, heading_prefix: str) -> str:
    start = report.find(heading_prefix)
    if start < 0:
        return ""
    next_heading = report.find("\n## ", start + len(heading_prefix))
    return report[start:] if next_heading < 0 else report[start:next_heading]


class TestSourceEncodings(unittest.TestCase):
    """AC1..AC4 and SPEC_03 S03.0 source encoding, normalization, and anchor verification tests."""

    def test_scanner_reads_utf8_utf8_bom_utf16_le_be_and_hashes_raw_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            docs = ws / "docs"
            docs.mkdir()

            utf8_raw = "# Tổng quan\nHệ thống SHALL hoạt động ổn định.\n".encode("utf-8")
            utf8_bom_raw = b"\xef\xbb\xbf" + "# Tiêu đề BOM\nDòng hai SHALL rõ ràng.\n".encode("utf-8")
            utf16_le_raw = b"\xff\xfe" + "# Đặc tả LE\r\nHệ thống MUST giữ dấu tiếng Việt.\r\n".encode("utf-16-le")
            utf16_be_raw = b"\xfe\xff" + "# Đặc tả BE\rHệ thống SHOULD hỗ trợ chuẩn hóa.\r".encode("utf-16-be")
            crlf_raw = "# Quy tắc CRLF\r\nDòng 2\r\nHệ thống SHALL chuẩn hóa CRLF.\r\n".encode("utf-8")
            cr_raw = "# Quy tắc CR\rDòng 2\rHệ thống SHALL chuẩn hóa CR.\r".encode("utf-8")

            files_spec = {
                "docs/utf8.md": (utf8_raw, 2),
                "docs/utf8-bom.md": (utf8_bom_raw, 2),
                "docs/utf16-le.md": (utf16_le_raw, 2),
                "docs/utf16-be.md": (utf16_be_raw, 2),
                "docs/crlf.md": (crlf_raw, 3),
                "docs/cr-only.md": (cr_raw, 3),
            }
            for rel, (raw, _) in files_spec.items():
                (ws / rel).write_bytes(raw)

            scanner = SourceInventoryScanner(ws, contracts_repo=None)
            inv = scanner.scan()
            by_rel = {row["rel_path"]: row for row in inv["files"]}

            self.assertEqual(set(by_rel), set(files_spec))
            self.assertEqual(inv["skipped"], [])
            for rel, (raw, expected_lines) in files_spec.items():
                rec = by_rel[rel]
                self.assertEqual(rec["sha256"], hashlib.sha256(raw).hexdigest(), rel)
                self.assertEqual(rec["size_bytes"], len(raw), rel)
                self.assertEqual(rec["line_count"], expected_lines, rel)

            corpus = scanner._classification_corpus
            self.assertIn("Hệ thống MUST giữ dấu tiếng Việt.", corpus)
            self.assertIn("Hệ thống SHOULD hỗ trợ chuẩn hóa.", corpus)
            self.assertNotIn("\ufeff", corpus)
            self.assertNotIn("\r", corpus)
            self.assertNotIn("\x00", corpus)
            self.assertNotIn("\ufffd", corpus)

    def test_scanner_skips_binary_and_unsupported_encoding_without_guessing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            docs = ws / "docs"
            docs.mkdir()

            (docs / "valid.md").write_text("# Valid\nThe system SHALL work.\n", encoding="utf-8")
            (docs / "nul-binary.dat").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            (docs / "bomless-utf16.txt").write_bytes("Hello world\n".encode("utf-16-le"))
            (docs / "utf32-le.txt").write_bytes(b"\xff\xfe\x00\x00" + "A\n".encode("utf-32-le"))
            (docs / "utf16-with-nul.txt").write_bytes(b"\xff\xfe" + "Hi\x00!".encode("utf-16-le"))
            (docs / "legacy-cp1252.txt").write_bytes("Caf\xe9 \x97 na\xefve r\xe9sum\xe9.\n".encode("latin-1"))
            (docs / "truncated-utf16.txt").write_bytes(b"\xff\xfeA")

            inv = SourceInventoryScanner(ws, contracts_repo=None).scan()
            included = {row["rel_path"] for row in inv["files"]}
            skipped = {row["path"]: row["reason"] for row in inv["skipped"]}

            self.assertEqual(included, {"docs/valid.md"})
            self.assertEqual(skipped.get("docs/nul-binary.dat"), "binary")
            self.assertEqual(skipped.get("docs/bomless-utf16.txt"), "binary")
            self.assertEqual(skipped.get("docs/utf32-le.txt"), "binary")
            self.assertEqual(skipped.get("docs/utf16-with-nul.txt"), "binary")
            self.assertEqual(skipped.get("docs/legacy-cp1252.txt"), ENCODING_SKIP_REASON)
            self.assertEqual(skipped.get("docs/truncated-utf16.txt"), ENCODING_SKIP_REASON)

    def test_utf16_and_crlf_anchors_match_exact_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            docs = ws / "docs"
            docs.mkdir()

            utf16_lines = [
                "# Đặc tả đặt lịch",
                "",
                "1. Hệ thống SHALL hiển thị đúng lịch trống của bác sĩ.",
                "2. Hệ thống MUST từ chối lịch trùng khung giờ.",
            ]
            utf16_raw = b"\xff\xfe" + ("\r\n".join(utf16_lines) + "\r\n").encode("utf-16-le")
            (docs / "spec-utf16.md").write_bytes(utf16_raw)

            crlf_lines = [
                "# Quy tắc CRLF",
                "Ghi chú mở đầu",
                "- Hệ thống SHALL lưu vết mọi thay đổi lịch hẹn.",
            ]
            (docs / "rules-crlf.md").write_bytes(("\r\n".join(crlf_lines) + "\r\n").encode("utf-8"))

            cr_lines = [
                "# Quy tắc CR",
                "Ghi chú cũ",
                "- Hệ thống MUST gửi thông báo bằng tiếng Việt.",
            ]
            (docs / "rules-cr.md").write_bytes(("\r".join(cr_lines) + "\r").encode("utf-8"))

            bom_lines = [
                "# Quy tắc UTF-8 BOM",
                "- Hệ thống SHOULD xác nhận qua tin nhắn.",
            ]
            (docs / "rules-bom.md").write_bytes(b"\xef\xbb\xbf" + ("\n".join(bom_lines) + "\n").encode("utf-8"))

            contracts = ContractRepository(REPO_ROOT)
            probe = Stage0ProbeService(ws, contracts_repo=contracts)
            inv = probe.refresh_inventory()
            svc = Stage1HarvestService(ws, contracts_repo=contracts)
            result = svc.execute_harvest(candidate_contexts=["docs"], source_inventory=inv["files"])

            self.assertEqual(result["coverage_status"], "PASS")
            self.assertTrue(result["audit_passed"])
            self.assertEqual(svc.audit_harvest()["status"], "PASS")

            ledger = json.loads((ws / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
            clauses_by_file: dict[str, list[dict[str, Any]]] = {}
            for clause in ledger["normative_clauses"]:
                for anchor in clause.get("anchors") or []:
                    clauses_by_file.setdefault(anchor["file"], []).append({"clause": clause, "anchor": anchor})

            expected_hits = {
                "docs/spec-utf16.md": {3: utf16_lines[2], 4: utf16_lines[3]},
                "docs/rules-crlf.md": {3: crlf_lines[2]},
                "docs/rules-cr.md": {3: cr_lines[2]},
                "docs/rules-bom.md": {2: bom_lines[1]},
            }
            for rel, line_map in expected_hits.items():
                self.assertEqual(source_lines(ws, rel)[0][:1], "#", f"BOM must be stripped from {rel}")
                entries = clauses_by_file.get(rel, [])
                self.assertTrue(entries, f"expected anchored clauses for {rel}")
                found_lines: dict[int, str] = {}
                for entry in entries:
                    anchor = entry["anchor"]
                    clause = entry["clause"]
                    self.assertTrue(anchor_rehashes(ws, anchor), f"anchor must re-hash for {rel}: {anchor}")
                    line_no = int(anchor["line_start"])
                    self.assertEqual(anchor["line_end"], line_no)
                    if line_no in line_map:
                        expected_line = line_map[line_no]
                        expected_sha = hashlib.sha256(expected_line.encode("utf-8")).hexdigest()
                        self.assertEqual(anchor["sha256"], expected_sha, f"wrong sha256 at {rel}#L{line_no}")
                        summary = str(clause["summary"])
                        self.assertNotIn("\r", summary)
                        self.assertNotIn("\ufeff", summary)
                        self.assertNotIn("\ufffd", summary)
                        self.assertIn(summary, expected_line)
                        found_lines[line_no] = summary
                self.assertEqual(set(found_lines), set(line_map), f"missing anchored lines for {rel}")

            verifier = Stage4VerificationService(ws, contracts_repo=contracts)
            ok, verified_clauses, reason = verify_canonical_ledger(verifier)
            self.assertTrue(ok, f"Stage 4 canonical ledger attestation failed: {reason}")
            self.assertGreaterEqual(len(verified_clauses), 5)

    def test_vietnamese_brief_harvest_quotes_have_no_mojibake(self) -> None:
        self.assertTrue(VIETNAMESE_BRIEF.is_dir(), "vietnamese_brief fixture must exist")
        self.assertEqual(SecretScanner().scan_path(VIETNAMESE_BRIEF), [])

        utf16_raw = (VIETNAMESE_BRIEF / "docs" / "requirements-utf16.md").read_bytes()
        crlf_raw = (VIETNAMESE_BRIEF / "docs" / "glossary-crlf.md").read_bytes()
        legacy_raw = (VIETNAMESE_BRIEF / "docs" / "legacy-notes.txt").read_bytes()
        self.assertTrue(utf16_raw.startswith(b"\xff\xfe"), "requirements-utf16.md must be UTF-16 LE BOM")
        self.assertIn(b"\r\n", crlf_raw, "glossary-crlf.md must have CRLF line endings")
        with self.assertRaises(UnicodeDecodeError):
            legacy_raw.decode("utf-8", errors="strict")
        self.assertNotIn(b"\x00", legacy_raw, "legacy-notes.txt must fail encoding, not binary")

        with tempfile.TemporaryDirectory() as tmp:
            ws = _copy_fixture(VIETNAMESE_BRIEF, Path(tmp) / "vn")
            contracts = ContractRepository(REPO_ROOT)
            probe = Stage0ProbeService(ws, contracts_repo=contracts)
            inv = probe.refresh_inventory()

            included = {row["rel_path"]: row for row in inv["files"]}
            skipped = {row["path"]: row["reason"] for row in inv["skipped"]}
            self.assertEqual(
                set(included),
                {"docs/brief.md", "docs/requirements-utf16.md", "docs/glossary-crlf.md"},
            )
            self.assertEqual(skipped.get("docs/legacy-notes.txt"), ENCODING_SKIP_REASON)
            self.assertEqual(included["docs/requirements-utf16.md"]["sha256"], hashlib.sha256(utf16_raw).hexdigest())
            self.assertEqual(included["docs/glossary-crlf.md"]["sha256"], hashlib.sha256(crlf_raw).hexdigest())

            contexts = probe.extract_candidate_bounded_contexts(inv["files"])
            self.assertTrue(contexts, "vietnamese_brief must produce candidate bounded contexts")
            svc = Stage1HarvestService(ws, contracts_repo=contracts)
            result = svc.execute_harvest(candidate_contexts=contexts, source_inventory=inv["files"])
            self.assertEqual(result["coverage_status"], "PASS")
            self.assertTrue(result["audit_passed"])

            ledger = json.loads((ws / ".aaf" / "canonical-architecture-ledger.json").read_text(encoding="utf-8"))
            summaries_by_file: dict[str, list[str]] = {}
            for clause in ledger["normative_clauses"]:
                summary = clause["summary"]
                self.assertNotIn("\ufffd", summary)
                self.assertNotIn("\x00", summary)
                self.assertNotIn("\r", summary)
                self.assertNotIn("\ufeff", summary)
                for anchor in clause.get("anchors") or []:
                    self.assertTrue(anchor_rehashes(ws, anchor))
                    summaries_by_file.setdefault(anchor["file"], []).append(summary)

            utf16_summaries = " ".join(summaries_by_file.get("docs/requirements-utf16.md", []))
            crlf_summaries = " ".join(summaries_by_file.get("docs/glossary-crlf.md", []))
            self.assertIn("khung giờ trống của bác sĩ", utf16_summaries)
            self.assertIn("trùng khung giờ đã đặt", utf16_summaries)
            self.assertIn("nhắc lịch bằng tiếng Việt trước 24 giờ", utf16_summaries)
            self.assertIn("Mã lịch hẹn MUST duy nhất", crlf_summaries)
            self.assertIn("Lịch sử đổi giờ SHALL được lưu vết", crlf_summaries)

            problems = ranking_problems(
                ws,
                {
                    "choice": "clinic-booking",
                    "evidence_quotes": [
                        {
                            "doc_path": "docs/requirements-utf16.md",
                            "quote": "Hệ thống SHALL chỉ hiển thị các khung giờ trống của bác sĩ được chọn.",
                        },
                        {
                            "doc_path": "docs/glossary-crlf.md",
                            "quote": "Mã lịch hẹn MUST duy nhất trên toàn bộ chi nhánh phòng khám.",
                        },
                    ],
                },
                minimum_kinds=1,
                skills={"clinic-booking"},
                role_of=lambda _rel: "docs",
            )
            self.assertEqual(problems, [])

    def test_unsupported_encoding_listed_in_run_report_section_7(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = _copy_fixture(VIETNAMESE_BRIEF, Path(tmp) / "vn")
            (ws / "docs" / "attachment.dat").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            contracts = ContractRepository(REPO_ROOT)
            probe = Stage0ProbeService(ws, contracts_repo=contracts)
            inv = probe.refresh_inventory()

            skipped_map = {row["path"]: row["reason"] for row in inv["skipped"]}
            self.assertEqual(skipped_map.get("docs/legacy-notes.txt"), ENCODING_SKIP_REASON)
            self.assertEqual(skipped_map.get("docs/attachment.dat"), "binary")
            self.assertNotIn("docs/legacy-notes.txt", {f["rel_path"] for f in inv["files"]})

            (ws / ".aaf" / "pipeline-state.json").write_text(
                json.dumps({"state": "STAGE1_HARVESTING", "current_state": "STAGE1_HARVESTING", "state_revision": 1}),
                encoding="utf-8",
            )
            view = build_user_view(ws, REPO_ROOT)
            self.assertIn(f"docs/legacy-notes.txt ({ENCODING_SKIP_REASON})", view["progress"])
            self.assertIn("docs/legacy-notes.txt", view["files"])

            records = collect_run_report_records(ws, verified=True)
            report_en = render_run_report(records, language="en")
            sec7_en = _section_block(report_en, "## 7. Sources")
            self.assertIn(f"- `docs/legacy-notes.txt` — {ENCODING_SKIP_REASON}", sec7_en)
            self.assertIn("- `docs/attachment.dat` — binary", sec7_en)

            report_vi = render_run_report(records, language="vi")
            sec7_vi = _section_block(report_vi, "## 7. Nguồn")
            self.assertIn(f"- `docs/legacy-notes.txt` — {ENCODING_SKIP_REASON}", sec7_vi)
            self.assertIn("- `docs/attachment.dat` — binary", sec7_vi)

    def test_vietnamese_brief_fixture_end_to_end_stage0_to_attestation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = _copy_fixture(VIETNAMESE_BRIEF, Path(tmp) / "vn")
            contracts = ContractRepository(REPO_ROOT)
            probe = Stage0ProbeService(ws, contracts_repo=contracts)
            inv = probe.refresh_inventory()

            facts = FactExtractor(ws).extract([row["rel_path"] for row in inv["files"]])
            section_values = {(f.path, f.value) for f in facts if f.kind == "section"}
            self.assertIn(("docs/requirements-utf16.md", "Requirements"), section_values)
            self.assertIn(("docs/glossary-crlf.md", "Glossary"), section_values)
            self.assertIn(("docs/glossary-crlf.md", "Quy tắc bổ sung"), section_values)

            contexts = probe.extract_candidate_bounded_contexts(inv["files"])
            self.assertIn("booking", contexts)
            self.assertIn("requirements", contexts)
            self.assertIn("glossary", contexts)
            svc = Stage1HarvestService(ws, contracts_repo=contracts)
            result = svc.execute_harvest(candidate_contexts=contexts, source_inventory=inv["files"])
            self.assertEqual(result["coverage_status"], "PASS")
            self.assertTrue(result["audit_passed"])

            verifier = Stage4VerificationService(ws, contracts_repo=contracts)
            ok, clauses, reason = verify_canonical_ledger(verifier)
            self.assertTrue(ok, f"verify_canonical_ledger failed: {reason}")
            self.assertGreaterEqual(len(clauses), 7)

    def test_coverage_marks_encoding_unread_as_unestablished_but_not_binary(self) -> None:
        unit = SourceUnit(
            unit_id="SU-00001",
            source_path="docs/brief.md",
            unit_type="prose_block",
            heading="Overview",
            line_start=1,
            line_end=1,
            content="The system SHALL work.",
            digest=hashlib.sha256(b"The system SHALL work.").hexdigest(),
            tier_role="tier1_authority",
            evidence_tokens=[],
            disposition="harvested",
            structure=[],
        )
        demand = HarvestDemand(
            demand_id="DEM-0001",
            context_slug="orders",
            field_path="modules.orders.persistence_schema",
            predicate="Datastore tables",
            status="pending",
        )
        with tempfile.TemporaryDirectory() as tmp:
            cov_encoding = calculate_coverage(
                Path(tmp) / "enc",
                {
                    "files": [{"rel_path": "docs/brief.md", "disposition": "included"}],
                    "skipped": [{"path": "db/legacy_schema.sql", "reason": ENCODING_SKIP_REASON}],
                },
                [unit],
                [demand],
                {"normative_clauses": [], "modules": {}, "undecided": []},
            )
            self.assertEqual(cov_encoding["demand_states"]["DEM-0001"], "absent_unestablished")

            cov_binary = calculate_coverage(
                Path(tmp) / "bin",
                {
                    "files": [{"rel_path": "docs/brief.md", "disposition": "included"}],
                    "skipped": [{"path": "assets/diagram.dat", "reason": "binary"}],
                },
                [unit],
                [demand],
                {"normative_clauses": [], "modules": {}, "undecided": []},
            )
            self.assertEqual(cov_binary["demand_states"]["DEM-0001"], "absent_established")

            cov_unread_ledger = calculate_coverage(
                Path(tmp) / "unread",
                {"files": [{"rel_path": "docs/brief.md", "disposition": "included"}], "skipped": []},
                [unit],
                [demand],
                {
                    "normative_clauses": [],
                    "modules": {},
                    "undecided": [{"kind": "unread", "source_path": "db/schema.sql", "reason": "encoding"}],
                },
            )
            self.assertEqual(cov_unread_ledger["demand_states"]["DEM-0001"], "absent_unestablished")

    def test_source_encoding_decoder_edge_cases(self) -> None:
        from architect_framework.domain.utils.source_encoding import (
            REASON_BINARY,
            REASON_ENCODING,
            decode_source_bytes,
            normalize_line_endings,
            skip_reason_for,
            split_normalized_lines,
        )

        empty = decode_source_bytes(b"")
        self.assertTrue(empty.ok)
        self.assertEqual(empty.text, "")
        self.assertEqual(empty.encoding, "utf-8")
        self.assertEqual(split_normalized_lines(empty.text or ""), [])

        bom_only = decode_source_bytes(b"\xff\xfe")
        self.assertTrue(bom_only.ok)
        self.assertEqual(bom_only.text, "")
        self.assertEqual(bom_only.encoding, "utf-16-le")

        be_bom_only = decode_source_bytes(b"\xfe\xff")
        self.assertTrue(be_bom_only.ok)
        self.assertEqual(be_bom_only.text, "")
        self.assertEqual(be_bom_only.encoding, "utf-16-be")

        utf8_bom_nul = decode_source_bytes(b"\xef\xbb\xbfabc\x00def")
        self.assertFalse(utf8_bom_nul.ok)
        self.assertEqual(utf8_bom_nul.reason, REASON_BINARY)
        self.assertEqual(skip_reason_for(utf8_bom_nul.reason), "binary")

        utf16_surrogate = decode_source_bytes(b"\xff\xfe\x00\xd8")
        self.assertFalse(utf16_surrogate.ok)
        self.assertEqual(utf16_surrogate.reason, REASON_ENCODING)
        self.assertEqual(skip_reason_for(utf16_surrogate.reason), ENCODING_SKIP_REASON)

        self.assertEqual(normalize_line_endings("a\r\nb\rc\n"), "a\nb\nc\n")
        self.assertEqual(split_normalized_lines("a\r\nb\rc\n"), ["a", "b", "c"])
        self.assertEqual(split_normalized_lines("a\r\n\r\nb\r\n"), ["a", "", "b"])


if __name__ == "__main__":
    unittest.main()
