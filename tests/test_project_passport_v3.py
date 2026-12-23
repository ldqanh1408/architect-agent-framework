"""M2-03: the Stage 0 passport is a ranked set of skills with an optional primary (O-01), schema v3."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from architect_framework.application.stages.stage0_probe import ProjectPassport, Stage0ProbeService
from architect_framework.domain.errors import PipelineError
from architect_framework.infrastructure.contracts.repository import ContractRepository
from architect_framework.infrastructure.llm.unified_jev_gateway import UnifiedJevGateway
from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog
from tests.test_stage0_paid_skill_archetypes import add_domain_leaf, make_plugin_root

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "schemas/policy.schema.json#/$defs/project-passport"
REMOVED_FIELDS = (
    "isolation_mode",
    "default_partition_key",
    "section3_contract",
    "allowed_system_topologies",
    "allowed_c3_module_archetypes",
    "auto_omitted_branches",
    "adr_hard_bans",
    "primary_archetype",
    "secondary_archetypes",
    "archetype_candidates",
    "archetype_scores",
    "matched_signals",
    "macro_archetype",
    "classification_mode",
)


def _skill(skill_id: str, rank: int, role: str = "supporting") -> dict:
    return {
        "skill_id": skill_id,
        "rank": rank,
        "role": role,
        "cluster": "99_test_group",
        "origin": "rule",
        "evidence": [f"dependency:{skill_id}@requirements.txt:1"],
    }


def _passport(skills: list[dict], primary: str | None, **over) -> ProjectPassport:
    fields = dict(
        schema="aaf-project-passport/v3",
        generated_at="2026-11-13T00:00:00+00:00",
        workspace="w",
        project_slug="w",
        project_title="W",
        skills=skills,
        primary=primary,
        decision={
            "choice": "pass" if primary else "abstain",
            "verified": bool(primary),
            "origin": "rule" if primary else "abstained",
            "confidence": 0.9 if primary else 0.0,
            "rail": "deterministic" if primary else "abstained",
        },
        catalog={"source": "exported_skills", "count": 2, "sha256": "ab" * 32},
        candidates=[{"skill_id": s["skill_id"], "score": 1} for s in skills],
        source_snapshot_sha256="cd" * 32,
    )
    fields.update(over)
    return ProjectPassport(**fields)


class TestPassportV3Schema(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = ContractRepository(REPO_ROOT)

    def test_shape_and_schema_string(self) -> None:
        data = _passport([_skill("a", 1, "primary"), _skill("b", 2)], "a").to_dict(self.repo)
        self.assertEqual(data["schema"], "aaf-project-passport/v3")
        self.assertEqual([s["rank"] for s in data["skills"]], [1, 2])
        self.assertEqual(data["primary"], "a")
        self.assertEqual(set(data["decision"]), {"choice", "verified", "origin", "confidence", "rail"})
        self.assertEqual(set(data["catalog"]), {"source", "count", "sha256"})

    def test_a_ranked_set_without_primary_is_valid(self) -> None:
        data = _passport([_skill("a", 1), _skill("b", 2)], None).to_dict(self.repo)
        self.assertIsNone(data["primary"])
        self.assertEqual(len(data["skills"]), 2)
        self.assertEqual(self.repo.violations_against(SCHEMA, data), [])

    def test_an_empty_ranked_set_is_valid(self) -> None:
        self.assertIsNone(_passport([], None).to_dict(self.repo)["primary"])

    def test_schema_violation_is_a_pipeline_error_with_catalog_code(self) -> None:
        bad = _passport([{**_skill("a", 1), "origin": "guess"}], None)
        with self.assertRaises(PipelineError) as ctx:
            bad.to_dict(self.repo)
        self.assertEqual(ctx.exception.code, "ERR-SCHEMA-VALIDATION-FAILED")

    def test_wrong_schema_version_is_rejected(self) -> None:
        with self.assertRaises(PipelineError):
            _passport([], None, schema="aaf-project-passport/v2").to_dict(self.repo)

    def test_no_always_empty_or_old_fields(self) -> None:
        data = _passport([_skill("a", 1, "primary")], "a").to_dict(self.repo)
        for name in REMOVED_FIELDS:
            self.assertNotIn(name, data)


class TestProbeWritesV3(unittest.TestCase):
    def test_probe_writes_a_validated_ranked_set(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugin = make_plugin_root(Path(tmp) / "plugin")
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            sel = {"conditions": [{"id": "dep", "kind": "dependency", "any_of": ["ledger-core"]}]}
            add_domain_leaf(plugin, "alpha-ledger-architect", ["alpha"], "Alpha role", sel)
            add_domain_leaf(plugin, "beta-ledger-architect", ["beta"], "Beta role", sel)
            (workspace / "requirements.txt").write_text("ledger-core==1.0\n", encoding="utf-8")
            repo = ContractRepository(REPO_ROOT)
            service = Stage0ProbeService(
                workspace,
                contracts_repo=repo,
                jev_gateway=UnifiedJevGateway(),
                frame_catalog=FrameCatalog(workspace, plugin),
            )
            passport = service.execute_probe(goal="ledger")["passport"]
            written = json.loads((workspace / ".aaf" / "project-passport.json").read_text(encoding="utf-8"))
        self.assertEqual(written["schema"], "aaf-project-passport/v3")
        self.assertEqual(repo.violations_against(SCHEMA, written), [])
        self.assertEqual(
            {s["skill_id"] for s in passport["skills"]}, {"alpha-ledger-architect", "beta-ledger-architect"}
        )
        self.assertIsNone(passport["primary"])  # a tie: ranked set, no primary
        self.assertTrue(all(s["evidence"] for s in passport["skills"]))
        self.assertEqual(passport["catalog"]["count"], 2)


if __name__ == "__main__":
    unittest.main()
