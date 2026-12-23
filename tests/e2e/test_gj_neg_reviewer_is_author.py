"""GJ-NEG-04: a review job completed by an author or missing reviewer is refused with no writes (P06-26, SPEC_03 S03.4, SPEC_05 S05.5)."""

from __future__ import annotations

import dataclasses
import json
import unittest
from pathlib import Path
from typing import Any

from architect_framework.application.documents.revisions import RevisionStore
from architect_framework.application.stages.stage4_lineage import LINEAGE_SCHEMA, CriticLineage
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SecurityError
from tests.e2e.host_driver import HostDriver, ToolError
from tests.e2e.neg_support import NegativeJourney, run_state_digest

PASS_PAYLOAD: dict[str, Any] = {
    "schema_version": "ReviewCriticResult/v1",
    "status": "COMPLETED",
    "target_page": "architecture/",
    "verdict": "PASS",
    "findings": [],
}


class ReviewerIsAuthorTests(NegativeJourney):
    def at_stage4(self) -> HostDriver:
        driver = self.new_driver()
        steps = driver.drive(goal="document this project", max_steps=30, stop_states=("STAGE4_VERIFICATION_AND_JEV",))
        self.assertEqual(steps[-1].state, "STAGE4_VERIFICATION_AND_JEV")
        return driver

    def _mint_review_lease(self, driver: HostDriver, agent_id: str) -> dict[str, Any]:
        layout = layout_for(self.project)
        scopes = [layout.rel("reviews_dir") + "/", layout.rel("job_file", name="review_critic")]
        run_id = driver.server.fsm.ensure_run_id()
        ticket = driver.server.lease_manager.mint_lease(run_id, "review:critic", agent_id, "", scopes)
        return dataclasses.asdict(ticket)

    def _record_page_revision(self, driver: HostDriver, actor: str) -> str:
        page = sorted((self.project / "architecture").rglob("*.md"))[0]
        rel = page.relative_to(self.project).as_posix()
        updated = page.read_text(encoding="utf-8") + f"\n<!-- edited by {actor} -->\n"
        page.write_text(updated, encoding="utf-8")
        store = RevisionStore(layout_for(self.project), driver.server.fsm.ensure_run_id())
        store.record(rel, updated, actor=actor, reason="author revision")
        return rel

    def test_review_completed_by_author_is_refused_with_no_writes(self) -> None:
        driver = self.at_stage4()
        action = driver.call("architect_run_step")["action"]
        self.assertEqual((action["action"], action["job_id"]), ("DISPATCH", "review:critic"))
        self.assertEqual(action["target_agent"], "spec-critic-agent")
        wave_author = CriticLineage(self.project).author_agent_id()
        self.assertNotEqual(action["target_agent"], wave_author)

        before = run_state_digest(self.project)
        lineage_file = layout_for(self.project).path("critic_lineage")
        job_file = layout_for(self.project).path("job_file", name="review_critic")
        job_before = job_file.read_bytes() if job_file.exists() else None

        # 1. Completing with the dispatched critic lease while claiming the author agent id is refused.
        with self.assertRaises(ToolError) as mismatched:
            driver.call(
                "architect_job_complete",
                job_id="review:critic",
                agent_id=wave_author,
                payload=PASS_PAYLOAD,
                lease_token=action["lease"],
            )
        self.assertIn("ERR-UNAUTHORIZED-WRITE", mismatched.exception.message)
        self.assertFalse(lineage_file.exists())
        self.assertEqual(job_file.read_bytes() if job_file.exists() else None, job_before)
        self.assertEqual(run_state_digest(self.project), before)

        # 2. Even with a lease minted for the author id, S05.5 step 5 refuses before any file write.
        author_lease = self._mint_review_lease(driver, wave_author)
        with self.assertRaises(ToolError) as rubber_stamp:
            driver.call(
                "architect_job_complete",
                job_id="review:critic",
                agent_id=wave_author,
                payload=PASS_PAYLOAD,
                lease_token=author_lease,
            )
        self.assertIn("ERR-RUBBER-STAMP-DETECTED", rubber_stamp.exception.message)
        self.assertFalse(lineage_file.exists())
        self.assertEqual(
            job_file.read_bytes() if job_file.exists() else None,
            job_before,
            "S05.5 step 5 failure must stop before writing job output",
        )
        self.assertEqual(run_state_digest(self.project), before)

        with self.assertRaises(ToolError) as finalize_err:
            driver.call("architect_run_finalize")
        self.assertIn("ERR-CRITIC-RESULT-MISSING", finalize_err.exception.message)
        self.assertFalse((self.project / ".aaf" / "completion-receipt.json").exists())

        # 3. Stepping again dispatches a fresh distinct critic lease, completes, and records lineage.
        fresh = driver.call("architect_run_step")["action"]
        self.assertEqual((fresh["action"], fresh["job_id"], fresh["target_agent"]), ("DISPATCH", "review:critic", "spec-critic-agent"))
        accepted = driver.call(
            "architect_job_complete",
            job_id="review:critic",
            agent_id=fresh["target_agent"],
            payload=PASS_PAYLOAD,
            lease_token=fresh["lease"],
        )
        self.assertEqual(accepted["status"], "ACCEPTED")
        self.assertEqual(accepted["critic"]["status"], "PASSED")
        lineage = json.loads(lineage_file.read_text(encoding="utf-8"))
        self.assertEqual(lineage["attempts"][-1]["agent_id"], "spec-critic-agent")
        self.assertEqual(lineage["attempts"][-1]["verdict"], "PASS")
        driver.call("architect_run_step")
        done = driver.call("architect_run_finalize")
        self.assertEqual(done["state"], "FINALIZED_DONE")

    def test_review_by_distinct_page_revision_author_is_refused(self) -> None:
        driver = self.at_stage4()
        self._record_page_revision(driver, "domain-specialist-author")
        self.assertIn("domain-specialist-author", CriticLineage(self.project).author_agent_ids())

        lineage_file = layout_for(self.project).path("critic_lineage")
        job_file = layout_for(self.project).path("job_file", name="review_critic")
        specialist_lease = self._mint_review_lease(driver, "domain-specialist-author")

        with self.assertRaises(ToolError) as refused:
            driver.call(
                "architect_job_complete",
                job_id="review:critic",
                agent_id="domain-specialist-author",
                payload=PASS_PAYLOAD,
                lease_token=specialist_lease,
            )
        self.assertIn("ERR-RUBBER-STAMP-DETECTED", refused.exception.message)
        self.assertFalse(lineage_file.exists())
        self.assertFalse(job_file.exists())

        # If spec-critic-agent itself authored a page, even the default critic is refused.
        self._record_page_revision(driver, "spec-critic-agent")
        with self.assertRaises(SecurityError) as self_review:
            CriticLineage(self.project).accept("review:critic", "spec-critic-agent", PASS_PAYLOAD)
        self.assertEqual(self_review.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        self.assertFalse(lineage_file.exists())

    def test_assert_reviewer_allowed_refuses_page_author_and_missing_reviewer(self) -> None:
        driver = self.at_stage4()
        self._record_page_revision(driver, "page-author-2")
        critic = CriticLineage(self.project)

        for bad_reviewer in ("page-author-2", "", "   "):
            with self.assertRaises(SecurityError, msg=f"reviewer={bad_reviewer!r}") as critic_err:
                critic.assert_reviewer_allowed(bad_reviewer)
            self.assertEqual(critic_err.exception.code, "ERR-RUBBER-STAMP-DETECTED")

    def test_missing_reviewer_is_refused_and_never_passes(self) -> None:
        driver = self.at_stage4()
        action = driver.call("architect_run_step")["action"]
        lineage_file = layout_for(self.project).path("critic_lineage")
        job_file = layout_for(self.project).path("job_file", name="review_critic")
        job_before = job_file.read_bytes() if job_file.exists() else None

        with self.assertRaises(ToolError) as err:
            driver.call(
                "architect_job_complete",
                job_id="review:critic",
                agent_id="",
                payload=PASS_PAYLOAD,
                lease_token=action["lease"],
            )
        self.assertTrue("ERR-UNAUTHORIZED-WRITE" in err.exception.message or "ERR-RUBBER-STAMP-DETECTED" in err.exception.message)
        self.assertFalse(lineage_file.exists())
        self.assertEqual(job_file.read_bytes() if job_file.exists() else None, job_before)

        for blank in ("", "   "):
            with self.assertRaises(SecurityError) as ctx:
                CriticLineage(self.project).accept("review:critic", blank, PASS_PAYLOAD)
            self.assertEqual(ctx.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        self.assertFalse(lineage_file.exists())
        self.assertEqual(CriticLineage(self.project).status()["state"], "NEEDS_CRITIC")

        with self.assertRaises(ToolError) as finalize_err:
            driver.call("architect_run_finalize")
        self.assertIn("ERR-CRITIC-RESULT-MISSING", finalize_err.exception.message)

    def test_lineage_pass_without_reviewer_or_by_author_never_finalizes(self) -> None:
        driver = self.at_stage4()
        critic = CriticLineage(self.project)
        lineage_file = layout_for(self.project).path("critic_lineage")
        lineage_file.parent.mkdir(parents=True, exist_ok=True)
        wave_author = critic.author_agent_id()

        for bad_agent in ("", "   ", wave_author):
            record = {
                "schema_version": LINEAGE_SCHEMA,
                "attempts": [
                    {
                        "attempt": 1,
                        "parent_attempt": None,
                        "triggered_by": [],
                        "verdict": "PASS",
                        "findings": [],
                        "agent_id": bad_agent,
                        "pages_digest": critic.pages_digest(),
                        "recorded_at": "2026-11-26T00:00:00+00:00",
                    }
                ],
            }
            lineage_file.write_text(json.dumps(record, indent=2), encoding="utf-8")
            self.assertEqual(critic.status()["state"], "NEEDS_CRITIC")
            with self.assertRaises(ToolError, msg=f"agent_id={bad_agent!r}") as finalize_err:
                driver.call("architect_run_finalize")
            self.assertIn("ERR-CRITIC-RESULT-MISSING", finalize_err.exception.message)
            self.assertFalse((self.project / ".aaf" / "completion-receipt.json").exists())


class CriticLineageIdentityTests(unittest.TestCase):
    """Direct Stage 4 verification of S03.4 and S05.5 step 5 on materialized Stage 0..3 evidence."""

    def _stage4_server(self) -> tuple[Any, Path]:
        import tempfile
        from architect_framework.application import ports as app_ports
        from architect_framework.infrastructure.contracts.repository import ContractRepository
        from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
        from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
        from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer
        from tests.e2e_support import materialize_valid_pipeline_evidence

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ws = Path(tmp.name)
        repo_root = Path(__file__).resolve().parents[2]
        contracts_repo = ContractRepository(repo_root)
        gateway = UnifiedJevGateway()
        fc = FrameCatalog(ws, plugin_root=repo_root)
        prev = app_ports.bind_ports(frame_catalog=fc)
        try:
            materialize_valid_pipeline_evidence(
                ws,
                contracts_repo=contracts_repo,
                jev_gateway=gateway,
                frame_catalog=fc,
                asset_resolver=AssetResolver(ws, plugin_root=repo_root),
                run_id="run-neg04",
            )
        finally:
            if prev.get("frame_catalog") is not None:
                app_ports.bind_ports(frame_catalog=prev["frame_catalog"])
        server = ArchitectMcpServer(ws, contracts_dir=repo_root / "contracts", harness="dsh")
        server.set_role("leader")
        for target in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
            "STAGE4_VERIFICATION_AND_JEV",
        ):
            server.fsm.transition_to(target, "advance to stage4", expected_version=server.fsm.state_version)
        return server, ws

    def _mint_review_lease(self, server: Any, agent_id: str, ws: Path) -> dict[str, Any]:
        layout = layout_for(ws)
        scopes = [layout.rel("reviews_dir") + "/", layout.rel("job_file", name="review_critic")]
        ticket = server.lease_manager.mint_lease(server.fsm.ensure_run_id(), "review:critic", agent_id, "", scopes)
        return dataclasses.asdict(ticket)

    def test_stage4_refuses_author_and_missing_reviewer_before_writes(self) -> None:
        server, ws = self._stage4_server()
        layout = layout_for(ws)
        lineage_file = layout.path("critic_lineage")
        job_file = layout.path("job_file", name="review_critic")

        # RevisionStore author is recognized alongside wave target_agent and tree-preview owner_skill.
        page = sorted((ws / "architecture").rglob("*.md"))[0]
        rel = page.relative_to(ws).as_posix()
        updated = page.read_text(encoding="utf-8") + "\n<!-- revision by domain-author -->\n"
        page.write_text(updated, encoding="utf-8")
        RevisionStore(layout, server.fsm.ensure_run_id()).record(rel, updated, actor="domain-author", reason="update")

        critic = CriticLineage(ws, server.contracts_repo)
        authors = critic.author_agent_ids()
        self.assertIn(critic.author_agent_id(), authors)
        self.assertIn("domain-author", authors)

        # S05.5 step 5: completing review:critic with author identity (or empty agent_id) fails before writing job_file.
        for bad_agent, expected_code in (
            ("domain-author", "ERR-RUBBER-STAMP-DETECTED"),
            (critic.author_agent_id(), "ERR-RUBBER-STAMP-DETECTED"),
        ):
            lease = self._mint_review_lease(server, bad_agent, ws)
            with self.assertRaises(SecurityError) as exc:
                server.architect_job_complete(
                    job_id="review:critic",
                    agent_id=bad_agent,
                    payload=PASS_PAYLOAD,
                    lease_token=lease,
                )
            self.assertEqual(exc.exception.code, expected_code)
            self.assertFalse(lineage_file.exists())
            self.assertFalse(job_file.exists())

        # Missing reviewer agent_id with a valid critic lease is refused (never falls back to ticket.agent_id).
        critic_lease = self._mint_review_lease(server, "spec-critic-agent", ws)
        with self.assertRaises(SecurityError) as missing_exc:
            server.architect_job_complete(
                job_id="review:critic",
                agent_id="",
                payload=PASS_PAYLOAD,
                lease_token=critic_lease,
            )
        self.assertEqual(missing_exc.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertFalse(lineage_file.exists())
        self.assertFalse(job_file.exists())

        # Missing reviewer or author in lineage JSON never yields PASSED or lets finalize sign.
        lineage_file.parent.mkdir(parents=True, exist_ok=True)
        for bad_recorded in ("", "domain-author"):
            lineage_file.write_text(
                json.dumps(
                    {
                        "schema_version": LINEAGE_SCHEMA,
                        "attempts": [
                            {
                                "attempt": 1,
                                "parent_attempt": None,
                                "triggered_by": [],
                                "verdict": "PASS",
                                "findings": [],
                                "agent_id": bad_recorded,
                                "pages_digest": critic.pages_digest(),
                                "recorded_at": "2026-11-26T00:00:00+00:00",
                            }
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            self.assertEqual(critic.status()["state"], "NEEDS_CRITIC")
            with self.assertRaises(Exception) as fin_err:
                server.architect_run_finalize()
            self.assertIn("ERR-CRITIC-RESULT-MISSING", str(fin_err.exception))
            self.assertFalse((ws / ".aaf" / "completion-receipt.json").exists())

        # Removing invalid lineage and completing with distinct spec-critic-agent records lineage.
        lineage_file.unlink()
        ok = server.architect_job_complete(
            job_id="review:critic",
            agent_id="spec-critic-agent",
            payload=PASS_PAYLOAD,
            lease_token=critic_lease,
        )
        self.assertEqual(ok["status"], "ACCEPTED")
        self.assertEqual(ok["critic"]["status"], "PASSED")
        saved = json.loads(lineage_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["attempts"][-1]["agent_id"], "spec-critic-agent")
        critic = CriticLineage(ws, server.contracts_repo)
        with self.assertRaises(SecurityError) as err_author:
            critic.assert_reviewer_allowed("domain-author")
        self.assertEqual(err_author.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        with self.assertRaises(SecurityError) as err_empty:
            critic.assert_reviewer_allowed("")
        self.assertEqual(err_empty.exception.code, "ERR-RUBBER-STAMP-DETECTED")

    def test_consistency_review_and_step05_enforce_raw_agent_and_tree_owners(self) -> None:
        from architect_framework.interfaces.mcp.tools_jobs_checks import build_lease_ticket
        from architect_framework.interfaces.mcp.tools_jobs_order import _step05_check_identity

        server, ws = self._stage4_server()
        layout = layout_for(ws)
        preview_path = layout.path("tree_preview")
        preview = json.loads(preview_path.read_text(encoding="utf-8"))
        target_page = sorted((ws / "architecture").rglob("*.md"))[0].relative_to(ws).as_posix()
        for node in preview.get("nodes") or []:
            if isinstance(node, dict) and node.get("path") == target_page:
                node["owner_skill"] = "tree-node-author"
                break
        preview_path.write_text(json.dumps(preview, indent=2), encoding="utf-8")

        critic = CriticLineage(ws, server.contracts_repo)
        self.assertIn("tree-node-author", critic.author_agent_ids())
        for bad in ("tree-node-author", "Tree-Node-Author", "System-Architect-Agent"):
            with self.assertRaises(SecurityError) as c_err:
                critic.assert_reviewer_allowed(bad)
            self.assertEqual(c_err.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        # Case-insensitive wave author is also refused by CriticLineage.accept without writes.
        with self.assertRaises(SecurityError) as ci_accept:
            critic.accept("review:critic", "System-Architect-Agent", PASS_PAYLOAD)
        self.assertEqual(ci_accept.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        self.assertFalse(layout.path("critic_lineage").exists())

        # review:consistency refuses tree_preview owner_skill with zero writes.
        cons_job_file = layout.path("job_file", name="review_consistency")
        scopes = [layout.rel("reviews_dir") + "/", layout.rel("job_file", name="review_consistency")]
        run_id = server.fsm.ensure_run_id()
        tree_author_lease = dataclasses.asdict(
            server.lease_manager.mint_lease(run_id, "review:consistency", "tree-node-author", "", scopes)
        )
        with self.assertRaises(SecurityError) as cons_err:
            server.architect_job_complete(
                job_id="review:consistency",
                agent_id="tree-node-author",
                payload={"status": "COMPLETED"},
                lease_token=tree_author_lease,
            )
        self.assertEqual(cons_err.exception.code, "ERR-RUBBER-STAMP-DETECTED")
        self.assertFalse(cons_job_file.exists())

        # Non-mutating review calls with blank or author agent_id never return ACCEPTED.
        for review_job in ("review:critic", "review:consistency"):
            for bad_agent in ("", "   ", "tree-node-author", "System-Architect-Agent"):
                with self.assertRaises(SecurityError) as inert_err:
                    server.architect_job_complete(job_id=review_job, agent_id=bad_agent, pages={})
                self.assertEqual(inert_err.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        # Direct Step 5 identity check refuses blank agent_id instead of falling back to ticket.agent_id.
        critic_lease = self._mint_review_lease(server, "spec-critic-agent", ws)
        ticket = build_lease_ticket(critic_lease)
        for blank in ("", "   "):
            with self.assertRaises(SecurityError) as step5_err:
                _step05_check_identity(server, "review:critic", blank, ticket, None, False, run_id)
            self.assertEqual(step5_err.exception.code, "ERR-RUBBER-STAMP-DETECTED")

        # Distinct consistency auditor succeeds.
        auditor_lease = dataclasses.asdict(
            server.lease_manager.mint_lease(run_id, "review:consistency", "consistency-auditor-agent", "", scopes)
        )
        cons_ok = server.architect_job_complete(
            job_id="review:consistency",
            agent_id="consistency-auditor-agent",
            payload={"status": "COMPLETED"},
            lease_token=auditor_lease,
        )
        self.assertEqual(cons_ok["status"], "ACCEPTED")
        self.assertTrue(cons_job_file.exists())


if __name__ == "__main__":
    unittest.main()
