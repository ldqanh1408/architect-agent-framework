"""Tests for P06-38: architecture/RUN-REPORT.md at finalize (SPEC_18 S18.4, S18.5, SPEC_08 S08.1, S08.3)."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from architect_framework.application.change import recompute
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.state_seal import sign_receipt_ed25519
from architect_framework.application.read_models import user_view as uv
from architect_framework.application.read_models.run_report import (
    GENERATED_HEADER,
    HEADINGS,
    RUN_REPORT_REL,
    collect_run_report_records,
    render_run_report,
)
from architect_framework.application.run_identity import RunIndex
from architect_framework.application.run_key_store import RunKeyStore
from architect_framework.application.stages.repair_impact import iter_architecture_pages, page_digests
from architect_framework.application.stages.stage4_lineage import CriticLineage
from architect_framework.application.stages.stage4_receipt_helpers import _decision_records
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.domain.identity import canonical_json
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.interfaces.cli import onboard_check
from tests.e2e_support import materialize_valid_pipeline_evidence, pass_critic
from tests.frame_support import pipeline_skill_fixture
from tests.test_user_view import FIELDS, forbidden, user_texts

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tests" / "golden" / "run_report"
BLANK_JEV_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


def _first_run_en_records() -> dict[str, Any]:
    pages = [
        {"path": "architecture/01-global-strategy/01-context/system-context.md", "title": "System context", "change": "new"},
        {"path": "architecture/01-global-strategy/02-containers/container-view.md", "title": "Container view", "change": "new"},
        {"path": "architecture/02-domains/01_orders/core/order-management/overview.md", "title": "Orders domain overview", "change": "new"},
        {"path": "architecture/02-domains/01_orders/core/order-management/order-entity.md", "title": "Order entity", "change": "new"},
        {
            "path": "architecture/02-domains/01_orders/core/order-management/order-entity-part-02.md",
            "title": "Order entity (part 2)",
            "change": "new",
            "note": "split because the page held more than 18 requirements",
        },
        {"path": "architecture/02-domains/02_billing/core/invoicing/overview.md", "title": "Billing overview", "change": "new"},
        {"path": "architecture/03-cross-cutting/02-security/security-architecture.md", "title": "Security architecture", "change": "new"},
        {"path": "architecture/03-cross-cutting/03-data/data-retention.md", "title": "Data retention", "change": "new"},
    ]
    return {
        "project_name": "shop-api",
        "verified": True,
        "failure_reason": "",
        "state_damaged": False,
        "document_language": "en",
        "run_number": 1,
        "date": "2026-11-21 14:02",
        "duration": "38 min",
        "harness": "Claude Code",
        "depth": "standard",
        "decision_model": {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"},
        "receipt": {
            "status": "FINALIZED_DONE",
            "verified_pages": len(pages),
            "page_digests": {p["path"]: f"digest-{i}" for i, p in enumerate(pages)},
        },
        "previous_receipt": None,
        "changes": None,
        "pages": pages,
        "jev_summary": {"answered": 3, "fell_back": 0, "reasons": []},
        "decisions_taken": [
            {
                "what": "Which domains apply",
                "choice": "Orders, Billing",
                "decided_by": "rail_a",
                "why": "routes `/orders`, `/invoices` and the `orders` table in `schema.sql`",
                "shaped_pages": [
                    {"title": "Orders domain overview", "path": "architecture/02-domains/01_orders/core/order-management/overview.md"},
                    {"title": "Billing overview", "path": "architecture/02-domains/02_billing/core/invoicing/overview.md"},
                ],
            },
            {
                "what": "Order flow style",
                "choice": "Command and query split",
                "decided_by": "rule",
                "why": 'the brief says "reads and writes scale separately" (brief.md line 12)',
                "shaped_pages": [
                    {"title": "Order entity", "path": "architecture/02-domains/01_orders/core/order-management/order-entity.md"},
                ],
            },
        ],
        "user_choices": [
            {"question": "How deep should the documents go?", "answer": "Standard — 8 pages, 12 jobs", "when": "14:03"},
            {"question": "Approve this plan?", "answer": "Approve", "when": "14:06"},
        ],
        "assumptions": [
            {
                "text": "one payment provider",
                "pages": [{"title": "Billing overview", "path": "architecture/02-domains/02_billing/core/invoicing/overview.md"}],
            }
        ],
        "open_questions": [
            {
                "text": "the data retention period is not stated in any source",
                "pages": [{"title": "Data retention", "path": "architecture/03-cross-cutting/03-data/data-retention.md"}],
            }
        ],
        "sources": {
            "read_total": 41,
            "read_by_kind": {"code": 18, "config": 9, "docs": 7, "schema": 4, "diagrams": 3},
            "not_read": [
                {"path": "config/secrets.prod.yml", "reason": "name looks like a secret; never opened"},
                {"path": "docs/legacy-spec.txt", "reason": "encoding not supported; save it as UTF-8"},
            ],
            "ignored_total": 1204,
            "ignored_by_folder": {"node_modules": 1180, "dist": 24},
        },
        "findings": {
            "fixed_total": 7,
            "fixed_by_kind": {"citations": 3, "missing sections": 2, "unlabelled number": 1, "near-duplicate page": 1},
            "open": [],
        },
        "checks": {
            "diagram_nodes": 14,
            "diagram_edges": 19,
            "table_rows": 37,
            "citations_checked": 212,
            "citations_fixed": 3,
            "sections_reworked": 2,
            "overflow_pages": 1,
            "near_duplicates_found": 1,
            "near_duplicates_fixed": 1,
            "links_repaired": 4,
            "claims_checked": 28,
            "drift_pairs_checked": 6,
            "page_forms_by_kind": {"diagram": 3, "table": 5},
            "helper_jobs": 12,
            "hand_in_reworks": 2,
        },
    }


def _change_run_vi_records() -> dict[str, Any]:
    pages = [
        {"path": "architecture/01-global-strategy/01-context/system-context.md", "title": "Bối cảnh hệ thống", "change": "unchanged"},
        {"path": "architecture/02-domains/01_orders/core/order-management/overview.md", "title": "Tổng quan miền Đơn hàng", "change": "changed"},
        {"path": "architecture/02-domains/03_shipping/core/fulfillment/overview.md", "title": "Tổng quan miền Giao vận", "change": "new"},
        {"path": "architecture/03-cross-cutting/02-security/security-architecture.md", "title": "Kiến trúc bảo mật", "change": "unchanged"},
    ]
    return {
        "project_name": "shop-api",
        "verified": True,
        "failure_reason": "",
        "state_damaged": False,
        "document_language": "vi",
        "run_number": 2,
        "date": "2026-11-22 09:15",
        "duration": "12 min",
        "harness": "DeepSeek Harness",
        "depth": "standard",
        "decision_model": {"kind": "openai-compatible", "model_id": "qwen2.5-coder-32b", "endpoint_host": "localhost"},
        "receipt": {
            "status": "FINALIZED_DONE",
            "verified_pages": len(pages),
            "page_digests": {p["path"]: f"v2-{i}" for i, p in enumerate(pages)},
        },
        "previous_receipt": {"receipt_id": "rcpt-prev"},
        "changes": {
            "pages_added": 1,
            "pages_changed": 1,
            "pages_unchanged": 2,
            "sources_added": 2,
            "sources_changed": 1,
            "sources_removed": 0,
        },
        "pages": pages,
        "jev_summary": {"answered": 2, "fell_back": 1, "reasons": ["timeout"]},
        "decisions_taken": [
            {
                "what": "Phạm vi miền mới",
                "choice": "Bổ sung Giao vận",
                "decided_by": "rail_b",
                "why": "phát hiện tuyến `/shipments` trong `routes/shipping.py`",
                "shaped_pages": [
                    {"title": "Tổng quan miền Giao vận", "path": "architecture/02-domains/03_shipping/core/fulfillment/overview.md"},
                ],
            }
        ],
        "user_choices": [
            {"question": "Phê duyệt kế hoạch cập nhật?", "answer": "Approve", "when": "09:16"},
        ],
        "assumptions": [
            {
                "text": "một đối tác vận chuyển chính",
                "pages": [{"title": "Tổng quan miền Giao vận", "path": "architecture/02-domains/03_shipping/core/fulfillment/overview.md"}],
            }
        ],
        "open_questions": [],
        "sources": {
            "read_total": 14,
            "read_by_kind": {"code": 9, "docs": 5},
            "not_read": [
                {"path": "assets/logo.png", "reason": "binary file"},
            ],
            "ignored_total": 45,
            "ignored_by_folder": {".venv": 45},
        },
        "findings": {
            "fixed_total": 2,
            "fixed_by_kind": {"citations": 2},
            "open": [
                {
                    "page": "architecture/02-domains/03_shipping/core/fulfillment/overview.md",
                    "title": "Tổng quan miền Giao vận",
                    "line": 42,
                    "severity": "minor",
                    "description": "Thiếu ví dụ lỗi thời gian chờ đối tác giao vận.",
                }
            ],
        },
        "checks": {
            "diagram_nodes": 8,
            "diagram_edges": 10,
            "table_rows": 15,
            "citations_checked": 64,
            "citations_fixed": 2,
            "sections_reworked": 1,
            "overflow_pages": 0,
            "near_duplicates_found": 0,
            "near_duplicates_fixed": 0,
            "links_repaired": 1,
            "claims_checked": 11,
            "drift_pairs_checked": 3,
            "page_forms_by_kind": {"diagram": 1, "table": 3},
            "helper_jobs": 4,
            "hand_in_reworks": 1,
        },
    }


def _not_verified_en_records() -> dict[str, Any]:
    pages = [
        {"path": "architecture/01-global-strategy/01-context/system-context.md", "title": "System context", "change": "new"},
        {"path": "architecture/02-domains/01_orders/core/order-management/overview.md", "title": "Orders domain overview", "change": "new"},
    ]
    return {
        "project_name": "shop-api",
        "verified": False,
        "failure_reason": "Two planned pages still have unresolved citation findings",
        "state_damaged": False,
        "document_language": "en",
        "run_number": 1,
        "date": "2026-11-21 15:10",
        "duration": "19 min",
        "harness": "Claude Code",
        "depth": "minimal",
        "decision_model": {"kind": "jev", "model_id": "jev", "endpoint_host": "api.typesafe.ai"},
        "receipt": {
            "status": "NOT_VERIFIED",
            "verified_pages": 0,
            "page_digests": {},
        },
        "previous_receipt": None,
        "changes": None,
        "pages": pages,
        "jev_summary": {"answered": 1, "fell_back": 1, "reasons": ["key_missing"]},
        "decisions_taken": [
            {
                "what": "Primary architecture discipline",
                "choice": "Backend API",
                "decided_by": "rule",
                "why": "FastAPI endpoints in `app/main.py`",
                "shaped_pages": [
                    {"title": "System context", "path": "architecture/01-global-strategy/01-context/system-context.md"},
                ],
            }
        ],
        "user_choices": [
            {"question": "Approve this plan?", "answer": "Approve", "when": "15:02"},
        ],
        "assumptions": [],
        "open_questions": [
            {
                "text": "order cancellation window is unspecified",
                "pages": [{"title": "Orders domain overview", "path": "architecture/02-domains/01_orders/core/order-management/overview.md"}],
            }
        ],
        "sources": {
            "read_total": 6,
            "read_by_kind": {"code": 4, "docs": 2},
            "not_read": [
                {"path": "data/dump.bin", "reason": "too large"},
            ],
            "ignored_total": 0,
            "ignored_by_folder": {},
        },
        "findings": {
            "fixed_total": 1,
            "fixed_by_kind": {"links": 1},
            "open": [
                {
                    "page": "architecture/02-domains/01_orders/core/order-management/overview.md",
                    "title": "Orders domain overview",
                    "line": 18,
                    "severity": "blocker",
                    "description": "Metric row is missing a source citation.",
                }
            ],
        },
        "checks": {
            "diagram_nodes": 4,
            "diagram_edges": 5,
            "table_rows": 9,
            "citations_checked": 14,
            "citations_fixed": 0,
            "sections_reworked": 3,
            "overflow_pages": 0,
            "near_duplicates_found": 0,
            "near_duplicates_fixed": 0,
            "links_repaired": 1,
            "claims_checked": 4,
            "drift_pairs_checked": 1,
            "page_forms_by_kind": {"table": 2},
            "helper_jobs": 5,
            "hand_in_reworks": 3,
        },
    }


def _materialize_finalizable_workspace(root: Path) -> tuple[ContractRepository, UnifiedJevGateway, KeyProvider]:
    repo = ContractRepository(ROOT)
    gateway = UnifiedJevGateway(rail_a=False)
    KeyProvider.reset()
    with pipeline_skill_fixture(root) as (fc, resolver):
        materialize_valid_pipeline_evidence(
            root,
            contracts_repo=repo,
            jev_gateway=gateway,
            frame_catalog=fc,
            asset_resolver=resolver,
        )
        pass_critic(root, repo)
    kp = KeyProvider.get_run_key()
    return repo, gateway, kp


class RunReportRenderingTests(unittest.TestCase):
    def test_goldens_byte_equal(self) -> None:
        """AC1: Goldens first_run_en, change_run_vi, not_verified_en are LF and byte-equal to rendered output."""
        cases = (
            ("first_run_en.md", _first_run_en_records()),
            ("change_run_vi.md", _change_run_vi_records()),
            ("not_verified_en.md", _not_verified_en_records()),
        )
        for filename, records in cases:
            golden_path = GOLDEN_DIR / filename
            self.assertTrue(golden_path.is_file(), f"Missing golden file: {golden_path}")
            raw = golden_path.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"Golden file {filename} must use LF line endings")
            rendered = render_run_report(records)
            self.assertEqual(rendered.encode("utf-8"), raw, f"Golden mismatch for {filename}")
            self.assertTrue(rendered.startswith(GENERATED_HEADER + "\n"))

    def test_decision_summary_names_the_selected_model_in_both_languages(self) -> None:
        for records in (_first_run_en_records(), _change_run_vi_records()):
            with self.subTest(language=records["document_language"]):
                records["decision_model"] = {"kind": "openai-compatible", "model_id": "sample-model"}
                summary = render_run_report(records).split("## 5. ", 1)[1].split("### ", 1)[0]
                self.assertIn("`sample-model`", summary)
                self.assertNotIn("JEV", summary)


class RunReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._shared_tmp = tempfile.TemporaryDirectory(prefix="aaf-rep-shared-")
        cls.addClassCleanup(cls._shared_tmp.cleanup)
        cls.shared_base = Path(cls._shared_tmp.name)
        cls.shared_root = cls.shared_base / "ws"
        cls.shared_root.mkdir()
        cls.shared_ks = cls.shared_base / "ks"
        cls.shared_repo, cls.shared_gateway, cls.shared_kp = _materialize_finalizable_workspace(cls.shared_root)
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(cls.shared_ks)}):
            KeyProvider.install(RunKeyStore(cls.shared_root).durable_run_key())
            svc = Stage4VerificationService(
                cls.shared_root, contracts_repo=cls.shared_repo, gateway=cls.shared_gateway, key_provider=cls.shared_kp
            )
            cls.shared_receipt = svc.finalize_and_sign_receipt("run-shared")
        cls.shared_receipt_path = cls.shared_root / ".aaf" / "completion-receipt.json"
        cls.shared_receipt_bytes = cls.shared_receipt_path.read_bytes()
        cls.shared_report_path = cls.shared_root / RUN_REPORT_REL
        cls.shared_report_bytes = cls.shared_report_path.read_bytes()
        KeyProvider.reset()
        cls.addClassCleanup(KeyProvider.reset)

    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._restore_shared()

    def _restore_shared(self) -> None:
        if self.shared_report_path.is_dir() and not self.shared_report_path.is_symlink():
            if getattr(self.shared_report_path, "is_junction", lambda: False)():
                os.rmdir(self.shared_report_path)
            else:
                shutil.rmtree(self.shared_report_path)
        elif self.shared_report_path.is_symlink():
            self.shared_report_path.unlink()
        self.shared_report_path.write_bytes(self.shared_report_bytes)
        self.shared_receipt_path.write_bytes(self.shared_receipt_bytes)

    def test_every_record_appears_exactly_once(self) -> None:
        """AC2: Every page, decision, answer, assumption, open question and unread source appears once."""
        records = _first_run_en_records()
        text = render_run_report(records)
        # Extract sections 4, 5, 6, 7 for exact-once verification.
        sec4 = text.split("## 4. ")[1].split("\n## 5. ")[0]
        sec5 = text.split("## 5. ")[1].split("\n## 6. ")[0]
        sec6 = text.split("## 6. ")[1].split("\n## 7. ")[0]
        sec7 = text.split("## 7. ")[1].split("\n## 8. ")[0]

        for page in records["pages"]:
            rel = page["path"][len("architecture/") :]
            self.assertEqual(sec4.count(f"]({rel})"), 1, f"Page {rel} must appear once in Section 4")
        for dec in records["decisions_taken"]:
            self.assertEqual(sec5.count(dec["what"]), 1, f"Decision {dec['what']} must appear once")
        for choice in records["user_choices"]:
            self.assertEqual(sec5.count(choice["question"]), 1, f"Answer {choice['question']} must appear once")
        for assumption in records["assumptions"]:
            self.assertEqual(sec6.count(assumption["text"]), 1, f"Assumption {assumption['text']} must appear once")
        for question in records["open_questions"]:
            self.assertEqual(sec6.count(question["text"]), 1, f"Open question {question['text']} must appear once")
        for unread in records["sources"]["not_read"]:
            self.assertEqual(sec7.count(f"`{unread['path']}`"), 1, f"Unread source {unread['path']} must appear once")

        # Exact section order 1..10.
        positions = [text.index(f"## {i}. ") for i in range(1, 11)]
        self.assertEqual(positions, sorted(positions))
        # Unsupported language falls back to EN headings.
        fallback = render_run_report({**records, "document_language": "fr"})
        self.assertIn("## 1. Result", fallback)
        self.assertIn(HEADINGS["en"]["sections"][10], fallback)

    def test_counts_equal_receipt(self) -> None:
        """AC3: Page counts in Section 4 heading and live finalize report equal receipt.verified_pages and page_digests."""
        receipt = self.shared_receipt
        report_path = self.shared_report_path
        self.assertTrue(report_path.is_file())
        raw_bytes = report_path.read_bytes()
        self.assertNotIn(b"\r\n", raw_bytes)
        self.assertEqual(receipt.report_sha256, hashlib.sha256(raw_bytes).hexdigest())
        text = raw_bytes.decode("utf-8")
        m = re.search(r"^## 4\. Pages written \((\d+) pages", text, re.MULTILINE)
        self.assertIsNotNone(m, text)
        assert m is not None
        self.assertEqual(int(m.group(1)), receipt.verified_pages)
        self.assertEqual(receipt.verified_pages, len(receipt.page_digests))
        sec4 = text.split("## 4. ")[1].split("\n## 5. ")[0]
        listed = re.findall(r"^- \[[^\]]+\]\(([^)]+)\)", sec4, re.MULTILINE)
        self.assertEqual(len(listed), receipt.verified_pages)
        self.assertEqual({f"architecture/{rel}" for rel in listed}, set(receipt.page_digests))

    def test_s18_5_rule_1_clean_over_whole_report(self) -> None:
        """AC4: S18.5-1 holds across all goldens and even when raw records contain forbidden internal tokens."""
        for records in (_first_run_en_records(), _change_run_vi_records(), _not_verified_en_records()):
            rendered = render_run_report(records)
            self.assertEqual(forbidden(rendered), [], rendered)

        hostile = _not_verified_en_records()
        hostile["failure_reason"] = (
            "Failed in STAGE4_VERIFICATION_AND_JEV on .aaf/completion-receipt.json for DP-01 "
            "job wave--w1--job-01 digest 0123456789abcdef raw {\"code\": \"bad\"}"
        )
        hostile["state_damaged"] = True
        hostile["decisions_taken"][0]["why"] = "See .aaf/decisions/DP-01.json and wave--w1--job-02 deadbeef123456"
        sanitized = render_run_report(hostile)
        self.assertEqual(forbidden(sanitized), [], sanitized)
        self.assertIn("say *repair*", sanitized)

    def test_embedded_aaf_paths_sanitized(self) -> None:
        """F4 / AC4: Embedded Windows and POSIX `.aaf` paths sanitize completely so forbidden(...) == []."""
        hostile = _not_verified_en_records()
        hostile["failure_reason"] = (
            r"Corrupt state at C:\proj\.aaf\pipeline-state.json and foo/.aaf/receipt.json"
        )
        hostile["decisions_taken"][0]["why"] = r"Read from D:\work\app\.aaf\decisions\DP-01.json and /tmp/ws/.aaf/locks/run.lock"
        hostile["assumptions"] = [{"text": r"Derived from .aaf\project-passport.json", "pages": []}]
        hostile["findings"]["open"][0]["description"] = "Missing ref in bar/.aaf/derived/0123456789abcdef/manifest.json"
        sanitized = render_run_report(hostile)
        self.assertEqual(forbidden(sanitized), [], sanitized)
        self.assertNotIn(".aaf", sanitized)

    def test_same_records_yield_identical_bytes(self) -> None:
        """AC5: Same records always produce byte-identical output."""
        for records in (_first_run_en_records(), _change_run_vi_records(), _not_verified_en_records()):
            first = render_run_report(records).encode("utf-8")
            second = render_run_report(records).encode("utf-8")
            self.assertEqual(first, second)
            self.assertNotIn(b"\r\n", first)

    def test_one_byte_edit_returns_tampered_naming_report(self) -> None:
        """AC6: Editing one byte of RUN-REPORT.md or deleting it makes verify return TAMPERED naming architecture/RUN-REPORT.md."""
        root = self.shared_root
        report_path = self.shared_report_path
        original = self.shared_report_bytes
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.shared_ks)}):
            svc = Stage4VerificationService(
                root, contracts_repo=self.shared_repo, gateway=self.shared_gateway, key_provider=self.shared_kp
            )
            self.assertEqual(svc.verify_completion_receipt()["verdict"], "VERIFIED")
            self.assertEqual(self.shared_receipt.report_sha256, hashlib.sha256(original).hexdigest())

            # 1-byte edit
            report_path.write_bytes(original + b" ")
            verdict = svc.verify_completion_receipt()
            self.assertEqual(verdict["verdict"], "TAMPERED", verdict)
            self.assertEqual(verdict["field"], "report_sha256")
            self.assertIn(RUN_REPORT_REL, verdict["reason"])

            # Missing report
            report_path.unlink()
            verdict_missing = svc.verify_completion_receipt()
            self.assertEqual(verdict_missing["verdict"], "TAMPERED", verdict_missing)
            self.assertEqual(verdict_missing["field"], "report_sha256")
            self.assertIn(RUN_REPORT_REL, verdict_missing["reason"])

    def test_report_sha256_fail_closed_tamper_cases(self) -> None:
        """F1 / AC6: empty, omitted, non-hex report_sha256, directory replacement, and junction/symlink all return TAMPERED."""
        root = self.shared_root
        report_path = self.shared_report_path
        base_receipt = json.loads(self.shared_receipt_bytes.decode("utf-8"))

        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.shared_ks)}):
            trust_root = RunKeyStore(root).trust_root()
            svc = Stage4VerificationService(
                root, contracts_repo=self.shared_repo, gateway=self.shared_gateway, key_provider=self.shared_kp
            )

            def _write_resigned(mutated: dict[str, Any]) -> None:
                payload = {k: v for k, v in mutated.items() if k != "hmac_signature"}
                payload["hmac_signature"] = sign_receipt_ed25519(trust_root, canonical_json(payload))
                self.shared_receipt_path.write_text(json.dumps(payload), encoding="utf-8")

            # 1. Empty report_sha256 with RUN-REPORT.md deleted -> TAMPERED{report_sha256}
            report_path.unlink()
            _write_resigned({**copy.deepcopy(base_receipt), "report_sha256": ""})
            v_empty = svc.verify_completion_receipt()
            self.assertEqual((v_empty["verdict"], v_empty["field"]), ("TAMPERED", "report_sha256"), v_empty)

            # 2. Omitted report_sha256 with RUN-REPORT.md deleted -> TAMPERED{report_sha256}
            omitted = copy.deepcopy(base_receipt)
            omitted.pop("report_sha256", None)
            _write_resigned(omitted)
            v_omitted = svc.verify_completion_receipt()
            self.assertEqual((v_omitted["verdict"], v_omitted["field"]), ("TAMPERED", "report_sha256"), v_omitted)

            # 3. Non-hex and uppercase-hex report_sha256 -> TAMPERED{report_sha256}
            report_path.write_bytes(self.shared_report_bytes)
            for bad_sha in ("not-a-sha256", "A" * 64, "a" * 63):
                _write_resigned({**copy.deepcopy(base_receipt), "report_sha256": bad_sha})
                v_bad = svc.verify_completion_receipt()
                self.assertEqual((v_bad["verdict"], v_bad["field"]), ("TAMPERED", "report_sha256"), (bad_sha, v_bad))

            # 4. Directory replacement on architecture/RUN-REPORT.md -> TAMPERED{report_sha256}
            self.shared_receipt_path.write_bytes(self.shared_receipt_bytes)
            report_path.unlink()
            report_path.mkdir()
            try:
                v_dir = svc.verify_completion_receipt()
                self.assertEqual((v_dir["verdict"], v_dir["field"]), ("TAMPERED", "report_sha256"), v_dir)
                self.assertIn(RUN_REPORT_REL, v_dir["reason"])
            finally:
                report_path.rmdir()

            # 5. NTFS junction (Windows) or symlink (POSIX) on architecture/RUN-REPORT.md -> TAMPERED{report_sha256}
            with tempfile.TemporaryDirectory(prefix="aaf-rep-junc-") as jtmp:
                if sys.platform == "win32":
                    target_dir = Path(jtmp) / "target_dir"
                    target_dir.mkdir()
                    proc = subprocess.run(  # noqa: S603 - fixed test invocation
                        ["cmd", "/c", "mklink", "/J", str(report_path), str(target_dir)],
                        capture_output=True,
                        text=True,
                        check=True,
                    )
                    self.assertEqual(proc.returncode, 0)
                    try:
                        v_junc = svc.verify_completion_receipt()
                        self.assertEqual((v_junc["verdict"], v_junc["field"]), ("TAMPERED", "report_sha256"), v_junc)
                        self.assertIn(RUN_REPORT_REL, v_junc["reason"])
                    finally:
                        os.rmdir(report_path)

                    # Also test NTFS junction on parent `architecture` directory holding exact report bytes
                    arch_dir = root / "architecture"
                    arch_real = Path(jtmp) / "arch_real"
                    report_path.write_bytes(self.shared_report_bytes)
                    shutil.move(str(arch_dir), str(arch_real))
                    try:
                        subprocess.run(  # noqa: S603 - fixed test invocation
                            ["cmd", "/c", "mklink", "/J", str(arch_dir), str(arch_real)],
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        try:
                            v_parent_junc = svc.verify_completion_receipt()
                            self.assertEqual(
                                (v_parent_junc["verdict"], v_parent_junc["field"]),
                                ("TAMPERED", "report_sha256"),
                                v_parent_junc,
                            )
                            self.assertIn(RUN_REPORT_REL, v_parent_junc["reason"])
                        finally:
                            os.rmdir(arch_dir)
                    finally:
                        shutil.move(str(arch_real), str(arch_dir))
                else:
                    target_file = Path(jtmp) / "target_report.md"
                    target_file.write_bytes(self.shared_report_bytes)
                    report_path.symlink_to(target_file)
                    try:
                        v_sym = svc.verify_completion_receipt()
                        self.assertEqual((v_sym["verdict"], v_sym["field"]), ("TAMPERED", "report_sha256"), v_sym)
                        self.assertIn(RUN_REPORT_REL, v_sym["reason"])
                    finally:
                        report_path.unlink()

    def test_report_excluded_from_page_set_and_review_jobs(self) -> None:
        """AC7 / F2: architecture/RUN-REPORT.md is excluded from page set, onboard_check, DAG verification, and critic review jobs."""
        root = self.shared_root
        receipt = self.shared_receipt
        report_path = self.shared_report_path
        with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(self.shared_ks)}):
            svc = Stage4VerificationService(
                root, contracts_repo=self.shared_repo, gateway=self.shared_gateway, key_provider=self.shared_kp
            )
            self.assertTrue(report_path.is_file())
            self.assertNotIn(RUN_REPORT_REL, page_digests(root))
            self.assertNotIn(RUN_REPORT_REL, onboard_check.page_hashes(root))
            self.assertEqual(set(onboard_check.page_hashes(root)), set(receipt.page_digests))
            self.assertEqual(onboard_check.check(root, ROOT, {"states": []})["pages"], receipt.verified_pages)
            self.assertNotIn(report_path.resolve(), [p.resolve() for p in iter_architecture_pages(root)])
            self.assertNotIn(RUN_REPORT_REL, receipt.page_digests)

            dag = svc.verify_dag()
            self.assertEqual(dag.status, "PASS", dag.violations)
            self.assertNotIn(RUN_REPORT_REL, dag.orphan_pages)

            review_job = CriticLineage(root, self.shared_repo).job()
            audited = [p.replace("\\", "/") for p in review_job["input"]["pages"]]
            self.assertNotIn(RUN_REPORT_REL, audited)

            rail_res = svc.resolve_verification_rail()
            self.assertNotIn(RUN_REPORT_REL, rail_res.get("verdicts") or {})

    def test_two_finalize_change_run_section2_and_marks(self) -> None:
        """F3: Live two-finalize change run writes Section 2 page/source deltas and marks changed/unchanged pages."""
        with tempfile.TemporaryDirectory(prefix="aaf-rep-chg-") as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            ks = Path(tmp) / "ks"
            repo, gateway, kp = _materialize_finalizable_workspace(root)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(ks)}):
                KeyProvider.install(RunKeyStore(root).durable_run_key())
                svc = Stage4VerificationService(root, contracts_repo=repo, gateway=gateway, key_provider=kp)
                r1 = svc.finalize_and_sign_receipt("run-1")
                rep1 = (root / RUN_REPORT_REL).read_text(encoding="utf-8")
                sec2_r1 = rep1.split("## 2. ")[1].split("\n## 3. ")[0]
                self.assertIn("First run in this folder.", sec2_r1)

                # Simulate a change run: record change_ledger source deltas + edit one page + re-pass critic.
                edited_rel = sorted(r1.page_digests)[0]
                edited_path = root / edited_rel
                edited_path.write_text(edited_path.read_text(encoding="utf-8") + "\nUpdated in change run.\n", encoding="utf-8")
                recompute.record_change(
                    root,
                    drift={
                        "added": [{"path": "docs/new-spec.md"}],
                        "changed": [{"path": "docs/orders.md"}],
                        "removed": [{"path": "docs/old-spec.md"}],
                    },
                    impact={"obligations": [], "pages": [edited_rel], "tasks": [], "unmapped": []},
                    reopened=[],
                )
                pass_critic(root, repo)

                r2 = svc.finalize_and_sign_receipt("run-2")
                self.assertEqual(r2.supersedes, r1.receipt_id)
                rep2_bytes = (root / RUN_REPORT_REL).read_bytes()
                rep2 = rep2_bytes.decode("utf-8")
                sec2_r2 = rep2.split("## 2. ")[1].split("\n## 3. ")[0]
                sec4_r2 = rep2.split("## 4. ")[1].split("\n## 5. ")[0]
                unchanged_n = r2.verified_pages - 1
                self.assertNotIn("First run in this folder.", sec2_r2)
                self.assertIn(f"Pages: 0 added, 1 changed, {unchanged_n} unchanged.", sec2_r2)
                self.assertIn("Sources: 1 added, 1 changed, 1 removed.", sec2_r2)

                edited_link = edited_rel[len("architecture/") :]
                self.assertRegex(sec4_r2, re.escape(f"]({edited_link}) — changed"))
                self.assertEqual(sec4_r2.count(" — changed"), 1)
                self.assertEqual(sec4_r2.count(" — unchanged"), unchanged_n)
                self.assertEqual(svc.verify_completion_receipt()["verdict"], "VERIFIED")

                # Superseded receipt still verifies STALE (never TAMPERED) after Run 2 rewrites RUN-REPORT.md.
                old_verdict = recompute.verify_receipt(root, receipt_id=r1.receipt_id, contracts_repo=repo, key_provider=kp)
                self.assertEqual(old_verdict["verdict"], "STALE", old_verdict)

                # Post-finalize read-only collect unwraps aaf-superseded-receipt/v1 and yields identical Section 2 & bytes.
                recollected = collect_run_report_records(root)
                self.assertIsNotNone(recollected["previous_receipt"])
                self.assertEqual(
                    recollected["changes"],
                    {
                        "pages_added": 0,
                        "pages_changed": 1,
                        "pages_unchanged": unchanged_n,
                        "sources_added": 1,
                        "sources_changed": 1,
                        "sources_removed": 1,
                    },
                )
                self.assertEqual(render_run_report(recollected).encode("utf-8"), rep2_bytes)

    def test_collector_resilience_and_determinism(self) -> None:
        """F5, M1, M3: string assumptions don't crash, failed Run 2 ignores stale receipt, missing timestamps deterministic, M1/M3 accurate."""
        with tempfile.TemporaryDirectory(prefix="aaf-rep-f5-") as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            repo, gateway, kp = _materialize_finalizable_workspace(root)
            layout = layout_for(root)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(Path(tmp) / "no-ks")}):
                svc = Stage4VerificationService(root, contracts_repo=repo, gateway=gateway, key_provider=kp)
                r1 = svc.finalize_and_sign_receipt("run-1")

            # F5-1: string assumptions alongside dict assumptions in project-passport.json
            passport_path = layout.path("project_passport")
            passport = json.loads(passport_path.read_text(encoding="utf-8"))
            passport["assumptions"] = ["single payment provider", {"statement": "EU data residency"}]
            passport_path.write_text(json.dumps(passport), encoding="utf-8")

            # M1: two DECIDED files sharing the same dp_id / plain label must both appear (matching _decision_records)
            dec_dir = layout.path("decisions_dir")
            dec_dir.mkdir(parents=True, exist_ok=True)
            (dec_dir / "DP-01-primary.json").write_text(
                json.dumps({"dp_id": "DP-01", "status": "DECIDED", "choice": "Backend API", "decision_source": "rule"}),
                encoding="utf-8",
            )
            (dec_dir / "DP-01-secondary.json").write_text(
                json.dumps({"dp_id": "DP-01", "status": "DECIDED", "choice": "Event Worker", "decision_source": "rule"}),
                encoding="utf-8",
            )

            # M3: near_duplicates_found read from dag_report.checks["DTG-08_no_clones"]["count"]
            fake_dag = SimpleNamespace(
                checks={"DTG-08_no_clones": {"passed": False, "count": 3, "pairs": []}},
                violations=[],
            )

            collected_ok = collect_run_report_records(root, dag_report=fake_dag)
            assumption_texts = [a["text"] for a in collected_ok["assumptions"]]
            self.assertIn("single payment provider", assumption_texts)
            self.assertIn("EU data residency", assumption_texts)
            self.assertEqual(len(collected_ok["decisions_taken"]), len(_decision_records(layout)))
            self.assertEqual(collected_ok["checks"]["near_duplicates_found"], 3)

            # F5-2: Failed Run 2 (verified=False, receipt=None) must NOT load stale Run 1 completion_receipt
            failed_records = collect_run_report_records(
                root, receipt=None, verified=False, failure_reason="critic failed"
            )
            self.assertEqual(failed_records["receipt"], {})
            self.assertNotEqual(failed_records["receipt"].get("receipt_id"), r1.receipt_id)
            self.assertIsNone(failed_records["previous_receipt"])
            self.assertEqual(failed_records["date"], "unknown date")

            # F5-3: Missing ended_at & timestamp produce deterministic identical bytes (no datetime.now())
            RunIndex.for_layout(layout).upsert("run-det", "STAGE4_VERIFICATION_AND_JEV")
            with mock.patch("architect_framework.application.read_models.run_report_records.datetime") as mock_dt:
                mock_dt.now.side_effect = AssertionError("datetime.now() must not be called")
                mock_dt.fromisoformat.side_effect = lambda s: __import__("datetime").datetime.fromisoformat(s)
                det_a = collect_run_report_records(root, receipt={"run_id": "run-det"}, verified=False)
                det_b = collect_run_report_records(root, receipt={"run_id": "run-det"}, verified=False)
            self.assertEqual(det_a["date"], "unknown date")
            self.assertEqual(det_a["duration"], "< 1 min")
            self.assertEqual(render_run_report(det_a).encode("utf-8"), render_run_report(det_b).encode("utf-8"))

            # When ended_at is absent but rec["timestamp"] is present, duration derives deterministically from timestamp
            run_entry = RunIndex.for_layout(layout).entry("run-det")
            assert run_entry is not None
            started_epoch = float(run_entry["started_at"])
            from datetime import datetime, timezone

            five_min_later = datetime.fromtimestamp(started_epoch + 300, tz=timezone.utc).isoformat()
            det_ts = collect_run_report_records(
                root, receipt={"run_id": "run-det", "timestamp": five_min_later}, verified=False
            )
            self.assertEqual(det_ts["duration"], "5 min")

    def test_not_verified_finalize_writes_report_and_finalize_user_view_links_it(self) -> None:
        """S18.4: Failed finalize writes NOT VERIFIED report; FINALIZED_DONE user_view links RUN-REPORT.md with Result line."""
        with tempfile.TemporaryDirectory(prefix="aaf-rep-nv-") as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            repo, gateway, kp = _materialize_finalizable_workspace(root)
            # Break critic lineage so finalize fails with NOT VERIFIED.
            (root / ".aaf" / "reviews" / "critic-lineage.json").unlink()
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(Path(tmp) / "no-ks")}):
                svc = Stage4VerificationService(root, contracts_repo=repo, gateway=gateway, key_provider=kp)
                with self.assertRaises(PipelineError):
                    svc.finalize_and_sign_receipt("run-nv")
            report_path = root / RUN_REPORT_REL
            self.assertTrue(report_path.is_file(), "Failed finalize must still write NOT VERIFIED RUN-REPORT.md")
            nv_text = report_path.read_text(encoding="utf-8")
            self.assertTrue(nv_text.startswith(GENERATED_HEADER + "\n"))
            self.assertIn("**NOT VERIFIED**", nv_text)
            self.assertEqual(forbidden(nv_text), [], nv_text)

            # Now pass critic and finalize -> FINALIZED_DONE user_view links RUN-REPORT.md with Result line.
            pass_critic(root, repo)
            with mock.patch.dict(os.environ, {**BLANK_JEV_ENV, "AAF_KEY_STORE": str(Path(tmp) / "no-ks")}):
                svc = Stage4VerificationService(root, contracts_repo=repo, gateway=gateway, key_provider=kp)
                svc.finalize_and_sign_receipt("run-ok")
            (root / ".aaf" / "pipeline-state.json").write_text(
                json.dumps({"state": "FINALIZED_DONE", "current_state": "FINALIZED_DONE", "state_revision": 9, "run_id": "run-ok"}),
                encoding="utf-8",
            )
            view = uv.build_user_view(root, ROOT)
            self.assertEqual(set(view), FIELDS)
            self.assertIn(RUN_REPORT_REL, view["files"])
            combined = " ".join(user_texts(view))
            self.assertIn(RUN_REPORT_REL, combined)
            self.assertIn("VERIFIED", combined)
            for text in user_texts(view):
                self.assertEqual(forbidden(text), [], text)

            # Verify read-only collector returns valid records without writing files.
            collected = collect_run_report_records(root)
            self.assertTrue(collected["verified"])
            self.assertGreater(len(collected["pages"]), 0)


if __name__ == "__main__":
    unittest.main()
