"""CRITIC C03/C04 negatives — MCP caller authority and lease-required writes.

Tests-first for the P0 security blockers:
- C03 (FG-4): the MCP transport must not default to Leader authority. An unbound/default
  caller may use read/observe tools only; privileged tools (run_start, job_complete,
  run_finalize, runs_control) must be denied until an explicit trusted elevation.
- C04 (FG-5): a completion that writes files must require a verified, unexpired lease;
  no lease => fail closed and no file writes. A pure no-write completion may remain, but
  it must be explicitly marked and must not mutate files.

No production edits. Uses the real ArchitectMcpServer object (documented surface).
"""

from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path

from architect_framework.domain.errors import PipelineError, SecurityError
from tests.aaf_lifecycle_support import aaf_dir, make_empty_project

PRIVILEGED_TOOLS = ("architect_run_start", "architect_job_complete", "architect_run_finalize", "architect_runs_control")
READ_TOOLS = ("architect_capabilities", "architect_doctor", "architect_runs_observe")


class TestMcpCallerAuthority(unittest.TestCase):
    def _server(self, *, caller_role: str = "user", stage_execution_authority: bool = False):
        """Model an untrusted MCP caller exactly as the CLI `mcp` entrypoint does (C03).

        Direct in-process construction is the trusted local composition root; the
        documented untrusted-caller configuration is caller_role='user' with
        stage_execution_authority=False.
        """
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        tmp = tempfile.TemporaryDirectory(prefix="aaf-auth-")
        self.addCleanup(tmp.cleanup)
        workspace = make_empty_project(Path(tmp.name) / f"auth-{uuid.uuid4().hex[:8]}")
        return (
            ArchitectMcpServer(
                str(workspace),
                caller_role=caller_role,
                stage_execution_authority=stage_execution_authority,
                harness="dsh",
            ),
            workspace,
        )

    def test_c03_unbound_caller_is_least_privilege(self) -> None:
        server, workspace = self._server()
        # Read/observe tools must remain usable by the default caller.
        self.assertIsInstance(server.architect_capabilities(), dict)
        self.assertIsInstance(server.architect_runs_observe(), dict)

        denied = []
        for tool in PRIVILEGED_TOOLS:
            try:
                if tool == "architect_run_start":
                    server.architect_run_start(goal="x")
                elif tool == "architect_job_complete":
                    server.architect_job_complete(job_id="auth:probe", pages={"architecture/x.md": "x"})
                elif tool == "architect_run_finalize":
                    server.architect_run_finalize()
                else:
                    server.architect_runs_control("stop")
            except (SecurityError, PipelineError) as exc:
                denied.append(tool)
                self.assertIn("ERR-", str(exc), f"{tool} denial must carry a stable error code")
            except Exception as exc:  # noqa: BLE001 - unexpected failure shape
                self.fail(f"{tool} raised an unexpected non-security error: {type(exc).__name__}: {exc}")
        self.assertEqual(
            denied,
            list(PRIVILEGED_TOOLS),
            "an unbound/default MCP caller was allowed to invoke privileged tools; "
            f"denied only {denied}",
        )
        # A denied run_start must not have created run state.
        self.assertFalse(
            (aaf_dir(workspace) / "run_fsm_state.json").exists(),
            "denied privileged run_start still wrote .aaf run state",
        )
        self.assertFalse((workspace / "architecture" / "x.md").exists())

    def test_c03_explicit_elevation_path_is_real(self) -> None:
        server, _workspace = self._server()
        # The trusted composition root must have an explicit, documented elevation path.
        self.assertTrue(hasattr(server, "set_role"), "no explicit role-elevation entry point on the server")
        server.set_role("leader")
        result = server.architect_run_start(goal="Document this project")
        self.assertEqual(result.get("status"), "STARTED", result)
        with self.assertRaises(SecurityError):
            server.set_role("not-a-real-role")

    def test_c04_job_complete_without_lease_cannot_write(self) -> None:
        server, workspace = self._server()
        server.set_role("leader")
        target = workspace / "architecture" / "no-lease.md"
        outcome = "unexpected-success"
        try:
            result = server.architect_job_complete(
                job_id="c04:no-lease",
                agent_id="worker-x",
                pages={"architecture/no-lease.md": "should not be written"},
            )
            outcome = str(result.get("status"))
            self.assertFalse(
                target.exists(),
                "job_complete without a verified lease wrote a file (C04 fail-closed violation)",
            )
            self.assertNotIn(
                outcome.upper(),
                {"ACCEPTED", "SUCCESS", "OK"},
                f"job_complete without a lease reported success status={outcome!r}",
            )
        except (SecurityError, PipelineError) as exc:
            self.assertIn("ERR-", str(exc), "missing-lease rejection must carry a stable error code")
        except Exception as exc:  # noqa: BLE001
            self.fail(f"missing-lease completion raised an unexpected error: {type(exc).__name__}: {exc}")
        self.assertFalse(target.exists(), "missing-lease completion left a written file behind")

    def test_c04_no_write_completion_is_explicit_and_inert(self) -> None:
        server, workspace = self._server()
        server.set_role("leader")
        before = sorted(path.relative_to(workspace).as_posix() for path in workspace.rglob("*") if path.is_file())
        try:
            result = server.architect_job_complete(job_id="c04:no-write", payload={"status": "worker-report"})
        except (SecurityError, PipelineError):
            # Fail-closed is also acceptable when no explicit no-write path exists.
            return
        after = sorted(path.relative_to(workspace).as_posix() for path in workspace.rglob("*") if path.is_file())
        self.assertEqual(
            [p for p in after if not p.startswith(".aaf/")],
            [p for p in before if not p.startswith(".aaf/")],
            "a no-write completion mutated project files",
        )
        self.assertIn("lease", str(result).lower(), "a no-write completion must be explicit about its lease state")


if __name__ == "__main__":
    unittest.main()
