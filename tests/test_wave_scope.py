"""P06-20: Stage 3 wave write scopes narrow to exact target page paths + {job_file} (SPEC_05 S05.1, S05.6)."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path

import yaml

from architect_framework.application.dispatch import DispatchPlan
from architect_framework.application.stages.stage3_envelope import (
    assemble_envelope,
    issue_job_lease,
)
from architect_framework.application.stages.stage3_wave import Stage3WaveAuthoringService
from architect_framework.application.workspace_layout import layout_for
from architect_framework.domain.errors import SecurityError
from architect_framework.interfaces.hooks import run_hook
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parents[1]
PAGE_A = "architecture/index.md"
PAGE_B = "architecture/00-plan/source-manifest.md"
NODE_A = {
    "path": PAGE_A,
    "owner_skill": "system-architect-agent",
    "page_class": "overview",
    "source": "skeleton",
}
NODE_B = {
    "path": PAGE_B,
    "owner_skill": "system-architect-agent",
    "page_class": "governance_record",
    "source": "skeleton",
}


def _valid_page_body(service: Stage3WaveAuthoringService, page_class: str, title: str) -> str:
    headings = service.asset_resolver.headings_for_slot({"page_class": page_class})
    return "\n".join([f"# {title}", "", *[f"## {h}\nContent for {h}." for h in headings]]) + "\n"


class WaveScopeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aaf-wave-scope-")
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name) / "ws"
        (self.ws / "docs").mkdir(parents=True)
        (self.ws / "docs" / "spec.md").write_text("# System\n\nOrders service specification.\n", encoding="utf-8")

    def test_wave_dispatch_and_job_record_use_exact_target_paths_not_wildcard(self) -> None:
        fsm = yaml.safe_load((ROOT / "contracts" / "pipeline-fsm.yml").read_text(encoding="utf-8"))
        contract_scopes = fsm["dispatch"]["wave"]["write_scopes"]
        self.assertNotIn("architecture/**", contract_scopes)
        self.assertIn("{job_file}", contract_scopes)

        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        awaited = DispatchPlan(layout_for(self.ws), server.contracts_repo).awaited(
            "wave", {"pages": [PAGE_A, PAGE_B]}
        )
        self.assertEqual(awaited["write_scopes"], [PAGE_A, PAGE_B, ".aaf/jobs/wave_batch_1.json"])
        self.assertNotIn("architecture/**", awaited["write_scopes"])

        lease = issue_job_lease(server.run_service, awaited)
        self.assertEqual(lease["write_scopes"], [PAGE_A, PAGE_B, ".aaf/jobs/wave_batch_1.json"])
        record = json.loads((self.ws / ".aaf" / "jobs" / "wave_batch_1.json").read_text(encoding="utf-8"))
        self.assertEqual(record["write_scopes"], [PAGE_A, PAGE_B, ".aaf/jobs/wave_batch_1.json"])
        self.assertEqual(record["target_paths"], [PAGE_A, PAGE_B])

        with self.assertRaises(SecurityError) as err:
            issue_job_lease(
                server.run_service,
                {
                    **awaited,
                    "write_scopes": ["architecture/**", ".aaf/jobs/wave_batch_1.json"],
                },
            )
        self.assertEqual(err.exception.code, "ERR-UNAUTHORIZED-WRITE")

    def test_worker_writing_sibling_page_refused_at_commit_and_hook(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        service = Stage3WaveAuthoringService(
            self.ws,
            lease_mgr=server.lease_manager,
            contracts_repo=server.contracts_repo,
            asset_resolver=server.asset_resolver,
            frame_catalog=server.frame_catalog,
        )
        jobs = service.prepare_wave("run-wave-scope", "batch_0", [NODE_A, NODE_B])
        job_a, job_b = jobs[0], jobs[1]

        self.assertIn(PAGE_A, job_a.write_scopes)
        self.assertIn(f".aaf/jobs/{job_a.job_id}.json", job_a.write_scopes)
        self.assertNotIn(PAGE_B, job_a.write_scopes)
        self.assertNotIn("architecture/**", job_a.write_scopes)
        self.assertIn(PAGE_B, job_b.write_scopes)
        self.assertNotIn(PAGE_A, job_b.write_scopes)

        # 1. Hook layer (Claude & DSH): job_a worker trying to write job_b's sibling page is denied POL-JOB-SCOPE.
        claude_sibling = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": PAGE_B},
                    "agent_id": "worker-a",
                    "job_id": job_a.job_id,
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual(claude_sibling.code, 2, claude_sibling)
        claude_body = json.loads(claude_sibling.stdout)["hookSpecificOutput"]
        self.assertEqual(claude_body["permissionDecision"], "deny")
        self.assertIn("POL-JOB-SCOPE", claude_body["permissionDecisionReason"])

        dsh_sibling = run_hook(
            "pre-tool-use",
            "dsh",
            json.dumps(
                {
                    "name": "write",
                    "arguments": {"path": PAGE_B},
                    "cwd": str(self.ws),
                    "agent": {"id": "worker-a", "origin": "subagent", "delegationDepth": 1},
                    "jobId": job_a.job_id,
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        dsh_body = json.loads(dsh_sibling.stdout)
        self.assertEqual((dsh_body["decision"], dsh_body["policy_id"]), ("deny", "POL-JOB-SCOPE"))

        claude_own = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": PAGE_A},
                    "agent_id": "worker-a",
                    "job_id": job_a.job_id,
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual((claude_own.code, json.loads(claude_own.stdout)), (0, {}))

        # 2. Commit layer (architect_job_complete): job_a worker handing in sibling page_b is refused.
        with self.assertRaises(SecurityError) as commit_err:
            server.architect_job_complete(
                job_id=job_a.job_id,
                agent_id=job_a.agent_id,
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [PAGE_B]},
                pages={PAGE_B: _valid_page_body(service, "governance_record", "Hijacked Sibling")},
                lease_token=asdict(job_a.lease_ticket),
            )
        self.assertEqual(commit_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertFalse((self.ws / PAGE_B).exists())

        # Re-prepare job_a and verify completing its own target page + job_file succeeds.
        fresh_job_a = service.prepare_wave("run-wave-scope", "batch_0", [NODE_A])[0]
        accepted = server.architect_job_complete(
            job_id=fresh_job_a.job_id,
            agent_id=fresh_job_a.agent_id,
            payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [PAGE_A]},
            pages={PAGE_A: _valid_page_body(service, "overview", "Overview")},
            lease_token=asdict(fresh_job_a.lease_ticket),
        )
        self.assertEqual(accepted["status"], "ACCEPTED")
        self.assertTrue((self.ws / PAGE_A).is_file())
        self.assertTrue((self.ws / ".aaf" / "jobs" / f"{fresh_job_a.job_id}.json").is_file())

        # 3. Dispatched wave:batch_1 job_file (DF-20) also enforces exact target scopes at hook and commit.
        awaited = DispatchPlan(layout_for(self.ws), server.contracts_repo).awaited("wave", {"pages": [PAGE_A]})
        batch_lease = issue_job_lease(server.run_service, awaited)
        hook_batch_sibling = run_hook(
            "pre-tool-use",
            "dsh",
            json.dumps(
                {
                    "name": "write",
                    "arguments": {"path": PAGE_B},
                    "cwd": str(self.ws),
                    "agent": {"id": "worker-batch", "origin": "subagent", "delegationDepth": 1},
                    "jobId": "wave:batch_1",
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        batch_verdict = json.loads(hook_batch_sibling.stdout)
        self.assertEqual((batch_verdict["decision"], batch_verdict["policy_id"]), ("deny", "POL-JOB-SCOPE"))
        self.assertNotIn("is not valid", batch_verdict["reason"])

        hook_batch_own = run_hook(
            "pre-tool-use",
            "dsh",
            json.dumps(
                {
                    "name": "write",
                    "arguments": {"path": PAGE_A},
                    "cwd": str(self.ws),
                    "agent": {"id": "worker-batch", "origin": "subagent", "delegationDepth": 1},
                    "jobId": "wave:batch_1",
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual(json.loads(hook_batch_own.stdout)["decision"], "allow")

        with self.assertRaises(SecurityError) as batch_commit_err:
            server.architect_job_complete(
                job_id="wave:batch_1",
                agent_id=batch_lease["agent_id"],
                payload={"schema_version": "WaveAuthorResult/v1", "status": "AUTHORED", "pages": [PAGE_B]},
                pages={PAGE_B: "# sibling\n"},
                lease_token=batch_lease,
            )
        self.assertEqual(batch_commit_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertFalse((self.ws / PAGE_B).exists())

    def test_stage3_wave_commit_and_audit_refuse_sibling_page(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        service = Stage3WaveAuthoringService(
            self.ws,
            lease_mgr=server.lease_manager,
            contracts_repo=server.contracts_repo,
            asset_resolver=server.asset_resolver,
            frame_catalog=server.frame_catalog,
        )
        jobs = service.prepare_wave("run-wave-audit", "batch_0", [NODE_A, NODE_B])
        job_a = jobs[0]

        with self.assertRaises(SecurityError) as env_err:
            assemble_envelope(
                job_id=job_a.job_id,
                node=NODE_A,
                template_identity=job_a.template_identity,
                write_scopes=["architecture/**"],
                clauses=[],
                frame_contract=None,
                budget=4000,
            )
        self.assertEqual(env_err.exception.code, "ERR-UNAUTHORIZED-WRITE")

        # Tampered WaveJob targeting sibling PAGE_B under job_a's lease ticket must be refused at commit_job_output.
        tampered_job = replace(job_a, target_path=PAGE_B, write_scopes=[PAGE_B, f".aaf/jobs/{job_a.job_id}.json"])
        with self.assertRaises(SecurityError) as out_err:
            service.commit_job_output(
                tampered_job, _valid_page_body(service, "governance_record", "Tampered Sibling")
            )
        self.assertEqual(out_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertFalse((self.ws / PAGE_B).exists())

        # Audit layer: bypassing hook + commit by writing sibling PAGE_B directly on disk fails audit_write_scopes.
        fresh_job_a = service.prepare_wave("run-wave-audit", "batch_0", [NODE_A])[0]
        before = service.snapshot_workspace()
        (self.ws / PAGE_B).parent.mkdir(parents=True, exist_ok=True)
        (self.ws / PAGE_B).write_text("direct out-of-scope write", encoding="utf-8")
        with self.assertRaises(SecurityError) as audit_err:
            service.audit_write_scopes([fresh_job_a], before)
        self.assertEqual(audit_err.exception.code, "ERR-UNAUTHORIZED-WRITE")
        self.assertIn(PAGE_B, str(audit_err.exception))

    def test_hook_denies_direct_job_file_write_but_allows_job_complete(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        service = Stage3WaveAuthoringService(
            self.ws,
            lease_mgr=server.lease_manager,
            contracts_repo=server.contracts_repo,
            asset_resolver=server.asset_resolver,
            frame_catalog=server.frame_catalog,
        )
        job_a = service.prepare_wave("run-f1", "batch_0", [NODE_A])[0]

        awaited = DispatchPlan(layout_for(self.ws), server.contracts_repo).awaited("wave", {"pages": [PAGE_A]})
        issue_job_lease(server.run_service, awaited)
        job_file_rel = ".aaf/jobs/wave_batch_1.json"
        before_bytes = (self.ws / job_file_rel).read_bytes()

        claude_job_file = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": job_file_rel},
                    "agent_id": "worker-batch",
                    "job_id": "wave:batch_1",
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual(claude_job_file.code, 2, claude_job_file)
        claude_deny = json.loads(claude_job_file.stdout)["hookSpecificOutput"]
        self.assertEqual(claude_deny["permissionDecision"], "deny")
        self.assertIn("POL-JOB-SCOPE", claude_deny["permissionDecisionReason"])
        self.assertIn("is a job envelope", claude_deny["permissionDecisionReason"])
        self.assertEqual((self.ws / job_file_rel).read_bytes(), before_bytes)

        dsh_job_file = run_hook(
            "pre-tool-use",
            "dsh",
            json.dumps(
                {
                    "name": "write",
                    "arguments": {"path": job_file_rel},
                    "cwd": str(self.ws),
                    "agent": {"id": "worker-batch", "origin": "subagent", "delegationDepth": 1},
                    "jobId": "wave:batch_1",
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        dsh_deny = json.loads(dsh_job_file.stdout)
        self.assertEqual((dsh_deny["decision"], dsh_deny["policy_id"]), ("deny", "POL-JOB-SCOPE"))
        self.assertIn("is a job envelope", dsh_deny["reason"])

        bash_job_file = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": f"echo '{{}}' > {job_file_rel}"},
                    "agent_id": "worker-batch",
                    "job_id": "wave:batch_1",
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual(bash_job_file.code, 2, bash_job_file)
        bash_reason = json.loads(bash_job_file.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("POL-JOB-SCOPE", bash_reason)
        self.assertIn("is a job envelope", bash_reason)

        claude_wave_job_file = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": f".aaf/jobs/{job_a.job_id}.json"},
                    "agent_id": "worker-a",
                    "job_id": job_a.job_id,
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual(claude_wave_job_file.code, 2, claude_wave_job_file)
        self.assertIn(
            "is a job envelope",
            json.loads(claude_wave_job_file.stdout)["hookSpecificOutput"]["permissionDecisionReason"],
        )

        claude_job_dir_out = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": f".aaf/jobs/{job_a.job_id}/out.json"},
                    "agent_id": "worker-a",
                    "job_id": job_a.job_id,
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual((claude_job_dir_out.code, json.loads(claude_job_dir_out.stdout)), (0, {}))

        claude_complete = run_hook(
            "pre-tool-use",
            "claude",
            json.dumps(
                {
                    "session_id": "s1",
                    "cwd": str(self.ws),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "mcp__architect__architect_job_complete",
                    "tool_input": {
                        "job_id": "wave:batch_1",
                        "agent_id": "worker-batch",
                        "payload": {"status": "AUTHORED"},
                        "pages": {PAGE_A: "# ok\n"},
                    },
                    "agent_id": "worker-batch",
                    "job_id": "wave:batch_1",
                }
            ),
            workspace=self.ws,
            root=ROOT,
            budget_s=30.0,
        )
        self.assertEqual((claude_complete.code, json.loads(claude_complete.stdout)), (0, {}))

    def test_explicit_empty_targets_refuse_tampered_page_scopes(self) -> None:
        from architect_framework.application.stages.stage3_envelope import resolve_job_write_scopes

        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        tampered_scopes = [PAGE_B, ".aaf/jobs/wave_batch_1.json"]
        for job_spec in (
            {"job_id": "wave:batch_1", "target_paths": [], "write_scopes": tampered_scopes},
            {"job_id": "wave:batch_1", "input": {"pages": []}, "write_scopes": tampered_scopes},
            {"job_id": "wave:batch_1", "input": {"pages": {}}, "write_scopes": tampered_scopes},
            {"job_id": "wave:batch_1", "input": {"target_paths": []}, "write_scopes": tampered_scopes},
        ):
            with self.assertRaises(SecurityError, msg=str(job_spec)) as err:
                resolve_job_write_scopes(self.ws, job_spec)
            self.assertEqual(err.exception.code, "ERR-UNAUTHORIZED-WRITE")
            with self.assertRaises(SecurityError, msg=str(job_spec)) as lease_err:
                issue_job_lease(
                    server.run_service,
                    {**job_spec, "stage": "stage3", "target_agent": "system-architect-agent"},
                )
            self.assertEqual(lease_err.exception.code, "ERR-UNAUTHORIZED-WRITE")

        self.assertEqual(
            resolve_job_write_scopes(
                self.ws,
                {"job_id": "wave:batch_1", "target_paths": [], "write_scopes": [".aaf/jobs/wave_batch_1.json"]},
            ),
            [".aaf/jobs/wave_batch_1.json"],
        )
        self.assertEqual(
            resolve_job_write_scopes(
                self.ws,
                {"job_id": "wave:batch_1", "write_scopes": [PAGE_A, ".aaf/jobs/wave_batch_1.json"]},
            ),
            [PAGE_A, ".aaf/jobs/wave_batch_1.json"],
        )

    def test_assemble_envelope_rejects_bracket_wildcards_and_directory_scopes(self) -> None:
        for bad_scope in (
            "architecture/[ab].md",
            "architecture",
            "architecture/",
            "architecture/02-domains",
            "architecture/02-domains/",
            ".aaf/leases.json",
            ".aaf/jobs/",
        ):
            with self.assertRaises(SecurityError, msg=bad_scope) as err:
                assemble_envelope(
                    job_id="wave--b--job-00",
                    node=NODE_A,
                    template_identity="t.md",
                    write_scopes=[bad_scope],
                    clauses=[],
                    frame_contract=None,
                    budget=4000,
                )
            self.assertEqual(err.exception.code, "ERR-UNAUTHORIZED-WRITE")

        valid_scopes = [PAGE_A, ".aaf/jobs/wave--b--job-00.json", ".aaf/jobs/wave--b--job-00/"]
        env = assemble_envelope(
            job_id="wave--b--job-00",
            node=NODE_A,
            template_identity="t.md",
            write_scopes=valid_scopes,
            clauses=[],
            frame_contract=None,
            budget=4000,
        )
        self.assertEqual(env["write_scopes"], valid_scopes)

    def test_validate_wave_target_rejects_invalid_drive_dot_and_control_paths(self) -> None:
        from architect_framework.application.stages.stage3_envelope import validate_wave_target

        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        for bad_target in (
            None,
            123,
            "",
            "   ",
            ".",
            "./architecture/a.md",
            "architecture/./a.md",
            "architecture/../b.md",
            "C:/evil.md",
            "C:evil.md",
            "/etc/passwd",
            "//server/share/evil.md",
            "architecture/a.md:stream",
            ".aaf/leases.json",
            ".aaf/jobs/wave_batch_1.json",
            "architecture",
            "architecture/",
            "architecture/02-domains",
            "architecture/[ab].md",
        ):
            with self.assertRaises(SecurityError, msg=repr(bad_target)) as err:
                validate_wave_target(bad_target)  # type: ignore[arg-type]
            self.assertEqual(err.exception.code, "ERR-UNAUTHORIZED-WRITE")

        for bad_target in ("C:/evil.md", ".aaf/leases.json", "."):
            with self.assertRaises(SecurityError) as err:
                issue_job_lease(
                    server.run_service,
                    {
                        "job_id": "wave:batch_1",
                        "stage": "stage3",
                        "target_agent": "system-architect-agent",
                        "target_paths": [bad_target],
                        "write_scopes": [bad_target, ".aaf/jobs/wave_batch_1.json"],
                    },
                )
            self.assertEqual(err.exception.code, "ERR-UNAUTHORIZED-WRITE")

        self.assertEqual(validate_wave_target("architecture\\orders\\api.md"), "architecture/orders/api.md")
        self.assertEqual(validate_wave_target("architecture/orders/source-map.yml"), "architecture/orders/source-map.yml")

    def test_dispatch_awaited_supports_mapping_pages(self) -> None:
        server = ArchitectMcpServer(self.ws, contracts_dir=ROOT / "contracts")
        plan = DispatchPlan(layout_for(self.ws), server.contracts_repo)
        awaited = plan.awaited("wave", {"pages": {PAGE_A: "sha-a", PAGE_B: "sha-b"}})
        self.assertEqual(awaited["write_scopes"], [PAGE_B, PAGE_A, ".aaf/jobs/wave_batch_1.json"])

        lease = issue_job_lease(server.run_service, awaited)
        self.assertEqual(lease["write_scopes"], [PAGE_B, PAGE_A, ".aaf/jobs/wave_batch_1.json"])
        record = json.loads((self.ws / ".aaf" / "jobs" / "wave_batch_1.json").read_text(encoding="utf-8"))
        self.assertEqual(record["target_paths"], [PAGE_B, PAGE_A])
        self.assertEqual(record["write_scopes"], [PAGE_B, PAGE_A, ".aaf/jobs/wave_batch_1.json"])

        with self.assertRaises(SecurityError) as err:
            plan.awaited("wave", {"pages": {"C:/evil.md": "sha"}})
        self.assertEqual(err.exception.code, "ERR-UNAUTHORIZED-WRITE")
