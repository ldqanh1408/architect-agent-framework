"""Harness descriptors are described honestly: no claim above the stored proof."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from architect_framework.infrastructure.harnesses.capability_sheet import (
    capability_sheet,
    claim_violations,
    doctor_rows,
)
from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
from architect_framework.interfaces.mcp.server import ArchitectMcpServer

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = HarnessRegistry(ROOT)
UNVERIFIED = [h for h in REGISTRY.ids() if REGISTRY.get(h)["dispatch_strategy"]["conformance"] == "supported_unverified"]
EXPERIMENTAL = [h for h in REGISTRY.ids() if REGISTRY.get(h)["dispatch_strategy"]["conformance"] == "experimental"]
EXPECTED_UNVERIFIED = {
    "antigravity",
    "claude",
    "codex",
    "cursor",
    "dsh",
    "generic",
    "hermes",
    "kilocode",
    "omp",
    "openclaw",
    "opencode",
    "pi",
}
EXPECTED_EXPERIMENTAL: set[str] = set()


class ExperimentalDescriptorTests(unittest.TestCase):
    def test_the_experimental_set_matches_the_shipped_hosts(self) -> None:
        self.assertEqual(set(EXPERIMENTAL), EXPECTED_EXPERIMENTAL)
        self.assertEqual(set(UNVERIFIED), EXPECTED_UNVERIFIED)

    def test_every_descriptor_validates_against_the_schema(self) -> None:
        for harness_id in REGISTRY.ids():
            errors = REGISTRY.repository.validate(f"harnesses/{harness_id}.yml")
            self.assertEqual(errors, [], harness_id)

    def test_no_unverified_descriptor_claims_more_than_it_has(self) -> None:
        for harness_id in UNVERIFIED:
            self.assertEqual(claim_violations(REGISTRY.get(harness_id), ROOT), [], harness_id)

    def test_a_hook_enforcement_claim_without_t3_evidence_is_caught(self) -> None:
        descriptor = copy.deepcopy(REGISTRY.get("pi"))
        descriptor["enforcement_tier"] = "hard"
        self.assertTrue(any("hook" in v for v in claim_violations(descriptor, ROOT)))
        descriptor = copy.deepcopy(REGISTRY.get("pi"))
        descriptor["hook_events"]["PreToolUse"] = "declared"
        self.assertTrue(any("hook" in v for v in claim_violations(descriptor, ROOT)))

    def test_a_parallel_dispatch_claim_without_t3_evidence_is_caught(self) -> None:
        descriptor = copy.deepcopy(REGISTRY.get("pi"))
        descriptor["dispatch_strategy"]["conformance_note"] = "works in parallel"
        self.assertTrue(any("parallel" in v for v in claim_violations(descriptor, ROOT)))

    def test_a_t3_claim_without_a_stored_file_is_caught(self) -> None:
        descriptor = copy.deepcopy(REGISTRY.get("pi"))
        descriptor["host_verified"] = True
        self.assertTrue(any("T3" in v for v in claim_violations(descriptor, ROOT)))
        descriptor = copy.deepcopy(REGISTRY.get("pi"))
        descriptor["evidence_ref"] = "artifacts/test-results/none/T3-missing.md"
        self.assertTrue(any("T3" in v for v in claim_violations(descriptor, ROOT)))


class ExperimentalProductTests(unittest.TestCase):
    def test_every_unverified_host_can_be_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            registry = HarnessRegistry(ROOT, tmp)
            for harness_id in UNVERIFIED:
                descriptor = registry.get(harness_id)
                env_vars = descriptor.get("detect_env_vars") or []
                if env_vars:
                    found, source, _ = registry.detect_with_details(environ={env_vars[0]: "x"}, workspace_root=tmp)
                    self.assertEqual((found, source), (harness_id, "detected"), harness_id)
                else:
                    found, source, _ = registry.detect_with_details(environ={}, workspace_root=tmp)
                    self.assertEqual((found, source), (harness_id, "fallback"), harness_id)
                explicit, source, _ = registry.detect_with_details(environ={}, workspace_root=tmp, explicit=harness_id)
                self.assertEqual((explicit, source), (harness_id, "explicit"))

    def test_every_unverified_host_has_a_probe_row_and_a_doctor_row_with_its_label(self) -> None:
        rows = {row["harness"]: row for row in doctor_rows(REGISTRY, ROOT)}
        with tempfile.TemporaryDirectory() as tmp:
            server = ArchitectMcpServer(Path(tmp))
            for harness_id in UNVERIFIED:
                probe = server.architect_harness_probe(harness_id)
                self.assertEqual(probe["status"], "known", harness_id)
                row = rows[harness_id]
                self.assertEqual(row["label"], "supported_unverified")
                self.assertEqual(row["label"], probe["dispatch_conformance"])
                self.assertIs(row["host_verified"], False)
                self.assertEqual(row["claims"], [])
                self.assertIn("NOT_RUN", row["live_status"])

    def test_the_sheet_never_states_a_live_claim(self) -> None:
        for entry in capability_sheet(REGISTRY, ROOT):
            if entry["label"] in ("experimental", "supported_unverified"):
                self.assertIs(entry["host_verified"], False)
                self.assertIsNone(entry["evidence_ref"])
                self.assertIn("NOT_RUN", entry["live_status"])


class ExperimentalDocsTests(unittest.TestCase):
    def test_unsupported_lists_every_unverified_host_with_its_limit(self) -> None:
        text = (ROOT / "docs" / "operator" / "UNSUPPORTED.md").read_text(encoding="utf-8")
        for harness_id in UNVERIFIED:
            self.assertIn(f"`{harness_id}`", text, harness_id)
        self.assertIn("no hook enforcement", text)
        self.assertIn("no live run", text)


if __name__ == "__main__":
    unittest.main()
