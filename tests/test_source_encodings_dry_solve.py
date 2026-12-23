"""Round 2 tests for UTF-16/encoding support in Stage 2 dry-solve, Stage 0 variants, and E2E evidence quotes."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.document_language import write_document_language
from architect_framework.application.stages.stage0_clarification import DEPTH_QUESTION_ID
from architect_framework.application.stages.stage0_probe import Stage0ProbeService
from architect_framework.application.stages.stage0_variants import extract_variants
from architect_framework.application.stages.stage2_dry_solve import (
    _in_memory_ledger_modules,
    dry_solve_all_levels,
)
from tests.e2e.host_driver import HostDriver
from tests.e2e.test_decision_ladder_flow import evidence_quotes
from tests.e2e.test_gj1_fresh_project_to_finalized import WORKERS

_COUNTS_RE = re.compile(r"(\d+)\s+pages?,\s+(\d+)\s+jobs?")


def _utf16_le(text: str) -> bytes:
    return b"\xff\xfe" + text.encode("utf-16-le")


def _utf16_be(text: str) -> bytes:
    return b"\xfe\xff" + text.encode("utf-16-be")


def _parse_option_counts(option: dict[str, Any]) -> tuple[int, int]:
    match = _COUNTS_RE.search(str(option.get("detail") or ""))
    if not match:
        raise AssertionError(f"depth option detail missing counts: {option!r}")
    return int(match.group(1)), int(match.group(2))


def _step_to_depth_question(driver: HostDriver) -> dict[str, Any]:
    res = driver.call("architect_run_start", goal="document orders service")
    for _ in range(15):
        action = res.get("action") or {}
        if action.get("action") == "ASK_USER" and (action.get("question") or {}).get("question_id") == DEPTH_QUESTION_ID:
            return action["question"]
        driver.respond(action)
        res = driver.call("architect_run_step")
    raise AssertionError(f"never reached depth SELECTION: last={res!r}")


class TestSourceEncodingsDrySolveAndVariants(unittest.TestCase):
    """F1, F2, F3: UTF-16 LE/BE BOM decoding in dry-solve, variant extraction, and evidence quotes."""

    def test_dry_solve_matches_live_stage2_on_utf16_structural_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ws = root / "utf16_ws"
            ws_brief = root / "brief_only_ws"
            for proj in (ws, ws_brief):
                (proj / "docs").mkdir(parents=True)
                (proj / "docs" / "brief.md").write_text(
                    "# Orders Service\n\n- FR-001: The orders service MUST accept customer orders.\n",
                    encoding="utf-8",
                )
                write_document_language("en", proj)

            (ws / "db").mkdir(parents=True)
            (ws / "db" / "schema.sql").write_bytes(
                _utf16_le("CREATE TABLE orders (\n    id INT PRIMARY KEY,\n    customer_id TEXT NOT NULL\n);\n")
            )
            (ws / "docs" / "openapi.yaml").write_bytes(
                _utf16_le(
                    "openapi: 3.0.0\n"
                    "info:\n"
                    "  title: Orders API\n"
                    "  version: 2.0.0\n"
                    "paths:\n"
                    "  /v2/orders:\n"
                    "    get:\n"
                    "      summary: List orders\n"
                )
            )

            driver = HostDriver(ws, workers=WORKERS, answers={"contexts": "orders", "approve_tree": "approve"})
            q = _step_to_depth_question(driver)
            depth_counts = {str(opt["option_id"]): _parse_option_counts(opt) for opt in q["options"]}

            passport = json.loads((ws / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
            Stage0ProbeService(ws_brief, contracts_repo=driver.server.contracts_repo).refresh_inventory()
            dry_brief = dry_solve_all_levels(
                ws_brief,
                passport=passport,
                contexts=["orders"],
                contracts_repo=driver.server.contracts_repo,
                frame_catalog=driver.server.frame_catalog,
                harness_id=driver.server.active_harness_id,
                levels=("standard",),
            )
            modules = _in_memory_ledger_modules(ws, driver.server.contracts_repo, ["orders"])
            self.assertIn("orders", modules)
            self.assertIn("orders", modules["orders"]["tables"])
            self.assertIn("persistence_requirement", modules["orders"]["evidence_tokens"])
            self.assertIn("inbound_port", modules["orders"]["evidence_tokens"])

            dry_utf16 = dry_solve_all_levels(
                ws,
                passport=passport,
                contexts=["orders"],
                contracts_repo=driver.server.contracts_repo,
                frame_catalog=driver.server.frame_catalog,
                harness_id=driver.server.active_harness_id,
            )
            self.assertGreater(dry_utf16["standard"]["pages"], dry_brief["standard"]["pages"])

            after_depth = driver.call("architect_ask_user", request_id=q["request_id"], option_id="standard")
            self.assertEqual(after_depth["state"], "STAGE1_HARVESTING")
            current = driver.call("architect_run_step")
            for _ in range(15):
                if current.get("state") == "STAGE2_AWAITING_TREE_APPROVAL":
                    break
                driver.respond(current.get("action") or {})
                current = driver.call("architect_run_step")
            self.assertEqual(current["state"], "STAGE2_AWAITING_TREE_APPROVAL")

            preview = json.loads((ws / ".aaf" / "tree-preview.json").read_text(encoding="utf-8"))
            self.assertEqual(depth_counts["standard"], (preview["totals"]["pages"], preview["totals"]["jobs"]))
            self.assertEqual(dry_utf16["standard"]["pages"], preview["totals"]["pages"])
            self.assertEqual(dry_utf16["standard"]["jobs"], preview["totals"]["jobs"])
            self.assertEqual(dry_utf16["standard"]["waves"], preview["totals"]["waves"])

            planner = driver.server.stage_execution.stage2_planner()
            run_id = driver.server.fsm.ensure_run_id()
            for level in ("seed", "standard"):
                data = planner.plan_tree(
                    run_id=run_id,
                    passport=passport,
                    candidate_contexts=["orders"],
                    profile=level,
                ).to_dict()
                self.assertEqual(dry_utf16[level]["pages"], data["totals"]["pages"], level)
                self.assertEqual(dry_utf16[level]["jobs"], data["totals"]["jobs"], level)
                self.assertEqual(dry_utf16[level]["waves"], data["totals"]["waves"], level)

    def test_extract_variants_reads_utf16_le_be_bom_and_skips_unreadable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "docs").mkdir()
            (ws / "src").mkdir()
            (ws / "docs" / "openapi.yaml").write_bytes(
                _utf16_le("openapi: 3.0.0\r\ninfo:\r\n  version: 2.1.0\r\npaths:\r\n  /orders:\r\n    get: {}\r\n")
            )
            (ws / "src" / "routes.py").write_bytes(
                _utf16_be('ROUTE_V3 = "/v3/orders"\r\n')
            )
            (ws / "config.staging.yaml").write_bytes(_utf16_le("env: staging\r\n"))
            (ws / "docs" / "bad-openapi.yaml").write_bytes(b"\x80\x81openapi\nversion: 9.0.0\npaths:\n  /v9/bad: {}\n")
            (ws / "src" / "bad_routes.py").write_bytes(b"\x00ROUTE = '/v8/bin'\n")

            ver = extract_variants(ws, "version")
            self.assertEqual(ver["values"], ["v2", "v3"])
            self.assertFalse(ver["assumption"])
            v2_anchor = ver["evidence"]["v2"][0]
            self.assertEqual(v2_anchor["file"], "docs/openapi.yaml")
            self.assertEqual(v2_anchor["line_start"], 3)
            self.assertEqual(v2_anchor["sha256"], hashlib.sha256(b"  version: 2.1.0").hexdigest())
            v3_anchor = ver["evidence"]["v3"][0]
            self.assertEqual(v3_anchor["file"], "src/routes.py")
            self.assertEqual(v3_anchor["line_start"], 1)
            self.assertEqual(v3_anchor["sha256"], hashlib.sha256(b'ROUTE_V3 = "/v3/orders"').hexdigest())

            env = extract_variants(ws, "environment")
            self.assertEqual(env["values"], ["staging"])
            self.assertEqual(env["evidence"]["staging"][0]["sha256"], hashlib.sha256(b"env: staging").hexdigest())

    def test_evidence_quotes_reads_utf16_le_be_bom_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".aaf").mkdir()
            (ws / "db").mkdir()
            (ws / "docs").mkdir()
            (ws / "db" / "schema.sql").write_bytes(_utf16_le("CREATE TABLE orders (id INT);\r\n"))
            (ws / "docs" / "openapi.yaml").write_bytes(_utf16_be("openapi: 3.0.0\r\ninfo:\r\n  title: Orders\r\n"))
            facts_path = ws / ".aaf" / "source-facts.json"
            facts_path.write_text(
                json.dumps(
                    {
                        "facts": [
                            {"kind": "goal", "value": "document orders"},
                            {"kind": "file_role", "path": "db/schema.sql", "value": "sql_schema"},
                            {"kind": "file_role", "path": "docs/openapi.yaml", "value": "openapi_spec"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            quotes = evidence_quotes(ws, {"facts": ".aaf/source-facts.json"})
            self.assertEqual(
                quotes,
                [
                    {"doc_path": "goal", "quote": "document orders"},
                    {"doc_path": "db/schema.sql", "quote": "CREATE TABLE orders (id INT);"},
                    {"doc_path": "docs/openapi.yaml", "quote": "openapi: 3.0.0"},
                ],
            )
