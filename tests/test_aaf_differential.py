"""AAF-RG-016 — semantic differential against the V14 lifecycle oracle (Addendum V2).

The oracle is the Lead's real V14 run on an equivalent clean project:
artifacts/test-results/agent-working-framework/2026-11-11/AAF-P0/run01/v14-differential-oracle.json
(sha256 recorded in its .sha256 sidecar). This test NEVER copies the V14 workspace into
the project under test; it only reads the oracle evidence and asserts SEMANTIC parity:
artifact presence + schema/required keys + state-transition sequence + provenance refs
+ honest block/failure status. Byte equality (timestamps/IDs/sqlite bytes) is explicitly
NOT required.

Recorded V14 fresh behavior (oracle):
- root sdd-workspace.yml workspace identity record + .sdd/.gitignore;
- .aaf/pipeline-state.json schema 15.0 (state=INITIALIZED, state_revision, transition_log);
- live-JEV unavailable => .aaf/jev-blocked/<dp>.json (BLOCKED_WAITING_FOR_JEV) plus a
  staged .aaf/tasks/jev-*.json packet and an explicit JevBlockedError (block, no fake progress).
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.aaf_lifecycle_support import (
    REPO_ROOT,
    aaf_dir,
    assert_no_preexisting_aaf,
    make_empty_project,
    read_json,
    run_cli_json,
)

ORACLE_PATH = (
    REPO_ROOT
    / "artifacts"
    / "test-results"
    / "agent-working-framework"
    / "2026-11-11"
    / "AAF-P0"
    / "run01"
    / "v14-differential-oracle.json"
)

# V14 pipeline-state schema the migration matrix (AAF-CAP-002) requires the current
# product to read/migrate rather than silently default to UNINITIALIZED.
V14_PIPELINE_STATE_SCHEMA = "15.0"
HONEST_BLOCK_STATES = {
    "BLOCKED",
    "BLOCKED_WAITING_FOR_JEV",
    "FAILED",
    "PARTIAL",
    "NEEDS_CLARIFICATION",
    "ASK_USER",
}


PHASES = {
    "test_AAF_RG_016_oracle_evidence_is_integrity_checked": "AAF-P1",
    "test_AAF_RG_016_workspace_identity_and_run_state_semantics": "AAF-P1",
    "test_AAF_RG_016_unavailable_live_jev_blocks_instead_of_fabricating": "AAF-P1/P3",
}


class TestAafDifferentialOracle(unittest.TestCase):
    """AAF-RG-016: current product is semantically equivalent to the V14 oracle."""

    @classmethod
    def setUpClass(cls) -> None:
        if not ORACLE_PATH.is_file():
            raise unittest.SkipTest(
                "BLOCKED: V14 differential oracle evidence is absent at "
                f"{ORACLE_PATH.relative_to(REPO_ROOT)}; no differential PASS can be claimed"
            )
        cls.oracle = json.loads(ORACLE_PATH.read_text(encoding="utf-8"))

    def _project(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="aaf-rg-diff-")
        self.addCleanup(tmp.cleanup)
        return make_empty_project(Path(tmp.name) / f"diff-{uuid.uuid4().hex[:8]}")

    def test_AAF_RG_016_oracle_evidence_is_integrity_checked(self) -> None:
        oracle = self.oracle
        self.assertEqual(oracle.get("schema_version"), "aaf-v14-differential-oracle/v1")
        sidecar = ORACLE_PATH.with_name(ORACLE_PATH.name + ".sha256")
        if sidecar.is_file():
            declared = sidecar.read_text(encoding="utf-8").split()[0]
            # THE DIGEST MUST NOT DEPEND ON HOW A CHECKOUT SPELLED ITS LINE ENDINGS. `.gitattributes` pins `* text=auto eol=lf`, so a fresh worktree
            # writes LF while this sidecar recorded a CRLF copy's digest - proven byte-exactly: the recorded value equals
            # sha256(the worktree bytes with every \n replaced by \r\n), a 157-byte delta for 156 newlines. So the test PASSED on the machine that still
            # had the CRLF file and FAILED in every clean checkout, which is the worst arrangement of all: it looked green to whoever ran it.
            #
            # Normalising makes the pin a fact about CONTENT. `scripts/check_plan_set.py` carried the identical defect and was fixed the same way, so
            # the class is "a recorded digest or byte count taken from a CRLF working copy" and this is its second instance.
            actual = hashlib.sha256(ORACLE_PATH.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            self.assertEqual(actual, declared, "differential oracle evidence digest mismatch")
        aaf_files = {entry.get("rel") for entry in oracle.get("aaf_files", [])}
        self.assertIn(".aaf/pipeline-state.json", aaf_files)
        self.assertTrue(any(str(rel).startswith(".aaf/jev-blocked/") for rel in aaf_files))
        self.assertTrue(any(str(rel).startswith(".aaf/tasks/jev-") for rel in aaf_files))
        self.assertTrue(oracle.get("errors"), "oracle must record the explicit JevBlockedError")

    def test_AAF_RG_016_workspace_identity_and_run_state_semantics(self) -> None:
        workspace = self._project()
        assert_no_preexisting_aaf(self, workspace)
        result, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(result.returncode, 0, result.stderr)

        # (a) A persisted workspace identity/profile record (V14: sdd-workspace.yml).
        identity_candidates = [workspace / "sdd-workspace.yml"]
        identity_candidates += sorted(aaf_dir(workspace).glob("*workspace*.json"))
        identity_candidates += sorted(aaf_dir(workspace).glob("*profile*.json"))
        existing = [path for path in identity_candidates if path.is_file()]
        self.assertTrue(
            existing,
            "no persisted workspace identity/profile record exists after fresh init "
            "(V14 equivalent: sdd-workspace.yml with workspace_id/policy/profile)",
        )
        identity_text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in existing)
        self.assertTrue(
            any(token in identity_text for token in ("workspace_id", "project_slug", "workspace_root")),
            "workspace identity record does not carry a stable workspace identity key",
        )

        # (b) Run state must be schema'd and revisioned, with a transition sequence
        #     (V14: pipeline-state.json schema 15.0 + state_revision + transition_log).
        state_files = sorted(aaf_dir(workspace).glob("*state*.json"))
        self.assertTrue(state_files, "no persisted run-state file exists after fresh init")
        state = read_json(state_files[0])
        state_keys = set(state)
        self.assertTrue({"current_state", "state"} & state_keys, f"run state lacks a state field: {state_keys}")
        revision = state.get("state_revision", state.get("state_version"))
        self.assertIsInstance(revision, int, "run state must carry an integer revision/version")
        transition_log = state.get("transition_log") or state.get("history")
        events_log = aaf_dir(workspace) / "events.jsonl"
        if transition_log is None:
            self.assertTrue(
                events_log.is_file(),
                "run state has no transition_log/history and no .aaf/events.jsonl; the V14 "
                "transition sequence has no current equivalent",
            )
            lines = [line for line in events_log.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertTrue(lines, "events.jsonl exists but records no transition")
        else:
            self.assertIsInstance(transition_log, list)
            self.assertTrue(transition_log, "transition_log is empty for a started run")
            first = transition_log[0]
            self.assertIsInstance(first, dict)
            self.assertTrue({"from", "to"} <= set(first) or {"state", "revision"} <= set(first), first)
        # The current state must be one of the V14-family known states, not an unknown default.
        current = state.get("current_state") or state.get("state")
        self.assertIn(
            str(current), {"INITIALIZED", "STAGE0_PROBING", "STAGE0_AWAITING_CLARIFICATION", "STAGE1_HARVESTING"}, state
        )

    def test_AAF_RG_016_unavailable_live_jev_blocks_instead_of_fabricating(self) -> None:
        workspace = self._project()
        result, payload = run_cli_json(workspace, "start", "--goal", "Document this project")
        self.assertEqual(result.returncode, 0, result.stderr)

        passport = read_json(aaf_dir(workspace) / "project-passport.json")
        # M2-03: the passport (v3) keeps the decision in one block; live verification is a verified decision on a JEV rail.
        decision = passport.get("decision") or {}
        decision_origin = str(decision.get("rail") or "")
        live_verified = bool(decision.get("verified")) and decision_origin in ("rail_a", "rail_b")
        completion_receipt = aaf_dir(workspace) / "completion-receipt.json"
        self.assertFalse(
            completion_receipt.exists(),
            "fresh bootstrap without live verification must not produce a completion receipt",
        )

        if live_verified is False and decision_origin in {"abstained", "deterministic", "fallback"}:
            # V14 oracle behavior: surface an explicit blocked artifact + staged packet.
            blocked = sorted(aaf_dir(workspace).glob("jev-blocked/*.json"))
            staged = sorted(aaf_dir(workspace).glob("tasks/jev-*.json"))
            status = str(payload.get("status") or "")
            # M1-10 (D-06): an open decision that waits for the person is the explicit, persisted blocker.
            open_decision = (
                payload.get("state") == "STAGE0_AWAITING_CLARIFICATION"
                and (aaf_dir(workspace) / "decisions" / "DP-01.json").is_file()
            )
            self.assertTrue(
                blocked or staged or open_decision or status in HONEST_BLOCK_STATES,
                "live JEV is not verified (passport jev_live_verified=False) yet the run reports "
                f"status={status!r} with no .aaf/jev-blocked|tasks evidence; V14 blocks explicitly "
                "instead of fabricating progress (AAF-RG-016)",
            )
            if blocked:
                blocked_doc = read_json(blocked[0])
                self.assertIn(
                    str(blocked_doc.get("status")),
                    {"BLOCKED_WAITING_FOR_JEV", "JEV_UNAVAILABLE_DEFAULT_ASSUMED"},
                    "explicit JEV blocker marker must declare why live verification was unavailable",
                )
                self.assertIs(blocked_doc.get("jev_live_verified"), False)
            self.assertNotEqual(
                status,
                "STEPPED_ACCEPTED",
                "unverified JEV must not be reported as accepted progress",
            )
            # No run-shape claim may contradict the unverified passport.
            run_text = json.dumps(payload)
            for flag in ('"jev_live_verified": true', '"live_verified": true', '"verified": true'):
                self.assertNotIn(flag, run_text, f"run response claims verification while JEV was unavailable: {flag}")
            self.assertFalse(
                (aaf_dir(workspace) / "completion-receipt.json").exists(),
                "unverified JEV run produced a completion receipt",
            )


if __name__ == "__main__":
    unittest.main()
