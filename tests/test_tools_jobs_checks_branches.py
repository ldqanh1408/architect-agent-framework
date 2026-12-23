"""Branch tests for tools_jobs_checks.py refusal paths (CF-32 / P06-61)."""

from __future__ import annotations

import dataclasses
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import architect_framework
from architect_framework.application.kernel.key_provider import KeyProvider
from architect_framework.application.kernel.lease_manager import LeaseManager, LeaseTicket
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import LeaseError, PipelineError, SchemaError, SecurityError, StateCorruptError
from architect_framework.interfaces.mcp.http_limits import MAX_PAGE_BYTES, MAX_PAGES_PER_CALL
from architect_framework.interfaces.mcp.server import ArchitectMcpServer
from architect_framework.interfaces.mcp.tools_jobs_checks import (
    build_lease_ticket,
    step04_verify_lease_readonly,
    step06_check_paths,
    step07_check_sizes,
    step08_check_content,
)
from tests.lease_test_support import mint_lease_token

REPO_ROOT = Path(architect_framework.__file__).resolve().parents[1]
SYNTHETIC_SECRET = "api_key='" + ("ab12cd34" * 5) + "'"


def _signed_ticket_dict(
    key_provider: KeyProvider,
    *,
    run_id: str = "run-1",
    job_id: str = "wave:batch_1",
    agent_id: str = "worker-a",
    charter_hash: str = "sha256-ch",
    write_scopes: list[str] | None = None,
    issued_at: float = 1000.0,
    expires_at: float = 2000.0,
    attempt: int | None = 1,
) -> dict[str, Any]:
    unsigned = LeaseTicket(
        run_id=run_id,
        job_id=job_id,
        agent_id=agent_id,
        charter_hash=charter_hash,
        write_scopes=list(write_scopes or ["architecture/**"]),
        issued_at=issued_at,
        expires_at=expires_at,
        signature="",
        attempt=attempt,
    )
    sig = key_provider.sign(unsigned.payload_bytes())
    return dataclasses.asdict(dataclasses.replace(unsigned, signature=sig))


class TestBuildLeaseTicketBranches(unittest.TestCase):
    def test_rejects_non_mapping_token(self) -> None:
        with self.assertRaises(SecurityError) as ctx:
            build_lease_ticket(["not", "a", "mapping"])  # type: ignore[arg-type]
        self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_rejects_non_finite_timestamps(self) -> None:
        for bad_ts in (float("nan"), float("inf"), "123", True):
            with self.subTest(bad_ts=bad_ts):
                with self.assertRaises(SecurityError) as ctx:
                    build_lease_ticket({"issued_at": bad_ts, "expires_at": 10.0})
                self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_rejects_malformed_write_scopes_and_charter_hash(self) -> None:
        for bad_scopes in ("architecture/**", b"architecture/**", [123]):
            with self.subTest(bad_scopes=bad_scopes):
                with self.assertRaises(SecurityError) as ctx:
                    build_lease_ticket({"issued_at": 1.0, "expires_at": 2.0, "write_scopes": bad_scopes})
                self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        for bad_charter in (123, "abc\x00def"):
            with self.subTest(bad_charter=bad_charter):
                with self.assertRaises(SecurityError) as ctx:
                    build_lease_ticket({"issued_at": 1.0, "expires_at": 2.0, "charter_hash": bad_charter})
                self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")


