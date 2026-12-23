"""Branch tests for live refusal paths in stage4_verify.py (CF-32 / P06-61).

Note: ``dispatch_critic_review``, ``dispatch_consistency_review``, ``manage_heal_rounds``
(slated for deletion in CF-33) and ``_canonical_json`` (dead code handed to P10-04) are
intentionally excluded, and ``session_log_audited`` (removed in CF-72) is never passed.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.stage4_verify import Stage4VerificationService
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway


def _valid_page_content(section_count: int = 8) -> str:
    blocks = ["# Architecture Component", ""]
    for idx in range(1, section_count + 1):
        blocks.extend(
            [
                f"## {idx}. Section {idx}",
                f"Authoritative architectural details for concern {idx}.",
                "",
            ]
        )
    return "\n".join(blocks)


class TestStage4VerifyRubricBranches(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-s4v-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()
        (self.ws / "architecture").mkdir(parents=True, exist_ok=True)
        self.svc = Stage4VerificationService(
            self.ws,
            gateway=UnifiedJevGateway(rail_a=False),
        )

    def _write_page(self, name: str, content: str) -> tuple[Path, str]:
        page = self.ws / "architecture" / name
        page.write_text(content, encoding="utf-8")
        return page, page.relative_to(self.ws).as_posix()

    def test_valid_page_passes_dp07_rubric(self) -> None:
        page, rel = self._write_page("valid.md", _valid_page_content(section_count=8))
        verdicts = self.svc.evaluate_specialist_rubrics([page])
        self.assertEqual(verdicts, {rel: "pass"})

    def test_empty_and_short_pages_fail_dp07_rubric(self) -> None:
        empty_page, empty_rel = self._write_page("empty.md", "")
        short_page, short_rel = self._write_page("short.md", "# Title\n" + "line\n" * 10)
        verdicts = self.svc.evaluate_specialist_rubrics([empty_page, short_page])
        self.assertEqual(verdicts[empty_rel], "fail")
        self.assertEqual(verdicts[short_rel], "fail")

    def test_unresolved_template_and_placeholder_markers_fail_dp07_rubric(self) -> None:
        base = _valid_page_content(section_count=8)
        for idx, marker in enumerate(("{{EACH_CONTEXT}}", "<PLACEHOLDER>", "TODO: fill details")):
            with self.subTest(marker=marker):
                page, rel = self._write_page(f"placeholder_{idx}.md", f"{base}\n{marker}\n")
                verdicts = self.svc.evaluate_specialist_rubrics([page])
                self.assertEqual(verdicts[rel], "fail")

    def test_internal_control_plane_leakage_fails_dp07_rubric(self) -> None:
        base = _valid_page_content(section_count=8)
        for idx, leak in enumerate((".aaf/state.json", "See SKILL.md for steps", "Load domain-rules.md")):
            with self.subTest(leak=leak):
                page, rel = self._write_page(f"leak_{idx}.md", f"{base}\n{leak}\n")
                verdicts = self.svc.evaluate_specialist_rubrics([page])
                self.assertEqual(verdicts[rel], "fail")

    def test_insufficient_numbered_sections_fails_dp07_rubric(self) -> None:
        # More than 15 lines and free of markers/leakage, but only 7 numbered sections (< 8).
        page, rel = self._write_page("seven_sections.md", _valid_page_content(section_count=7))
        self.assertGreaterEqual(len(page.read_text(encoding="utf-8").splitlines()), 15)
        verdicts = self.svc.evaluate_specialist_rubrics([page])
        self.assertEqual(verdicts[rel], "fail")

    def test_verify_dag_and_receipt_fail_closed_on_empty_workspace(self) -> None:
        report = self.svc.verify_dag()
        self.assertEqual(report.status, "FAIL")
        self.assertTrue(report.violations)
        receipt_status = self.svc.verify_completion_receipt()
        self.assertNotEqual(receipt_status.get("status"), "VERIFIED")
        with self.assertRaises(PipelineError) as ctx:
            self.svc.finalize_and_sign_receipt(run_id="run-empty")
        self.assertEqual(ctx.exception.code, "ERR-DAG-VERIFICATION-FAILED")
        self.assertFalse((self.ws / ".aaf" / "completion-receipt.json").exists())


if __name__ == "__main__":
    unittest.main()
