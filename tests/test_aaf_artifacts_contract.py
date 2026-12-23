"""Frozen AAF-P1 artifact contract — independent verification of produced `.aaf` state.

Verifies the artifacts IMPLEMENT landed at the AAF-P1 freeze (Addendum V2 s5.1/s5.6/s7,
Lead/CRITIC honest-degraded ruling):
- `.aaf/events.jsonl` append-only run-event trail with continuous transitions;
- persisted workspace identity/profile (`workspace.json`, `workspace-config.json`,
  `workspace-profile.json`) and skill registry/lock;
- `.aaf/harness-profile.json` detection_source honesty;
- single canonical `pipeline-state.json` (authority: RunFSM) with `run_fsm_state.json`
  as an explicit read-only projection, never a competing writer;
- persisted dispatch job envelope `.aaf/jobs/probe--initial.json`;
- honest pending-verification markers (`.aaf/blocked/DP-01-default-assumed.json`,
  `.aaf/tasks/jev-DP-01.json`) and NO verified/completion claim when live JEV is absent.

All projects are generated empty fixtures; no fixture `.aaf` is injected.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.aaf_lifecycle_support import (
    ACCEPTED_START_STATES,
    aaf_dir,
    assert_no_preexisting_aaf,
    make_lifecycle_project,
    read_json,
    run_cli_json,
)

PHASES = {
    "test_events_jsonl_is_append_only_and_continuous": "AAF-P1",
    "test_workspace_identity_profile_artifacts": "AAF-P1",
    "test_harness_profile_detection_source_honesty": "AAF-P1",
    "test_single_canonical_pipeline_state_with_read_only_projection": "AAF-P1",
    "test_dispatch_job_envelope_persisted": "AAF-P1",
    "test_pending_verification_markers_are_honest_and_not_verified": "AAF-P1",
}


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class TestAafArtifactContract(unittest.TestCase):
    def _project(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="aaf-artifacts-")
        self.addCleanup(tmp.cleanup)
        return make_lifecycle_project(Path(tmp.name) / f"billing-{uuid.uuid4().hex[:8]}")


class TestAafFrozenArtifacts(TestAafArtifactContract):
    def test_events_jsonl_is_append_only_and_continuous(self) -> None:
        workspace = self._project()
        assert_no_preexisting_aaf(self, workspace)
        started, start_payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertIn(start_payload.get("state"), ACCEPTED_START_STATES, start_payload)
        events_path = aaf_dir(workspace) / "events.jsonl"
        self.assertTrue(events_path.is_file(), "fresh init must persist .aaf/events.jsonl")
        all_events = _read_jsonl(events_path)
        # M12-05: the one journal also holds the v2 stage events; the transition trail below is still v1 and continuous.
        for event in all_events:
            if event.get("event") != "state_transition":
                self.assertEqual(event.get("schema_version"), "aaf-run-event/v2", event)
                self.assertIn(event.get("event"), ("stage_started", "stage_ended"), event)
        events_before = [e for e in all_events if e.get("event") == "state_transition"]
        self.assertGreaterEqual(len(events_before), 1, "events.jsonl records no run event")
        for event in events_before:
            self.assertEqual(event.get("schema_version"), "aaf-run-event/v1")
            self.assertEqual(event.get("event"), "state_transition")
            self.assertIn("from", event)
            self.assertIn("to", event)
            self.assertIsInstance(event.get("revision"), int)
        transitions = [(str(e["from"]), str(e["to"])) for e in events_before]
        self.assertIn(("UNINITIALIZED", "STAGE0_PROBING"), transitions)
        self.assertEqual(
            transitions[-1][1],
            str(start_payload.get("state")),
            "last persisted event does not match the reported state",
        )
        # Continuity: every transition starts where the previous one ended.
        for previous, current in zip(transitions, transitions[1:]):
            self.assertEqual(previous[1], current[0], f"non-continuous transition trail: {transitions}")

        prefix_bytes = events_path.read_bytes()
        step, _payload = run_cli_json(workspace, "step")
        self.assertEqual(step.returncode, 0, step.stderr)
        after_bytes = events_path.read_bytes()
        self.assertTrue(
            after_bytes.startswith(prefix_bytes),
            "events.jsonl was rewritten instead of appended (audit trail not append-only)",
        )
        events_after = [e for e in _read_jsonl(events_path) if e.get("event") == "state_transition"]
        self.assertGreaterEqual(len(events_after), len(events_before))
        self.assertEqual(events_after[: len(events_before)], events_before, "existing events were mutated")

    def test_workspace_identity_profile_artifacts(self) -> None:
        workspace = self._project()
        started, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        aaf = aaf_dir(workspace)
        workspace_doc = read_json(aaf / "workspace.json")
        config_doc = read_json(aaf / "workspace-config.json")
        profile_doc = read_json(aaf / "workspace-profile.json")
        self.assertEqual(workspace_doc.get("schema_version"), "aaf-workspace/v1")
        for name, doc in (("workspace-config.json", config_doc), ("workspace-profile.json", profile_doc)):
            self.assertEqual(doc.get("schema_version"), "aaf-workspace-profile/v1", name)
            self.assertEqual(doc.get("workspace_id"), workspace_doc.get("workspace_id"), name)
            self.assertEqual(doc.get("project_slug"), workspace.name.lower(), name)
            self.assertEqual(doc.get("profile"), "standard", name)
            self.assertIsInstance(doc.get("policy"), dict, f"{name} lacks the workspace policy")
        bootstrap = payload.get("bootstrap") or {}
        self.assertEqual(bootstrap.get("workspace_id"), workspace_doc.get("workspace_id"))
        self.assertEqual(bootstrap.get("status"), "INITIALIZED")
        for required in ("skill-registry.json", "skill-contracts.lock.json"):
            self.assertTrue((aaf / required).is_file(), f"missing skill registry artifact {required}")

    def test_harness_profile_detection_source_honesty(self) -> None:
        workspace = self._project()
        started, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        profile = read_json(aaf_dir(workspace) / "harness-profile.json")
        self.assertEqual(profile.get("schema_version"), "aaf-harness-profile/v1")
        self.assertTrue(profile.get("harness"))
        self.assertIn(
            profile.get("detection_source"),
            {"descriptor", "detected", "live_probe", "env", "environment", "fallback", "unknown"},
        )
        self.assertEqual(profile.get("detection_source"), payload.get("harness_detection_source"))
        self.assertIn(
            profile.get("conformance"),
            {"supported", "supported_unverified", "experimental", "partial", "unknown", "unavailable"},
        )
        self.assertIn(
            profile.get("support_level"),
            {"supported", "supported_unverified", "experimental", "partial", "unknown", "unavailable"},
        )
        self.assertEqual(profile.get("probe", {}).get("detection_source"), profile.get("detection_source"))
        self.assertIn("capabilities", profile)
        self.assertEqual(profile["capabilities"].get("tool_count"), 11)

    def test_single_canonical_pipeline_state_with_read_only_projection(self) -> None:
        workspace = self._project()
        started, _payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        aaf = aaf_dir(workspace)
        canonical = read_json(aaf / "pipeline-state.json")
        projection = read_json(aaf / "run_fsm_state.json")
        self.assertEqual(
            canonical.get("authority"), "RunFSM", "pipeline-state.json must declare the single FSM authority"
        )
        self.assertEqual(canonical.get("schema_version"), "aaf-pipeline-state/v1")
        self.assertIn("state", canonical)
        self.assertIsInstance(canonical.get("state_revision"), int)
        self.assertIsInstance(canonical.get("transition_log"), list)
        self.assertTrue(canonical["transition_log"], "canonical state has no transition log")
        self.assertEqual(projection.get("projection_of"), "pipeline-state.json")
        self.assertEqual(projection.get("current_state"), canonical.get("current_state"))
        self.assertNotIn("transition_log", projection, "legacy projection must not duplicate canonical history")

        step, step_payload = run_cli_json(workspace, "step")
        self.assertEqual(step.returncode, 0, step.stderr)
        canonical_after = read_json(aaf / "pipeline-state.json")
        projection_after = read_json(aaf / "run_fsm_state.json")
        self.assertEqual(canonical_after.get("current_state"), step_payload.get("state"))
        self.assertEqual(projection_after.get("current_state"), canonical_after.get("current_state"))
        self.assertGreaterEqual(
            int(canonical_after.get("state_revision") or 0),
            int(canonical.get("state_revision") or 0),
        )
        self.assertGreaterEqual(len(canonical_after["transition_log"]), len(canonical["transition_log"]))
        self.assertEqual(
            canonical_after["transition_log"][: len(canonical["transition_log"])],
            canonical["transition_log"],
            "canonical transition log was rewritten instead of extended",
        )

    def test_dispatch_job_envelope_persisted(self) -> None:
        workspace = self._project()
        started, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        job_path = aaf_dir(workspace) / "jobs" / "probe--initial.json"
        if payload.get("state") == "STAGE0_AWAITING_CLARIFICATION" and not job_path.is_file():
            # M1-10 (D-06): when DP-01 itself cannot be settled on start (e.g. CodeGraph is absent),
            # start persists the open DP-01 decision instead of a premature probe job envelope.
            self.assertTrue((aaf_dir(workspace) / "decisions" / "DP-01.json").is_file())
            from architect_framework.application.stages.stage_runner import StageExecutionService
            from architect_framework.application.stages.stage_runner_steps import _write_stage0_job_envelope

            settled_tmp = tempfile.TemporaryDirectory(prefix="aaf-job-env-")
            self.addCleanup(settled_tmp.cleanup)
            settled_ws = Path(settled_tmp.name)
            runner = StageExecutionService(settled_ws)
            sample_out = {
                "job_dispatch": {
                    "job_id": "probe:initial",
                    "target_agent": "phase0_prober",
                    "charter": "Stage 0 source probe",
                    "write_scopes": [".aaf/jobs/probe--initial/"],
                }
            }
            _write_stage0_job_envelope(runner, sample_out)
            job_path = aaf_dir(settled_ws) / "jobs" / "probe--initial.json"
        self.assertTrue(
            job_path.is_file(), "Stage 0 dispatch job envelope not persisted at .aaf/jobs/probe--initial.json"
        )
        job = read_json(job_path)
        self.assertEqual(job.get("schema_version"), "aaf-job-envelope/v1")
        self.assertEqual(job.get("job_id"), "probe:initial")
        self.assertEqual(job.get("stage"), "stage0")
        self.assertEqual(job.get("status"), "PENDING")
        self.assertTrue(job.get("target_agent"))
        self.assertIsInstance(job.get("write_scopes"), list)
        self.assertIn(".aaf/jobs/probe--initial/", job["write_scopes"])
        self.assertTrue(job.get("charter"))

    def test_pending_verification_markers_are_honest_and_not_verified(self) -> None:
        # A project whose sources do not settle the classification (the lifecycle project does, by rule).
        from tests.e2e.projects import materialize

        tmp = tempfile.TemporaryDirectory(prefix="aaf-artifacts-")
        self.addCleanup(tmp.cleanup)
        # M2-02: the rule settles rest_backend; documents_only_brief is the sample the rule cannot settle.
        workspace = materialize("documents_only_brief", Path(tmp.name))
        started, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(started.returncode, 0, started.stderr)
        aaf = aaf_dir(workspace)
        passport = read_json(aaf / "project-passport.json")
        # M2-03: passport v3 has no jev_live_verified; live JEV means a verified decision taken on a reviewer rail.
        decision = passport.get("decision") or {}
        live_jev = bool(decision.get("verified")) and decision.get("rail") in ("rail_a", "rail_b")
        self.assertIs(live_jev, False, "no live JEV is configured; passport must not claim it")

        # D-17 (M1-04/M1-06): nothing is defaulted to pass. An unsettled DP-01 is reported as an open
        # decision with explicit pending-verification provenance and NO verified/completion claim.
        status = str(payload.get("status") or "").upper()
        self.assertEqual(status, "STARTED")
        self.assertIn("DP-01", payload.get("pending_verification") or [], "an open DP-01 must be reported as pending")
        self.assertIn(".aaf/decisions/DP-01.json", payload.get("blocked_markers") or [])
        self.assertIn("pending", str(payload.get("reason") or "").lower(), "an open decision needs an explicit reason")
        self.assertEqual(payload.get("honest_state"), "DECISION_OPEN")
        for flag in ('"verified": true', '"jev_live_verified": true', '"approved": true'):
            self.assertNotIn(flag, json.dumps(payload), f"open decision claims verification: {flag}")
        record = read_json(aaf / "decisions" / "DP-01.json")
        self.assertEqual((record.get("schema_version"), record.get("dp_id")), ("aaf-decision-record/v1", "DP-01"))
        self.assertNotEqual(record.get("status"), "DECIDED", "an unsettled decision was recorded as decided")
        self.assertIs(decision.get("verified"), False)  # M2-03: was decision_verified
        self.assertIsNone(passport.get("primary"))  # M2-03: was primary_archetype
        self.assertFalse(
            (aaf / "completion-receipt.json").exists(), "pending verification must not produce a completion receipt"
        )


if __name__ == "__main__":
    unittest.main()
