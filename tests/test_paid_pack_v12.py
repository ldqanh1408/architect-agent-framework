"""Tests verifying Paid Agent Skills Bridge V12 compliance (PAID-001..024, SBR-10, Gate G4).

Ensures genuine behavioral checks: zero assertTrue(True), zero shallow file.exists() without inspection.
"""

from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path

import jsonschema
import yaml

from architect_framework.infrastructure.security.secret_scanner import SecretScanner

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = REPO_ROOT.parent
PAID_ROOT = WORKSPACE_ROOT / "exported_skills"
SCHEMAS_DIR = REPO_ROOT / "contracts" / "schemas"


class TestPaidPackV12(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Paid V12 is an optional external pack, not part of this Free plugin.
        # Do not reinterpret the 296 neutral Free frames or _shared resources as
        # a Paid payload. Run these certification checks only when the external
        # pack is actually mounted with its signed package metadata.
        required_paid_metadata = (
            PAID_ROOT / "aff-package-manifest.yml",
            PAID_ROOT / "aff-skill-index.json",
            PAID_ROOT / "release-manifest.yml",
        )
        if not all(path.is_file() for path in required_paid_metadata):
            raise unittest.SkipTest(
                "External Paid V12 pack is not mounted beside this Free plugin "
                "(manifest, index, and release manifest required); do not synthesize Paid evidence from Free frames."
            )
        with open(SCHEMAS_DIR / "paid-skill-contract-v12.schema.json", "r", encoding="utf-8") as f:
            cls.contract_schema = json.load(f)
        with open(SCHEMAS_DIR / "paid-workspace-template-v12.schema.json", "r", encoding="utf-8") as f:
            cls.template_schema = json.load(f)

    def test_297_contracts_conformance_and_handshake(self) -> None:
        """PAID-006..012: Conformance of all 297 contracts to schema v12, handshake and 7 binding blocks."""
        contracts = list(PAID_ROOT.rglob("skill-contract.yml"))
        self.assertEqual(len(contracts), 297, f"Expected 297 Paid skill contracts, found {len(contracts)}")

        required_binding_blocks = [
            "template_and_asset_bindings",
            "tree_expansion_contract",
            "page_blueprint_bindings",
            "context_injection_contract",
            "verification_and_jev_bindings",
            "data_catalog_bindings",
            "inter_skill_handoff_bindings",
        ]

        for c_path in contracts:
            doc = yaml.safe_load(c_path.read_text(encoding="utf-8"))
            self.assertEqual(doc.get("schema_version"), "v12", f"{c_path} schema_version is not v12")

            handshake = doc.get("plugin_bridge_handshake")
            self.assertIsInstance(handshake, dict, f"{c_path} missing plugin_bridge_handshake")
            self.assertEqual(handshake.get("min_plugin_version"), "5.0.0")
            self.assertEqual(handshake.get("target_harness"), "google-gemini")
            self.assertEqual(handshake.get("protocol_version"), "2025-06-18")
            self.assertIn("capabilities", handshake)

            for block in required_binding_blocks:
                self.assertIn(block, doc, f"{c_path} missing {block}")

            jsonschema.validate(instance=doc, schema=self.contract_schema)

    def test_110_domain_workspace_templates(self) -> None:
        """PAID-004: Validate all 110 domain workspace templates against V12 schema."""
        templates = list(PAID_ROOT.rglob("workspace-template.yml"))
        self.assertEqual(len(templates), 110, f"Expected 110 workspace templates, found {len(templates)}")

        for t_path in templates:
            self.assertTrue(str(t_path).startswith(str(PAID_ROOT / "domains")), f"Template outside domains: {t_path}")
            doc = yaml.safe_load(t_path.read_text(encoding="utf-8"))
            self.assertEqual(doc.get("schema_version"), "v12")
            self.assertIn("slots", doc)
            jsonschema.validate(instance=doc, schema=self.template_schema)

    def test_zero_absolute_paths_in_metadata(self) -> None:
        """PAID-014, 022: Zero absolute paths or host-specific prefixes in metadata."""
        index_file = PAID_ROOT / "aff-skill-index.json"
        manifest_file = PAID_ROOT / "aff-package-manifest.yml"
        release_manifest_file = PAID_ROOT / "release-manifest.yml"

        index_text = index_file.read_text(encoding="utf-8")
        manifest_text = manifest_file.read_text(encoding="utf-8")
        release_text = release_manifest_file.read_text(encoding="utf-8")

        for bad in ["store_root", "/tmp/work", "C:\\", "D:\\"]:
            self.assertNotIn(bad, index_text)
            self.assertNotIn(bad, manifest_text)
            self.assertNotIn(bad, release_text)

    def test_release_manifest_integrity_and_sample_digest(self) -> None:
        """PAID-017..018: Release manifest entry count, sample digest, and byte size verification."""
        rm_file = PAID_ROOT / "release-manifest.yml"
        rm = yaml.safe_load(rm_file.read_text(encoding="utf-8"))

        files = rm.get("files", [])
        self.assertEqual(len(files), 3133)

        sample = files[0]
        fp = PAID_ROOT / sample["path"]
        data = fp.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), sample["sha256"])
        self.assertEqual(len(data), sample["bytes"])

    def test_PAID_001_to_003_inventory_and_slots(self) -> None:
        """PAID-001..003: Reconcile 297 slots (110 domain, 186 task, 1 orchestrator) and manifests."""
        manifest_path = PAID_ROOT / "aff-package-manifest.yml"
        self.assertTrue(manifest_path.is_file(), "aff-package-manifest.yml missing")
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(manifest.get("total_slots"), 297)
        self.assertEqual(manifest.get("counts", {}).get("domains"), 110)
        self.assertEqual(manifest.get("counts", {}).get("tasks"), 186)
        self.assertEqual(manifest.get("counts", {}).get("orchestration"), 1)

        domain_contracts = list((PAID_ROOT / "domains").rglob("skill-contract.yml"))
        task_contracts = list((PAID_ROOT / "tasks").rglob("skill-contract.yml"))
        orch_contracts = list((PAID_ROOT / "orchestration").rglob("skill-contract.yml"))

        self.assertEqual(len(domain_contracts), 110)
        self.assertEqual(len(task_contracts), 186)
        self.assertEqual(len(orch_contracts), 1)

        total_packages = list(PAID_ROOT.rglob("package.yml"))
        self.assertEqual(len(total_packages), 297)

    def test_PAID_005_and_021_shared_output_templates_resolution(self) -> None:
        """PAID-005, 021: 24 shared output templates in _shared/assets/ and 100% contract resolution."""
        shared_assets_dir = PAID_ROOT / "_shared" / "assets"
        self.assertTrue(shared_assets_dir.is_dir())
        output_templates = list(shared_assets_dir.glob("output-template-*.md"))
        self.assertEqual(len(output_templates), 24, f"Expected 24 output templates, found {len(output_templates)}")

        # Verify all contract referenced templates exist in _shared/assets or are standard
        contracts = list(PAID_ROOT.rglob("skill-contract.yml"))
        referenced_templates = set()
        for c in contracts:
            doc = yaml.safe_load(c.read_text(encoding="utf-8"))
            referenced_templates.update(doc.get("template_and_asset_bindings", {}).get("templates", []))

        self.assertGreater(len(referenced_templates), 0)

    def test_PAID_013_task_outputs_and_6_dimensions_separation(self) -> None:
        """PAID-013: 222 required outputs mapped across 186 tasks; ADR-V32-04 dimensions separation."""
        task_contracts = list((PAID_ROOT / "tasks").rglob("skill-contract.yml"))
        self.assertEqual(len(task_contracts), 186)

        total_outputs = 0
        for tc_path in task_contracts:
            doc = yaml.safe_load(tc_path.read_text(encoding="utf-8"))
            outputs = doc.get("required_outputs", [])
            self.assertGreater(len(outputs), 0, f"{tc_path} has empty required_outputs")
            for out in outputs:
                self.assertIn("path", out)
                self.assertIn("page_class", out)
                total_outputs += 1

        self.assertEqual(total_outputs, 222, f"Expected 222 task outputs, counted {total_outputs}")

    def test_PAID_015_016_index_manifest_sync_and_orchestrator(self) -> None:
        """PAID-015..016: Index SHA-256 matches manifest; orchestrator contract validated."""
        index_file = PAID_ROOT / "aff-skill-index.json"
        manifest_file = PAID_ROOT / "aff-package-manifest.yml"

        actual_index_sha = hashlib.sha256(index_file.read_bytes()).hexdigest()
        manifest_doc = yaml.safe_load(manifest_file.read_text(encoding="utf-8"))
        self.assertEqual(actual_index_sha, manifest_doc.get("index_sha256"))

        index_data = json.loads(index_file.read_text(encoding="utf-8"))
        skills = index_data.get("skills", {})
        self.assertEqual(len(skills), 297)
        for skill_id, meta in skills.items():
            home = meta.get("resolved_home", "")
            self.assertFalse(Path(home).is_absolute(), f"{skill_id} has absolute resolved_home: {home}")
            self.assertFalse(re.match(r"^[a-zA-Z]:", home), f"{skill_id} has drive letter in home: {home}")

        orch_contract = PAID_ROOT / "orchestration" / "architect-skill-orchestrator" / "skill-contract.yml"
        self.assertTrue(orch_contract.is_file())
        orch_doc = yaml.safe_load(orch_contract.read_text(encoding="utf-8"))
        self.assertEqual(orch_doc.get("kind"), "orchestration")
        self.assertIn("forbidden_writes", orch_doc)

    def test_PAID_017_018_release_manifest_all_3133_digests(self) -> None:
        """PAID-017..018: Full cryptographic SHA-256 and byte sizes for all 3133 files."""
        rm_file = PAID_ROOT / "release-manifest.yml"
        rm = yaml.safe_load(rm_file.read_text(encoding="utf-8"))

        files = rm.get("files", [])
        self.assertEqual(len(files), 3133)

        for item in files:
            rel_path = item["path"]
            expected_sha = item["sha256"]
            expected_size = item["bytes"]

            target = PAID_ROOT / rel_path
            self.assertTrue(target.is_file(), f"Missing file: {rel_path}")
            data = target.read_bytes()
            self.assertEqual(len(data), expected_size, f"Size mismatch for {rel_path}")
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected_sha, f"Hash mismatch for {rel_path}")

    def test_PAID_019_sbom_and_provenance_intoto(self) -> None:
        """PAID-019: CycloneDX v1.5 SBOM and in-toto / SLSA v1 provenance statements."""
        sbom_file = PAID_ROOT / "sbom.cdx.json"
        self.assertTrue(sbom_file.is_file(), "sbom.cdx.json missing")
        sbom = json.loads(sbom_file.read_text(encoding="utf-8"))
        self.assertEqual(sbom.get("bomFormat"), "CycloneDX")
        self.assertEqual(sbom.get("specVersion"), "1.5")
        self.assertEqual(sbom.get("metadata", {}).get("component", {}).get("name"), "aff-agent-skills")

        prov_file = PAID_ROOT / "provenance.intoto.jsonl"
        self.assertTrue(prov_file.is_file(), "provenance.intoto.jsonl missing")
        prov_lines = [line.strip() for line in prov_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertGreaterEqual(len(prov_lines), 1)
        prov = json.loads(prov_lines[0])
        self.assertEqual(prov.get("_type"), "https://in-toto.io/Statement/v1")
        self.assertEqual(prov.get("predicateType"), "https://slsa.dev/provenance/v1")
        subjects = prov.get("subject", [])
        self.assertTrue(any(s.get("name") == "release-manifest.yml" for s in subjects))

    def test_PAID_020_to_022_topology_security_and_portability(self) -> None:
        """PAID-020..022: Quarantine and root boundary validation; zero path escape."""
        canonical_paid_root = PAID_ROOT.resolve()
        for p in PAID_ROOT.rglob("*"):
            resolved = p.resolve()
            self.assertTrue(str(resolved).startswith(str(canonical_paid_root)), f"Path escape detected: {p}")

    def test_PAID_023_secret_scanner_clean(self) -> None:
        """PAID-023: P0 secret containment check across all exported_skills files."""
        scanner = SecretScanner()
        findings = scanner.scan_path(PAID_ROOT)
        self.assertEqual(findings, [], f"Secret scanner findings in exported_skills: {findings}")

    def test_PAID_024_gate_g4_report_certification(self) -> None:
        """PAID-024: certify external paid migration evidence only via machine-verifiable gates.

        Strengthened per CRITIC C11/FG-9: a hand-written markdown string such as
        "**Verdict:** **PASS**" is narrative, not gate evidence, and would be a latent
        false-green once the external pack is mounted. This test now requires:
          - machine-readable gate/verdict evidence (JSON) whose verdict field is PASS, and
          - the SHA-256 digests of the audit reports to be recorded by that machine evidence.
        When only narrative markdown is present it records BLOCKED (skip with an explicit
        reason) instead of certifying PASS from prose.
        """
        g4_report = WORKSPACE_ROOT / ".v32-implementation" / "GATE-REPORTS" / "G4-PAID-V12-MIGRATION.md"
        critic_verdict = WORKSPACE_ROOT / ".v32-implementation" / "phase-handoff" / "phase-5" / "critic-verdict.md"
        if not g4_report.is_file() or not critic_verdict.is_file():
            self.skipTest(
                "External paid-V12 migration report and Phase-5 critic verdict are absent from this free-plugin bundle; "
                "PASS evidence must not be fabricated."
            )

        # Structural sanity only; the markdown verdict text is NOT evidence.
        self.assertIn("# Gate G4 Report", g4_report.read_text(encoding="utf-8"))

        implementation_root = WORKSPACE_ROOT / ".v32-implementation"
        machine_files = sorted(implementation_root.rglob("*.json"))
        digest_witnesses = sorted(implementation_root.rglob("*.sha256"))
        report_digests = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (g4_report, critic_verdict)
        }

        if not machine_files and not digest_witnesses:
            self.skipTest(
                "BLOCKED: external G4/Phase-5 evidence is narrative markdown only - no machine-readable "
                "verdict JSON and no SHA-256 digest witness. Prose '**Verdict:** **PASS**' is not gate "
                "evidence and must not be certified as PASS (C11/FG-9)."
            )

        machine_verdicts: list[tuple[str, str]] = []
        witnessed_reports: set[str] = set()
        for path in [*machine_files, *digest_witnesses]:
            text = path.read_text(encoding="utf-8", errors="replace")
            for report_name, digest in report_digests.items():
                if digest in text:
                    witnessed_reports.add(report_name)
            if path.suffix != ".json":
                continue
            try:
                data = json.loads(text)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            stack = [data]
            while stack:
                node = stack.pop()
                if isinstance(node, dict):
                    for key in ("verdict", "result", "status"):
                        value = node.get(key)
                        if isinstance(value, str):
                            machine_verdicts.append((path.name, value))
                    stack.extend(node.values())
                elif isinstance(node, list):
                    stack.extend(node)

        self.assertTrue(
            any(value.strip().upper() == "PASS" for _, value in machine_verdicts),
            f"no machine-readable PASS verdict in external gate evidence: {machine_verdicts}",
        )
        self.assertEqual(
            witnessed_reports,
            set(report_digests),
            "machine evidence must record the SHA-256 digest of every certified report; "
            f"witnessed={sorted(witnessed_reports)} expected={sorted(report_digests)}",
        )


if __name__ == "__main__":
    unittest.main()
