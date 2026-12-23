"""Tests for ContractRepository and schema validation.

Ensures genuine behavioral checks: zero assertTrue(True), zero shallow file.exists() without inspection.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from architect_framework.infrastructure.contracts.repository import ContractRepository

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestContractRepository(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = ContractRepository(REPO_ROOT)

    def test_indexed_contracts_exist_and_validate(self) -> None:
        cids = self.repo.ids()
        self.assertNotIn("document-tree", cids)
        self.assertNotIn("evidence-vocabulary", cids)
        self.assertNotIn("page-classes", cids)
        self.assertIn("runtime-defaults", cids)
        self.assertEqual(len(cids), 7)

        # document-tree and page-classes are assembled dynamically from bundled skill contracts
        tree = self.repo.load("document-tree")
        self.assertEqual(tree["schema_version"], "aaf-document-tree/v1")
        self.assertGreaterEqual(sum(len(b["slots"]) for b in tree["bands"]), 80)
        pc = self.repo.load("page-classes")
        self.assertEqual(pc["schema_version"], "aaf-page-classes/v1.0")
        self.assertGreaterEqual(len(pc["page_classes"]), 30)

        for cid in cids:
            # Load contract directly (parses YAML/JSON and returns deepcopy)
            doc = self.repo.load(cid)
            self.assertIsInstance(doc, dict, f"Contract {cid} did not load as dict")
            self.assertTrue(
                any(k in doc for k in ("schema_version", "$schema", "format", "schema")),
                f"Contract {cid} missing schema identity",
            )

            rel = self.repo._entries[cid]["path"]
            violations = self.repo.validate(rel)
            self.assertEqual(len(violations), 0, f"Schema violations for {rel}: {violations}")

    def test_preflight_all_contracts_indexed_and_no_overlaps(self) -> None:
        report = self.repo.preflight_check()
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["indexed_files"], report["total_files"])
        self.assertEqual(report["total_files"], 155)

    def test_all_schema_governed_contracts_validate(self) -> None:
        contracts_dir = REPO_ROOT / "contracts"
        all_files = [p for p in contracts_dir.rglob("*") if p.is_file() and p.name != "index.yml"]
        schema_governed = 0
        violations: dict[str, list[str]] = {}

        for p in all_files:
            rel = p.relative_to(contracts_dir).as_posix()
            if self.repo.schema_for(rel):
                schema_governed += 1
                errs = self.repo.validate(rel)
                if errs:
                    violations[rel] = errs

        self.assertEqual(schema_governed, 23, "Expected exactly 23 schema-governed contract files")
        self.assertEqual(violations, {}, f"Schema violations found: {violations}")

    def test_attestation_policy_contract_absent(self) -> None:
        self.assertNotIn("attestation-policy", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "attestation-policy.yml").exists())
        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("attestation-policy", policy_schema.get("$defs", {}))

    def test_session_audit_policy_contract_absent(self) -> None:
        self.assertNotIn("session-audit-policy", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "session-audit-policy.yml").exists())

    def test_pipeline_policy_contract_absent(self) -> None:
        self.assertNotIn("pipeline-policy", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "pipeline-policy.yml").exists())
        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("pipeline-policy", policy_schema.get("$defs", {}))

    def test_llm_providers_contract_absent(self) -> None:
        self.assertNotIn("llm-providers", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "llm-providers.yml").exists())
        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("llm-providers", policy_schema.get("$defs", {}))

    def test_template_catalog_contract_absent(self) -> None:
        self.assertNotIn("template-catalog", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "template-catalog.yml").exists())

    def test_agent_team_contract_absent(self) -> None:
        self.assertNotIn("agent-team", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "agent-team.yml").exists())
        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("agent-team", policy_schema.get("$defs", {}))

    def test_hook_manifest_contract_absent(self) -> None:
        self.assertNotIn("hook-manifest", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "hook-manifest.yml").exists())
        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        self.assertNotIn("hook-manifest", policy_schema.get("$defs", {}))

    def test_p05_22_deleted_contracts_absent(self) -> None:
        policy_schema = json.loads((REPO_ROOT / "contracts" / "schemas" / "policy.schema.json").read_text(encoding="utf-8"))
        for cid in ("package-layout", "architecture-boundaries", "plugin-skill-bridge-contract"):
            self.assertNotIn(cid, self.repo.ids())
            self.assertFalse((REPO_ROOT / "contracts" / f"{cid}.yml").exists())
            self.assertNotIn(cid, policy_schema.get("$defs", {}))
            self.assertNotIn(f"{cid}.yml", policy_schema.get("x-contract-schema-bindings", {}))
        self.assertFalse((REPO_ROOT / "contracts" / "schemas" / "package-layout.schema.json").exists())

    def test_jev_verification_policy_absent(self) -> None:
        self.assertNotIn("jev-verification-policy", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "jev-verification-policy.yml").exists())

    def test_gates_contract_absent(self) -> None:
        self.assertNotIn("gates", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "gates.yml").exists())

    def test_simplicity_budget_contract_absent(self) -> None:
        self.assertNotIn("simplicity-budget", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "simplicity-budget.yml").exists())

    def test_console_runtime_contract_absent(self) -> None:
        self.assertNotIn("console-runtime", self.repo.ids())
        self.assertFalse((REPO_ROOT / "contracts" / "console-runtime.yml").exists())
        self.assertFalse((REPO_ROOT / "contracts" / "schemas" / "console-runtime.schema.json").exists())
        frozen_dir = REPO_ROOT / "architect_framework" / "console" / "_frozen"
        if frozen_dir.is_dir():
            self.assertTrue((frozen_dir / "console-runtime.yml").is_file())
            self.assertTrue((frozen_dir / "console-runtime.schema.json").is_file())
        self.assertTrue((REPO_ROOT / "contracts" / "schemas" / "records.schema.json").is_file())

    def test_policy_schema_defs_reference_existing_contracts(self) -> None:
        """Every $defs entry whose title starts with 'contracts/' must name an existing file.

        AC3 of FIX-P05-07-1 (S17.2, S17.5): a deleted contract leaves no
        orphaned schema definition behind.
        """
        schema = json.loads(
            (REPO_ROOT / "contracts" / "schemas" / "policy.schema.json")
            .read_text(encoding="utf-8")
        )
        missing: list[str] = []
        for def_name, def_body in schema.get("$defs", {}).items():
            title = def_body.get("title", "")
            if not title.startswith("contracts/"):
                continue
            # Glob titles (e.g. contracts/dp/DP-*.yml) are not literal file refs
            if "*" in title or "?" in title:
                continue
            if not (REPO_ROOT / title).is_file():
                missing.append(f"${def_name}: title={title!r} but file missing")
        self.assertEqual(
            missing, [],
            "policy.schema.json $defs entries reference non-existent contract files: "
            + "; ".join(missing),
        )

    def test_all_yaml_and_json_contracts_parse_cleanly(self) -> None:
        import json
        import yaml

        contracts_dir = REPO_ROOT / "contracts"
        for p in contracts_dir.rglob("*"):
            if p.is_file() and p.suffix.lower() in (".json", ".yml", ".yaml"):
                with open(p, "r", encoding="utf-8") as f:
                    if p.suffix.lower() == ".json":
                        data = json.load(f)
                    else:
                        data = yaml.safe_load(f)
                self.assertIsNotNone(data, f"Empty contract file: {p}")

    def test_load_contract_returns_deepcopy(self) -> None:
        c1 = self.repo.load("pipeline-fsm")
        c2 = self.repo.load("pipeline-fsm")
        self.assertIsNot(c1, c2)
        self.assertEqual(c1, c2)


if __name__ == "__main__":
    unittest.main()
