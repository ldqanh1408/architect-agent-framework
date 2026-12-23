"""P08-14: Section-scoped rework (SPEC_14 S14.4, SPEC_09 S09.3, SPEC_06 S06.3)."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.change.rework import reopen_for_findings, schedule_section_rework
from architect_framework.application.change.section_patch import (
    PREAMBLE_SECTION_ID,
    PROPOSAL_RESOLUTION_OPTIONS,
    apply_surgical_section_patch,
    heading_slug,
    infer_target_sections,
    parse_sections,
)
from architect_framework.application.documents.commands import DocumentCommands
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.stages.repair_impact import reopen_pages
from architect_framework.application.stages.stage3_wave_audit import check_stage3_wave_audit
from architect_framework.application.stages.stage4_lineage import MAX_HEAL_ROUNDS
from architect_framework.application.stages.stage4_verify import REWORK_EXHAUSTED_QUESTION_ID
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, SchemaError
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parents[1]
PAGE_REL = "architecture/01-global-strategy/overview.md"
SAMPLE_DOC = (
    "# System Overview\n"
    "\n"
    "## A\n"
    "old a line 1\n"
    "```markdown\n"
    "## Fake Inside Backtick Fence\n"
    "```\n"
    "~~~\n"
    "## Fake Inside Tilde Fence\n"
    "~~~\n"
    "\n"
    "## B\n"
    "old b line 1\n"
    "old b line 2\n"
)


def _setup_server_with_page(
    ws: Path,
    *,
    page_rel: str = PAGE_REL,
    content: str = SAMPLE_DOC,
    job_id: str = "wave:rework_1",
    agent_id: str = "system-architect-agent",
    write_raw_bytes: bytes | None = None,
) -> tuple[ArchitectMcpServer, str]:
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "spec.md").write_text("# Spec\n\nOverview.\n", encoding="utf-8")
    server = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts")
    run_id = server.fsm.ensure_run_id()
    page_path = ws / page_rel
    page_path.parent.mkdir(parents=True, exist_ok=True)
    if write_raw_bytes is not None:
        page_path.write_bytes(write_raw_bytes)
        text = write_raw_bytes.decode("utf-8")
    else:
        page_path.write_text(content, encoding="utf-8", newline="")
        text = content
    rev = RevisionStore(layout_for(ws), run_id).record(page_rel, text, actor=agent_id, reason="initial")
    return server, rev.revision_id


def _lease_wave_job(
    server: ArchitectMcpServer,
    *,
    job_id: str = "wave:rework_1",
    agent_id: str = "system-architect-agent",
    targets: tuple[str, ...] = (PAGE_REL,),
    target_sections: dict[str, list[str] | None] | None = None,
) -> dict[str, Any]:
    safe = job_id.replace(":", "_")
    job: dict[str, Any] = {
        "job_id": job_id,
        "kind": "wave",
        "stage": "stage3",
        "target_agent": agent_id,
        "target_paths": list(targets),
        "write_scopes": [*targets, f".aaf/jobs/{safe}.json"],
        "input": {"pages": list(targets)},
    }
    if target_sections is not None:
        job["target_sections"] = target_sections
    return server.run_service.lease_for_job(job)


class TestReworkSections(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p08-14-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()

    def test_ac1_v4_probe_preserves_locked_section_bytes_and_takes_target(self) -> None:
        """AC1: worker changes non-target A and target B -> A bytes stay byte-identical, B is taken."""
        # 1. Direct v4 probe (including CRLF bytes in section A to prove byte-identity)
        base_doc = "# Doc\r\n\r\n## A\r\nold a\r\n\r\n## B\nold b\n"
        worker_full = "# Tampered Title\n\n## A\nTAMPERED A\n\n## B\nnew b\n"
        patched = apply_surgical_section_patch(base_doc, worker_full, target_sections=["b"])
        self.assertEqual(patched["status"], "SURGICAL_PATCH_APPLIED")
        self.assertEqual(patched["patched_sections"], ["b"])
        self.assertEqual(patched["preserved_locked_sections"], [PREAMBLE_SECTION_ID, "a"])
        self.assertTrue(patched["content"].startswith("# Doc\r\n\r\n## A\r\nold a\r\n\r\n"))
        self.assertIn("## B\nnew b\n", patched["content"])
        self.assertNotIn("TAMPERED A", patched["content"])
        self.assertNotIn("Tampered Title", patched["content"])

        # 2. End-to-end via job_complete (whole page returned by worker changing A and B)
        raw_bytes = base_doc.encode("utf-8")
        server, base_rev = _setup_server_with_page(self.ws, write_raw_bytes=raw_bytes)
        reopen_for_findings(
            self.ws,
            [{"target_page": PAGE_REL, "line": 6, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        lease = _lease_wave_job(server, job_id="wave:rework_full")
        res = server.architect_job_complete(
            job_id="wave:rework_full",
            agent_id="system-architect-agent",
            pages={PAGE_REL: worker_full},
            lease_token=lease,
        )
        self.assertEqual(res["status"], "ACCEPTED")
        on_disk = (self.ws / PAGE_REL).read_bytes()
        self.assertTrue(on_disk.startswith(b"# Doc\r\n\r\n## A\r\nold a\r\n\r\n"))
        self.assertIn(b"## B\nnew b\n", on_disk)
        self.assertNotIn(b"TAMPERED A", on_disk)
        self.assertEqual(res["surgical_patches"][PAGE_REL]["preserved_locked_sections"], [PREAMBLE_SECTION_ID, "a"])
        self.assertEqual(res["surgical_patches"][PAGE_REL]["patched_sections"], ["b"])

        # 3. Worker returns ONLY the target section B (no preamble, no A)
        reopen_for_findings(
            self.ws,
            [{"target_page": PAGE_REL, "line": 6, "severity": "major", "error_code": "CIT-02", "message": "Fix B again"}],
        )
        lease2 = _lease_wave_job(server, job_id="wave:rework_partial")
        res2 = server.architect_job_complete(
            job_id="wave:rework_partial",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nonly b returned\n"},
            lease_token=lease2,
        )
        self.assertEqual(res2["status"], "ACCEPTED")
        on_disk2 = (self.ws / PAGE_REL).read_bytes()
        self.assertTrue(on_disk2.startswith(b"# Doc\r\n\r\n## A\r\nold a\r\n\r\n"))
        self.assertIn(b"## B\nonly b returned\n", on_disk2)
        self.assertNotEqual(base_rev, RevisionStore(layout_for(self.ws)).head(PAGE_REL).revision_id)

    def test_ac2_finding_line_in_b_targets_b_only_and_no_line_targets_whole_page(self) -> None:
        """AC2: finding at a line in B targets B only; fenced headings ignored; no line -> whole page; slug ids."""
        sections = parse_sections(SAMPLE_DOC)
        self.assertEqual([s.section_id for s in sections], [PREAMBLE_SECTION_ID, "a", "b"])
        self.assertEqual("".join(s.text for s in sections), SAMPLE_DOC)
        sec_b = sections[2]
        self.assertEqual(sec_b.heading, "## B")
        self.assertEqual((sec_b.start_line, sec_b.end_line), (12, 14))

        # Finding at line 13 (inside B) targets B only (never v4's broken sec_3 / sec_6)
        targets, locked = infer_target_sections(SAMPLE_DOC, [{"target_page": PAGE_REL, "line": 13, "message": "Fix B"}])
        self.assertEqual(targets, ["b"])
        self.assertEqual(locked, [PREAMBLE_SECTION_ID, "a"])

        # Finding inside fenced code block inside A targets A, NOT a fake heading
        targets_a, locked_a = infer_target_sections(SAMPLE_DOC, [{"target_page": PAGE_REL, "line": 6, "message": "Fix A"}])
        self.assertEqual(targets_a, ["a"])
        self.assertEqual(locked_a, [PREAMBLE_SECTION_ID, "b"])

        # Finding in preamble targets preamble only
        targets_pre, _ = infer_target_sections(SAMPLE_DOC, [{"target_page": PAGE_REL, "line": 1, "message": "Fix title"}])
        self.assertEqual(targets_pre, [PREAMBLE_SECTION_ID])

        # Finding with NO line targets the whole page (None)
        targets_whole, locked_whole = infer_target_sections(
            SAMPLE_DOC, [{"target_page": PAGE_REL, "message": "Whole page issue"}]
        )
        self.assertIsNone(targets_whole)
        self.assertEqual(locked_whole, [])

        # Heading slug normalisation and duplicate disambiguation
        self.assertEqual(heading_slug("## 2. Target Architecture & APIs"), "2-target-architecture-apis")
        dup_doc = "## Notes\nfirst\n## Notes\nsecond\n"
        self.assertEqual([s.section_id for s in parse_sections(dup_doc)], ["notes", "notes-2"])

        # Persisted into repair_state and propagated into the S05.2 job record
        server, base_rev = _setup_server_with_page(self.ws, content=SAMPLE_DOC)
        plan = reopen_for_findings(
            self.ws,
            [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        self.assertEqual(plan["target_sections"][PAGE_REL], ["b"])
        self.assertEqual(plan["locked_sections"][PAGE_REL], [PREAMBLE_SECTION_ID, "a"])

        _lease_wave_job(server, job_id="wave:rework_target_b")
        job_rec = json.loads(layout_for(self.ws).path("job_file", name="wave_rework_target_b").read_text(encoding="utf-8"))
        self.assertEqual(job_rec["target_sections"], {PAGE_REL: ["b"]})
        page_inputs = [item for item in job_rec["inputs"] if item["path"] == PAGE_REL]
        self.assertEqual(len(page_inputs), 1)
        self.assertEqual(page_inputs[0]["base_revision"], base_rev)

    def test_ac3_round_4_opens_interaction_request(self) -> None:
        """AC3: rounds 1..3 rework; round 4 (> max_heal_rounds=3) opens an ASK_USER SELECTION interaction request."""
        server, _ = _setup_server_with_page(self.ws, content=SAMPLE_DOC)
        run_id = server.fsm.ensure_run_id()
        findings = [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Still bad"}]

        for rnd in range(1, MAX_HEAL_ROUNDS + 1):
            out = schedule_section_rework(
                self.ws,
                findings,
                current_round=rnd,
                run_id=run_id,
                state_version=server.fsm.state_version,
            )
            self.assertEqual(out["status"], "REWORK")
            self.assertEqual(out["reopened"], [PAGE_REL])
            self.assertEqual(out["target_sections"], {PAGE_REL: ["b"]})

        # Round 4 exceeds max_heal_rounds (3) -> opens an interaction request
        out4 = schedule_section_rework(
            self.ws,
            findings,
            current_round=MAX_HEAL_ROUNDS + 1,
            run_id=run_id,
            state_version=server.fsm.state_version,
        )
        self.assertEqual(out4["status"], "EXHAUSTED")
        self.assertEqual(out4["code"], "ERR-CRITIC-REWORK-EXHAUSTED")
        self.assertEqual(out4["reopened"], [])
        req = out4["interaction_request"]
        self.assertEqual(req["type"], "SELECTION")
        self.assertEqual(req["question_id"], REWORK_EXHAUSTED_QUESTION_ID)
        self.assertEqual([o["option_id"] for o in req["options"]], ["extra_round", "stop"])

        open_reqs = InteractionService(self.ws).open_requests()
        self.assertEqual(len(open_reqs), 1)
        self.assertEqual(open_reqs[0]["request_id"], req["request_id"])
        self.assertEqual(open_reqs[0]["status"], "OPEN")

    def test_ac4_person_edit_plus_rework_creates_proposal_and_selection_request(self) -> None:
        """AC4: person edit since base + conflicting rework -> proposal (person bytes untouched) + SELECTION; non-conflicting -> merge3."""
        # 1. Conflicting person edit (person edits section B while rework targets section B) -> proposal
        server, base_rev = _setup_server_with_page(self.ws, content=SAMPLE_DOC)
        reopen_for_findings(
            self.ws,
            [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        lease = _lease_wave_job(server, job_id="wave:rework_conflict")

        # Person edits section B via DocumentCommands after the rework job was leased against base_rev
        person_doc = SAMPLE_DOC.replace("old b line 1\n", "person edited b line 1\n")
        cmd = DocumentCommands(self.ws, layout_for(self.ws), actor="person", run_id=server.fsm.ensure_run_id())
        saved = cmd.save(PAGE_REL, person_doc, base_rev)
        self.assertEqual(saved["status"], "SAVED")

        # Worker finishes rework on section B (also trying to alter A, which stays locked)
        worker_doc = SAMPLE_DOC.replace("old a line 1\n", "worker tampered a\n").replace(
            "old b line 1\n", "worker fixed b line 1\n"
        )
        res = server.architect_job_complete(
            job_id="wave:rework_conflict",
            agent_id="system-architect-agent",
            pages={PAGE_REL: worker_doc},
            lease_token=lease,
        )
        self.assertEqual(res["status"], "ACCEPTED")
        # Person's bytes on disk MUST remain untouched!
        self.assertEqual((self.ws / PAGE_REL).read_text(encoding="utf-8"), person_doc)
        # Proposal created cleanly via DocumentCommands / RevisionStore
        self.assertEqual(len(res.get("proposals") or []), 1)
        prop_info = res["proposals"][0]
        self.assertEqual(prop_info["status"], "PROPOSED")
        self.assertEqual(prop_info["path"], PAGE_REL)
        self.assertEqual(prop_info["base_revision"], base_rev)
        prop_file = layout_for(self.ws).path("proposals_dir") / f"{prop_info['proposal_id']}.json"
        self.assertTrue(prop_file.is_file())
        prop_rec = json.loads(prop_file.read_text(encoding="utf-8"))
        self.assertEqual(prop_rec["state"], "open")
        proposed_blob = RevisionStore(layout_for(self.ws)).read_blob(prop_rec["content_digest"])
        self.assertIn("worker fixed b line 1", proposed_blob)
        self.assertNotIn("worker tampered a", proposed_blob)

        # SELECTION interaction request raised with S09.3 options
        open_reqs = InteractionService(self.ws).open_requests()
        self.assertEqual(len(open_reqs), 1)
        self.assertEqual(open_reqs[0]["type"], "SELECTION")
        self.assertEqual(tuple(o["option_id"] for o in open_reqs[0]["options"]), PROPOSAL_RESOLUTION_OPTIONS)

        # 2. Direct external edit on disk (without DocumentCommands) in section B -> also produces proposal
        ws_ext = self.ws / "ext_case"
        ws_ext.mkdir()
        srv_ext, base_ext = _setup_server_with_page(ws_ext, content=SAMPLE_DOC)
        reopen_for_findings(
            ws_ext,
            [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        lease_ext = _lease_wave_job(srv_ext, job_id="wave:rework_ext")
        (ws_ext / PAGE_REL).write_text(person_doc, encoding="utf-8", newline="")
        res_ext = srv_ext.architect_job_complete(
            job_id="wave:rework_ext",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker external conflict b\nold b line 2\n"},
            lease_token=lease_ext,
        )
        self.assertEqual(res_ext["status"], "ACCEPTED")
        self.assertEqual((ws_ext / PAGE_REL).read_text(encoding="utf-8"), person_doc)
        self.assertEqual(len(res_ext.get("proposals") or []), 1)
        self.assertEqual(res_ext["proposals"][0]["base_revision"], base_ext)

        # 3. Non-conflicting person edit (person edits A, worker reworks B) -> S09.3 clean 3-way merge
        ws_merge = self.ws / "merge_case"
        ws_merge.mkdir()
        srv_m, base_m = _setup_server_with_page(ws_merge, content=SAMPLE_DOC)
        reopen_for_findings(
            ws_merge,
            [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        lease_m = _lease_wave_job(srv_m, job_id="wave:rework_merge")
        person_a_doc = SAMPLE_DOC.replace("old a line 1\n", "person edited a line 1\n")
        DocumentCommands(ws_merge, layout_for(ws_merge), actor="person", run_id=srv_m.fsm.ensure_run_id()).save(
            PAGE_REL, person_a_doc, base_m
        )
        res_m = srv_m.architect_job_complete(
            job_id="wave:rework_merge",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker fixed b line 1\nold b line 2\n"},
            lease_token=lease_m,
        )
        self.assertEqual(res_m["status"], "ACCEPTED")
        self.assertEqual(res_m.get("proposals") or [], [])
        merged_disk = (ws_merge / PAGE_REL).read_text(encoding="utf-8")
        self.assertIn("person edited a line 1\n", merged_disk)
        self.assertIn("worker fixed b line 1\n", merged_disk)
        head_rev = RevisionStore(layout_for(ws_merge)).head(PAGE_REL)
        self.assertIsNotNone(head_rev)
        self.assertEqual(head_rev.actor, "runtime")
        self.assertEqual(head_rev.reason, "merge")

    def test_ac5_no_locks_file_exists_after_rework_and_patch(self) -> None:
        """AC5: no .aaf/locks.json (or any locks file) exists anywhere under .aaf/."""
        server, _ = _setup_server_with_page(self.ws, content=SAMPLE_DOC)
        reopen_for_findings(
            self.ws,
            [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        lease = _lease_wave_job(server, job_id="wave:rework_ac5")
        server.architect_job_complete(
            job_id="wave:rework_ac5",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\npatched b\n"},
            lease_token=lease,
        )
        aaf_dir = self.ws / ".aaf"
        self.assertFalse((aaf_dir / "locks.json").exists())
        lock_like = [p.relative_to(self.ws).as_posix() for p in aaf_dir.rglob("*locks*")]
        self.assertEqual(lock_like, [])

    def test_wave_job_envelope_and_commit_job_output_apply_section_patch(self) -> None:
        """Stage3WaveAuthoringService records target_sections/base_revision on WaveJob and patches only targets."""
        from unittest import mock

        from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService, WaveJob
        from architect_framework.infrastructure.contracts.repository import ContractRepository

        server, base_rev = _setup_server_with_page(self.ws, content=SAMPLE_DOC)
        reopen_for_findings(
            self.ws,
            [{"target_page": PAGE_REL, "line": 13, "severity": "major", "error_code": "CIT-02", "message": "Fix B"}],
        )
        svc = Stage3WaveAuthoringService(self.ws, lease_mgr=server.lease_manager, contracts_repo=ContractRepository(REPO_ROOT))
        ticket = server.lease_manager.mint_lease(
            run_id=server.fsm.ensure_run_id(),
            job_id="wave:direct_1",
            agent_id="system-architect-agent",
            charter_hash="ch-1",
            write_scopes=[PAGE_REL],
        )
        job = WaveJob(
            job_id="wave:direct_1",
            wave_id="w1",
            target_path=PAGE_REL,
            agent_id="system-architect-agent",
            page_class="system_overview",
            template_identity="output-template-system-overview.md",
            write_scopes=[PAGE_REL],
            lease_ticket=ticket,
            target_sections=["b"],
            base_revision=base_rev,
        )
        self.assertEqual(job.to_dict()["target_sections"], ["b"])
        self.assertEqual(job.to_dict()["base_revision"], base_rev)
        with mock.patch.object(svc, "validate_page_blueprint", return_value={"valid": True, "violations": []}):
            svc.commit_job_output(job, "# Tampered\n\n## A\nTAMPERED A\n\n## B\nwave patched b\n")
        after = (self.ws / PAGE_REL).read_text(encoding="utf-8")
        self.assertIn("old a line 1\n", after)
        self.assertNotIn("TAMPERED A", after)
        self.assertIn("## B\nwave patched b\n", after)

    def test_critic_fail_with_line_reopens_only_target_section_and_preserves_other_sections(self) -> None:
        """End-to-end: critic FAIL with finding line -> _accept_critic -> target_sections=['b'] -> job_complete preserves A."""
        server, _ = _setup_server_with_page(self.ws, content=SAMPLE_DOC)
        for state in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
            "STAGE4_VERIFICATION_AND_JEV",
        ):
            server.fsm.transition_to(state, f"advance to {state}", expected_version=server.fsm.state_version)
        review_job = server.stage_execution.critic.job()
        review_lease = server.run_service.lease_for_job(review_job)
        fail_payload = {
            "schema_version": "ReviewCriticResult/v1",
            "status": "COMPLETED",
            "target_page": "architecture/",
            "verdict": "FAIL",
            "findings": [
                {
                    "severity": "major",
                    "error_code": "CIT-02",
                    "message": "Broken citation in B",
                    "target_page": PAGE_REL,
                    "line": 13,
                }
            ],
        }
        critic_res = server.architect_job_complete(
            job_id=review_job["job_id"],
            agent_id=review_job["target_agent"],
            payload=fail_payload,
            lease_token=review_lease,
        )
        self.assertEqual(critic_res["status"], "ACCEPTED")
        self.assertEqual(server.fsm.current_state, "STAGE3_WAVE_AUTHORING")

        repair_state = json.loads(layout_for(self.ws).path("repair_state").read_text(encoding="utf-8"))
        self.assertEqual(repair_state["pending"][PAGE_REL]["target_sections"], ["b"])

        rework_lease = _lease_wave_job(server, job_id="wave:after_critic")
        rework_res = server.architect_job_complete(
            job_id="wave:after_critic",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "# Bad Title\n\n## A\nBAD A\n\n## B\ncritic fixed b\n"},
            lease_token=rework_lease,
        )
        self.assertEqual(rework_res["status"], "ACCEPTED")
        final_text = (self.ws / PAGE_REL).read_text(encoding="utf-8")
        self.assertIn("old a line 1\n", final_text)
        self.assertNotIn("BAD A", final_text)
        self.assertIn("## B\ncritic fixed b\n", final_text)
        self.assertFalse((self.ws / ".aaf" / "locks.json").exists())

    def test_unknown_target_section_fails_closed(self) -> None:
        """Fail closed (T10): unknown target section id like v4's sec_3 raises SchemaError instead of silent no-op."""
        with self.assertRaises(SchemaError) as caught:
            apply_surgical_section_patch(SAMPLE_DOC, "## B\nnew b\n", target_sections=["sec_3"])
        self.assertEqual(caught.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_reopen_pages_backward_compatible_without_target_sections(self) -> None:
        """Existing reopen_pages(root, reasons) callers continue to work unchanged."""
        page = self.ws / PAGE_REL
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(SAMPLE_DOC, encoding="utf-8")
        reopened = reopen_pages(self.ws, {PAGE_REL: ["source_changed:docs/a.md"]})
        self.assertEqual(reopened, [PAGE_REL])

    @staticmethod
    def _advance_and_fail_critic(
        ws: Path,
        *,
        content: str = SAMPLE_DOC,
        finding_line: int = 13,
    ) -> tuple[ArchitectMcpServer, str]:
        server, base_rev = _setup_server_with_page(ws, content=content)
        for state in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
            "STAGE4_VERIFICATION_AND_JEV",
        ):
            server.fsm.transition_to(state, f"advance to {state}", expected_version=server.fsm.state_version)
        review_job = server.stage_execution.critic.job()
        review_lease = server.run_service.lease_for_job(review_job)
        critic_res = server.architect_job_complete(
            job_id=review_job["job_id"],
            agent_id=review_job["target_agent"],
            payload={
                "schema_version": "ReviewCriticResult/v1",
                "status": "COMPLETED",
                "target_page": "architecture/",
                "verdict": "FAIL",
                "findings": [
                    {
                        "severity": "major",
                        "error_code": "CIT-02",
                        "message": "Broken citation in B",
                        "target_page": PAGE_REL,
                        "line": finding_line,
                    }
                ],
            },
            lease_token=review_lease,
        )
        assert critic_res["status"] == "ACCEPTED"
        assert server.fsm.current_state == "STAGE3_WAVE_AUTHORING"
        return server, base_rev

    def test_stage3_wave_authoring_conflict_reconciles_proposal_and_interaction_requests(self) -> None:
        """F1: STAGE3_WAVE_AUTHORING critic-FAIL -> lease_for_job -> person-edit conflict succeeds with and without idempotency_key."""
        # 1. Without idempotency_key (person edits via DocumentCommands.save before lease_for_job)
        ws1 = self.ws / "no_idem"
        ws1.mkdir()
        server, base_rev = self._advance_and_fail_critic(ws1)
        run_id = server.fsm.ensure_run_id()
        person_doc = SAMPLE_DOC.replace("old b line 1\n", "person edited b line 1\n")
        saved = DocumentCommands(ws1, layout_for(ws1), actor="person", run_id=run_id).save(PAGE_REL, person_doc, base_rev)
        self.assertEqual(saved["status"], "SAVED")

        rework_lease = _lease_wave_job(server, job_id="wave:rework_stage3_1")
        res = server.architect_job_complete(
            job_id="wave:rework_stage3_1",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker conflict b\nold b line 2\n"},
            lease_token=rework_lease,
        )
        self.assertEqual(res["status"], "ACCEPTED", res)
        self.assertEqual(len(res.get("proposals") or []), 1)
        self.assertEqual(len(res.get("interaction_requests") or []), 1)
        self.assertEqual((ws1 / PAGE_REL).read_text(encoding="utf-8"), person_doc)
        prop_id = res["proposals"][0]["proposal_id"]
        self.assertTrue((layout_for(ws1).path("proposals_dir") / f"{prop_id}.json").is_file())
        self.assertEqual(len(InteractionService(ws1).open_requests()), 1)
        self.assertIsNone(
            check_stage3_wave_audit(ws1, server.stage_execution, server.contracts_repo, step_context=False, run_id=run_id)
        )

        # 2. With idempotency_key (direct disk external edit after lease_for_job) + replay
        ws2 = self.ws / "with_idem"
        ws2.mkdir()
        server2, _ = self._advance_and_fail_critic(ws2)
        run_id2 = server2.fsm.ensure_run_id()
        rework_lease2 = _lease_wave_job(server2, job_id="wave:rework_stage3_2")
        (ws2 / PAGE_REL).write_text(person_doc, encoding="utf-8", newline="")

        res2 = server2.architect_job_complete(
            job_id="wave:rework_stage3_2",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker conflict b idem\nold b line 2\n"},
            lease_token=rework_lease2,
            idempotency_key="rework-conflict-idem-1",
        )
        self.assertEqual(res2["status"], "ACCEPTED", res2)
        self.assertEqual(len(res2.get("proposals") or []), 1)
        self.assertEqual(len(res2.get("interaction_requests") or []), 1)
        self.assertEqual((ws2 / PAGE_REL).read_text(encoding="utf-8"), person_doc)
        self.assertIsNone(
            check_stage3_wave_audit(ws2, server2.stage_execution, server2.contracts_repo, step_context=False, run_id=run_id2)
        )

        replay = server2.architect_job_complete(
            job_id="wave:rework_stage3_2",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker conflict b idem\nold b line 2\n"},
            lease_token=rework_lease2,
            idempotency_key="rework-conflict-idem-1",
        )
        self.assertEqual(replay, res2)
        self.assertEqual(len(InteractionService(ws2).open_requests()), 1)
        self.assertIsNone(
            check_stage3_wave_audit(ws2, server2.stage_execution, server2.contracts_repo, step_context=False, run_id=run_id2)
        )

    def test_rogue_proposal_or_interaction_write_blocked_and_not_cached(self) -> None:
        """F1 security: out-of-band writes to proposals_dir or interaction_requests fail wave audit and never cache ACCEPTED."""
        # 1. Rogue file in proposals_dir alongside conflicting rework with idempotency_key
        ws1 = self.ws / "rogue_prop"
        ws1.mkdir()
        server1, base_rev1 = self._advance_and_fail_critic(ws1)
        run_id1 = server1.fsm.ensure_run_id()
        person_doc = SAMPLE_DOC.replace("old b line 1\n", "person edited b line 1\n")
        DocumentCommands(ws1, layout_for(ws1), actor="person", run_id=run_id1).save(PAGE_REL, person_doc, base_rev1)
        lease1 = _lease_wave_job(server1, job_id="wave:rework_rogue_prop")

        prop_dir = layout_for(ws1).path("proposals_dir")
        prop_dir.mkdir(parents=True, exist_ok=True)
        rogue_prop = prop_dir / "prop-rogue.json"
        rogue_prop.write_text(json.dumps({"proposal_id": "prop-rogue", "state": "open"}), encoding="utf-8")

        idem_key = "rogue-prop-k1"
        res1 = server1.architect_job_complete(
            job_id="wave:rework_rogue_prop",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker b\nold b line 2\n"},
            lease_token=lease1,
            idempotency_key=idem_key,
        )
        self.assertEqual(res1["status"], "BLOCKED")
        self.assertEqual(res1["code"], "ERR-UNAUTHORIZED-WRITE")
        self.assertIn(rogue_prop.relative_to(ws1).as_posix(), res1["stray_paths"])
        key_hash = hashlib.sha256(idem_key.encode("utf-8")).hexdigest()[:16]
        self.assertFalse((layout_for(ws1).path("receipts_dir") / f"job-complete-{key_hash}.json").exists())
        with self.assertRaises(LeaseError) as replay_err:
            server1.architect_job_complete(
                job_id="wave:rework_rogue_prop",
                agent_id="system-architect-agent",
                pages={PAGE_REL: "## B\nworker b\nold b line 2\n"},
                lease_token=lease1,
                idempotency_key=idem_key,
            )
        self.assertEqual(replay_err.exception.code, "ERR-LEASE-REPLAY")

        # 2. Rogue write to interaction_requests before architect_job_complete on conflicting page
        ws2 = self.ws / "rogue_req"
        ws2.mkdir()
        server2, base_rev2 = self._advance_and_fail_critic(ws2)
        run_id2 = server2.fsm.ensure_run_id()
        DocumentCommands(ws2, layout_for(ws2), actor="person", run_id=run_id2).save(PAGE_REL, person_doc, base_rev2)
        lease2 = _lease_wave_job(server2, job_id="wave:rework_rogue_req")

        req_path = layout_for(ws2).path("interaction_requests")
        req_path.parent.mkdir(parents=True, exist_ok=True)
        req_path.write_text(json.dumps({"request_id": "req-rogue", "status": "OPEN"}) + "\n", encoding="utf-8")

        idem_key2 = "rogue-req-k1"
        res2 = server2.architect_job_complete(
            job_id="wave:rework_rogue_req",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker b\nold b line 2\n"},
            lease_token=lease2,
            idempotency_key=idem_key2,
        )
        self.assertEqual(res2["status"], "BLOCKED")
        self.assertEqual(res2["code"], "ERR-UNAUTHORIZED-WRITE")
        self.assertIn(req_path.relative_to(ws2).as_posix(), res2["stray_paths"])
        key_hash2 = hashlib.sha256(idem_key2.encode("utf-8")).hexdigest()[:16]
        self.assertFalse((layout_for(ws2).path("receipts_dir") / f"job-complete-{key_hash2}.json").exists())

        # 3. Rogue append to an ALREADY-existing interaction_requests file captured in wave_baseline.json
        ws3 = self.ws / "rogue_req_existing"
        ws3.mkdir()
        server3, base_rev3 = self._advance_and_fail_critic(ws3)
        run_id3 = server3.fsm.ensure_run_id()
        InteractionService(ws3).raise_for_question(
            {"id": "prior_q", "type": "INFORMATION", "prompt": "Prior info"},
            run_id=run_id3,
            workspace_id="ws3",
            state_version=server3.fsm.state_version,
        )
        DocumentCommands(ws3, layout_for(ws3), actor="person", run_id=run_id3).save(PAGE_REL, person_doc, base_rev3)
        lease3 = _lease_wave_job(server3, job_id="wave:rework_rogue_req_existing")
        req_path3 = layout_for(ws3).path("interaction_requests")
        with req_path3.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"request_id": "req-rogue-tail", "status": "OPEN"}) + "\n")

        idem_key3 = "rogue-req-existing-k1"
        res3 = server3.architect_job_complete(
            job_id="wave:rework_rogue_req_existing",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker b\nold b line 2\n"},
            lease_token=lease3,
            idempotency_key=idem_key3,
        )
        self.assertEqual(res3["status"], "BLOCKED")
        self.assertEqual(res3["code"], "ERR-UNAUTHORIZED-WRITE")
        self.assertIn(req_path3.relative_to(ws3).as_posix(), res3["stray_paths"])
        key_hash3 = hashlib.sha256(idem_key3.encode("utf-8")).hexdigest()[:16]
        self.assertFalse((layout_for(ws3).path("receipts_dir") / f"job-complete-{key_hash3}.json").exists())

    def test_crlf_revision_roundtrip_and_non_conflicting_merge3(self) -> None:
        """F2: RevisionStore preserves exact CRLF bytes and CRLF/LF differences never trigger false merge3 conflicts."""
        crlf_doc = "# Doc\r\n\r\n## A\r\nold a\r\n\r\n## B\r\nold b\r\n"
        # 1. RevisionStore byte-exact CRLF round-trip
        ws1 = self.ws / "crlf_merge"
        ws1.mkdir()
        server, base_rev = self._advance_and_fail_critic(ws1, content=crlf_doc, finding_line=7)
        run_id = server.fsm.ensure_run_id()
        store = RevisionStore(layout_for(ws1), run_id)
        self.assertEqual(store.content(base_rev), crlf_doc)

        # Person edits section A keeping CRLF; worker reworks section B (LF return) -> clean merge, no proposal!
        person_a_crlf = crlf_doc.replace("old a\r\n", "person edited a\r\n")
        saved = DocumentCommands(ws1, layout_for(ws1), actor="person", run_id=run_id).save(PAGE_REL, person_a_crlf, base_rev)
        self.assertEqual(saved["status"], "SAVED")

        rework_lease = _lease_wave_job(server, job_id="wave:rework_crlf_merge")
        res = server.architect_job_complete(
            job_id="wave:rework_crlf_merge",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker fixed b\n"},
            lease_token=rework_lease,
        )
        self.assertEqual(res["status"], "ACCEPTED", res)
        self.assertEqual(res.get("proposals") or [], [])
        self.assertEqual(res["surgical_patches"][PAGE_REL]["status"], "MERGED")
        merged_bytes = (ws1 / PAGE_REL).read_bytes()
        self.assertEqual(merged_bytes, b"# Doc\r\n\r\n## A\r\nperson edited a\r\n\r\n## B\r\nworker fixed b\n")
        head_rev = RevisionStore(layout_for(ws1)).head(PAGE_REL)
        self.assertIsNotNone(head_rev)
        assert head_rev is not None
        self.assertEqual((head_rev.actor, head_rev.reason), ("runtime", "merge"))
        self.assertEqual(store.content(head_rev.revision_id).encode("utf-8"), merged_bytes)

        # 2. LF base + person edits A in CRLF -> person's CRLF in A is preserved, no false conflict
        ws2 = self.ws / "lf_to_crlf"
        ws2.mkdir()
        lf_doc = "# Doc\n\n## A\nold a\n\n## B\nold b\n"
        server2, base_rev2 = self._advance_and_fail_critic(ws2, content=lf_doc, finding_line=7)
        run_id2 = server2.fsm.ensure_run_id()
        person_crlf = lf_doc.replace("old a\n", "person crlf a\r\n").replace("\n", "\r\n").replace("\r\r\n", "\r\n")
        DocumentCommands(ws2, layout_for(ws2), actor="person", run_id=run_id2).save(PAGE_REL, person_crlf, base_rev2)
        rework_lease2 = _lease_wave_job(server2, job_id="wave:rework_lf_crlf")
        res2 = server2.architect_job_complete(
            job_id="wave:rework_lf_crlf",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker b\n"},
            lease_token=rework_lease2,
        )
        self.assertEqual(res2["status"], "ACCEPTED", res2)
        self.assertEqual(res2.get("proposals") or [], [])
        self.assertIn(b"person crlf a\r\n", (ws2 / PAGE_REL).read_bytes())

        # 3. 3-section CRLF doc + person edits A in LF -> locked CRLF section C stays byte-identical!
        ws3 = self.ws / "crlf_locked_c"
        ws3.mkdir()
        crlf_abc = "# Doc\r\n\r\n## A\r\nold a\r\n\r\n## B\r\nold b\r\n\r\n## C\r\nold c\r\n"
        server3, base_rev3 = self._advance_and_fail_critic(ws3, content=crlf_abc, finding_line=7)
        run_id3 = server3.fsm.ensure_run_id()
        person_lf = crlf_abc.replace("\r\n", "\n").replace("old a\n", "person lf a\n")
        DocumentCommands(ws3, layout_for(ws3), actor="person", run_id=run_id3).save(PAGE_REL, person_lf, base_rev3)
        rework_lease3 = _lease_wave_job(server3, job_id="wave:rework_crlf_c")
        res3 = server3.architect_job_complete(
            job_id="wave:rework_crlf_c",
            agent_id="system-architect-agent",
            pages={PAGE_REL: "## B\nworker fixed b\n\n"},
            lease_token=rework_lease3,
        )
        self.assertEqual(res3["status"], "ACCEPTED", res3)
        self.assertEqual(res3.get("proposals") or [], [])
        bytes3 = (ws3 / PAGE_REL).read_bytes()
        self.assertIn(b"person lf a\n", bytes3)
        self.assertTrue(bytes3.endswith(b"## C\r\nold c\r\n"))

    def test_parse_sections_skips_yaml_frontmatter_h2_comments(self) -> None:
        """F3: leading --- ... --- YAML frontmatter comments starting with '## ' stay in preamble."""
        fm_doc = (
            "---\n"
            "title: System Overview\n"
            "## comment-in-yaml\n"
            "owner: platform\n"
            "---\n"
            "# System Overview\n"
            "\n"
            "## A\n"
            "body a\n"
        )
        sections = parse_sections(fm_doc)
        self.assertEqual([s.section_id for s in sections], [PREAMBLE_SECTION_ID, "a"])
        self.assertEqual("".join(s.text for s in sections), fm_doc)
        targets_fm, _ = infer_target_sections(fm_doc, [{"line": 3, "message": "yaml comment"}])
        self.assertEqual(targets_fm, [PREAMBLE_SECTION_ID])
        targets_a, locked_a = infer_target_sections(fm_doc, [{"line": 9, "message": "fix a"}])
        self.assertEqual(targets_a, ["a"])
        self.assertEqual(locked_a, [PREAMBLE_SECTION_ID])
        patched = apply_surgical_section_patch(fm_doc, "## A\nnew body a\n", target_sections=["a"])
        self.assertTrue(patched["content"].startswith("---\ntitle: System Overview\n## comment-in-yaml\n"))

        fm_crlf = fm_doc.replace("\n", "\r\n")
        self.assertEqual([s.section_id for s in parse_sections(fm_crlf)], [PREAMBLE_SECTION_ID, "a"])
        unclosed = "---\n## Still Heading\nbody\n"
        self.assertEqual([s.section_id for s in parse_sections(unclosed)], [PREAMBLE_SECTION_ID, "still-heading"])


if __name__ == "__main__":
    unittest.main()
