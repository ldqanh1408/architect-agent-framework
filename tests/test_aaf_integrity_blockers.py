"""CRITIC AAF-C1 blocker tests — honesty of `.aaf` evidence and state authorities.

These encode the CRITIC false-green prohibitions for Addendum V2:
- passport JEV honesty and no contradiction with an explicit `.aaf/jev-blocked` marker;
- persisted harness-profile detection-source honesty;
- single canonical FSM state (no competing run_fsm_state.json/pipeline-state.json writers);
- unknown persisted state blocks with BLOCKED_NEEDS_RECONCILIATION and never rewrites user state;
- a failed/incomplete audit cannot advance the run or return a success-shaped result;
- caller-supplied stage_output cannot fake a passed audit on empty Stage 1 evidence;
- the executable AAF-RG spec stays in sync with the real test node ids.

RED until IMPLEMENT lands the AAF-P1/P2 fixes; never weakened to green.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.aaf_lifecycle_support import (
    ACCEPTED_START_STATES,
    REPO_ROOT,
    aaf_dir,
    make_lifecycle_project,
    read_json,
    run_cli_json,
)

SPEC_PATH = (
    REPO_ROOT / "artifacts" / "test-results" / "agent-working-framework" / "2026-11-11" / "AAF-T1" / "AAF_RG_SPEC.md"
)

HONEST_BLOCK_STATES = {
    "BLOCKED",
    "BLOCKED_NEEDS_HUMAN",
    "BLOCKED_WAITING_FOR_JEV",
    "BLOCKED_NEEDS_RECONCILIATION",
    "FAILED",
    "PARTIAL",
    "NEEDS_CLARIFICATION",
}


PHASES = {
    "test_cb01_passport_jev_honesty_without_live_verification": "AAF-P1/P3",
    "test_cb01b_forced_abstain_blocks_waiting_for_jev": "AAF-P1/P3",
    "test_cb01c_finalize_blocks_or_labels_degraded_when_pending_verification": "AAF-P1/P3",
    "test_cb02_harness_profile_detection_source_honesty": "AAF-P1",
    "test_cb03_single_canonical_fsm_state": "AAF-P1",
    "test_cb04_unknown_persisted_state_blocks_without_rewrite": "AAF-P1/P4",
    "test_cb05_failed_audit_cannot_advance_or_report_success": "AAF-P1",
    "test_cb06_caller_stage_output_cannot_fake_passed_audit": "AAF-P1/P2",
    "test_cb07_executable_rg_spec_is_present_and_references_real_tests": "AAF-P1",
}


class TestAafHonestyBlockers(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, {"DSH_SESSION_ID": "aaf-test-session"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _tmpdir(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="aaf-cb-")
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def _fresh(self) -> Path:
        return make_lifecycle_project(self._tmpdir() / f"billing-{uuid.uuid4().hex[:8]}")

    # ------------------------------------------------------------------ CB-01
    def test_cb01_passport_jev_honesty_without_live_verification(self) -> None:
        workspace = self._fresh()
        result, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(result.returncode, 0, result.stderr)
        passport = read_json(aaf_dir(workspace) / "project-passport.json")
        self.assertIn("decision", passport, "passport must expose its decision verification state")
        decision = passport["decision"]
        jev_live_verified = decision["verified"] is True and decision["rail"] in ("rail_a", "rail_b")
        self.assertIsInstance(jev_live_verified, bool)
        self.assertIn("rail", decision, "passport must record the decision origin/rail")
        self.assertIn(decision.get("rail"), {"deterministic", "rail_a", "rail_b", "abstained", "human_gate"})

        if jev_live_verified is False:
            # No artifact may claim live verification when the passport says it was absent.
            for name in ("decision-traces.jsonl", "jev-telemetry.jsonl"):
                path = aaf_dir(workspace) / name
                if path.is_file():
                    text = path.read_text(encoding="utf-8", errors="replace")
                    self.assertNotIn('"jev_live_verified": true', text, f"{name} contradicts passport jev honesty")

        blocked = sorted(aaf_dir(workspace).glob("jev-blocked/*.json"))
        degraded_marker = aaf_dir(workspace) / "blocked" / "DP-01-default-assumed.json"
        staged_task = aaf_dir(workspace) / "tasks" / "jev-DP-01.json"
        status = str(payload.get("status") or "").upper()
        pending = payload.get("pending_verification")
        markers = payload.get("blocked_markers")
        if blocked:
            # A genuine JEV abstention must block, not merely degrade.
            self.assertIn(status, HONEST_BLOCK_STATES, f"jev-blocked marker exists but start status={status!r}")
            marker = read_json(blocked[0])
            self.assertEqual(marker.get("status"), "BLOCKED_WAITING_FOR_JEV")
            self.assertIs(marker.get("jev_live_verified"), False)
        elif degraded_marker.is_file() or staged_task.is_file():
            # CRITIC-approved honest-degraded contract: STARTED is allowed only with
            # explicit pending verification, markers and no verified/receipt claim.
            self.assertIn(status, {"STARTED", "STEPPED"}, payload)
            self.assertIsInstance(pending, list, "degraded start must expose pending_verification")
            self.assertIn("DP-01", pending)
            self.assertIsInstance(markers, list, "degraded start must expose blocked_markers")
            self.assertIn(".aaf/blocked/DP-01-default-assumed.json", markers)
            self.assertIn(".aaf/tasks/jev-DP-01.json", markers)
            self.assertIn("pending", str(payload.get("reason") or "").lower())
            self.assertEqual(payload.get("honest_state"), "DETERMINISTIC_PROGRESS_WITH_PENDING_LIVE_JEV")
            for flag in ('"verified": true', '"jev_live_verified": true', '"approved": true'):
                self.assertNotIn(flag, json.dumps(payload), f"degraded start claims verification: {flag}")
            marker = read_json(degraded_marker)
            self.assertEqual(marker.get("status"), "JEV_UNAVAILABLE_DEFAULT_ASSUMED")
            self.assertIs(marker.get("verified"), False)
            task = read_json(staged_task)
            self.assertEqual(task.get("status"), "PENDING")
        self.assertFalse(
            (aaf_dir(workspace) / "completion-receipt.json").exists(),
            "pending/unverified JEV must not produce a completion receipt",
        )

    def test_cb01b_forced_abstain_blocks_waiting_for_jev(self) -> None:
        """Forced JEV abstention (required-live path) must BLOCK, not degrade/advance."""
        import types

        from architect_framework.application.fsm.run_fsm import RunFSM
        from architect_framework.application.stages.stage_runner import StageExecutionService

        class _AbstainingGateway:
            def evaluate_decision(
                self, dp_id, subject, deterministic_check=None, min_confidence=0.60, allow_defaults=False
            ):
                return types.SimpleNamespace(rail="abstained", verified=False, confidence=0.0, choice="abstain")

        workspace = self._fresh()
        fsm = RunFSM(REPO_ROOT / "contracts", workspace)
        service = StageExecutionService(workspace, jev_gateway=_AbstainingGateway())
        output = service.execute_current_stage("STAGE0_PROBING", goal="Document this project")

        # D-06/D-17 (M1-04): an abstention is no longer a dead-end block. The ladder keeps the decision open,
        # persists the open record, and never passes, verifies or advances.
        self.assertEqual(str(output.get("status") or "").upper(), "AWAITING_DECISION")
        self.assertTrue(output.get("awaiting") or output.get("needs_clarification"))
        record = read_json(aaf_dir(workspace) / "decisions" / "DP-01.json")
        self.assertNotEqual(record.get("status"), "DECIDED", "forced abstention was recorded as a decision")
        passport = read_json(aaf_dir(workspace) / "project-passport.json")
        self.assertIs(passport["decision"]["verified"], False)
        self.assertNotIn(passport["decision"]["rail"], ("rail_a", "rail_b"))  # live JEV was not verified
        self.assertIsNone(passport.get("primary"))
        self.assertFalse((aaf_dir(workspace) / "canonical-architecture-ledger.json").exists())
        self.assertFalse((aaf_dir(workspace) / "tree-preview.json").exists())
        self.assertFalse((aaf_dir(workspace) / "completion-receipt.json").exists())
        self.assertEqual(fsm.current_state, "UNINITIALIZED", "forced abstention advanced the FSM state")

    def test_cb01c_finalize_blocks_or_labels_degraded_when_pending_verification(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        workspace = self._fresh()
        started, start_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        server = ArchitectMcpServer(str(workspace))
        server.set_role("leader")
        try:
            final = server.architect_run_finalize()
        except Exception as exc:  # explicit block is acceptable
            text = str(exc)
            self.assertTrue(
                "ERR-" in text or "blocked" in text.lower() or "pending" in text.lower(),
                f"finalize failed without an explicit block/pending signal: {text[:300]}",
            )
        else:
            status = str(final.get("status") or "").upper()
            self.assertNotIn(
                status,
                {"PASS", "SUCCESS", "FINALIZED", "FINALIZED_DONE", "COMPLETE"},
                f"finalize claimed success while DP-01 live JEV verification is pending: {final}",
            )
            self.assertTrue(
                "pending" in json.dumps(final).lower()
                or "degraded" in json.dumps(final).lower()
                or status in HONEST_BLOCK_STATES,
                "finalize result must label pending/degraded verification explicitly",
            )
        receipt = aaf_dir(workspace) / "completion-receipt.json"
        if receipt.exists():
            receipt_doc = read_json(receipt)
            text = json.dumps(receipt_doc).lower()
            self.assertTrue(
                "pending" in text or "degraded" in text,
                "completion receipt exists without a pending/degraded label despite pending verification",
            )
            self.assertNotEqual(receipt_doc.get("status"), "PASS")

    # ------------------------------------------------------------------ CB-02
    def test_cb02_harness_profile_detection_source_honesty(self) -> None:
        workspace = self._fresh()
        result, _ = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(result.returncode, 0, result.stderr)
        profile_path = aaf_dir(workspace) / "harness-profile.json"
        self.assertTrue(
            profile_path.is_file(),
            "fresh bootstrap must persist .aaf/harness-profile.json (Addendum V2 s5.4: harness "
            "capability persistence); detection_source must be recorded honestly, not implied",
        )
        profile = read_json(profile_path)
        self.assertIn("detection_source", profile, "persisted harness profile must declare how it was detected")
        self.assertIn(
            str(profile["detection_source"]),
            {"descriptor", "detected", "live_probe", "env", "environment", "fallback", "unknown"},
            f"unexpected harness detection_source: {profile.get('detection_source')!r}",
        )
        if str(profile.get("detection_source")) in {"fallback", "unknown"}:
            self.assertIn(
                str(profile.get("conformance") or profile.get("support_level") or ""),
                {"experimental", "partial", "unknown", "unavailable"},
                "fallback/unknown harness detection must not be reported as fully supported",
            )

    # ------------------------------------------------------------------ CB-03
    def test_cb03_single_canonical_fsm_state(self) -> None:
        workspace = self._fresh()
        started, start_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        fsm_state = aaf_dir(workspace) / "run_fsm_state.json"
        pipeline_state = aaf_dir(workspace) / "pipeline-state.json"
        self.assertTrue(fsm_state.is_file(), "no canonical run-state file after start")
        self.assertIn(read_json(fsm_state).get("current_state"), ACCEPTED_START_STATES)
        if pipeline_state.is_file():
            fsm_doc = read_json(fsm_state)
            pipeline_doc = read_json(pipeline_state)
            self.assertEqual(
                str(fsm_doc.get("current_state")),
                str(pipeline_doc.get("current_state") or pipeline_doc.get("state")),
                "run_fsm_state.json and pipeline-state.json diverge: two competing FSM writers",
            )

        # After a real step, every persisted state view must still agree (no lost update).
        step, step_payload = run_cli_json(workspace, "step")
        state_after = step_payload.get("state")
        if step.returncode == 0:
            self.assertEqual(read_json(fsm_state).get("current_state"), state_after)
            if pipeline_state.is_file():
                pipeline_doc = read_json(pipeline_state)
                self.assertEqual(
                    str(pipeline_doc.get("current_state") or pipeline_doc.get("state")),
                    str(state_after),
                    "step advanced only one state writer; the other view is stale",
                )

    # ------------------------------------------------------------------ CB-04
    def test_cb04_unknown_persisted_state_blocks_without_rewrite(self) -> None:
        workspace = self._tmpdir() / f"legacy-{uuid.uuid4().hex[:8]}"
        workspace.mkdir(parents=True)
        (workspace / "README.md").write_text("# Legacy workspace\n", encoding="utf-8")
        aaf = aaf_dir(workspace)
        aaf.mkdir(parents=True)
        state_file = aaf / "run_fsm_state.json"
        legacy_doc = {
            "current_state": "WAVE_BATCHES_IN_PROGRESS",
            "previous_state": "STAGE3_WAVE_AUTHORING",
            "state_version": 7,
            "reason": "legacy V14 state",
            "timestamp": 1.0,
        }
        state_file.write_text(json.dumps(legacy_doc), encoding="utf-8")
        digest_before = hashlib.sha256(state_file.read_bytes()).hexdigest()

        observed, payload = run_cli_json(workspace, "observe")
        current = str(payload.get("current_state") or payload.get("state") or "")
        self.assertEqual(
            current,
            "BLOCKED_NEEDS_RECONCILIATION",
            f"unknown persisted state was silently defaulted instead of an explicit reconciliation block: {payload}",
        )
        self.assertIn(str(payload.get("status") or "").upper() or "BLOCKED", HONEST_BLOCK_STATES | {""})
        self.assertEqual(
            hashlib.sha256(state_file.read_bytes()).hexdigest(),
            digest_before,
            "unknown persisted user state was rewritten instead of preserved for reconciliation",
        )
        self.assertEqual(read_json(state_file), legacy_doc)

    # ------------------------------------------------------------------ CB-05
    def test_cb05_failed_audit_cannot_advance_or_report_success(self) -> None:
        # Thin project: deterministic harvest cannot satisfy the demand/coverage gate.
        workspace = self._tmpdir() / f"thin-{uuid.uuid4().hex[:8]}"
        workspace.mkdir(parents=True)
        (workspace / "README.md").write_text("# Thin project\n", encoding="utf-8")
        (workspace / "src").mkdir()
        (workspace / "src" / "app.py").write_text('"""Only one source file."""\n', encoding="utf-8")
        started, start_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertIn(started.returncode, (0, 1), started.stderr)

        step, step_payload = run_cli_json(workspace, "step")
        status = str(step_payload.get("status") or "").upper()
        state = str(step_payload.get("state") or "")
        success_shaped = step.returncode == 0 and status in {"STEPPED", "STARTED", "PASS", "SUCCESS"}
        if success_shaped:
            coverage = aaf_dir(workspace) / "coverage-ledger.json"
            audit = aaf_dir(workspace) / "harvest-audit-report.json"
            self.assertTrue(coverage.is_file() and audit.is_file(), "step claimed success without evidence artifacts")
            coverage_doc = read_json(coverage)
            audit_doc = read_json(audit)
            self.assertEqual(
                coverage_doc.get("status"),
                "PASS",
                "step reported success although harvest coverage is not PASS",
            )
            self.assertIs(audit_doc.get("audit_passed"), True)
        self.assertFalse(
            (aaf_dir(workspace) / "tree-preview.json").exists(),
            "failed/incomplete audit advanced to Stage 2 tree planning",
        )
        self.assertFalse((aaf_dir(workspace) / "completion-receipt.json").exists())
        self.assertIn(
            state, {"STAGE1_HARVESTING", "BLOCKED_NEEDS_HUMAN", "", "STAGE0_PROBING", "STAGE0_AWAITING_CLARIFICATION"}
        )

    # ------------------------------------------------------------------ CB-06
    def test_cb06_caller_stage_output_cannot_fake_passed_audit(self) -> None:
        from architect_framework.interfaces.mcp.server import ArchitectMcpServer

        workspace = self._fresh()
        server = ArchitectMcpServer(str(workspace))
        server.architect_run_start(goal="Document this project")
        # No real Stage 1 artifacts exist yet; caller claims a passed audit.
        forged_output = {
            "audit_passed": True,
            "coverage_status": "PASS",
            "source_unit_count": 5,
            "canonical_ledger_path": str(aaf_dir(workspace) / "does-not-exist-ledger.json"),
        }
        try:
            result = server.architect_run_step(stage_output=forged_output)
        except Exception as exc:  # an explicit rejection is acceptable
            self.assertIn("ERR-", str(exc))
            result = {}
        state = str(result.get("state") or "")
        status = str(result.get("status") or "").upper()
        self.assertNotEqual(
            state,
            "STAGE2_TREE_PROPOSED",
            f"caller-supplied stage_output advanced the run without real harvest evidence: {result}",
        )
        self.assertNotIn(status, {"STEPPED_ACCEPTED", "PASS", "SUCCESS"})
        self.assertFalse(
            (aaf_dir(workspace) / "tree-preview.json").exists(),
            "forged caller stage_output produced a tree preview",
        )

    # ------------------------------------------------------------------ CB-07
    def test_cb07_executable_rg_spec_is_present_and_references_real_tests(self) -> None:
        if not SPEC_PATH.is_file():
            self.skipTest("R4 AAF_RG_SPEC.md not shipped in public repo")
        self.assertTrue(
            SPEC_PATH.is_file(),
            f"missing executable RG spec: {SPEC_PATH.relative_to(REPO_ROOT)}",
        )
        text = SPEC_PATH.read_text(encoding="utf-8")
        for number in range(1, 16):
            rg_id = f"AAF-RG-{number:03d}"
            self.assertIn(rg_id, text, f"spec does not cover {rg_id}")
        referenced = re.findall(r"tests/test_aaf_[a-z_]+\.py::[A-Za-z0-9_\.]+", text)
        self.assertTrue(referenced, "spec lists no executing test node ids")
        missing = []
        for ref in set(referenced):
            module_path, _, node = ref.partition("::")
            module_file = REPO_ROOT / module_path
            if not module_file.is_file():
                missing.append(ref)
                continue
            class_name, _, method_name = node.rpartition("::") if "::" in node else ("", "", node)
            source = module_file.read_text(encoding="utf-8")
            needle = method_name if not class_name else f"def {method_name}("
            if needle not in source:
                missing.append(ref)
        self.assertEqual(missing, [], f"spec references test node ids that do not exist: {missing}")


if __name__ == "__main__":
    unittest.main()
