"""GJ-LANG-01 (P06-39 + P06-40): Stage 0 depth choice and document language E2E journeys (S03.0, S18.3, S18.4, S19.2)."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Mapping
from unittest import mock

from architect_framework.application.document_language import write_document_language
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.read_models.run_report import HEADINGS, RUN_REPORT_REL
from architect_framework.application.read_models.user_view import build_user_view
from architect_framework.application.stages.stage0_clarification import DEPTH_PROMPT, DEPTH_QUESTION_ID
from architect_framework.application.stages.stage1_anchors import anchor_rehashes
from architect_framework.application.stages.stage2_dry_solve import dry_solve_all_levels
from architect_framework.application.stages.stage2_solver import LEVELS
from architect_framework.application.stages.stage3_page_structure import check_page_structure
from architect_framework.application.workspace_layout import layout_for
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.interfaces.cli.main import main as cli_main
from tests.corpus import load_corpus, materialize as corpus_materialize, scripted_contexts
from tests.e2e.critic_worker import critic_worker, finalize_after_critic
from tests.e2e.host_driver import HostDriver, WorkerResult, cli_answer_arguments, open_request
from tests.e2e.projects import materialize
from tests.e2e.test_decision_ladder_flow import verdict_worker
from tests.e2e.test_gj1_fresh_project_to_finalized import SECTIONS, WORKERS
from tests.e2e.test_stage1_audit_flow import audit_worker
from tests.test_run_recovery import cli_json
from tests.test_user_view import forbidden, user_texts

ROOT = Path(__file__).resolve().parents[2]
CLEAN_ENV = {
    "JEV_API_KEY": "",
    "SDD_JUDGE_API_KEY": "",
    "JEV_KEY": "",
    "AAF_DECISION_API_KEY": "",
    "AAF_DECISION_RAIL": "",
}
_COUNTS_RE = re.compile(r"(\d+)\s+pages?,\s+(\d+)\s+jobs?")


def _arch_files(root: Path) -> list[str]:
    arch = root / "architecture"
    if not arch.exists():
        return []
    return sorted(p.relative_to(root).as_posix() for p in arch.rglob("*") if p.is_file())


def _parse_option_counts(option: dict[str, Any]) -> tuple[int, int]:
    match = _COUNTS_RE.search(str(option.get("detail") or ""))
    if not match:
        raise AssertionError(f"depth option detail missing '<N> pages, <M> jobs': {option!r}")
    return int(match.group(1)), int(match.group(2))


class DepthChoiceJourneyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_depth_choice_counts_match_plan_and_approval_summary_shows_pages_jobs_waves(self) -> None:
        project = materialize("rest_backend", Path(self._tmp.name) / "rest_backend")
        write_document_language("en", project)
        contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
        driver = HostDriver(
            project,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": contexts},
        )
        res = driver.call("architect_run_start", goal="document this project")
        self.assertEqual(_arch_files(project), [])

        # Confirm contexts first when asked.
        if (res.get("action") or {}).get("action") == "ASK_USER" and res["action"]["question"]["question_id"] == "contexts":
            res = driver.reply("contexts", contexts)
            self.assertEqual(_arch_files(project), [])

        # Stage 0 must now ask the depth SELECTION before moving to Stage 1.
        self.assertEqual(res["state"], "STAGE0_AWAITING_CLARIFICATION")
        action = res["action"]
        self.assertEqual(action["action"], "ASK_USER")
        q = action["question"]
        self.assertEqual(q["type"], "SELECTION")
        self.assertEqual(q["question_id"], DEPTH_QUESTION_ID)
        self.assertEqual(q["prompt_intent"], DEPTH_PROMPT)
        self.assertEqual([o["option_id"] for o in q["options"]], list(LEVELS))
        self.assertFalse(q["allow_text"])
        self.assertFalse(q["select_many"])

        counts_by_level = {o["option_id"]: _parse_option_counts(o) for o in q["options"]}
        chosen_level = "minimal"
        expected_pages, expected_jobs = counts_by_level[chosen_level]
        self.assertGreater(expected_pages, 0)
        self.assertGreater(expected_jobs, 0)
        self.assertLess(counts_by_level["seed"][0], counts_by_level["portfolio"][0])

        # User view for the depth choice must contain zero internal names.
        for text in user_texts(res["user_view"]):
            self.assertEqual(forbidden(text), [], text)
        self.assertEqual(_arch_files(project), [])

        # Answer depth -> moves to Stage 1.
        after_depth = driver.call("architect_ask_user", request_id=q["request_id"], option_id=chosen_level)
        self.assertEqual(after_depth["state"], "STAGE1_HARVESTING")
        self.assertEqual(_arch_files(project), [])

        # Step through Stage 1 -> Stage 2 -> STAGE2_AWAITING_TREE_APPROVAL.
        current = driver.call("architect_run_step")
        for _ in range(20):
            self.assertEqual(_arch_files(project), [], f"no architecture/ file allowed before APPROVAL (state={current.get('state')})")
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(current.get("action") or {})
            current = driver.call("architect_run_step")

        self.assertEqual(current["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(_arch_files(project), [])

        preview = json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertEqual(preview["profile"], chosen_level)
        self.assertEqual(preview["node_count"], expected_pages)
        self.assertEqual(preview["totals"]["pages"], expected_pages)
        self.assertEqual(preview["totals"]["jobs"], expected_jobs)
        self.assertGreater(preview["totals"]["waves"], 0)

        view = current["user_view"]
        plan_totals = view["plan"]["totals"]
        self.assertEqual(plan_totals["pages"], expected_pages)
        self.assertEqual(plan_totals["jobs"], expected_jobs)
        self.assertEqual(plan_totals["waves"], preview["totals"]["waves"])
        self.assertIn(f"{expected_pages} ", view["progress"])
        self.assertIn(f"{expected_jobs} ", view["progress"])
        self.assertIn(f"{preview['totals']['waves']} ", view["progress"])
        self.assertTrue(re.search(r"\bjobs?\b", view["progress"]))
        self.assertTrue(re.search(r"\bwaves?\b", view["progress"]))
        for text in user_texts(view):
            self.assertEqual(forbidden(text), [], text)

    def test_explicit_profile_skips_depth_request_on_mcp_and_cli(self) -> None:
        mcp_root = materialize("rest_backend", Path(self._tmp.name) / "mcp")
        cli_root = materialize("rest_backend", Path(self._tmp.name) / "cli")
        write_document_language("en", mcp_root)
        write_document_language("en", cli_root)
        contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))

        # MCP with explicit profile="seed"
        driver = HostDriver(mcp_root, workers=WORKERS, answers={"approve_tree": "approve", "contexts": contexts})
        mcp_res = driver.call("architect_run_start", goal="document this project", profile="seed")
        if (mcp_res.get("action") or {}).get("action") == "ASK_USER":
            self.assertEqual(mcp_res["action"]["question"]["question_id"], "contexts")
            mcp_res = driver.reply("contexts", contexts)
        self.assertEqual(mcp_res["state"], "STAGE1_HARVESTING")
        mcp_qids = {r["question_id"] for r in InteractionService(mcp_root)._views().values()}
        self.assertNotIn(DEPTH_QUESTION_ID, mcp_qids)

        # Step MCP run to approval and confirm seed profile was honoured.
        current = driver.call("architect_run_step")
        for _ in range(15):
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(current.get("action") or {})
            current = driver.call("architect_run_step")
        self.assertEqual(current["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        preview = json.loads((mcp_root / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        self.assertEqual(preview["profile"], "seed")

        # CLI with explicit --profile seed
        code, cli_res = cli_json("--workspace", str(cli_root), "start", "--harness", "dsh", "--goal", "document this project", "--profile", "seed")
        self.assertEqual(code, 0)
        if (cli_res.get("action") or {}).get("action") == "ASK_USER":
            self.assertEqual(cli_res["action"]["question"]["question_id"], "contexts")
            code, cli_res = cli_json(
                "--workspace", str(cli_root), *cli_answer_arguments(open_request(cli_root, "contexts"), contexts)
            )
            self.assertEqual(code, 0)
        self.assertEqual(cli_res["state"], "STAGE1_HARVESTING")
        cli_qids = {r["question_id"] for r in InteractionService(cli_root)._views().values()}
        self.assertNotIn(DEPTH_QUESTION_ID, cli_qids)

    def test_no_file_under_architecture_before_approval(self) -> None:
        project = materialize("documents_only_brief", Path(self._tmp.name) / "docs_only")
        contexts = scripted_contexts(next(p for p in load_corpus() if p.id == "documents_only_brief"))
        driver = HostDriver(
            project,
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": contexts, DEPTH_QUESTION_ID: "standard"},
        )
        res = driver.call("architect_run_start", goal="document this project")
        seen_depth = False
        for _ in range(25):
            self.assertEqual(_arch_files(project), [], f"file appeared under architecture/ before APPROVAL in {res.get('state')}")
            action = res.get("action") or {}
            if action.get("action") == "ASK_USER" and (action.get("question") or {}).get("question_id") == DEPTH_QUESTION_ID:
                seen_depth = True
            if res.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(action)
            res = driver.call("architect_run_step")

        self.assertTrue(seen_depth, "depth SELECTION must have been asked when start omitted profile")
        self.assertEqual(res["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        self.assertEqual(_arch_files(project), [])

        # Approve and run Stage 3 -> only now may architecture/ receive files.
        driver.respond(res["action"])
        step3 = driver.call("architect_run_step")
        driver.respond(step3["action"])
        self.assertTrue(_arch_files(project), "pages should be written under architecture/ after APPROVAL + Stage 3")

    def test_depth_choice_asked_after_dp01_when_dp01_needs_human(self) -> None:
        project = corpus_materialize(
            next(p for p in load_corpus() if p.id == "data_pipeline"), Path(self._tmp.name) / "dp01_order"
        )
        write_document_language("en", project)
        driver = HostDriver(project, reviewer_rail=False)
        first = driver.call("architect_run_start", goal="document the service")
        self.assertEqual(first["state"], "STAGE0_AWAITING_CLARIFICATION")
        q1 = first["action"]["question"]
        self.assertEqual(q1["question_id"], "DP-01-CLARIFICATION")

        second = driver.call("architect_ask_user", request_id=q1["request_id"], option_id=q1["options"][0]["option_id"])
        if (
            second.get("state") == "STAGE0_AWAITING_CLARIFICATION"
            and ((second.get("action") or {}).get("question") or {}).get("question_id") == "DP-01-CLARIFICATION"
        ):
            q1_leaf = second["action"]["question"]
            second = driver.call(
                "architect_ask_user",
                request_id=q1_leaf["request_id"],
                option_id=q1_leaf["options"][0]["option_id"],
            )
        self.assertEqual(second["state"], "STAGE0_AWAITING_CLARIFICATION")
        q2 = second["action"]["question"]
        self.assertEqual(q2["question_id"], "contexts")

        third = driver.call("architect_ask_user", request_id=q2["request_id"], text="ingestion, warehouse")
        self.assertEqual(third["state"], "STAGE0_AWAITING_CLARIFICATION")
        q3 = third["action"]["question"]
        self.assertEqual(q3["question_id"], DEPTH_QUESTION_ID)
        self.assertEqual(q3["type"], "SELECTION")
        self.assertEqual(q3["prompt_intent"], DEPTH_PROMPT)
        self.assertEqual([o["option_id"] for o in q3["options"]], list(LEVELS))
        for opt in q3["options"]:
            pages, jobs = _parse_option_counts(opt)
            self.assertGreater(pages, 0)
            self.assertGreater(jobs, 0)

        fourth = driver.call("architect_ask_user", request_id=q3["request_id"], option_id="minimal")
        self.assertEqual(fourth["state"], "STAGE1_HARVESTING")
        self.assertEqual(_arch_files(project), [])

    def test_waves_parity_for_explicit_claude_harness_per_job(self) -> None:
        project = materialize("rest_backend", Path(self._tmp.name) / "claude_per_job")
        write_document_language("en", project)
        self.assertFalse((project / ".claude").exists())
        contexts_str = scripted_contexts(next(p for p in load_corpus() if p.id == "rest_backend"))
        contexts = [c.strip() for c in contexts_str.split(",") if c.strip()]
        driver = HostDriver(
            project,
            host_shape="per_job",
            workers=WORKERS,
            answers={"approve_tree": "approve", "contexts": contexts_str},
        )
        self.assertEqual(driver.server.active_harness_id, "claude")

        res = driver.call("architect_run_start", goal="document this project")
        if (res.get("action") or {}).get("action") == "ASK_USER" and res["action"]["question"]["question_id"] == "contexts":
            res = driver.reply("contexts", contexts_str)

        self.assertEqual(res["state"], "STAGE0_AWAITING_CLARIFICATION")
        q = res["action"]["question"]
        self.assertEqual(q["question_id"], DEPTH_QUESTION_ID)

        passport = json.loads((project / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        dry_all = dry_solve_all_levels(
            project,
            passport=passport,
            contexts=contexts,
            contracts_repo=driver.server.contracts_repo,
            frame_catalog=driver.server.frame_catalog,
            harness_id=driver.server.active_harness_id,
        )
        chosen_level = "standard"
        dry = dry_all[chosen_level]
        self.assertGreater(dry["jobs"], 4)
        self.assertLess(dry["waves"], dry["jobs"])

        after_depth = driver.call("architect_ask_user", request_id=q["request_id"], option_id=chosen_level)
        self.assertEqual(after_depth["state"], "STAGE1_HARVESTING")

        current = driver.call("architect_run_step")
        for _ in range(20):
            self.assertEqual(_arch_files(project), [])
            if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                break
            driver.respond(current.get("action") or {})
            current = driver.call("architect_run_step")

        self.assertEqual(current["state"], "STAGE2_AWAITING_TREE_APPROVAL")
        preview = json.loads((project / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
        user_view = current["user_view"]
        standalone_view = build_user_view(project, driver.server.plugin_root)

        # Approve and execute Stage 3 batch preparation to compare real Stage 3 waves.
        driver.respond(current["action"])
        driver.call("architect_run_step")
        wave_files = sorted((project / ".aaf" / "waves").glob("*.json"))
        stage3_waves = sum(1 for p in wave_files if json.loads(p.read_text(encoding="utf-8")).get("pages"))

        self.assertEqual(dry["waves"], preview["totals"]["waves"])
        self.assertEqual(dry["waves"], user_view["plan"]["totals"]["waves"])
        self.assertEqual(dry["waves"], standalone_view["plan"]["totals"]["waves"])
        self.assertEqual(dry["waves"], stage3_waves)
        self.assertIn(f"{stage3_waves} ", user_view["progress"])


VIETNAMESE_BRIEF = """# Dịch vụ Đơn hàng (Orders)

