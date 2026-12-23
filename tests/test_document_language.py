"""Tests for P06-40: workspace document language configuration, Stage 0 ask-once, job propagation, byte-equal headings, and EN/VI report headings (S03.0, S07.3, S18.4, S19.2)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.read_models.run_report import (
    HEADINGS,
    collect_run_report_records,
    render_run_report,
)
from architect_framework.application.stages.stage0_clarification import Stage0Clarification
from architect_framework.application.stages.stage0_contexts import ContextCandidate, ContextEvidence
from architect_framework.application.stages.stage3_page_structure import (
    check_page_structure,
    validate_page_structure,
)
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError, SchemaError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.interfaces.cli.main import main as cli_main
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parents[1]
CLEAN_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}


class _FakeRepo:
    def load_file(self, _name: str) -> dict[str, Any]:
        return {"clarification_policy": {"max_questions": 5}}


def _confirmed_candidates() -> list[ContextCandidate]:
    return [ContextCandidate("orders", (ContextEvidence("f1", "module", "src/orders/__init__.py", 1),), False)]


class DocumentLanguageConfigAndStage0Tests(unittest.TestCase):
    """AC1 & AC2: CLI config set, Stage 0 SELECTION/CLARIFICATION ask-once, and second-run silence."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0640-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.workspace = self.base / "ws"
        self.home = self.base / "home"
        self.workspace.mkdir()
        self.home.mkdir()

    def _run_cli(self, *argv: str) -> tuple[int, dict[str, Any]]:
        out, err = io.StringIO(), io.StringIO()
        env = {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli_main(["--workspace", str(self.workspace), *argv])
        return code, json.loads(out.getvalue())

    def test_config_set_document_language_writes_workspace_config_and_rejects_invalid(self) -> None:
        # Pre-seed an unrelated workspace config key to confirm preservation.
        cfg_path = self.workspace / ".aaf" / "config.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps({"decision_rail": "b"}) + "\n", encoding="utf-8")

        code, doc = self._run_cli("config", "set", "document-language", "vi")
        self.assertEqual(code, 0, doc)
        self.assertEqual(doc["status"], "SUCCESS")
        self.assertEqual(doc["setting"], "document-language")
        self.assertEqual(doc["value"], "vi")
        self.assertEqual(doc["scope"], "workspace")

        saved = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["document_language"], "vi")
        self.assertEqual(saved["decision_rail"], "b")
        self.assertFalse((self.home / ".aaf").exists(), "user home config must stay untouched")

        # Invalid language tags fail closed and leave existing config unchanged.
        for bad in ("not a tag!", "1234", "../vi", "a"):
            code_bad, doc_bad = self._run_cli("config", "set", "document-language", bad)
            self.assertEqual(code_bad, 2, (bad, doc_bad))
            self.assertEqual(doc_bad["code"], "ERR-CONFIG-VALUE-INVALID")
        self.assertEqual(json.loads(cfg_path.read_text(encoding="utf-8"))["document_language"], "vi")

        # Corrupt workspace config fails closed without overwriting.
        cfg_path.write_text("{corrupt", encoding="utf-8")
        code_corrupt, doc_corrupt = self._run_cli("config", "set", "document-language", "en")
        self.assertEqual(code_corrupt, 2)
        self.assertEqual(doc_corrupt["code"], "ERR-CONFIG-VALUE-INVALID")
        self.assertEqual(cfg_path.read_text(encoding="utf-8"), "{corrupt")

    def test_asked_once_when_unconfigured_and_never_when_configured(self) -> None:
        clar = Stage0Clarification(self.workspace, _FakeRepo())
        cands = _confirmed_candidates()

        # While DP-01 (skill) is still open, document_language is NOT asked yet (S03.0: after DP-01).
        skill_open = {
            "type": "DP-01-CLARIFICATION",
            "decision_point": "DP-01",
            "prompt": "Pick primary skill",
            "options": [{"key": "a"}, {"key": "b"}],
            "why_asked": ["ambiguous"],
        }
        plan_before_dp01 = clar.pending(skill_open, candidates=cands)
        self.assertEqual([q.id for q in plan_before_dp01.questions], ["DP-01-CLARIFICATION"])

        # After DP-01 is settled, Stage 0 asks document_language SELECTION with English, Tiếng Việt, other.
        plan = clar.pending(None, candidates=cands)
        self.assertEqual([q.id for q in plan.questions], ["document_language"])
        lang_q = plan.questions[0]
        self.assertIsNotNone(lang_q.options)
        option_ids = [o["option_id"] for o in lang_q.options or []]
        labels = [o["label"] for o in lang_q.options or []]
        self.assertEqual(option_ids, ["en", "vi", "other"])
        self.assertIn("English", labels)
        self.assertIn("Tiếng Việt", labels)

        # Answering "vi" stores it in workspace config and clears pending questions.
        chosen, reasons = clar.answer_document_language("vi")
        self.assertEqual((chosen, reasons), ("vi", []))
        saved = json.loads((self.workspace / ".aaf" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["document_language"], "vi")

        after = clar.pending(None, candidates=cands)
        self.assertEqual(after.questions, [])

        # A workspace pre-configured via CLI never asks document_language at all.
        ws_pre = self.base / "ws-pre"
        ws_pre.mkdir()
        self.workspace = ws_pre
        code, _ = self._run_cli("config", "set", "document-language", "en")
        self.assertEqual(code, 0)
        clar_pre = Stage0Clarification(ws_pre, _FakeRepo())
        self.assertEqual(clar_pre.pending(None, candidates=cands).questions, [])

    def test_other_option_triggers_clarification_and_stores_valid_tag(self) -> None:
        clar = Stage0Clarification(self.workspace, _FakeRepo())
        cands = _confirmed_candidates()

        # Selecting "other" does not write config yet and raises a CLARIFICATION for a language tag.
        chosen, reasons = clar.answer_document_language("other")
        self.assertEqual((chosen, reasons), ("other", []))
        self.assertFalse((self.workspace / ".aaf" / "config.json").exists())

        follow = clar.pending(None, candidates=cands)
        self.assertEqual([q.id for q in follow.questions], ["document_language_custom"])
        self.assertIsNone(follow.questions[0].options, "custom tag prompt must be CLARIFICATION (allow_text)")

        # Invalid custom tag is rejected without writing config.
        bad_val, bad_reasons = clar.answer_document_language("not valid!!", custom=True)
        self.assertIsNone(bad_val)
        self.assertTrue(bad_reasons)
        self.assertFalse((self.workspace / ".aaf" / "config.json").exists())

        # Valid BCP-47 tag is stored in workspace config and stops further language prompts.
        ok_val, ok_reasons = clar.answer_document_language("pt-BR", custom=True)
        self.assertEqual((ok_val, ok_reasons), ("pt-br", []))
        saved = json.loads((self.workspace / ".aaf" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["document_language"], "pt-br")
        self.assertEqual(clar.pending(None, candidates=cands).questions, [])

    def test_second_run_does_not_ask_document_language_again(self) -> None:
        clar1 = Stage0Clarification(self.workspace, _FakeRepo())
        cands = _confirmed_candidates()
        self.assertEqual([q.id for q in clar1.pending(None, candidates=cands).questions], ["document_language"])
        chosen, reasons = clar1.answer_document_language("vi")
        self.assertEqual((chosen, reasons), ("vi", []))

        # Simulate a second run: remove clarifications log so only workspace config persists.
        clar_log = layout_for(self.workspace).path("clarifications")
        if clar_log.exists():
            clar_log.unlink()

        clar2 = Stage0Clarification(self.workspace, _FakeRepo())
        self.assertEqual(clar2.pending(None, candidates=cands).questions, [])


class DocumentLanguageJobAndHeadingTests(unittest.TestCase):
    """AC3 & job propagation: jobs carry document_language and template headings stay byte-equal."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.resolver = AssetResolver(ROOT, plugin_root=ROOT)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0640-jobs-")
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name)

    def test_dispatch_and_persisted_job_file_carry_document_language(self) -> None:
        from architect_framework.application.document_language import write_document_language

        write_document_language("vi", self.workspace)
        plan = DispatchPlan(layout_for(self.workspace), ContractRepository(ROOT))
        job = plan.job("wave", target_paths=["architecture/00-plan/overview.md"])
        self.assertEqual(job["document_language"], "vi")

        awaited = plan.awaited("wave", {"pages": ["architecture/00-plan/overview.md"]})
        self.assertEqual(awaited["document_language"], "vi")

        server = ArchitectMcpServer(self.workspace, contracts_dir=ROOT / "contracts")
        rel = server.stage_execution.write_job_file(
            "wave_batch_1",
            {"schema_version": "aaf-job-record/v1", "job_id": "wave:batch_1", "status": "LEASED"},
        )
        written = json.loads((self.workspace / rel).read_text(encoding="utf-8"))
        self.assertEqual(written["document_language"], "vi")

    def test_headings_must_stay_byte_equal_with_vietnamese_prose(self) -> None:
        slot = {"path": "00-plan/overview.md", "page_class": "overview", "template": "output-template-overview.md"}
        headings = self.resolver.headings_for_slot(slot)
        self.assertGreater(len(headings), 2)

        # Valid Vietnamese prose keeping every template heading byte-equal and IDs intact.
        vi_sections = [
            f"## {h}\nNội dung kiến trúc bằng Tiếng Việt cho mục `{h}` (FR-001, NFR-002)."
            for h in headings
        ]
        valid_vi = "# Tổng quan hệ thống\n\n" + "\n\n".join(vi_sections) + "\n"
        res_ok = validate_page_structure(
            "00-plan/overview.md", valid_vi, slot=slot, asset_resolver=self.resolver, byte_equal=True
        )
        self.assertTrue(res_ok.valid, res_ok.violations)
        check_page_structure(
            "00-plan/overview.md", valid_vi, slot=slot, asset_resolver=self.resolver, byte_equal=True
        )

        # Translating a template heading into Vietnamese MUST fail with ERR-PAGE-STRUCTURE.
        translated_sections = [
            "## Tổng quan\nNội dung Tiếng Việt." if i == 0 else f"## {h}\nNội dung Tiếng Việt."
            for i, h in enumerate(headings)
        ]
        translated_vi = "# Tổng quan hệ thống\n\n" + "\n\n".join(translated_sections) + "\n"
        with self.assertRaises(SchemaError) as ctx_trans:
            check_page_structure(
                "00-plan/overview.md", translated_vi, slot=slot, asset_resolver=self.resolver, byte_equal=True
            )
        self.assertEqual(ctx_trans.exception.code, "ERR-PAGE-STRUCTURE")
        self.assertIn(headings[0], str(ctx_trans.exception))

        # Altering case or whitespace of a template heading MUST fail under byte_equal=True.
        altered = headings[0].upper() if headings[0] != headings[0].upper() else f"{headings[0]}  "
        altered_sections = [
            f"## {altered}\nNội dung Tiếng Việt." if i == 0 else f"## {h}\nNội dung Tiếng Việt."
            for i, h in enumerate(headings)
        ]
        altered_vi = "# Tổng quan hệ thống\n\n" + "\n\n".join(altered_sections) + "\n"
        res_altered = validate_page_structure(
            "00-plan/overview.md", altered_vi, slot=slot, asset_resolver=self.resolver, byte_equal=True
        )
        self.assertFalse(res_altered.valid)
        self.assertEqual(res_altered.violations[0].code, "ERR-PAGE-STRUCTURE")


class DocumentLanguageReportTests(unittest.TestCase):
    """AC4: vi report headings when workspace document_language is vi, en fallback for other tags."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0640-rep-")
        self.addCleanup(self._tmp.cleanup)
        self.workspace = Path(self._tmp.name)

    def test_vi_report_headings_from_workspace_config_and_en_fallback(self) -> None:
        from architect_framework.application.document_language import write_document_language

        write_document_language("vi", self.workspace)
        records = collect_run_report_records(self.workspace, verified=True)
        self.assertEqual(records["document_language"], "vi")

        vi_md = render_run_report(records)
        self.assertIn(f"# {HEADINGS['vi']['title']} —", vi_md)
        for sec_no, heading in HEADINGS["vi"]["sections"].items():
            if sec_no == 4:
                self.assertIn(f"## 4. {heading} (", vi_md)
            else:
                self.assertIn(f"## {sec_no}. {heading}", vi_md)
        self.assertIn("tài liệu bằng Tiếng Việt", vi_md)

        # Explicit language override updates both headings and section 1 language phrase.
        en_override = render_run_report(records, language="en")
        self.assertIn(f"# {HEADINGS['en']['title']} —", en_override)
        self.assertIn("documents in Vietnamese", en_override)

        # Other language tags (e.g. ja) fall back to EN headings while preserving the tag.
        write_document_language("ja", self.workspace)
        ja_records = collect_run_report_records(self.workspace, verified=True)
        self.assertEqual(ja_records["document_language"], "ja")
        ja_md = render_run_report(ja_records)
        self.assertIn(f"# {HEADINGS['en']['title']} —", ja_md)
        self.assertIn("## 1. Result", ja_md)
        self.assertIn("documents in ja", ja_md)

    def test_corrupt_workspace_config_fails_closed_when_reading_document_language(self) -> None:
        from architect_framework.application.document_language import read_document_language

        cfg = self.workspace / ".aaf" / "config.json"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text("{not-json", encoding="utf-8")
        with self.assertRaises(PipelineError) as caught:
            read_document_language(self.workspace)
        self.assertEqual(caught.exception.code, "ERR-STATE-CORRUPT")


if __name__ == "__main__":
    unittest.main()
