"""Stage 3 page validation at commit via architect_job_complete (SPEC_09 S09.5/S09.6, P07-10)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from architect_framework.application import ports as app_ports
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import ensure_aaf_dir
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from tests.lease_test_support import complete_with_lease

REPO_ROOT = Path(__file__).resolve().parent.parent


def _render_sections(headings: list[str], *, adr_fence: bool = False) -> str:
    blocks: list[str] = []
    for h in headings:
        if adr_fence and (h.strip() == "3. Executable Boilerplate" or "{#decisions}" in h):
            blocks.append(f"## {h}\n\n```markdown\n# Status: Accepted\nDecision: Use standard page validation.\n```")
        else:
            blocks.append(f"## {h}\nDetailed architectural content for {h}.")
    return "\n\n".join(blocks)


class PageValidationAtCommitTests(unittest.TestCase):
    def _make_server(self, ws: Path) -> tuple[ArchitectMcpServer, AssetResolver, FrameCatalog]:
        ensure_aaf_dir(ws)
        fc = FrameCatalog(ws, plugin_root=REPO_ROOT)
        ar = AssetResolver(ws, plugin_root=REPO_ROOT)
        prev = app_ports.bind_ports(frame_catalog=fc, asset_resolver=ar)
        self.addCleanup(lambda: app_ports.bind_ports(**{k: v for k, v in prev.items() if v is not None}))
        server = ArchitectMcpServer(str(ws))
        server.set_role("leader")
        return server, ar, fc

    def test_valid_page_and_missing_section_and_out_of_order_via_job_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            server, ar, fc = self._make_server(ws)
            wave = Stage3WaveAuthoringService(ws, lease_mgr=server.lease_manager, frame_catalog=fc, asset_resolver=ar)
            node = {
                "path": "architecture/01-global-strategy/00-context/glossary.md",
                "owner_skill": "system-architect-agent",
                "page_class": "glossary",
                "source": "skeleton",
            }
            j_missing = wave.prepare_wave(run_id="run-pv", wave_id="W0", nodes=[node])[0]
            headings = list(ar.headings_for_slot({"page_class": "glossary", "template": j_missing.template_identity}))
            self.assertGreater(len(headings), 2)

            # 1. Missing required section -> refused with ERR-PAGE-STRUCTURE, rule="missing_section", zero disk write.
            missing_text = "# Glossary\n\n" + _render_sections(headings[1:])
            with self.assertRaises(PipelineError) as caught_missing:
                server.architect_job_complete(
                    job_id=j_missing.job_id,
                    agent_id=j_missing.agent_id,
                    pages={j_missing.target_path: missing_text},
                    payload={"status": "AUTHORED"},
                    lease_token=asdict(j_missing.lease_ticket),
                )
            self.assertIn(caught_missing.exception.code, ("ERR-PAGE-STRUCTURE", "ERR-JOB-RESULT-REJECTED"))
            rule_m = caught_missing.exception.details.get("rule") or caught_missing.exception.details["problems"][0]["rule"]
            self.assertEqual(rule_m, "missing_section")
            self.assertFalse((ws / j_missing.target_path).exists())

            # 2. Out-of-order sections -> refused with rule="section_order".
            j_order = wave.prepare_wave(run_id="run-pv", wave_id="W1", nodes=[node])[0]
            swapped = [headings[1], headings[0], *headings[2:]]
            with self.assertRaises(PipelineError) as caught_order:
                server.architect_job_complete(
                    job_id=j_order.job_id,
                    agent_id=j_order.agent_id,
                    pages={j_order.target_path: "# Glossary\n\n" + _render_sections(swapped)},
                    payload={"status": "AUTHORED"},
                    lease_token=asdict(j_order.lease_ticket),
                )
            self.assertIn(caught_order.exception.code, ("ERR-PAGE-STRUCTURE", "ERR-JOB-RESULT-REJECTED"))
            rule_o = caught_order.exception.details.get("rule") or caught_order.exception.details["problems"][0]["rule"]
            self.assertEqual(rule_o, "section_order")
            self.assertFalse((ws / j_order.target_path).exists())

            # 3. Valid overview page succeeds and commits cleanly.
            j_ok = wave.prepare_wave(run_id="run-pv", wave_id="W2", nodes=[node])[0]
            ok_text = "# Glossary\n\n" + _render_sections(headings)
            res = server.architect_job_complete(
                job_id=j_ok.job_id,
                agent_id=j_ok.agent_id,
                pages={j_ok.target_path: ok_text},
                payload={"status": "AUTHORED"},
                lease_token=asdict(j_ok.lease_ticket),
            )
            self.assertEqual(res["status"], "ACCEPTED")
            self.assertTrue((ws / j_ok.target_path).is_file())

    def test_unknown_page_class_refused_via_job_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            server, _, _ = self._make_server(ws)
            page = "architecture/custom.md"
            bad_content = "---\npage_class: totally_unknown_class\n---\n# Custom\n\n## Summary\nHello.\n"
            with self.assertRaises(PipelineError) as caught:
                complete_with_lease(
                    server,
                    job_id="wave--W0--job-00",
                    agent_id="worker",
                    pages={page: bad_content},
                    payload={"status": "AUTHORED"},
                )
            self.assertIn(caught.exception.code, ("ERR-PAGE-STRUCTURE", "ERR-JOB-RESULT-REJECTED"))
            rule_u = caught.exception.details.get("rule") or caught.exception.details["problems"][0]["rule"]
            self.assertEqual(rule_u, "unknown_page_class")
            self.assertFalse((ws / page).exists())

    def test_missing_provenance_frontmatter_refused_and_complete_provenance_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            server, ar, fc = self._make_server(ws)
            wave = Stage3WaveAuthoringService(ws, lease_mgr=server.lease_manager, frame_catalog=fc, asset_resolver=ar)
            node = {
                "path": "architecture/01-global-strategy/00-context/assumption-log.md",
                "owner_skill": "assumption-discovery",
                "page_class": "requirement",
            }
            headings = list(ar.headings_for_slot({"page_class": "requirement"}))

            # Missing provenance frontmatter fields (`produced_by`, `run`, `source_digest` from assumption-discovery/skill-contract.yml).
            j_no_prov = wave.prepare_wave(run_id="run-prov", wave_id="W0", nodes=[node])[0]
            no_prov_text = "---\nproduced_by: assumption-discovery\n---\n# Assumptions\n\n" + _render_sections(headings)
            with self.assertRaises(PipelineError) as caught:
                server.architect_job_complete(
                    job_id=j_no_prov.job_id,
                    agent_id=j_no_prov.agent_id,
                    pages={j_no_prov.target_path: no_prov_text},
                    payload={"status": "AUTHORED"},
                    lease_token=asdict(j_no_prov.lease_ticket),
                )
            self.assertIn(caught.exception.code, ("ERR-PAGE-STRUCTURE", "ERR-JOB-RESULT-REJECTED"))
            rule_p = caught.exception.details.get("rule") or caught.exception.details["problems"][0]["rule"]
            self.assertEqual(rule_p, "missing_provenance")
            self.assertFalse((ws / j_no_prov.target_path).exists())

            # Complete provenance frontmatter passes via architect_job_complete.
            j_ok = wave.prepare_wave(run_id="run-prov", wave_id="W1", nodes=[node])[0]
            ok_text = (
                "---\n"
                "generated: true\n"
                "primary_layer: content\n"
                "page_class: requirement\n"
                "produced_by: assumption-discovery\n"
                "run: run-prov\n"
                "source_digest: abcdef123456\n"
                "source_hashes: []\n"
                "last_reviewed: \"2026-12-14\"\n"
                "review_cycle_days: 90\n"
                "ssot_topic: assumption-discovery\n"
                "authority_role: canonical\n"
                "---\n"
                "# Assumptions\n\n" + _render_sections(headings)
            )
            res = server.architect_job_complete(
                job_id=j_ok.job_id,
                agent_id=j_ok.agent_id,
                pages={j_ok.target_path: ok_text},
                payload={"status": "AUTHORED"},
                lease_token=asdict(j_ok.lease_ticket),
            )
            self.assertEqual(res["status"], "ACCEPTED")
            self.assertTrue((ws / j_ok.target_path).is_file())

    def test_adr_page_validates_as_ordinary_page_with_no_adr_engine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            server, ar, fc = self._make_server(ws)
            wave = Stage3WaveAuthoringService(ws, lease_mgr=server.lease_manager, frame_catalog=fc, asset_resolver=ar)
            node = {
                "path": "architecture/01-global-strategy/07-governance/decisions/adr-markdown-document.md",
                "owner_skill": "adr-authoring",
                "page_class": "adr",
            }
            headings = list(ar.headings_for_slot({"page_class": "adr"}))

            # Missing form fence in ADR section 3 fails with ERR-PAGE-STRUCTURE.
            j_bad = wave.prepare_wave(run_id="run-adr", wave_id="W0", nodes=[node])[0]
            bad_adr = (
                "---\npage_class: adr\nproduced_by: adr-authoring\nrun: run-adr\nsource_digest: sha-1\n---\n"
                "# ADR-001\n\n" + _render_sections(headings, adr_fence=False)
            )
            with self.assertRaises(PipelineError) as caught_bad:
                server.architect_job_complete(
                    job_id=j_bad.job_id,
                    agent_id=j_bad.agent_id,
                    pages={j_bad.target_path: bad_adr},
                    payload={"status": "AUTHORED"},
                    lease_token=asdict(j_bad.lease_ticket),
                )
            self.assertIn(caught_bad.exception.code, ("ERR-PAGE-STRUCTURE", "ERR-JOB-RESULT-REJECTED"))
            rule_a = caught_bad.exception.details.get("rule") or caught_bad.exception.details["problems"][0]["rule"]
            self.assertIn(rule_a, ("missing_code_fence", "form_fence_mismatch"))

            # Valid ADR page passes end-to-end as an ordinary page.
            j_ok = wave.prepare_wave(run_id="run-adr", wave_id="W1", nodes=[node])[0]
            good_adr = (
                "---\n"
                "generated: true\n"
                "primary_layer: content\n"
                "page_class: adr\n"
                "produced_by: adr-authoring\n"
                "run: run-adr\n"
                "source_digest: abcdef123456\n"
                "source_hashes: []\n"
                "last_reviewed: \"2026-12-14\"\n"
                "review_cycle_days: 90\n"
                "ssot_topic: adr-authoring\n"
                "authority_role: canonical\n"
                "---\n"
                "# ADR-001\n\n" + _render_sections(headings, adr_fence=True)
            )
            res = server.architect_job_complete(
                job_id=j_ok.job_id,
                agent_id=j_ok.agent_id,
                pages={j_ok.target_path: good_adr},
                payload={"status": "AUTHORED"},
                lease_token=asdict(j_ok.lease_ticket),
            )
            self.assertEqual(res["status"], "ACCEPTED")
            self.assertTrue((ws / j_ok.target_path).is_file())
            adr_engine_mods = [m for m in sys.modules if "adr_engine" in m or "adr.engine" in m]
            self.assertEqual(adr_engine_mods, [], json.dumps(adr_engine_mods))