class TestStep04InMemoryLeaseBranches(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-memlease-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()
        self.kp = KeyProvider.get_run_key()
        self.now = 1000.0
        self.mgr = LeaseManager(self.kp, store=None, clock=lambda: self.now)
        self.tools = SimpleNamespace(workspace_root=self.ws, lease_manager=self.mgr)

    def _mint(self, job_id: str = "wave:m1", agent_id: str = "worker-a", duration: float = 60.0) -> dict[str, Any]:
        ticket = self.mgr.mint_lease(
            run_id="run-mem",
            job_id=job_id,
            agent_id=agent_id,
            charter_hash="sha256-c",
            write_scopes=["architecture/**"],
            duration_seconds=duration,
        )
        return dataclasses.asdict(ticket)

    def test_in_memory_happy_path_and_revoked_and_expired(self) -> None:
        tok = self._mint("wave:m1")
        verified = step04_verify_lease_readonly(self.tools, tok, "worker-a", "wave:m1", None)
        self.assertEqual(verified.job_id, "wave:m1")

        # Expired
        exp_tok = self._mint("wave:m-exp", duration=-5.0)
        with self.assertRaises(LeaseError) as exp_ctx:
            step04_verify_lease_readonly(self.tools, exp_tok, "worker-a", "wave:m-exp", None)
        self.assertEqual(exp_ctx.exception.code, "ERR-LEASE-EXPIRED")

        # Revoked
        self.mgr.revoke("wave:m1")
        with self.assertRaises(LeaseError) as rev_ctx:
            step04_verify_lease_readonly(self.tools, tok, "worker-a", "wave:m1", None)
        self.assertEqual(rev_ctx.exception.code, "ERR-LEASE-EXPIRED")

    def test_in_memory_unissued_stale_attempt_superseded_and_replay(self) -> None:
        # Validly signed ticket whose job_id was never issued by this LeaseManager
        unissued = _signed_ticket_dict(self.kp, job_id="wave:never-issued", issued_at=1000.0, expires_at=1100.0)
        with self.assertRaises(LeaseError) as unissued_ctx:
            step04_verify_lease_readonly(self.tools, unissued, "worker-a", "wave:never-issued", None)
        self.assertEqual(unissued_ctx.exception.code, "ERR-LEASE-STALE")

        # Stale attempt after re-minting same job_id
        tok1 = self._mint("wave:m2")
        tok2 = self._mint("wave:m2")
        with self.assertRaises(LeaseError) as stale_ctx:
            step04_verify_lease_readonly(self.tools, tok1, "worker-a", "wave:m2", None)
        self.assertEqual(stale_ctx.exception.code, "ERR-LEASE-STALE")

        # Ticket attempt behind job_record["attempt"]
        with self.assertRaises(LeaseError) as old_rec_ctx:
            step04_verify_lease_readonly(self.tools, tok2, "worker-a", "wave:m2", None, job_record={"attempt": 99})
        self.assertEqual(old_rec_ctx.exception.code, "ERR-LEASE-STALE")

        # Superseded signature (attempt=None skips attempt comparison and hits latest_sig mismatch)
        superseded = _signed_ticket_dict(
            self.kp,
            run_id="run-mem",
            job_id="wave:m2",
            agent_id="worker-a",
            charter_hash="sha256-other",
            issued_at=1000.0,
            expires_at=1060.0,
            attempt=None,
        )
        with self.assertRaises(LeaseError) as sup_ctx:
            step04_verify_lease_readonly(self.tools, superseded, "worker-a", "wave:m2", None)
        self.assertEqual(sup_ctx.exception.code, "ERR-LEASE-STALE")

        # Replay after consumption
        ticket2 = build_lease_ticket(tok2)
        self.mgr.verify_lease(ticket2, claimed_agent_id="worker-a", claimed_job_id="wave:m2")
        with self.assertRaises(LeaseError) as replay_ctx:
            step04_verify_lease_readonly(self.tools, tok2, "worker-a", "wave:m2", None)
        self.assertEqual(replay_ctx.exception.code, "ERR-LEASE-REPLAY")


class TestStep04StoreBackedAndSteps06To08Branches(unittest.TestCase):
    def setUp(self) -> None:
        KeyProvider.reset()
        self.addCleanup(KeyProvider.reset)
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-cf32-checks-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name).resolve()
        self.server = ArchitectMcpServer(self.ws, contracts_dir=REPO_ROOT / "contracts")
        self.tools = self.server

    def test_step04_store_backed_refusal_branches(self) -> None:
        tok = mint_lease_token(self.server, job_id="wave:s1", agent_id="worker-a", run_id="run-1")

        # Empty/invalid required fields
        with self.assertRaises(SecurityError) as bad_field:
            step04_verify_lease_readonly(self.tools, {**tok, "run_id": "  "}, "worker-a", "wave:s1", {})
        self.assertEqual(bad_field.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Agent mismatch
        with self.assertRaises(SecurityError) as bad_agent:
            step04_verify_lease_readonly(self.tools, tok, "worker-b", "wave:s1", None)
        self.assertEqual(bad_agent.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Job ID mismatch
        with self.assertRaises(SecurityError) as bad_job:
            step04_verify_lease_readonly(self.tools, tok, "worker-a", "wave:other", None)
        self.assertEqual(bad_job.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Forged signature
        with self.assertRaises(SecurityError) as forged:
            step04_verify_lease_readonly(
                self.tools, {**tok, "signature": "0" * len(tok["signature"])}, "worker-a", "wave:s1", None
            )
        self.assertEqual(forged.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Missing lease record in store map
        with self.assertRaises(LeaseError) as missing_rec:
            step04_verify_lease_readonly(self.tools, tok, "worker-a", "wave:s1", {})
        self.assertEqual(missing_rec.exception.code, "ERR-LEASE-STALE")

        valid_record = {
            "run_id": tok["run_id"],
            "agent_id": tok["agent_id"],
            "signature": tok["signature"],
            "attempt": tok["attempt"],
            "status": "active",
            "issued_at": tok["issued_at"],
            "expires_at": tok["expires_at"],
        }

        # Run ID mismatch in store record
        with self.assertRaises(SecurityError) as bad_run:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "run_id": "run-other"}}
            )
        self.assertEqual(bad_run.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Agent mismatch in store record
        with self.assertRaises(SecurityError) as bad_rec_agent:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "agent_id": "other-worker"}}
            )
        self.assertEqual(bad_rec_agent.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Superseded signature in store record
        with self.assertRaises(LeaseError) as bad_sig:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "signature": "newer-sig"}}
            )
        self.assertEqual(bad_sig.exception.code, "ERR-LEASE-STALE")

        # Stale attempt in store record
        with self.assertRaises(LeaseError) as bad_att:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "attempt": 99}}
            )
        self.assertEqual(bad_att.exception.code, "ERR-LEASE-STALE")

        # Ticket attempt behind job_record["attempt"]
        with self.assertRaises(LeaseError) as bad_job_att:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": valid_record}, job_record={"attempt": 99}
            )
        self.assertEqual(bad_job_att.exception.code, "ERR-LEASE-STALE")

        # Revoked status
        with self.assertRaises(LeaseError) as revoked:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "status": "revoked"}}
            )
        self.assertEqual(revoked.exception.code, "ERR-LEASE-EXPIRED")

        # Used status (replay)
        with self.assertRaises(LeaseError) as used:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "status": "used"}}
            )
        self.assertEqual(used.exception.code, "ERR-LEASE-REPLAY")

        # Corrupt timestamps in store record -> StateCorruptError
        with self.assertRaises(StateCorruptError) as corrupt:
            step04_verify_lease_readonly(
                self.tools, tok, "worker-a", "wave:s1", {"wave:s1": {**valid_record, "issued_at": "corrupt"}}
            )
        self.assertEqual(corrupt.exception.code, "ERR-STATE-CORRUPT")

        # Expired timestamps in store record -> ERR-LEASE-EXPIRED
        with self.assertRaises(LeaseError) as expired_store:
            step04_verify_lease_readonly(
                self.tools,
                tok,
                "worker-a",
                "wave:s1",
                {"wave:s1": {**valid_record, "issued_at": 1.0, "expires_at": 2.0}},
            )
        self.assertEqual(expired_store.exception.code, "ERR-LEASE-EXPIRED")

    def test_step06_check_paths_rejects_unsafe_control_and_out_of_target_paths(self) -> None:
        tok = mint_lease_token(self.server, job_id="wave:p1", agent_id="worker-a", scopes=["architecture/**", ".aaf/**"])
        ticket = build_lease_ticket(tok)

        for unsafe in ("", "architecture/a\x00.md", "/architecture/a.md", "C:architecture/a.md", "architecture/../evil.md"):
            with self.subTest(unsafe=unsafe):
                with self.assertRaises(SecurityError) as ctx:
                    step06_check_paths(self.tools, "wave:p1", "wave_p1", {unsafe: "x"}, ticket, None, False)
                self.assertEqual(ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Control path other than own result.json is refused even when scope includes .aaf/**
        with self.assertRaises(SecurityError) as ctrl_ctx:
            step06_check_paths(self.tools, "wave:p1", "wave_p1", {".aaf/state.json": "{}"}, ticket, None, False)
        self.assertEqual(ctrl_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Exact target_paths mismatch under S05 job record
        job_rec = {"write_scopes": ["architecture/**"], "target_paths": ["architecture/allowed.md"]}
        with self.assertRaises(SecurityError) as target_ctx:
            step06_check_paths(
                self.tools,
                "wave:p1",
                "wave_p1",
                {"architecture/other.md": "# Other\n"},
                ticket,
                job_rec,
                True,
            )
        self.assertEqual(target_ctx.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_step06_unchanged_job_replay_helper_allows_only_same_job_unchanged_page(self) -> None:
        # Commit architecture/a.md under wave:r1 so it is authored and has a committed digest for wave:r1.
        tok = mint_lease_token(self.server, job_id="wave:r1", agent_id="worker-a", scopes=["architecture/a.md"])
        content = "# Page A\n\nBody.\n"
        res = self.server.architect_job_complete(
            job_id="wave:r1",
            agent_id="worker-a",
            pages={"architecture/a.md": content},
            lease_token=tok,
        )
        self.assertEqual(res["status"], "ACCEPTED")

        # Narrow scope excluding architecture/a.md: unchanged replay for SAME job_id without idempotency_key passes.
        narrow_tok = mint_lease_token(self.server, job_id="wave:r1", agent_id="worker-a", scopes=["architecture/b.md"])
        narrow_ticket = build_lease_ticket(narrow_tok)
        files = step06_check_paths(
            self.tools, "wave:r1", "wave_r1", {"architecture/a.md": content}, narrow_ticket, None, False
        )
        self.assertEqual(files, {"architecture/a.md": content})

        # Different job_id attempting the same out-of-scope replay is rejected.
        other_tok = mint_lease_token(self.server, job_id="wave:r2", agent_id="worker-a", scopes=["architecture/b.md"])
        other_ticket = build_lease_ticket(other_tok)
        with self.assertRaises(SecurityError) as diff_job:
            step06_check_paths(
                self.tools, "wave:r2", "wave_r2", {"architecture/a.md": content}, other_ticket, None, False
            )
        self.assertEqual(diff_job.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Authored page whose commit journal entry is missing is also rejected.
        layout_for(self.ws).path("commit_journal").unlink()
        with self.assertRaises(SecurityError) as no_journal:
            step06_check_paths(
                self.tools, "wave:r1", "wave_r1", {"architecture/a.md": content}, narrow_ticket, None, False
            )
        self.assertEqual(no_journal.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_step07_check_sizes_enforces_page_size_and_page_count_limits(self) -> None:
        texts = step07_check_sizes({"architecture/ok.md": "# ok\n"}, {"status": "COMPLETED"})
        self.assertIn("payload", texts)

        with self.assertRaises(SecurityError) as oversized:
            step07_check_sizes({"architecture/big.md": "x" * (MAX_PAGE_BYTES + 1)}, None)
        self.assertEqual(oversized.exception.code, "ERR-CONTENT-TOO-LARGE")

        too_many = {f"architecture/p{i}.md": "ok" for i in range(MAX_PAGES_PER_CALL + 1)}
        with self.assertRaises(SecurityError) as count_ctx:
            step07_check_sizes(too_many, None)
        self.assertEqual(count_ctx.exception.code, "ERR-CONTENT-TOO-LARGE")

    def test_step08_check_content_secret_critic_frontmatter_and_form_refusals(self) -> None:
        # Secret in page content
        with self.assertRaises(SecurityError) as secret_ctx:
            step08_check_content(
                self.tools,
                "wave:c1",
                {"architecture/s.md": SYNTHETIC_SECRET},
                {"architecture/s.md": SYNTHETIC_SECRET},
                None,
            )
        self.assertEqual(secret_ctx.exception.code, "ERR-SECRET-IN-ARTIFACT")

        # Advance FSM to STAGE4_VERIFICATION_AND_JEV so critic job is pending for step08 validation
        for state in (
            "STAGE0_PROBING",
            "STAGE1_HARVESTING",
            "STAGE2_TREE_PROPOSED",
            "STAGE2_AWAITING_TREE_APPROVAL",
            "STAGE3_WAVE_AUTHORING",
            "STAGE4_VERIFICATION_AND_JEV",
        ):
            self.server.fsm.transition_to(
                state,
                "advance for critic check",
                expected_version=self.server.fsm.state_version,
            )

        # Malformed critic payload
        bad_critic = {"schema_version": "ReviewCriticResult/v1", "status": "COMPLETED", "verdict": "MAYBE", "findings": []}
        with self.assertRaises(SchemaError) as bad_verdict:
            step08_check_content(self.tools, "review:critic", {}, {}, bad_critic)
        self.assertEqual(bad_verdict.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        # FAIL critic payload naming a non-existent page
        fail_unknown = {
            "schema_version": "ReviewCriticResult/v1",
            "status": "COMPLETED",
            "verdict": "FAIL",
            "findings": [
                {
                    "severity": "major",
                    "error_code": "ERR-MISSING",
                    "message": "missing section",
                    "target_page": "architecture/nonexistent.md",
                }
            ],
        }
        with self.assertRaises(SchemaError) as fail_ctx:
            step08_check_content(self.tools, "review:critic", {}, {}, fail_unknown)
        self.assertEqual(fail_ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

        # Unclosed YAML frontmatter -> ERR-PAGE-STRUCTURE
        bad_fm = "---\npage_class: api_contract\n# missing closing fence\n"
        with self.assertRaises(SchemaError) as fm_ctx:
            step08_check_content(
                self.tools,
                "wave:c2",
                {"architecture/api.md": bad_fm},
                {"architecture/api.md": bad_fm},
                None,
            )
        self.assertEqual(fm_ctx.exception.code, "ERR-PAGE-STRUCTURE")

        # Valid frontmatter declaring page_class whose required contract section/fence is missing -> ERR-JOB-RESULT-REJECTED
        invalid_form_page = "---\npage_class: api_contract\n---\n# API\n\n## 1. Overview\nNo contract fence.\n"
        with self.assertRaises(PipelineError) as form_ctx:
            step08_check_content(
                self.tools,
                "wave:c3",
                {"architecture/api.md": invalid_form_page},
                {"architecture/api.md": invalid_form_page},
                None,
            )
        self.assertEqual(form_ctx.exception.code, "ERR-JOB-RESULT-REJECTED")
        self.assertIn("missing_contract_section", str(form_ctx.exception))
        self.assertEqual(form_ctx.exception.details.get("refusal_count"), 1)


if __name__ == "__main__":
    unittest.main()
