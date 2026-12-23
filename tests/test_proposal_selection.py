"""P07-07: Conflict becomes a proposal + SELECTION resolution (SPEC_09 S09.3, SPEC_06 S06.2)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from architect_framework.application.change.section_patch import PROPOSAL_RESOLUTION_OPTIONS
from architect_framework.application.documents.commands import DocumentCommands
from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.interaction_service import InteractionService
from architect_framework.application.stages.repair_impact import pending_pages, reopen_pages
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService, authored_pages
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

REPO_ROOT = Path(__file__).resolve().parents[1]
PAGE_REL = "architecture/01-global-strategy/overview.md"
BASE_DOC = (
    "# System Overview\n\n"
    "## 1. Purpose\nBase purpose line 1.\nBase purpose line 2.\n\n"
    "## 2. Scope\nBase scope line 1.\n\n"
    "## 3. Risks\nBase risk line 1.\n"
)


def _seed_stage3_workspace(ws: Path, *, fsm_state: str = "STAGE3_WAVE_AUTHORING", job_id: str = "wave:r1:0") -> tuple[ArchitectMcpServer, str, dict]:
    (ws / "docs").mkdir(parents=True, exist_ok=True)
    (ws / "docs" / "spec.md").write_text("# Spec\n\nOverview.\n", encoding="utf-8", newline="")
    server = ArchitectMcpServer(ws, contracts_dir=REPO_ROOT / "contracts")
    run_id = server.fsm.ensure_run_id()
    layout = layout_for(ws)
    target = ws / PAGE_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(BASE_DOC, encoding="utf-8", newline="")
    base_rev = RevisionStore(layout, run_id).record_worker_commit(
        PAGE_REL, BASE_DOC, agent_id="system-architect-agent", job_id="wave:seed", now=100.0
    ).revision_id
    layout.path("tree_preview").write_text(
        json.dumps({"nodes": [{"path": PAGE_REL, "owner_skill": "system-architect-agent", "page_class": "system_overview"}]}),
        encoding="utf-8",
    )
    if fsm_state in ("STAGE3_WAVE_AUTHORING", "STAGE4_VERIFICATION_AND_JEV"):
        for nxt in ("STAGE0_PROBING", "STAGE1_HARVESTING", "STAGE2_TREE_PROPOSED", "STAGE2_AWAITING_TREE_APPROVAL", "STAGE3_WAVE_AUTHORING"):
            server.fsm.transition_to(nxt, f"seed {nxt}", expected_version=server.fsm.state_version)
        if fsm_state == "STAGE4_VERIFICATION_AND_JEV":
            server.fsm.transition_to("STAGE4_VERIFICATION_AND_JEV", "seed stage4", expected_version=server.fsm.state_version)

    reopen_pages(ws, {PAGE_REL: ["critic_finding"]}, target_sections={PAGE_REL: ["1-purpose"]}, base_revisions={PAGE_REL: base_rev}, run_id=run_id)
    safe = job_id.replace(":", "_")
    lease = server.run_service.lease_for_job(
        {
            "job_id": job_id,
            "kind": "wave",
            "stage": "stage3",
            "target_agent": "system-architect-agent",
            "target_paths": [PAGE_REL],
            "write_scopes": [PAGE_REL, f".aaf/jobs/{safe}.json"],
            "input": {"pages": [PAGE_REL]},
        }
    )
    return server, base_rev, lease


def _trigger_conflict(server: ArchitectMcpServer, ws: Path, lease: dict, *, job_id: str = "wave:r1:0", suffix: str = "1") -> tuple[str, str, str, str]:
    person_text = BASE_DOC.replace("Base purpose line 1.\n", f"Person conflicting line {suffix}.\n")
    worker_text = BASE_DOC.replace("Base purpose line 1.\n", f"Worker conflicting line {suffix}.\n")
    (ws / PAGE_REL).write_text(person_text, encoding="utf-8", newline="")
    res = server.architect_job_complete(job_id=job_id, agent_id="system-architect-agent", pages={PAGE_REL: worker_text}, lease_token=lease)
    assert res["status"] == "ACCEPTED"
    proposal_id = str(res["proposals"][0]["proposal_id"])
    request_id = str(res["interaction_requests"][0]["request_id"])
    return proposal_id, request_id, person_text, worker_text


class ProposalSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-p0707-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_apply_proposal_force_flag_and_conflict_flow(self) -> None:
        ws = self.root / "apply"
        ws.mkdir()
        server, base_rev, lease = _seed_stage3_workspace(ws, job_id="wave:ap:0")
        pid, rid, person_text, worker_text = _trigger_conflict(server, ws, lease, job_id="wave:ap:0")
        layout = layout_for(ws)

        self.assertEqual((ws / PAGE_REL).read_text(encoding="utf-8"), person_text)
        head = RevisionStore(layout).head(PAGE_REL)
        self.assertEqual((head.actor, head.reason, head.parent), ("person", "external_edit", base_rev))

        # apply_proposal(force=False) still raises CONFLICT and keeps proposal open.
        cmds = DocumentCommands(ws, layout, actor="person", run_id=server.fsm.ensure_run_id())
        non_forced = cmds.apply_proposal(pid)
        self.assertEqual(non_forced["status"], "CONFLICT")
        prop_doc = json.loads((layout.path("proposals_dir") / f"{pid}.json").read_text(encoding="utf-8"))
        self.assertEqual(prop_doc["state"], "open")

        # Open SELECTION request has PROPOSAL_RESOLUTION_OPTIONS and allow_text=False.
        open_reqs = InteractionService(ws).open_requests()
        self.assertEqual(len(open_reqs), 1)
        self.assertEqual(open_reqs[0]["type"], "SELECTION")
        self.assertEqual(open_reqs[0]["question_id"], f"proposal_conflict:{pid}")
        self.assertEqual([o["option_id"] for o in open_reqs[0]["options"]], list(PROPOSAL_RESOLUTION_OPTIONS))
        self.assertFalse(open_reqs[0]["allow_text"])

        # Text answer is rejected before touching proposal.
        with self.assertRaises(PipelineError) as ctx:
            server.architect_ask_user(request_id=rid, option_id="apply_proposal", text="unexpected note")
        self.assertEqual(ctx.exception.code, "ERR-INTERACTION-TEXT-NOT-ALLOWED")

        # Leader step and Stage 3 step recovery hold with ASK_USER while proposal_conflict is open.
        from architect_framework.application.run_service_recovery import recover_awaiting_interaction_step

        held = server.leader.step({})
        self.assertEqual(held.action, "ASK_USER")
        self.assertEqual((held.question or {})["request_id"], rid)
        recovered = recover_awaiting_interaction_step(server.run_service, server.active_harness_id)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered["action"]["action"], "ASK_USER")
        self.assertEqual(recovered["action"]["question"]["request_id"], rid)

        ans = server.architect_ask_user(request_id=rid, option_id="apply_proposal", idempotency_key="idem-ap-1")
        self.assertEqual(ans["status"], "ANSWER_RECORDED")
        self.assertEqual(server.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")
        self.assertEqual((ws / PAGE_REL).read_text(encoding="utf-8"), worker_text)
        self.assertEqual(json.loads((layout.path("proposals_dir") / f"{pid}.json").read_text(encoding="utf-8"))["state"], "applied")
        self.assertEqual(pending_pages(ws), [])
        self.assertIn(PAGE_REL, authored_pages(ws, [PAGE_REL]))

        # Replay with same idempotency_key or same request_id never re-applies after a later edit.
        later = worker_text.replace("Worker conflicting line 1.", "Subsequent person tweak.")
        (ws / PAGE_REL).write_text(later, encoding="utf-8", newline="")
        replay_key = server.architect_ask_user(request_id=rid, option_id="apply_proposal", idempotency_key="idem-ap-1")
        replay_req = server.architect_ask_user(request_id=rid, option_id="apply_proposal")
        self.assertTrue(replay_key["replayed"])
        self.assertTrue(replay_req["replayed"])
        self.assertEqual((ws / PAGE_REL).read_text(encoding="utf-8"), later)

    def test_keep_mine_preserves_person_text_and_clears_pending(self) -> None:
        ws = self.root / "keep"
        ws.mkdir()
        server, _, lease = _seed_stage3_workspace(ws, job_id="wave:km:0")
        pid, rid, person_text, _ = _trigger_conflict(server, ws, lease, job_id="wave:km:0", suffix="2")
        layout = layout_for(ws)

        ans = server.architect_ask_user(request_id=rid, option_id="keep_mine", idempotency_key="idem-km-1")
        self.assertEqual(ans["status"], "ANSWER_RECORDED")
        self.assertEqual(server.fsm.current_state, "STAGE4_VERIFICATION_AND_JEV")
        self.assertEqual((ws / PAGE_REL).read_text(encoding="utf-8"), person_text)
        self.assertEqual(json.loads((layout.path("proposals_dir") / f"{pid}.json").read_text(encoding="utf-8"))["state"], "rejected")
        self.assertEqual(pending_pages(ws), [])
        self.assertIn(PAGE_REL, authored_pages(ws, [PAGE_REL]))

    def test_reopen_page_moves_stage4_to_stage3_and_unlocks_full_page(self) -> None:
        ws = self.root / "reopen"
        ws.mkdir()
        server, _, lease = _seed_stage3_workspace(ws, fsm_state="STAGE4_VERIFICATION_AND_JEV", job_id="wave:ro:0")
        pid, rid, person_text, _ = _trigger_conflict(server, ws, lease, job_id="wave:ro:0", suffix="3")
        layout = layout_for(ws)

        ans = server.architect_ask_user(request_id=rid, option_id="reopen_page", idempotency_key="idem-ro-1")
        self.assertEqual(ans["status"], "ANSWER_RECORDED")
        self.assertEqual(server.fsm.current_state, "STAGE3_WAVE_AUTHORING")
        self.assertEqual(json.loads((layout.path("proposals_dir") / f"{pid}.json").read_text(encoding="utf-8"))["state"], "rejected")
        self.assertEqual((ws / PAGE_REL).read_text(encoding="utf-8"), person_text)
        self.assertEqual(pending_pages(ws), [PAGE_REL])
        repair_doc = json.loads(layout.path("repair_state").read_text(encoding="utf-8"))
        self.assertIsNone(repair_doc["pending"][PAGE_REL]["target_sections"])
        self.assertEqual(repair_doc["pending"][PAGE_REL]["base_revision"], RevisionStore(layout).head(PAGE_REL).revision_id)

    def test_commit_job_output_conflict_raises_selection_request(self) -> None:
        ws = self.root / "commit_out"
        ws.mkdir()
        server, base_rev, _ = _seed_stage3_workspace(ws, job_id="wave:co:0")
        layout = layout_for(ws)
        layout.path("canonical_ledger").write_text(json.dumps({"normative_clauses": []}), encoding="utf-8")
        svc = Stage3WaveAuthoringService(
            ws,
            lease_mgr=server.lease_manager,
            contracts_repo=ContractRepository(REPO_ROOT),
            asset_resolver=AssetResolver(REPO_ROOT, plugin_root=REPO_ROOT),
        )
        node = {"path": PAGE_REL, "owner_skill": "system-architect-agent", "page_class": "system_overview"}
        with (
            mock.patch.object(svc, "resolve_template_identity", return_value="output-template-system-overview.md"),
            mock.patch.object(svc.context_broker, "resolve_leaf_context", return_value={"sources": []}),
        ):
            job = svc.prepare_wave(server.fsm.ensure_run_id(), "w9", [node])[0]

        person_text = BASE_DOC.replace("Base purpose line 1.\n", "Person direct commit conflict.\n")
        worker_text = BASE_DOC.replace("Base purpose line 1.\n", "Worker direct commit conflict.\n")
        (ws / PAGE_REL).write_text(person_text, encoding="utf-8", newline="")
        with self.assertRaises(PipelineError) as ctx:
            svc.commit_job_output(job, worker_text)
        pid = ctx.exception.details["proposal_id"]
        open_reqs = InteractionService(ws).open_requests()
        self.assertEqual(len(open_reqs), 1)
        self.assertEqual(open_reqs[0]["type"], "SELECTION")
        self.assertEqual(open_reqs[0]["question_id"], f"proposal_conflict:{pid}")
        self.assertEqual(RevisionStore(layout).head(PAGE_REL).parent, base_rev)


if __name__ == "__main__":
    unittest.main()
