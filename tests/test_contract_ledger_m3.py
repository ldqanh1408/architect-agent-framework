"""M3-09: duplicated skill catalogues and edition remnants are gone from frame and planning contracts (CON-02, CODE-10)."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REMOVED_FILES = (
    "contracts/archetype-vocabulary.yml",
    "contracts/free-catalog.yml",
    "contracts/cluster-taxonomy.yml",
    "contracts/schemas/paid-skill-contract-v12.schema.json",
    "contracts/schemas/paid-workspace-template-v12.schema.json",
    "scripts/migrate_paid_contracts.py",
    "scripts/migrate_paid_contracts_v12.py",
    "scripts/rebuild_paid_pack_metadata.py",
)
REMOVED_NAMES = (
    "archetype-vocabulary",
    "archetype_vocabulary_ref",
    "free-catalog",
    "cluster-taxonomy",
    "paid-skill-contract-v12",
    "paid-workspace-template-v12",
    "paid-pack",
    "paid_pack_path",
    "paid_pack_onboarded",
)
SCANNED = ("architect_framework", "scripts", "contracts")
SUFFIXES = {".py", ".yml", ".json"}
SKELETON_NAMES_OK = set()


def _sources() -> list[Path]:
    return [
        p
        for top in SCANNED
        for p in (ROOT / top).rglob("*")
        if p.is_file() and p.suffix in SUFFIXES and "__pycache__" not in p.parts
    ]


class RemovedCataloguesTests(unittest.TestCase):
    def test_removed_files_are_gone(self) -> None:
        self.assertEqual([f for f in REMOVED_FILES if (ROOT / f).exists()], [])

    def test_nothing_names_a_removed_catalogue_or_option(self) -> None:
        offenders = []
        for path in _sources():
            if path.name == "test_contract_ledger_m3.py":
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            offenders += [f"{path.relative_to(ROOT).as_posix()}: {n}" for n in REMOVED_NAMES if n in text]
        self.assertEqual(offenders, [])

    def test_index_lists_no_removed_contract(self) -> None:
        index = yaml.safe_load((ROOT / "contracts" / "index.yml").read_text(encoding="utf-8"))
        paths = {str(v.get("path")) for v in (index.get("contracts") or index).values() if isinstance(v, dict)}
        for name in ("archetype-vocabulary.yml", "free-catalog.yml", "cluster-taxonomy.yml"):
            self.assertNotIn(name, paths)

    def test_output_contracts_hold_no_skill_or_archetype_maps(self) -> None:
        p = ROOT / "contracts" / "output-contracts.yml"
        if not p.is_file():
            self.assertFalse(p.exists())
            return
        text = p.read_text(encoding="utf-8")
        data = yaml.safe_load(text)
        self.assertNotIn("core_archetype_clusters", data)
        self.assertNotIn("default_archetype", text)
        self.assertTrue(all(k[:2].isdigit() for k in data["universal_system_groups"]), "only cluster keys remain")


class EditionRemnantTests(unittest.TestCase):
    def test_onboard_cli_has_no_pack_option(self) -> None:
        out = subprocess.run(
            [sys.executable, "-m", "architect_framework.interfaces.cli.main", "onboard", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertNotIn("--paid-pack", out.stdout)
        self.assertNotIn("--pack", out.stdout)

    def test_no_edition_wording_in_code_paths_schemas_or_contracts(self) -> None:
        import re

        pattern = re.compile(r"\bpaid\b|\bedition\b|free plugin|free fallback", re.I)
        allowed = {"paid_only", "ERR-PAID-ASSET-MISSING"}
        offenders = []
        for path in _sources():
            rel = path.relative_to(ROOT).as_posix()
            if rel in SKELETON_NAMES_OK:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if rel == "architect_framework/infrastructure/skills/skill-contract.schema.json":
                # The upstream enum is schema data. Keep checking every other field.
                import json

                schema = json.loads(text)
                tier = schema["properties"]["edition_tier"]
                self.assertEqual(tier["enum"], ["free", "paid"])
                del tier["enum"]
                text = json.dumps(schema, indent=2)
            for n, line in enumerate(text.splitlines(), 1):
                stripped = line
                for ok in allowed:
                    stripped = stripped.replace(ok, "")
                if pattern.search(stripped):
                    offenders.append(f"{rel}:{n}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
