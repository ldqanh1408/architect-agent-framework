"""M17-02: proof that the narrowed broad excepts are both behaviour-preserving and actually narrower.

Two kinds of test live here, and they prove different things:

``TestHonestTypeBehaviourPreserved``
    The specific failure each narrowed handler exists for still produces the same answer it produced under
    ``except Exception``. These pass before and after the narrowing — that is the point of them: they are the safety
    net that says the error path did not move.

``TestNarrowingBites``
    A failure the handler has no business claiming now propagates instead of being swallowed. Each of these *fails*
    against the original broad handler (the sentinel is swallowed and a plausible-looking default is returned) and
    passes against the narrowed one. This is what proves the narrowing is real rather than cosmetic: the count going
    down is only worth anything if an unexpected fault becomes visible.

Run against the pre-M17-02 tree, every test in ``TestNarrowingBites`` fails; every test in
``TestHonestTypeBehaviourPreserved`` passes. That asymmetry is the evidence.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from architect_framework.application.fsm.run_fsm import RunFSM
from architect_framework.application.kernel.atomic_commit import recover_journal
from architect_framework.application.kernel.session_audit import _load_yaml
from architect_framework.application.stages.stage1_units import SuPartitioner
from architect_framework.domain.errors import StateCorruptError
from architect_framework.infrastructure.security.secret_scanner import SecretScanner

REPO_ROOT = Path(__file__).resolve().parent.parent


class Sentinel(RuntimeError):
    """A failure no handler in this file should be claiming. Deliberately not any of the honest tuple members."""


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _journal_path(workspace: Path) -> Path:
    """The write-ahead journal location the runtime contract declares (never spelled out in a test)."""
    from architect_framework.application.workspace_layout import layout_for

    return layout_for(workspace).path("commit_journal")


# ---------------------------------------------------------------------------------------------------------------------
# Part A: the error path is unchanged for the failures the handler actually exists for.
# ---------------------------------------------------------------------------------------------------------------------


class TestHonestTypeBehaviourPreserved(unittest.TestCase):
    def test_run_fsm_corrupt_state_still_becomes_a_tamper_error(self) -> None:
        """A genuinely corrupt pipeline-state.json is refused as ERR-STATE-CORRUPT, not as a raw ValueError."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write(ws / ".aaf" / "pipeline-state.json", "{not json")
            with self.assertRaises(StateCorruptError) as ctx:
                RunFSM(REPO_ROOT / "contracts", ws)
        self.assertEqual(ctx.exception.code, "ERR-STATE-CORRUPT")

    def test_session_audit_unparseable_policy_still_yields_the_defaults(self) -> None:
        """A malformed audit policy still degrades to {} instead of raising."""
        with tempfile.TemporaryDirectory() as tmp:
            policy = _write(Path(tmp) / "session-audit-policy.yml", "a: [unclosed")
            self.assertEqual(_load_yaml(policy), {})

    def test_secret_scanner_unreadable_file_is_skipped_not_fatal(self) -> None:
        """An undecodable/unreadable file still contributes no findings and does not abort the scan."""
        scanner = SecretScanner()
        with tempfile.TemporaryDirectory() as tmp:
            target = _write(Path(tmp) / "notes.txt", "nothing secret here")
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")):
                self.assertEqual(scanner._scan_single_file(target), [])

    def test_stage1_partitioner_uses_code_evidence_registry(self) -> None:
        """SuPartitioner reads evidence kinds from code without loading a contract."""
        repo = mock.Mock()
        partitioner = SuPartitioner(REPO_ROOT, contracts_repo=repo)
        repo.load.assert_not_called()
        self.assertIn("inbound_port", partitioner.evidence_tokens)

    def test_recover_journal_survives_a_corrupt_journal_line(self) -> None:
        """One unparseable journal line is skipped; recovery still completes and reports clean."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write(_journal_path(ws), "{broken\n")
            self.assertEqual(recover_journal(ws), {"completed": [], "rolled_back": [], "clean": []})

    def test_run_fsm_unreadable_yaml_contract_still_becomes_a_pipeline_error(self) -> None:
        """A syntactically broken FSM contract is still reported as a precondition failure."""
        from architect_framework.domain.errors import PipelineError

        with tempfile.TemporaryDirectory() as tmp:
            contracts = Path(tmp) / "contracts"
            _write(contracts / "pipeline-fsm.yml", "states: [unclosed")
            with self.assertRaises(PipelineError) as ctx:
                RunFSM(contracts, Path(tmp) / "ws")
        self.assertEqual(ctx.exception.code, "ERR-STAGE-PRECONDITION-FAILED")


# ---------------------------------------------------------------------------------------------------------------------
# Part B: the narrowing bites. Each test below FAILS against the original `except Exception`.
# ---------------------------------------------------------------------------------------------------------------------


class TestNarrowingBites(unittest.TestCase):
    """An unexpected fault must surface. Against the original handlers these all fail by being swallowed."""

    def test_run_fsm_int_cast_fault_is_not_disguised_as_tampering(self) -> None:
        """A bug while reading the revision is no longer reported as state tampering.

        Originally ``except Exception`` turned any fault into TamperError, which reads as "someone edited the file"
        and sends the operator down the wrong recovery path.
        """
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write(ws / ".aaf" / "pipeline-state.json", json.dumps({"state_revision": 1}))
            fsm = RunFSM(REPO_ROOT / "contracts", ws)
            with mock.patch.object(Path, "read_text", side_effect=Sentinel("disk driver bug")):
                with self.assertRaises(Sentinel):
                    fsm.read_persisted_version()

    def test_recover_journal_does_not_hide_a_json_loader_bug(self) -> None:
        """A crash inside the JSON loader escapes instead of being read as 'this line is malformed'."""
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write(_journal_path(ws), '{"event": "PREPARED", "idempotency_key": "k"}\n')
            with mock.patch("json.loads", side_effect=Sentinel("loader bug")):
                with self.assertRaises(Sentinel):
                    recover_journal(ws)

    def test_secret_scanner_does_not_hide_a_reader_bug(self) -> None:
        """A fault while reading a file is no longer reported as 'this file is clean'."""
        scanner = SecretScanner()
        with tempfile.TemporaryDirectory() as tmp:
            target = _write(Path(tmp) / "notes.txt", "body")
            with mock.patch.object(Path, "read_text", side_effect=Sentinel("reader bug")):
                with self.assertRaises(Sentinel):
                    scanner._scan_single_file(target)

    def test_session_audit_does_not_hide_a_yaml_loader_bug(self) -> None:
        """A fault inside the YAML loader is no longer reported as 'the policy is absent'."""
        with tempfile.TemporaryDirectory() as tmp:
            policy = _write(Path(tmp) / "session-audit-policy.yml", "required_audit_fields: []")
            with mock.patch("yaml.safe_load", side_effect=Sentinel("loader bug")):
                with self.assertRaises(Sentinel):
                    _load_yaml(policy)

    def test_tools_jobs_does_not_hide_a_json_loader_bug(self) -> None:
        """The session-log reader no longer treats a loader fault as an unparseable line."""
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        server = object.__new__(ArchitectMcpServer)
        server.session_auditor = mock.Mock()
        with tempfile.TemporaryDirectory() as tmp:
            log = _write(Path(tmp) / "log.jsonl", '{"question_id": "q1"}\n')
            with mock.patch("json.loads", side_effect=Sentinel("loader bug")):
                with self.assertRaises(Sentinel):
                    server._session_log_entry(log, "q1")

    def test_stage4_does_not_hide_a_preview_reader_bug(self) -> None:
        """verify_tree_preview no longer reports a reader fault as 'tree-preview.json is malformed'."""
        from architect_framework.application.stages.stage4_attestations import verify_tree_preview

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            _write(ws / ".aaf" / "tree-preview.json", '{"nodes": []}')
            svc = mock.Mock()
            svc.aaf_dir = ws / ".aaf"
            svc.workspace_root = ws
            with mock.patch.object(Path, "read_text", side_effect=Sentinel("reader bug")):
                with self.assertRaises(Sentinel):
                    verify_tree_preview(svc)

    def test_onboarding_does_not_hide_a_relative_to_bug(self) -> None:
        """_to_rel_path no longer silently falls through to a different base on an unexpected fault."""
        from architect_framework.interfaces.cli.onboarding import WorkspaceOnboarder

        onboarder = WorkspaceOnboarder(REPO_ROOT, plugin_root=REPO_ROOT)
        with mock.patch.object(Path, "relative_to", side_effect=Sentinel("path bug")):
            with self.assertRaises(Sentinel):
                onboarder._to_rel_path(REPO_ROOT / "architecture")

    def test_contract_repository_does_not_hide_a_reader_bug(self) -> None:
        """ContractRepository._read no longer relabels an unexpected fault as a schema failure."""
        from architect_framework.infrastructure.contracts.repository import ContractRepository

        repo = ContractRepository(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            target = _write(Path(tmp) / "c.json", "{}")
            with mock.patch("json.load", side_effect=Sentinel("loader bug")):
                with self.assertRaises(Sentinel):
                    repo._read(target, "c")


class TestEveryBoundaryJustificationIsStillPresent(unittest.TestCase):
    """The kept-broad handlers must say why. A comment is the only artefact the budget cannot see."""

    KEPT = (
        "architect_framework/__init__.py",
        "architect_framework/application/kernel/atomic_commit.py",
        "architect_framework/application/kernel/session_audit.py",
        "architect_framework/application/stages/stage2_materialize.py",
        "architect_framework/application/stages/stage2_solver.py",
        "architect_framework/infrastructure/llm/unified_jev_gateway.py",
        "architect_framework/infrastructure/skills/skill_bridge_io.py",
        "architect_framework/infrastructure/skills/skill_bridge_onboarding.py",
        "architect_framework/interfaces/bootstrap.py",
        "architect_framework/interfaces/hook_protocol.py",
        "architect_framework/interfaces/mcp/server.py",
        "architect_framework/interfaces/mcp/tools_observe.py",
    )

    def test_each_kept_broad_handler_names_its_reason(self) -> None:
        missing = [name for name in self.KEPT if "# justified:" not in (REPO_ROOT / name).read_text(encoding="utf-8")]
        self.assertEqual(missing, [], "a kept broad except has no '# justified:' reason")

    def test_yaml_error_is_not_a_value_error(self) -> None:
        """The narrowing only names yaml.YAMLError because it is genuinely outside ValueError; pin that fact."""
        self.assertFalse(issubclass(yaml.YAMLError, ValueError))


if __name__ == "__main__":
    unittest.main()