## Yêu cầu chức năng
- FR-001: Hệ thống đơn hàng phải tiếp nhận đơn hàng mới và trả về mã đơn hàng duy nhất.
- FR-002: Người vận hành phải tra cứu được trạng thái đơn hàng theo mã định danh.

## Yêu cầu phi chức năng
- NFR-001: Thời gian phản hồi p95 dưới 200 ms cho yêu cầu tạo đơn hàng.
- NFR-002: Mọi thay đổi trạng thái đơn hàng phải được ghi nhật ký kiểm toán.

## Giao diện API

```yaml
openapi: 3.0.0
info: {title: Dich vu Don hang, version: 1.0.0}
paths:
  /orders:
    post: {summary: Tao don hang moi}
    get: {summary: Danh sach don hang}
```

## Dữ liệu

```sql
CREATE TABLE orders (id int, customer text);
```
"""

_VI_TERMS = (
    "luồng", "trạng", "định", "phân", "kiểm", "xác", "đồng", "phiên",
    "hàng", "bảo", "truy", "chốt", "nhật", "biên", "lõi", "cổng",
    "kênh", "kho", "mạch", "khóa", "bản", "khung", "trạm", "tuyến",
    "cụm", "dòng", "tầng", "nhánh", "vòng", "chuỗi", "điểm", "mốc",
)


def _vi_prose(path: str, heading: str, lang: str, clause_id: str) -> str:
    digest = hashlib.sha256(f"{lang}:{path}:{heading}".encode("utf-8")).digest()
    words = [_VI_TERMS[(b + idx * 7) % len(_VI_TERMS)] for idx, b in enumerate(digest[:10])]
    tag_a = "".join(chr(97 + b % 26) for b in digest[10:16])
    tag_b = "".join(chr(97 + b % 26) for b in digest[16:22])
    if lang == "vi":
        return (
            f"Thành phần {tag_a} điều phối {words[0]} {words[1]} qua {words[2]} {words[3]} cho {path}. "
            f"Chính sách {tag_b} bảo đảm {words[4]} {words[5]}, {words[6]} {words[7]} và {words[8]} {words[9]} ({clause_id})."
        )
    return (
        f"Component {tag_a} governs {lang} transitions across {tag_b} boundaries for {path} under {heading} ({clause_id})."
    )


def _language_aware_author(
    seen_job_languages: list[str],
    resolver: AssetResolver,
) -> Any:
    def _worker(action: Mapping[str, Any], project: Path) -> WorkerResult:
        job_id = str(action.get("job_id") or "")
        safe_name = job_id.replace(":", "_").replace("/", "_").replace("\\", "_")
        job_file = layout_for(project).path("job_file", name=safe_name)
        job_doc = json.loads(job_file.read_text(encoding="utf-8"))
        doc_lang = str(job_doc.get("document_language") or "")
        seen_job_languages.append(doc_lang)

        job_input = action["details"]["input"]
        ledger = json.loads((project / job_input["ledger"]).read_text(encoding="utf-8"))
        preview = json.loads((project / job_input["tree_preview"]).read_text(encoding="utf-8"))
        nodes_by_path = {str(n["path"]): n for n in preview.get("nodes") or [] if isinstance(n, Mapping)}
        clauses = ledger["normative_clauses"]
        first_cid = str(clauses[0]["clause_id"]) if clauses else "orders"
        evidence = "\n".join(f"- {c['clause_id']}: {c['summary']}" for c in clauses)

        pages: dict[str, str] = {}
        for index, rel_path in enumerate(job_input["pages"]):
            node = nodes_by_path.get(rel_path) or {}
            tmpl_headings = resolver.headings_for_slot(
                {"path": rel_path, "page_class": node.get("page_class"), "template": node.get("template")}
            )
            spine = [f"{n}. {title}" for n, title in enumerate(SECTIONS, 1)]
            headings = list(tmpl_headings) + [h for h in spine if h not in tmpl_headings]
            sections = [f"## {h}\n\n{_vi_prose(rel_path, h, doc_lang, first_cid)}\n" for h in headings]
            title = f"Tài liệu {index}: {rel_path}" if doc_lang == "vi" else f"Page {index}: {rel_path}"
            pages[rel_path] = f"# {title}\n\n" + "\n".join(sections) + f"\n### Evidence\n\n{evidence}\n"
        return WorkerResult(
            pages=pages,
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": sorted(pages)},
        )

    return _worker


class DocumentLanguageJourneyTests(unittest.TestCase):
    """End-to-end verification of P06-40 AC1-AC4 through public MCP and CLI surfaces."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.resolver = AssetResolver(ROOT, plugin_root=ROOT)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-gj-lang-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()

    def _make_vietnamese_project(self, name: str) -> Path:
        root = self.base / name
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "orders.md").write_text(VIETNAMESE_BRIEF, encoding="utf-8")
        return root

    def _run_cli(self, workspace: Path, *argv: str) -> tuple[int, dict[str, Any]]:
        out, err = io.StringIO(), io.StringIO()
        env = {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home), "DSH_SESSION_ID": "aaf-test-session"}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli_main(["--workspace", str(workspace), *argv])
        return code, json.loads(out.getvalue())

    def test_vietnamese_journey_asks_once_not_on_second_run_and_writes_vi_report(self) -> None:
        project = self._make_vietnamese_project("vietnamese-orders")
        asked_qids: list[str] = []
        seen_job_langs: list[str] = []

        def _record_and_answer(value: str) -> Any:
            def _fn(q: Mapping[str, Any]) -> str:
                asked_qids.append(str(q.get("question_id") or ""))
                return value

            return _fn

        workers = {
            "decide": verdict_worker(),
            "audit": audit_worker(),
            "wave": _language_aware_author(seen_job_langs, self.resolver),
            "review": critic_worker(),
        }
        answers = {
            "contexts": _record_and_answer("orders"),
            DEPTH_QUESTION_ID: _record_and_answer("minimal"),
            "document_language": _record_and_answer("vi"),
            "approve_tree": _record_and_answer("approve"),
        }

        with mock.patch.dict(os.environ, {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            driver = HostDriver(project, workers=workers, answers=answers)
            steps = driver.drive(
                goal="tài liệu kiến trúc cho dịch vụ đơn hàng",
                profile=None,
                max_steps=35,
                stop_states=("STAGE4_VERIFICATION_AND_JEV",),
            )
            self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
            finalized = finalize_after_critic(driver)

        # AC1: both depth and document_language asked once on run 1; language stored in workspace config.
        self.assertEqual(asked_qids.count(DEPTH_QUESTION_ID), 1, asked_qids)
        self.assertEqual(asked_qids.count("document_language"), 1, asked_qids)
        cfg = json.loads((project / ".aaf" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["document_language"], "vi")

        # Worker job file carried document_language="vi".
        self.assertTrue(seen_job_langs)
        self.assertTrue(all(lang == "vi" for lang in seen_job_langs), seen_job_langs)

        # AC3: every authored page keeps template headings byte-equal while writing Vietnamese prose + IDs.
        preview = json.loads(layout_for(project).path("tree_preview").read_text(encoding="utf-8"))
        for node in preview.get("nodes") or []:
            rel = str(node.get("path") or "")
            page_file = project / rel
            if not page_file.is_file():
                continue
            body = page_file.read_text(encoding="utf-8")
            self.assertIn("Thành phần", body)
            self.assertIn("FR-0001", body)
            tmpl_headings = self.resolver.headings_for_slot(
                {"path": rel, "page_class": node.get("page_class"), "template": node.get("template")}
            )
            if tmpl_headings:
                check_page_structure(
                    rel,
                    body,
                    slot={"path": rel, "page_class": node.get("page_class"), "template": node.get("template")},
                    asset_resolver=self.resolver,
                    byte_equal=True,
                )

        # AC4: finalized RUN-REPORT.md uses Vietnamese headings.
        self.assertEqual(finalized["status"], "FINALIZED")
        self.assertEqual(finalized["state"], "FINALIZED_DONE")
        report_text = (project / RUN_REPORT_REL).read_text(encoding="utf-8")
        self.assertIn(f"# {HEADINGS['vi']['title']} —", report_text)
        for sec_no, heading in HEADINGS["vi"]["sections"].items():
            if sec_no == 4:
                self.assertIn(f"## 4. {heading} (", report_text)
            else:
                self.assertIn(f"## {sec_no}. {heading}", report_text)
        self.assertIn("tài liệu bằng Tiếng Việt", report_text)

        # AC2: a second run in the same workspace (with only workspace config kept) does NOT ask document_language.
        second_project = self._make_vietnamese_project("vietnamese-second-run")
        (second_project / ".aaf").mkdir(parents=True, exist_ok=True)
        (second_project / ".aaf" / "config.json").write_text(
            (project / ".aaf" / "config.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
        run2_asked: list[str] = []
        run2_answers = {
            "contexts": lambda q: (run2_asked.append(str(q["question_id"])), "orders")[1],
            "document_language": lambda _q: self.fail("document_language must not be asked on the second run"),
            "approve_tree": lambda q: (run2_asked.append(str(q["question_id"])), "approve")[1],
        }
        with mock.patch.dict(os.environ, {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            driver2 = HostDriver(second_project, workers=workers, answers=run2_answers)
            steps2 = driver2.drive(
                goal="tài liệu kiến trúc lần 2",
                profile="minimal",
                max_steps=35,
                stop_states=("STAGE4_VERIFICATION_AND_JEV",),
            )
            self.assertEqual(steps2[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        self.assertNotIn("document_language", run2_asked)

    def test_preconfigured_via_cli_never_asks_and_other_selection_prompts_clarification(self) -> None:
        # Leg A: CLI `config set document-language vi` before run -> never asks document_language.
        ws_cli = self._make_vietnamese_project("cli-preconfigured")
        code, doc = self._run_cli(ws_cli, "config", "set", "document-language", "vi")
        self.assertEqual(code, 0, doc)

        seen_langs_cli: list[str] = []
        workers_cli = {
            "decide": verdict_worker(),
            "audit": audit_worker(),
            "wave": _language_aware_author(seen_langs_cli, self.resolver),
            "review": critic_worker(),
        }
        with mock.patch.dict(os.environ, {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            driver_cli = HostDriver(
                ws_cli,
                workers=workers_cli,
                answers={
                    "contexts": "orders",
                    "document_language": lambda _q: self.fail("document_language must not be asked when configured"),
                    "approve_tree": "approve",
                },
            )
            steps = driver_cli.drive(
                goal="document orders service",
                profile="minimal",
                max_steps=35,
                stop_states=("STAGE4_VERIFICATION_AND_JEV",),
            )
            self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
            finalize_after_critic(driver_cli)
        self.assertEqual(seen_langs_cli, ["vi"])
        self.assertIn("## 1. Kết quả", (ws_cli / RUN_REPORT_REL).read_text(encoding="utf-8"))

        # Leg B: Selecting "other" triggers CLARIFICATION -> entering "ja" persists "ja" and uses EN report headings.
        ws_other = self._make_vietnamese_project("other-language")
        asked_other: list[tuple[str, str]] = []
        seen_langs_other: list[str] = []

        def _cap(val: str) -> Any:
            def _fn(q: Mapping[str, Any]) -> str:
                asked_other.append((str(q["question_id"]), str(q["type"])))
                return val

            return _fn

        workers_other = {
            "decide": verdict_worker(),
            "audit": audit_worker(),
            "wave": _language_aware_author(seen_langs_other, self.resolver),
            "review": critic_worker(),
        }
        with mock.patch.dict(os.environ, {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}):
            driver_other = HostDriver(
                ws_other,
                workers=workers_other,
                answers={
                    "contexts": _cap("orders"),
                    "document_language": _cap("other"),
                    "document_language_custom": _cap("ja"),
                    "approve_tree": _cap("approve"),
                },
            )
            steps_o = driver_other.drive(
                goal="document orders service",
                profile="minimal",
                max_steps=35,
                stop_states=("STAGE4_VERIFICATION_AND_JEV",),
            )
            self.assertEqual(steps_o[-1].state, "STAGE4_VERIFICATION_AND_JEV")
            finalize_after_critic(driver_other)

        self.assertIn(("document_language", "SELECTION"), asked_other)
        self.assertIn(("document_language_custom", "CLARIFICATION"), asked_other)
        self.assertEqual(json.loads((ws_other / ".aaf" / "config.json").read_text(encoding="utf-8"))["document_language"], "ja")
        self.assertEqual(seen_langs_other, ["ja"])
        report_ja = (ws_other / RUN_REPORT_REL).read_text(encoding="utf-8")
        self.assertIn("## 1. Result", report_ja)
        self.assertIn("documents in ja", report_ja)

    def test_vietnamese_brief_fixture_gj_lang_01_full_journey(self) -> None:
        fixture = ROOT / "tests" / "fixtures" / "projects" / "vietnamese_brief"
        project = self.base / "vietnamese-brief-fixture"
        shutil.copytree(fixture, project)
        asked_qids: list[str] = []
        depth_counts: dict[str, tuple[int, int]] = {}
        seen_job_langs: list[str] = []

        def _answer_depth(q: Mapping[str, Any]) -> str:
            asked_qids.append(str(q.get("question_id") or ""))
            depth_counts.update({str(o["option_id"]): _parse_option_counts(o) for o in q.get("options") or ()})
            return "minimal"

        def _record(value: str) -> Any:
            return lambda q: (asked_qids.append(str(q.get("question_id") or "")), value)[1]

        workers = {"decide": verdict_worker(), "audit": audit_worker(), "review": critic_worker(),
                   "wave": _language_aware_author(seen_job_langs, self.resolver)}
        answers = {"contexts": _record("booking, requirements, glossary"), DEPTH_QUESTION_ID: _answer_depth,
                   "document_language": _record("vi"), "approve_tree": _record("approve")}
        env = {**CLEAN_ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}
        with mock.patch.dict(os.environ, env):
            driver = HostDriver(project, workers=workers, answers=answers)
            steps = driver.drive(goal="tài liệu kiến trúc cho hệ thống đặt lịch phòng khám",
                                 profile=None, max_steps=35, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
            self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
            finalized = finalize_after_critic(driver)
        self.assertEqual((finalized["status"], finalized["state"]), ("FINALIZED", "FINALIZED_DONE"))
        self.assertEqual(asked_qids.count(DEPTH_QUESTION_ID), 1, asked_qids)
        self.assertEqual(asked_qids.count("document_language"), 1, asked_qids)
        self.assertTrue(seen_job_langs and all(lang == "vi" for lang in seen_job_langs))
        preview = json.loads(layout_for(project).path("tree_preview").read_text(encoding="utf-8"))
        self.assertEqual(depth_counts["minimal"], (preview["totals"]["pages"], preview["totals"]["jobs"]))
        checked_pages = 0
        for node in preview.get("nodes") or []:
            rel = str(node.get("path") or "")
            if not (project / rel).is_file():
                continue
            body = (project / rel).read_text(encoding="utf-8")
            self.assertIn("Thành phần", body)
            self.assertIn("FR-0001", body)
            slot = {"path": rel, "page_class": node.get("page_class"), "template": node.get("template")}
            if self.resolver.headings_for_slot(slot):
                check_page_structure(rel, body, slot=slot, asset_resolver=self.resolver, byte_equal=True)
                checked_pages += 1
        self.assertGreater(checked_pages, 0)
        ledger = json.loads(layout_for(project).path("canonical_ledger").read_text(encoding="utf-8"))
        anchored_by_file: dict[str, list[dict[str, Any]]] = {}
        for clause in ledger["normative_clauses"]:
            summary = str(clause["summary"])
            self.assertFalse(any(bad in summary for bad in ("\ufffd", "\x00", "\r")), summary)
            for anchor in clause.get("anchors") or ():
                self.assertTrue(anchor_rehashes(project, anchor), anchor)
                anchored_by_file.setdefault(str(anchor["file"]), []).append({"clause": clause, "anchor": anchor})
        self.assertIn("docs/requirements-utf16.md", anchored_by_file)
        self.assertIn("docs/glossary-crlf.md", anchored_by_file)
        self.assertTrue(any(e["anchor"]["line_start"] == 3 and "khung giờ trống của bác sĩ" in str(e["clause"]["summary"])
                            for e in anchored_by_file["docs/requirements-utf16.md"]))
        self.assertTrue(any(e["anchor"]["line_start"] == 8 and "Mã lịch hẹn MUST duy nhất" in str(e["clause"]["summary"])
                            for e in anchored_by_file["docs/glossary-crlf.md"]))
        report_vi = (project / RUN_REPORT_REL).read_text(encoding="utf-8")
        self.assertIn("## 1. Kết quả", report_vi)
        self.assertIn("## 7. Nguồn", report_vi)
        self.assertIn("- `docs/legacy-notes.txt` — encoding not supported; save it as UTF-8", report_vi)
        second = self.base / "vietnamese-brief-second"
        shutil.copytree(fixture, second)
        (second / ".aaf").mkdir(parents=True, exist_ok=True)
        shutil.copy2(project / ".aaf" / "config.json", second / ".aaf" / "config.json")
        run2_asked: list[str] = []
        run2_answers = {"contexts": _record("booking, requirements, glossary"),
                        "document_language": lambda _q: self.fail("document_language must not be asked on second run"),
                        "approve_tree": _record("approve")}
        with mock.patch.dict(os.environ, env):
            steps2 = HostDriver(second, workers=workers, answers=run2_answers).drive(
                goal="tài liệu kiến trúc lần 2", profile="minimal", max_steps=35, stop_states=("STAGE1_HARVESTING",))
            self.assertEqual(steps2[-1].state, "STAGE1_HARVESTING")
        self.assertNotIn("document_language", run2_asked)


if __name__ == "__main__":
    unittest.main()
